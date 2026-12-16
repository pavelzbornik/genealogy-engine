"""Find short OCR excerpts and possible explicit glosses in Kotík's text.

Keep lists and unclear readings as context only. Even a direct gloss is
the book's uncorrected OCR, never a verified modern interpretation.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


@lru_cache(maxsize=8)
def _tokens(text: str) -> dict[str, list[tuple[int, int]]]:
    """Use original offsets even when folding changes the length of a word."""
    from .kotik import fold

    found: dict[str, list[tuple[int, int]]] = {}
    for match in re.finditer(r"[^\W\d_]+", text):
        word = match.group()
        if word[0].isupper():
            found.setdefault(fold(word), []).append(match.span())
    return found


# A parenthesis often points to another spelling or entry. An equals sign
# usually introduces a definition, ending at the next punctuation mark.
_DEFINITION = re.compile(r"\s*(?:\(([^();]{2,180})\)|=\s*([^.,;:()=]{2,180})(?=[.,;]|$))")
_REFERENCE = re.compile(
    r"^(?:(?:[vmns]|ps)[.,]|(?:viz|též|také|psáno|místo|sr|srov|a|i|neb|nebo)\b)", re.IGNORECASE
)


def _gloss(text: str, end: int) -> str:
    match = _DEFINITION.match(text, end)
    if not match:
        return ""
    value = (match[1] or match[2]).strip()
    if _REFERENCE.match(value) or not any(c.isalpha() for c in value):
        return ""
    return value


def ranked_passage(name: str, lines: list[str], *, short=False) -> tuple[str, str, bool]:
    """Match a complete surname, preferring exact accents and a direct gloss."""
    from .kotik import fold

    text = unicodedata.normalize("NFC", " ".join(lines))
    hits = _tokens(text).get(fold(name))
    if not hits:
        return "", "", False

    spelling = unicodedata.normalize("NFC", name).casefold()

    def rank(span: tuple[int, int]) -> tuple[bool, bool]:
        start, end = span
        return text[start:end].casefold() == spelling, bool(_gloss(text, end))

    start, end = max(hits, key=rank)
    if short:
        # Keep a direct gloss or the immediate list context. A broken opening
        # parenthesis often belongs to an unreadable copy of a better entry.
        fragment = text[end:].split(";", 1)[0]
        if fragment.lstrip().startswith("("):
            if ")" not in fragment:
                return "", "", False
            right = end + fragment.index(")") + 1
            left = start
        else:
            left = text.rfind(";", 0, start) + 1
            if start - left > 40:
                left = start
            right = end + len(fragment)
        return text[left:right].strip()[:180], _gloss(text, end), text[start:end].casefold() == spelling
    left = max(0, start - 80)
    right = min(len(text), left + 360)
    if left:
        space = text.find(" ", left - 1, start)
        if space != -1:
            left = space + 1
    if right < len(text):
        space = text.rfind(" ", end, right + 1)
        if space != -1:
            right = space
    return text[left:right].strip(), _gloss(text, end), text[start:end].casefold() == spelling


def passage(name: str, lines: list[str]) -> tuple[str, str]:
    return ranked_passage(name, lines)[:2]
