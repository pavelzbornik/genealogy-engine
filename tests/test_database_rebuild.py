"""Readers and failed syncs must keep a complete SQLite projection."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest

from test_engine_bridges import _seed_family
from engine.__main__ import main
from engine.core import db, reasoner
from engine.core.storage import CanonicalStore, read_json, workspace_lock, write_json_atomic


def _snapshot(con):
    return tuple(con.execute(
        "SELECT (SELECT value FROM _meta WHERE key='schema_version'), "
        "(SELECT count(*) FROM _file_manifest), (SELECT count(*) FROM persons), "
        "(SELECT count(*) FROM person_computed), (SELECT count(*) FROM search_fts), "
        "(SELECT count(*) FROM visitor_fts)"
    ).fetchone())


def _read(path):
    with closing(db.connect_db(path, read_only=True)) as reader:
        return _snapshot(reader)


def test_fresh_reader_during_rebuild(tmp_path, monkeypatch):
    root, path = _seed_family(tmp_path)
    before = _read(path)
    original = db._recompute_derived
    seen = []

    def observe(con, ont):
        seen.append(_read(path))
        original(con, ont)

    monkeypatch.setattr(db, "_recompute_derived", observe)
    db.sync_db(root, path, force=True)
    assert seen == [before]


def test_failed_force_keeps_last_projection(tmp_path, monkeypatch):
    root, path = _seed_family(tmp_path)
    before = _read(path)

    def fail(*args):
        raise RuntimeError("interrupted rebuild")

    monkeypatch.setattr(db, "_recompute_derived", fail)
    with pytest.raises(RuntimeError, match="interrupted rebuild"):
        main(["--root", root, "--db", path, "sync", "--force"])
    assert _read(path) == before


def _rename(root):
    shard = CanonicalStore(root).person_shard_path("I2")
    people = read_json(shard)
    people["I2"]["full_name"] = "Felix River"
    write_json_atomic(shard, people)


def _name(con):
    return con.execute("SELECT full_name FROM persons WHERE id='I2'").fetchone()[0]


def test_stale_schema_rolls_back_even_after_reasoning(tmp_path, monkeypatch):
    root, path = _seed_family(tmp_path)
    with closing(db.connect_db(path)) as con, con:
        con.execute("UPDATE _meta SET value='old' WHERE key='schema_version'")
        con.execute('CREATE TABLE "old""table"(id)')
        con.execute("CREATE VIEW old_view AS SELECT id FROM persons")
    before = _read(path)
    _rename(root)
    original = reasoner.run_reasoner

    def fail_late(con, **kwargs):
        original(con, **kwargs)
        assert _name(con) == "Felix River"
        raise RuntimeError("after findings")

    with monkeypatch.context() as patch:
        patch.setattr(reasoner, "run_reasoner", fail_late)
        with pytest.raises(RuntimeError, match="after findings"):
            db.sync_db(root, path)
    assert _read(path) == before
    with closing(db.connect_db(path, read_only=True)) as reader:
        assert _name(reader) == "Jan Novák"
        assert reader.execute("SELECT count(*) FROM old_view").fetchone()[0] == 4
    assert db.sync_db(root, path)["full_rebuild"]
    with closing(db.connect_db(path, read_only=True)) as reader:
        assert _name(reader) == "Felix River"
        assert not reader.execute("SELECT name FROM sqlite_master WHERE name LIKE 'old%'").fetchall()
        assert reader.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_open_reader_and_writer_share_the_same_wal(tmp_path):
    root, path = _seed_family(tmp_path)
    with closing(db.connect_db(path)) as writer, closing(db.connect_db(path, read_only=True)) as reader:
        reader.execute("BEGIN")
        before = _snapshot(reader)
        assert _name(reader) == "Jan Novák"
        files = [Path(path + ext) for ext in ("", "-wal", "-shm")]
        identities = [f.stat().st_ino for f in files]
        with workspace_lock(root):
            _rename(root)
            db.sync_db(root, path, force=True)
        assert identities == [f.stat().st_ino for f in files]
        assert _snapshot(reader) == before
        assert _name(reader) == "Jan Novák"
        assert _name(writer) == "Felix River"
        reader.rollback()
        assert _name(reader) == "Felix River"
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def _observe_writer(monkeypatch):
    started = Event()
    original = db.connect_db

    def observe(*args, **kwargs):
        con = original(*args, **kwargs)
        con.set_trace_callback(lambda sql: started.set() if sql == "BEGIN IMMEDIATE" else None)
        return con

    monkeypatch.setattr(db, "connect_db", observe)
    return started


def test_competing_sync_reads_manifest_after_writer_commits(tmp_path, monkeypatch):
    root, path = _seed_family(tmp_path)
    _rename(root)
    with ThreadPoolExecutor(max_workers=1) as pool, closing(db.connect_db(path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        started = _observe_writer(monkeypatch)
        sync = pool.submit(db.sync_db, root, path)
        assert started.wait(10)
        writer.execute("UPDATE _meta SET value='old' WHERE key='schema_version'")
        writer.commit()
        assert sync.result(timeout=10)["full_rebuild"]
        assert _name(writer) == "Felix River"


def test_changed_input_during_force_closes_site_and_retries(tmp_path, monkeypatch, capsys):
    root, path = _seed_family(tmp_path)
    args = ["--root", root, "--db", path, "sync"]
    before = _read(path)
    original = db._recompute_derived

    def restrict(con, ont):
        original(con, ont)
        shard = CanonicalStore(root).person_shard_path("I2")
        people = read_json(shard)
        people["I2"]["privacy"] = "restricted"
        write_json_atomic(shard, people)

    with monkeypatch.context() as patch:
        patch.setattr(db, "_recompute_derived", restrict)
        assert main([*args, "--force"]) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert result.err == "Canonical files changed during sync. Run sync again.\n"
    assert _read(path) == before
    with closing(db.connect_db(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] < 0
        reasoner.run_reasoner(con)
        assert con.execute("PRAGMA user_version").fetchone()[0] < 0
        assert main(args) == 0
        assert json.loads(capsys.readouterr().out)["full_rebuild"]
        assert con.execute("PRAGMA user_version").fetchone()[0] > 0
        assert con.execute("SELECT privacy FROM persons WHERE id='I2'").fetchone()[0] == "restricted"


def test_malformed_edit_stays_pending_until_sync_after_revert(tmp_path):
    root, path = _seed_family(tmp_path)
    before = _read(path)
    shard = Path(CanonicalStore(root).person_shard_path("I2"))
    saved = shard.read_bytes()
    shard.write_bytes(b"{")
    with pytest.raises(json.JSONDecodeError):
        db.sync_db(root, path)
    assert _read(path) == before
    shard.write_bytes(saved)
    with closing(db.connect_db(path, read_only=True)) as reader:
        assert reader.execute("PRAGMA user_version").fetchone()[0] < 0
        assert db.sync_db(root, path)["full_rebuild"]
        assert reader.execute("PRAGMA user_version").fetchone()[0] > 0
    assert _read(path) == before


def test_competing_syncs_apply_a_change_once(tmp_path, monkeypatch):
    root, path = _seed_family(tmp_path)
    _rename(root)
    loading, release = Event(), Event()
    original = db._recompute_derived

    def pause(con, ont):
        loading.set()
        assert release.wait(10)
        original(con, ont)

    monkeypatch.setattr(db, "_recompute_derived", pause)
    with ThreadPoolExecutor(max_workers=2) as pool, closing(db.connect_db(path, read_only=True)) as reader:
        generation = reader.execute("PRAGMA user_version").fetchone()[0]
        first = pool.submit(db.sync_db, root, path, force=True)
        try:
            assert loading.wait(10)
            started = _observe_writer(monkeypatch)
            other = pool.submit(db.sync_db, root, path)
            assert started.wait(10)
        finally:
            release.set()
        assert first.result(timeout=10)["full_rebuild"]
        assert other.result(timeout=10)["changed_files"] == 0
        assert reader.execute("PRAGMA user_version").fetchone()[0] == generation + 1


def test_force_recovers_a_missing_manifest(tmp_path):
    root, path = _seed_family(tmp_path)
    before = _read(path)
    with closing(db.connect_db(path)) as con, con:
        con.execute("DROP TABLE _file_manifest")
    assert db.sync_db(root, path, force=True)["full_rebuild"]
    assert _read(path) == before
