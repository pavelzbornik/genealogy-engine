"""A rough birth date counts by its latest possible year when the engine presumes someone dead by age.

The cutoff is this year minus `presumed_dead_after_years`. A birth after it means living. Each person has a birth and,
where the case says so, a residence long after the cutoff that shows nothing but that they were alive then.
"""
from __future__ import annotations

import datetime
import itertools
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common.open_data_validator import compute_default_living
from engine.core.couple_chart import _unnamed_visible
from engine.core.db import default_db_path, sync_db
from engine.core.reasoner import ABOUT_MARGIN
from engine.core.storage import CanonicalStore, read_json, write_json_atomic

THIS_YEAR = datetime.date.today().year
CUTOFF = THIS_YEAR - 100


def _date(year, precision, year_end=None):
    date = {"iso": f"{year:04d}", "year": year, "month": None, "day": None, "precision": precision,
            "orig_calendar": "gregorian", "orig_text": ""}
    return dict(date, year_end=year_end) if year_end else date


def _living(root, birth, late_record=False, death=False, override=None, status="accepted", baptism=None):
    store = CanonicalStore(str(root))
    store.save_project({"schema_version": 1, "id": "test", "living_policy": {"presumed_dead_after_years": 100}})
    person = {"id": "P1", "sex": "F", "full_name": "Ada Moss"}
    if override is not None:
        person["living_override"] = override
    write_json_atomic(store.person_shard_path("P1"), {"P1": person})
    dates = {"birth": birth, "baptism": baptism, "residence": _date(CUTOFF + 30, "year") if late_record else None,
             "death": _date(CUTOFF + 40, "year") if death else None}
    events = {kind: {"id": kind, "kind": kind, "status": status if kind == "birth" else "accepted", "date": date,
                     "evidence": [], "participants": [{"person_id": "P1", "role": "principal"}]}
              for kind, date in dates.items() if date}
    if events:
        write_json_atomic(store.event_shard_path(next(iter(events.values()))), events)
    sync_db(store.root)
    con = sqlite3.connect(default_db_path(store.root))
    try:
        return bool(con.execute("SELECT is_living FROM person_computed WHERE person_id = 'P1'").fetchone()[0])
    finally:
        con.close()


@pytest.mark.parametrize("birth,late_record", [
    (_date(CUTOFF - 6, "range", CUTOFF + 4), False),
    (_date(CUTOFF - 6, "range", CUTOFF + 4), True),
    (_date(CUTOFF - 6, "after"), True),     # no latest year, so the later record decides
    (_date(CUTOFF - 6, "range"), True),     # a range without its end has no latest year either
    (_date(CUTOFF - ABOUT_MARGIN + 1, "approx"), False),
    (_date(CUTOFF - 1, "about"), False),    # the same precision, as older bundles stored it
])
def test_a_birth_that_may_be_after_the_cutoff_does_not_prove_a_death(tmp_path, birth, late_record):
    assert _living(tmp_path, birth, late_record)


@pytest.mark.parametrize("birth,late_record,living", [
    (_date(CUTOFF - 1, "year"), True, False),
    (_date(CUTOFF, "year"), True, False),
    (_date(CUTOFF + 1, "year"), False, True),
    (_date(CUTOFF - 26, "range", CUTOFF - 6), True, False),
    (_date(CUTOFF - 1, "before"), True, False),
    (_date(CUTOFF + 4, "before"), False, True),
    (_date(CUTOFF - ABOUT_MARGIN, "approx"), True, False),
    (_date(CUTOFF - ABOUT_MARGIN, "about"), True, False),
    (_date(CUTOFF + 1, "approx"), False, True),
    (_date(CUTOFF - 6, "after"), False, False),   # as without a birth date: nothing shows a later life
    (None, True, True),
    (None, False, False),
])
def test_what_stays_as_it_is(tmp_path, birth, late_record, living):
    assert _living(tmp_path, birth, late_record) is living


@pytest.mark.parametrize("latest,living", [(CUTOFF, False), (CUTOFF + 1, True)])
def test_a_latest_year_on_the_cutoff_counts_like_the_same_exact_year(tmp_path, latest, living):
    births = [_date(latest, "year"), _date(latest, "before"), _date(latest - 10, "range", latest),
              *(_date(latest - ABOUT_MARGIN, word) for word in ("approx", "about", "circa"))]
    assert [_living(tmp_path / str(n), birth, late_record=True) for n, birth in enumerate(births)] == [living] * 6


