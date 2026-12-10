"""Turn the fitted party tracks into each country's weekly centre of gravity on every issue dimension.

The party tracks do not depend on the issue, so one set of fits serves all dimensions.
Usage:  python -m research.river.centre <historical polls csv> <CHES trend csv> <fits dir> <out json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.river import fit as F
from research.river.dimensions import DIMENSIONS, scored

CHAINS = 4
HOLE, HOLE_WINDOW = 0.85, 105      # a week is dropped when the tracks present add up to under 85% of their two-year norm


def track_scores(trend: pd.DataFrame, key: str) -> dict:
    """Score of each track at each survey wave on one dimension; joint tracks are vote-weighted."""
    t = trend.assign(score=scored(trend, key)).dropna(subset=["score"])
    out = {}
    for cc, names in F.SCORE_NAMES.items():
        g = t[t["country"] == F.CHES_COUNTRY[cc]]
        for track, members in names.items():
            by_year = {}
            for year, w in g[g["party"].isin(members)].groupby("year"):
                weight = w["vote"].fillna(0)
                by_year[int(year)] = float(np.average(w["score"], weights=weight) if weight.sum() > 0 else w["score"].mean())
            out[(cc, track)] = by_year
    return out


def draws(fits: Path, cc: str, party: str) -> np.ndarray:
    import cmdstanpy

    folder = fits / f"{cc}-{party.replace('/', '_')}"
    if (folder / "best.txt").exists():          # the run the fitting step kept
        files = [folder / name for name in (folder / "best.txt").read_text().split()]
    else:
        files = sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime)[-CHAINS:]      # the latest run only
    theta = cmdstanpy.from_csv([str(f) for f in files]).stan_variable("theta")
    return np.clip(theta[np.linspace(0, len(theta) - 1, F.DRAWS).astype(int)], 0, None)


def main(history_csv: str, trend_csv: str, fits_dir: str, out: str) -> None:
    allpolls, trend, fits = F.polls(history_csv), pd.read_csv(trend_csv, low_memory=False), Path(fits_dir)
    result = {key: {} for key in DIMENSIONS}
    for cc, g in allpolls.groupby("country"):
        origin = g["date"].min().normalize()
        tracks = []
        for party, frame in g.groupby("party"):
            if len(frame) >= F.MIN_READINGS and (fits / f"{cc}-{party.replace('/', '_')}").exists():
                weeks = ((frame["date"] - origin).dt.days // 7).to_numpy()
                tracks.append((party, int(weeks.min()), draws(fits, cc, party)))
        total = max(first + share.shape[1] for _, first, share in tracks)
        dates = origin + pd.to_timedelta(np.arange(total) * 7, unit="D")
        when = (dates.year + (dates.day_of_year - 1) / 365.25).to_numpy()
        for key in DIMENSIONS:
            sc = track_scores(trend, key)
            num, den, everyone = np.zeros((F.DRAWS, total)), np.zeros((F.DRAWS, total)), np.zeros((F.DRAWS, total))
            for party, first, share in tracks:
                span = slice(first, first + share.shape[1])
                everyone[:, span] += share
                if sc.get((cc, party)):
                    by_year = sc[(cc, party)]
                    known = when[span] >= min(by_year) + 0.5 - 4          # no score until shortly before its first wave
                    num[:, span] += share * F.score_at(by_year, when[span]) * known
                    den[:, span] += share * known
            with np.errstate(invalid="ignore", divide="ignore"):
                centre = num / den
            lo, mid, hi = np.nanpercentile(centre, [10, 50, 90], axis=0)
            cover = 100 * np.median(den, axis=0) / np.maximum(np.median(everyone, axis=0), 1e-9)
            present = pd.Series(np.median(everyone, axis=0))
            whole = (present >= HOLE * present.rolling(HOLE_WINDOW, center=True, min_periods=1).median()).to_numpy()
            first_wave = min(min(v) for (c, _), v in sc.items() if c == cc and v)
            result[key][cc] = [dict(date=d.date().isoformat(), centre=round(float(m), 3), lo=round(float(a), 3), hi=round(float(b), 3))
                               for d, m, a, b, c, w, ok in zip(dates, mid, lo, hi, cover, when, whole)
                               if ok and c >= 80 and w >= first_wave and np.isfinite(m)]
            print(cc, key, len(result[key][cc]), "weeks", result[key][cc][0]["date"], "to", result[key][cc][-1]["date"],
                  "latest", result[key][cc][-1]["centre"])
    Path(out).write_text(json.dumps(result))


if __name__ == "__main__":
    main(*sys.argv[1:5])
