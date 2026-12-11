"""What a country tab shows, worked out from configuration and data. No drawing happens here."""
from __future__ import annotations

import bisect
import datetime as dt

import pandas as pd

from pipeline import config, model, parties, triggers
from pipeline.config import previous_contest_id

FLAG_TEXT = {
    "low_coverage": "Low coverage: fewer than {min_pollsters} pollsters in {window} days, so the window is {widened} days.",
    "unweighted_no_volatility": "Unweighted: too few pollsters have enough polls for a volatility estimate.",
    "thin_polling": "Thin polling: the unweighted mean of each pollster's latest poll in {thin} days.",
}


def add_months(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    return dt.date(day.year + y, m + 1, min(day.day, 28))


def flag_notes(flags: str) -> list[str]:
    s = config.settings()
    fill = dict(min_pollsters=s["average"]["min_pollsters_in_window"], window=s["average"]["window_days"],
                widened=s["average"]["widened_window_days"], thin=s["thin_polling"]["window_days"])
    return [FLAG_TEXT[f].format(**fill) for f in str(flags or "").split(";") if f in FLAG_TEXT]


def phase(contest: dict, today: dt.date, results: pd.DataFrame) -> str:
    """upcoming | result_pending | post_election | rolled  (SPEC.md section 1, "After polling day")."""
    date = contest.get("date")
    if date is None or today <= date:
        return "upcoming"
    has_result = not results[results["contest_id"] == contest["contest_id"]].empty
    if not has_result:
        return "result_pending"
    days = config.settings()["contests"]["post_election_view_days"]
    return "post_election" if today <= date + dt.timedelta(days=days) else "rolled"


def presidential_polled(polls: pd.DataFrame, today: dt.date) -> bool:
    """At least the configured number of presidential polls in the configured window."""
    c = config.settings()["contests"]
    since = pd.Timestamp(add_months(today, -c["presidential_polls_window_months"]))
    recent = polls[(polls["round"] == 1) & (polls["fieldwork_end"] > since)]
    return recent["poll_id"].nunique() >= c["presidential_min_polls_to_show"]


def subnational_visible(contest: dict, polls: pd.DataFrame, today: dt.date) -> bool:
    """Within the configured months of its election, or polled often enough in the last 12 months."""
    return triggers.subnational_visible(contest, polls["fieldwork_end"], polls["poll_id"], today)


def is_stale(entry: dict | None, today: dt.date) -> bool:
    """A contest is stale when its last pull failed, or its last good pull is older than the configured
    multiple of the fetch interval."""
    if not entry:
        return False
    if entry.get("parser_status") in ("stale", "failed"):
        return True
    last = entry.get("last_successful_pull")
    if not last:
        return False
    st = config.settings()["staleness"]
    age_hours = (today - dt.date.fromisoformat(last[:10])).days * 24
    return age_hours > st["fetch_interval_hours"] * st["stale_after_multiple_of_interval"]


def headline_series(averages: pd.DataFrame, contest_id: str) -> pd.DataFrame:
    return averages[(averages["contest_id"] == contest_id) & (averages["round"] == 1)]


def standings(contest: dict, averages: pd.DataFrame, results: pd.DataFrame, as_of: dt.date,
              order: str = "support") -> tuple[pd.DataFrame, dict]:
    """The headline table for a contest on a day: one row per party with its own line, then Others.

    Returns (rows, meta). rows: party_id, short, name, colour, lr_score, average, delta_election,
    delta_window. meta: date, n_polls, n_pollsters, window_days, weighting, flags; {} when no value.
    A party has its own line at the configured minimum average; smaller ones are summed into Others.
    """
    cc = contest["country"]
    s = config.settings()
    series = headline_series(averages, contest["contest_id"])
    series = series[series["date"] <= pd.Timestamp(as_of)]
    if series.empty:
        return pd.DataFrame(), {}
    day = series["date"].max()
    now = series[series["date"] == day].set_index("party_id")["average"]
    before_day = day - pd.Timedelta(days=s["average"]["window_days"])
    before = series[series["date"] == before_day].set_index("party_id")["average"]
    prev_id = previous_contest_id(contest)
    country = config.country(cc)
    seats = country["unit"] == "seats"
    last = (results[results["contest_id"] == prev_id].set_index("party_id")["seats" if seats else "vote_share"].dropna()
            if prev_id else pd.Series(dtype=float))

    floor = s["parties"]["own_line_min_average_pct"]
    if seats:                                              # the same share, expressed in seats of the chamber
        floor = floor * country["chamber_size"] / 100
    own = [p for p, v in now.items() if p != model.OTHERS and v >= floor]
    small = [p for p in now.index if p not in own]
    rows = []
    for p in own:
        d = parties.display(cc, p)
        rows.append(dict(party_id=p, **d, average=float(now[p]),
                         delta_election=float(now[p] - last[p]) if p in last.index else None,
                         delta_window=float(now[p] - before[p]) if p in before.index else None))
    rows.sort(key=lambda r: -r["average"])
    if order == "lr":
        rows = spectrum_order(rows)
    if small:
        d = parties.display(cc, model.OTHERS)
        rows.append(dict(party_id=model.OTHERS, **d, average=float(now[small].sum()),
                         delta_election=None, delta_window=None))
    first = series[series["date"] == day].iloc[0]
    meta = dict(date=day.date(), n_polls=int(first["n_polls"]), n_pollsters=int(first["n_pollsters"]),
                window_days=int(first["window_days"]), weighting=first["weighting"],
                flags=first["flags"] if isinstance(first["flags"], str) else "", folded=len(small) - (model.OTHERS in small))
    return pd.DataFrame(rows), meta


def _place(row: dict) -> float | None:
    """A row's left-right position: its place beside a neighbour if it has one, else its score."""
    for key in ("lr_place", "lr_score"):
        v = row.get(key)
        if v is not None and not pd.isna(v):
            return float(v)
    return None


def spectrum_order(rows: list[dict]) -> list[dict]:
    """Left to right by position. Parties with no position keep their order of support and follow; Others is last."""
    scored = sorted((r for r in rows if _place(r) is not None), key=_place)
    rest = [r for r in rows if r not in scored]
    return scored + [r for r in rest if r.get("party_id") != model.OTHERS] + [r for r in rest if r.get("party_id") == model.OTHERS]


def coalition_totals(contest: dict, averages: pd.DataFrame, as_of: dt.date) -> list[dict]:
    """Each configured coalition's total on the day: the sum of its members' averages.

    Membership is configuration (a judgement entry), never inferred here. A member without an
    average on the day is listed as missing and adds nothing.
    """
    cc = contest["country"]
    series = headline_series(averages, contest["contest_id"])
    series = series[series["date"] <= pd.Timestamp(as_of)]
    if series.empty:
        return []
    now = series[series["date"] == series["date"].max()].set_index("party_id")["average"]
    out = []
    for c in parties.coalitions(cc):
        members = c.get("members") or []
        have = [m for m in members if m in now.index]
        shown = spectrum_order([dict(parties.display(cc, m), party_id=m) for m in have])
        scores = [m["lr_score"] for m in shown if m["lr_score"] is not None]
        out.append({"short": c["short"], "name": c.get("name_en") or c["name"], "colour": c["colour"],
                    "total": float(now[have].sum()), "members": [m["short"] for m in shown],
                    "missing": [parties.display(cc, m)["short"] for m in members if m not in have],
                    # used only to place the coalitions side by side; it is not shown and sums nothing
                    "lr_score": sum(scores) / len(scores) if scores else None, "party_id": c["party_id"]})
    return spectrum_order(out)


def matchup_rows(contest: dict, averages: pd.DataFrame, as_of: dt.date) -> pd.DataFrame:
    """Second-round pairings with a current average, most-polled first."""
    cc = contest["country"]
    second = averages[(averages["contest_id"] == contest["contest_id"]) & (averages["round"] == 2)
                      & (averages["date"] <= pd.Timestamp(as_of))]
    rows = []
    for lineup, g in second.groupby("lineup_id"):
        day = g["date"].max()
        if (pd.Timestamp(as_of) - day).days > 0:
            continue                                        # no poll of this pairing in the window today
        latest = g[g["date"] == day].sort_values("party_id")
        if len(latest) != 2:
            continue
        pair = [dict(parties.display(cc, r.party_id), party_id=r.party_id, average=float(r.average))
                for r in latest.itertuples()]
        a, b = spectrum_order(pair)                          # the candidate further left sits on the left
        rows.append({"label": f"{a['short']} v {b['short']}", "n_polls": int(latest["n_polls"].iloc[0]),
                     **{f"a_{k}": v for k, v in a.items()}, **{f"b_{k}": v for k, v in b.items()}})
    return pd.DataFrame(rows).sort_values(["n_polls", "label"], ascending=[False, True]) if rows else pd.DataFrame()


# --- The river of opinion (Overview) -------------------------------------------------------------
# Defaults for config/settings.yaml `river:`; the settings file wins where it sets a key.
RIVER_DEFAULTS = {
    "min_countries": 8,        # a quarter with fewer countries than this draws no band
    "max_gap_years": 1.5,      # a longer gap between two weekly values gives no value in between
    "thin_below_polls": 3,     # an average of fewer polls than this is marked thin on the Overview
}
RIVER_QUANTILES = (10, 25, 50, 75, 90)
RIVER_START = 1999.5           # the first quarter of the grid: the first survey wave, dated mid-year
RIVER_STEP = 0.25
_TRAIL_YEARS = 0.3             # a line still counts this long after its last value


def river_settings() -> dict:
    return {**RIVER_DEFAULTS, **(config.settings().get("river") or {})}


def year_fraction(day) -> float:
    """A date as a decimal year: 1 July 2024 -> about 2024.5."""
    day = pd.Timestamp(day)
    start, end = pd.Timestamp(day.year, 1, 1), pd.Timestamp(day.year + 1, 1, 1)
    return day.year + (day - start) / (end - start)


def country_lines(weekly: pd.DataFrame, waves: pd.DataFrame, dimension: str, today: dt.date) -> dict[str, list[tuple]]:
    """Each country's line on one view: survey waves until its weekly values begin, then weekly.
    A point is (decimal year, value, is_weekly). Nothing after `today` is used."""
    now = year_fraction(today)
    lines: dict[str, list[tuple]] = {}
    if not weekly.empty and dimension in weekly:
        w = weekly[["country", "date", dimension]].dropna()
        w = w[w["date"] <= pd.Timestamp(today).strftime("%Y-%m-%d")]
        day = pd.to_datetime(w["date"])
        t = day.dt.year + (day.dt.day_of_year - 1) / (365 + day.dt.is_leap_year)
        for cc, g in w.assign(t=t).groupby("country"):
            lines[cc] = [(float(a), float(b), True) for a, b in zip(g["t"], g[dimension])]
    if not waves.empty:
        v = waves[(waves["dimension"] == dimension) & (waves["year"] + 0.5 <= now)].dropna(subset=["centre"])
        for cc, g in v.groupby("country"):
            first = lines[cc][0][0] if cc in lines else float("inf")
            early = [(float(y) + 0.5, float(c), False) for y, c in zip(g["year"], g["centre"]) if y + 0.5 < first]
            lines[cc] = sorted(early) + lines.get(cc, [])
    return {cc: sorted(p) for cc, p in lines.items() if p}


def positions_today(lines: dict[str, list[tuple]]) -> dict[str, float]:
    """A country's position today: its last weekly value. A country with survey waves only has none."""
    return {cc: p[-1][1] for cc, p in lines.items() if p[-1][2]}


def line_value(points: list[tuple], t: float, max_gap: float, times: list[float] | None = None) -> float | None:
    """A line's value at decimal year t, straight between its points. None before it starts, after it
    ends, and inside a gap longer than `max_gap` years between two weekly values. `times` may carry
    the points' years, so a caller reading one line many times builds that list once."""
    if not points or t < points[0][0] - 0.01 or t > points[-1][0] + _TRAIL_YEARS:
        return None
    if t >= points[-1][0] or len(points) == 1:
        return points[-1][1]
    k = max(1, bisect.bisect_left(times if times is not None else [p[0] for p in points], t))
    (t0, v0, w0), (t1, v1, w1) = points[k - 1], points[k]
    if w0 and w1 and t1 - t0 > max_gap:
        return None
    return v0 + (t - t0) / ((t1 - t0) or 1.0) * (v1 - v0)


def weighted_quantile(items: list[tuple[float, float]], q: float) -> float:
    """The q-quantile (0..1) of (value, weight) pairs. Each item sits at the midpoint of its share of
    the total weight; the quantile is linear between neighbours and flat beyond the outer two."""
    s = sorted(items)
    total = sum(w for _, w in s)
    acc, mids = 0.0, []
    for v, w in s:
        mids.append(((acc + w / 2) / total, v))
        acc += w
    if q <= mids[0][0]:
        return mids[0][1]
    for (m0, v0), (m1, v1) in zip(mids, mids[1:]):
        if q <= m1:
            return v0 + (q - m0) / (m1 - m0) * (v1 - v0)
    return mids[-1][1]


def river(lines: dict[str, list[tuple]], weights: dict[str, float], today: dt.date,
          min_countries: int | None = None, max_gap: float | None = None) -> pd.DataFrame:
    """The Europe-wide band on a quarterly grid up to today: columns t, n and q10 .. q90.

    Each quarter takes every country's value from its line, needs at least `min_countries` of them,
    and reads the population-weighted quantiles; each quantile is then smoothed 1-2-1 in time.
    The band shows the spread between countries. It sums nothing and has no sides."""
    s = river_settings()
    min_countries = s["min_countries"] if min_countries is None else min_countries
    max_gap = s["max_gap_years"] if max_gap is None else max_gap
    now = year_fraction(today)
    cols = [f"q{q}" for q in RIVER_QUANTILES]
    times = {cc: [x[0] for x in p] for cc, p in lines.items()}
    rows, t = [], RIVER_START
    while t < now + RIVER_STEP - 0.01:
        tt = min(t, now)
        items = [(v, weights[cc]) for cc, p in lines.items()
                 if cc in weights and (v := line_value(p, tt, max_gap, times[cc])) is not None]
        if len(items) >= min_countries:
            rows.append([tt, len(items)] + [weighted_quantile(items, q / 100) for q in RIVER_QUANTILES])
        t += RIVER_STEP
    raw = pd.DataFrame(rows, columns=["t", "n"] + cols)
    if raw.empty:
        return raw
    out = raw.copy()
    for c in cols:
        before, after = raw[c].shift(1).fillna(raw[c]), raw[c].shift(-1).fillna(raw[c])
        out[c] = (before + 2 * raw[c] + after) / 4
    return out
