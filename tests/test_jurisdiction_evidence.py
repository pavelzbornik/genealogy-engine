from contextlib import closing

import pytest

from test_engine_core import _make_workspace
from engine.core.calendars import parse_date
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import upsert_registry
from engine.core.reasoner import run_reasoner


@pytest.mark.parametrize("kind,paired,later", [
    ("birth", "baptism", "marriage"),
    ("death", "burial", "marriage"),
    ("marriage", "banns", "death"),
])
def test_jurisdiction_checks_each_direct_citation(tmp_path, kind, paired, later):
    store = _make_workspace(tmp_path)
    records = {
        act: {"id": act, "volume_id": "vol_other_9", "kind": act,
              "date": parse_date("1741" if act == later else "1716")}
        for act in (kind, paired, later, "other")
    }
    store.upsert_sharded_dict(store.record_shard_path("vol_other_9"), records)
    store.upsert_sharded_dict(str(tmp_path / "data/events/unlinked/0.json"), {
        "event": {"id": "event", "kind": kind, "status": "accepted",
                  "date": parse_date("ABT 1716"), "place_id": "pl_lhota",
                  "evidence": [{"record_id": rid, "confidence": "doc"} for rid in records]},
    })
    sync_db(store.root)
    with closing(connect_db(default_db_path(store.root))) as con:
        findings = run_reasoner(con, write_results=False)["soft"]
    assert {rid for f in findings if f["rule_id"] == "jurisdiction_mismatch"
            for rid in f["entity_ids"] if rid in records} == {kind, paired, "other"}


def _births(tmp_path, parent=False):
    store = _make_workspace(tmp_path)
    store.upsert_sharded_dict(store.record_shard_path("vol_other_9"), {
        "act": {"id": "act", "volume_id": "vol_other_9", "kind": "baptism", "date": parse_date("1820")}})
    parts = [{"person_id": "child", "role": "principal"}]
    if parent:
        parts.append({"person_id": "adult", "role": "father", "age_text": "30"})
    for pid in ("adult", "child"):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {"id": pid, "full_name": pid, "sex": "M"}})
    store.upsert_sharded_dict(str(tmp_path / "data/events/unlinked/0.json"), {
        pid: {"id": pid, "kind": "birth", "date": parse_date(year), "place_id": "pl_lhota",
              "participants": participants, "evidence": [{"record_id": "act"}]}
        for pid, year, participants in (("adult", "1790", [{"person_id": "adult", "role": "principal"}]),
                                        ("child", "1820", parts))})
    sync_db(store.root)
    return store


def _stored_mismatches(store):
    with closing(connect_db(default_db_path(store.root))) as con:
        return {row[0] for row in con.execute(
            "SELECT e.id FROM reasoner_findings f, json_each(f.entity_ids_json) i JOIN events e ON e.id=i.value "
            "WHERE f.rule_id='jurisdiction_mismatch'")}


def test_childs_baptism_is_indirect_evidence_for_parents_birth(tmp_path):
    assert _stored_mismatches(_births(tmp_path, parent=True)) == {"child"}


def test_volume_kind_refreshes_stored_findings_even_when_privacy_is_unchanged(tmp_path):
    store = _births(tmp_path)
    assert _stored_mismatches(store) == {"adult", "child"}
    upsert_registry(store.root, "volumes", "vol_other_9", {"kind": "cadastre"})
    assert not _stored_mismatches(store)
    upsert_registry(store.root, "volumes", "vol_other_9", {"kind": "parish_register"})
    assert _stored_mismatches(store) == {"adult", "child"}
