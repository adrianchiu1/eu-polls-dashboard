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
    # Spain's two 2019 elections are keyed 201904 and 201911
    "ES": {2004: 1386906141, 2008: 1390528717, 2011: 1385690851, 2015: 1385689111, 2016: 1388256144,
           201904: 1388256186, 201911: 1385331535, 2023: 1387431081},
    "IT": {2008: 1308694548, 2013: 1337787919, 2018: 1369313456, 2022: 1382690771},
    # France: first-round presidential polls, each candidate read as the party that nominated them
    "FR": {2002: 1329460026, 2007: 1341388824, 2012: 1279812574, 2017: 1213598918, 2022: 1363121499},
}
PREVIOUS = {"DE": {2013: "2009-09-27", 2017: "2013-09-22", 2021: "2017-09-24", 2025: "2021-09-26"},
            "UK": {2005: "2001-06-07", 2010: "2005-05-05", 2015: "2010-05-06", 2017: "2015-05-07",
                   2019: "2017-06-08", 2024: "2019-12-12"},
            "ES": {2004: "2000-03-12", 2008: "2004-03-14", 2011: "2008-03-09", 2015: "2011-11-20", 2016: "2015-12-20",
                   201904: "2016-06-26", 201911: "2019-04-28", 2023: "2019-11-10"},
            "IT": {2008: "2006-04-10", 2013: "2008-04-14", 2018: "2013-02-25", 2022: "2018-03-04"},
            "FR": {2002: "1995-05-07", 2007: "2002-04-21", 2012: "2007-04-22", 2017: "2012-04-22", 2022: "2017-04-23"}}
ELECTION = {"DE": {2013: "2013-09-22", 2017: "2017-09-24", 2021: "2021-09-26", 2025: "2025-02-23"},
            "UK": {2005: "2005-05-05", 2010: "2010-05-06", 2015: "2015-05-07", 2017: "2017-06-08",
                   2019: "2019-12-12", 2024: "2024-07-04"},
            "ES": {2004: "2004-03-14", 2008: "2008-03-09", 2011: "2011-11-20", 2015: "2015-12-20", 2016: "2016-06-26",
                   201904: "2019-04-28", 201911: "2019-11-10", 2023: "2023-07-23"},
            "IT": {2008: "2008-04-14", 2013: "2013-02-25", 2018: "2018-03-04", 2022: "2022-09-25"},
            "FR": {2002: "2002-04-21", 2007: "2007-04-22", 2012: "2012-04-22", 2017: "2017-04-23", 2022: "2022-04-10"}}

