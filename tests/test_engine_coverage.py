"""Coverage worklist steps (`worklist_rows`) and the comparison of research-round snapshots (`diff_coverage`).

Row keys and texts (`krok`, `kroky`, `zapisy`, `nove_fs`, `splnene_kroky`…) are the engine's own snapshot format.
"""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.coverage import diff_coverage, worklist_rows


def person(**values):
    result = {"name": "Anna", "gid": "I1", "birth": ["", ""], "death": ["", ""],
              "resi": ["", ""], "parents": [], "children": [], "spouses": [], "records": []}
    result.update(values)
    return result


# ---- steps ----

def test_step_one_missing_fs():
    assert worklist_rows({"I1": person()}, [], None, {})[0]["krok"] == 1


def test_step_two_unread_fs():
    assert worklist_rows({"I1": person(fs="FS-1")}, [], None, {})[0]["krok"] == 2


def test_step_three_census():
    p = person(fs="FS-1", by=1899, birth=["1899", "Horní Lhota"])
    assert worklist_rows({"I1": p}, [], {"sources": {"FS-1": []}}, {})[0]["krok"] == 3


def test_step_four_parish():
    p = person(fs="FS-1", by=1800, birth=["1800", "Horní Lhota"])
    parishes = {"Horní Lhota": {"fara": "Horní Lhota"}}
    assert worklist_rows({"I1": p}, [], {"sources": {"FS-1": []}}, parishes)[0]["krok"] == 4


def test_step_five_no_clue():
    assert worklist_rows({"I1": person(fs="FS-1")}, [], {"sources": {"FS-1": []}}, {})[0]["krok"] == 5


def test_step_one_includes_parent_fs_hint():
    people = {"I1": person(parents=["I2"]), "I2": person(name="Jan", fs="FS-2")}
    row = next(r for r in worklist_rows(people, [], None, {}) if r["id"] == "I1")
    assert "Jan má FS ID FS-2" in row["popis"]


# ---- snapshot diff ----

def test_diff_reports_records_fs_and_completed_census():
    before = [{"id": "p1", "gid": "I1", "name": "Anna", "k": 2, "blood": True,
               "fs": None, "zaznamy": 1, "zapisy": ["old"],
               "kroky": [[1, "FS"], [3, "census"]],
               "scitani_chybi": [[1900, "Horní Lhota"], [1910, "Horní Lhota"]]}]
    after = [{"id": "p9", "gid": "I1", "name": "Anna", "k": 2, "blood": True,
              "fs": "A-B", "zaznamy": 2, "zapisy": ["old", "new"],
              "kroky": [[3, "census"]], "scitani_chybi": [[1910, "Horní Lhota"]]}]
    result = diff_coverage(before, after)
    assert result["nove_zapisy"] == ["Anna (+1)"]
    assert result["nove_fs"] == ["Anna"]
    assert "Anna: krok 1 (FS)" in result["splnene_kroky"]
    assert "Anna: sčítání 1900" in result["splnene_kroky"]
    assert result["souhrn_po"]["predci"] == {"celkem": 1, "zapis": 1, "fs": 1}


def test_diff_accepts_legacy_list_against_engine_snapshot():
    before = [{"gid": "I1", "krok": 1}]
    after = {"queue": [{"id": "I1", "gid": "I1", "name": "Anna", "krok": 2,
                        "kroky": [[2, "sources"]], "zaznamy": 0, "zapisy": [], "fs": "A-B"}]}
    assert diff_coverage(before, after)["nove_fs"] == ["Anna"]


def test_missing_queue_is_rejected_with_value_error():
    with pytest.raises(ValueError, match="queue"):
        diff_coverage({}, {"queue": []})


def test_engine_snapshot_diff_reports_person_changes():
    row = {"id": "I1", "gid": "I1", "name": "Anna", "zaznamy": 0, "zapisy": [],
           "fs": None, "kroky": [[1, "FS"]]}
    changed = dict(row, fs="ABCD-123", kroky=[[5, "no clue"]])
    result = diff_coverage({"queue": [row]}, {"queue": [changed]})
    assert result["nove_fs"] == ["Anna"]
    assert result["splnene_kroky"] == ["Anna: krok 1 (FS)"]


def test_census_year_later_in_the_record_key_counts_as_read():
    records = [{"klic": "town_scitani_family_1900", "nazev": "Census 1900: family", "druh": "S"},
               {"klic": "town_scitani_house_39_owner_1910", "nazev": "Census 1910", "druh": "S"}]
    p = person(fs="FS-1", by=1880, birth=["1880", "Horní Lhota"],
               records=["town_scitani_family_1900", "town_scitani_house_39_owner_1910"])
    row = worklist_rows({"I1": p}, records, {"sources": {"FS-1": []}}, {})[0]
    assert row["scitani_ctena"] == [1900, 1910]


def test_record_without_a_census_year_in_its_key_is_not_read():
    records = [{"klic": "town_registration_1912", "nazev": "Registration", "druh": "S"}]
    p = person(fs="FS-1", by=1880, records=["town_registration_1912"])
    assert worklist_rows({"I1": p}, records, {"sources": {"FS-1": []}}, {})[0]["scitani_ctena"] == []


@pytest.mark.parametrize("key, year", [("town_scitani_1900_person_1880", 1900),
                                       ("town_scitani_house_1850_owner_1910", 1910),
                                       ("town_scitani_family_1900", 1900)])
def test_census_year_prefers_the_part_after_scitani_then_the_last_year(key, year):
    from engine.core.coverage import census_year
    assert census_year(key) == year
