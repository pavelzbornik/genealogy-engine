"""Tests for deterministic, reasoner-verified text backfill (engine/core/backfill.py)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.backfill import backfill_records
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, write_json_atomic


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
