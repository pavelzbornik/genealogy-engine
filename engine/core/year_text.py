"""Years as text with their certainty: "asi 1850", "avant 1902", "about 1850 – before 1902".

Years for sorting and calculating stay plain numbers; this is only for display. The website has the same function in
web/src/lib/yearText.ts. Both read ontology/year_words.json and pass the cases in tests/fixtures/year_texts.json.
"""
from __future__ import annotations

import json
import os
from typing import Optional, Sequence

NBSP = "\u00a0"

with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "ontology", "year_words.json"), encoding="utf-8") as _f:
    _WORDS = json.load(_f)


def year_text(year: Optional[int], precision: Optional[str], year_end: Optional[int], locale: Optional[str]) -> str:
    """One year. A range is "1850/1855", because "1850–1855" next to a name reads as birth and death."""
    if year is None:
        return ""
    if precision == "range":
        return f"{year}/{year_end}" if year_end and year_end != year else str(year)
    words = _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"])
    return f"{words[precision]}{NBSP}{year}" if precision in words else str(year)


def life_years(birth: Optional[Sequence], death: Optional[Sequence], locale: Optional[str], born: str, died: str) -> str:
    """Birth and death as (year, precision, year_end). The dash gets spaces only in front of a word."""
    def text(date: Optional[Sequence]) -> str:
        year, precision, year_end = (*(date or ()), None, None, None)[:3]
        return year_text(year, precision, year_end, locale)

    b, d = text(birth), text(death)
    if b and d:
        return f"{b}\u2013{d}" if d[0].isdigit() else f"{b}{NBSP}\u2013 {d}"
    return f"{born}{NBSP}{b}" if b else f"{died}{NBSP}{d}" if d else ""
