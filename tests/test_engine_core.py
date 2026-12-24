"""Unit and integration tests for genealogy-engine (Phase 0 + Phase 1)."""
from __future__ import annotations

import datetime
import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.calendars import (
    gregorian_to_republican,
    parse_date,
    republican_to_gregorian,
)
from engine.core.db import connect_db, default_db_path, fts_search, sync_db
from engine.core.export_gedcom import export_gedcom
from engine.core.ontology import load_ontology
from engine.core.reasoner import run_reasoner
from engine.core.reports import person_report
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.writer import ValidationError, append_search_log, apply_record_bundle
from engine.upstream import filter_watched_files, is_watched_path


# ---- 1. Calendars (Gregorian, CZ/FR/DE/GEDCOM, French Republican) ----

@pytest.mark.parametrize("an,mo,day,expected", [
    (1, 1, 1, datetime.date(1792, 9, 22)),     # Epoch: 1 Vendemiaire An I
    (2, 11, 9, datetime.date(1794, 7, 27)),    # 9 Thermidor An II
    (3, 13, 6, datetime.date(1795, 9, 22)),    # Leap day An III
    (7, 4, 14, datetime.date(1799, 1, 3)),     # 14 Nivose An VII
    (8, 2, 18, datetime.date(1799, 11, 9)),    # 18 Brumaire An VIII
    (14, 4, 10, datetime.date(1805, 12, 31)),  # Last day: 10 Nivose An XIV
])
def test_french_republican_calendar(an, mo, day, expected):
    g = republican_to_gregorian(an, mo, day)
    assert g == expected
    assert gregorian_to_republican(g) == (an, mo, day)


def test_parse_date_multilocale():
    rep = parse_date("14 Nivôse An VII")
    assert rep["iso"] == "1799-01-03"
    assert rep["orig_calendar"] == "republican"
    assert rep["precision"] == "exact"

    cz = parse_date("24. dubna 1861")
    assert cz["iso"] == "1861-04-24"
    assert cz["precision"] == "exact"

    fr = parse_date("14 avril 1789")
    assert fr["iso"] == "1789-04-14"

    ged = parse_date("BEF 6 DEC 1785")
    assert ged["iso"] == "1785-12-06"
    assert ged["precision"] == "before"

    rng = parse_date("BET 1620 AND 1630")
    assert rng["year"] == 1620 and rng["year_end"] == 1630 and rng["precision"] == "range"


# ---- 2. Declarative ontology & introspection ----

def test_ontology_load_and_describe():
    ont = load_ontology(["cz", "fr"])
    assert ont.confidence_better("doc", "prob")
    assert ont.confidence_better("prob", "mh")
    assert ont.rule_severity("cycle_ancestor") == "hard"
    assert ont.rule_severity("baptism_before_birth") == "soft"
    assert ont.rule_severity("search_window_inferred") == "info"

    desc = ont.describe_event("baptism")
    assert "principal" in desc["required_roles"]
    assert desc["roles"]["mother"]["expected_sex"] == "F"
    assert "cz" in desc["enabled_adapters"] and "fr" in desc["enabled_adapters"]


# ---- 3. Helper to create a minimal workspace ----

def _make_workspace(tmp_path, locale="cs", adapters=("cz", "fr")):
    root = str(tmp_path)
    store = CanonicalStore(root)
    store.save_project({
        "schema_version": 1,
        "id": "test",
        "locale": locale,
        "name": "Test Family",
        "root_person_id": "P1",
        "adapters": list(adapters),
        "url_policy": {"ancestor_prefix": "/osoba/", "relative_prefix": "/pribuzny/", "record_prefix": "/zapis/"},
        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100},
    })
    write_json_atomic(store.volumes_path(), {
        "vol_lhota_1": {"archive": "Test Regional Archive", "portal": "digi", "title": "Lhota N 1800-1850", "url": ""},
        "vol_other_9": {"archive": "Test Regional Archive", "portal": "digi", "title": "Písek N 1800-1850", "url": ""},
        "vol_fr_nord": {"archive": "AD Nord", "portal": "iiif", "title": "Lille N An VII", "url": ""},
    })
    write_json_atomic(store.places_path(), {
        "pl_lhota": {
            "name": "Lhota", "country": "CZ", "lat": 49.264, "lon": 14.122,
            "jurisdictions": [{"kind": "parish", "name": "Lhota", "from_year": 1700, "to_year": 1900, "volume_ids": ["vol_lhota_1"]}],
        },
        "pl_brno": {"name": "Brno", "country": "CZ", "lat": 49.195, "lon": 16.608, "jurisdictions": []},
        "pl_lille": {"name": "Lille", "country": "FR", "lat": 50.629, "lon": 3.057, "jurisdictions": []},
    })
    write_json_atomic(store.addresses_path(), {
        "addr_lhota_81": {"place_id": "pl_lhota", "kind": "house_number", "label": "čp. 81", "house_number": "81"},
        "addr_lille_12": {"place_id": "pl_lille", "kind": "street", "label": "12 rue Royale"},
    })
    write_json_atomic(store.exceptions_path(), [])
    return store


