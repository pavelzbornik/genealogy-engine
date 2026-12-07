"""Extraction coverage: ages, occupations and names a record's text has and its bundle lacks."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.calendars import fold_ascii
from engine.core.extraction_coverage import Participant, coverage_findings, name_key, names_match
from engine.core.ontology import load_ontology

ACTS = json.loads((ROOT / "tests" / "fixtures" / "coverage" / "acts.json").read_text(encoding="utf-8"))
ACTS.pop("_note")


def _run(act, participants=None, checks=("age", "occupation", "name")):
    parts = [Participant(names=p["names"], age_text=p.get("age_text", ""), occupation=p.get("occupation", ""),
                         role=p["role"]) for p in (participants if participants is not None else act["participants"])]
    return coverage_findings(act["orig"], act["translation"], parts, load_ontology(act["adapters"]), checks=checks,
                             extra_names=act["known_names"])


@pytest.mark.parametrize("name", sorted(ACTS))
def test_complete_extraction_has_no_findings(name):
    assert [(f.check, f.text) for f in _run(ACTS[name])] == []


@pytest.mark.parametrize("name", sorted(ACTS))
def test_dropped_age_is_found(name):
    act = ACTS[name]
    for i, p in enumerate(act["participants"]):
        if not p.get("age_text"):
            continue
        parts = copy.deepcopy(act["participants"])
        parts[i]["age_text"] = ""
        found = [f.value for f in _run(act, parts, checks=("age",))]
        assert found == [f"{int(p['age_text'])} year"], (name, p)


@pytest.mark.parametrize("name", sorted(ACTS))
def test_dropped_occupation_is_found(name):
    act = ACTS[name]
    for i, p in enumerate(act["participants"]):
        if not p.get("occupation") or p["role"] == "officiant":
            continue
        # Another participant with the same occupation ("domkář", "domkářka") still covers the word.
        if any(fold_ascii(q.get("occupation", ""))[:5] == fold_ascii(p["occupation"])[:5]
               for j, q in enumerate(act["participants"]) if j != i):
            continue
        parts = copy.deepcopy(act["participants"])
        parts[i]["occupation"] = ""
        found = [f.check for f in _run(act, parts, checks=("occupation",))]
        assert found == ["occupation"], (name, p)


def test_dropped_witness_is_found_by_every_check():
    act = ACTS["fr_civil_birth"]
    parts = [p for p in act["participants"] if p["names"] != ["Claude Morel"]]
    found = {(f.check, f.value) for f in _run(act, parts)}
    assert ("age", "28 year") in found
    assert ("occupation", "menuisier") in found
    assert ("name", "Claude Morel") in found


def test_finding_offsets_point_into_the_text():
    act = ACTS["fr_civil_birth"]
    parts = [p for p in act["participants"] if p["names"] != ["Claude Morel"]]
    for f in _run(act, parts):
        source = act["orig"] if f.field == "orig" else act["translation"]
        assert source[f.start:f.end] == f.text


def test_repeated_heading_age_needs_one_participant():
    act = ACTS["fr_civil_death"]
    assert act["orig"].count("70 ans") == 1 and "soixante et dix ans" in act["orig"]
    assert _run(act, checks=("age",)) == []


def test_occupation_in_a_surname_is_not_an_occupation():
    act = {"adapters": ["fr"], "orig": "parrain Pierre Marchand, marraine Anne Berger.", "translation": "",
           "known_names": [], "participants": [{"role": "godparent", "names": ["Pierre Marchand"]},
                                               {"role": "godparent", "names": ["Anne Berger"]}]}
    assert _run(act) == []


def test_two_pairs_in_one_age_text():
    act = {"adapters": ["cz"], "orig": "Josefa, 20 a 3 měsíce", "translation": "", "known_names": [],
           "participants": [{"role": "bride", "names": ["Josefa"], "age_text": "20 a 3 měsíce"}]}
    assert _run(act, checks=("age",)) == []


def test_place_after_a_place_word_is_not_a_name():
    act = {"adapters": ["fr"], "orig": "Jean Roux, domicilié à Montbrison, et natif de Vienne.", "translation": "",
           "known_names": [], "participants": [{"role": "principal", "names": ["Jean Roux"]}]}
    assert _run(act, checks=("name",)) == []


@pytest.mark.parametrize("a, b", [
    ("Guilliaume", "Guillaume"), ("Bonet", "Bonnet"), ("Catharinae", "Catharina"), ("Jaques", "Jacques"),
    ("Philippi", "Philippe"), ("Dvořáka", "Dvořák"), ("Svobody", "Svoboda"), ("Annam", "Anna"),
])
def test_name_variants_match(a, b):
    assert names_match(name_key(a), name_key(b))


@pytest.mark.parametrize("a, b", [("Pierre", "Jean"), ("Roux", "Rey"), ("Martin", "Morel")])
def test_different_names_do_not_match(a, b):
    assert not names_match(name_key(a), name_key(b))


def test_single_word_is_reported_only_when_it_is_a_known_given_name():
    act = {"adapters": ["fr"], "orig": "Jean Roux, en présence de Claude et de Savoie.", "translation": "",
           "known_names": [], "participants": [{"role": "principal", "names": ["Jean Roux"]}]}
    ont = load_ontology(["fr"])
    parts = [Participant(names=["Jean Roux"], role="principal")]
    assert coverage_findings(act["orig"], "", parts, ont, checks=("name",)) == []
    found = coverage_findings(act["orig"], "", parts, ont, checks=("name",), given_names=["Claude", "Jean"])
    assert [f.text for f in found] == ["Claude"]


def test_numbers_and_saints_are_not_names():
    act = {"adapters": ["fr"], "orig": "Le Vingt Cinq février, curé de Saint Michel, Jean Roux.", "translation": "",
           "known_names": [], "participants": [{"role": "principal", "names": ["Jean Roux"]}]}
    assert _run(act, checks=("name",)) == []


def test_one_person_must_hold_the_name():
    act = {"adapters": ["fr"], "orig": "fils de Pierre Rosie, parrain Jean Roux.", "translation": "",
           "known_names": [], "participants": [{"role": "father", "names": ["Pierre Rosi"]},
                                               {"role": "godparent", "names": ["Paul Roux"]}]}
    assert [f.text for f in _run(act, checks=("name",))] == ["Jean Roux"]


def test_lowercase_surname_of_a_participant_is_not_an_occupation():
    act = {"adapters": ["fr"], "orig": "fille de feu andré et de deffuncte anne mercier, habitante audit lieu.",
           "translation": "", "known_names": [], "participants": [{"role": "mother", "names": ["Anne Mercier"]}]}
    assert _run(act, checks=("occupation",)) == []
