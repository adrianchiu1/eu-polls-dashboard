#!/usr/bin/env python3
"""Download the Chapel Hill trend file and write the extract the river of opinion reads.

Usage:  python tools/fetch_ches_trend.py [--cache <dir>] [--out config/ches_trend.csv]
The address and the file's SHA-256 are pinned in config/river.yaml (`ches`). The extract keeps our
countries and the columns listed there, rounded to three decimals. It is not committed: the survey's
file is not redistributed from this repository.

Fail closed: a failed download or a hash that does not match exits 1 and writes nothing.
With --cache, a copy already in that folder under its hash is used instead of the network.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.adapters import base  # noqa: E402
from pipeline.river import conf  # noqa: E402


def extract(raw: bytes, ches: dict) -> str:
    """The trimmed CSV text: our countries, the configured columns, three decimals."""
    t = pd.read_csv(io.BytesIO(raw), low_memory=False)
    t = t[t["country"].isin(ches["countries"].values())][ches["columns"]]
    return t.round(3).to_csv(index=False, lineterminator="\n")


def source(ches: dict, cache: Path | None) -> bytes:
    """The full file, hash-checked. Raises AdapterError when it cannot be had or is not the pinned file."""
    cached = cache / f"{ches['sha256']}.csv" if cache else None
    if cached and cached.exists() and hashlib.sha256(cached.read_bytes()).hexdigest() == ches["sha256"]:
        return cached.read_bytes()
    raw = base.get(base.session(), ches["url"]).content
    got = hashlib.sha256(raw).hexdigest()
    if got != ches["sha256"]:
        raise base.AdapterError(f"{ches['url']}: sha256 {got} is not the pinned {ches['sha256']}")
    if cached:
        cache.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(raw)
    return raw


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", type=Path, help="folder holding the downloaded file under <sha256>.csv")
    ap.add_argument("--out", type=Path, default=conf.TREND)
    a = ap.parse_args(argv)
    ches = conf.river()["ches"]
    try:
        text = extract(source(ches, a.cache), ches)
    except (base.AdapterError, KeyError, ValueError) as exc:
        print(f"trend file not written: {exc}", file=sys.stderr)
        return 1
    a.out.write_text(text, encoding="utf-8")
    print(f"{a.out}: {text.count(chr(10)) - 1} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
