"""Read data/ for the app. One country at a time; a file is re-read only when it changes on disk."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from pipeline import model

DATA = model.DATA


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@lru_cache(maxsize=8)
def _csv(path: str, mtime: float, kind: str) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        cols = {"polls": model.POLL_COLUMNS, "averages": model.AVERAGE_COLUMNS,
                "weights": model.WEIGHT_COLUMNS, "results": model.RESULT_COLUMNS}[kind]
        return pd.DataFrame(columns=cols)
    df = pd.read_csv(p, keep_default_na=False, na_values=[""], dtype={"poll_id": str, "source_rev": str, "flags": str})
    if "flags" in df:
        df["flags"] = df["flags"].fillna("")
    for col in ("fieldwork_start", "fieldwork_end", "date"):
        if col in df:
            df[col] = pd.to_datetime(df[col])
    return df


def polls(country: str, data_dir: Path = DATA) -> pd.DataFrame:
    path = data_dir / f"polls_{country}.csv"
    return _csv(str(path), _mtime(path), "polls")


def averages(country: str, data_dir: Path = DATA) -> pd.DataFrame:
    path = data_dir / f"averages_{country}.csv"
    return _csv(str(path), _mtime(path), "averages")


def weights(data_dir: Path = DATA) -> pd.DataFrame:
    path = data_dir / "pollster_weights.csv"
    return _csv(str(path), _mtime(path), "weights")


def results(data_dir: Path = DATA) -> pd.DataFrame:
    path = data_dir / "results.csv"
    return _csv(str(path), _mtime(path), "results")


@lru_cache(maxsize=2)
def _quality(path: str, mtime: float) -> dict:
    p = Path(path)
    if not p.exists():
        return {"data_as_of": None, "contests": {}}
    return json.loads(p.read_text(encoding="utf-8"))


def review_queue(data_dir: Path = DATA) -> list[dict]:
    """Triggers fired by the last daily scan; empty before the first one."""
    path = data_dir / "review_queue.json"
    return list(_quality(str(path), _mtime(path))) if path.exists() else []


def quality(data_dir: Path = DATA) -> dict:
    path = data_dir / "quality.json"
    return _quality(str(path), _mtime(path))


@lru_cache(maxsize=4)
def _plain_csv(path: str, mtime: float) -> pd.DataFrame:
    p = Path(path)
    return pd.read_csv(p) if p.exists() else pd.DataFrame()


def river_weekly(data_dir: Path = DATA) -> pd.DataFrame:
    """Each country's weekly position on every view of the river; empty when the file is missing."""
    path = data_dir / "river_weekly.csv"
    return _plain_csv(str(path), _mtime(path))


def river_waves(data_dir: Path = DATA) -> pd.DataFrame:
    """Each country's position at each survey wave; empty when the file is missing."""
    path = data_dir / "river_waves.csv"
    return _plain_csv(str(path), _mtime(path))


def averages_uncached(country: str, data_dir: Path = DATA) -> pd.DataFrame:
    """One country's averages read straight from disk, leaving the open country's cached files alone.
    For callers that keep their own cache over several countries (the Overview's standings table)."""
    return _csv.__wrapped__(str(data_dir / f"averages_{country}.csv"), 0.0, "averages")


def mtimes(data_dir: Path, names: list[str]) -> tuple:
    """Modification times of the named files in data/, as a cache key."""
    return tuple(_mtime(data_dir / n) for n in names)
