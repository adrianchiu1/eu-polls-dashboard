"""Party configuration: config/parties/<CC>.yaml, and the mapping from source labels to party ids."""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from functools import lru_cache

import yaml

from pipeline import config
from pipeline.model import OTHERS

OTHERS_COLOUR = "#9aa0a6"


def norm_label(label: str) -> str:
    """Case, accents, spacing and punctuation folded, so 'Grüne', 'GRÜNE ' and 'Grune' match."""
    text = unicodedata.normalize("NFKD", str(label))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9+&/]+", "", text.lower())


@lru_cache(maxsize=None)
def load(country: str) -> list[dict]:
    """Party rows for a country; an empty list when no file exists yet."""
    path = config.CONFIG / "parties" / f"{country}.yaml"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)["parties"]


def by_id(country: str) -> dict[str, dict]:
    return {p["party_id"]: p for p in load(country)}


class Resolver:
    """Maps a label as a source prints it to a party id, honouring valid_from and valid_to."""

    def __init__(self, country: str, others_labels: tuple[str, ...] = ()):
        self.country = country
        self._index: dict[str, list[dict]] = {}
        self._exact: set[str] = set()
        for p in load(country):
            if p["type"] != "candidate":
                self._exact |= {x for x in (p["short"], p["name"], p.get("name_en") or "", *p.get("aliases", [])) if x}
            for label in {p["short"], p["name"], p.get("name_en") or "", *p.get("aliases", [])}:
                if label:
                    self._index.setdefault(norm_label(label), []).append(p)
        self._others = {norm_label(x) for x in ("others", "other", "oth", *others_labels)}

    def is_party_name(self, text: str) -> bool:
        """True when the text is exactly a party's short name, name or alias, case and accents included.

        Used for clients: 'Le Soir' is a newspaper although LE is a party, so folding case is wrong here.
        """
        return text.strip() in self._exact

    def alliance(self, members: set[str]) -> str | None:
        """The alliance whose members are exactly these party ids (a joint list in a source table)."""
        for p in load(self.country):
            if p["type"] == "alliance" and not p.get("coalition") and set(p.get("members") or []) == set(members):
                return p["party_id"]
        return None

    def resolve(self, label: str, on: dt.date | None = None) -> str | None:
        """The party id for a label, "others" for an others column, None when unknown."""
        key = norm_label(label)
        if key in self._others:
            return OTHERS
        for p in self._index.get(key, []):
            start, end = p.get("valid_from"), p.get("valid_to")
            if on is not None and ((start and on < start) or (end and on > end)):
                continue
            return p["party_id"]
        return None


def display(country: str, party_id: str) -> dict:
    """Short name and colour for a party id, with a neutral fallback for "others"."""
    if party_id == OTHERS:
        return {"short": "Others", "name": "Others", "colour": OTHERS_COLOUR, "lr_score": None, "lr_place": None, "lr_borrowed": None}
    p = by_id(country).get(party_id)
    if p is None:
        return {"short": party_id, "name": party_id, "colour": OTHERS_COLOUR, "lr_score": None, "lr_place": None, "lr_borrowed": None}
    return {"short": p["short"], "name": p.get("name_en") or p["name"], "colour": p["colour"],
            "lr_score": p.get("lr_score"), "lr_place": lr_place(country, party_id),
            "lr_borrowed": lr_borrowed(country, party_id)}


PLACE_STEP = 0.001     # how far a neighbour-placed party sits from its anchor; far below any gap between scores


def lr_place(country: str, party_id: str) -> float | None:
    """Where a party sits left to right: its score, or just beside the party it is placed next to.

    A party with no score may name a neighbour (`lr_after` or `lr_before`), taken from the order of the
    columns in the source's own tables. It gets a position, never a score: nothing here is shown as a number.
    """
    rows, offset, seen = by_id(country), 0.0, set()
    p = rows.get(party_id)
    while p is not None and p["party_id"] not in seen:
        if p.get("lr_score") is not None:
            return float(p["lr_score"]) + offset
        seen.add(p["party_id"])
        if p.get("lr_after"):
            offset, p = offset + PLACE_STEP, rows.get(p["lr_after"])
        elif p.get("lr_before"):
            offset, p = offset - PLACE_STEP, rows.get(p["lr_before"])
        else:
            return None
    return None


def coalitions(country: str) -> list[dict]:
    """Alliances marked `coalition: true`: separately polled lists whose total the app shows."""
    return [p for p in load(country) if p["type"] == "alliance" and p.get("coalition")]


def is_coalition(country: str, party_id: str) -> bool:
    return any(p["party_id"] == party_id for p in coalitions(country))


def lr_borrowed(country: str, party_id: str) -> float | None:
    """A stand-in score for a party that has a place but no score: midway between its rated neighbours.

    The neighbours are the nearest rated parties on either side of its place; at an end of the line it
    takes its one neighbour's score. Used only inside the centre of gravity, never shown as the party's score.
    """
    p = by_id(country).get(party_id)
    place = lr_place(country, party_id)
    if p is None or p.get("lr_score") is not None or place is None:
        return None
    rated = [float(q["lr_score"]) for q in load(country) if q.get("lr_score") is not None]
    left = max((s for s in rated if s <= place), default=None)
    right = min((s for s in rated if s >= place), default=None)
    sides = [s for s in (left, right) if s is not None]
    return sum(sides) / len(sides) if sides else None
