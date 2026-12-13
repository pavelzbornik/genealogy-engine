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


# Czech workspace: registers that mix Czech, Latin and German in tabular entries.

def _cz(orig, names=(), checks=("age", "occupation", "name"), age_text="", given_names=(), adapters=("cz",)):
    parts = [Participant(names=[n], age_text=age_text if i == 0 else "", role="principal" if i == 0 else "mentioned")
             for i, n in enumerate(names)]
    return [(f.check, f.value) for f in coverage_findings(orig, "", parts, load_ontology(list(adapters)), checks=checks,
                                                          given_names=given_names)]


@pytest.mark.parametrize("orig, ages", [
    ("[Věk] 102 ½ let", ["102 year"]),
    ("[Alter] 1½ Jahr", ["1 year"]),
    ("Pavla Malá, 32 a 10/12 roku, vdova", []),
    ("Josef Beneš, 30 5/12 Jahre, ledig", []),
])
def test_fractions_are_not_ages(orig, ages):
    assert [v for c, v in _cz(orig, checks=("age",))] == ages


def test_age_with_a_fraction_in_the_bundle_matches():
    assert _cz("[Alter] 1½ Jahr", names=["Anna Malá"], checks=("age",), age_text="1½ Jahr") == []


@pytest.mark.parametrize("orig", [
    "syn Pavla Malého, devět měsíců po jejich svatbě",
    "Křestní list byl vydán šest dní před oddavkami.",
    "Povolení vystavil úředník o šest dní dříve.",
])
def test_time_span_in_a_note_is_not_an_age(orig):
    assert _cz(orig, checks=("age",)) == []


def test_german_date_after_a_folio_is_not_an_age():
    orig = "Der Bräutigam wurde laut Taufbuch II fol. 12 den 3. Mai 1850 geboren."
    assert _cz(orig, checks=("age",)) == []
    assert _cz("Matrika uvádí věk 1 den.", checks=("age",)) == [("age", "1 day")]


@pytest.mark.parametrize("orig, ages", [
    ("Anna, dcera, zemřela stára 5 dnj", ["5 day"]),
    ("Jan, syn, zemřel stár 7 měsjců", ["7 month"]),
])
def test_old_czech_spellings_of_age_units(orig, ages):
    assert [v for c, v in _cz(orig, checks=("age",))] == ages


@pytest.mark.parametrize("orig", [
    "a jeho manželky Ludmily rozené Kolář z Lhoty",
    "a matky Doroty roz. Švec z Lhoty",
    "und der Rosalia ux. geb. Schneider von Neudorf",
    "und der Anna geborene Weber aus Neudorf",
])
def test_maiden_surname_is_not_an_occupation(orig):
    assert _cz(orig, checks=("occupation",)) == []


def test_capitalised_occupation_after_a_place_word_is_a_place():
    assert _cz("kmotr Jan Beneš ze Sluh; Josephus Kraus ex Sluh", checks=("occupation",)) == []


def test_column_label_is_not_an_occupation():
    assert _cz("[Úředníci] Karel Novák, okresní hejtman", checks=("occupation",)) == []
    assert _cz("Rozálie, dcera Tomáše [Kováře?] a Doroty.", checks=("occupation",)) == [("occupation", "kovar")]


def test_surname_after_an_abbreviated_given_name_is_not_an_occupation():
    assert _cz("[Křtil] Jos. Kolář, koop.\n[Pohřbil] Jos. Weber, Kpl.", checks=("occupation",)) == []
    assert _cz("Johann Gruber, kath. Rel. Häusler in Neudorf", checks=("occupation",)) == [("occupation", "hausler")]


@pytest.mark.parametrize("orig, names", [
    ("Baptizavi Wenceslaum filium Georgii Novak et Catharinae", ["Václav Novák", "Jiří Novák", "Kateřina Nováková"]),
    ("Parentes Adalbertus Beneš et Ludmilla", ["Vojtěch Beneš", "Lidmila Benešová"]),
    ("Johannes Kraus Bauer, Gregorius Kraus", ["Jan Kraus", "Řehoř Kraus"]),
])
def test_latin_and_german_given_names_match_czech_ones(orig, names):
    assert _cz(orig, names=names, checks=("name",)) == []


@pytest.mark.parametrize("orig, names", [
    ("Baptizavi Georgio Novak", ["Jiří Novák"]), ("Patrinus Nicolao Beneš", ["Mikuláš Beneš"]),
])
def test_latin_given_names_match_czech_ones_with_the_french_groups_loaded(orig, names):
    # French groups that share a form with a Czech group are one name, so their case-form keys stay usable
    assert _cz(orig, names=names, checks=("name",), adapters=("cz", "fr")) == []


@pytest.mark.parametrize("orig", [
    "Kateřina Malá, Manželka Pavla",
    "[Nevěsta] Sponsa Kateřina Malá",
    "[Kmotři] Levans Kateřina Malá, Curatus Pavel Malý",
    "Mense Aprilis contraxit Pavel Malý",
])
def test_formula_words_and_their_forms_are_not_names(orig):
    assert _cz(orig, names=["Kateřina Malá", "Pavel Malý"], checks=("name",), given_names=["Pavel", "Kateřina"]) == []


@pytest.mark.parametrize("orig", [
    "Johann Gruber, von dem Ort Neudorf.",
    "aus dem hierpfarrlichen Geburtsbuche Tom. V fol. 105, Johann Gruber",
    "Johann Gruber, III. Ersatzkompagnie",
    "Johann Gruber. Lev: Johanna Gruber",
])
def test_lone_word_that_is_not_a_given_name_is_not_reported(orig):
    assert _cz(orig, names=["Johann Gruber", "Johanna Gruber"], checks=("name",),
               given_names=["Johann", "Johanna", "Leo III", "Lewis", "Mathias"]) == []


