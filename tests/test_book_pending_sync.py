"""Website books must not use a projection that sync has marked pending."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.core import book_library as library, db, scratch_snapshot  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402
from engine.core.storage import CanonicalStore, read_json, write_json_atomic  # noqa: E402


@pytest.fixture
def published(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    init_workspace(str(root), project_id="vale", name="Vale", locale="en", root_name="Anne Vale", build_db=False)
    path = tmp_path / "engine.sqlite"
    db.sync_db(str(root), str(path))
    rendered = []

    def render(job, press):
        _, _, dest, slug, edition = job
        rendered.append(edition)
        dest.write_bytes(b"%PDF-")
        return {"slug": slug, "edition": edition, "file": dest.name, "sources": []}

    monkeypatch.setattr(library, "_maker", lambda: None)
    monkeypatch.setattr(library, "_render", render)
    assert library.publish(root, path, jobs=1)
    assert not library.publish(root, path, jobs=1)
    rendered.clear()
    return root, path, rendered


def _library(path):
    books = path.parent / "books"
    return {p.relative_to(books): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in (books, *books.rglob("*"))}


def _fail_sync(root, path, monkeypatch):
    shard = CanonicalStore(str(root)).person_shard_path("I1")
    people = read_json(shard)
    people["I1"]["privacy"] = "restricted"
    write_json_atomic(shard, people)

    def interrupt(*args):
        raise RuntimeError("interrupted sync")

    with monkeypatch.context() as patch:
        patch.setattr(db, "_recompute_derived", interrupt)
        with pytest.raises(RuntimeError, match="interrupted sync"):
            db.sync_db(str(root), str(path))
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] < 0
        assert con.execute("SELECT privacy FROM persons WHERE id='I1'").fetchone()[0] != "restricted"


@pytest.mark.parametrize("force", [False, True])
def test_failed_sync_blocks_even_current_books_until_recovery(published, monkeypatch, force):
    root, path, rendered = published
    before = _library(path)
    _fail_sync(root, path, monkeypatch)
    with pytest.raises(RuntimeError, match="Run sync"):
        library.publish(root, path, jobs=1, force=force)
    assert not rendered
    assert _library(path) == before

    assert db.sync_db(str(root), str(path))["full_rebuild"]
    assert library.publish(root, path, jobs=1)
    catalog = json.loads((path.parent / "books" / "catalog.json").read_text(encoding="utf-8"))
    assert "I1" not in catalog["guard"]["living"]
    assert "I1" not in catalog["guard"]["people"]
    assert not library.publish(root, path, jobs=1)


def test_sync_marks_pending_while_checking_current_books(published, monkeypatch):
    root, path, rendered = published
    before = _library(path)
    check = library.guard_problem

    def race(*args):
        with closing(sqlite3.connect(path, timeout=0)) as writer:
            writer.execute("PRAGMA user_version = -1")
        return check(*args)

    monkeypatch.setattr(library, "guard_problem", race)
    with pytest.raises(RuntimeError, match="Run sync"):
        library.publish(root, path, jobs=1)
    assert not rendered
    assert _library(path) == before


def test_pending_snapshot_is_rejected_even_if_live_sync_finishes(published, monkeypatch):
    root, path, rendered = published
    before = _library(path)

    def recover_during_backup(source, target):
        _fail_sync(root, path, monkeypatch)
        scratch_snapshot.snapshot_db(source, target)
        assert db.sync_db(str(root), source)["full_rebuild"]

    monkeypatch.setattr(library, "snapshot_db", recover_during_backup)
    with pytest.raises(RuntimeError, match="Run sync"):
        library.publish(root, path, jobs=1, force=True)
    assert not rendered
    assert _library(path) == before


def test_sync_fails_during_rendering(published, monkeypatch):
    root, path, rendered = published
    before = _library(path)
    render = library._render

    def withdraw(job, press):
        _fail_sync(root, path, monkeypatch)
        return render(job, press)

    monkeypatch.setattr(library, "_render", withdraw)
    with pytest.raises(RuntimeError, match="Run sync"):
        library.publish(root, path, jobs=1, force=True)
    assert rendered
    assert _library(path) == before


def test_pending_sync_still_holds_writer_lock_after_rendering(published, monkeypatch):
    root, path, _ = published
    before = _library(path)
    render = library._render

    def begin_rebuild(job, press):
        writer.execute("PRAGMA user_version = -1")
        writer.execute("BEGIN IMMEDIATE")
        return render(job, press)

    monkeypatch.setattr(library, "_render", begin_rebuild)
    with closing(sqlite3.connect(path)) as writer:
        with pytest.raises(RuntimeError, match="Run sync"):
            library.publish(root, path, jobs=1, force=True)
        assert writer.in_transaction
    assert _library(path) == before


def test_sync_cannot_mark_pending_between_guard_and_catalog_replace(published, monkeypatch):
    root, path, _ = published
    replace = Path.replace
    attempts = []

    def race(source, target):
        if target == path.parent / "books" / "catalog.json":
            with closing(sqlite3.connect(path, timeout=0)) as writer:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    writer.execute("PRAGMA user_version = -1")
                attempts.append(target)
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", race)
    assert library.publish(root, path, jobs=1, force=True)
    assert len(attempts) == 1
    with closing(sqlite3.connect(path, timeout=0)) as writer:
        writer.execute("PRAGMA user_version = -1")


def test_busy_backup_aborts_and_discards_staging(published, monkeypatch):
    root, path, rendered = published
    before = _library(path)

    def busy_backup(source, target):
        with closing(sqlite3.connect(source)) as writer:
            writer.execute("PRAGMA journal_mode=DELETE")
            writer.execute("BEGIN EXCLUSIVE")
            scratch_snapshot.snapshot_db(source, target)

    monkeypatch.setattr(scratch_snapshot, "_BUSY_TIMEOUT", 0)
    monkeypatch.setattr(library, "snapshot_db", busy_backup)
    with pytest.raises(sqlite3.OperationalError, match="busy|locked"):
        library.publish(root, path, jobs=1, force=True)
    assert not rendered
    assert _library(path) == before


def test_legacy_generation_zero_is_usable(published):
    root, path, _ = published
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA user_version = 0")
    assert not library.publish(root, path, jobs=1)
    assert library.publish(root, path, jobs=1, force=True)
