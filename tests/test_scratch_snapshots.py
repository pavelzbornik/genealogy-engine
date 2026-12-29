"""Scratch validation must see a committed SQLite snapshot even with a live WAL."""
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import batch, hooks, write_checks, writer
from engine.core.db import default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, write_json_atomic


@pytest.fixture
def workspace(tmp_path):
    root = str(tmp_path / "workspace")
    init_workspace(root, project_id="sample", name="Sample", root_name="Anne Vale")
    return root, default_db_path(root)


def test_record_validation_sees_birth_committed_after_reader_started(workspace):
    root, live = workspace
    store = CanonicalStore(root)
    write_json_atomic(store.volumes_path(), {"vol_a": {"id": "vol_a", "title": "Register"}})
    write_json_atomic(store.places_path(), {"pl_a": {"id": "pl_a", "name": "Vale"}})
    principal = [{"person_id": "I1", "role": "principal"}]
    birth = {"id": "ev_birth", "kind": "birth", "date": {"iso": "1890", "year": 1890, "precision": "year"},
             "status": "accepted", "participants": principal}
    bundle = {
        "record": {"id": "rec_a", "volume_id": "vol_a", "kind": "death", "date": "1880",
                   "title": "Death", "summary": "Death.", "transcription": {"orig": "Death"}},
        "events": [{"id": "ev_death", "kind": "death", "date": "1880", "place_id": "pl_a",
                    "participants": principal}],
    }
    with closing(sqlite3.connect(live)) as reader:
        reader.execute("BEGIN")
        assert not reader.execute("SELECT id FROM events").fetchall()
        store.upsert_sharded_dict(store.event_shard_path(birth), {"ev_birth": birth})
        sync_db(root)
        with pytest.raises(writer.ValidationError) as exc:
            writer.validate_record_bundle(store, bundle)
        assert "death_before_birth" in {error["code"] for error in exc.value.errors}
        assert not reader.execute("SELECT id FROM events").fetchall()
        reader.rollback()
        assert reader.execute("SELECT id FROM events").fetchall() == [("ev_birth",)]


@pytest.mark.parametrize("operation", ["head", "working_tree", "changes", "batch"])
def test_last_connection_closing_cannot_lose_wal_commit(workspace, tmp_path, monkeypatch, operation):
    root, live = workspace
    copy = shutil.copy2
    with closing(sqlite3.connect(live)) as db:
        db.execute("CREATE TABLE marker(value)")
        db.execute("INSERT INTO marker VALUES ('committed')")
        db.commit()
        db.execute("INSERT INTO marker VALUES ('pending')")

        def close_after_main_file(src, dst, **kwargs):
            result = copy(src, dst, **kwargs)
            if src == live:
                db.close()  # SQLite rolls back the pending row and retires the WAL.
            return result

        monkeypatch.setattr(shutil, "copy2", close_after_main_file)
        seen = []

        def inspect(path):
            with closing(sqlite3.connect(path)) as scratch:
                seen.extend(scratch.execute("SELECT value FROM marker"))

        def inspect_then_sync(root, db_path):
            inspect(db_path)
            return sync_db(root, db_path=db_path)

        monkeypatch.setattr(hooks, "sync_db", inspect_then_sync)
        monkeypatch.setattr(write_checks, "sync_db", inspect_then_sync)
        if operation == "head":
            hooks._build_head_db(root, str(tmp_path), str(tmp_path / "head.sqlite"), set(), None)
        elif operation == "working_tree":
            hooks.check_working_tree(root)
        elif operation == "changes":
            write_checks.check_changes(root, {})
        else:
            inspect(batch._scratch_copy(root, live, str(tmp_path)))
        assert seen == [("committed",)]
        assert db.in_transaction
        db.rollback()
        assert db.execute("SELECT value FROM marker").fetchall() == seen


@pytest.mark.parametrize("stale", [False, True])
def test_changes_syncs_only_scratch_when_source_is_missing_or_stale(workspace, tmp_path, stale):
    root, _ = workspace
    source = tmp_path / "old #100%.sqlite"
    if stale:
        with closing(sqlite3.connect(source)) as db:
            db.execute("CREATE TABLE old_schema(value)")
        before = source.read_bytes()
    assert write_checks.check_changes(root, {}, db_path=str(source)) == []
    if stale:
        assert source.read_bytes() == before
    else:
        assert not source.exists()


def test_batch_snapshot_is_independent_and_handles_uri_characters(workspace, tmp_path):
    root, _ = workspace
    source = tmp_path / "cache #1 %20.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE original(value)")
    before = source.read_bytes()
    snapshot = batch._scratch_copy(root, str(source), str(tmp_path))
    with closing(sqlite3.connect(snapshot)) as scratch:
        scratch.execute("DROP TABLE original")
    assert source.read_bytes() == before


def test_locked_source_fails_and_cleans_up_scratch(workspace, tmp_path, monkeypatch):
    monkeypatch.setattr("engine.core.scratch_snapshot._BUSY_TIMEOUT", 0)
    root, _ = workspace
    source = tmp_path / "busy.sqlite"
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(temp))
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE original(value)")
        db.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
            write_checks.check_changes(root, {}, db_path=str(source))
        assert db.in_transaction
        assert not list(temp.iterdir())