# header label (normalised) -> the party's abbreviation in the Chapel Hill trend file
LABELS = {
    "DE": {"union": "CDU/CSU", "cducsu": "CDU/CSU", "spd": "SPD", "fdp": "FDP", "grune": "GRUNEN", "grüne": "GRUNEN",
           "grunen": "GRUNEN", "greens": "GRUNEN", "linke": "LINKE", "left": "LINKE", "dielinke": "LINKE",
           "afd": "AfD", "piraten": "Piraten", "pirates": "Piraten", "bsw": "BSW", "fw": "FW", "freiewahler": "FW"},
    "UK": {"con": "CONS", "lab": "LAB", "libdem": "LIBDEM", "ld": "LIBDEM", "libdems": "LIBDEM", "snp": "SNP",
           "plaid": "PLAID", "pc": "PLAID", "plaidcymru": "PLAID", "ukip": "UKIP", "green": "GREEN", "grn": "GREEN",
           "greens": "GREEN", "brexit": "BREXIT", "brx": "BREXIT", "bxp": "BREXIT", "reform": "BREXIT", "ref": "BREXIT",
           "reformuk": "BREXIT", "bnp": "BNP"},
    "ES": {"pp": "PP", "psoe": "PSOE", "iu": "IU", "iulv": "IU", "iuupec": "IU", "podemos": "Podemos",
           "unidospodemos": "Podemos", "unidaspodemos": "Podemos", "cs": "Cs", "vox": "Vox", "upyd": "UPyD",
           "sumar": "Sumar", "erc": "ERC", "erccats": "ERC", "ercsobiranistes": "ERC", "ciu": "CiU", "cdc": "CiU",
           "dil": "CiU", "pdecat": "CiU", "jxcat": "CiU", "junts": "CiU", "pnv": "PNV"},
    "IT": {"pd": "PD", "ulivo": "PD", "ulivopd": "PD", "pdl": "FI", "fi": "FI", "pdlfi": "FI", "ln": "LN", "lega": "LN",
           "m5s": "M5S", "fdi": "FdI", "an": "AN", "udc": "UDC", "idv": "IdV", "sel": "SI", "si": "SI", "selsi": "SI",
           "avs": "SI", "prc": "RC", "sc": "SC", "a": "A", "e": "+E", "eu": "+E"},
    # a candidate named here keeps that party whatever label a table gives them; the rest go by their party link
    "FR": {"emmanuelmacron": "RE", "jeanlucmlenchon": "FI", "marinelepen": "RN", "valriepcresse": "LR",
           "xavierbertrand": "LR", "michelbarnier": "LR", "annehidalgo": "PS", "yannickjadot": "EELV",
           "fabienroussel": "PCF", "riczemmour": "REC", "nicolasdupontaignan": "DLF", "franoisbayrou": "MODEM",
           "socialistpartyfrance": "PS", "rallyfortherepublic": "LR", "unionforapopularmovement": "LR",
           "therepublicansfrance": "LR", "nationalfrontfrance": "RN", "nationalrally": "RN",
           "unionforfrenchdemocracy": "MODEM", "democraticmovementfrance": "MODEM", "enmarche": "RE",
           "larpubliqueenmarche": "RE", "leftfrontfrance": "FI", "lafranceinsoumise": "FI", "frenchcommunistparty": "PCF",
           "thegreensfrance": "EELV", "europeecologythegreens": "EELV", "europeecology": "EELV", "reconqute": "REC",
           "deboutlarpublique": "DLF", "deboutlafrance": "DLF", "movementforfrance": "MPF"},
}
# the remaining countries, compactly: (key, previous election, this election, pinned revision)
CYCLES = {
    "NL": [(2017, "2012-09-12", "2017-03-15", 1319379066), (2021, "2017-03-15", "2021-03-17", 1378337571),
           (2023, "2021-03-17", "2023-11-22", 1361043944), (2025, "2023-11-22", "2025-10-29", 1381269072)],
    "AT": [(2017, "2013-09-29", "2017-10-15", 1335280764),
           (2019, "2017-10-15", "2019-09-29", 1306341504), (2024, "2019-09-29", "2024-09-29", 1322567643)],
    "PT": [(2005, "2002-03-17", "2005-02-20", 1372484263), (2009, "2005-02-20", "2009-09-27", 1375781587),
           (2011, "2009-09-27", "2011-06-05", 1375781526), (2015, "2011-06-05", "2015-10-04", 1375781326),
           (2019, "2015-10-04", "2019-10-06", 1375781388), (2022, "2019-10-06", "2022-01-30", 1375781188),
           (2024, "2022-01-30", "2024-03-10", 1375843928), (2025, "2024-03-10", "2025-05-18", 1384307395)],
    "IE": [(2011, "2007-05-24", "2011-02-25", 1328092886), (2016, "2011-02-25", "2016-02-26", 1319811783),
           (2020, "2016-02-26", "2020-02-08", 1333958146), (2024, "2020-02-08", "2024-11-29", 1364790748)],
    "GR": [(2007, "2004-03-07", "2007-09-16", 1267595523), (2009, "2007-09-16", "2009-10-04", 1341665500),
           (201205, "2009-10-04", "2012-05-06", 1344591318), (201206, "2012-05-06", "2012-06-17", 1306504448),
           (201501, "2012-06-17", "2015-01-25", 1324451261), (201509, "2015-01-25", "2015-09-20", 1306508935),
           (2019, "2015-09-20", "2019-07-07", 1306348599), (202305, "2019-07-07", "2023-05-21", 1324451274),
           (202306, "2023-05-21", "2023-06-25", 1267596607)],
    "PL": [(2007, "2005-09-25", "2007-10-21", 1357240512), (2011, "2007-10-21", "2011-10-09", 1357240456),
           (2015, "2011-10-09", "2015-10-25", 1381640149), (2019, "2015-10-25", "2019-10-13", 1357240277),
           (2023, "2019-10-13", "2023-10-15", 1357240189)],
    "HU": [(2018, "2014-04-06", "2018-04-08", 1372593758), (2022, "2018-04-08", "2022-04-03", 1369327362),
           (2026, "2022-04-03", "2026-04-12", 1374350543)],
    # Czechia is left out: its recent articles head the main table with the election result, which this reader cannot use
    "SE": [(2014, "2010-09-19", "2014-09-14", 1369321751), (2018, "2014-09-14", "2018-09-09", 1373291632),
           (2022, "2018-09-09", "2022-09-11", 1324451249), (2026, "2022-09-11", "2026-09-13", 1388366533)],
    "FI": [(2011, "2007-03-18", "2011-04-17", 1367022740), (2015, "2011-04-17", "2015-04-19", 1231841854),
           (2019, "2015-04-19", "2019-04-14", 1306346731), (2023, "2019-04-14", "2023-04-02", 1306405566)],
    "DK": [(2015, "2011-09-15", "2015-06-18", 1226393672), (2019, "2015-06-18", "2019-06-05", 1326886832),
           (2022, "2019-06-05", "2022-11-01", 1324451229), (2026, "2022-11-01", "2026-03-31", 1351589086)],
}
for _cc, _cycles in CYCLES.items():
    ARTICLES[_cc] = {k: rev for k, _, _, rev in _cycles}
    PREVIOUS[_cc] = {k: a for k, a, _, _ in _cycles}
    ELECTION[_cc] = {k: b for k, _, b, _ in _cycles}