def test_place_after_an_old_spelling_place_word_is_not_a_name():
    orig = "Jan Beneš, sedlák w Horní Lhotě; Johann Gruber v. Ober Neudorf"
    assert _cz(orig, names=["Jan Beneš", "Johann Gruber"], checks=("name",)) == []


def test_unextracted_godparent_is_still_reported():
    orig = "[Kmotři] Wenceslaus Beneš, Catharina Malá"
    assert _cz(orig, names=["Václav Beneš"], checks=("name",)) == [("name", "Catharina Malá")]


@pytest.mark.parametrize("adapter, orig, found", [
    ("fr", "contrat de mariage reçu par Me Sabrou, notaire à Lens.", "Sabrou"),
    ("fr", "ayant reçu la remise de Sr Malet, vicaire.", "Malet"),
    ("cz", "Beistand Herr Gruber aus Neudorf", "Gruber"),
    ("cz", "svědek pan Beneš z Lhoty", "Beneš"),
])
def test_lone_surname_after_a_title_is_a_person(adapter, orig, found):
    parts = [Participant(names=["Jean Roux"], role="principal")]
    texts = [f.text for f in coverage_findings(orig, "", parts, load_ontology([adapter]), checks=("name",))]
    assert found in texts


def test_name_that_is_also_a_number_word_is_a_name():
    orig = "[Kmotři] Lev.: P. Pavel Otto, test.: Vít Malý. [Otec] Otto Karl Gruber"
    found = _cz(orig, names=["Vít Malý", "Pavel Beneš", "Karl Gruber"], checks=("name",))
    assert found == [("name", "Pavel Otto")]


def test_year_written_out_is_not_a_name():
    act = {"adapters": ["fr"], "orig": "L'an Mille Sept Cens Cinquante, Jean Roux.", "translation": "",
           "known_names": [], "participants": [{"role": "principal", "names": ["Jean Roux"]}]}
    assert _run(act, checks=("name",)) == []


@pytest.mark.parametrize("orig, names, found", [
    ("Kmotra Johanna Novak z Lhoty", ["Jan Novák"], "Johanna Novak"),
    ("Kmotra Antonia Gruber", ["Antonín Gruber"], "Antonia Gruber"),
])
def test_given_name_group_does_not_join_a_man_and_a_woman(orig, names, found):
    assert _cz(orig, names=names, checks=("name",)) == [("name", found)]


def test_time_written_out_is_not_a_name():
    act = {"adapters": ["fr"], "orig": "Jean Roux, à Cinq Heures du soir.", "translation": "",
           "known_names": [], "participants": [{"role": "principal", "names": ["Jean Roux"]}]}
    assert _run(act, checks=("name",)) == []


def test_month_abbreviation_is_not_a_given_name():
    assert _cz("am 3. Aug. Schneider Johann Gruber", checks=("occupation",)) == [("occupation", "schneider")]


def test_lone_given_name_at_the_end_of_a_sentence_is_reported():
    assert _cz("Kmotr Wenceslao.", names=["Jan Beneš"], checks=("name",), given_names=["Wenceslaus Malý"]) \
        == [("name", "Wenceslao")]
    assert _cz("Kmotr Mat.", names=["Jan Beneš"], checks=("name",), given_names=["Mathias Malý"]) == []


def test_uncertain_reading_in_a_cell_is_not_a_column_label():
    assert _cz("| [Kovář?] | Jan |", checks=("occupation",)) == [("occupation", "kovar")]


@pytest.mark.parametrize("orig, names", [
    ("Patris Antonii Swoboda venatoris loci", ["Antonín Svoboda"]),
    ("[Mutter] Johanna uxor, kath.", ["Jana Malá"]),
    ("[Ženich] Johan Branda Inmann", ["Jan Branda"]),
    ("Patrona ma S. Tomasse. Patron ma Swaty Filipa.", ["Jan Beneš"]),
])
def test_case_forms_of_shared_keys_and_saints(orig, names):
    assert _cz(orig, names=names, checks=("name",), given_names=["Tomáš", "Jakub", "Johanna"]) == []


def test_abbreviated_given_name_that_starts_a_formula_word_is_still_a_name():
    assert _cz("[Kmotr] Mat. Kovář z Lhoty", checks=("occupation",)) == []


def test_virgo_before_a_name_is_not_a_place():
    found = _cz("Sponsa virg. Catharina Malá, ad B. Virg. Mariam", names=["Pavel Beneš"], checks=("name",))
    assert found == [("name", "Catharina Malá")]


def test_genitive_of_jan_matches_the_german_form():
    assert _cz("syn Jana Nováka", names=["Johann Novák"], checks=("name",)) == []


def test_english_certificate_reports_the_unextracted_mother_only():
    act = ACTS["en_death_certificate"]
    parts = [p for p in act["participants"] if p["role"] != "mother"]
    assert [(f.check, f.text) for f in _run(act, parts)] == [("name", "Rosa Kessler")]


@pytest.mark.parametrize("orig, age_text", [
    ("John Doe, age 30 min., birthplace Elm Creek", "30 min."),
    ("John Doe, age 5 hours, birthplace Elm Creek", "5 hours"),
])
def test_an_extracted_age_in_minutes_or_hours_is_found_in_the_text(orig, age_text):
    parts = [Participant(names=["John Doe"], age_text=age_text, role="principal")]
    assert coverage_findings(orig, "", parts, load_ontology(["global"]), checks=("age",)) == []
