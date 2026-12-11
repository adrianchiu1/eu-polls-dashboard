"""Merge the per-country fits into data/river_weekly.csv and record what happened in data/river_meta.json.

Usage:  python -m pipeline.river.build <fits dir> [--countries DK ...] [--dry-run]
Also rewrites data/river_waves.csv when the survey extract (config/ches_trend.csv) is present.

Fail closed: a country whose fit file is missing, unreadable, empty, out of range or implausibly short
against the rows already published keeps those rows and is marked stale in data/river_meta.json. The
files are still written for the countries that did succeed; the exit code is then 1, so the job ends red.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

from pipeline.river import conf, waves
from pipeline.river.dimensions import DIMENSIONS

WEEKLY, WAVES, META = "river_weekly.csv", "river_waves.csv", "river_meta.json"
SCALE = 5.0          # every dimension runs -5 .. +5


class Rejected(Exception):
    """A fit that must not be published."""


def header() -> str:
    return ",".join(["country", "date"] + [f"{key}{part}" for key in DIMENSIONS for part in ("", "_lo", "_hi")])


def line(cc: str, week: dict) -> str:
    """One CSV row: median, low and high per dimension to two decimals, empty where the week has no value."""
    cells = [cc, week["date"]]
    for key in DIMENSIONS:
        value = week.get(key)
        cells += ["", "", ""] if value is None else [repr(round(float(v), 2)) for v in value]
    return ",".join(cells)


def previous_lines(path: Path) -> dict[str, list[str]]:
    """The published rows per country, as written, so that a country kept back stays byte for byte."""
    out: dict[str, list[str]] = {}
    if path.exists():
        for row in path.read_text(encoding="utf-8").splitlines()[1:]:
            out.setdefault(row.split(",", 1)[0], []).append(row)
    return out


def span(rows: list[str]) -> dict:
    dates = [row.split(",", 2)[1] for row in rows]
    return dict(weeks=len(rows), first=min(dates, default=None), last=max(dates, default=None))


def checked(cc: str, path: Path, published: int, s: dict) -> dict:
    """The country's fit file, or Rejected with the reason it cannot be published."""
    if not path.exists():
        raise Rejected("no fit file")
    try:
        fit = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise Rejected(f"unreadable fit file: {exc}") from exc
    if not isinstance(fit, dict) or fit.get("country") != cc:
        raise Rejected("fit file is for another country")
    weeks, tracks = fit.get("weeks"), fit.get("tracks")
    if not weeks or not tracks:
        raise Rejected("fit file has no weeks or no tracks")
    last = ""
    for week in weeks:
        try:
            date = dt.date.fromisoformat(week["date"]).isoformat()
        except (KeyError, TypeError, ValueError) as exc:
            raise Rejected(f"bad week date: {exc}") from exc
        if date <= last:
            raise Rejected(f"weeks out of order at {date}")
        last = date
        values = [week.get(key) for key in DIMENSIONS]
        if all(v is None for v in values):
            raise Rejected(f"{date}: no value on any dimension")
        for v in values:
            if v is None:
                continue
            if (not isinstance(v, list) or len(v) != 3 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v)
                    or not all(math.isfinite(x) and abs(x) <= SCALE for x in v) or not v[1] <= v[0] <= v[2]):
                raise Rejected(f"{date}: value not finite, out of range or out of order: {v}")
    floor = s["fail_build_if_weeks_below_previous_pct"] / 100 * published
    if len(weeks) < floor:
        raise Rejected(f"{len(weeks)} weeks, under {s['fail_build_if_weeks_below_previous_pct']:g}% of the {published} published")
    return fit


def build(fits: Path, data: Path = conf.DATA, today: dt.date | None = None, only: list[str] | None = None,
          dry_run: bool = False, trend_csv: Path = conf.TREND) -> tuple[dict, list[str]]:
    """Returns the new meta document and the countries kept back."""
    s = conf.settings()
    today = today or dt.datetime.now(dt.timezone.utc).date()
    expected = only or conf.countries()
    published = previous_lines(data / WEEKLY)
    old_meta = json.loads((data / META).read_text(encoding="utf-8"))["countries"] if (data / META).exists() else {}
    rows, entries, kept_back = dict(published), {}, []
    for cc in sorted(set(published) | set(expected)):
        entry = dict(old_meta.get(cc) or dict(status="ok", fitted_on=None, tracks=None, tracks_above_rhat=None,
                                              latest_poll=None, last_error=None, consecutive_failures=0))
        if cc in expected:
            try:
                fit = checked(cc, fits / f"{cc}.json", len(published.get(cc, [])), s)
            except Rejected as exc:
                kept_back.append(cc)
                entry.update(status="stale" if published.get(cc) else "failed", last_error=str(exc),
                             consecutive_failures=entry.get("consecutive_failures", 0) + 1)
                print(f"{cc}: kept back: {exc}", file=sys.stderr)
            else:
                rows[cc] = [line(cc, week) for week in fit["weeks"]]
                above = sum(d.get("rhat_max") is None or d["rhat_max"] > s["retry_rhat"] for d in fit["tracks"].values())
                entry.update(status="ok", fitted_on=fit.get("fitted_on"), tracks=len(fit["tracks"]), tracks_above_rhat=above,
                             latest_poll=fit.get("latest_poll"), last_error=None, consecutive_failures=0)
        entry.update(span(rows.get(cc, [])))
        entries[cc] = entry
    meta = dict(fitted_on=today.isoformat(), rhat_limit=s["retry_rhat"], countries=entries)
    text = "\n".join([header()] + [row for cc in sorted(rows) for row in rows[cc]]) + "\n"
    print(f"{sum(len(v) for v in rows.values())} weekly rows, {len(rows)} countries; "
          f"{len(expected) - len(kept_back)} of {len(expected)} fitted, kept back: {', '.join(kept_back) or 'none'}")
    if dry_run:
        return meta, kept_back
    data.mkdir(parents=True, exist_ok=True)
    (data / WEEKLY).write_text(text, encoding="utf-8")
    (data / META).write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if trend_csv.exists():
        waves.write(data / WAVES, pd.read_csv(trend_csv))
    else:
        print(f"{trend_csv.name} is not here: {WAVES} left as it was", file=sys.stderr)
    return meta, kept_back


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("fits", type=Path, help="folder of <country>.json files written by pipeline.river.fit")
    ap.add_argument("--countries", nargs="*", choices=conf.countries(), help="only these were fitted; the rest stay as they are")
    ap.add_argument("--data", type=Path, default=conf.DATA)
    ap.add_argument("--date", type=dt.date.fromisoformat, help="date to record (default: today, UTC)")
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    a = ap.parse_args(argv)
    _, kept_back = build(a.fits, a.data, a.date, a.countries or None, a.dry_run)
    return 1 if kept_back else 0


if __name__ == "__main__":
    sys.exit(main())