@pytest.mark.parametrize("precision", ["after", "range"])
def test_a_disputed_birth_after_the_cutoff_still_protects(tmp_path, precision):
    assert _living(tmp_path, _date(CUTOFF + 4, precision), status="disputed")


def test_a_baptism_range_without_its_end_is_no_latest_birth(tmp_path):
    assert _living(tmp_path, _date(CUTOFF - 6, "after"), late_record=True, baptism=_date(CUTOFF - 6, "range"))


def test_a_database_of_the_old_rule_is_rebuilt_without_any_file_change(tmp_path):
    assert _living(tmp_path, _date(CUTOFF - 6, "range", CUTOFF + 4))
    path = default_db_path(str(tmp_path))
    con = sqlite3.connect(path)
    with con:   # what version 1.3.33, the last one with the old rule, had stored
        con.execute("UPDATE _meta SET value = '1.3.33' WHERE key = 'schema_version'")
        con.execute("UPDATE person_computed SET is_living = 0")
    con.close()
    assert sync_db(str(tmp_path))["full_rebuild"]
    con = sqlite3.connect(path)
    assert con.execute("SELECT is_living FROM person_computed").fetchall() == [(1,)]
    con.close()


def test_a_known_death_and_a_manual_setting_win(tmp_path):
    rough = _date(CUTOFF - 6, "range", CUTOFF + 4)
    assert not _living(tmp_path / "death", rough, late_record=True, death=True)
    assert not _living(tmp_path / "dead", rough, late_record=True, override=False)
    assert _living(tmp_path / "living", _date(CUTOFF - 40, "year"), override=True)


@pytest.mark.parametrize("person,living", [
    ({"birth_year": CUTOFF - ABOUT_MARGIN + 1, "birth_approx": True}, True),
    ({"birth_year": CUTOFF - ABOUT_MARGIN, "birth_approx": True}, False),
    ({"birth_year": CUTOFF - 1, "birth_approx": False}, False),
    ({"birth_year": CUTOFF}, False),
    ({"birth_year": CUTOFF + 1}, True),
    ({"birth_date": f"{CUTOFF - 1}-05-05"}, False),
    ({"birth_year": CUTOFF - 1, "birth_approx": True, "death_year": CUTOFF + 40}, False),
    ({}, True),
])
def test_open_data_candidates_follow_the_same_rule(person, living):
    assert compute_default_living(person, current_year=THIS_YEAR, presumed_dead_after_years=100) is living


def _old_rule(year, override, death, undated_rule):
    """The rule before rough births counted by their latest year: any birth year decides alone."""
    if override is not None:
        return override
    if death:
        return False
    return year > CUTOFF if year else undated_rule


def test_nobody_goes_from_living_to_dead(tmp_path):
    """Every combination of birth, second birth, later record, parent, death and mark, with the old and the new rule."""
    births = [None, *(_date(CUTOFF + n, precision) for n in (-60, -11, -10, -9, -1, 0, 1, 4)
                      for precision in ("year", "exact", "approx", "about", "circa", "before", "after", "unknown")),
              _date(CUTOFF - 6, "range", CUTOFF + 4), _date(CUTOFF - 26, "range", CUTOFF - 6),
              _date(CUTOFF - 6, "range"), _date(CUTOFF + 2, "range", CUTOFF + 9)]
    second = [None, _date(CUTOFF - 20, "year"), _date(CUTOFF + 2, "approx"), _date(CUTOFF - 3, "after")]
    mothers = [None, _date(CUTOFF - 25, "year"), _date(CUTOFF + 5, "year")]
    deaths = [None, _date(CUTOFF + 40, "year")]
    cases = [*itertools.product(births, second, (None, "accepted", "disputed"), (False, True), mothers, deaths, (None,),
                                ("accepted", "disputed")),
             *itertools.product(births, (None,), (None,), (False, True), (None,), deaths, (True, False),
                                ("accepted", "disputed"))]
    # Two disputed births: which one ranks first is not what this test is about.
    cases = [case for case in cases if (case[1] is None) == (case[2] is None) and not case[2] == case[7] == "disputed"]

    store = CanonicalStore(str(tmp_path))
    store.save_project({"schema_version": 1, "id": "test", "living_policy": {"presumed_dead_after_years": 100}})
    persons, events, relationships = {}, {}, {}

    def add(pid, kind, date, status="accepted"):
        eid = f"e{len(events)}"
        events[eid] = {"id": eid, "kind": kind, "status": status, "date": date, "evidence": [],
                       "participants": [{"person_id": pid, "role": "principal"}]}

    for n, (birth, other, status, record, mother, death, override, birth_status) in enumerate(cases):
        for pid in (f"P{n}", f"U{n}"):   # U has the same family and records but no birth: what the second check says
            persons[pid] = {"id": pid, "sex": "F", "full_name": "Ada Moss",
                            **({"living_override": override} if override is not None else {})}
            if record:
                add(pid, "residence", _date(CUTOFF + 30, "year"))
            if death:
                add(pid, "death", death)
            if mother:
                persons[f"M{n}"] = {"id": f"M{n}", "sex": "F", "full_name": "Eva Moss"}
                relationships[f"r{pid}"] = {"id": f"r{pid}", "kind": "parent_child", "from_person_id": f"M{n}",
                                            "to_person_id": pid, "role": "mother", "status": "accepted"}
        if mother:
            add(f"M{n}", "birth", mother)
        if birth:
            add(f"P{n}", "birth", birth, birth_status)
        if other:
            add(f"P{n}", "birth", other, status)
    for entries, path in ((persons, store.person_shard_path("P0")), (relationships, store.relationship_shard_path("r")),
                          (events, store.event_shard_path(events["e0"]))):
        write_json_atomic(path, entries)
    sync_db(store.root)
    con = sqlite3.connect(default_db_path(store.root))
    living = dict(con.execute("SELECT person_id, is_living FROM person_computed"))
    shown = dict(con.execute("SELECT person_id, birth_year FROM person_computed"))
    con.close()

    lost, gained = [], 0
    for n, (birth, other, _, _, _, death, override, birth_status) in enumerate(cases):
        # The old rule used the year the database shows, or that of a disputed birth when there is no accepted one.
        year = shown[f"P{n}"] or ((birth if birth_status == "disputed" else None) or other or {}).get("year")
        old = _old_rule(year, override, death, bool(living[f"U{n}"]))
        new = bool(living[f"P{n}"])
        if old and not new:
            lost.append(cases[n])
        gained += new and not old
    assert not lost
    assert gained > 100


