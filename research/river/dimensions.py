"""The issue dimensions the river can be drawn on, each re-centred to -5 (left end) .. +5 (right end)."""
from __future__ import annotations

import pandas as pd

# key -> (label, survey column, label of the -5 end, label of the +5 end, transform to -5..+5)
DIMENSIONS = {
    "overall": ("Overall left-right", "lrgen", "left", "right", lambda s: s - 5),
    "economy": ("Economy", "lrecon", "state and redistribution", "market and low tax", lambda s: s - 5),
    "social": ("Social values", "galtan", "liberal", "traditional", lambda s: s - 5),
    "immigration": ("Immigration", "immigrate_policy", "open", "restrictive", lambda s: s - 5),
    "eu": ("EU integration", "eu_position", "for integration", "against integration", lambda s: (4 - s) * 5 / 3),
}


def scored(trend: pd.DataFrame, key: str) -> pd.Series:
    """The dimension's score for every party-wave row of the trend file, on -5..+5 (NaN where not asked)."""
    _, column, _, _, f = DIMENSIONS[key]
    return f(trend[column])