# ---- 4. Incremental SQLite + FTS5 + Atomic Writer ----

def test_incremental_sync_and_atomic_writer(tmp_path):
    store = _make_workspace(tmp_path)
    root = store.root
    db_path = os.path.join(root, "pracovni", "engine.sqlite")

    # Seed root person + father + mother
    for p in (
        {"id": "P1", "slug": "jan-novak", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák", "sex": "M"},
        {"id": "P2", "slug": "josef-novak", "given_name": "Josef", "surname": "Novák", "full_name": "Josef Novák", "sex": "M"},
        {"id": "P3", "slug": "anna-nova", "given_name": "Anna", "surname": "Nová", "full_name": "Anna Nová", "sex": "F"},
    ):
        store.upsert_sharded_dict(store.person_shard_path(p["id"]), {p["id"]: p})

    s1 = sync_db(root, db_path=db_path)
    assert s1["changed_files"] > 0
    s2 = sync_db(root, db_path=db_path)
    assert s2["changed_files"] == 0 and s2["deleted_files"] == 0

    # Reject prose-only bundle (no events)
    with pytest.raises(ValidationError) as ei:
        apply_record_bundle(root, {
            "record": {"id": "rec_empty", "volume_id": "vol_lhota_1", "kind": "baptism", "date": "1830-05-01", "summary": "Křest"},
            "events": [],
        }, db_path=db_path)
    assert any(e["code"] == "missing_events" for e in ei.value.errors)

    # Reject bundle mentioning čp. 81 without address_id
    with pytest.raises(ValidationError) as ei2:
        apply_record_bundle(root, {
            "record": {"id": "rec_no_addr", "volume_id": "vol_lhota_1", "kind": "baptism", "date": "1830-05-01",
                       "summary": "Jan ve Lhotě čp. 81"},
            "events": [{
                "id": "ev_no_addr", "kind": "baptism", "date": "1830-05-01", "place_id": "pl_lhota",
                "participants": [{"person_id": "P1", "role": "principal"}],
            }],
        }, db_path=db_path)
    assert any(e["code"] == "missing_address_id" for e in ei2.value.errors)

    # Accept complete valid bundle with French Republican calendar date!
    res = apply_record_bundle(root, {
        "record": {
            "id": "lille_naiss_jean_an7", "volume_id": "vol_fr_nord", "scan": "14", "kind": "birth",
            "date": "14 Nivôse An VII", "title": "Naissance de Jean",
            "summary": "Né le 14 Nivôse An VII à Lille, 12 rue Royale.",
            "transcription": {"orig_lang": "fr", "orig": "14 Nivôse An VII", "translation": "3. 1. 1799 Lille"},
        },
        "events": [{
            "id": "ev_lille_1799", "kind": "birth", "date": "14 Nivôse An VII",
            "place_id": "pl_lille", "address_id": "addr_lille_12",
            "participants": [
                {"person_id": "P1", "role": "principal"},
                {"person_id": "P2", "role": "father"},
                {"person_id": "P3", "role": "mother"},
            ],
        }],
        "relationships": [
            {"id": "rel_p2_p1", "kind": "parent_child", "from_person_id": "P2", "to_person_id": "P1", "role": "father"},
            {"id": "rel_p3_p1", "kind": "parent_child", "from_person_id": "P3", "to_person_id": "P1", "role": "mother"},
        ],
    }, db_path=db_path)
    assert res["record_id"] == "lille_naiss_jean_an7"
    assert "/osoba/jan-novak/" in res["affected_urls"]

    # Append search log & test FTS5 search without diacritics
    append_search_log(root, {"date": "2026-12-02", "volume_id": "vol_fr_nord", "text": "Nalezen Jean v Lille 1799"}, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        pc1 = dict(con.execute("SELECT * FROM person_computed WHERE person_id='P1'").fetchone())
        assert pc1["birth_year"] == 1799 and pc1["birth_date"] == "1799-01-03"
        assert pc1["derived_status"] == "doc" and pc1["primary_kekule"] == 1
        # Mother P3 has NO explicit birth year, but CSP reasoner MUST infer search window [1744..1787]!
        pc3 = dict(con.execute("SELECT * FROM person_computed WHERE person_id='P3'").fetchone())
        assert pc3["birth_year"] is None
        assert pc3["est_birth_min"] == 1744 and pc3["est_birth_max"] == 1787
        assert pc3["primary_kekule"] == 3

        hits = fts_search(con, "Nivose")
        assert any(h["entity_id"] == "lille_naiss_jean_an7" for h in hits)
        hits_log = fts_search(con, "Lille", entity_type="log")
        assert len(hits_log) == 1
    finally:
        con.close()


@pytest.mark.parametrize("already_removed", [False, True])
def test_record_apply_relocates_existing_event_copies(tmp_path, already_removed):
    from engine.__main__ import main
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    person = {"id": "P1", "given_name": "Jan", "surname": "Novák", "sex": "M"}
    store.upsert_sharded_dict(store.person_shard_path("P1"), {"P1": person})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "date": "1830-05-01", "title": "Jan’s birth"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01",
             "place_id": "pl_lhota", "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    destination = store.event_shard_path({"volume_id": "vol_lhota_1"})
    old_shard = store.event_shard_path({"volume_id": "vol_other_9"})
    current = read_json(destination)["ev_birth"]
    store.upsert_sharded_dict(old_shard, {"ev_birth": dict(current, detail="Duplicate copy")})
    sync_db(store.root)

    bundle_path = tmp_path / "bundle.json"
    write_json_atomic(bundle_path, bundle)
    args = ["--root", store.root, "record", "apply", str(bundle_path)]
    assert main(args) == 0
    assert "ev_birth" in read_json(old_shard)

    if already_removed:
        store.delete_from_sharded_dict(old_shard, ["ev_birth"])
    assert main([*args, "--relocate-events"]) == 0
    assert "ev_birth" not in read_json(old_shard)
    assert read_json(destination)["ev_birth"] == current
    with connect_db(default_db_path(store.root), read_only=True) as con:
        row = con.execute("SELECT source_file, detail FROM events WHERE id='ev_birth'").fetchone()
        assert row["source_file"] == "data/events/by-volume/vol_lhota_1.json"
        assert row["detail"] == ""
        assert con.execute("SELECT COUNT(*) FROM event_evidence WHERE event_id='ev_birth'").fetchone()[0] == 1


@pytest.mark.parametrize("destination_kept", [False, True])
def test_record_apply_removes_the_copy_it_moves_out_of_unlinked(tmp_path, destination_kept):
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    store.upsert_sharded_dict(store.person_shard_path("P1"),
                              {"P1": {"id": "P1", "given_name": "Jan", "surname": "Novák", "sex": "M"}})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "date": "1830-05-01", "title": "Jan’s birth"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01", "place_id": "pl_lhota",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    destination = store.event_shard_path({"volume_id": "vol_lhota_1"})
    stored = read_json(destination)["ev_birth"]
    # The event used to live in unlinked/, with an older reading, before a bundle linked it to its record.
    unlinked = store.event_shard_path({"id": "ev_birth"})
    store.upsert_sharded_dict(unlinked, {"ev_birth": dict(stored, participants=[{"person_id": "P1", "role": "mentioned"}])})
    if not destination_kept:
        store.delete_from_sharded_dict(destination, ["ev_birth"])
    sync_db(store.root)
    res = apply_record_bundle(store.root, bundle)

    unlinked_rel = os.path.relpath(unlinked, store.root).replace("\\", "/")
    assert "ev_birth" not in read_json(unlinked, {})
    assert read_json(destination)["ev_birth"] == stored
    assert unlinked_rel in res["written_files"]
    assert res["replaced_events"] == [{"id": "ev_birth", "changed": ["participants"], "file": unlinked_rel}]
    with connect_db(default_db_path(store.root), read_only=True) as con:
        rows = con.execute("SELECT role, source_file FROM event_participants WHERE event_id='ev_birth'").fetchall()
        assert [tuple(r) for r in rows] == [("principal", "data/events/by-volume/vol_lhota_1.json")]
        assert [tuple(r) for r in con.execute("SELECT source_file FROM events WHERE id='ev_birth'")] == [
            ("data/events/by-volume/vol_lhota_1.json",)]


def test_record_apply_relocation_accepts_stored_record_without_extraction_state(tmp_path):
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    store.upsert_sharded_dict(store.person_shard_path("P1"),
                              {"P1": {"id": "P1", "given_name": "Jan", "surname": "Novák", "sex": "M"}})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "date": "1830-05-01", "title": "Jan’s birth"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01", "place_id": "pl_lhota",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    # A record written by hand or by another tool may lack extraction_state; submitting it verbatim is unchanged.
    rec_path = store.record_shard_path("vol_lhota_1")
    stored = read_json(rec_path)["rec_birth"]
    del stored["extraction_state"]
    store.upsert_sharded_dict(rec_path, {"rec_birth": stored})
    old_shard = store.event_shard_path({"volume_id": "vol_other_9"})
    current = read_json(store.event_shard_path({"volume_id": "vol_lhota_1"}))["ev_birth"]
    store.upsert_sharded_dict(old_shard, {"ev_birth": current})
    sync_db(store.root)

    apply_record_bundle(store.root, bundle, relocate_events=True)

    assert "ev_birth" not in read_json(old_shard)


@pytest.mark.parametrize("differing", ["vol_aaa", "vol_zzz"])
def test_record_apply_relocation_reports_every_removed_copy_that_differs(tmp_path, differing):
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    store.upsert_sharded_dict(store.person_shard_path("P1"),
                              {"P1": {"id": "P1", "given_name": "Jan", "surname": "Novák", "sex": "M"}})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "date": "1830-05-01", "title": "Jan’s birth"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01", "place_id": "pl_lhota",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    current = read_json(store.event_shard_path({"volume_id": "vol_lhota_1"}))["ev_birth"]
    # Two copies elsewhere, one identical and one with a different place; which one a single
    # lookup would see depends on file order, so both placements must be reported the same way.
    for vol in ("vol_aaa", "vol_zzz"):
        copy = dict(current, place_id="pl_brno") if vol == differing else dict(current)
        store.upsert_sharded_dict(store.event_shard_path({"volume_id": vol}), {"ev_birth": copy})
    sync_db(store.root)

    res = apply_record_bundle(store.root, bundle, relocate_events=True)

    assert res["replaced_events"] == [
        {"id": "ev_birth", "changed": ["place_id"], "file": f"data/events/by-volume/{differing}.json"}]
    assert any(differing in w and "place_id" in w for w in res["warnings"])


def test_record_apply_relocation_report_skips_files_it_does_not_touch(tmp_path):
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    store.upsert_sharded_dict(store.person_shard_path("P1"),
                              {"P1": {"id": "P1", "given_name": "Jan", "surname": "Novák", "sex": "M"}})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "date": "1830-05-01", "title": "Jan’s birth"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01", "place_id": "pl_lhota",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    current = read_json(store.event_shard_path({"volume_id": "vol_lhota_1"}))["ev_birth"]
    # A folder outside data/events/by-volume and data/events/unlinked is not canonical: relocation leaves it alone.
    write_json_atomic(os.path.join(store.data_dir, "events", "archive", "old.json"),
                      {"ev_birth": dict(current, place_id="pl_brno")})

    res = apply_record_bundle(store.root, bundle, relocate_events=True)

    assert res["replaced_events"] == []


@pytest.mark.parametrize("incomplete",["evidence", "participants", "record", "mixed", "kind", "citation", "duplicate"])
def test_record_apply_relocation_refuses_incomplete_bundle(tmp_path, incomplete):
    from engine.core.storage import read_json

    store = _make_workspace(tmp_path)
    for pid in ("P1", "P2"):
        person = {"id": pid, "given_name": pid, "surname": "Novák", "sex": "M"}
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: person})
    record = {"id": "rec_birth", "volume_id": "vol_lhota_1", "kind": "birth",
              "title": "Jan’s birth", "date": "1830-05-01"}
    event = {"id": "ev_birth", "kind": "birth", "date": "1830-05-01", "place_id": "pl_lhota",
             "participants": [{"person_id": "P1", "role": "principal"}]}
    bundle = {"record": record, "events": [event]}
    apply_record_bundle(store.root, bundle)
    destination = store.event_shard_path({"volume_id": "vol_lhota_1"})
    old_shard = store.event_shard_path({"volume_id": "vol_other_9"})
    old_event = read_json(destination)["ev_birth"]
    if incomplete == "evidence":
        old_event["evidence"].append({"record_id": "rec_other", "confidence": "doc"})
    elif incomplete == "participants":
        old_event["participants"].append({"person_id": "P2", "role": "father"})
    elif incomplete == "record":
        bundle["record"] = dict(record, title="Incomplete")
    elif incomplete == "mixed":
        bundle["relationships"] = [{"id": "rel_1"}]
    elif incomplete == "kind":
        old_event["kind"] = "baptism"
    elif incomplete == "citation":
        event["evidence"] = [{"record_id": None, "confidence": "mh"}]
    elif incomplete == "duplicate":
        bundle["events"] = [event, dict(event)]
    store.upsert_sharded_dict(old_shard, {"ev_birth": old_event})

    with pytest.raises(ValidationError, match="Relocation"):
        apply_record_bundle(store.root, bundle, relocate_events=True)
    assert read_json(old_shard)["ev_birth"] == old_event
    assert read_json(store.record_shard_path("vol_lhota_1"))["rec_birth"]["title"] == "Jan’s birth"