def test_the_parents_nobody_named_stay_hidden_for_a_living_child():
    child = {"extra_json": '{"unnamed_parents": {"father": {}}}', "birth_year": CUTOFF - 1, "primary_kekule": 1}
    assert _unnamed_visible(dict(child, is_living=0), "father", THIS_YEAR) is True
    assert _unnamed_visible(dict(child, is_living=1), "father", THIS_YEAR) is False
    undated = dict(child, birth_year=None, primary_kekule=17)
    assert _unnamed_visible(dict(undated, is_living=0), "father", THIS_YEAR) is True
    assert _unnamed_visible(dict(undated, is_living=1), "father", THIS_YEAR) is False


@pytest.mark.parametrize("role,age", [("mother", 55), ("father", 85)])
@pytest.mark.parametrize("precision", ["approx", "about", "circa", "year"])
def test_whole_year_ages_do_not_cost_an_undated_child_a_year(tmp_path, role, age, precision):
    """A parent born in December and a child in January are a calendar year further apart than the parent's age."""
    margin = 0 if precision == "year" else ABOUT_MARGIN

    def child_lives(folder, latest):
        store = CanonicalStore(str(folder))
        store.save_project({"schema_version": 1, "id": "test", "living_policy": {"presumed_dead_after_years": 100}})
        for pid, sex in (("PA", "F" if role == "mother" else "M"), ("KID", "F")):
            path = store.person_shard_path(pid)
            write_json_atomic(path, dict(read_json(path, {}), **{pid: {"id": pid, "sex": sex, "full_name": "Ada Moss"}}))
        write_json_atomic(store.relationship_shard_path("r"), {"r": {
            "id": "r", "kind": "parent_child", "from_person_id": "PA", "to_person_id": "KID", "role": role,
            "status": "accepted"}})
        events = {"b": {"id": "b", "kind": "birth", "status": "accepted", "date": _date(latest - margin, precision),
                        "participants": [{"person_id": "PA", "role": "principal"}]},
                  "n": {"id": "n", "kind": "other", "status": "accepted", "date": _date(CUTOFF + 54, "year"),
                        "participants": [{"person_id": "KID", "role": "mentioned"}]}}
        write_json_atomic(store.event_shard_path(events["b"]), events)
        sync_db(store.root)
        con = sqlite3.connect(default_db_path(store.root))
        try:
            return bool(con.execute("SELECT is_living FROM person_computed WHERE person_id = 'KID'").fetchone()[0])
        finally:
            con.close()

    assert child_lives(tmp_path / "edge", CUTOFF - age)
    assert not child_lives(tmp_path / "older", CUTOFF - age - 1)
