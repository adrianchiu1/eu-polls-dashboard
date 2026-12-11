"""The river's configuration: tables from config/river.yaml, thresholds from config/settings.yaml."""
from __future__ import annotations

from pathlib import Path

from pipeline import config

DATA = config.ROOT / "data"
HISTORY = DATA / "history"
TREND = config.CONFIG / "ches_trend.csv"        # written by tools/fetch_ches_trend.py; not in the repository


def river() -> dict:
    return config.river()


def settings() -> dict:
    return config.settings()["river"]


def countries() -> list[str]:
    """Countries with a river line: those with past cycles to read and a live contest to continue them."""
    r = river()
    return sorted(cc for cc, h in r["history"].items() if h["cycles"] and cc in r["live"])


def history_path(cc: str, folder: Path = HISTORY) -> Path:
    return folder / f"polls_{cc}.csv.gz"
