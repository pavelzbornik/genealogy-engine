"""Years as text with their certainty: "asi 1850", "avant 1902", "about 1850 – before 1902".

Years for sorting and calculating stay plain numbers; this is only for display. The website has the same function in
web/src/lib/yearText.ts. Both read ontology/year_words.json and pass the cases in tests/fixtures/year_texts.json.
"""
from __future__ import annotations

import json
import os
import re
from typing import Callable, Iterable, Optional, Sequence

NBSP = "\u00a0"

with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "ontology", "year_words.json"), encoding="utf-8") as _f:
    _WORDS = json.load(_f)
_SIGN_OF = {word: _WORDS["signs"][precision] for locale, words in _WORDS.items() if locale != "signs"
            for precision, word in words.items()}
_WORD_BEFORE_YEAR = re.compile(rf"\b({'|'.join(sorted(_SIGN_OF, key=len, reverse=True))}){NBSP}(?=\d)")


def year_word(precision: Optional[str], locale: Optional[str]) -> str:
    """"asi", "avant" ... for a rough date, or an empty text."""
    return _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"]).get(precision or "", "")


def year_text(year: Optional[int], precision: Optional[str], year_end: Optional[int], locale: Optional[str],
              short: bool = False) -> str:
    """One year. A range is "1850/1855", because "1850–1855" next to a name reads as birth and death.

    With `short`, a sign stands for the word ("≈1850"). `sign_legend` explains the signs.
    """
    if year is None:
        return ""
    if precision == "range":
        return f"{year}/{year_end}" if year_end and year_end != year else str(year)
    if short:
        return f"{_WORDS['signs'].get(precision, '')}{year}"
    words = _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"])
    return f"{words[precision]}{NBSP}{year}" if precision in words else str(year)


def short_years(text: str) -> str:
    """A finished text of years with signs instead of its words: "asi 1850 – před 1902" is "≈1850–<1902"."""
    return _WORD_BEFORE_YEAR.sub(lambda m: _SIGN_OF[m.group(1)], text).replace(f"{NBSP}\u2013 ", "\u2013")


def fitting_years(text: str, measure: Callable[[str], float], width: float) -> str:
    """The years in words, or with signs where the words are wider than `width`."""
    return text if not text or measure(text) <= width else short_years(text)


def sign_legend(texts: Iterable[str], locale: Optional[str]) -> str:
    """"≈ asi · < před" for the signs that the texts use, or an empty text."""
    used = " ".join(texts)
    words = _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"])
    return " · ".join(f"{sign} {words[precision]}" for precision, sign in _WORDS["signs"].items() if sign in used)


def life_years(birth: Optional[Sequence], death: Optional[Sequence], locale: Optional[str], born: str, died: str,
               short: bool = False) -> str:
    """Birth and death as (year, precision, year_end). The dash gets spaces only in front of a word."""
    def text(date: Optional[Sequence]) -> str:
        year, precision, year_end = (*(date or ()), None, None, None)[:3]
        return year_text(year, precision, year_end, locale, short)

    b, d = text(birth), text(death)
    if b and d:
        return f"{b}\u2013{d}" if short or d[0].isdigit() else f"{b}{NBSP}\u2013 {d}"
    return f"{born}{NBSP}{b}" if b else f"{died}{NBSP}{d}" if d else ""
