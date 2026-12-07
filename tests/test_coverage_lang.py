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
from engine.core.numbers import parse_age
from engine.core.ontology import COVERAGE_LANGUAGES, load_ontology

LANG_DIR = ROOT / "engine" / "ontology" / "coverage"


def test_adapters_declare_languages():
    assert load_ontology(["fr"]).languages() == ["fr", "la"]
    assert load_ontology(["cz"]).languages() == ["cs", "de", "la"]
    assert load_ontology(["it"]).languages() == ["it", "la"]
    assert load_ontology(["cz", "fr"]).languages() == ["cs", "de", "la", "fr"]


def test_no_adapter_with_languages_means_all():
    assert load_ontology(["global"]).languages() == list(COVERAGE_LANGUAGES)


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


def test_every_occupation_stem_can_match():
    from engine.core.extraction_coverage import _normalize

    short = [stem for stem, endings in load_ontology(["fr", "cz", "it"]).occupations()
             if len(_normalize(stem, tuple(endings))) < 4]
    assert short == []
