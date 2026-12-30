"""Unified incremental SQLite + FTS5 projection for genealogy-engine.

Single derived database (work/engine.sqlite, pracovni/ in an unmigrated workspace) replacing both databaze.sqlite and rejstrik.sqlite.
Automatically syncs only changed sharded files tracked in _file_manifest.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import sqlite3
from typing import Any, Dict, Iterator, Optional

from .ontology import load_ontology
from .storage import CanonicalStore
from ..database.derived import MAX_KEKULE, recompute_derived as _recompute_derived, store_line as _store_line
from ..database.indexing import refresh_visitor_search as _refresh_visitor_search
from ..database.logs import (
    INTERNAL_LOG_KINDS as _INTERNAL_LOG_KINDS,
    hide_restricted_logs as _hide_restricted_logs,
    person_names as _person_names,
    refresh_log_persons as _refresh_log_persons,
    sync_logs as _sync_logs,
)
from ..database.projection import (
    delete_for_file as _delete_for_file,
    iso_ymd as _iso_ymd,
    load_file_into_db as _load_file_into_db,
    refresh_research_status as _refresh_research_status,
    split_private_records as _split_private_records,
    volume_is_published as _volume_is_published,
)
from ..database.schema import (
    SCHEMA_SQL,
    SCHEMA_VERSION,
    init_schema as _init_schema,
    read_manifest as _read_manifest,
    rebuild_schema as _rebuild_schema,
)
from ..database.search import fts_search


def _sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def default_db_path(root: str) -> str:
    env = os.environ.get("GENEALOGY_ENGINE_DB")
    if env:
        return env
    from .layout import folder
    return os.path.join(folder(os.path.abspath(root), "work"), "engine.sqlite")


def connect_db(db_path: str, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        uri = "file:" + db_path.replace("\\", "/") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        con = sqlite3.connect(db_path, timeout=10.0)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.row_factory = sqlite3.Row
    return con


_SKIP_FINDINGS: contextvars.ContextVar[bool] = contextvars.ContextVar("engine_skip_stored_findings", default=False)
_DEFER_POST_SYNC: contextvars.ContextVar[bool] = contextvars.ContextVar("engine_defer_post_sync", default=False)


@contextlib.contextmanager
def without_stored_findings() -> Iterator[None]:
    """`sync_db` leaves the reasoner's findings and search windows out of the database: for a scratch copy that is
    thrown away. Never use it on a workspace's own database, whose next sync would not restore them."""
    token = _SKIP_FINDINGS.set(True)
    try:
        yield
    finally:
        _SKIP_FINDINGS.reset(token)


@contextlib.contextmanager
def deferred_post_sync(enabled: bool = True) -> Iterator[None]:
    """Tell post-write sync helpers to skip syncing; the caller flushes `sync_db` once for the run."""
    token = _DEFER_POST_SYNC.set(enabled)
    try:
        yield
    finally:
        _DEFER_POST_SYNC.reset(token)


def is_post_sync_deferred() -> bool:
    return _DEFER_POST_SYNC.get()


class SyncInputChanged(RuntimeError):
    """A concurrent canonical edit invalidated the projection. Retry sync."""


def _file_state(store):
    state = {}
    for rel, path, kind in store.iter_canonical_files():
        stat = os.stat(path)
        state[rel] = (path, kind, stat.st_mtime_ns, stat.st_size)
    return state


@contextlib.contextmanager
def _sync_transaction(con, store, force, refresh):
    """Keep the plan and the projection in the same SQLite transaction.

    A negative SQLite user_version fences off the previous projection for
    website readers. Commit it separately so it survives a crash or rollback.
    Recheck everything after releasing the writer lock, even briefly.
    """
    # Callers may already hold the non-reentrant workspace lock.
    con.execute("PRAGMA busy_timeout=30000")
    check_only = not (force or refresh)
    marked = None
    while True:
        con.execute("BEGIN" if check_only else "BEGIN IMMEDIATE")
        generation = con.execute("PRAGMA user_version").fetchone()[0]
        existing = _read_manifest(con)
        try:
            files = _file_state(store)
            dirty = existing is None or files.keys() != existing.keys() or any(
                info[1:] != existing[rel][:3] for rel, info in files.items())
            # Force must detect edits even when size and timestamp survived.
            if force and not dirty and generation >= 0:
                dirty = any(_sha1_file(info[0]) != existing[rel][3] for rel, info in files.items())
        except OSError:
            if not check_only and generation < 0:
                raise
            dirty = True

        # Another sync may have finished while BEGIN IMMEDIATE waited.
        if not (dirty or force or refresh) and generation >= 0:
            yield None
            return
        if check_only:
            con.rollback()
            check_only = False
            continue
        if dirty and generation >= 0:
            marked = ~generation
            con.execute(f"PRAGMA user_version = {marked}")
            con.commit()
            continue

        # A previous interrupted force may have detected a change invisible
        # to stat. Rebuild on recovery, even when the input was reverted.
        rebuild = force or existing is None or (generation < 0 and generation != marked)
        break

    # An unchanged force or refresh can start while the site is still open.
    # If a canonical writer races it, discard the projection but persist the
    # warning before releasing SQLite's writer lock.
    if generation >= 0:
        con.execute("SAVEPOINT projection")
    try:
        yield files, {} if rebuild else existing, rebuild
    finally:
        try:
            unchanged = _file_state(store) == files
        except OSError:
            unchanged = False
        if not unchanged and generation >= 0 and con.in_transaction:
            con.execute("ROLLBACK TO projection")
            con.execute(f"PRAGMA user_version = {~generation}")
            con.commit()
    if not unchanged:
        raise SyncInputChanged("Canonical files changed during sync. Run sync again.")
    _advance_generation(con, synced=True)


