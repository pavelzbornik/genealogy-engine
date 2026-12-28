"""The years that a free text such as a log entry's `years` names: "January 1714 to December 1732", "1908, 1942-1950".

engine/web/src/lib/yearSpans.ts does the same for the website. Both read their words from ontology/year_spans.json and are
tested on tests/fixtures/year_spans.json."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from functools import lru_cache
from typing import List, Tuple

# [0-9] and not \d, which means more here than in JavaScript.
_YEAR = re.compile(r"(?<![0-9])(?:1[0-9]{3}|20[0-9]{2})(?![0-9])")


@lru_cache(maxsize=1)
def _patterns():
    """What may stand between the years of a range, and the "70" of 1865-70, which is not the day of a second date."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ontology", "year_spans.json")
    with open(path, encoding="utf-8") as f:
        words = json.load(f)
    joins, fillers = ("|".join(re.escape(w) for w in sorted(words[key], key=len, reverse=True)) for key in ("joins", "fillers"))
    between = re.compile(rf"(?:[-./][0-9]{{1,2}}){{0,2}}\)?\s*(?:[-–—]+|\.{{2,}}|…|(?:{joins})(?![^\W\d_]))"
                         rf"(?:\s*(?:(?:{fillers})(?![^\W\d_])|[0-9]{{1,2}})[-./]?){{0,6}}\s*")
    short = re.compile(rf"\s*[-–—/]\s*([0-9]{{2}})(?![0-9]|\s*[-./]?\s*(?:[0-9]|(?:{fillers})(?![^\W\d_])))")
    return between, short


def _fold(text: str) -> str:
    """Lower case without accents, but a French "à" stays: a Czech "a" means "and"."""
    kept = unicodedata.normalize("NFC", text).lower().replace("’", "'").replace("à", "\0")
    return "".join(c for c in unicodedata.normalize("NFD", kept) if not unicodedata.combining(c)).replace("\0", "à")


def parse_year_spans(text: str) -> List[Tuple[int, int]]:
    """Ranges and single years in the order they stand, each as (first, last)."""
    text = _fold(text or "")
    spans: List[Tuple[int, int]] = []
    end = None
    between, abbreviated = _patterns()
    for m in _YEAR.finditer(text):
        first = last = int(m.group())
        stop = m.end()
        short = abbreviated.match(text, stop)
        if short and int(short.group(1)) > max(12, first % 100):    # up to 12 it could be a month
            last, stop = first - first % 100 + int(short.group(1)), short.end()
        if end is not None and between.fullmatch(text, end, m.start()):
            a, b = spans.pop()
            first, last = min(a, first), max(b, last)
        spans.append((first, last))
        end = stop
    return spans
