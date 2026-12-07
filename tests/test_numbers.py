"""Number words and ages written out in French, Czech, Latin, German and Italian registers."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.numbers import parse_age, parse_number

UNITS = {"ans": "year", "an": "year", "mois": "month", "jours": "day", "jour": "day", "semaines": "week",
         "let": "year", "mesice": "month", "dni": "day", "jahre": "year", "tage": "day"}


@pytest.mark.parametrize("text, value", [
    ("quatre-vingt-un", 81),
    ("soixante et dix", 70),
    ("septante", 70),
    ("dvacet pět", 25),
    ("fünfundvierzig", 45),
    ("sexaginta", 60),
    ("venticinque", 25),
    ("62", 62),
    ("vingt et un", 21),
    ("soixante-dix-neuf", 79),
    ("quatre-vingt-dix", 90),
    ("quatre-vingts", 80),
    ("dreiundzwanzig", 23),
    ("dreißig", 30),
    ("viginti quinque", 25),
    ("duodeviginti", 18),
    ("trentatré", 33),
    ("ventotto", 28),
    ("padesát", 50),
    ("pětadvacet", 25),
    ("čtyřicet", 40),
    ("cent deux", 102),
    ("trente-huit", 38),
    ("onze", 11),
])
def test_parse_number(text, value):
    assert parse_number(text) == value


@pytest.mark.parametrize("text", ["", "environ", "Pierre", "1886", "ans"])
def test_parse_number_rejects(text):
    assert parse_number(text) is None


@pytest.mark.parametrize("text, age", [
    ("81 ans 10 mois", (81, "year")),
    ("20 a 3 měsíce", (20, "year")),
    ("3 jours", (3, "day")),
    ("62", (62, "year")),
    ("environ 70", (70, "year")),
    ("soixante-deux ans", (62, "year")),
    ("trois semaines", (3, "week")),
    ("29 Jahre (1886)", (29, "year")),
])
def test_parse_age(text, age):
    assert parse_age(text, UNITS) == age


def test_parse_age_none():
    assert parse_age("majeur", UNITS) is None
    assert parse_age("", UNITS) is None
