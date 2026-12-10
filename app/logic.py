"""What a country tab shows, worked out from configuration and data. No drawing happens here."""
from __future__ import annotations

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


def _centre(values: pd.Series, scores: dict) -> tuple[float | None, float]:
    """Support-weighted mean left-right score of the rated parties, and the share of support they hold (0-100)."""
    values = values[values > 0]
    rated = values[[p for p in values.index if scores.get(p) is not None]]
    total = float(values.sum())
    if rated.empty or total <= 0:
        return None, 0.0
    return float(sum(v * scores[p] for p, v in rated.items()) / rated.sum()), 100 * float(rated.sum()) / total


def centre_of_gravity(cc: str, series: pd.DataFrame, last: pd.Series) -> dict | None:
    """Where support sits on the left-right scale: the mean score of the rated parties, weighted by support.

    series: date, party_id, average (one contest, first round). last: the previous result by party id.
    Parties with a survey score count with it. A party with no score but a place beside a neighbour
    counts at the midpoint of its rated neighbours' scores. Unplaced parties and Others are left out. Nothing is summed into a left or a right side. A day counts only when rated
    parties hold the configured minimum share of support, and so does the election marker.
    Returns now, coverage, date, line (date, centre), election, election_coverage, change; None when
    the latest day falls short.
    """
    if series.empty:
        return None
    minimum = config.settings()["spectrum"]["centre_min_coverage_pct"]
    ids = set(series["party_id"]) | set(last.index)
    shown = {p: parties.display(cc, p) for p in ids if p != model.OTHERS}
    borrowed = {p for p, d in shown.items() if d["lr_score"] is None and d["lr_borrowed"] is not None}
    scores = {p: d["lr_score"] if d["lr_score"] is not None else d["lr_borrowed"] for p, d in shown.items()}
    wide = series[series["average"] > 0].pivot_table(index="date", columns="party_id", values="average", aggfunc="first")
    rated = wide[[p for p in wide.columns if scores.get(p) is not None]]
    weight = rated.sum(axis=1)
    cover = 100 * weight / wide.sum(axis=1)
    centre = rated.mul(pd.Series({p: scores[p] for p in rated.columns}), axis=1).sum(axis=1) / weight
    line = pd.DataFrame({"date": wide.index, "centre": centre.where(cover >= minimum).values,
                         "coverage": cover.values}).sort_values("date")
    latest = line.iloc[-1]
    if latest["centre"] is None or pd.isna(latest["centre"]):
        return None
    election, election_cover = _centre(last, scores) if len(last) else (None, 0.0)
    if election_cover < minimum:
        election = None
    return dict(now=float(latest["centre"]), coverage=float(latest["coverage"]), date=latest["date"].date(),
                line=line[["date", "centre"]], election=election,
                borrowed=[shown[p]["short"] for p in wide.columns if p in borrowed and pd.notna(wide[p].iloc[-1])], election_coverage=election_cover,
                change=float(latest["centre"]) - election if election is not None else None)
