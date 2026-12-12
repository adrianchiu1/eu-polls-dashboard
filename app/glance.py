"""What the Overview's landing section shows: upcoming elections with their headline standings, the
calendar rows they share, and the river of opinion. No drawing happens here.

The Overview is the one page that looks across countries, so it reads every upcoming contest's
averages. It does that once: both tables below are cached on the modification times of the files
they read, so a rerun (a click, a change of issue) reads and computes nothing, and a country tab's
own files stay in their own cache.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from pathlib import Path

from app import components, data, logic
from pipeline import config, model

NEXT_UP = 3            # cards in the panel before anything is chosen
TOP_PARTIES = 3        # parties on a card


def upcoming(today: dt.date) -> tuple[list[dict], dt.date, int]:
    """Contests with a date, deadline or expected window inside the configured months, soonest first."""
    months = config.settings()["contests"]["subnational_window_months"]
    horizon = logic.add_months(today, months)
    ahead = [k for k in config.contests() if today <= config.contest_sort_date(k) <= horizon]
    ahead.sort(key=lambda k: (config.contest_sort_date(k), k["contest_id"]))
    return ahead, horizon, months


@lru_cache(maxsize=4)
def _events(data_dir: str, today: dt.date, key: tuple) -> tuple[dict, ...]:
    """`key` is the modification times of the files read; it is the cache key and nothing else."""
    folder = Path(data_dir)
    names = {c["code"]: c for c in config.countries()}
    results = data.results(folder)
    averages: dict[str, object] = {}
    out = []
    for k in upcoming(today)[0]:
        cc = k["country"]
        if cc not in averages:
            averages[cc] = data.averages_uncached(cc, folder)
        rows, meta = logic.standings(k, averages[cc], results, today, order="lr")
        day = config.contest_sort_date(k)
        out.append({
            "id": k["contest_id"], "cc": cc, "country": names[cc]["name"], "body": k["body"],
            "territory": k["territory"], "kind": k["kind"], "tier": k["tier"], "date": day,
            "days": (day - today).days, "firm": bool(k.get("date")), "when": components.contest_when(k),
            "status": components.DATE_STATUS_LABEL[k["date_status"]], "unit": names[cc]["unit"],
            "rows": [dict(short=r["short"], name=r["name"], colour=r["colour"], value=float(r["average"]),
                          delta=None if r["delta_election"] is None or r["delta_election"] != r["delta_election"]
                          else float(r["delta_election"]), others=r["party_id"] == model.OTHERS)
                     for r in rows.to_dict("records")] if meta else [],
            "meta": dict(date=meta["date"], n_polls=meta["n_polls"], n_pollsters=meta["n_pollsters"],
                         window_days=meta["window_days"]) if meta else None,
        })
    return tuple(out)


def events(today: dt.date, data_dir: Path = data.DATA) -> tuple[dict, ...]:
    """One entry per upcoming contest, with its headline standings in left-to-right order (empty when
    it has no average). Recomputed only when a file it reads changes on disk."""
    files = sorted({f"averages_{k['country']}.csv" for k in upcoming(today)[0]}) + ["results.csv"]
    return _events(str(data_dir), today, data.mtimes(data_dir, files))


@lru_cache(maxsize=4)
def _views(data_dir: str, today: dt.date, key: tuple) -> dict:
    folder = Path(data_dir)
    weekly, waves = data.river_weekly(folder), data.river_waves(folder)
    weights = config.river()["population_millions"]
    out = {}
    for dim in config.river()["dimensions"]:
        lines = logic.country_lines(weekly, waves, dim, today)
        out[dim] = {"lines": lines, "now": logic.positions_today(lines), "river": logic.river(lines, weights, today)}
    return out


def views(today: dt.date, data_dir: Path = data.DATA) -> dict:
    """Per issue view: every country's line, its position today and the Europe-wide band. Empty when
    the weekly file is missing or the overall view has no band, so the page can fall back."""
    if data.river_weekly(data_dir).empty:
        return {}
    out = _views(str(data_dir), today, data.mtimes(data_dir, ["river_weekly.csv", "river_waves.csv"]))
    return out if not out["overall"]["river"].empty else {}


def lead(event: dict) -> dict | None:
    """The party with the highest average, Others aside."""
    named = [r for r in event["rows"] if not r["others"]]
    return max(named, key=lambda r: r["value"]) if named else None


def value_text(event: dict, row: dict, digits: int = 0) -> str:
    return f"{row['value']:.0f} seats" if event["unit"] == "seats" else f"{row['value']:.{digits}f}%"


def title(event: dict) -> str:
    """How a contest is named in a calendar row."""
    if event["tier"] == "national":
        return f"{event['country']} · {'President' if event['kind'] == 'presidential' else event['body']}"
    if event["territory"].startswith(event["country"]):          # one contest across the whole country
        return f"{event['country']} · {event['body']}"
    return f"{event['territory']} ({event['country']})"


def lead_note(event: dict) -> str:
    top = lead(event)
    return f"{top['short']} {value_text(event, top)}" if top else "not yet polled"


def calendar_rows(evts) -> list[dict]:
    """Calendar rows in date order. Sub-national contests in one country on one day share a row;
    a national contest always has its own. `lead` is the short form shown beside the mark: the leading
    party and its figure, or how many of a shared row's contests one party leads; None when unpolled."""
    rows: list[dict] = []
    shared: dict[tuple, dict] = {}
    for e in evts:
        key = (e["cc"], e["date"])
        if e["tier"] != "national" and key in shared:
            shared[key]["items"].append(e)
            continue
        row = {"key": e["id"], "cc": e["cc"], "country": e["country"], "date": e["date"], "days": e["days"],
               "firm": e["firm"], "national": e["tier"] == "national", "items": [e]}
        if e["tier"] != "national":
            shared[key] = row
        rows.append(row)
    for row in rows:
        items = row["items"]
        if len(items) > 1:
            row["key"] = f"group:{row['cc']}:{row['date'].isoformat()}"
            row["label"] = f"{row['country']} · {len(items)} regional elections"
            counts: dict[str, int] = {}
            for e in items:
                top = lead(e)
                if top:
                    counts[top["short"]] = counts.get(top["short"], 0) + 1
            row["note"] = ", ".join(f"{k} leads {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])) \
                or "not yet polled"
            first = max(counts.items(), key=lambda kv: kv[1], default=None)
            row["lead"] = f"{first[0]} leads {first[1]} of {len(items)}" if first else None
        else:
            row["label"], row["note"] = title(items[0]), lead_note(items[0])
            top = lead(items[0])
            row["lead"] = f"{top['short']} @ {value_text(items[0], top)}" if top else None
    return rows


def next_up(evts) -> list[dict]:
    """The next national elections that have polling."""
    return [e for e in evts if e["tier"] == "national" and e["meta"]][:NEXT_UP]


def find(rows: list[dict], key: str | None) -> tuple[dict | None, dict | None]:
    """(row, contest) for a selection key: a shared row gives (row, None), a contest gives both."""
    for row in rows:
        if row["key"] == key and len(row["items"]) > 1:
            return row, None
        for e in row["items"]:
            if e["id"] == key:
                return row, e
    return None, None
