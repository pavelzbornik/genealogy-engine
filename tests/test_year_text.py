"""A year with its certainty in words, the same in Python and on the website."""
from __future__ import annotations

import copy
import json
import pickle
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.book_model import strings_for
from engine.core.couple_chart import _years
from engine.core.book_model import _person_date
from engine.core.year_text import (count_years, explains_signs, fitting_years, life_years, narrow_years, short_years, sign_legend, sign_notes,
                                   year_rows, year_text, written_year)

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


@pytest.mark.parametrize("locale,date,precision,text", [
    ("cs", None, "approx", "asi 1847"), ("cs", "1847-03", "before", "před 3/1847"), ("fr", "1847-03", "after", "après 03/1847"),
    ("en", "1847-03-05", "exact", "5 Mar 1847"), ("cs", None, "range", "1847/1850"), ("cs", None, "year", "1847")])
def test_a_books_vital_line_says_how_certain_the_date_is(locale, date, precision, text):
    person = {"birth_date": date, "birth_year": 1847, "birth_precision": precision, "birth_year_end": 1850}
    assert _person_date(person, "birth", locale).replace("\u00a0", " ") == text


def test_a_book_without_a_date_shows_no_word():
    assert _person_date({"death_date": None, "death_year": None, "death_precision": "before"}, "death", "cs") == ""


def test_a_text_takes_signs_only_where_its_words_do_not_fit():
    words = life_years((1850, "approx", None), (1902, "before", None), "cs", "*", "†")
    assert fitting_years(words, len, len(words)) == words
    assert fitting_years(words, len, len(words) - 1) == "≈1850–<1902"
    assert short_years("1854–1920/1930") == "1854–1920/30" and short_years("1895/1905–1950") == "1895/1905–1950"
    assert short_years("*\u00a01850") == "*\u00a01850" and fitting_years("", len, 0) == ""
    assert sign_legend(["≈1850–<1902", "1850"], "fr") == "≈ vers · < avant" and sign_legend(["1850"], "fr") == ""


@pytest.mark.parametrize("locale", ["cs", "fr", "en"])
def test_the_signs_are_the_same_from_the_text_and_from_the_dates(locale):
    for case in CASES:
        words = life_years(case["birth"], case["death"], locale, "*", "†")
        assert short_years(words) == life_years(case["birth"], case["death"], locale, "*", "†", short=True)


def test_rough_years_break_after_the_dash_only_when_the_signs_are_too_wide():
    words = "asi\u00a01850\u00a0– před\u00a01902"
    assert year_rows(words, len, 30) == [words] and year_rows(words, len, 11) == ["≈1850–<1902"]
    assert year_rows(words, len, 10) == narrow_years(words) == ["≈1850–", "<1902"]
    assert year_rows("1850–1902", len, 5) == narrow_years("1850–1902") == ["1850–1902"] and year_rows("", len, 5) == []
    assert narrow_years("*\u00a0asi\u00a01850") == ["*\u00a0≈1850"]


def test_a_written_year_stays_a_number():
    year = written_year(1880, "before", None, "fr")
    assert f"× {year}" == "× avant\u00a01880" and year < 1881 and year - 80 == 1800 and json.dumps([year]) == "[1880]"
    assert type(written_year(1880, "exact", None, "fr")) is int and written_year(None, "approx", None, "cs") is None


def test_ranges_count_as_two_years_in_either_form():
    assert count_years("1920/1930") == count_years("1920/30") == 2 and count_years("≈1850–<1902") == 2
    assert narrow_years("1895/1905–1950") == ["1895/1905–", "1950"]
    assert sign_legend(["Smith < Jones", "≈1850"], "en") == "≈ about"


@pytest.mark.parametrize("again", [copy.copy, copy.deepcopy, lambda year: pickle.loads(pickle.dumps(year))])
def test_a_rough_year_can_be_copied_and_sent_to_another_process(again):
    year = again(written_year(1850, "approx", None, "en"))
    assert year == 1850 and str(year) == year_text(1850, "approx", None, "en") != "1850"


def _sheet(text, up=2, down=2, left_out=0):
    page = SimpleNamespace(texts=[SimpleNamespace(text=text)])
    return SimpleNamespace(pages=[page], chart=SimpleNamespace(locale="en"), generations=up, descendant_generations=down,
                           years_left_out=left_out, warnings=[])


def test_the_footer_never_costs_a_descendant_generation():
    first = _sheet("≈1850", left_out=1)
    drawn = explains_signs(lambda: _sheet("", down=1) if sign_notes() else first)()
    assert drawn is first and "no room" in first.warnings[0]


def test_signs_that_come_and_go_are_all_explained():
    def layout():
        notes = " ".join(sign_notes())
        return _sheet(notes + " " + ("≈1850" if "before" in notes else "≈1850–<1902"))

    text = explains_signs(layout)().pages[0].texts[0].text
    assert "≈ about" in text and "< before" in text
