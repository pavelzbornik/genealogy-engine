"""A year with its certainty in words, the same in Python and on the website."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.book_model import strings_for
from engine.core.couple_chart import _years
from engine.core.year_text import life_years, year_text

CASES = json.loads((ROOT / "tests" / "fixtures" / "year_texts.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["en"] or "nothing")
@pytest.mark.parametrize("locale", ["cs", "fr", "en"])
def test_life_years(case, locale):
    text = life_years(case["birth"], case["death"], locale, "*", "†")
    assert text.replace("\u00a0", " ") == case[locale]


@pytest.mark.parametrize("locale,text", [("cs", "asi 1850 – před 1902"), ("fr", "vers 1850 – avant 1902"),
                                         ("en", "about 1850 – before 1902")])
def test_charts_write_the_words_in_their_language(locale, text):
    row = {"birth_year": 1850, "birth_precision": "approx", "death_year": 1902, "death_precision": "before"}
    assert _years(row, strings_for(locale)).replace("\u00a0", " ") == text


def test_a_word_never_leaves_its_year_and_other_locales_read_english():
    assert year_text(1850, "approx", None, "fr") == "vers\u00a01850"
    assert year_text(1850, "approx", None, "fr-CA") == "vers\u00a01850"
    assert year_text(1850, "before", None, "de") == "before\u00a01850"