LABELS.update({
    "NL": {"sp": "SP", "pvdd": "PvdD", "vvd": "VVD", "pvv": "PVV", "cda": "CDA", "d66": "D66", "cu": "CU", "denk": "DENK",
           "sgp": "SGP", "50": "50PLUS", "50plus": "50PLUS", "fvd": "FvD", "volt": "Volt", "bbb": "BBB", "pvda": "PvdA",
           "gl": "GL", "glpvda": "GLPvdA", "nsc": "NSC"},
    "AT": {"vp": "OVP", "sp": "SPO", "grune": "Grune", "fp": "FPO", "neos": "NEOS", "bz": "BZO", "lif": "LIF"},
    "PT": {"ps": "PS", "psd": "PSD", "ad": "PSD", "paf": "PSD", "ppdpsd": "PSD", "cdu": "CDU", "be": "BE", "cdspp": "CDS-PP",
           "pan": "PAN", "il": "IL", "ch": "Chega", "l": "L"},
    "IE": {"fg": "FG", "finegael": "FG", "ff": "FF", "fiannafil": "FF", "sf": "SF", "sinnfin": "SF", "gp": "GP",
           "greenparty": "GP", "lab": "Lab", "labourparty": "Lab", "aon": "Aon", "sd": "SD", "pbps": "S-PBP",
           "aaapbp": "S-PBP", "spbp": "S-PBP"},
    "GR": {"nd": "ND", "pasok": "PASOK", "kinal": "PASOK", "disi": "PASOK", "syriza": "SYRIZA", "kke": "KKE", "xa": "XA",
           "anel": "ANEL", "laos": "LAOS", "dimar": "DIMAR", "el": "EL", "mera25": "MR25", "op": "OP"},
    "PL": {"pis": "PiS", "lawandjustice": "PiS", "unitedright": "PiS", "po": "PO", "civicplatform": "PO",
           "civiccoalition": "PO", "psl": "PSL", "polishpeoplesparty": "PSL", "polishcoalition": "PSL", "sld": "SLD",
           "democraticleftalliance": "SLD", "theleft": "SLD", "kukiz15": "Kukiz", "poland2050": "Polska 2050",
           "thirdway": "TD", "confederation": "Konfederacja", "rp": "RP", "srp": "S", "lpr": "LPR", "razem": "Razem",
           "spring": "Wiosnia"},
    "HU": {"fideszkdnp": "Fidesz", "fidesz": "Fidesz", "dk": "DK", "mkkp": "MKKP", "jobbik": "JOBBIK", "lmp": "LMP",
           "momentum": "Momentum", "mm": "Momentum", "mszp": "MSZP", "hungariansocialistparty": "MSZP", "mh": "MHM",
           "tisza": "Tisza"},
    "CZ": {"ssd": "CSSD", "socdem": "CSSD", "ods": "ODS", "top09": "TOP09", "ksm": "KSCM", "pirti": "Pirates",
           "ano": "ANO2011", "stan": "STAN", "spd": "SPD", "kdusl": "KDU-CSL", "z": "SZ", "psaha": "Prisaha",
           "spolu": "SPOLU", "piratistan": "PirSTAN", "pirtistan": "PirSTAN", "pirstan": "PirSTAN"},
    "SE": {"s": "SAP", "m": "M", "mp": "MP", "c": "C", "sd": "SD", "v": "V", "kd": "KD", "l": "L", "fp": "L", "fi": "FI"},
    "FI": {"kok": "KOK", "sdp": "SDP", "ps": "PS", "kesk": "KESK", "vas": "VAS", "vihr": "VIHR", "sfp": "SFP", "kd": "KD"},
    "DK": {"a": "SD", "v": "V", "o": "DF", "b": "RV", "redgreenalliancedenmark": "EL", "i": "LA", "c": "KF",
           "thealternativedenmark": "ALT", "f": "SF", "m": "M", "denmarkdemocrats": "DD", "d": "NB"},
})
SEATS = {"NL": 150}          # Dutch polls are published in seats; read as a share of the chamber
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
        skip = [w for w in SKIP_SECTIONS if not (cc in SEATS and w in ("seat", "projection"))]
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
        state = dict(year=wikipedia._heading_year(table.path) or hi.year, month=None)
        for ri, (r, text, y) in enumerate(zip(body, texts, years)):
            got = wikipedia.parse_dates(text, y)
            if got is None and (day := loose_date(text, state)):
                got = (day, day)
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
            if cc in SEATS and sum(values.values()) > 110:          # a seat table, not a vote-share one
                values = {k: round(v * 100 / SEATS[cc], 2) for k, v in values.items()}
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
