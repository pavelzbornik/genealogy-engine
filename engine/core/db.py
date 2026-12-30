"""Unified incremental SQLite + FTS5 projection for genealogy-engine.

Single derived database (work/engine.sqlite, pracovni/ in an unmigrated workspace) replacing both databaze.sqlite and rejstrik.sqlite.
Automatically syncs only changed sharded files tracked in _file_manifest.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .ontology import load_ontology
from .storage import CanonicalStore
from ..database.derived import MAX_KEKULE, recompute_derived as _recompute_derived, store_line as _store_line
from ..database.indexing import fold_search as _fold_search, refresh_visitor_search as _refresh_visitor_search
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
            graph_kinds = {"project", "persons", "relationships", "events", "records", "places", "addresses", "organizations", "documents", "record_links"}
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
            # Volume kind, title and portal affect register checks even if privacy stays the same.
            if (needs_derived or "volumes" in changed_kinds) and not _SKIP_FINDINGS.get():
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


_FTS_UNSAFE_RE = re.compile(r"[^\w*]")
_FTS_TOKEN_RE = re.compile(r'"[^"]*"|\S+')


def _sanitize_fts_query(folded: str) -> str:
    """Escape FTS5 operator characters (such as `-` in IDs like `voda-vojtech`) without breaking phrases or prefixes."""
    out: List[str] = []
    for m in _FTS_TOKEN_RE.finditer(folded):
        tok = m.group(0)
        if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            out.append(tok)
        elif tok in ("AND", "OR", "NOT"):
            out.append(tok)
        elif _FTS_UNSAFE_RE.search(tok):
            escaped = tok.replace('"', '""')
            out.append(f'"{escaped}"')
        else:
            out.append(tok)
    return " ".join(out)


_ELISION_RE = re.compile(r"^(?:qu|[cdjlmnst])['’](?=\w)")
# Words too common to find an entry by, folded as `_fold_search(...).lower()` leaves them.
_COMMON_WORDS = frozenset(
    "a about an and are as at by did do for from had has have in is it of on or that the their to was we were what "
    "when where which who with "
    "au aux avec ce ces dans de des du elle en est et il la le les leur ou où par pour qui sa ses son sur un une "
    "aby ale asi co do i je jeho její jen k ke kde kdo na nebo o od po pro při s se si u v ve z za ze že "
    "am auf aus bei das dem den der die ein eine einer im ist mit oder und vom von war wer wo zu zum zur "
    "al che con da dei del della di e gli il nel nella per una uno "
    "ad cum et ex".split())


def _any_word_query(folded: str) -> str:
    """The query's words joined by OR, without the common ones; empty when fewer than two words were asked for.
    Phrases, dates and IDs stay whole."""
    tokens = _FTS_TOKEN_RE.findall(folded)
    words = [_ELISION_RE.sub("", tok).strip(".,;:!?()") for tok in tokens]
    words = [w for w in words if re.search(r"\w", w) and w not in _COMMON_WORDS]
    if len(tokens) < 2:
        return ""
    return " OR ".join(dict.fromkeys(_sanitize_fts_query(w) for w in words))


def _original_snippet(snippet, body, original):
    # Locate FTS5's window, then carry its highlight markers over the original letters.
    if original:
        plain = snippet.translate({1: None, 2: None, 3: None})
        start = body.find(plain)
        if start >= 0:
            pos = 0
            letters = {}
            for letter in original:
                if pos >= start + len(plain):
                    break
                if pos >= start:
                    letters[pos] = letter
                pos += 2 if letter in "ßẞ" else 1
            offsets = iter(range(start, start + len(plain)))
            snippet = "".join(c if c in "\x01\x02\x03" else letters.get(next(offsets), "") for c in snippet)
    return snippet.translate({1: "[", 2: "]", 3: "…"})


_SEARCH_PAGE = 20


def _mix_search_types(rows: List[sqlite3.Row]) -> List[sqlite3.Row]:
    """Give each type up to two places before repeats, within the first page by rank."""
    counts = Counter()
    first, rest = [], []
    for row in rows[:_SEARCH_PAGE]:
        kind = row["entity_type"]
        counts[kind] += 1
        if counts[kind] <= 2:
            first.append(row)
        else:
            rest.append(row)
    return first + rest + rows[_SEARCH_PAGE:]


def fts_search(con: sqlite3.Connection, query: str, entity_type: Optional[str] = None, limit: int = _SEARCH_PAGE) -> List[Dict[str, Any]]:
    """Diacritic-insensitive fulltext search across persons, records, log, stories, and research.

    Include marked partial matches when nothing matches in full. Without a type
    filter, also show them after stories if only stories contain every word."""
    folded = _fold_search(query).lower().strip()
    if not folded or limit == 0:
        return []
    safe_query = _sanitize_fts_query(folded)
    sql = (
        """SELECT entity_type, entity_id, title, original, CASE WHEN original IS NOT NULL THEN body END AS body,
                  snippet(search_fts, 4, char(1), char(2), char(3), 20) AS snippet
           FROM search_fts WHERE search_fts MATCH ?"""
    )

    def rows(match: str, count: int, *, skip_stories: bool = False) -> List[sqlite3.Row]:
        query_sql = sql
        params = [match]
        if entity_type:
            query_sql += " AND entity_type = ?"
            params.append(entity_type)
        elif skip_stories:
            query_sql += " AND entity_type != 'story'"
        return con.execute(query_sql + " ORDER BY rank LIMIT ?", (*params, count)).fetchall()

    try:
        results = [dict(r) for r in rows(safe_query, limit)]
    except sqlite3.OperationalError:
        results = [dict(r) for r in rows('"' + folded.replace('"', '""') + '"', limit)]
    # A long story can contain all the words in unrelated passages.
    remaining = limit - len(results) if limit >= 0 else None
    stories_only = not entity_type and all(r["entity_type"] == "story" for r in results)
    if remaining != 0 and (not results or stories_only):
        any_word = _any_word_query(folded)
        if any_word:
            # Use the same candidate page for short limits so -n 5 is a prefix of -n 20.
            count = limit if entity_type or limit < 0 else max(_SEARCH_PAGE, limit)
            try:
                partial = rows(any_word, count, skip_stories=bool(results))
            except sqlite3.OperationalError:
                partial = []
            if not entity_type:
                partial = _mix_search_types(partial)
            results.extend(dict(r, match="any_word") for r in partial[:remaining])
    for hit in results:
        hit["snippet"] = _original_snippet(hit["snippet"], hit.pop("body"), hit.pop("original"))
    person_ids = [r["entity_id"] for r in results if r.get("entity_type") == "person"]
    if person_ids:
        placeholders = ",".join("?" for _ in person_ids)
        p_meta: Dict[str, Tuple[Optional[str], Dict[str, Any]]] = {}
        for prow in con.execute(
            f"SELECT id, familysearch_id, external_ids_json FROM persons WHERE id IN ({placeholders})",
            person_ids,
        ):
            try:
                ext = json.loads(prow["external_ids_json"] or "{}")
            except (ValueError, TypeError):
                ext = {}
            p_meta[prow["id"]] = (prow["familysearch_id"], ext if isinstance(ext, dict) else {})
        for hit in results:
            if hit.get("entity_type") == "person" and hit["entity_id"] in p_meta:
                fs_id, ext = p_meta[hit["entity_id"]]
                hit["familysearch_id"] = fs_id
                hit["external_ids"] = ext
    return results
