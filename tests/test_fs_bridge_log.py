"""Logging a FamilySearch result saves the IDs of newly created persons on the local persons."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from engine.core import fs_bridge
from engine.core.db import sync_db
from engine.core.storage import CanonicalStore, read_json
from test_engine_core import _make_workspace


def _seed(tmp_path):
    store = _make_workspace(tmp_path)
    for p in (
        {"id": "P1", "slug": "jan", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák", "sex": "M",
         "living_override": False, "external_ids": {"familysearch": "AAAA-111"}},
        {"id": "P2", "slug": "anna", "given_name": "Anna", "surname": "Nová", "full_name": "Anna Nová", "sex": "F",
         "living_override": False},
        {"id": "P3", "slug": "karel", "given_name": "Karel", "surname": "Novák", "full_name": "Karel Novák", "sex": "M",
         "living_override": False},
        {"id": "P4", "slug": "eva", "given_name": "Eva", "surname": "Nová", "full_name": "Eva Nová", "sex": "F",
         "living_override": False},
    ):
        store.upsert_sharded_dict(store.person_shard_path(p["id"]), {p["id"]: p})
    db = os.path.join(store.root, "pracovni", "engine.sqlite")
    sync_db(store.root, db_path=db)
    return store, db


def _fs(store, pid):
    return (read_json(store.person_shard_path(pid))[pid].get("external_ids") or {}).get("familysearch")


def test_log_saves_new_person_ids_on_local_persons(tmp_path):
    store, db = _seed(tmp_path)
    plan = {"id": "p1", "items": [
        {"id": "child", "kind": "new-person", "role": "child", "local": "P2", "pid": "AAAA-111",
         "image": "https://example.com/1"},
        {"id": "parents", "kind": "new-person", "role": "parent", "local": "P3", "pid": "AAAA-111",
         "partner_new": {"local": "P4", "given": "Eva"}, "image": "https://example.com/2"},
        {"id": "fact", "kind": "fact", "pid": "AAAA-111", "image": "https://example.com/3"},
    ]}
    result = {"schema": "rodokmen.fs-result.v1", "plan_id": "p1", "items": [
        {"id": "child", "status": "applied", "new_pid": "BBBB-222"},
        {"id": "parents", "status": "unlinked", "new_pid": "CCCC-333", "partner_pid": "DDDD-444"},
        {"id": "fact", "status": "applied"},
    ]}
    fs_bridge.log_fs_result_to_engine(store.root, result, plan, tmp_path / "ledger.json", db)
    assert [_fs(store, p) for p in ("P1", "P2", "P3", "P4")] == ["AAAA-111", "BBBB-222", "CCCC-333", "DDDD-444"]
    assert read_json(str(tmp_path / "ledger.json"))["child"]["new_pid"] == "BBBB-222"


def test_log_saves_new_family_ids_by_local_key(tmp_path):
    store, db = _seed(tmp_path)
    plan = {"id": "p2", "items": [{"id": "fam", "kind": "new-family", "image": "https://example.com/1",
                                   "father": {"local": "P3"}, "children": [{"local": "P2"}]}]}
    result = {"schema": "rodokmen.fs-result.v1", "plan_id": "p2", "items": [
        {"id": "fam", "status": "applied", "new_pids": {"P3": "CCCC-333", "P2": "BBBB-222"}}]}
    fs_bridge.log_fs_result_to_engine(store.root, result, plan, tmp_path / "ledger.json", db)
    assert _fs(store, "P2") == "BBBB-222" and _fs(store, "P3") == "CCCC-333"
