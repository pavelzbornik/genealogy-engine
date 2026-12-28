"""Years as text with their certainty: "asi 1850", "avant 1902", "about 1850 – before 1902".

Years for sorting and calculating stay plain numbers; this is only for display. The website has the same function in
web/src/lib/yearText.ts. Both read ontology/year_words.json and pass the cases in tests/fixtures/year_texts.json.
"""
from __future__ import annotations

import contextvars
import functools
import json
import os
import re
from typing import Any, Callable, Iterable, List, Optional, Sequence

NBSP = "\u00a0"

with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "ontology", "year_words.json"), encoding="utf-8") as _f:
    _WORDS = json.load(_f)
_SIGN_OF = {word: _WORDS["signs"][precision] for locale, words in _WORDS.items() if locale not in ("signs", "left_out")
            for precision, word in words.items()}
_YEAR = re.compile(r"(?<!\d)\d{4}(?:/\d\d(?!\d))?(?!\d)")


def count_years(text: str) -> int:
    """How many years a text names. "1920/30" is two."""
    return sum(2 if "/" in year else 1 for year in _YEAR.findall(text))


_SAME_CENTURY = re.compile(r"\b(\d\d)(\d\d)/\1(\d\d)\b")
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
        text = f"{year}/{year_end}" if year_end and year_end != year else str(year)
        return _SAME_CENTURY.sub(r"\1\2/\3", text) if short else text
    if short:
        return f"{_WORDS['signs'].get(precision, '')}{year}"
    words = _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"])
    return f"{words[precision]}{NBSP}{year}" if precision in words else str(year)


class RoughYear(int):
    """A number for sorting, drawing and calculating that is written with its certainty."""
    text: str

    def __new__(cls, year: int, text: str) -> "RoughYear":
        self = super().__new__(cls, year)
        self.text = text
        return self

    def __getnewargs__(self) -> tuple:
        return int(self), self.text  # for copying and pickling

    def __str__(self) -> str:
        return self.text

    def __format__(self, spec: str) -> str:
        return format(self.text, spec)


def written_year(year: Optional[int], precision: Optional[str], year_end: Optional[int],
                 locale: Optional[str]) -> Optional[int]:
    """The year itself, or for a rough one a number that is written with its word."""
    text = year_text(year, precision, year_end, locale)
    return year if year is None or text == str(year) else RoughYear(year, text)


def short_years(text: str) -> str:
    """A finished text of years with signs instead of its words: "asi 1850 – před 1902" is "≈1850–<1902".
    A range within one century loses the repeated digits: "1920/1930" is "1920/30"."""
    signs = _WORD_BEFORE_YEAR.sub(lambda m: _SIGN_OF[m.group(1)], text).replace(f"{NBSP}\u2013 ", "\u2013")
    return _SAME_CENTURY.sub(r"\1\2/\3", signs)


def fitting_years(text: str, measure: Callable[[str], float], width: float) -> str:
    """The years in words, or with signs where the words are wider than `width`."""
    return text if not text or measure(text) <= width else short_years(text)


def year_rows(text: str, measure: Callable[[str], float], width: float) -> List[str]:
    """The years for a card: in words, with signs, or broken after the dash where not even the signs fit in one line.

    A text without a rough year stays whole, as it always did.
    """
    fitting = fitting_years(text, measure, width)
    if measure(fitting) <= width:
        return [fitting] if fitting else []
    return narrow_years(text)


def narrow_years(text: str) -> List[str]:
    """The narrowest rows for the years, to find the least width of a card."""
    short = short_years(text)
    if not text or (short == text and "/" not in text) or "\u2013" not in short:
        return [short] if short else []
    birth, death = short.split("\u2013", 1)
    return [f"{birth}\u2013", death]


def sign_legend(texts: Iterable[str], locale: Optional[str]) -> str:
    """"≈ asi · < před" for the signs that the texts use, or an empty text."""
    used = " ".join(texts)
    words = _WORDS.get((locale or "en").lower().split("-")[0], _WORDS["en"])
    return " · ".join(f"{sign} {words[precision]}" for precision, sign in _WORDS["signs"].items() if re.search(rf"{sign}\d{{4}}", used))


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


_NOTES: contextvars.ContextVar = contextvars.ContextVar("year_notes", default=None)


def left_out_note(people: int, locale: Optional[str]) -> str:
    """The line of a sheet that prints some people without their years, or an empty text."""
    texts = _WORDS["left_out"]
    return texts.get((locale or "en").lower().split("-")[0], texts["en"]).format(n=people) if people else ""


def sign_notes() -> List[str]:
    """What the footer of a printed chart adds to its notes while `explains_signs` draws the sheet."""
    return list(_NOTES.get() or ())


def add_legend(lines: Sequence[str], fits: Callable[[str], bool]) -> List[str]:
    """The lines of a footer with each note about years at the end of the first line that has room, or in one of its
    own. A line of its own can cost the chart a generation."""
    out = list(lines)
    for legend in sign_notes():
        at = next((i for i, line in enumerate(out) if fits(f"{line} \u00b7 {legend}")), None)
        if at is None:
            out.append(legend)
        else:
            out[at] += f" \u00b7 {legend}"
    return out


def explains_signs(layout: Callable) -> Callable:
    """For a function that lays out a sheet: draw it again with a footer that explains the signs and says how many
    people lack years. The layout sets `years_left_out` on its sheet when it can leave some out."""
    @functools.wraps(layout)
    def draw(*args: Any, **kwargs: Any) -> Any:
        if _NOTES.get() is not None:   # a layout inside another one
            return layout(*args, **kwargs)
        token = _NOTES.set(())
        try:
            from .couple_chart import ChartDoesNotFit   # it imports this module

            people, first, texts = 0, None, set()
            depth = lambda sheet: (sheet.generations, getattr(sheet, "descendant_generations", 0) or 0)
            for _ in range(5):
                try:
                    sheet = layout(*args, **kwargs)
                except ChartDoesNotFit:
                    if first is None:
                        raise
                    sheet = None   # the notes have no room on a sheet that was asked for exactly
                if first is not None and (sheet is None or any(now < was for now, was in zip(depth(sheet), depth(first)))):
                    first.warnings.append("The footer has no room to explain the signs and missing years.")
                    return first
                first = first or sheet
                # The line takes room itself, so the count can still grow. It never says fewer than are missing.
                people = max(people, getattr(sheet, "years_left_out", 0))
                texts.update(text.text for page in sheet.pages for text in page.texts)   # of all passes: signs only join
                notes = tuple(filter(None, (
                    sign_legend(texts, sheet.chart.locale),
                    left_out_note(people, sheet.chart.locale))))
                if set(notes) <= set(_NOTES.get()):
                    break
                _NOTES.set(notes)
            return sheet
        finally:
            _NOTES.reset(token)
    return draw
