"""Standalone check and coverage writes must stay consistent with sync."""
import sqlite3
from contextlib import closing

import pytest

from test_engine_bridges import _seed_family
from engine.core import db, reasoner
from engine.core.calendars import parse_date
from engine.core.storage import CanonicalStore, read_json, write_json_atomic


@pytest.fixture
def family(tmp_path):
    root, path = _seed_family(tmp_path)
    shard = CanonicalStore(root).event_shard_path({"volume_id": "v1"})
    events = read_json(shard)
    events["ev_jan_b"]["participants"][0]["recorded"] = {"given": "Sylvester"}
    write_json_atomic(shard, events)
    db.sync_db(root, path)
    return root, path


def _generation(con):
    return con.execute("PRAGMA user_version").fetchone()[0]


def _projection(con):
    window = con.execute(
        "SELECT est_birth_max FROM person_computed WHERE person_id='I2'"
    ).fetchone()[0]
    evidence = con.execute(
        "SELECT message, explanation_chain_json FROM reasoner_findings WHERE rule_id='cross_record_name'"
    ).fetchone()
    assert evidence is not None
    return window, " ".join(evidence)


def _no_wait(path):
    # Sync normally waits up to 30 seconds. Return SQLITE_BUSY immediately
    # so we can retry after the paused reasoner releases its transaction.
    con = db.connect_db(path)
    con.execute("PRAGMA busy_timeout=0")

    def authorize(action, name, value, database, source):
        if action == sqlite3.SQLITE_PRAGMA and name == "busy_timeout":
            return sqlite3.SQLITE_IGNORE
        return sqlite3.SQLITE_OK

    con.set_authorizer(authorize)
    return con


def _change_evidence(root):
    store = CanonicalStore(root)
    shard = store.event_shard_path({"volume_id": "v1"})
    events = read_json(shard)
    events["ev_jan_b"]["date"] = parse_date("1950")
    write_json_atomic(shard, events)
    volumes = read_json(store.volumes_path())
    volumes["v1"]["portal"] = "family"
    write_json_atomic(store.volumes_path(), volumes)


@pytest.mark.parametrize("main_only", [False, True], ids=["check", "coverage"])
def test_standalone_write_cannot_restore_superseded_evidence(family, monkeypatch, main_only):
    root, path = family
    original = reasoner.person_conflicts
    synced = None

    def overlap(con, ont, scope):
        nonlocal synced
        conflicts = original(con, ont, scope)
        if con is not standalone:
            return conflicts
        # The reasoner has computed the windows and read the private record ids.
        _change_evidence(root)
        with monkeypatch.context() as patch:
            writer = _no_wait(path)
            patch.setattr(db, "connect_db", lambda target: writer)
            try:
                db.sync_db(root, path)
            except sqlite3.OperationalError as exc:
                if str(exc) != "database is locked":
                    raise
            else:
                synced = _projection(standalone)
        return conflicts

    monkeypatch.setattr(reasoner, "person_conflicts", overlap)
    with closing(db.connect_db(path)) as standalone:
        window, evidence = _projection(standalone)
        assert window == 1955 and "Sylvester" in evidence
        reasoner.run_reasoner(standalone, write_results=True, only_main_component=main_only)
        if synced is None:
            db.sync_db(root, path)
            synced = _projection(standalone)
        window, evidence = synced
        assert window == 1950 and "private record" in evidence
        assert "Sylvester" not in evidence and "rec_bapt_jan" not in evidence
        assert _projection(standalone) == synced


def test_caller_owns_transaction_and_generation(family):
    _, path = family
    with closing(db.connect_db(path)) as con, closing(db.connect_db(path, read_only=True)) as reader:
        generation = _generation(con)
        before = _projection(con)
        con.execute("BEGIN IMMEDIATE")
        con.execute("UPDATE events SET year=1950 WHERE id='ev_jan_b'")
        con.execute("UPDATE records SET private=1")
        reasoner.run_reasoner(con)
        assert con.in_transaction
        assert _generation(con) == generation
        window, evidence = _projection(con)
        assert window == 1950 and "private record" in evidence
        assert _projection(reader) == before
        con.rollback()
        assert _projection(con) == before


def test_standalone_failure_rolls_back_results_and_generation(family, monkeypatch):
    _, path = family
    advance = db._advance_generation

    def fail(con, *, synced):
        advance(con, synced=synced)
        window, evidence = _projection(con)
        assert window == 1950 and "private record" in evidence
        raise RuntimeError("after generation update")

    monkeypatch.setattr(db, "_advance_generation", fail)
    with closing(db.connect_db(path)) as con:
        generation = _generation(con)
        before = _projection(con)
        con.execute("UPDATE events SET year=1950 WHERE id='ev_jan_b'")
        con.execute("UPDATE records SET private=1")
        con.commit()
        with pytest.raises(RuntimeError, match="after generation update"):
            reasoner.run_reasoner(con)
        assert not con.in_transaction
        assert _generation(con) == generation
        assert _projection(con) == before


def test_read_only_and_standalone_generations(family):
    _, path = family
    with closing(db.connect_db(path)) as con, closing(db.connect_db(path, read_only=True)) as reader:
        generation = _generation(reader)
        con.execute("BEGIN IMMEDIATE")
        report = reasoner.run_reasoner(reader, write_results=False)
        assert not reader.in_transaction
        assert _generation(reader) == generation
        con.rollback()
        assert reasoner.run_reasoner(con) == report
        assert not con.in_transaction
        assert _generation(reader) == generation + 1
        con.execute(f"PRAGMA user_version = {~(generation + 1)}")
        reasoner.run_reasoner(con)
        assert _generation(reader) == ~(generation + 1)
