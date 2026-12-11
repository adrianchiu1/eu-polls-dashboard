#!/usr/bin/env python3
"""Validate config/ against schemas/ and check cross-references.

Usage:  python tools/validate_config.py
Exits 0 and prints OK when everything passes, 1 with a list of problems otherwise.
Requires: pyyaml, jsonschema.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
SCHEMAS = ROOT / "schemas"

PRESIDENTIAL_FIRST = {"FR", "AT", "PT", "IE", "FI", "CZ", "PL"}


def iso(obj):
    """PyYAML turns bare dates into date objects; schemas expect ISO strings."""
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()[:10]
    if isinstance(obj, dict):
        return {k: iso(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [iso(v) for v in obj]
    return obj


def load(name: str):
    with open(CONFIG / name, encoding="utf-8") as fh:
        return iso(yaml.safe_load(fh))


def check_schema(doc, schema_name: str, label: str, problems: list[str]) -> None:
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    for err in sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.path)):
        where = "/".join(str(p) for p in err.path) or "(root)"
        problems.append(f"{label}: {where}: {err.message}")


def duplicates(values) -> list[str]:
    return [v for v, n in Counter(values).items() if n > 1]


def main() -> int:
    problems: list[str] = []

    settings = load("settings.yaml")
    countries = load("countries.yaml")
    contests = load("contests.yaml")
    judgements = load("judgements.yaml")
    sources = load("sources.yaml")
    river = load("river.yaml")

    check_schema(settings, "settings.schema.json", "settings.yaml", problems)
    check_schema(countries, "countries.schema.json", "countries.yaml", problems)
    check_schema(contests, "contests.schema.json", "contests.yaml", problems)
    check_schema(judgements, "judgements.schema.json", "judgements.yaml", problems)
    check_schema(sources, "sources.schema.json", "sources.yaml", problems)
    check_schema(river, "river.schema.json", "river.yaml", problems)

    # ---- countries
    clist = countries.get("countries", [])
    codes = [c.get("code") for c in clist]
    for d in duplicates(codes):
        problems.append(f"countries.yaml: duplicate country code {d}")
    orders = sorted(c.get("tab_order", 0) for c in clist)
    if orders != list(range(1, len(clist) + 1)):
        problems.append("countries.yaml: tab_order must run 1..N without gaps or repeats")
    for c in clist:
        expected = "presidential" if c.get("code") in PRESIDENTIAL_FIRST else "parliamentary"
        if c.get("headline_kind") != expected:
            problems.append(
                f"countries.yaml: {c.get('code')} headline_kind is {c.get('headline_kind')}, "
                f"rule G-002 expects {expected}"
            )
    code_set = set(codes)

    # ---- contests
    klist = contests.get("contests", [])
    ids = [k.get("contest_id") for k in klist]
    for d in duplicates(ids):
        problems.append(f"contests.yaml: duplicate contest_id {d}")
    id_set = set(ids)
    for k in klist:
        cid, cc = k.get("contest_id", "?"), k.get("country")
        if cc not in code_set:
            problems.append(f"contests.yaml: {cid}: unknown country {cc}")
        if isinstance(cc, str) and not cid.startswith(cc.lower() + "-"):
            problems.append(f"contests.yaml: {cid}: id must start with '{cc.lower()}-'")
        kind_tag = {"presidential": "pres", "parliamentary": "parl", "regional": "sub"}.get(k.get("kind"))
        if kind_tag and f"-{kind_tag}-" not in cid:
            problems.append(f"contests.yaml: {cid}: id does not match kind {k.get('kind')}")
        if k.get("rounds") == 2 and k.get("date") and "round_dates" in k and k["round_dates"][0] != k["date"]:
            problems.append(f"contests.yaml: {cid}: round_dates[0] must equal date")
        if k.get("previous_date") and k.get("date") and k["previous_date"] >= k["date"]:
            problems.append(f"contests.yaml: {cid}: previous_date is not before date")
    for c in clist:
        cc = c.get("code")
        national = [k for k in klist if k.get("country") == cc and k.get("tier") == "national"]
        kinds = {k.get("kind") for k in national}
        if "parliamentary" not in kinds:
            problems.append(f"contests.yaml: {cc} has no national parliamentary contest")
        if c.get("headline_kind") == "presidential" and "presidential" not in kinds:
            problems.append(f"contests.yaml: {cc} is presidential-first but has no presidential contest")
        if c.get("headline_kind") == "parliamentary" and "presidential" in kinds:
            problems.append(f"contests.yaml: {cc} has a presidential contest but a parliamentary headline")

    # ---- sources
    for s in sources.get("sources", []):
        if s.get("contest_id") not in id_set:
            problems.append(f"sources.yaml: unknown contest_id {s.get('contest_id')}")
    pairs = [(s.get("contest_id"), s.get("priority")) for s in sources.get("sources", [])]
    for d in duplicates(pairs):
        problems.append(f"sources.yaml: two sources share contest and priority {d}")

    # ---- judgements
    jlist = judgements.get("judgements", [])
    for d in duplicates(j.get("id") for j in jlist):
        problems.append(f"judgements.yaml: duplicate id {d}")
    for j in jlist:
        jid, cc = j.get("id", "?"), j.get("country")
        if cc != "ALL" and cc not in code_set:
            problems.append(f"judgements.yaml: {jid}: unknown country {cc}")
        prefix = "G" if cc == "ALL" else cc
        if isinstance(prefix, str) and not jid.startswith(prefix + "-"):
            problems.append(f"judgements.yaml: {jid}: id prefix does not match country {cc}")
        if j.get("decided_on") and j.get("review_by") and j["review_by"] <= j["decided_on"]:
            problems.append(f"judgements.yaml: {jid}: review_by is not after decided_on")

    # ---- party files (none are seeded; validate any that exist)
    party_files = sorted(p for p in (CONFIG / "parties").glob("*.yaml") if not p.name.startswith("_"))
    for path in party_files:
        doc = iso(yaml.safe_load(path.read_text(encoding="utf-8")))
        check_schema(doc, "parties.schema.json", f"parties/{path.name}", problems)
        if doc.get("country") != path.stem:
            problems.append(f"parties/{path.name}: country must equal the file name")
        if doc.get("country") not in code_set:
            problems.append(f"parties/{path.name}: unknown country {doc.get('country')}")
        for d in duplicates(p.get("party_id") for p in doc.get("parties", [])):
            problems.append(f"parties/{path.name}: duplicate party_id {d}")
        rows = {p.get("party_id"): p for p in doc.get("parties", [])}
        for p in rows.values():                      # a neighbour placement must end at a party with a score
            if not (p.get("lr_after") or p.get("lr_before")):
                continue
            where = f"parties/{path.name}: {p['party_id']}"
            if p.get("lr_score") is not None or (p.get("lr_after") and p.get("lr_before")):
                problems.append(f"{where}: lr_after or lr_before is for a party with no score, one of them only")
            seen, q = set(), p
            while q is not None and q.get("lr_score") is None and q["party_id"] not in seen:
                seen.add(q["party_id"])
                q = rows.get(q.get("lr_after") or q.get("lr_before"))
            if q is None or q.get("lr_score") is None:
                problems.append(f"{where}: its placement does not lead to a party with a score")

    # ---- river of opinion
    contest_country = {k.get("contest_id"): k.get("country") for k in klist}
    ches = river.get("ches", {})
    scored = river.get("score_names", {})
    for key in ("population_millions", "score_names", "live", "seats", "history"):
        for cc in river.get(key, {}):
            if cc not in code_set:
                problems.append(f"river.yaml: {key}: unknown country {cc}")
    for key, d in river.get("dimensions", {}).items():
        if d.get("column") not in ches.get("columns", []):
            problems.append(f"river.yaml: dimensions/{key}: column {d.get('column')} is not in ches/columns")
    for cc in scored:
        if cc not in ches.get("countries", {}):
            problems.append(f"river.yaml: score_names/{cc}: no survey country code in ches/countries")
    for cc, live in river.get("live", {}).items():
        if contest_country.get(live.get("contest")) != cc:
            problems.append(f"river.yaml: live/{cc}: {live.get('contest')} is not a contest of {cc}")
        for track in sorted(set((live.get("parties") or live.get("nominating") or {}).values()) - set(scored.get(cc, {}))):
            problems.append(f"river.yaml: live/{cc}: track {track} has no entry in score_names")
        if not river.get("history", {}).get(cc, {}).get("cycles"):
            problems.append(f"river.yaml: live/{cc}: no past cycle in history")
    river_cycles = 0
    for cc, h in river.get("history", {}).items():
        cycles = h.get("cycles", [])
        river_cycles += len(cycles)
        for name in ("key", "revision"):
            for d in duplicates(c.get(name) for c in cycles):
                problems.append(f"river.yaml: history/{cc}: duplicate cycle {name} {d}")
        for c in cycles:
            if str(c.get("previous")) >= str(c.get("election")):
                problems.append(f"river.yaml: history/{cc}/{c.get('key')}: previous is not before election")
        for track in sorted(set(h.get("labels", {}).values()) - set(scored.get(cc, {}))):
            problems.append(f"river.yaml: history/{cc}: label target {track} has no entry in score_names")
        if cycles and cc not in river.get("live", {}):
            problems.append(f"river.yaml: history/{cc}: past cycles but no live contest")
    low, high = settings.get("river", {}).get("interval_low_pct", 0), settings.get("river", {}).get("interval_high_pct", 100)
    if not low < 50 < high:
        problems.append("settings.yaml: river: interval_low_pct and interval_high_pct must lie either side of 50")

    # ---- report
    statuses = Counter(j.get("status") for j in jlist)
    unverified_sources = sum(1 for s in sources.get("sources", []) if not s.get("verified"))
    unopened = sum(1 for k in klist if k.get("verification") != "opened")
    print(f"countries:  {len(clist)}")
    print(f"contests:   {len(klist)}  ({unopened} not verified on an opened page)")
    print(f"judgements: {len(jlist)}  ({statuses.get('on_watch', 0)} on watch)")
    print(f"sources:    {len(sources.get('sources', []))}  ({unverified_sources} with verified: false)")
    print(f"party files: {len(party_files)}")
    print(f"river:      {len(river.get('live', {}))} countries, {river_cycles} past cycles")

    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
