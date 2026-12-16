"""Illustrative OCR fragments, independent of the scanned volume."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.cz.kotik_passage import passage


def test_gloss_can_span_lines_and_survives_missing_accents():
    lines = ["Polníček (od pole), Hajenik (ten, kdo", "bydlí v háji); Podskalík (pod skálou)."]
    text, gloss = passage("HÁJENÍK", lines)
    assert "Hajenik (ten, kdo bydlí v háji)" in text
    assert gloss == "ten, kdo bydlí v háji"


def test_whole_names_only():
    assert passage("Hájeník", ["Zahájeník, Hájeníkovský (od háje)."]) == ("", "")
    assert passage("", ["Zahájeník"]) == ("", "")
    assert passage("Hájeník", []) == ("", "")


def test_same_spelling_has_priority_when_accents_distinguish_entries():
    lines = ["Saleník (od salaše), Šaleník (ze Šalenic);"]
    assert passage("šaleník", lines)[1] == "ze Šalenic"
    assert passage("Saleník", lines)[1] == "od salaše"


def test_prefer_direct_explanation_to_earlier_mention():
    lines = ["Hájeník, Podskalík, Ořešník.", "Hájeník = kdo les hlídá; Lesík = malý les."]
    assert passage("Hájeník", lines)[1] == "kdo les hlídá"


@pytest.mark.parametrize(
    "suffix",
    [
        ", Podskalík (pod skálou)",
        " (v. Podskalík)",
        " (a Podskalík)",
        " (m. Podskalík)",
        " (též Hájník)",
        " (z lesa; Podskalík (ze skály)",
        " (v lese, Podskalík (pod skálou)",
        " (123)",
        " (v lese",
        " (v, Hájník)",
        " (ps. Hájník)",
        " (místo Hájník)",
    ],
)
def test_no_gloss_from_variant_cross_reference_or_broken_parens(suffix):
    context, gloss = passage("Hájeník", ["Hájeník" + suffix])
    assert "Hájeník" in context
    assert not gloss


def test_context_stays_short_even_with_long_lines():
    line = "Jiný, " * 120 + "Hájeník, " + "Další, " * 120
    context, gloss = passage("Hájeník", [line])
    assert "Hájeník" in context
    assert len(context) <= 360
    assert not gloss
