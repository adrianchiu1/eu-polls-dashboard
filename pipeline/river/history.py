"""Past-cycle polls for the river of opinion, read from Wikipedia's polling articles at pinned revisions.

Usage:  python -m pipeline.river.history [--country CC ...] [--cache <dir>] [--out <dir>]
Re-fetches every pinned revision in config/river.yaml (or reads it from the cache folder) and rebuilds
data/history/polls_<CC>.csv.gz. The revisions are pinned, so the output is the same on every run; it is
not part of the weekly job. It reuses the pipeline's table reader but has its own label maps
(config/river.yaml, `history`), because past cycles need parties that the live configuration does not carry.
Fail closed: a country in which an article cannot be fetched, or no poll is read, is not rewritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import re
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline.adapters import base, wikipedia, wikitable
from pipeline.river import conf

COLUMNS = ["country", "cycle", "poll", "date", "pollster", "sample", "party", "value", "revision"]
FETCH_PAUSE_SECONDS = 3          # between article requests, to stay a polite client
DATE_WORDS = ("fieldworkdate", "datesconducted", "dateconducted", "date", "fieldwork", "dates", "surveyenddate", "lastdateofpolling", "datesofpolling",
              "fieldworkperiod", "enddate", "datereleased")
FIRM_WORDS = ("pollingfirm", "pollster", "pollingorganisation", "pollingorganization", "pollsterclient", "pollingfirmclient",
              "pollingorganisationclient", "institute", "firm", "pollingagency", "agency", "pollsource")
SAMPLE_WORDS = ("samplesize", "sample")
SKIP_SECTIONS = ("seat", "projection", "scotland", "wales", "london", "northern ireland", "region", "constituenc", "state",
                 "leader", "chancellor", "preferred", "approval", "sub-national", "subnational", "ethnic", "demographic",
                 "by-election", "exit poll", "hypothetical", "scenario", "coalition", "faroe", "greenland", "second round", "runoff", "primary", "primaries")


MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}


def loose_date(text: str, state: dict) -> dt.date | None:
    """Dates the pipeline's reader does not take: ISO, 'October 7, 2011', 'June 17' and 'December 2009'.

    Without a year in the cell, rows are taken to run from newest to oldest: the year steps back when the month jumps up.
    """
    text = re.sub(r"\[.*?\]", "", text or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})\s*$", text)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(?:\d{1,2}\s*[–-]\s*)?(\d{1,2})(?:,?\s+(\d{4}))?\s*$", text)
    day = None
    if m and m[1].lower() in MONTHS:
        month, day, year = MONTHS[m[1].lower()], int(m[2]), int(m[3]) if m[3] else None
    else:
        m = re.search(r"([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})\s*$", text)
        if not m or m[1].lower() not in MONTHS:
            return None
        month, day, year = MONTHS[m[1].lower()], 15, int(m[2])
    if year is None:
        if state.get("month") is not None and month > state["month"] + 1:
            state["year"] -= 1
        year = state["year"]
    state["month"], state["year"] = month, year
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def norm(text: str) -> str:
    text = re.sub(r"\[.*?\]", "", text or "").lower().replace("ü", "u")
    return re.sub(r"[^a-z0-9]", "", text)


def fetch(revision: int, cache: Path | None, http=None) -> str:
    """The reduced HTML of one pinned revision, from the cache folder when it is there."""
    path = cache / f"{revision}.html.gz" if cache else None
    if path and path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return fh.read()
    html = wikipedia.fetch_html(str(revision), http or base.session())
    if path:
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(html)
    time.sleep(FETCH_PAUSE_SECONDS)
    return html


def read(cc: str, cycle: dict, html: str) -> list[dict]:
    """Every national voting-intention poll of one cycle, one row per poll and track."""
    r = conf.river()
    labels_for, seats = r["history"][cc]["labels"], r["seats"].get(cc)
    year, lo, hi = cycle["key"], cycle["previous"], cycle["election"]
    rows = []
    for ti, table in enumerate(wikitable.tables(html)):
        where = " ".join(table.path).lower()
        skip = [w for w in SKIP_SECTIONS if not (seats and w in ("seat", "projection"))]
        if any(w in where for w in skip):          # not a national voting-intention table
            continue
        roles: dict[int, str] = {}
        for c in range(table.width):
            cell = table.leaf(c)
            labels = [norm(cell.text)] + [norm(x) for x in cell.links] if cell else []
            for label in labels:
                if label in DATE_WORDS:
                    roles[c] = "date"
                elif label in FIRM_WORDS or label.startswith(("pollster", "pollingfirm", "pollingorgani")):
                    roles[c] = "firm"
                elif label in SAMPLE_WORDS:
                    roles[c] = "sample"
                elif label in labels_for:
                    roles[c] = labels_for[label]
                if c in roles:
                    break
        parties = {c: role for c, role in roles.items() if role not in ("date", "firm", "sample")}
        date_col = next((c for c, role in roles.items() if role == "date"), None)
        firm_col = next((c for c, role in roles.items() if role == "firm"), None)
        if date_col is None or firm_col is None or len(set(parties.values())) < 3:
            continue
        body = table.body()
        texts = [(row[date_col].text if date_col < len(row) and row[date_col] else "") for row in body]
        years = wikipedia.infer_years(texts, wikipedia._heading_year(table.path), hi.year)
        sample_col = next((c for c, role in roles.items() if role == "sample"), None)
        state = dict(year=wikipedia._heading_year(table.path) or hi.year, month=None)
        for ri, (row, text, y) in enumerate(zip(body, texts, years)):
            got = wikipedia.parse_dates(text, y)
            if got is None and (day := loose_date(text, state)):
                got = (day, day)
            firm = re.sub(r"\[.*?\]", "", row[firm_col].text).strip() if firm_col < len(row) and row[firm_col] else ""
            if got is None or not firm or not lo < got[1] <= hi:
                continue
            if any(w in firm.lower() for w in ("election", "result")):
                continue
            values = {}
            for c, party in parties.items():
                v = wikipedia.parse_value(row[c].text) if c < len(row) and row[c] else None
                if v is not None and party not in values:
                    values[party] = v
            if seats and sum(values.values()) > 110:          # a seat table, not a vote-share one
                values = {k: round(v * 100 / seats, 2) for k, v in values.items()}
            if len(values) < 3 or not 50 <= sum(values.values()) <= 101:
                continue
            n = (wikipedia.parse_sample(row[sample_col].text)
                 if sample_col is not None and sample_col < len(row) and row[sample_col] else None)
            firm = re.split(r"\s*/\s*", firm)[0].strip()
            for party, v in values.items():
                rows.append(dict(country=cc, cycle=year, poll=f"{cc}{year}-{ti}-{ri}", date=got[1].isoformat(), pollster=firm,
                                 sample=n or "", party=party, value=v, revision=cycle["revision"]))
    return rows


def country_rows(cc: str, cache: Path | None = None, http=None) -> list[dict]:
    """All of a country's cycles in configured order. Raises AdapterError when an article cannot be fetched
    or the country yields nothing; a single cycle may be empty (Finland's 2011 article has no usable table)."""
    rows = []
    for cycle in conf.river()["history"][cc]["cycles"]:
        got = read(cc, cycle, fetch(cycle["revision"], cache, http))
        print(cc, cycle["key"], len({row["poll"] for row in got}), "polls", sorted({row["party"] for row in got}),
              min((row["date"] for row in got), default="-"), max((row["date"] for row in got), default="-"))
        rows += got
    if not rows:
        raise base.AdapterError(f"{cc}: no poll read from any cycle")
    return rows


def write(path: Path, rows: list[dict]) -> None:
    """Gzipped CSV with no timestamp in it, so the same rows always give the same bytes."""
    frame = pd.DataFrame(rows, columns=COLUMNS).astype({"sample": object})
    frame.to_csv(path, index=False, lineterminator="\n", compression={"method": "gzip", "mtime": 0})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--country", nargs="*", choices=conf.countries(), help="only these (default: all)")
    ap.add_argument("--cache", type=Path, help="folder of <revision>.html.gz; read when present, filled when not")
    ap.add_argument("--out", type=Path, default=conf.HISTORY)
    a = ap.parse_args(argv)
    if a.cache:
        a.cache.mkdir(parents=True, exist_ok=True)
    a.out.mkdir(parents=True, exist_ok=True)
    http, failed = base.session(), []
    for cc in a.country or conf.countries():
        try:
            rows = country_rows(cc, a.cache, http)
        except base.AdapterError as exc:          # keep the country's last good file
            print(f"{cc}: kept as it was: {exc}", file=sys.stderr)
            failed.append(cc)
            continue
        write(conf.history_path(cc, a.out), rows)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
