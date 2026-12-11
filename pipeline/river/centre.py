"""Turn fitted party tracks into a country's weekly centre of gravity on every issue dimension.

The party tracks do not depend on the issue, so one set of fits serves all dimensions. Nothing here
needs Stan: `weekly` takes the posterior draws as arrays.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from pipeline.river import conf
from pipeline.river.dimensions import DIMENSIONS, scored

Track = tuple[str, int, np.ndarray]        # track name, its first week counted from the origin, draws x weeks of support


def track_scores(trend: pd.DataFrame, key: str, cc: str) -> dict[str, dict[int, float]]:
    """Score of each of a country's tracks at each survey wave on one dimension; joint tracks are vote-weighted."""
    r = conf.river()
    t = trend.assign(score=scored(trend, key)).dropna(subset=["score"])
    g = t[t["country"] == r["ches"]["countries"][cc]]
    out = {}
    for track, members in r["score_names"].get(cc, {}).items():
        by_year = {}
        for year, w in g[g["party"].isin(members)].groupby("year"):
            weight = w["vote"].fillna(0)
            by_year[int(year)] = float(np.average(w["score"], weights=weight) if weight.sum() > 0 else w["score"].mean())
        out[track] = by_year
    return out


def all_scores(trend: pd.DataFrame, cc: str) -> dict[str, dict[str, dict[int, float]]]:
    """dimension -> track -> wave year -> score."""
    return {key: track_scores(trend, key, cc) for key in DIMENSIONS}


def score_at(by_year: dict, when: np.ndarray) -> np.ndarray:
    """Linear between survey waves (dated mid-year), flat before the first and after the last."""
    years = sorted(by_year)
    return np.interp(when, [y + 0.5 for y in years], [by_year[y] for y in years])


def weekly(origin: pd.Timestamp, tracks: list[Track], scores: dict[str, dict[str, dict[int, float]]],
           s: dict | None = None) -> list[dict]:
    """One row per week with a value on any dimension: {date, <dimension>: [centre, low, high] or None}.

    A week has no value on a dimension when the tracks present add up to a hole (see `hole_fraction`),
    when too little of the support carries a score, or before the country's first survey wave.
    """
    s = s or conf.settings()
    n = tracks[0][2].shape[0]
    total = max(first + share.shape[1] for _, first, share in tracks)
    dates = origin + pd.to_timedelta(np.arange(total) * 7, unit="D")
    when = (dates.year + (dates.day_of_year - 1) / 365.25).to_numpy()
    everyone = np.zeros((n, total))
    for _, first, share in tracks:
        everyone[:, first:first + share.shape[1]] += np.clip(share, 0, None)
    present = pd.Series(np.median(everyone, axis=0))
    norm = present.rolling(s["hole_window_weeks"], center=True, min_periods=1).median()
    whole = (present >= s["hole_fraction"] * norm).to_numpy()
    rows = [dict(date=d.date().isoformat(), **{key: None for key in scores}) for d in dates]
    for key, sc in scores.items():
        if not any(sc.values()):
            continue
        num, den = np.zeros((n, total)), np.zeros((n, total))
        for party, first, share in tracks:
            by_year = sc.get(party)
            if by_year:
                span = slice(first, first + share.shape[1])
                share = np.clip(share, 0, None)
                known = when[span] >= min(by_year) + 0.5 - s["score_lead_years"]     # no score until shortly before its first wave
                num[:, span] += share * score_at(by_year, when[span]) * known
                den[:, span] += share * known
        with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # weeks with nothing scored are all-NaN, and dropped below
            lo, mid, hi = np.nanpercentile(num / den, [s["interval_low_pct"], 50, s["interval_high_pct"]], axis=0)
        cover = 100 * np.median(den, axis=0) / np.maximum(present.to_numpy(), 1e-9)
        first_wave = min(min(v) for v in sc.values() if v)
        keep = whole & (cover >= s["coverage_min_pct"]) & (when >= first_wave) & np.isfinite(mid)
        for i in np.flatnonzero(keep):
            rows[i][key] = [round(float(mid[i]), 3), round(float(lo[i]), 3), round(float(hi[i]), 3)]
    return [r for r in rows if any(r[key] is not None for key in scores)]
