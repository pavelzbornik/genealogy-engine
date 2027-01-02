"""Update search log rows, person links and visibility across all months."""
from __future__ import annotations

import json
import sqlite3
from typing import Dict, Optional, Set

from ..core.history import current_logs, name_index, name_mentions
from .indexing import index_text


_LOG_COLUMNS = ("id", "log_date", "volume_id", "scans", "result", "person_ids_json", "record_ids_json", "text",
                "outcome", "same_attempt", "persons_json", "matches_complete", "census_json", "coverage_json",
                "kind", "source_file")
# An upsert keeps the rowid, so entries of one file stay in the order they were written.
_LOG_UPSERT = "INSERT INTO search_log({}) VALUES ({}) ON CONFLICT(id) DO UPDATE SET {}".format(
    ", ".join(_LOG_COLUMNS), ",".join("?" * len(_LOG_COLUMNS)),
    ", ".join(f"{c}=excluded.{c}" for c in _LOG_COLUMNS[1:]))


def _log_values(rel_path, row):
    """The search_log row of an entry, in _LOG_COLUMNS order."""
    return (
        str(row["id"]), row.get("date") or "", row.get("volume_id"),
        row.get("scans") or "", row.get("result") or "",
        json.dumps(row.get("person_ids") or [], ensure_ascii=False),
        json.dumps(row.get("record_ids") or [], ensure_ascii=False),
        row.get("text") or "", row.get("outcome") or "", row.get("same_attempt"),
        json.dumps(row.get("persons") or [], ensure_ascii=False),
        int(bool(row.get("matches_complete"))),
        json.dumps(row.get("census") or {}, ensure_ascii=False),
        json.dumps(row.get("coverage") or [], ensure_ascii=False),
        row.get("kind") or "", rel_path,
    )


# Lines about the upkeep of the data. Their reasons are typed for the family, not for visitors, and the correction of a
# SIDE card quotes a card that the site may hide.
# The site leaves out the same kinds in engine/web/src/lib/database/visibility.ts (PUBLIC_LOG_KINDS).
INTERNAL_LOG_KINDS = ("removal", "merge", "privacy", "side_note_correction")


def _insert_log(con, values):
    con.execute(_LOG_UPSERT, values)
    lid, date, volume_id, text, rel_path = values[0], values[1], values[2], values[7], values[-1]
    index_text(con, "log", lid, rel_path, f"{date} {volume_id or ''}", text)


def _delete_log_text(con, table, ids):
    # entity_id has no index, so find all the rows in one pass.
    if ids:
        rowids = [(rowid,) for rowid, lid in con.execute(
            f"SELECT rowid, entity_id FROM {table} WHERE entity_type='log'") if lid in ids]
        con.executemany(f"DELETE FROM {table} WHERE rowid=?", rowids)


def sync_logs(con, root):
    """Write only the entries that differ from the database, and return the IDs written or removed.

    A correction in one month can change or hide a row of any other file, so the comparison covers every entry.
    """
    rows_by_id = {str(row["id"]): (rel, row) for rel, row in current_logs(root)}
    current = {lid: _log_values(rel, row) for lid, (rel, row) in rows_by_id.items()}
    internal = {lid for lid, (_rel, row) in rows_by_id.items() if row.get("kind") in INTERNAL_LOG_KINDS}
    stored = {row[0]: tuple(row) for row in con.execute(f"SELECT {', '.join(_LOG_COLUMNS)} FROM search_log")}
    removed = stored.keys() - current.keys()
    written = [values for lid, values in current.items() if stored.get(lid) != values]
    replaced = removed | {values[0] for values in written if values[0] in stored}
    _delete_log_text(con, "search_fts", replaced)
    # Keep internal entries out of the public visitor_fts, also those an earlier sync put there.
    _delete_log_text(con, "visitor_fts", replaced | internal)
    con.executemany("DELETE FROM search_log WHERE id=?", [(lid,) for lid in removed])
    last = con.execute("SELECT COALESCE(MAX(rowid), 0) FROM search_fts").fetchone()[0]
    for values in written:
        _insert_log(con, values)
    public_written = {values[0] for values in written if values[0] not in internal}
    if public_written:
        rows_to_copy = [
            row for row in con.execute(
                "SELECT entity_type, entity_id, title, body, original, title_terms "
                "FROM search_fts WHERE rowid > ? ORDER BY rowid", (last,),
            ).fetchall()
            if row[1] in public_written
        ]
        if rows_to_copy:
            con.executemany("INSERT INTO visitor_fts VALUES (?,?,?,?,?,?)", rows_to_copy)
    return removed | {values[0] for values in written}


