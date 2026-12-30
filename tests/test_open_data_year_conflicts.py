"""Year conflicts in open-data matches against fictional people."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.calendars import parse_date
from engine.core.open_data import _load_existing_persons, _match_existing_person, open_data_search
from engine.core.storage import write_json_atomic


PERSON = {"given_name": "Mira", "surname": "Vale"}
CANDIDATE = {**PERSON, "municipality": "Mistvale"}


def _existing(**evidence):
    return {
        "id": "p1", "first_given": "mira", "surname_keys": {"vale"}, "places": {"mistvale"},
        "birth_dates": set(), "birth_years": {1840}, "death_dates": set(), "death_years": {1910},
        **evidence,
    }


@pytest.mark.parametrize("birth_date", ["1840-03-04", None])
def test_date_only_death_vetoes_birth_match(birth_date):
    candidate = {**CANDIDATE, "birth_date": birth_date, "birth_year": 1840, "death_date": "1912-06-07"}
    existing = _existing(birth_dates={"1840-03-04"})
    assert _match_existing_person(candidate, [existing], "FR") is None


@pytest.mark.parametrize("birth", [{"birth_year": 1842}, {"birth_date": "1842-03-04"}])
@pytest.mark.parametrize("death_date", ["1910-06-07", None])
def test_death_matches_respect_birth_year_conflict(birth, death_date):
    candidate = {**CANDIDATE, **birth, "death_date": death_date, "death_year": 1910}
    existing = _existing(death_dates={"1910-06-07"})
    assert _match_existing_person(candidate, [existing], "FR") is None


@pytest.mark.parametrize("date", [{"birth_date": "1840-03-04"}, {"death_date": "1910-06-07"}])
def test_date_alone_cannot_supply_a_positive_year_match(date):
    assert _match_existing_person({**CANDIDATE, **date}, [_existing()], "FR") is None


@pytest.mark.parametrize("birth_date", ["1841-03-04", "1842-02-30", None])
def test_only_a_valid_conflicting_birth_date_vetoes_an_exact_death(birth_date):
    candidate = {**CANDIDATE, "birth_date": birth_date, "death_date": "1910-06-07"}
    existing = _existing(death_dates={"1910-06-07"})
    assert _match_existing_person(candidate, [existing], "FR") == (
        "p1", "exact_death_date_and_name", "matched",
    )


def test_death_year_match_skips_conflict_but_still_requires_place_agreement():
    candidate = {**CANDIDATE, "birth_year": 1842, "death_year": 1910}
    elsewhere = _existing(id="p2", birth_years={1841}, places={"farvale"})
    compatible = _existing(id="p3", birth_years={1841})
    assert _match_existing_person(candidate, [_existing(), elsewhere], "FR") is None
    assert _match_existing_person(candidate, [_existing(), elsewhere, compatible], "FR") == (
        "p3", "death_year_municipality_and_name", "matched",
    )


def _workspace(root, birth, death, birth_kind="birth"):
    write_json_atomic(root / "data/persons/0.json", {"p1": {"id": "p1", **PERSON}})
    write_json_atomic(root / "data/places.json", {"town": {"id": "town", "name": "Mistvale"}})
    write_json_atomic(root / "data/events/by-volume/base.json", {
        kind: {
            "id": kind, "kind": kind, "status": "accepted", "date": parse_date(date),
            "place_id": "town", "participants": [{"person_id": "p1", "role": "principal"}],
        }
        for kind, date in ((birth_kind, birth), ("death", death))
    })


@pytest.mark.parametrize(("death", "compatible"), [
    ("1910", False), ("1911", True), ("1912", True),
    ("about 1910", True), ("after 1900", True), ("before 1920", True),
    ("between 1900 and 1920", True),
])
def test_date_only_death_checks_firm_workspace_years(tmp_path, death, compatible):
    _workspace(tmp_path, "1840-03-04", death)
    existing = _load_existing_persons(str(tmp_path), "FR")
    candidate = {**CANDIDATE, "birth_date": "1840-03-04", "birth_year": 1840, "death_date": "1912-06-07"}
    match = _match_existing_person(candidate, existing, "FR")
    assert match == (("p1", "exact_birth_date_and_name", "matched") if compatible else None)


@pytest.mark.parametrize(("birth_year", "approx", "basis"), [
    (1842, False, None),
    (1842, True, None),
    (1841, True, "birth_year_municipality_and_name"),
    (1841, False, "death_year_municipality_and_name"),
    (None, False, "death_year_municipality_and_name"),
])
def test_death_year_fallback_checks_workspace_birth(tmp_path, birth_year, approx, basis):
    _workspace(tmp_path, "1840", "1910")
    existing = _load_existing_persons(str(tmp_path), "FR")
    candidate = {**CANDIDATE, "birth_year": birth_year, "birth_approx": approx, "death_year": 1910}
    match = _match_existing_person(candidate, existing, "FR")
    assert match == (("p1", basis, "matched") if basis else None)


@pytest.mark.parametrize(("kind", "date"), [
    ("birth", "before 1850"), ("birth", "about 1845"), ("baptism", "1843"),
])
def test_distant_birth_evidence_is_insufficient_for_automatic_match(tmp_path, kind, date):
    # A birth in 1840 fits "before 1850", but the loader only retains the year.
    _workspace(tmp_path, date, "1910-06-07", birth_kind=kind)
    existing = _load_existing_persons(str(tmp_path), "FR")
    candidate = {**CANDIDATE, "birth_year": 1840, "death_date": "1910-06-07", "death_year": 1910}
    assert _match_existing_person(candidate, existing, "FR") is None


def test_search_cannot_retry_conflicting_birth_year_as_death_year_match(tmp_path):
    _workspace(tmp_path, "1840", "1910-06-07")
    (tmp_path / "justice.jsonl").write_text(json.dumps({
        **CANDIDATE, "birth_year": 1842, "death_date": "1910-06-07", "date_from": "1890-03-04",
    }), encoding="utf-8")
    report = open_data_search(str(tmp_path), country="CZ", data_dir=str(tmp_path),
                              surnames=["Vale"], datasets=["justice"])
    assert report["matched_existing"] == []
    assert report["new_candidates_count"] == 1
