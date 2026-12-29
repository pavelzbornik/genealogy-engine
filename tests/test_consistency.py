"""Cross-record consistency: names and facts recorded per participant, compared across one person's records."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.edits import add_event_participant, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import ValidationError, apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    return root


def _bundle(rec_id, ev_id, orig, recorded=None, person="I1", kind="baptism", date="1890-03-02"):
    part = {"person_id": person, "role": "principal"}
    if recorded is not None:
        part["recorded"] = recorded
    return {
        "record": {"id": rec_id, "volume_id": "vol_x", "kind": kind, "date": date,
                   "title": "Record", "summary": "A record.", "transcription": {"orig": orig}},
        "events": [{"id": ev_id, "kind": kind, "date": date, "place_id": "pl_x", "participants": [part]}],
    }


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def _db_recorded(root, event_id, person_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        row = con.execute("SELECT recorded_json FROM event_participants WHERE event_id=? AND person_id=?",
                          (event_id, person_id)).fetchone()
    finally:
        con.close()
    return json.loads(row[0]) if row and row[0] else None


# --- Task 1: data model -------------------------------------------------------------------------


def test_bundle_participant_keeps_recorded_and_db_loads_it(tmp_path):
    root = _workspace(tmp_path)
    rec = {"given": "Joannes", "surname": "Bramwell", "origin": "Ashby", "house": "7"}
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7", rec))
    assert _event(root, "ev_a")["participants"][0]["recorded"] == rec
    assert _db_recorded(root, "ev_a", "I1") == rec


@pytest.mark.parametrize("recorded", [{"nickname": "Jo"}, {"given": 3}, "Joannes"])
def test_bundle_rejects_bad_recorded(tmp_path, recorded):
    root = _workspace(tmp_path)
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes", recorded))
    assert any(e["code"] == "invalid_recorded" for e in exc.value.errors)


def test_add_participant_accepts_recorded(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell, patrinus Petrus Roux"))
    res = add_event_participant(root, "ev_a", {
        "new_person": {"id": "P_gp", "full_name": "Pierre Roux", "sex": "M"}, "role": "godparent",
        "recorded": {"given": "Petrus", "surname": "Roux"}})
    assert res["participant"]["recorded"] == {"given": "Petrus", "surname": "Roux"}
    assert _db_recorded(root, "ev_a", "P_gp") == {"given": "Petrus", "surname": "Roux"}
    with pytest.raises(ValueError, match="recorded"):
        add_event_participant(root, "ev_a", {"person_id": "I1", "role": "godparent", "recorded": {"x": "y"}})


def test_person_set_recorded_replaces_and_clears(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell", {"given": "Joannes"}))
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1",
                 json.dumps({"surname": "Bramwell"})]) == 0
    assert _event(root, "ev_a")["participants"][0]["recorded"] == {"surname": "Bramwell"}
    assert _db_recorded(root, "ev_a", "I1") == {"surname": "Bramwell"}
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1", "{}"]) == 0
    assert "recorded" not in _event(root, "ev_a")["participants"][0]
    assert main(["--root", root, "person", "set-recorded", "ev_a", "I1", '{"bogus": "x"}']) != 0
    assert main(["--root", root, "person", "set-recorded", "ev_a", "P_none", '{"given": "x"}']) != 0


# --- Task 2: comparison ---------------------------------------------------------------------------

from engine.core.consistency import (_flagged, _person_groups, age_birth_range, expand_readings, inconsistent,
                                     name_groups, name_stems, person_conflicts)
from engine.core.db import connect_db, sync_db
from engine.core.ontology import load_ontology

ONT = load_ontology(("cz", "fr"))


def test_expand_readings_gives_each_bracket_reading():
    assert sorted(expand_readings("Br[u/a]mwell")) == ["Bramwell", "Brumwell"]
    assert expand_readings("[L]andowa (?)") == ["Landowa"]


@pytest.mark.parametrize("a, b", [
    ("Bramwellová", "Bramwell"), ("Bramwelowá", "Bramwellova"), ("Bramwellowé", "Bramwell"),
    ("Wondrák", "Vondrák"), ("Bramwell", "Br[a/u]mwell"),
])
def test_surname_forms_normalise_to_one_stem(a, b):
    assert name_stems(a, "surname", ONT) & name_stems(b, "surname", ONT)


@pytest.mark.parametrize("a, b", [("Joannes", "Jan"), ("Joannis", "Johann"), ("Josephus", "Josef")])
def test_given_name_equivalents_and_latin_endings(a, b):
    assert name_stems(a, "given", ONT) & name_stems(b, "given", ONT)


def _forms(*values):
    return [{"value": v, "record_id": f"r{i}", "year": 1800 + i} for i, v in enumerate(values)]


# A French workspace enables only the fr adapter (French and Latin registers); ONT adds the Czech one.
FR = load_ontology(("fr",))
BOTH = pytest.mark.parametrize("ont", [FR, ONT], ids=["fr", "cz+fr"])


def _one_group(a, b, kind, ont):
    return len(name_groups(_forms(a, b), kind, ont)) == 1


@BOTH
@pytest.mark.parametrize("a, b", [
    ("Franciscus", "François"), ("Francisci", "François"), ("Franciscam", "Françoise"), ("Joannis", "Jean"),
    ("Philippi", "Philippe"), ("Ludovicum", "Louis"), ("Petri", "Pierre"), ("Mariae", "Marie"),
    ("Johannem", "Jean"), ("Francisco", "François"), ("Jacobo", "Jacques"), ("Ludovico", "Louis"),
])
def test_latin_case_forms_of_french_given_names(ont, a, b):
    assert _one_group(a, b, "given", ont)


@BOTH
@pytest.mark.parametrize("a, b", [
    ("Jehan", "Jean"), ("Jaques", "Jacques"), ("Jaque", "Jacques"), ("Roze", "Rose"), ("Louize", "Louise"),
    ("Isabeau", "Isabelle"), ("Izabeo", "Isabelle"), ("Estienne", "Étienne"),
])
def test_old_french_spellings_of_given_names(ont, a, b):
    assert _one_group(a, b, "given", ont)


@BOTH
def test_french_given_names_in_another_order(ont):
    assert _one_group("Pierre Louis Michel", "Louis Michel Pierre", "given", ont)


@BOTH
@pytest.mark.parametrize("a, b", [("marie-anne", "Marie-Anne"), ("jaques", "Jacques"), ("JEAN", "Jean")])
def test_lowercase_transcriptions_of_given_names(ont, a, b):
    assert _one_group(a, b, "given", ont)


@BOTH
@pytest.mark.parametrize("a, b", [
    ("de la Haye", "Delahaye"), ("du Bec", "Dubec"), ("d'Orly", "Dorly"), ("Le Morvaz", "Lemorvaz"),
    ("Des Prés", "Desprès"),
])
def test_surname_particles_joined_or_split(ont, a, b):
    assert _one_group(a, b, "surname", ont)


@BOTH
@pytest.mark.parametrize("a, b", [("Marteaume", "Marteume"), ("Corbeau", "Corbeu")])
def test_surname_keeps_eau_close_to_its_eu_variant(ont, a, b):
    assert _one_group(a, b, "surname", ont)


@BOTH
@pytest.mark.parametrize("a, b", [
    ("Ludovica", "Louize"), ("Francisca", "Françoize"), ("Jeanne", "Johannam"), ("Jacqueline", "Jacobam"),
    ("Antoinette", "Antoniam"),
])
def test_feminine_latin_forms_and_old_spellings(ont, a, b):
    assert _one_group(a, b, "given", ont)


@BOTH
def test_lowercase_compound_given_name_in_parentheses_is_a_second_reading(ont):
    assert name_stems("Jeanne (marie-anne)", "given", ont) & name_stems("Marie-Anne", "given", ont)


def test_a_form_two_groups_of_one_language_share_links_no_later_language():
    from engine.core.ontology import Ontology
    ont = Ontology(ONT.core, {})
    ont._coverage_cache = [{"given_name_groups": ["jan jana", "johana jana"]},
                           {"given_name_groups": ["jana janka", "johann jan"]}]
    classes = ont.given_name_classes()
    assert ["jan", "jana", "johann"] == classes[0] and ["jana", "janka"] in classes
    ont._coverage_cache = [{"given_name_groups": ["jana janka"]}, {"given_name_groups": ["jan jana", "johana jana"]}]
    assert ont.given_name_classes() == [["jana", "janka"], ["jan", "jana"], ["johana", "jana"]]


def test_french_names_join_the_czech_and_german_groups():
    assert _one_group("Jean", "Johann", "given", ONT) and _one_group("Joannis", "Jan", "given", ONT)


@BOTH
@pytest.mark.parametrize("a, b", [
    # a masculine and a feminine form are two people, whichever language each is written in
    ("Franciscus", "Françoise"), ("Franciscam", "François"), ("Joannis", "Jeanne"), ("Ludovicus", "Louise"),
    ("Rose", "Rosalie"), ("Isabelle", "Élisabeth"),
    # an unlisted feminine form must not take the masculine class through a key the two share
    ("Ludovicus", "Louize"), ("Franciscus", "Françoize"), ("Jean", "Johannam"), ("Jacques", "Jacobam"),
    ("du Bec", "Dupry"), ("de la Haye", "Delattre"),
])
def test_distinct_names_stay_apart(ont, a, b):
    kind = "surname" if a[0].islower() else "given"
    assert not _one_group(a, b, kind, ont)


def test_three_groups_flagged():
    groups = name_groups(_forms("Bramwellová", "Brunnerová", "Kesslerová"), "surname", ONT)
    assert len(groups) == 3 and inconsistent(groups)


def test_two_single_groups_flagged_but_majority_not():
    assert inconsistent(name_groups(_forms("Bramwell", "Kessler"), "surname", ONT))
    groups = name_groups(_forms("Bramwellová", "Bramwelová", "Bramwell", "Brunnerová"), "surname", ONT)
    assert len(groups) == 2 and not inconsistent(groups)


def test_similar_long_stems_share_a_group():
    assert len(name_groups(_forms("Brennerová", "Bremnerová"), "surname", ONT)) == 1


@pytest.mark.parametrize("age, year, expected", [
    ("30", 1850, (1819, 1820)), ("30 let", 1850, (1819, 1820)), ("3 týdny", 1850, (1849, 1850)),
    ("", 1850, None), ("30", None, None),
    # a fraction is part of a year, not two more ages; "dny" is days
    ("21 10/12", 1891, (1868, 1869)), ("23 1/2", 1878, (1854, 1855)), ("4 dny", 1846, (1845, 1846)),
])
def test_age_birth_range(age, year, expected):
    got = age_birth_range(age, year, ONT)
    assert (got[:2] if got else None) == expected


ALL_LANGS = load_ontology(["global"])


def _disagrees(part, readings, places=None, **profile):
    person = dict(given="Anna", surname="", maiden="", sex="F")
    person.update(profile)
    rows = [(role, age, json.dumps(rec), str(i), kind, year, str(i))
            for i, (year, kind, role, age, rec) in enumerate(readings)]
    return any(_flagged(key, groups) for key, groups, _ in _person_groups(person, rows, [], places or {}, ONT)
               if key == part)


@pytest.mark.parametrize("text, years", [
    ("4 neděle", 28 / 365.25), ("9 neděl", 63 / 365.25), ("2 letie, 26 Nediel", 2 + 182 / 365.25),
    ("31 J. 2 Mon. 12 Tg.", 31 + 2 / 12 + 12 / 365.25), ("dix neufs jours", 19 / 365.25),
    ("quatre uingt deux ans", 82), ("quatre uint ans", 80), ("soisante quinze ans", 75),
    ("quarente cinq ans", 45), ("trante deux ans", 32), ("vingte huit ans", 28), ("dix huict ans", 18),
])
def test_historical_age_against_birth(text, years):
    def conflict(born):
        return _disagrees("birth_year", [(born, "birth", "principal", None, {}),
                                         (1800, "death", "principal", text, {})])

    assert age_birth_range(text, 1800, ONT)[2] == pytest.approx(years)
    assert not conflict(1800 - int(years))
    assert conflict(1790 - int(years))


@pytest.mark.parametrize("kind, role, surname", [
    ("marriage", "bride", "vdova po Josefu Bílém"), ("other", "mentioned", "Matěje Malého"),
    ("other", "bride", "White"), ("property", "mentioned", "White"), ("succession", "heir", "White"),
])
def test_general_surname_of_widow_or_heir_does_not_prove_birth_name(kind, role, surname):
    def conflict(key):
        return _disagrees("birth_surname", [(1800, kind, role, None, {key: surname})], maiden="Harper")

    assert not conflict("surname")
    assert conflict("birth_surname")


@pytest.mark.parametrize("kind, role, place", [
    ("residence", "resident", "Rivière"), ("marriage", "witness", "Rivière"),
    ("birth", "mother", "Le Moulin, Valmont"), ("birth", "mother", "Valmont, le bourg"),
    ("birth", "mother", "Valmont-sous-Bois"), ("birth", "mother", "bourg de Valmont"),
    ("birth", "mother", "Valmont-lès-Bois"),
])
def test_origin_compares_distinct_places(kind, role, place):
    def conflict(middle):
        return _disagrees("origin", [(1800, "marriage", "bride", None, {"origin": "Valmont"}),
                                     middle, (1810, "birth", "mother", None, {"origin": "Valmont"}),
                                     (1820, "death", "principal", None, {"origin": "Belrive"})])

    assert not conflict((1805, kind, role, None, {"origin": place}))
    assert conflict((1805, "birth", "mother", None, {"origin": "Rivière"}))


def test_short_origin_needs_one_matching_long_form():
    def conflict(names):
        return _disagrees("origin", [(1800 + i, "census", "resident", None, {"origin": name})
                                     for i, name in enumerate(names)])

    assert not conflict(["Valmont St Georges", "Valmont (It)", "Valmont St Georges", "Belrive"])
    assert not conflict(["Valmont-sur-Mer", "Le Moulin, Valmont-sur-Mer", "Valmont-sur-Mer", "Belrive"])
    assert conflict(["Valmont-sous-Bois", "Valmont-sur-Mer", "Valmont-sous-Bois", "Valmont", "Belrive"])


def test_hamlet_matches_a_commune_named_by_place_id():
    def conflict(middle):
        readings = [{"origin_place_id": "pl_v"}, middle, {"origin_place_id": "pl_v"}, {"origin": "Belrive"}]
        return _disagrees("origin", [(1800 + i, "birth", "mother", None, rec) for i, rec in enumerate(readings)],
                          places={"pl_v": "Valmont", "pl_m": "Le Moulin, Valmont"})

    assert not conflict({"origin": "Le Moulin, Valmont"})
    assert conflict({"origin_place_id": "pl_m"})


@pytest.mark.parametrize("age, year, years, expected", [
    # the months of a compound age are part of a year, also when abbreviated or misspelled
    ("39 let 4 měs. 6 dní", 1948, 39 + 4 / 12 + 6 / 365.25, (1908, 1909)),
    ("73 let 11 měs. 5 dní", 1936, 73 + 11 / 12 + 5 / 365.25, (1861, 1862)),
    ("62 let 6 měsjců", 1859, 62.5, (1796, 1797)),
    ("2 měsjců 5 dnj", 1800, 2 / 12 + 5 / 365.25, (1799, 1800)),
    ("76 Jahre, 6 Monate", 1900, 76.5, (1823, 1824)),
    ("19 years 1 month 23 days", 1900, 19 + 1 / 12 + 23 / 365.25, (1880, 1881)),
    ("57 years, 11 months, 0 days", 1900, 57 + 11 / 12, (1841, 1842)),
    ("32 10/12", 1900, 32 + 10 / 12, (1866, 1867)),
    ("24½ roku", 1900, 24.5, (1875, 1876)),
    ("1 ½ Jahr", 1900, 1.5, (1898, 1899)),
])
def test_age_birth_range_compound_ages(age, year, years, expected):
    got = age_birth_range(age, year, ALL_LANGS)
    assert got[:2] == expected and got[2] == pytest.approx(years)


@pytest.mark.parametrize("age", [
    "30 min.", "30 minut", "45 Minuten", "5 hodin", "3 hod.", "12 Stunden", "4 Std.", "10 hours",
    "6 dní", "3 Tage", "3 týdnů", "6 Wochen", "2 Hebdomada", "5 měsíce", "8 Monate", "11 měs.", "15 minutis",
    "5 dnj", "3 minuty", "30 min", "30 minutes",
])
def test_age_birth_range_units_under_a_year(age):
    got = age_birth_range(age, 1925, ALL_LANGS)
    assert got[2] < 1 and got[0] >= 1923 and got[1] >= 1924


def _person_ws(tmp_path):
    root = _workspace(tmp_path)
    upsert_registry(root, "places", "pl_lower", {"name": "Lower Ashby", "country": "FR", "jurisdictions": []})
    upsert_registry(root, "places", "pl_upper", {"name": "Upper Ashby", "country": "FR", "jurisdictions": []})
    return root


def _apply(root, rec_id, kind, date, parts, orig="text"):
    """Apply one record; a missing principal (or groom) is a made-up stranger, so tests list only who matters."""
    roles = {p["role"] for p in parts}
    need = "groom" if kind == "marriage" else "principal"
    if need not in roles:
        parts = parts + [{"new": {"id": "X_" + rec_id, "full_name": "Ned Stranger" + rec_id.upper(), "sex": "M"},
                          "person_id": "X_" + rec_id, "role": need}]
    apply_record_bundle(root, {
        "record": {"id": rec_id, "volume_id": "vol_x", "kind": kind, "date": date, "title": "R",
                   "summary": "R.", "transcription": {"orig": orig}},
        "new_persons": [p.pop("new") for p in parts if "new" in p],
        "events": [{"id": "ev_" + rec_id, "kind": kind, "date": date, "place_id": "pl_x", "participants": parts}],
    })


def _conflicts(root):
    sync_db(root)
    con = connect_db(default_db_path(root))
    try:
        return person_conflicts(con, ONT)
    finally:
        con.close()


def test_person_conflicts_birth_year_tolerance(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_kid", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_kid", "role": "principal"}])
    _apply(root, "d1", "burial", "1850-05-01", [{"person_id": "P_kid", "role": "principal", "age_text": "32"}])
    assert not [c for c in _conflicts(root) if c.rule_id == "cross_record_birth_year"]
    _apply(root, "d2", "burial", "1851-05-01", [{"person_id": "P_kid", "role": "mentioned", "age_text": "40"}])
    found = [c for c in _conflicts(root) if c.rule_id == "cross_record_birth_year"]
    assert found and found[0].person_id == "P_kid" and {f["record_id"] for f in found[0].forms} >= {"b1", "d2"}


def test_old_ages_get_five_years(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1780-05-01", [
        {"new": {"id": "P_old", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_old", "role": "principal"}])
    _apply(root, "d1", "burial", "1850-05-01", [{"person_id": "P_old", "role": "principal", "age_text": "74"}])
    assert not [c for c in _conflicts(root) if c.rule_id == "cross_record_birth_year"]


def test_origin_by_place_id_and_text(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "m1", "marriage", "1840-05-01", [
        {"new": {"id": "P_b", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_b", "role": "bride",
         "recorded": {"origin": "Lower Ashby", "origin_place_id": "pl_lower", "house": "6"}}])
    _apply(root, "c1", "baptism", "1841-05-01", [{"person_id": "P_b", "role": "mother",
                                                   "recorded": {"origin": "z Lower Ashby", "house": "6"}}])
    assert not [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]
    _apply(root, "c2", "baptism", "1843-05-01", [{"person_id": "P_b", "role": "mother",
                                                   "recorded": {"origin_place_id": "pl_upper"}}])
    assert not [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]  # two against one
    _apply(root, "c3", "baptism", "1845-05-01", [{"person_id": "P_b", "role": "mother",
                                                   "recorded": {"origin": "Kingsbury"}}])
    assert not [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]  # she moved twice
    _apply(root, "c4", "baptism", "1847-05-01", [{"person_id": "P_b", "role": "mother",
                                                   "recorded": {"origin": "Lower Ashby"}}])
    found = [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]
    assert found and {f["record_id"] for f in found[0].forms} >= {"m1", "c1", "c2", "c3", "c4"}


def test_house_compared_within_one_place(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "m1", "marriage", "1840-05-01", [
        {"new": {"id": "P_h", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_h", "role": "bride",
         "recorded": {"origin_place_id": "pl_lower", "house": "6"}}])
    _apply(root, "c1", "baptism", "1841-05-01", [{"person_id": "P_h", "role": "mother",
                                                   "recorded": {"origin_place_id": "pl_lower", "house": "9"}}])
    for rec, year, place, house in (("c2", 1843, "pl_lower", "12"), ("c3", 1845, "pl_upper", "9"),
                                    ("c4", 1847, "pl_lower", "6")):
        _apply(root, rec, "baptism", f"{year}-05-01", [{"person_id": "P_h", "role": "mother",
                                                        "recorded": {"origin_place_id": place, "house": house}}])
    found = [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]
    assert found and found[0].part == "house"


def test_married_woman_surname_matching_husband_is_not_a_conflict(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_w", "full_name": "Agnes Kessler", "sex": "F"}, "person_id": "P_w", "role": "principal",
         "recorded": {"given": "Agnes", "surname": "Kessler"}}])
    _apply(root, "m1", "marriage", "1840-05-01", [
        {"new": {"id": "P_m", "full_name": "Thomas Bramwell", "sex": "M"}, "person_id": "P_m", "role": "groom"},
        {"person_id": "P_w", "role": "bride", "recorded": {"given": "Agnes", "surname": "Kesslerová"}}])
    _apply(root, "c1", "baptism", "1841-05-01", [
        {"person_id": "P_w", "role": "mother", "recorded": {"surname": "Bramwellová", "birth_surname": "Kesslerová"}}])
    assert not [c for c in _conflicts(root) if c.person_id == "P_w"]
    _apply(root, "c2", "baptism", "1843-05-01", [
        {"person_id": "P_w", "role": "mother", "recorded": {"surname": "Bramwellová", "birth_surname": "Brunnerová"}}])
    assert not [c for c in _conflicts(root) if c.person_id == "P_w"]  # four records against one: a majority
    _apply(root, "c3", "baptism", "1845-05-01", [
        {"person_id": "P_w", "role": "mother", "recorded": {"birth_surname": "Wagnerová"}}])
    _apply(root, "c4", "baptism", "1847-05-01", [
        {"person_id": "P_w", "role": "mother", "recorded": {"birth_surname": "Wagnerová"}}])
    found = [c for c in _conflicts(root) if c.person_id == "P_w"]
    assert [c.rule_id for c in found] == ["cross_record_birth_surname"]
    assert found[0].digest


# --- Task 3: reasoner ------------------------------------------------------------------------------

from engine.core.reasoner import run_reasoner


def _three_readings(root):
    """Agnes Bramwell: her baptism agrees with the profile; two children's baptisms read her name otherwise."""
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_a", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_a", "role": "principal",
         "recorded": {"given": "Agnes", "surname": "Bramwellová"}}])
    _apply(root, "c1", "baptism", "1841-05-01", [
        {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Brunnerová"}}])
    _apply(root, "c2", "baptism", "1843-05-01", [
        {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Kesslerová"}}])


def _reasoner(root):
    sync_db(root)
    con = connect_db(default_db_path(root))
    try:
        return run_reasoner(con)
    finally:
        con.close()


@pytest.mark.parametrize("death, expected", [
    ("2000-09-11", None), ("2001-01-03", 101), ("2001-09-12", 102), ("2001", 102),
])
def test_age_at_death_uses_completed_years_for_exact_dates(tmp_path, death, expected):
    root = _person_ws(tmp_path)
    _apply(root, "b", "birth", "1899-09-12", [
        {"new": {"id": "P_old", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_old", "role": "principal"}])
    parts = [{"person_id": "P_old", "role": "principal"}]
    if expected is None:
        _apply(root, "d", "death", death, parts)
    else:
        with pytest.raises(ValidationError, match=f"max_age_soft.*age {expected} "):
            _apply(root, "d", "death", death, parts)


def test_reasoner_lists_conflict_as_info(tmp_path):
    root = _person_ws(tmp_path)
    _three_readings(root)  # every write went through: info never blocks
    res = _reasoner(root)
    found = [f for f in res["info"] if f["rule_id"] == "cross_record_birth_surname"]
    assert len(found) == 1
    assert "P_a" in found[0]["entity_ids"] and any(e.startswith("forms:") for e in found[0]["entity_ids"])
    assert all(r in found[0]["message"] for r in ("b1", "c1", "c2"))
    assert not [f for f in res["hard"] + res["soft"] if f["rule_id"].startswith("cross_record")]


def test_exception_hides_conflict_until_a_new_group_appears(tmp_path):
    root = _person_ws(tmp_path)
    _three_readings(root)
    eids = next(f["entity_ids"] for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname")
    path = os.path.join(root, "data", "exceptions.json")
    exc = read_json(path, [])
    exc.append({"id": "exc_a", "rule_id": "cross_record_birth_surname", "entity_ids": eids,
                "reason": "checked on the scans", "approved_at": "2026-12-13"})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(exc, f)
    res = _reasoner(root)
    assert not [f for f in res["info"] if f["rule_id"] == "cross_record_birth_surname"]
    assert [f for f in res["suppressed_info"] if f["exception_id"] == "exc_a"]
    _apply(root, "c3", "baptism", "1845-05-01", [  # one more reading of an existing group: still accepted
        {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Kesslerová"}}])
    assert not [f for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname"]
    _apply(root, "c4", "baptism", "1847-05-01", [  # a fourth reading: checked again
        {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Wagnerová"}}])
    assert [f for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname"]


def _stored_messages(root, rule_id):
    con = sqlite3.connect(default_db_path(root))
    try:
        return [m + " " + c for m, c in con.execute(
            "SELECT message, explanation_chain_json FROM reasoner_findings WHERE rule_id=?", (rule_id,))]
    finally:
        con.close()


def test_stored_findings_hide_readings_of_private_records(tmp_path, capsys):
    """Stored reasoner findings leave out a reading from a private family volume."""
    root = _person_ws(tmp_path)
    _three_readings(root)
    upsert_registry(root, "volumes", "vol_x", {"portal": "family"})
    _reasoner(root)
    stored = _stored_messages(root, "cross_record_birth_surname")
    assert stored and not any("Kessler" in m or "Brunner" in m for m in stored)
    assert all("private record" in m for m in stored)
    assert main(["--root", root, "audit", "--section", "consistency"]) == 0
    assert "Kesslerová" in capsys.readouterr().out  # the local audit keeps the readings
    upsert_registry(root, "volumes", "vol_x", {"portal": "family", "extra": {"public": True}})
    _reasoner(root)
    assert any("Kesslerová" in m for m in _stored_messages(root, "cross_record_birth_surname"))


# --- Task 4: write-time warning ----------------------------------------------------------------------


def test_apply_warns_on_a_reading_that_matches_nothing_and_still_writes(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_a", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_a", "role": "principal",
         "recorded": {"surname": "Bramwellová"}}])
    res = apply_record_bundle(root, {
        "record": {"id": "c1", "volume_id": "vol_x", "kind": "baptism", "date": "1841-05-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "mater Agnes Brunner"}},
        "new_persons": [{"id": "X_c1", "full_name": "Ned Kid", "sex": "M"}],
        "events": [{"id": "ev_c1", "kind": "baptism", "date": "1841-05-01", "place_id": "pl_x", "participants": [
            {"person_id": "X_c1", "role": "principal"},
            {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Brunnerová"}}]}],
    })
    hits = [w for w in res["warnings"] if "P_a" in w and "Brunnerová" in w]
    assert hits and "Bramwellová (b1)" in hits[0]
    assert _event(root, "ev_c1")["participants"][1]["recorded"] == {"birth_surname": "Brunnerová"}
    res = apply_record_bundle(root, {  # a reading that agrees with the others gives no warning
        "record": {"id": "c2", "volume_id": "vol_x", "kind": "baptism", "date": "1843-05-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "mater Agnes Bramwell"}},
        "new_persons": [{"id": "X_c2", "full_name": "Ned Kidtwo", "sex": "M"}],
        "events": [{"id": "ev_c2", "kind": "baptism", "date": "1843-05-01", "place_id": "pl_x", "participants": [
            {"person_id": "X_c2", "role": "principal"},
            {"person_id": "P_a", "role": "mother", "recorded": {"birth_surname": "Bramwelová"}}]}],
    })
    assert not [w for w in res["warnings"] if "matches none" in w]


# --- Task 5: audit section and person show ----------------------------------------------------------


def test_audit_consistency_lists_the_fixture_with_all_record_ids_kekule_first(tmp_path, capsys):
    root = _person_ws(tmp_path)
    _apply(root, "f1", "baptism", "1820-05-01", [
        {"new": {"id": "A_z", "full_name": "Ann Bramwell", "sex": "F"}, "person_id": "A_z", "role": "principal",
         "recorded": {"surname": "Bramwellová"}}])
    _apply(root, "f2", "baptism", "1841-05-01", [
        {"person_id": "A_z", "role": "mother", "recorded": {"birth_surname": "Bramwelová"}}])
    _apply(root, "f3", "baptism", "1843-05-01", [
        {"person_id": "A_z", "role": "mother", "recorded": {"birth_surname": "Brunnerová"}}])
    _apply(root, "f4", "baptism", "1845-05-01", [
        {"person_id": "A_z", "role": "mother", "recorded": {"birth_surname": "Kesslerová"}}])
    for rec, given in (("k1", "Bartholomaeus"), ("k2", "Petrus")):
        _apply(root, rec, "burial", "1900-05-01", [{"person_id": "I1", "role": "mentioned", "recorded": {"given": given}}])
    assert main(["--root", root, "audit", "--section", "consistency", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)["findings"]
    assert [f["entity_ids"][0] for f in found] == ["I1", "A_z"]
    assert all(r in found[1]["message"] for r in ("f1", "f2", "f3", "f4"))
    assert found[1]["category"] == "consistency" and found[1]["severity"] == "info"


def test_audit_accepted_lists_only_accepted(tmp_path, capsys):
    root = _person_ws(tmp_path)
    _three_readings(root)
    eids = next(f["entity_ids"] for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname")
    with open(os.path.join(root, "data", "exceptions.json"), "w", encoding="utf-8") as f:
        json.dump([{"id": "exc_a", "rule_id": "cross_record_birth_surname", "entity_ids": eids,
                    "reason": "checked", "approved_at": "2026-12-13"}], f)
    assert main(["--root", root, "audit", "--section", "consistency", "--json"]) == 0
    assert not json.loads(capsys.readouterr().out)["findings"]
    assert main(["--root", root, "audit", "--section", "consistency", "--accepted", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)["findings"]
    assert len(found) == 1 and "checked" in found[0]["message"]


def test_person_show_lists_recorded_forms(tmp_path, capsys):
    root = _person_ws(tmp_path)
    _three_readings(root)
    assert main(["--root", root, "person", "show", "P_a", "--json"]) == 0
    forms = json.loads(capsys.readouterr().out)[0]["recorded_forms"]
    assert [(f["record_id"], f["recorded"]) for f in forms] == [
        ("b1", {"given": "Agnes", "surname": "Bramwellová"}), ("c1", {"birth_surname": "Brunnerová"}),
        ("c2", {"birth_surname": "Kesslerová"})]
    assert main(["--root", root, "person", "show", "P_a"]) == 0
    out = capsys.readouterr().out
    assert "Brunnerová" in out and "c1" in out


# --- Task 6: accept-conflict ------------------------------------------------------------------------


def _xrec_exceptions(root):
    return [e for e in read_json(os.path.join(root, "data", "exceptions.json"), [])
            if e["rule_id"].startswith("cross_record_")]


def test_accept_conflict_writes_replaces_and_removes(tmp_path, capsys):
    root = _person_ws(tmp_path)
    _three_readings(root)
    assert main(["--root", root, "person", "accept-conflict", "P_a", "birth_surname",
                 "--reason", "stepfather's name in c2"]) == 0
    exc = _xrec_exceptions(root)
    assert len(exc) == 1 and exc[0]["rule_id"] == "cross_record_birth_surname"
    assert "P_a" in exc[0]["entity_ids"] and exc[0]["reason"] == "stepfather's name in c2"
    assert not [f for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname"]
    assert main(["--root", root, "person", "accept-conflict", "P_a", "birth_surname", "--reason", "new reason"]) == 0
    assert [e["reason"] for e in _xrec_exceptions(root)] == ["new reason"]
    assert main(["--root", root, "person", "accept-conflict", "P_a", "birth_surname", "--remove"]) == 0
    assert _xrec_exceptions(root) == []
    assert [f for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_birth_surname"]


def test_accept_conflict_refuses_without_a_conflict_or_reason(tmp_path, capsys):
    root = _person_ws(tmp_path)
    _three_readings(root)
    assert main(["--root", root, "person", "accept-conflict", "P_a", "origin", "--reason", "x"]) != 0
    assert main(["--root", root, "person", "accept-conflict", "P_a", "birth_surname"]) != 0
    with pytest.raises(SystemExit):
        main(["--root", root, "person", "accept-conflict", "P_a", "bogus", "--reason", "x"])
    assert _xrec_exceptions(root) == []


def test_accept_and_remove_name_parts_separately(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "birth", "1812-03-04", [
        {"new": {"id": "P_b", "full_name": "Luc Martin", "sex": "M", "given_name": "Luc", "surname": "Martin"},
         "person_id": "P_b", "role": "principal", "recorded": {"given": "Lucq", "surname": "Morin"}}])
    cmd = ["--root", root, "person", "accept-conflict", "P_b", "name"]
    assert {c.part for c in _conflicts(root)} == {"given", "surname"}
    assert main(cmd + ["--part", "given", "--reason", "same spelling"]) == 0
    remaining = [f for f in _reasoner(root)["info"] if f["rule_id"] == "cross_record_name"]
    assert len(remaining) == 1 and "Morin" in remaining[0]["message"]
    assert main(cmd + ["--part", "surname", "--reason", "checked"]) == 0
    assert len(_xrec_exceptions(root)) == 2
    surname_id = next(ex["id"] for ex in _xrec_exceptions(root) if ex["reason"] == "checked")
    assert main(cmd + ["--part", "surname", "--remove"]) == 0
    assert [ex["reason"] for ex in _xrec_exceptions(root)] == ["same spelling"]
    assert main(cmd + ["--remove"]) == 0
    assert not _xrec_exceptions(root)
    assert main(cmd + ["--reason", "both checked"]) == 0
    assert len(_xrec_exceptions(root)) == 2
    assert main(cmd + ["--part", "given", "--remove"]) == 0
    assert [ex["id"] for ex in _xrec_exceptions(root)] == [surname_id]
    assert main(cmd + ["--part", "given", "--reason", "verified"]) == 0
    _apply(root, "b2", "birth", "1840-01-02", [
        {"person_id": "P_b", "role": "father", "recorded": {"given": "Pierre"}}])
    assert main(cmd + ["--part", "given", "--reason", "new reading"]) == 0
    assert {ex["reason"] for ex in _xrec_exceptions(root)} == {"both checked", "new reading"}


# --- Task 7: backfill ---------------------------------------------------------------------------


def _export(root, tmp_path, *extra):
    out = tmp_path / "out.jsonl"
    assert main(["--root", root, "consistency", "export", str(out), *extra]) == 0
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def test_export_writes_one_line_per_record_with_text_and_participants(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7"))
    _apply(root, "rec_s", "baptism", "1891-01-01", [], orig="Petrus Roux")
    lines = _export(root, tmp_path, "--persons", "all")
    assert sorted(line["record_id"] for line in lines) == ["rec_a", "rec_s"]
    rec_a = next(line for line in lines if line["record_id"] == "rec_a")
    assert rec_a["orig"] == "Joannes Bramwell ex Ashby No 7"
    assert rec_a["participants"] == [{"event_id": "ev_a", "person_id": "I1", "role": "principal",
                                      "name": "Jean Dupont"}]
    # kekule (the default) keeps only records of the root's direct line
    assert [line["record_id"] for line in _export(root, tmp_path)] == ["rec_a"]


def _import(root, tmp_path, lines, *extra):
    path = tmp_path / "in.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return main(["--root", root, "consistency", "import", str(path), *extra])


def test_import_writes_values_found_in_the_text_and_refuses_invented_ones(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwéll ex Ashby No 7"))
    capsys.readouterr()
    line = {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1", "recorded": {
        "given": "Joannes", "surname": "Bram[w/v]ell", "origin": "Ashby", "house": "7",
        "birth_surname": "Kessler", "origin_place_id": "pl_x"}}]}
    assert _import(root, tmp_path, [line], "--dry-run") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True and out["participants_filled"] == 1 and out["values_written"] == 5
    assert [(r["key"], r["value"]) for r in out["refused"]] == [("birth_surname", "Kessler")]
    assert "recorded" not in _event(root, "ev_a")["participants"][0]
    assert _import(root, tmp_path, [line]) == 0
    assert _event(root, "ev_a")["participants"][0]["recorded"] == {
        "given": "Joannes", "surname": "Bram[w/v]ell", "origin": "Ashby", "house": "7", "origin_place_id": "pl_x"}
    assert _db_recorded(root, "ev_a", "I1")["surname"] == "Bram[w/v]ell"


def test_import_refuses_unknown_targets_and_bad_values(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7"))
    _apply(root, "rec_b", "baptism", "1891-01-01", [], orig="Petrus Roux")
    capsys.readouterr()
    lines = [
        {"record_id": "rec_b", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                 "recorded": {"given": "Petrus"}}]},  # event not cited by rec_b
        {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "NOBODY",
                                                 "recorded": {"given": "Joannes"}}]},
        {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                 "recorded": {"nickname": "Jo", "house": "9",
                                                              "origin_place_id": "pl_nowhere"}}]},
    ]
    assert _import(root, tmp_path, lines) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["participants_filled"] == 0 and out["values_written"] == 0
    assert {r["key"] for r in out["refused"]} == {"*", "nickname", "house", "origin_place_id"}
    assert "recorded" not in _event(root, "ev_a")["participants"][0]


# --- Review fixes ---------------------------------------------------------------------------------


def test_birth_year_chain_of_close_estimates_keeps_the_contradiction(tmp_path):
    """1820, then 1817–18, then 1814–15: each neighbour is within 2 years, the ends are not."""
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_c", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_c", "role": "principal"}])
    _apply(root, "m1", "marriage", "1843-05-01", [{"person_id": "P_c", "role": "bride", "age_text": "25"}])
    _apply(root, "d1", "burial", "1850-05-01", [{"person_id": "P_c", "role": "principal", "age_text": "35"}])
    assert [c for c in _conflicts(root) if c.rule_id == "cross_record_birth_year" and c.person_id == "P_c"]


def test_married_profile_surname_is_not_a_birth_surname(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "m1", "marriage", "1840-05-01", [
        {"new": {"id": "P_m", "full_name": "Thomas Bramwell", "sex": "M"}, "person_id": "P_m", "role": "groom"},
        {"new": {"id": "P_w", "full_name": "Agnes Bramwell", "sex": "F"}, "person_id": "P_w", "role": "bride",
         "recorded": {"birth_surname": "Kesslerová"}}])
    assert not [c for c in _conflicts(root) if c.person_id == "P_w"]


def _two_citing_records(root):
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7"))
    _apply(root, "rec_b", "baptism", "1891-01-01", [], orig="Joannes Bramwel")
    assert main(["--root", root, "person", "add-evidence", "I1", "ev_a",
                 json.dumps({"record_id": "rec_b", "confidence": "doc"})]) == 0


def test_export_lists_a_participant_only_under_the_record_its_forms_belong_to(tmp_path, capsys):
    root = _workspace(tmp_path)
    _two_citing_records(root)
    lines = {line["record_id"]: line for line in _export(root, tmp_path, "--persons", "all")}
    assert [p["event_id"] for p in lines["rec_a"]["participants"]] == ["ev_a"]
    assert "ev_a" not in [p["event_id"] for p in lines["rec_b"]["participants"]]


def test_import_refuses_a_second_source_and_conflicting_duplicates(tmp_path, capsys):
    root = _workspace(tmp_path)
    _two_citing_records(root)
    capsys.readouterr()
    lines = [
        {"record_id": "rec_b", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                 "recorded": {"surname": "Bramwel"}}]},
        {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                 "recorded": {"surname": "Bramwell"}}]},
        {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                 "recorded": {"surname": "Joannes"}}]},
    ]
    assert _import(root, tmp_path, lines) == 0
    out = json.loads(capsys.readouterr().out)
    assert [(r["record_id"], r["key"]) for r in out["refused"]] == [("rec_b", "*"), ("rec_a", "surname")]
    assert _event(root, "ev_a")["participants"][0]["recorded"] == {"surname": "Bramwell"}


def test_import_place_id_needs_the_place_in_the_text(tmp_path, capsys):
    root = _workspace(tmp_path)
    upsert_registry(root, "places", "pl_far", {"name": "Farley", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell ex Ashby No 7"))
    capsys.readouterr()
    line = {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                    "recorded": {"origin_place_id": "pl_far"}}]}
    assert _import(root, tmp_path, [line], "--dry-run") == 0
    assert [r["key"] for r in json.loads(capsys.readouterr().out)["refused"]] == ["origin_place_id"]


def test_import_matches_whole_words_and_uncertain_source_letters(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Br[a/u]mwell, ex Ashby"))
    capsys.readouterr()
    line = {"record_id": "rec_a", "participants": [{"event_id": "ev_a", "person_id": "I1",
                                                    "recorded": {"surname": "Br[a/u]mwell", "given": "Ann"}}]}
    assert _import(root, tmp_path, [line], "--dry-run") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["values_written"] == 1 and [r["value"] for r in out["refused"]] == ["Ann"]


def test_import_validates_and_writes_under_the_workspace_lock(tmp_path, capsys, monkeypatch):
    import engine.core.edits as edits_mod
    from engine.core.layout import folder

    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle("rec_a", "ev_a", "Joannes Bramwell"))
    lock = os.path.join(folder(root, "work"), "engine.lock")
    seen = []
    real = edits_mod.sync_db

    def spy(*args, **kwargs):
        seen.append(os.path.exists(lock))
        return real(*args, **kwargs)

    monkeypatch.setattr(edits_mod, "sync_db", spy)
    edits_mod.import_recorded(root, [{"record_id": "rec_a", "participants": [
        {"event_id": "ev_a", "person_id": "I1", "recorded": {"given": "Joannes"}}]}])
    assert seen and seen[0] is True


def test_stored_findings_hide_a_private_reading_after_a_public_record_is_cited_too(tmp_path):
    """The private record's reading now sits under the public record's id; it still stays out."""
    root = _person_ws(tmp_path)
    _three_readings(root)
    upsert_registry(root, "volumes", "vol_pub", {"archive": "AD38", "portal": "iiif", "title": "P", "url": ""})
    bundle = _bundle("a0", "ev_a0", "Ned Stranger")
    bundle["record"]["volume_id"] = "vol_pub"
    apply_record_bundle(root, bundle)
    upsert_registry(root, "volumes", "vol_x", {"portal": "family"})
    assert main(["--root", root, "person", "add-evidence", "P_a", "ev_c2",
                 json.dumps({"record_id": "a0", "confidence": "doc"})]) == 0
    _reasoner(root)
    stored = _stored_messages(root, "cross_record_birth_surname")
    assert stored and not any("Kessler" in m or "Brunner" in m for m in stored)


def test_value_in_text_needs_the_words_in_order():
    from engine.core.consistency import value_in_text

    text = "born in Lower Farley; married in Upper Ashby"
    assert not value_in_text("origin", "Lower Ashby", text)
    assert value_in_text("origin", "Upper Ashby", text)
    assert value_in_text("surname", "Br[a/u]mwell", "filius Joannis Br[u/a]mwell")


def test_value_in_text_keeps_the_words_of_one_bracket_reading_together():
    from engine.core.consistency import value_in_text

    text = "natus in [Lower Farley/Upper Ashby] No 7"
    assert not value_in_text("origin", "Lower Ashby", text)
    assert value_in_text("origin", "Upper Ashby", text)
    assert value_in_text("origin", "Farley", text)


# --- Quieter check: case forms, abbreviations, moves, full names in the given field ---------------


@pytest.mark.parametrize("a, b", [
    ("Anna", "Annou"), ("Kateřina", "Kateřiny"), ("Matěj", "Matiegi"), ("Matěj", "Matiege"), ("Jan", "Janowi"),
])
def test_given_name_case_forms_share_a_group(a, b):
    assert len(name_groups(_forms(a, b), "given", ONT)) == 1


def test_given_name_endings_keep_a_short_stem():
    # "Evou" would fold to a two-letter stem; it stays apart rather than joining every short name
    assert name_stems("Evou", "given", ONT) == name_stems("Evou", "given", ONT)
    assert not name_stems("Evou", "given", ONT) & name_stems("Ema", "given", ONT)


def test_dative_surname_shares_a_group():
    assert len(name_groups(_forms("Novák", "Novákowi"), "surname", ONT)) == 1


@pytest.mark.parametrize("a, b", [
    ("M. Anna", "Maria Anna"), ("Joh.", "Johann"), ("A. M.", "Anna Maria"), ("Jan Nepom:", "Jan Nepomuk"),
])
def test_abbreviated_words_match_by_prefix(a, b):
    assert len(name_groups(_forms(a, b), "given", ONT)) == 1


def test_abbreviation_does_not_join_two_different_names():
    # "A." fits both readings, so it supports neither: Anna against Antonia is still flagged
    groups = name_groups(_forms("Anna", "Antonia", "A."), "given", ONT)
    assert [[f["value"] for f in g] for g in groups] == [["Anna"], ["Antonia"]] and inconsistent(groups)
    groups = name_groups(_forms("Anna", "Bertha", "A."), "given", ONT)
    assert [[f["value"] for f in g] for g in groups] == [["Anna", "A."], ["Bertha"]]
    assert len(name_groups(_forms("A. M.", "Anna"), "given", ONT)) == 2


def test_abbreviation_joining_a_group_keeps_the_digest():
    from engine.core.consistency import _conflict, _name_signature
    def digest(*values):
        return _conflict("P", "surname", name_groups(_forms(*values), "surname", ONT), _name_signature).digest
    assert digest("Bramwell", "Brunner", "Kessler") == digest("Bramwell", "Brunner", "Kessler", "K.")


def test_origin_readings_of_one_year_do_not_count_as_coming_back():
    from engine.core.consistency import returns
    def g(*years):
        return [{"year": y} for y in years]
    assert not returns([g(1840, 1845), g(1840), g(1845)])
    assert not returns([g(1840, None, 1845), g(None)])
    assert returns([g(1840, 1846), g(1843)])


def _origin(root, rec, year, place, house=None, new=False):
    recorded = {"origin": place} | ({"house": house} if house else {})
    part = {"person_id": "P_o", "role": "bride" if new else "mother", "recorded": recorded}
    if new:
        part["new"] = {"id": "P_o", "full_name": "Agnes Bramwell", "sex": "F"}
    _apply(root, rec, "marriage" if new else "baptism", f"{year}-05-01", [part])


def _origin_findings(root):
    return [c for c in _conflicts(root) if c.rule_id == "cross_record_origin"]


def test_origin_moves_over_time_are_not_flagged(tmp_path):
    root = _person_ws(tmp_path)
    _origin(root, "m1", 1840, "Ashby", new=True)
    _origin(root, "c1", 1843, "Kingsbury")
    _origin(root, "c2", 1846, "Milton")
    assert not _origin_findings(root)
    _origin(root, "c3", 1849, "Kingsbury")  # back to a place she had left: the records disagree
    found = _origin_findings(root)
    assert found and {f["record_id"] for f in found[0].forms} == {"m1", "c1", "c2", "c3"}


def test_origin_locative_case_shares_a_group(tmp_path):
    root = _person_ws(tmp_path)
    _origin(root, "m1", 1840, "Hrabota", new=True)
    _origin(root, "c1", 1843, "v Hrabotách")
    _origin(root, "c2", 1846, "Milton")
    _origin(root, "c3", 1849, "Hrabotě")
    assert not _origin_findings(root)


def test_house_renumbered_over_time_is_not_flagged(tmp_path):
    root = _person_ws(tmp_path)
    _origin(root, "m1", 1840, "Ashby", "6", new=True)
    _origin(root, "c1", 1843, "Ashby", "9")
    _origin(root, "c2", 1846, "Ashby", "12")
    assert not _origin_findings(root)
    _origin(root, "c3", 1849, "Ashby", "6")
    found = _origin_findings(root)
    assert found and found[0].part == "house"


def test_profile_given_name_holding_the_surname(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_g", "full_name": "Jan Bramwell", "given_name": "Jan Bramwell", "surname": "Bramwell",
                 "sex": "M"}, "person_id": "P_g", "role": "principal", "recorded": {"given": "Jan"}}])
    assert not [c for c in _conflicts(root) if c.person_id == "P_g"]
    _apply(root, "b2", "baptism", "1822-05-01", [
        {"new": {"id": "P_g2", "full_name": "Karel Bramwell", "given_name": "Karel", "surname": "Bramwell",
                 "sex": "M"}, "person_id": "P_g2", "role": "principal", "recorded": {"given": "Bramwell"}}])
    assert [c.part for c in _conflicts(root) if c.person_id == "P_g2"] == ["given"]  # one word is never dropped


def test_profile_given_name_drops_notes_and_a_surname_known_only_from_records(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_n", "full_name": "Jan Bramwell", "given_name": "Jan Bramwell (?)", "surname": "(?)",
                 "sex": "M"}, "person_id": "P_n", "role": "principal",
         "recorded": {"given": "Jan", "surname": "Bramwell"}}])
    _apply(root, "b2", "baptism", "1822-05-01", [
        {"new": {"id": "P_p", "full_name": "Andreas Kessler", "given_name": "Andreas (Ondřej)", "surname": "Kessler",
                 "sex": "M"}, "person_id": "P_p", "role": "principal", "recorded": {"given": "Andreas"}}])
    assert not [c for c in _conflicts(root) if c.part == "given"]


@pytest.mark.parametrize("a, b", [("Lukáš", "Lukassowj"), ("Matěj", "Matiegowj")])
def test_old_orthography_dative_shares_a_group(a, b):
    assert len(name_groups(_forms(a, b), "given", ONT)) == 1


# --- Quieter check, part 2: spellings, middle names, alternatives, profile fields --------------------


@pytest.mark.parametrize("kind, a, b", [
    ("surname", "Zlobeš", "Zlobesch"), ("surname", "Trnič", "Trnitz"),
    ("surname", "Hrubeš", "Hrubesch"), ("given", "Jiří", "Gjřj"), ("given", "Jiří", "Girzj"),
    ("given", "Jiří", "Jiřj"), ("given", "Jiří", "Jiržiho"), ("surname", "Jelková", "Gelkowau"),
    ("surname", "Klod", "Klodt"), ("surname", "Vozel", "Vozla"), ("surname", "Kubina", "Kubová"),
    ("surname", "Pušek", "Pušková"), ("given", "Vojtěch", "Woytiech"), ("given", "Jiří", "Georgii"),
    ("given", "Ambrož", "Ambrosij"),
])
def test_old_and_german_spellings_share_a_group(kind, a, b):
    assert len(name_groups(_forms(a, b), kind, ONT)) == 1


def test_spelling_folds_keep_different_names_apart():
    for a, b in (("Matěj", "Martin"), ("Vozel", "Vorlíček"), ("Jan", "Josef Bramwell")):
        assert len(name_groups(_forms(a, b), "given", ONT)) == 2


@pytest.mark.parametrize("a, b", [("Maria Anna", "Anna Maria"), ("Anna", "Anna Maria"),
                                  ("M. Anna", "Anna Maria"), ("Joh.", "Johann Nepomuk")])
def test_middle_names_in_any_order_or_left_out(a, b):
    assert len(name_groups(_forms(a, b, b), "given", ONT)) == 1


def test_a_name_inside_two_readings_supports_neither():
    groups = name_groups(_forms("Anna Maria", "Anna Theresia", "Anna"), "given", ONT)
    assert len(groups) == 3 and inconsistent(groups)


def test_a_middle_name_merge_keeps_the_digest():
    from engine.core.consistency import _conflict, _name_signature
    def digest(*values):
        return _conflict("P", "given", name_groups(_forms(*values), "given", ONT), _name_signature).digest
    assert digest("Anna Maria", "Bertha", "Cecilia") == digest("Anna Maria", "Bertha", "Cecilia", "Anna")


@pytest.mark.parametrize("value", ["Bramwell recte Kessler", "Kessler neb Bramwell", "Bramwell/Kessler"])
def test_alternatives_in_one_form_are_two_readings(value):
    assert name_stems(value, "surname", ONT) >= name_stems("Kessler", "surname", ONT)
    assert name_stems(value, "surname", ONT) >= name_stems("Bramwell", "surname", ONT)


@pytest.mark.parametrize("a, b", [("Brunner", "Brun[…]"), ("Bramwellová", "[…]wellová")])
def test_a_partial_reading_matches_what_it_has(a, b):
    assert len(name_groups(_forms(a, b), "surname", ONT)) == 1


def test_profile_surname_holding_a_given_name(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_s", "full_name": "Agnes", "given_name": "", "surname": "Agnes", "sex": "F"},
         "person_id": "P_s", "role": "principal", "recorded": {"given": "Agnes", "surname": "Kessler"}}])
    assert not [c for c in _conflicts(root) if c.person_id == "P_s"]
    # a surname that is also a given name stays a surname when the records say so
    _apply(root, "b2", "baptism", "1822-05-01", [
        {"new": {"id": "P_t", "full_name": "Jan Martin", "given_name": "Jan", "surname": "Martin", "sex": "M"},
         "person_id": "P_t", "role": "principal", "recorded": {"surname": "Martin"}}])
    for rec, year, surname in (("d2", 1880, "Kessler"), ("d3", 1881, "Brunner")):
        _apply(root, rec, "burial", f"{year}-05-01", [{"person_id": "P_t", "role": "mentioned",
                                                       "recorded": {"surname": surname}}])
    found = [c for c in _conflicts(root) if c.person_id == "P_t"]
    assert [c.part for c in found] == ["surname"]
    assert any(f["record_id"] is None and f["value"] == "Martin" for f in found[0].forms)


def test_place_case_forms_and_final_d_share_a_group(tmp_path):
    from engine.core.consistency import _place_text_keys, _similar
    for a, b in (("Klod", "v Klodech"), ("Klod", "Kloda"), ("Rattenbach", "Rottenbach")):
        assert _similar(_place_text_keys(a, ONT), _place_text_keys(b, ONT)), (a, b)


@pytest.mark.parametrize("kind, a, b", [
    ("given", "Johann", "Johann Nep."), ("given", "Anton", "Joan: Antonius:"), ("given", "Agnes", "Agnes Bram[…]"),
    ("surname", "Lučerová", "Lučzerowa"), ("surname", "Brunner", "[snad Brunner]"), ("surname", "Bramwell", "Bramwell Bramwel"),
    ("surname", "Hlubinová", "Hlubiny"), ("surname", "Bramwellová", "Bram-wellowý"), ("given", "Elisabeth", "Elizabeth"),
    ("given", "Georg", "Görg"),
])
def test_more_written_forms_share_a_group(kind, a, b):
    assert len(name_groups(_forms(a, b), kind, ONT)) == 1


def test_a_qualifier_alone_is_no_surname():
    assert not name_stems("st.", "surname", ONT)
    assert name_stems("Bramwell st.", "surname", ONT) == name_stems("Bramwell", "surname", ONT)


def test_a_hyphen_before_a_capital_keeps_two_names():
    assert name_stems("Bramwell-Kessler", "surname", ONT) != name_stems("Bramwellkessler", "surname", ONT)


def test_a_note_or_district_in_parentheses_is_no_second_reading():
    from engine.core.consistency import _place_text_keys, _similar
    assert not _similar(_place_text_keys("Hrabova (Kolov)", ONT), _place_text_keys("Kolov", ONT))
    assert len(name_groups(_forms("Anna (vdova)", "Marie (vdova)"), "given", ONT)) == 2
    assert len(name_groups(_forms("Bramwellová (vdova)", "Kesslerová (vdova)"), "surname", ONT)) == 2


@pytest.mark.parametrize("a, b", [("Malinová", "Malá"), ("Mladinová", "Mladá"), ("Kalinová", "Kalová")])
def test_ina_surnames_stay_apart_from_short_ones(a, b):
    assert len(name_groups(_forms(a, b), "surname", ONT)) == 2


def test_a_profile_surname_that_is_also_a_given_name_stays_when_the_profile_has_a_given_name(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_m", "full_name": "Josef Martin", "given_name": "Josef", "surname": "Martin", "sex": "M"},
         "person_id": "P_m", "role": "principal", "recorded": {"given": "Josef", "surname": "Kessler"}}])
    assert [c.part for c in _conflicts(root) if c.person_id == "P_m"] == ["surname"]


def test_a_one_letter_suffix_is_too_short_to_match():
    assert len(name_groups(_forms("Bramwellová", "Kessler", "…a"), "surname", ONT)) == 2
    assert not name_stems("…a", "surname", ONT)


def test_a_capitalised_note_shared_by_two_surnames_does_not_join_them():
    groups = name_groups(_forms("Bramwell (Inwohner)", "Kessler (Inwohner)", "Brunner"), "surname", ONT)
    assert len(groups) == 3 and inconsistent(groups)
    assert len(name_groups(_forms("Bramwellová (Vdova)", "Kesslerová (Vdova)"), "surname", ONT)) == 2


def test_a_given_name_in_parentheses_is_a_second_reading_even_with_brackets():
    assert name_stems("Anna ([M]arie)", "given", ONT) & name_stems("Marie", "given", ONT)
    assert not name_stems("Anna (Witwe)", "given", ONT) & name_stems("Witwe", "given", ONT)


def test_a_surname_written_only_in_parentheses_still_counts():
    assert len(name_groups(_forms("Bramwell", "(Kessler)"), "surname", ONT)) == 2


def test_a_maiden_name_that_is_a_given_name_is_still_compared(tmp_path):
    root = _person_ws(tmp_path)
    _apply(root, "b1", "baptism", "1820-05-01", [
        {"new": {"id": "P_d", "full_name": "Agnes Pavel", "given_name": "Agnes", "surname": "Pavel",
                 "maiden_surname": "Pavel", "sex": "F"}, "person_id": "P_d", "role": "principal",
         "recorded": {"birth_surname": "Kessler"}}])
    assert [c.part for c in _conflicts(root) if c.person_id == "P_d"] == ["birth_surname"]
