"""Scratch validation must see a committed SQLite snapshot even with a live WAL."""
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import __main__ as cli
from engine.core import batch, hooks, scratch_snapshot, write_checks, writer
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


@pytest.mark.parametrize("module,command", [
    (hooks, "hook check --all"),
    (hooks, "hook check"),
    (hooks, "check --staged"),
    (batch, "batch manifest.json --dry-run"),
    (write_checks, "person living I1 true"),
    (writer, "record apply bundle.json"),
])
def test_cli_scratch_timeout_and_retry(workspace, tmp_path, monkeypatch, capsys, module, command):
    root, live = workspace
    store = CanonicalStore(root)
    write_json_atomic(store.volumes_path(), {"vol_a": {"id": "vol_a", "title": "Register"}})
    write_json_atomic(store.places_path(), {"pl_a": {"id": "pl_a", "name": "Vale"}})
    sync_db(root)
    monkeypatch.chdir(tmp_path)
    write_json_atomic("manifest.json", {"steps": [{"op": "person note", "person_id": "I1", "text": "Miller."}]})
    write_json_atomic("bundle.json", {
        "record": {"id": "rec_a", "volume_id": "vol_a", "kind": "death", "date": "1880",
                   "title": "Death", "summary": "Death.", "transcription": {"orig": "Death"}},
        "events": [{"id": "ev_death", "kind": "death", "date": "1880", "place_id": "pl_a",
                    "participants": [{"person_id": "I1", "role": "principal"}]}],
    })
    if module is hooks:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "data"], cwd=root, check=True)
    temp = tmp_path / "scratch"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(temp))

    def canonical():
        return {p: p.read_bytes() for p in (Path(root) / "data").rglob("*") if p.is_file()}

    def locked(source, target):
        # Record validation syncs the live DB first. Lock only when backup starts.
        assert source == live
        assert temp in Path(target).parents
        with closing(sqlite3.connect(source)) as db:
            assert db.execute("PRAGMA journal_mode=delete").fetchone() == ("delete",)
            db.execute("BEGIN EXCLUSIVE")
            scratch_snapshot.snapshot_db(source, target)

    before = canonical()
    args = ["--root", root, *command.split()]
    with monkeypatch.context() as patch:
        patch.setattr(scratch_snapshot, "_BUSY_TIMEOUT", 0)
        patch.setattr(module, "snapshot_db", locked)
        assert cli.main(args) == 1
    out, err = capsys.readouterr()
    assert not out
    assert err == "Database busy or locked during scratch backup. Wait for the writer to finish and retry.\n"
    assert canonical() == before
    assert not list(temp.iterdir())
    assert cli.main(args) == 0
    assert not list(temp.iterdir())


def test_cli_does_not_hide_other_database_errors(monkeypatch):
    def fail(args):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(cli, "_main", fail)
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        cli.main([])


def test_release_on_first_busy_copies_new_commit(tmp_path, monkeypatch):
    source, target = tmp_path / "live.db", tmp_path / "scratch.db"
    connect = sqlite3.connect
    seen = []

    class Reader(sqlite3.Connection):
        def backup(self, destination, *, progress, sleep):
            def release(status, remaining, total):
                if status == 5:
                    seen.append(status)
                    db.commit()
                progress(status, remaining, total)

            return super().backup(destination, progress=release, sleep=sleep)

    with closing(connect(source)) as db:
        db.execute("CREATE TABLE marker(value)")
        db.execute("BEGIN EXCLUSIVE")
        db.execute("INSERT INTO marker VALUES ('new')")
        monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Reader))
        scratch_snapshot.snapshot_db(str(source), str(target))
    assert seen
    with closing(connect(target)) as copy:
        assert copy.execute("SELECT value FROM marker").fetchall() == [("new",)]


@pytest.mark.parametrize("status", [261, 262])  # SQLITE_BUSY_RECOVERY, SQLITE_LOCKED_SHAREDCACHE
@pytest.mark.parametrize("release", [True, False])
def test_extended_lock_codes_share_the_backup_deadline(tmp_path, monkeypatch, status, release):
    source, target = tmp_path / "live.db", tmp_path / "scratch.db"
    connect = sqlite3.connect
    with closing(connect(source)) as db:
        db.execute("CREATE TABLE marker(value)")
    attempts = []

    class Reader(sqlite3.Connection):
        def backup(self, destination, *, progress, sleep):
            attempts.append(status)
            if release and len(attempts) == 2:
                return super().backup(destination, progress=progress, sleep=sleep)
            progress(status, 0, 0)
            raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Reader))
    monkeypatch.setattr(scratch_snapshot, "_BUSY_TIMEOUT", 1)
    clock = SimpleNamespace(monotonic=lambda: 0 if len(attempts) < 2 else 1, sleep=lambda seconds: None)
    monkeypatch.setattr(scratch_snapshot, "time", clock)
    if release:
        scratch_snapshot.snapshot_db(str(source), str(target))
        with closing(connect(target)) as copy:
            assert copy.execute("SELECT * FROM marker").fetchall() == []
    else:
        with pytest.raises(sqlite3.OperationalError, match="during scratch backup"):
            scratch_snapshot.snapshot_db(str(source), str(target))
    assert attempts == [status, status]


def test_snapshot_recovers_committed_wal_after_writer_crash(tmp_path):
    source, target = tmp_path / "live.db", tmp_path / "scratch.db"
    subprocess.run([sys.executable, "-c", """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE marker(value)")
db.execute("INSERT INTO marker VALUES ('committed')")
db.commit()
db.execute("INSERT INTO marker VALUES ('pending')")
os._exit(0)
""", str(source)], check=True, timeout=15)
    assert Path(str(source) + "-wal").stat().st_size > 0
    scratch_snapshot.snapshot_db(str(source), str(target))
    with closing(sqlite3.connect(target)) as copy:
        assert copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert copy.execute("SELECT * FROM marker").fetchall() == [("committed",)]
