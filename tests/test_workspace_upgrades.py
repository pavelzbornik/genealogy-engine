"""Exercise both workspace migrations on copies of the same invented family."""
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core import migrate
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.research import set_request
from engine.core.restricted import hidden_ids
from test_incremental_sync import _dump
from test_migrate import git, snapshot

FIXTURES = ROOT / "tests" / "fixtures" / "upgrades"


def _run(module, *args, succeeds=True):
    result = subprocess.run([sys.executable, "-B", "-m", module, *args], cwd=ROOT,
                            capture_output=True, encoding="utf-8")
    if not succeeds:
        assert result.returncode != 0
        return result.stderr
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _canonical(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in [root / "project.json", *root.joinpath("data").rglob("*")] if p.is_file()}


def _check_family(root):
    with closing(connect_db(default_db_path(root), read_only=True)) as db:
        def rows(sql):
            return {tuple(row) for row in db.execute(sql)}

        assert rows("SELECT id, living_override FROM persons") == {("I7", 1), ("I8", 0)}
        assert rows("SELECT legacy_id FROM person_legacy_ids WHERE person_id='I7'") == {
            ("@I7@",), ("@I42@",), ("k:1",)}
        assert rows("SELECT from_person_id, to_person_id, role FROM relationships") == {("I8", "I7", "father")}
        assert rows("SELECT e.kind, p.person_id, x.record_id FROM events e "
                    "JOIN event_participants p ON p.event_id=e.id JOIN event_evidence x ON x.event_id=e.id") == {
                        ("birth", "I8", "r1")}
        assert rows("SELECT person_id, record_id FROM legacy_record_links") == {("I7", "r1")}
        assert rows("SELECT person_id, record_id FROM person_records") == {("I8", "r1"), ("I7", "r1")}
        assert rows("SELECT id, volume_id, private, summary FROM records") == {("r1", "v1", 1, "")}
        assert rows("SELECT record_id, summary FROM private_record_texts") == {("r1", "Note in the margin")}
        assert rows("SELECT id, public_flag FROM research_items") == {("q1", 0)}
        assert rows("SELECT item_id, person_id FROM research_item_persons") == {("q1", "I7")}
        assert rows("SELECT log_id, person_id, role FROM search_log_persons") == {("attempt", "I7", "searched")}
        assert rows("SELECT id, outcome FROM search_log WHERE id='attempt'") == {("attempt", "found")}


def _upgrade(root):
    before = _canonical(root)
    _check_family(root)
    plan = _run("engine", "--root", root, "migrate", "--dry-run")
    assert plan["steps"] and _canonical(root) == before
    assert _run("engine", "--root", root, "migrate")["steps"] == plan["steps"]
    after = _canonical(root)
    assert json.loads(after["project.json"]) == dict(json.loads(before["project.json"]), layout="english")
    assert after["data/news.md"] == before["data/novinky.md"]
    volumes = json.loads(before["data/volumes.json"])
    volumes["v1"]["scans"] = volumes["v1"].pop("snimku")
    assert json.loads(after["data/volumes.json"]) == volumes
    assert _run("engine", "--root", root, "migrate")["already_migrated"]
    result = _run("engine", "--root", root, "sync")
    assert not result["full_rebuild"] and result["changed_files"] > 0 and result["deleted_files"] == 1
    _check_family(root)
    db = default_db_path(root)
    assert sync_db(root)["changed_files"] == 0
    incremental = _dump(db)
    assert _run("engine", "--root", root, "sync", "--force")["full_rebuild"]
    assert _dump(db) == incremental
    assert _canonical(root) == after
    return after


