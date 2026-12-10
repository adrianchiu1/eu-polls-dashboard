"""Each country's centre of gravity at every survey wave, for every issue dimension.

Usage:  python -m research.river.waves <CHES trend csv> <out json>
"""
from __future__ import annotations

import json
import sys

import pandas as pd

from research.river.dimensions import DIMENSIONS, scored

CHES_COUNTRY = {1: "BE", 2: "DK", 3: "DE", 4: "GR", 5: "ES", 6: "FR", 7: "IE", 8: "IT", 10: "NL", 11: "UK", 12: "PT", 13: "AT",
                14: "FI", 16: "SE", 21: "CZ", 23: "HU", 26: "PL"}


def main(trend_csv: str, out: str) -> None:
    t = pd.read_csv(trend_csv, low_memory=False)
    t = t[t["country"].isin(CHES_COUNTRY)].assign(cc=lambda d: d["country"].map(CHES_COUNTRY))
    result = {}
    for key in DIMENSIONS:
        rows = t.assign(score=scored(t, key)).dropna(subset=["vote", "score"])
        series = {}
        for (cc, year), g in rows.groupby(["cc", "year"]):
            cover = float(g["vote"].sum())
            if cover < 60:                                   # too little of the vote has a score on this issue
                continue
            series.setdefault(cc, []).append(dict(year=int(year), centre=round(float((g["vote"] * g["score"]).sum() / cover), 3),
                                                  coverage=round(cover, 1), election=int(g["electionyear"].mode().iloc[0])))
        result[key] = series
        print(key, {cc: len(v) for cc, v in series.items()})
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh)


if __name__ == "__main__":
    main(*sys.argv[1:3])