def hide_restricted_logs(con):
    """Take log lines about a hidden person out of the visitors' index, and put back those of someone shown again.

    Runs after `refresh_log_persons`, which finds the people a line names. `_meta` remembers what is out.
    """
    from ..core.restricted import hidden_ids
    restricted = hidden_ids(con)
    hidden = set(restricted.search_log) if restricted else set()
    row = con.execute("SELECT value FROM _meta WHERE key = 'restricted_log'").fetchone()
    before = set(json.loads(row[0])) if row else set()
    if not hidden and not before:
        return
    back = {r[0] for r in con.execute("SELECT id, kind FROM search_log") if r[0] in before - hidden and r[1] not in INTERNAL_LOG_KINDS}
    _delete_log_text(con, "visitor_fts", hidden | back)
    con.executemany("INSERT INTO visitor_fts VALUES (?,?,?,?,?,?)", [r for r in con.execute(
        "SELECT entity_type, entity_id, title, body, original, title_terms FROM search_fts WHERE entity_type = 'log'").fetchall() if r[1] in back])
    con.execute("INSERT OR REPLACE INTO _meta(key, value) VALUES ('restricted_log', ?)", (json.dumps(sorted(hidden)),))


def person_names(con):
    return dict(con.execute("SELECT id, full_name FROM persons").fetchall())


def refresh_log_persons(con: sqlite3.Connection, changed_logs: Set[str], old_names: Optional[Dict[str, str]]) -> None:
    """Rebuild explicit and name-only links of the changed entries, and of the others that a changed name touches.

    `old_names` holds the names before this sync, or None when no person file changed.
    """
    names = person_names(con)
    redo = set(changed_logs)
    if old_names is not None:
        renamed = {pid for pid in names.keys() | old_names.keys() if names.get(pid) != old_names.get(pid)}
        if renamed:
            redo.update(lid for lid, pid in con.execute(
                "SELECT log_id, person_id FROM search_log_persons WHERE how='name'") if pid in renamed)
            index = name_index((pid, names[pid]) for pid in renamed if pid in names)
            if index:
                redo.update([lid for lid, text in con.execute(
                    "SELECT id, text FROM search_log WHERE matches_complete=0")
                    if lid not in redo and name_mentions(text, index)])
    index = None
    for lid in redo:
        con.execute("DELETE FROM search_log_persons WHERE log_id=?", (lid,))
        row = con.execute("SELECT text, persons_json, matches_complete, source_file FROM search_log WHERE id=?",
                          (lid,)).fetchone()
        if row is None:
            continue
        persons = json.loads(row['persons_json'] or '[]')
        links = {(p['id'], p.get('role', 'mentioned'), p.get('how', 'id'))
                 for p in persons if isinstance(p, dict) and p.get('id')}
        if not row['matches_complete']:
            if index is None:
                index = name_index(names.items())
            explicit = {pid for pid, _, _ in links}
            links.update((pid, 'mentioned', 'name') for pid in name_mentions(row['text'], index) - explicit)
        con.executemany("INSERT OR IGNORE INTO search_log_persons VALUES (?,?,?,?,?)",
                        ((lid, pid, role, how, row['source_file']) for pid, role, how in links))