def test_legacy_converter_recovers_into_a_fresh_target_then_upgrades(tmp_path):
    source = shutil.copytree(FIXTURES / "rodokmen", tmp_path / "source")
    original = snapshot(source)
    convert = ("engine.migrate_v1", "--src", source, "--dst")
    assert "Refusing in-place" in _run(*convert, source, succeeds=False)
    broken = shutil.copytree(source, tmp_path / "broken")
    (broken / "data" / "zaznamy.json").write_bytes(b"[{}]")
    assert "klic" in _run("engine.migrate_v1", "--src", broken, "--dst", tmp_path / "partial", succeeds=False)
    assert (tmp_path / "partial" / "project.json").exists()

    root = tmp_path / "converted"
    assert _run(*convert, root)["counts"]["search_log"] == 1
    repeat = tmp_path / "repeat"
    _run(*convert, repeat)
    assert snapshot(source) == original
    assert _canonical(root) == _canonical(repeat)
    before = _canonical(root)
    assert json.loads(before["project.json"])["root_person_id"] == "I7"
    assert json.loads(before["data/persons/c.json"])["I7"]["notes"] == "Check the family copy."
    assert json.loads(before["data/log/legacy.jsonl"])["text"] == "Entry found"
    after = _upgrade(root)
    for path in before.keys() - {"project.json", "data/volumes.json", "data/novinky.md"}:
        assert after[path] == before[path], path


def test_czech_restore_retry_and_restrictions(tmp_path, monkeypatch):
    root = shutil.copytree(FIXTURES / "czech", tmp_path / "workspace")
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Original workspace")
    sync_db(root)
    before = snapshot(root)
    write = migrate._write_text

    def interrupt(path, text):
        if Path(path).name == "CHANGELOG.md":
            raise OSError("disk full")
        write(path, text)

    with monkeypatch.context() as patch:
        patch.setattr(migrate, "_write_text", interrupt)
        with pytest.raises(ValueError, match="disk full.*git restore"):
            migrate.migrate_workspace(str(root))
    git(root, "restore", "--source=HEAD", "--staged", "--worktree", "--", ".")
    (root / "work").rename(root / "pracovni")
    assert snapshot(root) == before

    old = _canonical(root)
    after = _upgrade(root)
    for path in old.keys() - {"project.json", "data/volumes.json", "data/novinky.md", "data/fary.json"}:
        expected = old[path]
        if path in ("data/records/v1.json", "data/documents.json"):
            expected = expected.replace(b"zdroje/", b"sources/").replace(b"dokumenty/", b"documents/")
            assert json.loads(after[path]) == json.loads(expected)
        else:
            assert after[path] == expected, path
    assert json.loads(after["data/parishes.json"]) == {
        "Brook": {"parish": "Brook", "books": [{"number": "1", "kinds": {"B": [1880, 1890]}}]}}
    with closing(connect_db(default_db_path(root), read_only=True)) as db:
        hidden = hidden_ids(db)
        assert db.execute("SELECT privacy FROM persons WHERE id='I7'").fetchone()[0] == "restricted"
        assert hidden.persons == {"I7"} and hidden.events == {"e1"} and hidden.blank_records == {"r1"}
        assert hidden.search_log == {"attempt"} and hidden.research_items == {"q1"}
        assert not db.execute("SELECT id FROM documents").fetchall()
        assert {r[0] for r in db.execute("SELECT entity_id FROM visitor_fts WHERE entity_type='log'")} == {"open"}

    # The first edit converts just the edited list to an ID-keyed registry.
    set_request(root, "req1", {"title": "Check the first page"})
    requests = "data/research/requests.json"
    edited = _canonical(root)
    assert edited == {**after, requests: edited[requests]}
    assert json.loads(edited[requests]) == {
        "req1": dict(json.loads(after[requests])[0], title="Check the first page")}


def test_english_workspace_rebuilds_an_old_database_without_rewriting_data(tmp_path):
    root = shutil.copytree(FIXTURES / "english", tmp_path / "workspace")
    before = _canonical(root)
    db = root / "work" / "engine.sqlite"
    db.parent.mkdir()
    with closing(sqlite3.connect(db)) as con:
        con.executescript("""
            CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO _meta VALUES ('schema_version', '1.3.40');
            CREATE TABLE obsolete(id TEXT);
        """)
    assert _run("engine", "--root", root, "migrate")["already_migrated"]
    assert _run("engine", "--root", root, "sync")["full_rebuild"]
    assert not sync_db(root)["full_rebuild"]
    with closing(connect_db(str(db), read_only=True)) as con:
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='obsolete'").fetchall()
        assert hidden_ids(con).search_log == {"attempt"}
        assert hidden_ids(con).research_items == {"q1"}
    fresh = str(tmp_path / "fresh.sqlite")
    sync_db(root, fresh, force=True)
    assert _dump(str(db)) == _dump(fresh)
    assert _canonical(root) == before
