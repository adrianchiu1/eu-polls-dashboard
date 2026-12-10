"""Historical polls for the river-of-opinion pilot, read from Wikipedia's past-cycle polling articles.

Research code, outside the dashboard's pipeline: it reuses the pipeline's table reader but has its own
small label maps, because past cycles need parties that the live configuration does not carry.
Usage:  python -m research.river.history_polls <cache dir> <out csv>
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import re
import sys
import time
from pathlib import Path

from pipeline.adapters import base, wikipedia, wikitable

# article title -> pinned revision, per country and election year
ARTICLES = {
    "DE": {2013: 1386071895, 2017: 1386155945, 2021: 1389897137, 2025: 1389147806},
    "UK": {2005: 1360328940, 2010: 1378009101, 2015: 1373535755, 2017: 1369302253, 2019: 1374586459,
           2024: 1389201805},
}
PREVIOUS = {"DE": {2013: "2009-09-27", 2017: "2013-09-22", 2021: "2017-09-24", 2025: "2021-09-26"},
            "UK": {2005: "2001-06-07", 2010: "2005-05-05", 2015: "2010-05-06", 2017: "2015-05-07",
                   2019: "2017-06-08", 2024: "2019-12-12"}}
ELECTION = {"DE": {2013: "2013-09-22", 2017: "2017-09-24", 2021: "2021-09-26", 2025: "2025-02-23"},
            "UK": {2005: "2005-05-05", 2010: "2010-05-06", 2015: "2015-05-07", 2017: "2017-06-08",
                   2019: "2019-12-12", 2024: "2024-07-04"}}

# header label (normalised) -> the party's abbreviation in the Chapel Hill trend file
LABELS = {
    "DE": {"union": "CDU/CSU", "cducsu": "CDU/CSU", "spd": "SPD", "fdp": "FDP", "grune": "GRUNEN", "grüne": "GRUNEN",
           "grunen": "GRUNEN", "greens": "GRUNEN", "linke": "LINKE", "left": "LINKE", "dielinke": "LINKE",
           "afd": "AfD", "piraten": "Piraten", "pirates": "Piraten", "bsw": "BSW", "fw": "FW", "freiewahler": "FW"},
    "UK": {"con": "CONS", "lab": "LAB", "libdem": "LIBDEM", "ld": "LIBDEM", "libdems": "LIBDEM", "snp": "SNP",
           "plaid": "PLAID", "pc": "PLAID", "plaidcymru": "PLAID", "ukip": "UKIP", "green": "GREEN", "grn": "GREEN",
           "greens": "GREEN", "brexit": "BREXIT", "brx": "BREXIT", "bxp": "BREXIT", "reform": "BREXIT", "ref": "BREXIT",
           "reformuk": "BREXIT", "bnp": "BNP"},
}
DATE_WORDS = ("fieldworkdate", "datesconducted", "dateconducted", "date", "fieldwork", "dates", "surveyenddate")
FIRM_WORDS = ("pollingfirm", "pollster", "pollingorganisation", "pollingorganization", "pollsterclient", "pollingfirmclient",
              "pollingorganisationclient", "institute", "firm")
SAMPLE_WORDS = ("samplesize", "sample")
SKIP_SECTIONS = ("seat", "projection", "scotland", "wales", "london", "northern ireland", "region", "constituenc", "state",
                 "leader", "chancellor", "preferred", "approval", "sub-national", "subnational", "ethnic", "demographic",
                 "by-election", "exit poll", "hypothetical", "scenario", "coalition")


def norm(text: str) -> str:
    text = re.sub(r"\[.*?\]", "", text or "").lower().replace("ü", "u")
    return re.sub(r"[^a-z0-9]", "", text)


def fetch(revision: int, cache: Path) -> str:
    path = cache / f"{revision}.html.gz"
    if not path.exists():
        html = wikitable.reduce(wikipedia.fetch_html(str(revision), base.session()))
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(html)
        time.sleep(3)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return fh.read()


def read(cc: str, year: int, html: str) -> list[dict]:
    lo, hi = dt.date.fromisoformat(PREVIOUS[cc][year]), dt.date.fromisoformat(ELECTION[cc][year])
    rows = []
    for ti, table in enumerate(wikitable.tables(html)):
        where = " ".join(table.path).lower()
        if any(w in where for w in SKIP_SECTIONS):          # not a national voting-intention table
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
                elif label in LABELS[cc]:
                    roles[c] = LABELS[cc][label]
                if c in roles:
                    break
        parties = {c: r for c, r in roles.items() if r not in ("date", "firm", "sample")}
        date_col = next((c for c, r in roles.items() if r == "date"), None)
        firm_col = next((c for c, r in roles.items() if r == "firm"), None)
        if date_col is None or firm_col is None or len(set(parties.values())) < 3:
            continue
        body = table.body()
        texts = [(r[date_col].text if date_col < len(r) and r[date_col] else "") for r in body]
        years = wikipedia.infer_years(texts, wikipedia._heading_year(table.path), hi.year)
        sample_col = next((c for c, r in roles.items() if r == "sample"), None)
        for ri, (r, text, y) in enumerate(zip(body, texts, years)):
            got = wikipedia.parse_dates(text, y)
            firm = re.sub(r"\[.*?\]", "", r[firm_col].text).strip() if firm_col < len(r) and r[firm_col] else ""
            if got is None or not firm or not lo < got[1] <= hi:
                continue
            if any(w in firm.lower() for w in ("election", "result")):
                continue
            values = {}
            for c, party in parties.items():
                v = wikipedia.parse_value(r[c].text) if c < len(r) and r[c] else None
                if v is not None and party not in values:
                    values[party] = v
            if len(values) < 3 or not 50 <= sum(values.values()) <= 101:
                continue
            n = wikipedia.parse_sample(r[sample_col].text) if sample_col is not None and sample_col < len(r) and r[sample_col] else None
            firm = re.split(r"\s*/\s*", firm)[0].strip()
            for party, v in values.items():
                rows.append(dict(country=cc, cycle=year, poll=f"{cc}{year}-{ti}-{ri}", date=got[1].isoformat(), pollster=firm,
                                 sample=n or "", party=party, value=v, revision=ARTICLES[cc][year]))
    return rows


def main(cache: str, out: str) -> None:
    cache_dir = Path(cache)
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for cc, cycles in ARTICLES.items():
        for year, revision in cycles.items():
            got = read(cc, year, fetch(revision, cache_dir))
            polls = {r["poll"] for r in got}
            print(cc, year, len(polls), "polls", sorted({r["party"] for r in got}),
                  min((r["date"] for r in got), default="-"), max((r["date"] for r in got), default="-"))
            rows += got
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main(*sys.argv[1:3])