# ---- 5. Ontology Reasoner: all 3 layers + hard/soft/confirmed exceptions ----

def test_reasoner_csp_missing_date_impossibility_undated_mother(tmp_path):
    """Undated mother: she has NO birth date, child born 1678, mother dies 1790 -> impossible (age >= 124)."""
    store = _make_workspace(tmp_path)
    root = store.root
    db_path = os.path.join(root, "pracovni", "engine.sqlite")

    for p in (
        {"id": "MOTHER", "full_name": "Mother", "sex": "F"},
        {"id": "CHILD", "full_name": "Child", "sex": "F"},
    ):
        store.upsert_sharded_dict(store.person_shard_path(p["id"]), {p["id"]: p})

    store.upsert_sharded_dict(store.relationship_shard_path("r1"), {
        "r1": {"id": "r1", "kind": "parent_child", "from_person_id": "MOTHER", "to_person_id": "CHILD", "role": "mother",
               "status": "accepted", "evidence": [{"confidence": "doc"}]}
    })
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        "e_child_b": {"id": "e_child_b", "kind": "birth", "status": "accepted", "date": parse_date("1678"),
                      "participants": [{"person_id": "CHILD", "role": "principal"}], "evidence": [{"confidence": "doc"}]},
        "e_mother_d": {"id": "e_mother_d", "kind": "death", "status": "accepted", "date": parse_date("1790"),
                       "participants": [{"person_id": "MOTHER", "role": "principal"}], "evidence": [{"confidence": "doc"}]},
    })
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        res = run_reasoner(con, write_results=True)
        # Child born 1678 -> Eva born <= 1666; Eva died 1790 -> Eva born >= 1790 - 115 = 1675 -> UNSAT [1675..1666]!
        unsat = [f for f in res["hard"] if f["rule_id"] == "lifespan_interval_unsat" and "MOTHER" in f["entity_ids"]]
        assert len(unsat) == 1
        assert len(unsat[0]["explanation_chain"]) == 2
    finally:
        con.close()


