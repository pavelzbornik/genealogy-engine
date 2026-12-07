"""Language pattern files for extraction coverage and the ontology accessors that merge them."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.calendars import fold_ascii
from engine.core.numbers import parse_age, parse_ages
from engine.core.ontology import COVERAGE_LANGUAGES, load_ontology

LANG_DIR = ROOT / "engine" / "ontology" / "coverage"


def test_adapters_declare_languages():
    assert load_ontology(["fr"]).languages() == ["fr", "la"]
    assert load_ontology(["cz"]).languages() == ["cs", "de", "la"]
    assert load_ontology(["it"]).languages() == ["it", "la"]
    assert load_ontology(["cz", "fr"]).languages() == ["cs", "de", "la", "fr"]
    assert load_ontology(["global"]).languages() == list(COVERAGE_LANGUAGES)
    assert load_ontology(["cz", "at", "global"]).languages() == ["cs", "de", "la", "en"]


def test_no_adapter_with_languages_means_all():
    assert load_ontology(["at"]).languages() == list(COVERAGE_LANGUAGES)


def test_extra_languages_add_to_the_declared_ones():
    assert load_ontology(["fr", "global"]).languages() == ["fr", "la", "en"]


@pytest.mark.parametrize("lang", COVERAGE_LANGUAGES)
def test_language_file_is_ascii_and_compiles(lang):
    data = json.loads((LANG_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    for key in ("age_patterns", "units", "occupations", "endings", "formula_words", "place_before", "surname_before",
                "title_words", "role_cues"):
        assert key in data, key
    for pat in data["age_patterns"]:
        assert "(?P<n>" in pat
        re.compile(pat)
    for pat in data["place_before"] + data["surname_before"]:
        re.compile(pat)
    groups = [w for g in data.get("given_name_groups", []) for w in g.split()]
    for word in data["occupations"] + data["formula_words"] + data["title_words"] + groups:
        assert word == fold_ascii(word), word


@pytest.mark.parametrize("adapter, text, age", [
    ("fr", "Pierre Roux, âgé de soixante-deux ans, cultivateur", (62, "year")),
    ("fr", "décédée âgée d’environ trois mois", (3, "month")),
    ("fr", "Jean, aagé de 40 ans", (40, "year")),
    ("cz", "Jan Novák, domkář, 25 let", (25, "year")),
    ("cz", "[Věk] 29", (29, "year")),
    ("cz", "zemřelo stáří 3 měsíce", (3, "month")),
    ("cz", "Joannes annorum circiter sexaginta", (60, "year")),
    ("cz", "gestorben im Alter von 45 Jahren", (45, "year")),
    ("it", "Giovanni Rossi, di anni venticinque, contadino", (25, "year")),
    ("it", "morta di 30 anni", (30, "year")),
    ("global", "7. Age 26 years 5 months 16 days", (26, "year")),
    ("global", "7. Age 26 years 5 months 16 days", (5, "month")),
    ("global", "7. Age 26 years 5 months 16 days", (16, "day")),
    ("global", "[7] age 51 y 1 m 22 d", (51, "year")),
    ("global", "[7] age 51 y 1 m 22 d", (1, "month")),
    ("global", "[7] age 51 y 1 m 22 d", (22, "day")),
    ("global", "Age 3 months 25 days", (25, "day")),
    ("global", "aged 3 m 4 d", (3, "month")),
    ("global", "age 84 y 0 m 11 d", (84, "year")),
    ("global", "Thomas Brandt, aged 78 years, farmer", (78, "year")),
    ("global", "aged 3 months", (3, "month")),
    ("global", "Age 78 years 3 months", (3, "month")),
    ("global", "Name Emma Hale | Age 19 | Residence", (19, "year")),
    ("global", "died at the age of 64", (64, "year")),
    ("global", "he was 84 years old", (84, "year")),
    ("global", "DIED NOV. 4, 1898, AGED 3 YS. 10 MS. 14 DS.", (14, "day")),
])
def test_age_patterns_find_the_age(adapter, text, age):
    ont = load_ontology([adapter])
    folded = fold_ascii(text.replace("’", "'"))
    found = set()
    for rx, units in ont.age_patterns():
        for m in rx.finditer(folded):
            unit = m.groupdict().get("unit") or ""
            value = parse_age(f"{m.group('n')} {unit}", units)
            if value:
                found.add(value)
    assert age in found


@pytest.mark.parametrize("text", [
    "head, Mar 1856, married 25 years, immigrated 1873, 27 years in US",
    "length of residence 20 yrs; in U.S. 40 yrs",
    "Typhoid (14 ds.); contributory lobar pneumonia (7 ds.)",
    "Thomas Brandt, 78, died 20 June 1979",
    "Index Number 41 | Age 0 years",
    "Length of stay 77 yrs 10 mos. Usual residence",
    "in U.S. 40 yrs 3 mos",
    "Length of residence: At place of death 20 yrs. 3 mos. 5 ds. In the State 40 yrs. 2 mos.",
    "How long in U.S., if of foreign birth? 40 yrs. 3 mos.",
    "Contributory: arteriosclerosis (duration) 3 yrs. 2 mos.",
    "Chronic nephritis, 2 yrs. 6 mos.",
    "the said male is over the age of 21 years and the female over the age of 18 years",
    "the groom being not under 21 years of age",
    "Augustus 3 yrs 1 mo",
    "the groom is 21 years of age or over",
    "both being 21 years of age and upwards",
    "being of the age of 21 years or over",
    "the bride being over the age of 18 years or upwards",
])
def test_english_durations_are_not_ages(text):
    ont = load_ontology(["global"])
    assert [m.group(0) for rx, _ in ont.age_patterns() for m in rx.finditer(fold_ascii(text))] == []


@pytest.mark.parametrize("text", ["Age 24 M | W", "Age 61 D", "Age 11 d"])
def test_lone_letter_after_an_age_is_not_read(text):
    # "M" may be married or months, "D" divorced or days: the age is left unread.
    ont = load_ontology(["global"])
    assert [m.group(0) for rx, _ in ont.age_patterns() for m in rx.finditer(fold_ascii(text))] == []


def test_days_old_after_years_and_months_is_not_an_age_of_its_own():
    text = "at his death 19 years, 8 months and 3 days old"
    matches = [m.group(0) for rx, _ in load_ontology(["global"]).age_patterns() for m in rx.finditer(text)]
    assert "3 days old" not in matches


def test_english_ages_in_the_bundle_parse_with_their_units():
    assert parse_ages("51 y 1 m 22 d", load_ontology(["global"]).age_units()) == [(51, "year"), (1, "month"),
                                                                                     (22, "day")]


def test_role_cues_merge_languages():
    cues = load_ontology(["cz"]).role_cues()
    assert any("taufpat" in p for p in cues["godparent"])
    assert any("porodni" in p for p in cues["midwife"])
    assert any("patrin" in p for p in cues["godparent"])
    assert not any("levatrice" in p for p in cues.get("midwife", []))


def test_occupations_and_formula_words():
    ont = load_ontology(["fr"])
    stems = {stem for stem, _ in ont.occupations()}
    assert "cultivateur" in stems and "agricola" in stems and "sedlak" not in stems
    assert "lequel" in ont.formula_words() and "baptizavi" in ont.formula_words()
    assert ont.place_before()
    assert "farmer" in {stem for stem, _ in load_ontology(["global"]).occupations()} and "farmer" not in stems


def test_every_occupation_stem_can_match():
    from engine.core.extraction_coverage import _normalize

    short = [stem for stem, endings in load_ontology(["fr", "cz", "it"]).occupations()
             if len(_normalize(stem, tuple(endings))) < 4]
    assert short == []
