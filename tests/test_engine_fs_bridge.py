"""The FamilySearch bridge works on canonical data and leaves living people out."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from engine.core import fs_bridge
from engine.core.calendars import parse_date
from engine.core.db import connect_db, sync_db
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import append_search_log
from test_engine_bridges import _seed_family


def test_engine_local_view_excludes_living_people(tmp_path):
    root, db = _seed_family(tmp_path)
    local = fs_bridge.load_local_from_engine(root, db)
    assert set(local) == {"I2", "I3", "I4"}
    assert all(p["living"] is False for p in local.values())
    assert "I1" not in repr(local) and "LIV-111" not in repr(local)


def test_mapping_refuses_living(tmp_path):
    root, db = _seed_family(tmp_path)
    with pytest.raises(ValueError):
        fs_bridge.write_mappings_to_engine(root, [{"local": "I1", "fs": "ABCD-123"}], db)


def test_local_view_refreshes_living_status_before_export(tmp_path):
    root, db = _seed_family(tmp_path)
    store = CanonicalStore(root)
    path = store.person_shard_path("I3")
    people = read_json(path)
    people["I3"]["living_override"] = True
    write_json_atomic(path, people)
    assert "I3" not in fs_bridge.load_local_from_engine(root, db)
    with pytest.raises(ValueError):
        fs_bridge.write_mappings_to_engine(root, [{"local": "I3", "fs": "ABCD-123"}], db)


def test_mapping_persists_in_canonical_person_and_database(tmp_path):
    root, db = _seed_family(tmp_path)
    fs_bridge.write_mappings_to_engine(root, [{"local": "I3", "fs": "ABCD-123"}], db)
    person = read_json(CanonicalStore(root).person_shard_path("I3"))["I3"]
    assert person["external_ids"]["familysearch"] == "ABCD-123"
    assert fs_bridge.load_local_from_engine(root, db)["I3"]["fs"] == "ABCD-123"


def test_history_and_relatives_use_engine_tables(tmp_path):
    root, db = _seed_family(tmp_path)
    # Old workspace logs are Czech ("hled…", "nena…"); engine_profile_history still recognises them.
    append_search_log(root, {"id": "find", "text": "FamilySearch hledání bez shody",
                             "persons": [{"id": "I3", "role": "searched", "how": "id"}],
                             "outcome": "not_found"}, db_path=db)
    local = fs_bridge.load_local_from_engine(root, db)
    con = connect_db(db, read_only=True)
    try:
        assert fs_bridge.engine_search_relatives(con, local)["I3"] == ["partner s ID"]
        notes, _ = fs_bridge.engine_profile_history(con, local)
        assert notes["I3"][0]["possible"] is False
    finally:
        con.close()


@pytest.mark.parametrize("text", ["FamilySearch search, no match", "FS: searched by name",
                                  "FamilySearch: not found", "FamilySearch: no match for the parents",
                                  "FamilySearch: no results", "FS: nothing found"])
def test_profile_history_recognises_english_search_logs(tmp_path, text):
    root, db = _seed_family(tmp_path)
    append_search_log(root, {"id": "find", "text": text,
                             "persons": [{"id": "I3", "role": "searched", "how": "name"}],
                             "outcome": "not_found"}, db_path=db)
    local = fs_bridge.load_local_from_engine(root, db)
    con = connect_db(db, read_only=True)
    try:
        notes, _ = fs_bridge.engine_profile_history(con, local)
    finally:
        con.close()
    assert notes["I3"] == [{"line": "find", "date": notes["I3"][0]["date"], "possible": True}]


def test_profile_history_ignores_familysearch_logs_that_are_not_searches(tmp_path):
    root, db = _seed_family(tmp_path)
    append_search_log(root, {"id": "linked", "text": "FamilySearch profile linked to the parents",
                             "persons": [{"id": "I3", "role": "searched", "how": "name"}],
                             "outcome": "found"}, db_path=db)
    local = fs_bridge.load_local_from_engine(root, db)
    con = connect_db(db, read_only=True)
    try:
        notes, _ = fs_bridge.engine_profile_history(con, local)
    finally:
        con.close()
    assert "I3" not in notes


def test_log_result_is_idempotent(tmp_path):
    root, db = _seed_family(tmp_path)
    plan = {"id": "p1", "items": [{"id": "i1", "kind": "fact", "pid": "ABCD-123",
                                   "image": "https://example.com/image", "reason": "source"}]}
    result = {"schema": "rodokmen.fs-result.v1", "plan_id": "p1",
              "items": [{"id": "i1", "status": "applied"}]}
    ledger = tmp_path / "ledger.json"
    fs_bridge.log_fs_result_to_engine(root, result, plan, ledger, db)
    fs_bridge.log_fs_result_to_engine(root, result, plan, ledger, db)
    assert read_json(str(ledger))["i1"]["status"] == "applied"
    con = connect_db(db, read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM search_log").fetchone()[0] == 1
    finally:
        con.close()


def test_documented_event_supplies_source_and_transcription(tmp_path):
    root, db = _seed_family(tmp_path)
    store = CanonicalStore(root)
    records = read_json(store.record_shard_path("v1"))
    records["rec_bapt_jan"].update(url="https://example.org/scan/42",
                                   transcription={"orig": "Jan", "translation": "Jan, translated"})
    write_json_atomic(store.record_shard_path("v1"), records)
    sync_db(root, db_path=db)
    person = fs_bridge.load_local_from_engine(root, db)["I2"]
    assert person["facts"][0]["type"] == "Christening"
    assert person["facts"][0]["date"] == "+1955-09-07"
    assert person["sources"][0]["transcription"] == "Jan"
    assert person["sources"][0]["translation"] == "Jan, translated"
    assert person["sources"][0]["scan"] == "42"


def test_evidence_queue_lists_documented_birth_and_skips_living(tmp_path):
    root, db = _seed_family(tmp_path)
    store = CanonicalStore(root)
    records = read_json(store.record_shard_path("v1"))
    records["rec_bapt_jan"].update(
        url="https://example.org/scan/42",
        kind="birth",
        date={"iso": "1958-04-02", "year": 1958, "orig_text": "2. 4. 1958"},
        transcription={"orig": "[Name] Marie\n[Birth] 2. 4. 1958, husband Jan Novák", "translation": "Marie"},
    )
    write_json_atomic(store.record_shard_path("v1"), records)
    new_ev = {
        "id": "ev_birth_i3",
        "kind": "birth",
        "status": "accepted",
        "date": {"iso": "1958-04-02", "precision": "exact"},
        "participants": [{"person_id": "I3", "role": "principal"}],
        "evidence": [{"record_id": "rec_bapt_jan", "confidence": "doc"}],
    }
    ev_path = store.event_shard_path(new_ev, {"rec_bapt_jan": "v1"})
    events = read_json(ev_path, {})
    events["ev_birth_i3"] = new_ev
    write_json_atomic(ev_path, events)
    sync_db(root, db_path=db)

    con = connect_db(db, read_only=True)
    try:
        queue = fs_bridge.engine_evidence_queue(con)
    finally:
        con.close()
    assert queue["schema"] == "rodokmen.fs-evidence-queue.v1"
    assert any(p["gid"] == "I3" and p["birth"] == "+1958-04-02" for p in queue["people"])
    assert all(p["gid"] != "I1" for p in queue["people"])


def test_profile_search_log_saves_once_and_rejects_bad_plans(tmp_path):
    root, db = _seed_family(tmp_path)
    plan = {"schema": "rodokmen.fs-plan.v1",
            "missing_ids": [{"local": "I3", "search_scope": "0123456789abcdef01234567"}]}
    assert fs_bridge.log_profile_search_to_engine(root, plan, "I3", db) is True
    assert fs_bridge.log_profile_search_to_engine(root, plan, "I3", db) is False
    con = connect_db(db, read_only=True)
    try:
        rows = con.execute("SELECT outcome, text FROM search_log").fetchall()
    finally:
        con.close()
    assert len(rows) == 1 and rows[0][0] == "not_found"
    assert rows[0][1].startswith("<!-- fs-profile-search:v1 I3 0123456789abcdef01234567 ")
    with pytest.raises(ValueError, match="Use a local key from the sync plan"):
        fs_bridge.log_profile_search_to_engine(root, {"schema": "other"}, "I3", db)
    with pytest.raises(ValueError, match="no search with saved clues"):
        fs_bridge.log_profile_search_to_engine(root, dict(plan, missing_ids=[{"local": "I3"}]), "I3", db)


@pytest.mark.parametrize("mapping, message", [
    ({"local": "I1", "fs": "ABCD-123"}, "Unknown or living person: I1"),
    ({"local": "I3", "fs": "bad"}, "Invalid ID mapping"),
])
def test_mapping_errors_are_english(tmp_path, mapping, message):
    root, db = _seed_family(tmp_path)
    with pytest.raises(ValueError, match=message):
        fs_bridge.write_mappings_to_engine(root, [mapping], db)


def test_mapping_conflict_error_is_english(tmp_path):
    root, db = _seed_family(tmp_path)
    with pytest.raises(ValueError, match="FamilySearch ID conflict: I4"):
        fs_bridge.write_mappings_to_engine(root, [{"local": "I3", "fs": "ABCD-123"},
                                                  {"local": "I4", "fs": "ABCD-123"}], db)


def test_result_errors_are_english(tmp_path):
    root, db = _seed_family(tmp_path)
    plan = {"id": "p1", "items": [{"id": "i1"}]}
    ledger = tmp_path / "ledger.json"
    with pytest.raises(ValueError, match="does not belong to the plan"):
        fs_bridge.log_fs_result_to_engine(root, {"schema": "rodokmen.fs-result.v1", "plan_id": "p2"}, plan, ledger, db)
    with pytest.raises(ValueError, match="item that is not in the plan"):
        fs_bridge.log_fs_result_to_engine(root, {"schema": "rodokmen.fs-result.v1", "plan_id": "p1",
                                                 "items": [{"id": "other"}]}, plan, ledger, db)


def test_spouse_role_at_a_death_is_not_the_spouses_own_death(tmp_path):
    """Issue #109: the husband named as `spouse` on his wife's death must not get her death as his own."""
    root, db = _seed_family(tmp_path)
    store = CanonicalStore(root)
    records = read_json(store.record_shard_path("v1"))
    records["rec_death_anna"] = {"id": "rec_death_anna", "volume_id": "v1", "scan": "77", "kind": "death",
                                 "title": "Death of Anna", "url": "https://example.org/v1/77"}
    records["rec_marr"] = {"id": "rec_marr", "volume_id": "v1", "scan": "12", "kind": "marriage",
                           "title": "Marriage of Jan and Anna", "url": "https://example.org/v1/12"}
    write_json_atomic(store.record_shard_path("v1"), records)
    events_path = os.path.join(store.data_dir, "events", "by-volume", "v1.json")
    events = read_json(events_path)
    events["ev_anna_d"] = {
        "id": "ev_anna_d", "kind": "death", "status": "accepted", "date": parse_date("1990-03-04"),
        "participants": [{"person_id": "I3", "role": "principal"}, {"person_id": "I2", "role": "spouse"}],
        "evidence": [{"record_id": "rec_death_anna", "confidence": "doc"}],
    }
    events["ev_wed"] = {
        "id": "ev_wed", "kind": "marriage", "status": "accepted", "date": parse_date("1980-06-01"),
        "participants": [{"person_id": "I2", "role": "spouse"}, {"person_id": "I3", "role": "spouse"}],
        "evidence": [{"record_id": "rec_marr", "confidence": "doc"}],
    }
    write_json_atomic(events_path, events)
    sync_db(root, db_path=db)
    local = fs_bridge.load_local_from_engine(root, db)
    jan = {(f["type"], f["date"]) for f in local["I2"]["facts"]}
    anna = {(f["type"], f["date"]) for f in local["I3"]["facts"]}
    assert ("Death", "+1990-03-04") in anna
    assert ("Death", "+1990-03-04") not in jan
    assert ("Marriage", "+1980-06-01") in jan and ("Marriage", "+1980-06-01") in anna