def test_reasoner_soft_exception_and_layers_2_3(tmp_path):
    """Test role/sex mismatch, geographic jump, jurisdiction mismatch, and confirmed exception suppression."""
    store = _make_workspace(tmp_path)
    root = store.root
    db_path = os.path.join(root, "pracovni", "engine.sqlite")

    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Jan", "sex": "M"}
    })
    store.upsert_sharded_dict(store.record_shard_path("vol_other_9"), {
        "r_wrong_parish": {"id": "r_wrong_parish", "volume_id": "vol_other_9", "kind": "baptism", "title": "Písek"}
    })
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        "e_b": {"id": "e_b", "kind": "birth", "status": "accepted", "date": parse_date("1830-05-10"),
                "place_id": "pl_lhota", "participants": [{"person_id": "P1", "role": "principal"}],
                "evidence": [{"record_id": "r_wrong_parish", "confidence": "doc"}]},
        "e_bp": {"id": "e_bp", "kind": "baptism", "status": "accepted", "date": parse_date("1830-05-09"),
                 "place_id": "pl_lhota", "participants": [{"person_id": "P1", "role": "principal"}],
                 "evidence": [{"record_id": "r_wrong_parish", "confidence": "doc"}]},
        "e_jump": {"id": "e_jump", "kind": "residence", "status": "accepted", "date": parse_date("1830-05-15"),
                   "place_id": "pl_brno", "participants": [{"person_id": "P1", "role": "principal"}],
                   "evidence": [{"confidence": "doc"}]},
    })
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        r1 = run_reasoner(con, write_results=False)
        soft_rules = {f["rule_id"] for f in r1["soft"]}
        assert "baptism_before_birth" in soft_rules
        assert "geographic_jump" in soft_rules
        assert "jurisdiction_mismatch" in soft_rules
    finally:
        con.close()

    # Add confirmed exception for baptism_before_birth -> should move to suppressed_soft!
    write_json_atomic(store.exceptions_path(), [{
        "id": "exc_1",
        "rule_id": "baptism_before_birth",
        "entity_ids": ["P1", "e_b", "e_bp"],
        "record_id": "r_wrong_parish",
        "reason": "Scribe reversed day digits on scan",
    }])
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        r2 = run_reasoner(con, write_results=False)
        assert not any(f["rule_id"] == "baptism_before_birth" for f in r2["soft"])
        assert any(f["rule_id"] == "baptism_before_birth" and f["exception_id"] == "exc_1" for f in r2["suppressed_soft"])
    finally:
        con.close()


