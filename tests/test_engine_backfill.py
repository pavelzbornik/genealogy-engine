"""Tests for deterministic, reasoner-verified text backfill (engine/core/backfill.py)."""
from __future__ import annotations

import json

import pytest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.backfill import backfill_records, _extract_event_for_record
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, write_json_atomic


def test_backfill_rejects_equally_plausible_namesakes():
    persons = {
        pid: {"id": pid, "given_name": "Jan", "surname": "Novák", "sex": "M", "birth_year": 1834}
        for pid in ("I1", "I2")
    }
    record = {"id": "lhota_krest_jan_novak_1834", "kind": "baptism",
              "title": "Křest Jana Nováka", "date": {"year": 1834}}
    event, reason = _extract_event_for_record(record, ["I1", "I2"], persons, {}, set(), [], {}, {"": "pl_lhota"})
    assert event is None
    assert reason == "ambiguous_principal"


def test_backfill_rejects_equally_plausible_deceased_namesakes():
    persons = {
        pid: {"id": pid, "given_name": "Jan", "surname": "Novák", "sex": "M", "death_year": 1834}
        for pid in ("I1", "I2")
    }
    record = {"id": "lhota_umrti_jan_novak_1834", "kind": "death",
              "title": "Úmrtí Jana Nováka", "date": {"year": 1834}}
    event, reason = _extract_event_for_record(record, ["I1", "I2"], persons, {}, set(), [], {}, {})
    assert event is None
    assert reason == "ambiguous_deceased"


def test_backfill_rejects_equally_plausible_married_couples():
    persons = {
        "I1": {"given_name": "Jan", "surname": "Novák", "sex": "M"},
        "I2": {"given_name": "Marie", "surname": "Nováková", "sex": "F"},
        "I3": {"given_name": "Jan", "surname": "Novák", "sex": "M"},
        "I4": {"given_name": "Marie", "surname": "Nováková", "sex": "F"},
    }
    record = {"id": "lhota_snatek", "kind": "marriage", "title": "Sňatek Jana Nováka a Marie Novákové", "date": {"year": 1834}}
    event, reason = _extract_event_for_record(record, list(persons), persons, {}, {("I1", "I2"), ("I3", "I4")}, [], {}, {"": "pl_lhota"})
    assert event is None
    assert reason == "ambiguous_couple"


