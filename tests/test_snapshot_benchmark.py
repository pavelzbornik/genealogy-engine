"""Small functional checks only. The large snapshot benchmark is opt-in."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import benchmark_scratch_snapshots as bench


def test_tiny_benchmark_is_isolated(tmp_path):
    outside = tmp_path / "outside.sqlite"
    env = dict(os.environ, TMPDIR=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path),
               GENEALOGY_ENGINE_DB=str(outside))
    result = subprocess.run(
        [sys.executable, "-B", bench.__file__, "--people", "4", "--pairs", "2"],
        capture_output=True, text=True, env=env, timeout=60, check=True,
    )
    report = json.loads(result.stdout)
    assert not list(tmp_path.iterdir())
    assert report["rows"].items() >= {
        "persons": 4, "relationships": 2, "events": 4, "event_participants": 4,
        "event_evidence": 4, "records": 4,
    }.items()
    assert report["rows"]["search_fts"] >= 4
    assert report["rows"]["visitor_fts"] >= 4
    assert report["wal_generation"] == report["closed_generation"] + 1
    assert report["database_bytes"] == report["scratch_bytes"] > 0
    assert report["wal_bytes"] > 0
    for name in ("copy", "backup", "wal", "validation", "paired_delta"):
        times = report["ms"][name]
        assert len(times["samples"]) == 2
        assert times["min"] <= times["median"] <= times["max"]


@pytest.mark.parametrize("damage", ["generation", "rows", "integrity", "source"])
def test_bad_copy_fails_and_cleans_up(tmp_path, monkeypatch, damage):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    snapshot = bench.snapshot_db

    def broken(source, target):
        assert tmp_path in Path(target).parents
        snapshot(source, target)
        if damage == "integrity":
            with open(target, "r+b") as output:
                output.write(b"bad database")
            return
        with closing(sqlite3.connect(source if damage == "source" else target)) as db:
            if damage == "rows":
                db.execute("DELETE FROM records")
            elif damage == "source":
                db.execute("UPDATE persons SET surname='Changed'")
            else:
                db.execute("PRAGMA user_version=0")
            db.commit()

    monkeypatch.setattr(bench, "snapshot_db", broken)
    with pytest.raises((RuntimeError, sqlite3.DatabaseError)):
        bench.measure(4, 1)
    assert not list(tmp_path.iterdir())


def test_disk_budget_checked_before_build(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(bench.shutil, "disk_usage", lambda path: SimpleNamespace(free=0))
    with pytest.raises(RuntimeError, match="free"):
        bench.measure(4, 1)
    assert not list(tmp_path.iterdir())


def test_stale_wal_marker_fails_even_with_right_generation_and_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    snapshot = bench.snapshot_db

    def stale(source, target):
        snapshot(source, target)
        with closing(sqlite3.connect(target)) as db:
            db.execute("UPDATE persons SET notes='' WHERE id='I1' AND notes='committed'")
            db.commit()

    monkeypatch.setattr(bench, "snapshot_db", stale)
    with pytest.raises(RuntimeError, match="marker"):
        bench.measure(4, 1)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("extra", [["--people", "100001"], ["--pairs", "11"], ["--db", "other.sqlite"]])
def test_command_rejects_excess_work_and_external_database(monkeypatch, extra):
    monkeypatch.setattr(sys, "argv", ["benchmark", "--people", "4", *extra])
    with pytest.raises(SystemExit) as exc:
        bench.main()
    assert exc.value.code == 2