def test_parse_date_gedcom_to_from_are_bounds():
    """GEDCOM "TO 1720" is an upper bound and "FROM 1720" a lower bound, not an exact year."""
    to = parse_date("TO 1720")
    assert to["year"] == 1720 and to["precision"] == "before"
    fr = parse_date("FROM 1720")
    assert fr["year"] == 1720 and fr["precision"] == "after"


def _seed_events(store, events):
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        eid: {"id": eid, "kind": kind, "status": "accepted", "date": parse_date(date),
              "participants": [{"person_id": pid, "role": role}], "evidence": [{"confidence": "doc"}]}
        for eid, (kind, date, pid, role) in events.items()
    })


def test_sync_keeps_inferred_birth_windows(tmp_path):
    store = _make_workspace(tmp_path)
    db_path = str(tmp_path / "engine.sqlite")
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Test Person", "sex": "M"},
    })
    _seed_events(store, {"e_death": ("death", "1800", "P1", "principal")})

    def window():
        con = connect_db(db_path)
        try:
            row = con.execute(
                "SELECT est_birth_min, est_birth_max FROM person_computed WHERE person_id='P1'").fetchone()
            return tuple(row)
        finally:
            con.close()

    sync_db(store.root, db_path=db_path)
    assert window() == (1685, 1800)

    # A later sync that rebuilds person_computed must not drop the window again
    store.upsert_sharded_dict(store.person_shard_path("P2"), {
        "P2": {"id": "P2", "full_name": "Other Person", "sex": "F"},
    })
    assert sync_db(store.root, db_path=db_path)["changed_files"] > 0
    assert window() == (1685, 1800)

    # A full rebuild starts from an empty database and gets the window and findings back too
    _seed_events(store, {"e_birth2": ("birth", "1900", "P2", "principal"),
                         "e_death2": ("death", "1850", "P2", "principal")})
    sync_db(store.root, db_path=db_path, force=True)
    assert window() == (1685, 1800)
    con = connect_db(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM reasoner_findings").fetchone()[0] > 0
    finally:
        con.close()


def test_sync_retries_when_the_reasoner_fails(tmp_path, monkeypatch):
    import engine.core.reasoner as reasoner_mod

    store = _make_workspace(tmp_path)
    db_path = str(tmp_path / "engine.sqlite")
    sync_db(store.root, db_path=db_path)
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Test Person", "sex": "M"},
    })
    _seed_events(store, {"e_death": ("death", "1800", "P1", "principal")})

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    with monkeypatch.context() as m:
        m.setattr(reasoner_mod, "run_reasoner", broken)
        with pytest.raises(sqlite3.OperationalError):
            sync_db(store.root, db_path=db_path)

    # The failed sync left nothing recorded, so the next one loads the files and infers the window
    assert sync_db(store.root, db_path=db_path)["changed_files"] > 0
    con = connect_db(db_path)
    try:
        row = con.execute(
            "SELECT est_birth_min, est_birth_max FROM person_computed WHERE person_id='P1'").fetchone()
        assert tuple(row) == (1685, 1800)
    finally:
        con.close()