def test_backfill_extracts_baptism_with_parents_and_address(tmp_path: Path):
    ws = tmp_path / "bf_ws"
    init_workspace(
        str(ws),
        project_id="test-bf",
        name="Test BF",
        locale="cs",
        root_name="Antonin Novak",
        root_sex="M",
        root_birth_year=1834,
        build_db=False,
    )
    store = CanonicalStore(str(ws))
    # Add father & mother
    store.upsert_sharded_dict(store.person_shard_path("I2"), {
        "I2": {"id": "I2", "slug": "jan-novak", "given_name": "Jan", "surname": "Novák", "sex": "M"}
    })
    store.upsert_sharded_dict(store.person_shard_path("I3"), {
        "I3": {"id": "I3", "slug": "marie-novakova", "given_name": "Marie", "surname": "Nováková", "sex": "F"}
    })
    store.upsert_sharded_dict(store.relationship_shard_path("rel_f"), {
        "rel_f": {"id": "rel_f", "kind": "parent_child", "from_person_id": "I2", "to_person_id": "I1", "role": "father", "status": "accepted", "evidence": []}
    })
    store.upsert_sharded_dict(store.relationship_shard_path("rel_m"), {
        "rel_m": {"id": "rel_m", "kind": "parent_child", "from_person_id": "I3", "to_person_id": "I1", "role": "mother", "status": "accepted", "evidence": []}
    })
    write_json_atomic(store.places_path(), {
        "pl_lhota": {"id": "pl_lhota", "name": "Lhota", "country": "CZ"}
    })
    write_json_atomic(store.addresses_path(), {
        "addr_lhota_12": {"id": "addr_lhota_12", "place_id": "pl_lhota", "house_number": "12", "label": "čp. 12"}
    })
    write_json_atomic(store.volumes_path(), {
        "vol_1": {"id": "vol_1", "title": "Matrika Lhota", "place_id": "pl_lhota"}
    })
    store.upsert_sharded_dict(store.record_shard_path("vol_1"), {
        "lhota_krest_antonin_novak_1834": {
            "id": "lhota_krest_antonin_novak_1834",
            "volume_id": "vol_1",
            "kind": "baptism",
            "date": {"iso": "1834-08-05", "year": 1834, "month": 8, "day": 5, "precision": "exact", "orig_calendar": "gregorian", "orig_text": "5. 8. 1834"},
            "title": "Křest Antonína Nováka",
            "summary": "Antonín se narodil 5. 8. 1834 ve Lhotě čp. 12.",
            "extraction_state": "legacy_backfill",
        }
    })
    write_json_atomic(store.legacy_record_links_path(), [
        {"person_id": "I1", "record_id": "lhota_krest_antonin_novak_1834", "role": "mentioned"},
        {"person_id": "I2", "record_id": "lhota_krest_antonin_novak_1834", "role": "mentioned"},
        {"person_id": "I3", "record_id": "lhota_krest_antonin_novak_1834", "role": "mentioned"},
    ])

    dry = backfill_records(str(ws), dry_run=True)
    assert dry["ready_count"] == 1
    assert dry["ready_with_address"] == 1

    res = backfill_records(str(ws), dry_run=False)
    assert res["applied_count"] == 1
    assert res["rolled_back_reasoner"] == 0

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rec = con.execute("SELECT extraction_state FROM records WHERE id = 'lhota_krest_antonin_novak_1834'").fetchone()
        assert rec["extraction_state"] == "complete"
        ev = con.execute("SELECT id, kind, place_id, address_id FROM events WHERE id = 'ev_bf_lhota_krest_antonin_novak_1834'").fetchone()
        assert ev is not None
        assert ev["kind"] == "baptism"
        assert ev["place_id"] == "pl_lhota"
        assert ev["address_id"] == "addr_lhota_12"
        parts = {r["person_id"]: r["role"] for r in con.execute("SELECT person_id, role FROM event_participants WHERE event_id = ?", (ev["id"],)).fetchall()}
        assert parts == {"I1": "principal", "I2": "father", "I3": "mother"}
    finally:
        con.close()


