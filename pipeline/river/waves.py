"""Each country's centre of gravity at every survey wave, for every issue dimension (data/river_waves.csv).

Usage:  python -m pipeline.river.waves [out csv]
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pandas as pd

from pipeline.river import conf
from pipeline.river.dimensions import DIMENSIONS, scored

COLUMNS = ["dimension", "country", "year", "centre", "coverage", "election"]


def rows(trend: pd.DataFrame, s: dict | None = None) -> list[dict]:
    """One row per dimension, country and wave in which enough of the vote has a score on that dimension."""
    s = s or conf.settings()
    codes = {n: cc for cc, n in conf.river()["ches"]["countries"].items()}
    t = trend[trend["country"].isin(codes)].assign(cc=lambda d: d["country"].map(codes))
    out = []
    for key in DIMENSIONS:
        scored_rows = t.assign(score=scored(t, key)).dropna(subset=["vote", "score"])
        for (cc, year), g in scored_rows.groupby(["cc", "year"]):
            cover = float(g["vote"].sum())
            if cover < s["wave_coverage_min_pct"]:           # too little of the vote has a score on this issue
                continue
            out.append(dict(dimension=key, country=cc, year=int(year),
                            centre=round(float((g["vote"] * g["score"]).sum() / cover), 3),
                            coverage=round(cover, 1), election=int(g["electionyear"].mode().iloc[0])))
    return out


def write(path: Path, trend: pd.DataFrame) -> int:
    got = rows(trend)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(got)
    return len(got)


if __name__ == "__main__":
    print(write(Path(sys.argv[1]) if len(sys.argv) > 1 else conf.DATA / "river_waves.csv", pd.read_csv(conf.TREND)), "rows")