@pytest.mark.parametrize("kind", ["birth", "baptism", "death", "burial"])
def test_disputed_vital_event_is_not_projected_into_person_summary(tmp_path, kind):
    store = _make_workspace(tmp_path)
    db_path = str(tmp_path / "engine.sqlite")
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Test Person", "sex": "M"},
    })
    bucket = "birth" if kind in ("birth", "baptism") else "death"
    events_path = os.path.join(store.data_dir, "events", "unlinked", "0.json")
    event = {
        "id": "e_vital", "kind": kind, "status": "accepted",
        "date": parse_date("1753"), "place_id": "pl_lille",
        "participants": [{"person_id": "P1", "role": "principal"}],
    }
    store.upsert_sharded_dict(events_path, {"e_vital": event})
    sync_db(store.root, db_path=db_path)

    def summary():
        con = connect_db(db_path)
        try:
            return dict(con.execute("SELECT * FROM person_computed WHERE person_id='P1'").fetchone())
        finally:
            con.close()

    assert summary()[f"{bucket}_year"] == 1753

    store.upsert_sharded_dict(events_path, {"e_vital": dict(event, status="disputed")})
    assert not sync_db(store.root, db_path=db_path)["full_rebuild"]
    disputed = summary()
    assert disputed["has_conflict"] == 1
    assert disputed[f"{bucket}_year"] is None
    assert disputed[f"{bucket}_date"] is None
    assert disputed[f"{bucket}_place_id"] is None
    con = connect_db(db_path)
    try:
        detail = con.execute("SELECT status, year FROM events WHERE id='e_vital'").fetchone()
        assert tuple(detail) == ("disputed", 1753)
    finally:
        con.close()

    if kind == bucket:
        rite = "baptism" if kind == "birth" else "burial"
        store.upsert_sharded_dict(events_path, {
            "e_rite": dict(event, id="e_rite", kind=rite, date=parse_date("1800")),
        })
        sync_db(store.root, db_path=db_path)
        fallback = summary()
        assert fallback["has_conflict"] == 1
        assert fallback[f"{bucket}_year"] == 1800
        assert fallback[f"{bucket}_date"] is None
        assert fallback[f"{bucket}_place_id"] is None


def test_disputed_death_does_not_override_living_status(tmp_path):
    store = _make_workspace(tmp_path)
    db_path = str(tmp_path / "engine.sqlite")
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Test Person", "sex": "M"},
    })
    birth_year = datetime.date.today().year - 20
    _seed_events(store, {"e_birth": ("birth", str(birth_year), "P1", "principal")})
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        "e_death": {"id": "e_death", "kind": "death", "status": "disputed",
                    "participants": [{"person_id": "P1", "role": "principal"}]},
    })
    sync_db(store.root, db_path=db_path)
    con = connect_db(db_path)
    try:
        row = con.execute("SELECT birth_year, is_living FROM person_computed WHERE person_id='P1'").fetchone()
        assert tuple(row) == (birth_year, 1)
    finally:
        con.close()


def test_disputed_recent_birth_keeps_living_privacy(tmp_path):
    store = _make_workspace(tmp_path)
    db_path = str(tmp_path / "engine.sqlite")
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "Test Person", "sex": "M"},
    })
    birth_year = datetime.date.today().year - 20
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        "e_birth": {"id": "e_birth", "kind": "birth", "status": "disputed",
                    "date": parse_date(str(birth_year)),
                    "participants": [{"person_id": "P1", "role": "principal"}]},
    })
    sync_db(store.root, db_path=db_path)
    con = connect_db(db_path)
    try:
        row = con.execute("SELECT birth_year, is_living FROM person_computed WHERE person_id='P1'").fetchone()
        assert tuple(row) == (None, 1)
    finally:
        con.close()