def test_backfill_rolls_back_event_causing_hard_reasoner_error(tmp_path: Path):
    ws = tmp_path / "bf_rb"
    init_workspace(
        str(ws),
        project_id="test-rb",
        name="Test Rollback",
        locale="cs",
        root_name="Jan Novak",
        root_sex="M",
        root_birth_year=1870,
        build_db=False,
    )
    store = CanonicalStore(str(ws))
    # Child born 1908 -> father I1 CANNOT die in 1906!
    store.upsert_sharded_dict(store.person_shard_path("I2"), {
        "I2": {"id": "I2", "slug": "dcera-novakova", "given_name": "Anna", "surname": "Nováková", "sex": "F"}
    })
    store.upsert_sharded_dict(store.relationship_shard_path("rel_f"), {
        "rel_f": {"id": "rel_f", "kind": "parent_child", "from_person_id": "I1", "to_person_id": "I2", "role": "father", "status": "accepted", "evidence": []}
    })
    ev_child_birth = {
        "id": "ev_child_birth",
        "kind": "birth",
        "date": {"iso": "1908-05-01", "year": 1908, "month": 5, "day": 1, "precision": "exact", "orig_calendar": "gregorian", "orig_text": "1. 5. 1908"},
        "place_id": None,
        "address_id": None,
        "participants": [{"person_id": "I2", "role": "principal"}],
        "evidence": [{"record_id": None, "confidence": "doc"}],
        "status": "accepted",
    }
    store.upsert_sharded_dict(store.event_shard_path(ev_child_birth), {"ev_child_birth": ev_child_birth})
    write_json_atomic(store.places_path(), {"pl_lhota": {"id": "pl_lhota", "name": "Lhota", "country": "CZ"}})
    write_json_atomic(store.volumes_path(), {"vol_1": {"id": "vol_1", "title": "Matrika Lhota", "place_id": "pl_lhota"}})
    store.upsert_sharded_dict(store.record_shard_path("vol_1"), {
        "lhota_umrti_jan_novak_1906": {
            "id": "lhota_umrti_jan_novak_1906",
            "volume_id": "vol_1",
            "kind": "death",
            "date": {"iso": "1906-07-15", "year": 1906, "month": 7, "day": 15, "precision": "exact", "orig_calendar": "gregorian", "orig_text": "15. 7. 1906"},
            "title": "Úmrtí Jana Nováka",
            "summary": "Zemřel 15. 7. 1906 ve Lhotě.",
            "extraction_state": "legacy_backfill",
        }
    })
    write_json_atomic(store.legacy_record_links_path(), [
        {"person_id": "I1", "record_id": "lhota_umrti_jan_novak_1906", "role": "mentioned"},
    ])

    res = backfill_records(str(ws), dry_run=False, verify_reasoner=True)
    assert res["rolled_back_reasoner"] == 1
    assert res["applied_count"] == 0

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rec = con.execute("SELECT extraction_state FROM records WHERE id = 'lhota_umrti_jan_novak_1906'").fetchone()
        assert rec["extraction_state"] == "legacy_backfill"
        ev = con.execute("SELECT id FROM events WHERE id = 'ev_bf_lhota_umrti_jan_novak_1906'").fetchone()
        assert ev is None
    finally:
        con.close()


def test_backfill_stillborn_and_missing_bride_emit_safe_mention_events():
    persons = {
        "P_F": {"id": "P_F", "given_name": "Ignaz", "surname": "Novák", "sex": "M", "birth_year": 1863, "death_year": None},
        "P_M": {"id": "P_M", "given_name": "Marie", "surname": "Černá", "sex": "F", "birth_year": 1880, "death_year": None},
        "P_SON": {"id": "P_SON", "given_name": "Karel", "surname": "Novák", "sex": "M", "birth_year": 1900, "death_year": None},
    }
    parents_of = {"P_SON": {"father": "P_F", "mother": "P_M"}}
    couples = {("P_F", "P_M"), ("P_M", "P_F")}

    # Stillborn twins death linked only to parents -> must NOT make father deceased
    rec_twins = {
        "id": "lhota_umrti_dvojcata_novak_1906",
        "kind": "death",
        "title": "Mrtvě narozená dvojčata Ignaze Nováka",
        "date": {"year": 1906, "iso": "1906-07-15"},
    }
    ev1, r1 = _extract_event_for_record(rec_twins, ["P_F", "P_M"], persons, parents_of, couples, [], {}, {"": "pl_lhota"})
    assert r1 is None and ev1 is not None
    assert ev1["kind"] == "other"
    assert all(p["role"] == "mentioned" for p in ev1["participants"])

    # Son's marriage where bride is not a person node -> must NOT pair parents as groom & bride
    rec_wed = {
        "id": "lhota_snatek_karel_novak_anna_1924",
        "kind": "marriage",
        "title": "Sňatek Karla Nováka, syna Ignaze, a Anny",
        "date": {"year": 1924, "iso": "1924-05-10"},
    }
    ev2, r2 = _extract_event_for_record(rec_wed, ["P_F", "P_M", "P_SON"], persons, parents_of, couples, [], {}, {"": "pl_lhota"})
    assert r2 is None and ev2 is not None
    assert ev2["kind"] == "other"
    assert all(p["role"] == "mentioned" for p in ev2["participants"])

    # Generic title with name in record_id -> resolves principal cleanly
    rec_gen = {
        "id": "lhota_umrti_ignaz_novak_1930",
        "kind": "death",
        "title": "Pohřeb 12. 3. 1930",
        "date": {"year": 1930, "iso": "1930-03-12"},
    }
    ev3, r3 = _extract_event_for_record(rec_gen, ["P_F"], persons, parents_of, couples, [], {}, {"": "pl_lhota"})
    assert r3 is None and ev3 is not None
    assert ev3["kind"] == "death"
    assert ev3["participants"] == [{"person_id": "P_F", "role": "principal"}]


