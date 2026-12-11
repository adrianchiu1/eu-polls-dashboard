"""The issue dimensions the river can be drawn on, each re-centred to -5 (left end) .. +5 (right end)."""
from __future__ import annotations

import pandas as pd

from pipeline.river import conf

TRANSFORMS = {"minus5": lambda s: s - 5, "eu": lambda s: (4 - s) * 5 / 3}       # named in config/river.yaml

# key -> (label, survey column, label of the -5 end, label of the +5 end, transform to -5..+5)
DIMENSIONS = {key: (d["label"], d["column"], d["low"], d["high"], TRANSFORMS[d["transform"]])
              for key, d in conf.river()["dimensions"].items()}


def scored(trend: pd.DataFrame, key: str) -> pd.Series:
    """The dimension's score for every party-wave row of the trend file, on -5..+5 (NaN where not asked)."""
    _, column, _, _, f = DIMENSIONS[key]
    return f(trend[column])
