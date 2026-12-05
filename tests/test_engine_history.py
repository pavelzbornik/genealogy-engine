"""Research history is derived from canonical log entries.

The legacy rows fed to `migrate_history_rows` and the counter keys of `coverage_history` (`pokusy`, `bez_nalezu`,
`mozne_zminky`) are the engine's Czech data contract and are kept as they are. Log texts that mention
"Anny Nové" check that a declined Czech name still finds Anna Nová.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import engine.core.writer as writer
from engine.core.coverage import coverage_history
from engine.core.db import connect_db, sync_db
from engine.core.history import migrate_history_rows
from engine.core.storage import CanonicalStore, append_jsonl
from test_engine_bridges import _seed_family

CLI = [sys.executable, "-I", "-X", "utf8", os.path.join(ROOT, "cli.py")]

LEGACY_ROWS = [
    {"id": "a", "soubor": "research_log.md", "radek": 3, "vysledek": "bez_nalezu", "stejny_pokus": None},
    {"id": "b", "soubor": "hledani.json", "radek": 1, "vysledek": "nalezeno_jinde", "stejny_pokus": "a"},
]
LEGACY_LINKS = [
    {"id": "a", "gid": "@I2@", "role": "hledana", "jak": "cislo"},
    {"id": "b", "gid": "@I2@", "role": "hledana", "jak": "cislo"},
    {"id": "a", "gid": "@I3@", "role": "mozna_zminka", "jak": "jmeno"},
]
GID_TO_PID = {"@I2@": "I2", "@I3@": "I3"}


def _history(db_path):
    con = connect_db(db_path, read_only=True)
    try:
        return coverage_history(con)
    finally:
        con.close()


def test_migration_preserves_search_role_and_same_attempt():
    entries = migrate_history_rows(LEGACY_ROWS, LEGACY_LINKS, GID_TO_PID)
    assert entries[0]["outcome"] == "not_found"
    assert entries[1]["same_attempt"] == "a"
    assert entries[0]["persons"] == [{"id": "I2", "role": "searched", "how": "id"},
                                     {"id": "I3", "role": "mentioned", "how": "name"}]


def test_migrated_history_counts_match_legacy_rows(tmp_path):
    root, db_path = _seed_family(tmp_path)
    for row in migrate_history_rows(LEGACY_ROWS, LEGACY_LINKS, GID_TO_PID):
        append_jsonl(CanonicalStore(root).log_month_path("legacy"), row)
    sync_db(root, db_path=db_path)
    history = _history(db_path)
    assert history["I2"] == {"pokusy": 1, "bez_nalezu": 1, "mozne_zminky": 0}
    assert history["I3"] == {"pokusy": 0, "bez_nalezu": 0, "mozne_zminky": 1}


def test_log_add_updates_history_deduplicates_and_finds_names(tmp_path):
    root, db_path = _seed_family(tmp_path)
    entry = tmp_path / "entry.json"
    entry.write_text(json.dumps({"id": "a", "text": "Searched for Anny Nové"}), encoding="utf-8")
    cmd = CLI + ["--root", root, "log", "add", str(entry), "--person", "I2:searched", "--outcome", "not_found"]
    subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8")
    entry.write_text(json.dumps({"id": "b", "text": "Follow-up"}), encoding="utf-8")
    subprocess.run(cmd + ["--same-attempt", "a"], check=True, capture_output=True, text=True, encoding="utf-8")
    history = _history(db_path)
    assert history["I2"]["pokusy"] == history["I2"]["bez_nalezu"] == 1
    assert history["I3"]["mozne_zminky"] == 1


def test_same_attempt_chain_counts_as_one_attempt(tmp_path):
    root, db_path = _seed_family(tmp_path)
    searched = [{"id": "I2", "role": "searched", "how": "id"}]
    writer.append_search_log(root, {"id": "a", "text": "x", "persons": searched, "outcome": "not_found"},
                             db_path=db_path)
    writer.append_search_log(root, {"id": "b", "text": "x", "persons": searched, "outcome": "not_found",
                                    "same_attempt": "a"}, db_path=db_path)
    result = writer.append_search_log(root, {"id": "c", "text": "x", "persons": searched,
                                             "outcome": "not_found", "same_attempt": "b"}, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT same_attempt FROM search_log WHERE id='c'").fetchone()[0] == "a"
        assert coverage_history(con)["I2"]["pokusy"] == 1
    finally:
        con.close()
    assert result["id"] == "c"


def test_explicit_person_match_prevents_name_only_duplicate(tmp_path):
    root, db_path = _seed_family(tmp_path)
    row = {"id": "explicit", "text": "Searched for Anny Nové", "outcome": "not_found",
           "persons": [{"id": "I3", "role": "searched", "how": "id"}]}
    append_jsonl(CanonicalStore(root).log_month_path("2026-12"), row)
    sync_db(root, db_path=db_path)
    assert _history(db_path)["I3"] == {"pokusy": 1, "bez_nalezu": 1, "mozne_zminky": 0}


@pytest.mark.parametrize("entry,extra", [
    ({"id": "existing", "text": "duplicate"}, []),
    ({"id": "new", "text": "broken link"}, ["--same-attempt", "missing"]),
])
def test_log_add_rejects_duplicate_id_and_missing_attempt(tmp_path, entry, extra):
    root, _ = _seed_family(tmp_path)
    path = CanonicalStore(root).log_month_path("2026-01")
    append_jsonl(path, {"id": "existing", "text": "original"})
    with open(path, "rb") as f:
        original = f.read()
    payload = tmp_path / "entry.json"
    payload.write_text(json.dumps(entry), encoding="utf-8")
    cmd = CLI + ["--root", root, "log", "add", str(payload), "--person", "I2", "--outcome", "not_found"] + extra
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0
    with open(path, "rb") as f:
        assert f.read() == original


def test_log_add_rejects_malformed_person_without_traceback(tmp_path):
    root, _ = _seed_family(tmp_path)
    payload = tmp_path / "entry.json"
    payload.write_text(json.dumps({"persons": ["I2"], "outcome": "not_found"}), encoding="utf-8")
    result = subprocess.run(CLI + ["--root", root, "log", "add", str(payload)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0 and "Traceback" not in result.stderr


def test_log_writer_validates_person_under_workspace_lock(tmp_path, monkeypatch):
    root, _ = _seed_family(tmp_path)
    active = {"locked": False}
    real_lock = writer.workspace_lock
    real_sync = writer.sync_db

    @contextlib.contextmanager
    def tracked_lock(path):
        with real_lock(path):
            active["locked"] = True
            try:
                yield
            finally:
                active["locked"] = False

    def tracked_sync(*args, **kwargs):
        assert active["locked"]
        return real_sync(*args, **kwargs)

    monkeypatch.setattr(writer, "workspace_lock", tracked_lock)
    monkeypatch.setattr(writer, "sync_db", tracked_sync)
    with pytest.raises(ValueError, match="unknown person"):
        writer.append_search_log(root, {"persons": [{"id": "missing", "role": "searched", "how": "id"}],
                                        "outcome": "not_found"})


@pytest.mark.parametrize("options", [
    ["--person", "missing", "--outcome", "not_found"],
    ["--person", "I2", "--outcome", "unknown"],
    ["--outcome", "not_found"],
    ["--person", "I2"],
])
def test_log_add_rejects_invalid_search_without_writing(tmp_path, options):
    root, _ = _seed_family(tmp_path)
    entry = tmp_path / "entry.json"
    entry.write_text(json.dumps({"text": "Attempt"}), encoding="utf-8")
    result = subprocess.run(CLI + ["--root", root, "log", "add", str(entry)] + options,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0
    assert not list((tmp_path / "data" / "log").glob("*.jsonl"))