def sync_db(root: str, db_path: Optional[str] = None, force: bool = False, refresh: bool = False) -> Dict[str, Any]:
    """Incrementally sync canonical data files in `root` into SQLite `db_path`.

    A change to the graph or volumes runs the reasoner and stores its findings. With `refresh` they are stored even when
    no graph file changed (an edited exception), still in one run.

    Returns summary dict: {db_path, changed_files, deleted_files, total_files, full_rebuild}.
    """
    store = CanonicalStore(root)
    target = db_path or default_db_path(root)
    run_due = refresh and not _SKIP_FINDINGS.get()
    with contextlib.closing(connect_db(target)) as con, con, _sync_transaction(con, store, force, refresh) as inputs:
        if inputs is None:
            total = con.execute("SELECT count(*) FROM _file_manifest").fetchone()[0]
            return {"db_path": target, "changed_files": 0, "deleted_files": 0,
                    "total_files": total, "full_rebuild": False}
        files, existing, full_rebuild = inputs
        proj = store.load_project()
        ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
        if full_rebuild:
            _rebuild_schema(con)

        deleted = [p for p in existing if p not in files]
        changed = []
        for rel, (abs_p, kind, mtime, size) in files.items():
            prev = existing.get(rel)
            if prev and prev[:3] == (kind, mtime, size):
                continue
            sha1 = _sha1_file(abs_p)
            if prev and prev[0] == kind and prev[3] == sha1:
                con.execute(
                    "UPDATE _file_manifest SET mtime_ns=?, size=? WHERE path=?",
                    (mtime, size, rel),
                )
                continue
            changed.append((rel, abs_p, kind, mtime, size, sha1))

        if deleted or changed or full_rebuild:
            # Volume privacy decides which records can support reader facts and override presumed living status.
            graph_kinds = {"project", "persons", "relationships", "events", "records", "volumes", "places",
                           "addresses", "organizations", "documents", "record_links"}
            changed_kinds = {existing[rel][0] for rel in deleted} | {row[2] for row in changed}
            needs_derived = full_rebuild or bool(graph_kinds & changed_kinds)
            persons_changed = full_rebuild or "persons" in changed_kinds
            old_names = _person_names(con) if persons_changed else None
            for rel in deleted:
                if existing[rel][0] != "log":
                    _delete_for_file(con, rel, existing[rel][0])
                con.execute("DELETE FROM _file_manifest WHERE path = ?", (rel,))
            for rel, abs_p, kind, mtime_ns, size, sha1 in changed:
                if kind != "log":  # _sync_logs compares all log files at once
                    _delete_for_file(con, rel, kind)
                    _load_file_into_db(con, rel, abs_p, kind)
                con.execute(
                    "INSERT OR REPLACE INTO _file_manifest(path, kind, mtime_ns, size, sha1) VALUES (?,?,?,?,?)",
                    (rel, kind, mtime_ns, size, sha1),
                )
            if full_rebuild or {"records", "volumes"} & changed_kinds:
                _split_private_records(con)
            if needs_derived:
                _recompute_derived(con, ont)
            if needs_derived or {"branches", "surnames"} & changed_kinds:
                from .branches import recompute
                recompute(con)
            logs_changed = "log" in changed_kinds
            if "research" in changed_kinds:
                _refresh_research_status(con, root)
            changed_logs = _sync_logs(con, root) if logs_changed else set()
            _refresh_visitor_search(con, changed_kinds)
            if persons_changed or logs_changed:
                _refresh_log_persons(con, changed_logs, old_names)
            _hide_restricted_logs(con)
            _store_line(con, root)
            if needs_derived and not _SKIP_FINDINGS.get():
                # Rebuilding person_computed clears the inferred search windows, and a full
                # rebuild also clears the findings, so run the reasoner to restore both. It runs
                # in this transaction, so if it fails the manifest rolls back and the next sync retries.
                from .reasoner import run_reasoner
                run_reasoner(con, ont=ont, write_results=True)
                run_due = False
        if run_due:
            from .reasoner import run_reasoner
            run_reasoner(con, ont=ont, write_results=True)

        return {
            "db_path": target,
            "changed_files": len(changed),
            "deleted_files": len(deleted),
            "total_files": len(files),
            "full_rebuild": full_rebuild,
        }


def _advance_generation(con, *, synced):
    generation = con.execute("PRAGMA user_version").fetchone()[0]
    if generation < 0:
        if not synced:
            return  # Only a successful sync can reopen the site.
        generation = ~generation
    con.execute(f"PRAGMA user_version = {generation % 2147483647 + 1}")