def test_vital_projection_keeps_rites_separate_after_sync(tmp_path):
    store = _make_workspace(tmp_path)
    for pid in ("P1", "P2", "P3", "P4"):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {"id": pid, "full_name": pid}})
    events = {
        "imported_birth": ("birth", "1642", "P1", None, "accepted", "mh"),
        "parish_baptism": ("baptism", "1643-01-01", "P1", "pl_lille", "accepted", "doc"),
        "parish_burial": ("burial", "1694-03-20", "P2", "pl_brno", "accepted", "doc"),
        "old_death": ("death", "1694-03-18", "P2", "pl_lhota", "superseded", "doc"),
        "disputed_burial": ("burial", "1695-01-01", "P2", None, "disputed", "doc"),
        "recent_baptism": ("baptism", "2000-01-01", "P3", "pl_lille", "accepted", "doc"),
        "imported_death": ("death", "1995", "P4", None, "accepted", "mh"),
        "recent_burial": ("burial", "2000-01-01", "P4", "pl_brno", "accepted", "doc"),
    }
    store.upsert_sharded_dict(os.path.join(store.data_dir, "events", "unlinked", "0.json"), {
        eid: {"id": eid, "kind": kind, "status": status, "date": parse_date(date), "place_id": place,
              "participants": [{"person_id": pid, "role": "principal"}], "evidence": [{"confidence": conf}]}
        for eid, (kind, date, pid, place, status, conf) in events.items()
    })
    db_path = sync_db(store.root)["db_path"]
    with connect_db(db_path) as con:
        # Simulate an unchanged canonical workspace with yesterday's materialized projection.
        con.execute("UPDATE _meta SET value='1.3.0' WHERE key='schema_version'")
        con.execute("UPDATE person_computed SET birth_date='1643-01-01', birth_place_id='pl_lille' WHERE person_id='P1'")
    con.close()
    assert sync_db(store.root)["full_rebuild"]
    assert sync_db(store.root)["changed_files"] == 0
    con = connect_db(db_path, read_only=True)
    try:
        birth, = person_report(con, "P1")
        assert (birth["birth_year"], birth["birth_date"], birth["birth_place_id"]) == (1642, "1642", None)
        assert {e["kind"]: (e["date_iso"], e["place_id"]) for e in birth["events"]} == {
            "birth": ("1642", None), "baptism": ("1643-01-01", "pl_lille"),
        }
        death, = person_report(con, "P2")
        assert (death["death_year"], death["death_date"], death["death_place_id"]) == (1694, None, None)
        assert death["has_conflict"] and not death["is_living"]
        assert [(e["kind"], e["date_iso"]) for e in death["events"]] == [("burial", "1694-03-20")]
        assert person_report(con, "P3")[0]["is_living"]

        ged = export_gedcom(con, only_main_component=False, privacy="web", today_year=2026)
        assert "1 BIRT\n2 DATE 1642\n" in ged
        assert "1 CHR\n2 DATE 1 JAN 1643\n2 PLAC Lille\n" in ged
        assert "1 BURI\n2 DATE 20 MAR 1694\n2 PLAC Brno\n" in ged
        assert "1 DEAT" not in ged.split("0 @IP2@ INDI\n")[1].split("\n0 ", 1)[0]
        assert "1695" not in ged
        assert "0 @I1@ INDI\n1 NAME Žijící osoba\n" in ged
        assert "IP3" not in ged
        assert "2000" not in ged.split("0 @I1@ INDI\n")[1].split("\n0 ", 1)[0]
        assert "1 DEAT\n2 DATE 1995\n" in ged
        private_ged = export_gedcom(con, only_main_component=False, privacy="private", today_year=2026)
        assert "0 @I1@ INDI\n1 NAME Žijící osoba\n" in private_ged
        assert "0 @I2@ INDI\n1 NAME Chráněná osoba\n" in private_ged
        assert "IP3" not in private_ged and "IP4" not in private_ged
    finally:
        con.close()


def test_reasoner_prefers_exact_birth_over_bound_and_ignores_approx(tmp_path):
    """A "před 1740" birth bound next to an exact 1721 birth must not make a father 5 years old;
    an "asi 1773" birth must not make a 1772 fact happen before birth."""
    store = _make_workspace(tmp_path)
    root = store.root
    db_path = os.path.join(root, "pracovni", "engine.sqlite")
    for p in (
        {"id": "FATHER", "full_name": "Father", "sex": "M"},
        {"id": "SON", "full_name": "Son", "sex": "M"},
        {"id": "LODGER", "full_name": "Lodger", "sex": "M"},
    ):
        store.upsert_sharded_dict(store.person_shard_path(p["id"]), {p["id"]: p})
    store.upsert_sharded_dict(store.relationship_shard_path("r1"), {
        "r1": {"id": "r1", "kind": "parent_child", "from_person_id": "FATHER", "to_person_id": "SON",
               "role": "father", "status": "accepted", "evidence": [{"confidence": "doc"}]}
    })
    _seed_events(store, {
        "e_j_bound": ("birth", "před 1740", "FATHER", "principal"),
        "e_j_exact": ("birth", "16. 4. 1721", "FATHER", "principal"),
        "e_m_bapt": ("baptism", "10. 1. 1745", "SON", "principal"),
        "e_a_birth": ("birth", "asi 1773", "LODGER", "principal"),
        "e_a_res": ("residence", "16. 4. 1772", "LODGER", "principal"),
    })
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        pc = con.execute("SELECT birth_year FROM person_computed WHERE person_id='FATHER'").fetchone()
        assert pc["birth_year"] == 1721
        res = run_reasoner(con, write_results=False)
        assert [f for f in res["hard"] if "FATHER" in f["entity_ids"]] == []
        assert [f for f in res["hard"] if "LODGER" in f["entity_ids"]] == []
    finally:
        con.close()