def _baptism(date, orig=""):
    persons = {"I1": {"id": "I1", "given_name": "Jan", "surname": "Novák", "sex": "M", "birth_year": date["year"]}}
    record = {"id": f"lhota_krest_jan_novak_{date['year']}", "kind": "baptism", "title": "Křest Jana Nováka",
              "date": date, "transcription": {"orig": orig, "translation": ""}}
    event, reason = _extract_event_for_record(record, ["I1"], persons, {}, set(), [], {}, {"": "pl_lhota"})
    assert reason is None
    return event["date"]


def test_backfill_baptism_takes_the_labelled_baptism_date():
    """Issue #109: a record date "born, baptised" gives the baptism event the second date."""
    date = _baptism({"iso": "1857-02-06", "year": 1857, "month": 2, "day": 6, "precision": "exact",
                     "orig_text": "6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)"})
    assert (date["iso"], date["day"]) == ("1857-02-07", 7)
    assert date["orig_text"] == "6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)"


def test_backfill_baptism_takes_the_second_day_of_a_day_pair():
    date = _baptism({"iso": "1824-07-20", "year": 1824, "month": 7, "day": 20, "precision": "exact",
                     "orig_text": "20. 7. 1824"}, "[1824, str. 3] 20/21. Julii | [č. d.] 42 | Jan [č. 1288/42]")
    assert (date["iso"], date["day"]) == ("1824-07-21", 21)


def test_backfill_baptism_day_pair_can_cross_a_month():
    date = _baptism({"iso": "1850-01-31", "year": 1850, "month": 1, "day": 31, "precision": "exact",
                     "orig_text": "31. 1. 1850"}, "Januarii 31. / 1.")
    assert (date["iso"], date["month"], date["day"]) == ("1850-02-01", 2, 1)


def test_backfill_baptism_keeps_its_date_without_a_pair():
    date = _baptism({"iso": "1834-08-05", "year": 1834, "month": 8, "day": 5, "precision": "exact",
                     "orig_text": "5. 8. 1834"}, "Augusti 5. | dům 12 | Jan [č. 1362/47]")
    assert date["iso"] == "1834-08-05"


@pytest.mark.parametrize("orig", [
    "Februarii 6. | Jan, č. 6/7. | otec Josef",
    "Februarii 6. | dům N. 6/7. | Jan",
    "Februarii 6. | Jan | viz str. 6/7. | Josef",
    "Februarii 6. | Jan | věk otce 30 6/7. | Josef",
    "Februarii 6. | Jan | Oddán 6/7. 1880 s Marií",
])
def test_backfill_baptism_ignores_pairs_that_are_not_birth_and_baptism_days(orig):
    """Review of #109: house numbers, page references, fractions and day/month dates are no day pair."""
    date = _baptism({"iso": "1857-02-06", "year": 1857, "month": 2, "day": 6, "precision": "exact",
                     "orig_text": "6. 2. 1857"}, orig)
    assert date["iso"] == "1857-02-06"


@pytest.mark.parametrize("orig", ["[1857] Februarii 6. / 7.", "[Narození / křest] 6. / 7.", "[Datum] 6. / 7.",
                                  "[6. / 7. února 1857] Jan", "1857 | 6./7. Febr. | N. 24",
                                  "Jänner 6. / 7. | Jan"])
def test_backfill_baptism_reads_pairs_next_to_a_month_or_a_label(orig):
    date = _baptism({"iso": "1857-02-06", "year": 1857, "month": 2, "day": 6, "precision": "exact",
                     "orig_text": "6. 2. 1857"}, orig)
    assert date["iso"] == "1857-02-07"
