"""Removal safeguards for records, registry entries, people and events."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.db import connect_db, fts_search, sync_db
from engine.core.edits import add_name_variant, link_person_record, remove_record, remove_volume
from engine.core.storage import CanonicalStore, read_json, read_jsonl, write_json_atomic
from engine.core.writer import append_search_log, apply_record_bundle

FAM = "fam_paul_2026_10_29"
PARISH = "par_bapt_john_1850"
INTERVIEW = "Grandmother said the family came from the mill at Hilltown after the great flood."


def _db(store):
    return os.path.join(store.root, "pracovni", "engine.sqlite")


def _base(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({
        "schema_version": 1, "id": "test", "locale": "en", "name": "Test", "root_person_id": "P1",
        "adapters": ["cz"],
        "url_policy": {"ancestor_prefix": "/person/", "relative_prefix": "/relative/", "record_prefix": "/record/"},
        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100},
    })
    write_json_atomic(store.volumes_path(), {
        "vol_family_paul": {"archive": "Family", "portal": "family", "title": "Paul Miller (family testimony)"},
        "vol_parish": {"archive": "Regional archive", "portal": "matricula", "title": "Hilltown baptisms 1840-1860"},
    })
    write_json_atomic(store.places_path(), {"pl_hilltown": {"name": "Hilltown", "country": "CZ", "jurisdictions": []}})
    write_json_atomic(store.addresses_path(), {})
    write_json_atomic(store.exceptions_path(), [])
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "John Miller", "given_name": "John", "surname": "Miller", "sex": "M"},
    })
    store.upsert_sharded_dict(store.person_shard_path("P2"), {
        "P2": {"id": "P2", "full_name": "Mary Miller", "given_name": "Mary", "surname": "Miller", "sex": "F"},
    })
    return store


def _cited_workspace(tmp_path):
    """FAM is cited by every referrer kind; PARISH also cites FAM on a shared event."""
    store = _base(tmp_path)
    db_path = _db(store)
    apply_record_bundle(store.root, {
        "record": {
            "id": FAM, "volume_id": "vol_family_paul", "kind": "interview",
            "date": "2026-10-29", "title": "Interview with Paul Miller",
            "summary": "Where the Millers came from",
            "transcription": {"orig_lang": "en", "orig": INTERVIEW, "translation": INTERVIEW},
        },
        "events": [{
            "id": "ev_john_birth_fam", "kind": "birth", "date": "1850", "place_id": "pl_hilltown",
            "participants": [{"person_id": "P1", "role": "principal"}],
            "evidence": [{"record_id": FAM, "confidence": "fam"}],
        }],
        "relationships": [{"id": "rel_p2_p1", "kind": "parent_child", "from_person_id": "P2",
                           "to_person_id": "P1", "role": "mother",
                           "evidence": [{"record_id": FAM, "confidence": "fam"}]}],
    }, db_path=db_path)
    apply_record_bundle(store.root, {
        "record": {"id": PARISH, "volume_id": "vol_parish", "kind": "baptism", "date": "1850-03-02",
                   "title": "Baptism of John Miller", "summary": "John baptised"},
        "events": [{
            "id": "ev_john_bapt", "kind": "baptism", "date": "1850-03-02", "place_id": "pl_hilltown",
            "participants": [{"person_id": "P1", "role": "principal"}],
            "evidence": [{"record_id": PARISH, "confidence": "doc"}, {"record_id": FAM, "confidence": "fam"}],
        }],
    }, db_path=db_path)
    link_person_record(store.root, "P1", FAM, db_path=db_path)
    add_name_variant(store.root, "P1", "Johann Müller", record_id=FAM, db_path=db_path)
    write_json_atomic(store.exceptions_path(), [
        {"id": "exc_fam", "rule_id": "some_rule", "entity_ids": ["P1"], "record_id": FAM, "reason": "family says so"},
        {"id": "exc_other", "rule_id": "other_rule", "entity_ids": ["P1"], "record_id": PARISH, "reason": "keep"},
        {"id": "exc_birth", "rule_id": "event_rule", "entity_ids": ["ev_john_birth_fam", "P1"], "reason": "odd date"},
        {"id": "exc_bapt", "rule_id": "event_rule", "entity_ids": ["ev_john_bapt"], "reason": "keep, event stays"},
    ])
    write_json_atomic(store.branches_path(), {
        "br_mill": {"line_slug": "miller", "slug": "mill", "name": "Mill branch", "founder_ids": ["P1"],
                    "extra": {"record_ids": [PARISH, FAM], "note": "kept"}},
        "br_other": {"line_slug": "miller", "slug": "other", "name": "Other branch", "extra": {"record_ids": [PARISH]}},
    })
    append_search_log(store.root, {"date": "2026-10-29", "text": "Talked to Paul.", "record_ids": [FAM]}, db_path=db_path)
    for folder in ("zdroje", "vyrezy"):
        os.makedirs(os.path.join(store.root, folder), exist_ok=True)
        with open(os.path.join(store.root, folder, FAM + ".jpg"), "wb") as f:
            f.write(b"jpg")
    sync_db(store.root, db_path=db_path)
    _git_commit(store.root)
    return store


def _git_commit(root):
    """Commit the workspace so its scans count as recoverable from Git history."""
    git = ["git", "-C", root, "-c", "user.name=Test", "-c", "user.email=test@example.com",
           "-c", "commit.gpgsign=false"]
    if not os.path.isdir(os.path.join(root, ".git")):
        subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "snapshot"], check=True)


def _snapshot(root):
    out = {}
    for top in ("data", "zdroje", "vyrezy", "project.json"):
        base = os.path.join(root, top)
        if os.path.isfile(base):
            paths = [base]
        else:
            paths = [os.path.join(d, n) for d, _, names in os.walk(base) for n in names]
        for p in paths:
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


def _all_events(store):
    out = {}
    for d, _, names in os.walk(os.path.join(store.data_dir, "events")):
        for n in names:
            out.update(read_json(os.path.join(d, n), {}))
    return out


def _all_relationships(store):
    out = {}
    d = os.path.join(store.data_dir, "relationships")
    for n in os.listdir(d):
        out.update(read_json(os.path.join(d, n), {}))
    return out


def _log_rows(store):
    rows = []
    d = os.path.join(store.data_dir, "log")
    for n in sorted(os.listdir(d)):
        rows.extend(read_jsonl(os.path.join(d, n)))
    return rows


def test_remove_uncited_private_record_clears_db_and_media(tmp_path):
    store = _base(tmp_path)
    db_path = _db(store)
    store.upsert_sharded_dict(store.record_shard_path("vol_family_paul"), {FAM: {
        "id": FAM, "volume_id": "vol_family_paul", "kind": "interview", "date": {"iso": "2026-10-29"},
        "title": "Interview with Paul Miller", "summary": "Where the Millers came from",
        "transcription": {"orig_lang": "en", "orig": INTERVIEW},
    }})
    store.upsert_sharded_dict(store.record_shard_path("vol_parish"), {PARISH: {
        "id": PARISH, "volume_id": "vol_parish", "kind": "baptism", "title": "Baptism of John Miller",
    }})
    for folder in ("zdroje", "vyrezy"):
        os.makedirs(os.path.join(store.root, folder), exist_ok=True)
        with open(os.path.join(store.root, folder, FAM + ".jpg"), "wb") as f:
            f.write(b"jpg")
    sync_db(store.root, db_path=db_path)
    _git_commit(store.root)
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM private_record_texts WHERE record_id=?", (FAM,)).fetchone()[0] == 1
    finally:
        con.close()

    res = remove_record(store.root, FAM, reason="Duplicate of another interview", db_path=db_path)

    assert res["id"] == FAM and res["volume_id"] == "vol_family_paul"
    assert sorted(res["deleted_media"]) == ["vyrezy/" + FAM + ".jpg", "zdroje/" + FAM + ".jpg"]
    assert not os.path.exists(os.path.join(store.root, "zdroje", FAM + ".jpg"))
    assert not os.path.exists(os.path.join(store.root, "vyrezy", FAM + ".jpg"))
    # The volume's last record went, so its shard file goes too.
    assert not os.path.exists(store.record_shard_path("vol_family_paul"))
    assert PARISH in read_json(store.record_shard_path("vol_parish"), {})

    log = _log_rows(store)[-1]
    assert log["id"] == res["log_id"] and log["kind"] == "removal" and log["record_ids"] == [FAM]
    assert log["volume_id"] == "vol_family_paul"
    assert log["text"] == f"Removed record {FAM}. Duplicate of another interview"
    assert "Interview" not in log["text"] and "flood" not in log["text"]

    con = connect_db(db_path, read_only=True)
    try:
        for table, col in (("records", "id"), ("private_record_texts", "record_id")):
            assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (FAM,)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM search_fts WHERE entity_id=? AND entity_type IN "
                           "('record', 'private_record')", (FAM,)).fetchone()[0] == 0
        assert fts_search(con, "flood") == []
    finally:
        con.close()


def test_remove_cited_record_blocks_and_names_referrers(tmp_path):
    store = _cited_workspace(tmp_path)
    before = _snapshot(store.root)
    with pytest.raises(ValueError) as exc:
        remove_record(store.root, FAM, db_path=_db(store))
    msg = str(exc.value)
    for needle in ("event ev_john_birth_fam", "event ev_john_bapt", "relationship rel_p2_p1",
                   "legacy link P1", "name variant of P1", "exception exc_fam",
                   "exception exc_birth names removed event ev_john_birth_fam",
                   "branch br_mill lists it in extra.record_ids", "--cascade"):
        assert needle in msg
    for needle in ("exc_other", "exc_bapt", "br_other"):
        assert needle not in msg
    assert _snapshot(store.root) == before


def test_remove_unknown_record(tmp_path):
    store = _base(tmp_path)
    with pytest.raises(ValueError, match="Unknown record: nope"):
        remove_record(store.root, "nope", db_path=_db(store))


def test_cascade_removes_and_detaches_referrers(tmp_path):
    store = _cited_workspace(tmp_path)
    old_log = _log_rows(store)
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))

    assert res["removed_events"] == ["ev_john_birth_fam"]
    assert res["detached_events"] == ["ev_john_bapt"]
    assert res["removed_relationships"] == ["rel_p2_p1"]
    assert res["detached_relationships"] == []
    assert res["removed_links"] == ["P1"]
    assert res["cleared_name_variants"] == ["P1"]
    assert res["removed_exceptions"] == ["exc_fam", "exc_birth"]
    assert res["detached_branches"] == ["br_mill"]
    assert res["orphaned_persons"] == ["P2"]

    events = _all_events(store)
    assert "ev_john_birth_fam" not in events
    assert [e["record_id"] for e in events["ev_john_bapt"]["evidence"]] == [PARISH]
    assert "rel_p2_p1" not in _all_relationships(store)
    assert read_json(store.legacy_record_links_path(), []) == []
    variants = read_json(store.person_shard_path("P1"), {})["P1"]["name_variants"]
    assert variants == [{"name": "Johann Müller"}]
    assert [e["id"] for e in read_json(store.exceptions_path(), [])] == ["exc_other", "exc_bapt"]
    branches = read_json(store.branches_path(), {})
    assert branches["br_mill"]["extra"] == {"record_ids": [PARISH], "note": "kept"}
    assert branches["br_other"]["extra"] == {"record_ids": [PARISH]}
    assert not os.path.exists(store.record_shard_path("vol_family_paul"))
    assert not os.path.exists(os.path.join(store.data_dir, "events", "by-volume", "vol_family_paul.json"))
    # Persons are never deleted.
    assert "P2" in read_json(store.person_shard_path("P2"), {})
    # Old log rows stay byte-identical; one removal row is appended.
    new_log = _log_rows(store)
    assert new_log[:len(old_log)] == old_log and len(new_log) == len(old_log) + 1

    con = connect_db(_db(store), read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM person_records WHERE record_id=?", (FAM,)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM event_evidence WHERE record_id=?", (FAM,)).fetchone()[0] == 0
    finally:
        con.close()


def test_old_log_file_bytes_unchanged_by_removal(tmp_path):
    store = _cited_workspace(tmp_path)
    log_dir = os.path.join(store.data_dir, "log")
    before = {n: open(os.path.join(log_dir, n), "rb").read() for n in os.listdir(log_dir)}
    remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    for name, data in before.items():
        with open(os.path.join(log_dir, name), "rb") as f:
            assert f.read().startswith(data)


def test_dry_run_changes_nothing(tmp_path):
    store = _cited_workspace(tmp_path)
    before = _snapshot(store.root)
    res = remove_record(store.root, FAM, cascade=True, dry_run=True, db_path=_db(store))
    assert res["dry_run"] is True
    assert res["removed_events"] == ["ev_john_birth_fam"]
    assert sorted(res["deleted_media"]) == ["vyrezy/" + FAM + ".jpg", "zdroje/" + FAM + ".jpg"]
    assert res["log_id"] is None
    assert _snapshot(store.root) == before


def test_keep_media(tmp_path):
    store = _cited_workspace(tmp_path)
    res = remove_record(store.root, FAM, cascade=True, keep_media=True, db_path=_db(store))
    assert res["deleted_media"] == []
    assert os.path.isfile(os.path.join(store.root, "zdroje", FAM + ".jpg"))
    assert os.path.isfile(os.path.join(store.root, "vyrezy", FAM + ".jpg"))


def test_story_link_is_a_warning(tmp_path):
    store = _cited_workspace(tmp_path)
    os.makedirs(os.path.join(store.data_dir, "stories"), exist_ok=True)
    with open(os.path.join(store.data_dir, "stories", "mill.md"), "w", encoding="utf-8") as f:
        f.write(f"# The mill\n\nSee [the interview](/record/{FAM}/).\n")
    sync_db(store.root, db_path=_db(store))
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    assert any("data/stories/mill.md" in w for w in res["warnings"])


def test_cli_record_remove_blocks_with_exit_2(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    code = main(["--root", store.root, "record", "remove", FAM])
    assert code == 2
    assert "event ev_john_birth_fam" in capsys.readouterr().err


def test_cli_record_remove_cascade(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    code = main(["--root", store.root, "record", "remove", FAM, "--cascade", "--reason", "wrong family"])
    assert code == 0
    assert '"removed_events"' in capsys.readouterr().out
    assert _log_rows(store)[-1]["text"] == f"Removed record {FAM}. wrong family"


def test_check_changes_reads_legacy_links_as_links():
    from engine.core.write_checks import _kind_for_rel
    assert _kind_for_rel("data/legacy_record_links.json") == "record_links"


def test_remove_volume_blocks_while_it_has_records(tmp_path):
    store = _cited_workspace(tmp_path)
    before = _snapshot(store.root)
    with pytest.raises(ValueError) as exc:
        remove_volume(store.root, "vol_parish", db_path=_db(store))
    msg = str(exc.value)
    assert "1 record" in msg and PARISH in msg and "record remove" in msg
    assert _snapshot(store.root) == before


def test_remove_volume_blocks_on_events_and_jurisdictions(tmp_path):
    store = _base(tmp_path)
    write_json_atomic(store.volumes_path(), dict(read_json(store.volumes_path()), vol_empty={"title": "Empty"}))
    store.upsert_sharded_dict(store.event_shard_path({"id": "ev_x"}), {"ev_x": {
        "id": "ev_x", "kind": "residence", "volume_id": "vol_empty",
        "participants": [{"person_id": "P1", "role": "principal"}]}})
    write_json_atomic(store.places_path(), {"pl_hilltown": {"name": "Hilltown", "country": "CZ", "jurisdictions": [
        {"kind": "parish", "name": "Hilltown parish", "volume_ids": ["vol_empty"]}]}})
    with pytest.raises(ValueError) as exc:
        remove_volume(store.root, "vol_empty", db_path=_db(store))
    msg = str(exc.value)
    assert "event ev_x" in msg and "place pl_hilltown" in msg
    assert "vol_empty" in read_json(store.volumes_path())


def test_remove_empty_volume(tmp_path):
    store = _cited_workspace(tmp_path)
    remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    old_log = _log_rows(store)
    res = remove_volume(store.root, "vol_family_paul", reason="Merged into another collection", db_path=_db(store))
    assert res["id"] == "vol_family_paul"
    assert "vol_family_paul" not in read_json(store.volumes_path())
    new_log = _log_rows(store)
    assert new_log[:len(old_log)] == old_log
    row = new_log[-1]
    assert row["id"] == res["log_id"] and row["kind"] == "removal" and row["volume_id"] == "vol_family_paul"
    assert row["text"] == "Removed volume vol_family_paul. Merged into another collection"
    con = connect_db(_db(store), read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM volumes WHERE id='vol_family_paul'").fetchone()[0] == 0
    finally:
        con.close()


def test_remove_volume_dry_run_and_unknown(tmp_path):
    store = _base(tmp_path)
    before = _snapshot(store.root)
    res = remove_volume(store.root, "vol_family_paul", dry_run=True, db_path=_db(store))
    assert res == {"id": "vol_family_paul", "files": ["data/volumes.json"], "dry_run": True, "log_id": None}
    assert _snapshot(store.root) == before
    with pytest.raises(ValueError, match="Unknown volume: nope"):
        remove_volume(store.root, "nope", db_path=_db(store))


def test_remove_volume_deletes_its_empty_record_shard(tmp_path):
    store = _base(tmp_path)
    write_json_atomic(store.record_shard_path("vol_family_paul"), {})
    remove_volume(store.root, "vol_family_paul", db_path=_db(store))
    assert not os.path.exists(store.record_shard_path("vol_family_paul"))


def test_cli_registry_remove_volume(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    assert main(["--root", store.root, "registry", "remove", "volumes", "vol_parish"]) == 2
    assert PARISH in capsys.readouterr().err
    assert main(["--root", store.root, "record", "remove", FAM, "--cascade"]) == 0
    capsys.readouterr()
    assert main(["--root", store.root, "registry", "remove", "volumes", "vol_family_paul"]) == 0
    assert '"log_id"' in capsys.readouterr().out


def test_uncommitted_scans_are_kept(tmp_path):
    store = _cited_workspace(tmp_path)
    with open(os.path.join(store.root, "zdroje", FAM + ".jpg"), "wb") as f:
        f.write(b"new scan, not committed")
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    assert res["deleted_media"] == ["vyrezy/" + FAM + ".jpg"]
    assert os.path.isfile(os.path.join(store.root, "zdroje", FAM + ".jpg"))
    assert not os.path.exists(os.path.join(store.root, "vyrezy", FAM + ".jpg"))
    assert any("zdroje/" + FAM + ".jpg" in w and "could not confirm it is committed" in w for w in res["warnings"])


def test_scans_outside_git_are_kept(tmp_path):
    store = _base(tmp_path)
    store.upsert_sharded_dict(store.record_shard_path("vol_family_paul"), {FAM: {
        "id": FAM, "volume_id": "vol_family_paul", "kind": "interview", "title": "Interview"}})
    os.makedirs(os.path.join(store.root, "zdroje"), exist_ok=True)
    with open(os.path.join(store.root, "zdroje", FAM + ".jpg"), "wb") as f:
        f.write(b"jpg")
    res = remove_record(store.root, FAM, db_path=_db(store))
    assert res["deleted_media"] == []
    assert os.path.isfile(os.path.join(store.root, "zdroje", FAM + ".jpg"))
    assert any("could not confirm it is committed" in w for w in res["warnings"])


def test_cascade_detaches_relationship_with_other_evidence(tmp_path):
    store = _cited_workspace(tmp_path)
    path = store.relationship_shard_path("rel_p2_p1")
    rels = read_json(path, {})
    rels["rel_p2_p1"]["evidence"].append({"record_id": PARISH, "confidence": "doc"})
    write_json_atomic(path, rels)
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    assert res["removed_relationships"] == [] and res["detached_relationships"] == ["rel_p2_p1"]
    assert [e["record_id"] for e in _all_relationships(store)["rel_p2_p1"]["evidence"]] == [PARISH]
    assert res["orphaned_persons"] == []


def test_cascade_drops_exceptions_in_dict_form(tmp_path):
    store = _cited_workspace(tmp_path)
    write_json_atomic(store.exceptions_path(), {
        "exc_birth": {"id": "exc_birth", "rule_id": "event_rule", "entity_ids": ["ev_john_birth_fam"]},
        "exc_bapt": {"id": "exc_bapt", "rule_id": "event_rule", "entity_ids": ["ev_john_bapt"]},
    })
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    assert res["removed_exceptions"] == ["exc_birth"]
    assert list(read_json(store.exceptions_path(), {})) == ["exc_bapt"]


def test_record_without_branch_leaves_branches_file_alone(tmp_path):
    store = _cited_workspace(tmp_path)
    write_json_atomic(store.branches_path(), {"br_other": {"name": "Other", "extra": {"record_ids": [PARISH]}}})
    with open(store.branches_path(), "rb") as f:
        before = f.read()
    res = remove_record(store.root, FAM, cascade=True, db_path=_db(store))
    assert res["detached_branches"] == []
    with open(store.branches_path(), "rb") as f:
        assert f.read() == before


def test_remove_deletes_media_under_the_english_folders_too(tmp_path):
    store = _base(tmp_path)
    db_path = _db(store)
    store.upsert_sharded_dict(store.record_shard_path("vol_family_paul"), {FAM: {
        "id": FAM, "volume_id": "vol_family_paul", "kind": "interview", "title": "Interview with Paul Miller",
    }})
    for folder in ("sources", "crops", "zdroje"):   # a workspace mid-migration can hold both spellings
        os.makedirs(os.path.join(store.root, folder), exist_ok=True)
        with open(os.path.join(store.root, folder, FAM + ".jpg"), "wb") as f:
            f.write(b"jpg")
    sync_db(store.root, db_path=db_path)
    _git_commit(store.root)
    res = remove_record(store.root, FAM, db_path=db_path)
    assert sorted(res["deleted_media"]) == ["crops/" + FAM + ".jpg", "sources/" + FAM + ".jpg", "zdroje/" + FAM + ".jpg"]
    for folder in ("sources", "crops", "zdroje"):
        assert not os.path.exists(os.path.join(store.root, folder, FAM + ".jpg"))


def _run(store, capsys, *args):
    assert main(["--root", store.root, *args]) == 0
    result = json.loads(capsys.readouterr().out)
    assert "sync_error" not in result
    return result


def test_event_show_and_supersede(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    eid = "ev_john_bapt"
    event = _all_events(store)[eid]
    assert _run(store, capsys, "event", "show", eid, "--json") == dict(event, status="accepted")
    path = store.event_shard_path(event, {PARISH: "vol_parish"})
    event["status"] = "disputed"
    store.upsert_sharded_dict(path, {eid: event})
    assert _run(store, capsys, "event", "show", eid) == event
    before = _snapshot(store.root)
    args = ["event", "supersede", eid, "--reason", "Better reading"]
    plan = _run(store, capsys, *args, "--dry-run")
    assert plan["id"] == eid and plan["status"] == "superseded"
    assert "data/events/by-volume/vol_parish.json" in plan["files"]
    assert _snapshot(store.root) == before
    result = _run(store, capsys, *args)
    assert _run(store, capsys, "event", "show", eid) == dict(event, status="superseded")
    after = _snapshot(store.root)
    assert main(["--root", store.root, *args]) == 2
    assert "already superseded" in capsys.readouterr().err
    assert _snapshot(store.root) == after
    assert any(row["id"] == result["log_id"] and "Better reading" in row["text"] for row in _log_rows(store))
    with connect_db(_db(store)) as con:
        assert con.execute("SELECT status FROM events WHERE id=?", (eid,)).fetchone()[0] == "superseded"


def test_person_remove_blocks_references(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    write_json_atomic(os.path.join(store.research_dir(), "items.json"), {"item": {"person_ids": ["P1"]}})
    before = _snapshot(store.root)
    for pid, refs in [("P1", ["project.json/root_person_id", "participants", "rel_p2_p1", "founder_ids",
                              "research/items.json", "exceptions.json"]), ("P2", ["rel_p2_p1"])]:
        for flags in ([], ["--dry-run"]):
            assert main(["--root", store.root, "person", "remove", pid, "--reason", "duplicate", *flags]) == 2
            err = capsys.readouterr().err
            for ref in refs:
                assert ref in err
    assert _snapshot(store.root) == before


def test_person_remove_orphan(tmp_path, capsys):
    store = _base(tmp_path)
    sync_db(store.root, db_path=_db(store))
    before = _snapshot(store.root)
    args = ["person", "remove", "P2", "--reason", "Entered twice"]
    plan = _run(store, capsys, *args, "--dry-run")
    assert plan["id"] == "P2" and any(f.startswith("data/persons/") for f in plan["files"])
    assert _snapshot(store.root) == before
    result = _run(store, capsys, *args)
    assert "P2" not in read_json(store.person_shard_path("P2"), {})
    assert "P1" in read_json(store.person_shard_path("P1"))
    assert any(row["id"] == result["log_id"] and "Entered twice" in row["text"] for row in _log_rows(store))
    with connect_db(_db(store)) as con:
        assert [row[0] for row in con.execute("SELECT id FROM persons")] == ["P1"]


def test_event_remove_preserves_source(tmp_path, capsys):
    store = _cited_workspace(tmp_path)
    eid = "ev_john_bapt"
    args = ["event", "remove", eid, "--reason", "Mistaken attribution"]
    before = _snapshot(store.root)
    assert main(["--root", store.root, *args]) == 2
    assert "exceptions.json" in capsys.readouterr().err
    assert _snapshot(store.root) == before
    write_json_atomic(store.exceptions_path(), read_json(store.exceptions_path())[:-1])
    # P2 has no other event. Removing this one must leave both people intact.
    event = _all_events(store)[eid]
    event["participants"].append({"person_id": "P2", "role": "mother"})
    store.upsert_sharded_dict(store.event_shard_path(event, {PARISH: "vol_parish"}), {eid: event})
    before = _snapshot(store.root)
    plan = _run(store, capsys, *args, "--dry-run")
    assert plan["id"] == eid and plan["record_ids"] == [PARISH, FAM]
    assert plan["person_ids"] == ["P1", "P2"]
    assert _snapshot(store.root) == before
    result = _run(store, capsys, *args)
    assert eid not in _all_events(store)
    assert any(row["id"] == result["log_id"] and "Mistaken attribution" in row["text"] for row in _log_rows(store))
    after = _snapshot(store.root)
    for path, data in before.items():
        if path.replace(os.sep, "/") not in plan["files"]:
            assert after[path] == data
    with connect_db(_db(store)) as con:
        assert not con.execute("SELECT id FROM events WHERE id=?", (eid,)).fetchone()
        assert con.execute("SELECT id FROM records WHERE id=?", (PARISH,)).fetchone()


@pytest.mark.parametrize("cmd", [["event", "show"], ["event", "supersede"], ["event", "remove"], ["person", "remove"]])
def test_graph_edit_refusals(tmp_path, capsys, cmd):
    store = _cited_workspace(tmp_path)
    person = cmd[0] == "person"
    eid = "P2" if person else "ev_john_bapt"
    args = ["--root", store.root, *cmd]
    flags = [] if cmd[1] == "show" else ["--reason", "duplicate"]
    if flags:
        assert main([*args, eid, "--reason", " "]) == 2
        assert "--reason" in capsys.readouterr().err
    assert main([*args, "missing", *flags]) == 2
    assert "Unknown" in capsys.readouterr().err
    folder = "persons" if person else "events/unlinked"
    write_json_atomic(os.path.join(store.data_dir, folder, "duplicate.json"), {eid: {"id": eid}})
    before = _snapshot(store.root)
    assert main([*args, eid, *flags]) == 2
    assert "Ambiguous" in capsys.readouterr().err
    assert _snapshot(store.root) == before


def test_person_remove_protects_unlinked_root(tmp_path, capsys):
    store = _base(tmp_path)
    before = _snapshot(store.root)
    assert main(["--root", store.root, "person", "remove", "P1", "--reason", "duplicate"]) == 2
    assert "project.json/root_person_id" in capsys.readouterr().err
    assert _snapshot(store.root) == before


def test_person_remove_restores_shard_on_log_failure(tmp_path, capsys, monkeypatch):
    store = _base(tmp_path)
    before = _snapshot(store.root)

    def fail_log(*args):
        raise OSError("Log unavailable")

    monkeypatch.setattr("engine.core.place_merge.append_jsonl", fail_log)
    assert main(["--root", store.root, "person", "remove", "P2", "--reason", "duplicate"]) == 2
    assert "Log unavailable" in capsys.readouterr().err
    assert _snapshot(store.root) == before