def test_reasoner_vague_burial_still_bounds_later_activity(tmp_path):
    """Ignoring vague dates in the exact checks must not hide a real contradiction: buried before 1700,
    yet living in 1750."""
    store = _make_workspace(tmp_path)
    root = store.root
    db_path = os.path.join(root, "pracovni", "engine.sqlite")
    store.upsert_sharded_dict(store.person_shard_path("P"), {"P": {"id": "P", "full_name": "P", "sex": "M"}})
    _seed_events(store, {
        "e_bur": ("burial", "před 1700", "P", "principal"),
        "e_res": ("residence", "16. 4. 1750", "P", "principal"),
    })
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        res = run_reasoner(con, write_results=False)
        assert [f for f in res["hard"] if "P" in f["entity_ids"]]
    finally:
        con.close()


@pytest.mark.parametrize("conflicting_burial", [False, True])
def test_reasoner_uses_burial_as_upper_bound_for_dated_birth(tmp_path, conflicting_burial):
    store = _make_workspace(tmp_path)
    for pid in ("P1", "MOM", "DAD", "SIB"):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {"id": pid, "full_name": pid}})
    for child in ("P1", "SIB"):
        for parent, role in (("MOM", "mother"), ("DAD", "father")):
            rid = f"{child}_{parent}"
            store.upsert_sharded_dict(store.relationship_shard_path(rid), {
                rid: {"kind": "parent_child", "from_person_id": parent, "to_person_id": child, "role": role},
            })
    _seed_events(store, {
        "p1_birth": ("birth", "1700-12-01", "P1", "principal"),
        "p1_burial": ("burial", "1700-11-01", "P1", "principal"),
        "sib_baptism": ("baptism", "1700-12-01", "SIB", "principal"),
        "mom_burial": ("burial", "1700-06-01", "MOM", "principal"),
        "dad_burial": ("burial", "1699-01-02", "DAD", "principal"),
    })
    if conflicting_burial:
        _seed_events(store, {"p1_other_burial": ("burial", "1700-12-02", "P1", "principal")})
    con = connect_db(sync_db(store.root)["db_path"], read_only=True)
    try:
        findings = run_reasoner(con, write_results=False)["hard"]
        rules = {f["rule_id"] for f in findings if "P1" in f["entity_ids"]}
        assert rules >= {"child_after_mother_death", "child_after_father_death"}
        assert ("death_before_birth" in rules) == (not conflicting_burial)
        assert not any(f["rule_id"].startswith("child_after_") and "SIB" in f["entity_ids"] for f in findings)
    finally:
        con.close()


@pytest.mark.parametrize("text,role", [
    ("v úmrtním zápisu manželky 1945 „Wegeinräumer“ (cestář) ve Lhotě", "mentioned"),
    ("mistr zednický, Krásná Hora čp. 12 podle křtu vnučky 1866", "mentioned"),
    ("chalupník „z Tišic“ podle křtu vnuka 1834", "mentioned"),
    ("1850 bydlel ve Lhotě čp. 44", "principal"),
    ("30 let při sňatku 1860", "principal"),
    ("svědek při sňatku 1850", "principal"),
])
def test_migrated_bio_fact_from_another_record_is_a_mention(text, role):
    """A fact read from a relative's later record (wife's burial, grandchild's baptism) does not prove the
    person was alive then; the record often names the dead with their former trade."""
    from engine.migrate_v1 import _bio_fact_role
    assert _bio_fact_role(text) == role


# ---- 6. Upstream watcher & Phase 0 archive tools ----

def test_upstream_watcher_filtering():
    assert is_watched_path("skills/rodokmen/reference/portaly.md")
    assert is_watched_path("skills/rodokmen/tools/folio.py")
    assert is_watched_path("skills/rodokmen/tools/brand_new_archive.py")
    assert is_watched_path("skills/rodokmen/SKILL.md")
    assert is_watched_path("CHANGELOG.md")
    assert not is_watched_path("skills/rodokmen/template/web/src/pages/index.astro")
    assert not is_watched_path("skills/rodokmen/tools/export_web.py")

    filtered = filter_watched_files([
        {"filename": "skills/rodokmen/reference/portaly.md", "status": "modified", "additions": 10, "deletions": 2},
        {"filename": "skills/rodokmen/SKILL.md", "status": "modified", "additions": 4, "deletions": 1},
        {"filename": "skills/rodokmen/template/web/package.json", "status": "modified", "additions": 1, "deletions": 1},
    ])
    assert len(filtered) == 2
    assert filtered[0]["filename"].endswith("portaly.md") and filtered[0]["category"] == "reference"
    assert filtered[1]["filename"].endswith("SKILL.md") and filtered[1]["category"] == "process"
