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
import unicodedata
from collections import Counter
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from .calendars import read_precision
from .ontology import load_ontology
from .storage import CanonicalStore, read_json, read_jsonl
from .history import current_logs, name_index, name_mentions
from .marks import photo_people, readable_marks
from ..database.derived import MAX_KEKULE, recompute_derived as _recompute_derived, store_line as _store_line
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


def _delete_for_file(con: sqlite3.Connection, rel_path: str, kind: str) -> None:
    tables_by_kind = {
        "persons": ("persons", "person_legacy_ids"),
        "relationships": ("relationships", "relationship_evidence"),
        "events": ("events", "event_participants", "event_evidence"),
        "records": ("records", "private_record_texts", "private_record_marks"),
        "volumes": ("volumes",),
        "places": ("places", "place_jurisdictions"),
        "addresses": ("addresses",),
        "organizations": ("organizations", "organization_identifiers", "organization_names"),
        "branches": ("branches",),
        "surnames": ("surnames",),
        "exceptions": ("exceptions",),
        "documents": ("documents", "document_persons"),
        "record_links": ("legacy_record_links",),
        "research": ("research_sources", "research_items", "research_item_persons", "research_requests", "research_events"),
        "story": ("stories",),
    }
    for tbl in tables_by_kind.get(kind, ()):
        con.execute(f"DELETE FROM {tbl} WHERE source_file = ?", (rel_path,))
    con.execute("DELETE FROM search_fts WHERE source_file = ?", (rel_path,))


def _volume_is_published(portal: str, extra_json: Optional[str]) -> bool:
    """Whether a volume's records may be shown on the website (unless marked private on the record itself)."""
    raw = json.loads(extra_json or "{}")
    extra = raw.get("extra") if isinstance(raw.get("extra"), dict) else {}
    if raw.get("private") or extra.get("private"):
        return False
    # Family testimony and references cited by an imported tree stay private until the author marks them public.
    return portal not in ("family", "gedcom") or bool(extra.get("public"))


_SOLE_TRADER_KINDS = frozenset({
    "sole_trader",
    "sole trader",
    "entrepreneur_individuel",
    "entrepreneur individuel",
    "osvc",
    "podnikajici fyzicka osoba",
    "zemedelsky podnikatel - fyzicka osoba",
    "zahranicni fyzicka osoba",
})


def _fold_ascii_lower(raw: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(raw or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).strip().lower()


def _public_sole_trader_extra_json(extra_json: str) -> str:
    """Return a minimal allowlisted sole-trader JSON (trade + SIREN/IČO only, never addresses or dates)."""
    try:
        extra = json.loads(extra_json or "{}")
    except Exception:
        return "{}"
    if not isinstance(extra, dict):
        return "{}"
    kind_raw = str(extra.get("kind") or "").strip()
    kind_fold = _fold_ascii_lower(kind_raw)
    is_sole = (
        extra.get("sole_trader") is True
        or kind_fold in _SOLE_TRADER_KINDS
        or kind_fold.startswith("fyzicka osoba podnikajici")
    )
    if not is_sole:
        return "{}"
    out: Dict[str, Any] = {}
    if extra.get("sole_trader") is True:
        out["sole_trader"] = True
    if kind_raw:
        out["kind"] = kind_raw
    siren = re.sub(r"\D+", "", str(extra.get("siren") or ""))
    if len(siren) == 9:
        out["siren"] = siren
    ico = re.sub(r"\D+", "", str(extra.get("ico") or ""))
    if 1 <= len(ico) <= 8:
        out["ico"] = ico.zfill(8)
    trade = re.sub(r"\s+", " ", str(extra.get("trade") or "")).strip()
    if trade:
        out["trade"] = trade
    if not (out.get("siren") or out.get("ico") or out.get("trade")):
        return "{}"
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def _split_private_records(con: sqlite3.Connection) -> None:
    """Move the text of private records (private volume, record `"private": true`, or no volume) out of `records`,
    and back when published.

    Also sets `records.private`, which the web, books and GEDCOM export read to leave out their media and text.
    """
    volume_rows = con.execute("SELECT id, portal, extra_json FROM volumes").fetchall()
    published_volumes = {
        vid for vid, portal, extra_json in volume_rows
        if _volume_is_published(portal, extra_json)
    }
    # An unreviewed imported tree's references show nothing on the web: not their titles, dates or source details.
    unreviewed = {vid for vid, portal, _ in volume_rows if portal == "gedcom" and vid not in published_volumes}
    for vid in unreviewed:
        kind = (json.loads(con.execute("SELECT extra_json FROM volumes WHERE id=?", (vid,)).fetchone()[0] or "{}")
                .get("kind") or "")
        con.execute("UPDATE volumes SET title=?, archive='', description='', url='', extra_json=? WHERE id=?",
                    (vid, json.dumps({"kind": kind, "extra": {"public": False}}), vid))
    for rec_id, volume_id, record_private, summary, orig, trans, title, date_iso, year, date_text, extra_json, src in con.execute(
        "SELECT r.id, r.volume_id, r.record_private, p.summary, p.orig_text, p.translation_text, p.title, p.date_iso, "
        "p.year, p.date_text, p.extra_json, p.source_file FROM private_record_texts p JOIN records r ON r.id = p.record_id"
    ).fetchall():
        # Fail closed: text goes back only to a published volume when the record itself is not marked private.
        if volume_id in published_volumes and not record_private:
            con.execute("UPDATE records SET summary=?, orig_text=?, translation_text=?, extra_json=? WHERE id=?",
                        (summary, orig, trans, extra_json or "{}", rec_id))
            if title is not None:
                con.execute("UPDATE records SET title=?, date_iso=?, year=?, date_text=? WHERE id=?",
                            (title, date_iso, year, date_text or "", rec_id))
            con.execute("DELETE FROM private_record_texts WHERE record_id=?", (rec_id,))
        elif volume_id in published_volumes and record_private:
            # Published-volume private sole-trader records expose only trade + SIREN/IČO (never addresses or text).
            con.execute("UPDATE records SET extra_json=? WHERE id=?",
                        (_public_sole_trader_extra_json(extra_json or "{}"), rec_id))
        else:
            con.execute("UPDATE records SET extra_json='{}' WHERE id=?", (rec_id,))
    # A record whose volume is missing counts as private too, so a deleted family volume never publishes its text,
    # even after a full rebuild. `record apply` refuses unknown volumes, so ordinary records always have one.
    stashed = {r[0] for r in con.execute("SELECT record_id FROM private_record_texts")}
    known_volumes = {vid for vid, _, _ in volume_rows}
    for rec_id, volume_id, record_private, summary, orig, trans, title, date_iso, year, date_text, extra_json, src in con.execute(
        "SELECT id, volume_id, record_private, summary, orig_text, translation_text, title, date_iso, year, "
        "date_text, extra_json, source_file FROM records WHERE summary != '' OR orig_text != '' OR translation_text != '' "
        "OR extra_json != '{}' OR record_private <> 0 OR volume_id IS NULL "
        "OR volume_id IN (SELECT id FROM volumes WHERE portal = 'gedcom') "
        "OR volume_id NOT IN (SELECT id FROM volumes)"
    ).fetchall():
        if (volume_id in published_volumes and not record_private) or rec_id in stashed:
            continue
        # Without its volume entry nobody can tell a record was reviewed, so its title and dates stay back too.
        if volume_id in unreviewed or volume_id not in known_volumes:
            con.execute("INSERT OR REPLACE INTO private_record_texts(record_id, summary, orig_text, translation_text, "
                        "title, date_iso, year, date_text, extra_json, source_file) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (rec_id, summary, orig, trans, title, date_iso, year, date_text, extra_json or "{}", src))
            con.execute("UPDATE records SET summary='', orig_text='', translation_text='', title='', date_iso=NULL, "
                        "year=NULL, date_text='', extra_json='{}' WHERE id=?", (rec_id,))
        else:
            con.execute("INSERT OR REPLACE INTO private_record_texts(record_id, summary, orig_text, translation_text, "
                        "extra_json, source_file) VALUES (?,?,?,?,?,?)",
                        (rec_id, summary, orig, trans, extra_json or "{}", src))
            safe_extra = _public_sole_trader_extra_json(extra_json or "{}") if volume_id in published_volumes else "{}"
            con.execute("UPDATE records SET summary='', orig_text='', translation_text='', extra_json=? WHERE id=?",
                        (safe_extra, rec_id))
    # The flag covers records without text too, so the web and the static build can leave out their media.
    con.execute("UPDATE records SET private=1")
    con.executemany(
        "UPDATE records SET private=0 WHERE volume_id=? AND record_private=0",
        [(vid,) for vid in published_volumes],
    )
    con.execute("UPDATE records SET marks_json='[]' WHERE marks_json<>'[]'")
    for rec_id, raw in con.execute("SELECT m.record_id, m.marks_json FROM private_record_marks m "
                                   "JOIN records r ON r.id=m.record_id WHERE r.private=0").fetchall():
        con.execute("UPDATE records SET marks_json=? WHERE id=?",
                    (json.dumps(readable_marks(json.loads(raw)), ensure_ascii=False), rec_id))
    con.execute(
        "UPDATE search_fts SET entity_type='private_record' "
        "WHERE entity_type='record' AND entity_id IN (SELECT id FROM records WHERE private<>0)"
    )
    con.execute(
        "UPDATE search_fts SET entity_type='record' "
        "WHERE entity_type='private_record' AND entity_id IN (SELECT id FROM records WHERE private=0)"
    )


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


# Lines about the upkeep of the data. Their reasons are typed for the family, not for visitors.
# The site leaves out the same kinds: PUBLIC_LOG_KINDS in engine/web/src/lib/db.ts.
_INTERNAL_LOG_KINDS = ("removal", "merge", "privacy")


def _insert_log(con, values):
    con.execute(_LOG_UPSERT, values)
    lid, date, volume_id, text, rel_path = values[0], values[1], values[2], values[7], values[-1]
    _index_text(con, "log", lid, rel_path, f"{date} {volume_id or ''}", text)


def _delete_log_text(con, table, ids):
    # entity_id has no index, so find all the rows in one pass.
    if ids:
        rowids = [(rowid,) for rowid, lid in con.execute(
            f"SELECT rowid, entity_id FROM {table} WHERE entity_type='log'") if lid in ids]
        con.executemany(f"DELETE FROM {table} WHERE rowid=?", rowids)


def _sync_logs(con, root):
    """Write only the entries that differ from the database, and return the IDs written or removed.

    A correction in one month can change or hide a row of any other file, so the comparison covers every entry.
    """
    rows_by_id = {str(row["id"]): (rel, row) for rel, row in current_logs(root)}
    current = {lid: _log_values(rel, row) for lid, (rel, row) in rows_by_id.items()}
    internal = {lid for lid, (_rel, row) in rows_by_id.items() if row.get("kind") in _INTERNAL_LOG_KINDS}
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


def _hide_restricted_logs(con):
    """Take log lines about a hidden person out of the visitors' index, and put back those of someone shown again.

    Runs after `_refresh_log_persons`, which finds the people a line names. `_meta` remembers what is out.
    """
    from .restricted import hidden_ids
    restricted = hidden_ids(con)
    hidden = set(restricted.search_log) if restricted else set()
    row = con.execute("SELECT value FROM _meta WHERE key = 'restricted_log'").fetchone()
    before = set(json.loads(row[0])) if row else set()
    if not hidden and not before:
        return
    back = {r[0] for r in con.execute("SELECT id, kind FROM search_log") if r[0] in before - hidden and r[1] not in _INTERNAL_LOG_KINDS}
    _delete_log_text(con, "visitor_fts", hidden | back)
    con.executemany("INSERT INTO visitor_fts VALUES (?,?,?,?,?,?)", [r for r in con.execute(
        "SELECT entity_type, entity_id, title, body, original, title_terms FROM search_fts WHERE entity_type = 'log'").fetchall() if r[1] in back])
    con.execute("INSERT OR REPLACE INTO _meta(key, value) VALUES ('restricted_log', ?)", (json.dumps(sorted(hidden)),))


def _iso_ymd(d: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Return (year, month, day) from a canonical date dict, falling back to parsing `iso`."""
    yr = d.get("year")
    mo = d.get("month")
    dy = d.get("day")
    iso = d.get("iso")
    if isinstance(iso, str) and (yr is None or mo is None or dy is None):
        m = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$", iso.strip())
        if m:
            if yr is None:
                yr = int(m.group(1))
            if mo is None and m.group(2):
                parsed_mo = int(m.group(2))
                if 1 <= parsed_mo <= 12:
                    mo = parsed_mo
            if dy is None and m.group(3):
                parsed_dy = int(m.group(3))
                if 1 <= parsed_dy <= 31:
                    dy = parsed_dy
    return yr, mo, dy


def _load_file_into_db(con: sqlite3.Connection, rel_path: str, abs_path: str, kind: str) -> None:
    if kind == "project":
        cfg = read_json(abs_path, {})
        con.execute(
            "INSERT OR REPLACE INTO _meta(key, value) VALUES ('project_json', ?)",
            (json.dumps(cfg, ensure_ascii=False),),
        )
        return

    if kind == "persons":
        data = read_json(abs_path, {})
        for pid, p in data.items():
            given = p.get("given_name", "") or ""
            surname = p.get("surname", "") or ""
            full_name = p.get("full_name") or f"{given} {surname}".strip()
            ext = p.get("external_ids") or {}
            fs_id = ext.get("familysearch")
            lov = p.get("living_override")
            lov_int = None if lov is None else (1 if lov else 0)
            variants = p.get("name_variants") or []
            notes = p.get("notes") or ""
            p_extra = {
                k: val for k, val in p.items()
                if k not in (
                    "id", "legacy_ids", "slug", "given_name", "surname", "maiden_surname",
                    "full_name", "sex", "living_override", "external_ids", "name_variants",
                    "notes", "privacy",
                )
            }
            con.execute(
                """INSERT OR REPLACE INTO persons(
                    id, slug, given_name, surname, maiden_surname, full_name, sex,
                    living_override, familysearch_id, external_ids_json, name_variants_json,
                    notes, privacy, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    pid, p.get("slug"), given, surname, p.get("maiden_surname"), full_name,
                    p.get("sex") or "U", lov_int, fs_id,
                    json.dumps(ext, ensure_ascii=False),
                    json.dumps(variants, ensure_ascii=False),
                    notes, p.get("privacy") or "default",
                    json.dumps(p_extra, ensure_ascii=False), rel_path,
                ),
            )
            for leg in p.get("legacy_ids") or []:
                con.execute(
                    "INSERT OR REPLACE INTO person_legacy_ids(legacy_id, person_id, source_file) VALUES (?,?,?)",
                    (str(leg), pid, rel_path),
                )
            var_text = " ".join(v.get("name", "") if isinstance(v, dict) else str(v) for v in variants)
            _index_text(con, "person", pid, rel_path, full_name, f"{full_name} {var_text} {notes} {fs_id or ''}")
        return

    if kind == "relationships":
        data = read_json(abs_path, {})
        for rid, r in data.items():
            con.execute(
                """INSERT OR REPLACE INTO relationships(
                    id, kind, from_person_id, to_person_id, role, status, proof_json, notes, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    rid, r.get("kind", "parent_child"), r["from_person_id"], r["to_person_id"],
                    r.get("role", ""), r.get("status", "accepted"),
                    json.dumps(r["proof"], ensure_ascii=False) if r.get("proof") else None,
                    r.get("notes") or "", rel_path,
                ),
            )
            for ev in r.get("evidence") or []:
                con.execute(
                    """INSERT INTO relationship_evidence(
                        relationship_id, record_id, confidence, note, source_file
                    ) VALUES (?,?,?,?,?)""",
                    (rid, ev.get("record_id"), ev.get("confidence", "unk"), ev.get("note") or "", rel_path),
                )
        return

    if kind == "events":
        data = read_json(abs_path, {})
        for eid, ev in data.items():
            d = ev.get("date") or {}
            ev_yr, ev_mo, ev_dy = _iso_ymd(d)
            ev_extra = {
                k: val for k, val in ev.items()
                if k not in (
                    "id", "kind", "status", "date", "place_id", "address_id",
                    "address_unresolved", "organization_id", "organization_role",
                    "occupation", "detail", "conflict_note",
                    "participants", "evidence",
                )
            }
            con.execute(
                """INSERT OR REPLACE INTO events(
                    id, kind, status, date_iso, year, year_end, month, day, precision,
                    orig_calendar, orig_date, place_id, address_id, address_unresolved,
                    organization_id, organization_role, occupation, detail,
                    conflict_note, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    eid, ev.get("kind", "other"), ev.get("status", "accepted"),
                    d.get("iso"), ev_yr, d.get("year_end"), ev_mo, ev_dy,
                    read_precision(d.get("precision")), d.get("orig_calendar", "gregorian"),
                    d.get("orig_text") or "", ev.get("place_id"), ev.get("address_id"),
                    ev.get("address_unresolved") or "", ev.get("organization_id"),
                    ev.get("organization_role"), ev.get("occupation"), ev.get("detail") or "",
                    ev.get("conflict_note") or "", json.dumps(ev_extra, ensure_ascii=False), rel_path,
                ),
            )
            for part in ev.get("participants") or []:
                con.execute(
                    """INSERT INTO event_participants(
                        event_id, person_id, role, occupation, age_text, recorded_json, source_file
                    ) VALUES (?,?,?,?,?,?,?)""",
                    (eid, part["person_id"], part.get("role", "principal"),
                     part.get("occupation"), part.get("age_text"),
                     json.dumps(part["recorded"], ensure_ascii=False) if isinstance(part.get("recorded"), dict)
                     and part["recorded"] else None, rel_path),
                )
            for src in ev.get("evidence") or []:
                con.execute(
                    """INSERT INTO event_evidence(
                        event_id, record_id, confidence, note, source_file
                    ) VALUES (?,?,?,?,?)""",
                    (eid, src.get("record_id"), src.get("confidence", "unk"), src.get("note") or "", rel_path),
                )
        return

    if kind == "records":
        data = read_json(abs_path, {})
        for rec_id, rec in data.items():
            d = rec.get("date") or {}
            rec_yr, _, _ = _iso_ymd(d)
            raw_tr = rec.get("transcription")
            if isinstance(raw_tr, str):
                tr: Dict[str, Any] = {"orig": raw_tr}
            elif isinstance(raw_tr, dict):
                tr = raw_tr
            else:
                tr = {}
            title = rec.get("title") or rec_id
            summary = rec.get("summary") or ""
            orig_t = tr.get("orig") or ""
            trans_t = tr.get("translation") or ""
            con.execute(
                """INSERT OR REPLACE INTO records(
                    id, volume_id, scan, kind, date_iso, year, date_text, title, summary, url,
                    orig_lang, orig_text, translation_text, boxes_json, crop_status,
                    extraction_state, reading_confidence, reading_review, reading_note, read_by,
                    cause_of_death_json, diffs_json, extra_json, record_private, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rec_id, rec.get("volume_id") or "", str(rec.get("scan") or ""),
                    rec.get("kind") or "other", d.get("iso"), rec_yr,
                    d.get("orig_text") or "", title, summary, rec.get("url") or "",
                    tr.get("orig_lang") or "", orig_t, trans_t,
                    json.dumps(rec.get("boxes") or [], ensure_ascii=False),
                    rec.get("crop_status") or "",
                    rec.get("extraction_state") or "complete",
                    rec.get("reading_confidence") or "",
                    rec.get("reading_review") or "",
                    rec.get("reading_note") or "",
                    rec.get("read_by") or "",
                    json.dumps(rec["cause_of_death"], ensure_ascii=False) if rec.get("cause_of_death") else "",
                    json.dumps(rec.get("diffs") or [], ensure_ascii=False),
                    json.dumps(rec.get("extra") if isinstance(rec.get("extra"), dict) else {}, ensure_ascii=False),
                    int(bool(rec.get("private"))),
                    rel_path,
                ),
            )
            if rec.get("marks"):
                con.execute("INSERT OR REPLACE INTO private_record_marks(record_id, marks_json, source_file) VALUES (?,?,?)",
                            (rec_id, json.dumps(rec["marks"], ensure_ascii=False), rel_path))
            _index_text(con, "record", rec_id, rel_path, title, f"{rec_id} {title} {summary} {trans_t} {orig_t}")
        return

    if kind == "volumes":
        data = read_json(abs_path, {})
        for vid, v in data.items():
            extra = {k: val for k, val in v.items() if k not in ("archive", "portal", "title", "description", "url", "iiif_manifest")}
            con.execute(
                """INSERT OR REPLACE INTO volumes(
                    id, archive, portal, title, description, url, iiif_manifest, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    vid, v.get("archive") or "", v.get("portal") or "", v.get("title") or vid,
                    v.get("description") or "", v.get("url") or "", v.get("iiif_manifest"),
                    json.dumps(extra, ensure_ascii=False), rel_path,
                ),
            )
        return

    if kind == "places":
        data = read_json(abs_path, {})
        for pl_id, pl in data.items():
            extra = {k: val for k, val in pl.items() if k not in (
                "name", "country", "admin_code", "parent_place_id", "lat", "lon",
                "aliases", "historical_names", "jurisdictions", "maps"
            )}
            con.execute(
                """INSERT OR REPLACE INTO places(
                    id, name, country, admin_code, parent_place_id, lat, lon,
                    aliases_json, historical_names_json, maps_json, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    pl_id, pl.get("name") or pl_id, pl.get("country") or "",
                    pl.get("admin_code"), pl.get("parent_place_id"), pl.get("lat"), pl.get("lon"),
                    json.dumps(pl.get("aliases") or [], ensure_ascii=False),
                    json.dumps(pl.get("historical_names") or [], ensure_ascii=False),
                    json.dumps(pl.get("maps") or [], ensure_ascii=False),
                    json.dumps(extra, ensure_ascii=False), rel_path,
                ),
            )
            for jur in pl.get("jurisdictions") or []:
                j_extra = {
                    k: val for k, val in jur.items()
                    if k not in ("kind", "name", "from_year", "to_year", "volume_ids", "seat_place_id", "denomination")
                }
                con.execute(
                    """INSERT INTO place_jurisdictions(
                        place_id, kind, name, from_year, to_year, volume_ids_json,
                        seat_place_id, denomination, extra_json, source_file
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        pl_id, jur.get("kind") or "parish", jur.get("name") or "",
                        jur.get("from_year"), jur.get("to_year"),
                        json.dumps(jur.get("volume_ids") or [], ensure_ascii=False),
                        jur.get("seat_place_id"),
                        jur.get("denomination") or "",
                        json.dumps(j_extra, ensure_ascii=False),
                        rel_path,
                    ),
                )
        return

    if kind == "addresses":
        data = read_json(abs_path, {})
        for aid, a in data.items():
            a_extra = {
                k: val for k, val in a.items()
                if k not in (
                    "place_id", "kind", "label", "house_number", "lat", "lon",
                    "precision", "source", "history", "images", "note",
                )
            }
            con.execute(
                """INSERT OR REPLACE INTO addresses(
                    id, place_id, kind, label, house_number, lat, lon, precision, source,
                    history_json, images_json, note, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    aid, a.get("place_id") or "", a.get("kind") or "house_number",
                    a.get("label") or "", a.get("house_number"), a.get("lat"), a.get("lon"),
                    a.get("precision") or "", a.get("source") or "",
                    json.dumps(a.get("history") or [], ensure_ascii=False),
                    json.dumps(a.get("images") or [], ensure_ascii=False),
                    a.get("note") or "", json.dumps(a_extra, ensure_ascii=False), rel_path,
                ),
            )
        return

    if kind == "organizations":
        from .organizations import (
            derive_register_url,
            normalize_sensitive_category,
            organization_slug,
            sensitive_organization_category,
        )

        data = read_json(abs_path, {})
        for oid, org in data.items():
            if not isinstance(org, dict):
                continue
            name = str(org.get("name") or oid)
            slug = str(org.get("slug") or organization_slug(oid))
            identifiers = org.get("identifiers") if isinstance(org.get("identifiers"), dict) else {}
            url = str(org.get("url") or derive_register_url(identifiers, kind=str(org.get("kind") or "")) or "")
            former_names = org.get("former_names") if isinstance(org.get("former_names"), list) else []
            sources = org.get("sources") if isinstance(org.get("sources"), list) else []
            summary = str(org.get("summary") or "")
            sens_cat = normalize_sensitive_category(
                org.get("sensitive_category")
                or sensitive_organization_category(name, summary, org.get("kind") or "", former_names)
            )
            o_extra = {
                k: val for k, val in org.items()
                if k not in (
                    "id", "slug", "name", "kind", "seat_place_id", "seat_address_id",
                    "from_year", "to_year", "url", "summary", "former_names",
                    "identifiers", "sources", "sensitive_category",
                )
            }
            con.execute(
                """INSERT OR REPLACE INTO organizations(
                    id, slug, name, kind, seat_place_id, seat_address_id,
                    from_year, to_year, url, summary, former_names_json,
                    identifiers_json, sources_json, sensitive_category, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    oid, slug, name, org.get("kind") or "other",
                    org.get("seat_place_id"), org.get("seat_address_id"),
                    org.get("from_year"), org.get("to_year"), url, summary,
                    json.dumps(former_names, ensure_ascii=False),
                    json.dumps(identifiers, ensure_ascii=False),
                    json.dumps(sources, ensure_ascii=False),
                    sens_cat,
                    json.dumps(o_extra, ensure_ascii=False), rel_path,
                ),
            )
            for scheme, code in sorted(identifiers.items()):
                if code is not None and str(code).strip():
                    con.execute(
                        """INSERT OR REPLACE INTO organization_identifiers(
                            organization_id, scheme, code, source_file
                        ) VALUES (?,?,?,?)""",
                        (oid, str(scheme), str(code).strip(), rel_path),
                    )
            con.execute(
                """INSERT INTO organization_names(
                    organization_id, name, from_year, to_year, is_current, source_file
                ) VALUES (?,?,?,?,1,?)""",
                (oid, name, org.get("from_year"), org.get("to_year"), rel_path),
            )
            former_texts = []
            for fn in former_names:
                if isinstance(fn, dict) and fn.get("name"):
                    fn_name = str(fn["name"]).strip()
                    former_texts.append(fn_name)
                    con.execute(
                        """INSERT INTO organization_names(
                            organization_id, name, from_year, to_year, is_current, source_file
                        ) VALUES (?,?,?,?,0,?)""",
                        (oid, fn_name, fn.get("from_year"), fn.get("to_year"), rel_path),
                    )
            id_texts = [f"{k} {v}" for k, v in sorted(identifiers.items()) if v is not None]
            body = " ".join(x for x in [name, *former_texts, *id_texts, summary] if x)
            _index_text(con, "organization", oid, rel_path, name, body)
        return

    if kind == "branches":
        data = read_json(abs_path, {})
        for bid, b in data.items():
            con.execute(
                """INSERT OR REPLACE INTO branches(
                    id, line_slug, slug, name, founder_ids_json, relation_type, description, extra_json, source_file
                ) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    bid, b.get("line_slug") or "", b.get("slug") or bid, b.get("name") or bid,
                    json.dumps(b.get("founder_ids") or [], ensure_ascii=False),
                    b.get("relation_type") or "", b.get("description") or "",
                    json.dumps(b.get("extra") or {}, ensure_ascii=False), rel_path,
                ),
            )
        return

    if kind == "surnames":
        data = read_json(abs_path, {})
        for slug, entry in (data.items() if isinstance(data, dict) else ()):
            con.execute(
                "INSERT OR REPLACE INTO surnames(line_slug, data_json, source_file) VALUES (?,?,?)",
                (slug, json.dumps(entry, ensure_ascii=False), rel_path),
            )
        return

    if kind == "exceptions":
        data = read_json(abs_path, [])
        items = data.values() if isinstance(data, dict) else data
        for ex in items:
            con.execute(
                """INSERT OR REPLACE INTO exceptions(
                    id, rule_id, entity_ids_json, record_id, reason, approved_at, source_file
                ) VALUES (?,?,?,?,?,?,?)""",
                (
                    ex["id"], ex["rule_id"],
                    json.dumps(sorted(ex.get("entity_ids") or []), ensure_ascii=False),
                    ex.get("record_id"), ex.get("reason") or "", ex.get("approved_at") or "",
                    rel_path,
                ),
            )
        return

    if kind == "documents":
        data = read_json(abs_path, [])
        items = data.items() if isinstance(data, dict) else ((doc["id"], doc) for doc in data)
        for did, doc in items:
            if doc.get("private"):
                continue   # an imported photo the author has not reviewed for the website
            pids = photo_people(doc)
            con.execute(
                "INSERT OR REPLACE INTO documents(id, caption, person_ids_json, marks_json, source_file) VALUES (?,?,?,?,?)",
                (did, doc.get("caption") or "", json.dumps(pids, ensure_ascii=False),
                 json.dumps(doc.get("marks") or [], ensure_ascii=False), rel_path),
            )
            for pid in pids:
                con.execute(
                    "INSERT OR IGNORE INTO document_persons(document_id, person_id, source_file) VALUES (?,?,?)",
                    (did, pid, rel_path),
                )
        return

    if kind == "record_links":
        data = read_json(abs_path, [])
        for row in data:
            con.execute(
                "INSERT OR IGNORE INTO legacy_record_links(person_id, record_id, origin, source_file) VALUES (?,?,?,?)",
                (row["person_id"], row["record_id"], row.get("origin") or "", rel_path),
            )
        return

    if kind == "research":
        base = os.path.basename(abs_path)
        if base == "sources.json":
            for s in _research_rows(abs_path):
                con.execute(
                    "INSERT OR REPLACE INTO research_sources(id, name, kind, url, internal_json, source_file) VALUES (?,?,?,?,?,?)",
                    (s["id"], s.get("name") or s["id"], s.get("kind") or "", s.get("url") or "",
                     json.dumps(s.get("internal") or {}, ensure_ascii=False), rel_path),
                )
        elif base == "items.json":
            for it in _research_rows(abs_path):
                # SQLite TEXT affinity would turn a numeric public title into publishable text.
                public_title = it.get("public_title")
                if not isinstance(public_title, str) or not public_title.replace("\ufeff", "").strip():
                    public_title = None
                con.execute(
                    """INSERT OR REPLACE INTO research_items(
                        id, title, public_title, status, reason, next_step, public_flag, extra_json, source_file
                    ) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        it["id"], it.get("title") or it["id"], public_title,
                        it.get("status") or "", it.get("reason"), it.get("next_step"),
                        int(it.get("public") is True and public_title is not None),
                        json.dumps(it.get("extra") or {}, ensure_ascii=False), rel_path,
                    ),
                )
                for pid in it.get("person_ids") or []:
                    con.execute(
                        "INSERT INTO research_item_persons(item_id, person_id, source_file) VALUES (?,?,?)",
                        (it["id"], pid, rel_path),
                    )
                _index_text(con, "research", it["id"], rel_path, it.get("title") or "",
                            f"{it['id']} {it.get('title', '')} {it.get('next_step') or ''}")
        elif base == "requests.json":
            for rq in _research_rows(abs_path):
                con.execute(
                    "INSERT OR REPLACE INTO research_requests(id, source_id, status, extra_json, source_file) VALUES (?,?,?,?,?)",
                    (rq["id"], rq.get("source_id"), rq.get("status") or "",
                     json.dumps(rq, ensure_ascii=False), rel_path),
                )
        elif base == "events.jsonl":
            from .research import latest_events
            for ev in latest_events(read_jsonl(abs_path)):
                con.execute(
                    """INSERT OR REPLACE INTO research_events(
                        id, event_date, recorded_at, kind, source_id, request_id, text, public_text, item_ids_json, source_file
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        ev["id"], ev.get("date"), ev.get("recorded_at"), ev.get("kind") or "",
                        ev.get("source_id"), ev.get("request_id"), ev.get("text") or "",
                        ev.get("public_text"), json.dumps(ev.get("item_ids") or [], ensure_ascii=False),
                        rel_path,
                    ),
                )
        return

    if kind == "story":
        with open(abs_path, encoding="utf-8-sig", errors="replace") as f:
            body = f.read()
        title = os.path.splitext(os.path.basename(abs_path))[0]
        for line in body.splitlines()[:20]:
            if line.startswith("# "):
                title = line[2:].strip()
                break
        con.execute(
            "INSERT OR REPLACE INTO stories(path, title, body, source_file) VALUES (?,?,?,?)",
            (rel_path, title, body, rel_path),
        )
        _index_text(con, "story", rel_path, rel_path, title, body)


def _person_names(con):
    return dict(con.execute("SELECT id, full_name FROM persons").fetchall())


def _refresh_log_persons(con: sqlite3.Connection, changed_logs: Set[str], old_names: Optional[Dict[str, str]]) -> None:
    """Rebuild explicit and name-only links of the changed entries, and of the others that a changed name touches.

    `old_names` holds the names before this sync, or None when no person file changed.
    """
    names = _person_names(con)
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


def _research_rows(path):
    data = read_json(path, {})
    return data.values() if isinstance(data, dict) else data


def _refresh_research_status(con, root):
    from .research import replay_events

    directory = CanonicalStore(root).research_dir()

    def registry(name):
        # Match INSERT OR REPLACE for legacy lists, even when the CLI rejects duplicate IDs.
        return {row["id"]: row for row in _research_rows(os.path.join(directory, name))}

    items = registry("items.json")
    items, _, _, affected = replay_events(
        items, registry("requests.json"), read_jsonl(os.path.join(directory, "events.jsonl"))
    )
    for key, item in items.items():
        # Keep legacy source labels until an event (even a cancellation) resets the item.
        statuses = {k: v["status"] for k, v in item["sources"].items()} if key in affected else {}
        con.execute(
            "UPDATE research_items SET status = ?, source_status_json = ? WHERE id = ?",
            (item.get("status") or "", json.dumps(statuses), key),
        )


# Let unicode61 remove accents, preserving letters that ASCII encoding would drop.
_SEARCH_LETTERS = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss", "ẞ": "SS"})


def _fold_search(text):
    return (text or "").translate(_SEARCH_LETTERS)


def _index_text(con, kind, key, path, title, body):
    # Keep display text out of ranking. Only ß changes length in the indexed copy.
    body = body or ""
    folded = _fold_search(body)
    con.execute("INSERT INTO search_fts VALUES (?,?,?,?,?,?,?)",
                (kind, key, path, title, folded, body if folded != body else None, _fold_search(title)))


_VISITOR_COLUMNS = "entity_type, entity_id, title, body, original, title_terms"
_VISITOR_KINDS = frozenset({"persons", "organizations", "events", "relationships", "records", "volumes", "project",
                            "story", "research"})


def _refresh_visitor_search(con, kinds):
    """Update the visitors' search index, writing only the rows that differ.

    Indexing the text again is the slow part, and one changed record can hide or show any other row. So the rows are
    worked out in a plain table and then compared with the index. Log entries stay as `_sync_logs` left them.
    """
    if not kinds & _VISITOR_KINDS:
        return
    con.execute(f"CREATE TEMP TABLE visitor_new AS SELECT {_VISITOR_COLUMNS} FROM visitor_fts WHERE entity_type <> 'log'")
    try:
        con.execute("CREATE INDEX temp.visitor_new_id ON visitor_new(entity_type, entity_id)")
        _build_visitor_search(con, kinds)
        missing = Counter(tuple(row) for row in con.execute(f"SELECT {_VISITOR_COLUMNS} FROM visitor_new"))
        stale = []
        for rowid, *row in con.execute(
                f"SELECT rowid, {_VISITOR_COLUMNS} FROM visitor_fts WHERE entity_type <> 'log'"):
            if missing[tuple(row)] > 0:
                missing[tuple(row)] -= 1
            else:
                stale.append((rowid,))
        con.executemany("DELETE FROM visitor_fts WHERE rowid = ?", stale)
        con.executemany("INSERT INTO visitor_fts VALUES (?,?,?,?,?,?)", list(missing.elements()))
    finally:
        con.execute("DROP TABLE IF EXISTS temp.visitor_new")


def _build_visitor_search(con, kinds):
    """Bring the plain table `visitor_new` up to date with the changed kinds."""
    # FTS5 rank uses corpus-wide statistics. Keep working text out of the corpus entirely.
    # _sync_logs copies the log entries it writes.
    from .organizations import sensitive_organization_policy
    from .restricted import hidden_ids

    restricted = hidden_ids(con)
    # Relatives and records decide who counts as living, and the project whether the site shows them.
    who_shows = {"persons", "events", "relationships", "records", "volumes", "project"}

    def leave_out(entity_type, ids):
        con.executemany("DELETE FROM visitor_new WHERE entity_type = ? AND entity_id = ?", [(entity_type, i) for i in ids])

    proj_row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row and proj_row[0] else {}
    lp = proj.get("living_policy") if isinstance(proj, dict) and isinstance(proj.get("living_policy"), dict) else {}
    show_on_web = lp.get("show_on_web") is True
    sens_policy = sensitive_organization_policy(lp)
    hidden_cats = sorted(k for k, v in sens_policy.items() if v != "show")

    if kinds & who_shows:  # an event decides which notes give a restricted year
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'person'")
        con.execute(
            "INSERT INTO visitor_new SELECT entity_type, entity_id, title, body, original, title_terms "
            "FROM search_fts WHERE entity_type = 'person'",
        )
        if restricted:
            leave_out("person", restricted.persons)
            con.executemany("UPDATE visitor_new SET body = title_terms, original = NULL WHERE entity_type = 'person' AND entity_id = ?",
                            [(pid,) for pid in restricted.quiet_persons])

    # A relationship can change who counts as living.
    if kinds & {"organizations", "events", "persons", "relationships", "records", "volumes", "project"}:
        hidden_cat_sql = (
            "o.sensitive_category IN (" + ",".join("?" for _ in hidden_cats) + ")"
            if hidden_cats else "0"
        )
        # Refresh records: omit records that back any hidden living sensitive-org event
        # and have no deceased participant on any non-superseded event citing them,
        # EXCEPT election candidacy records whose party facts live in structured extra_json
        # (their stored title/body is neutral, so the candidacy itself stays searchable).
        from .election_party import (
            extract_election_party,
            format_election_party_summary,
            format_election_party_title,
        )
        ep_records: Dict[str, Dict[str, Any]] = {}
        for rid_ep, exj_ep in con.execute("SELECT id, extra_json FROM records WHERE extra_json LIKE '%election_party%'"):
            ep_obj = extract_election_party(exj_ep)
            if ep_obj is not None:
                ep_records[rid_ep] = ep_obj

        ep_id_sql = (
            "f.entity_id IN (" + ",".join("?" for _ in ep_records) + ")"
            if ep_records else "0"
        )
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'record'")
        con.execute(
            f"""INSERT INTO visitor_new
                SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                FROM search_fts f
                WHERE f.entity_type = 'record'
                  AND NOT (
                    EXISTS (
                      SELECT 1 FROM event_evidence ee
                      JOIN events e ON e.id = ee.event_id
                      JOIN organizations o ON o.id = e.organization_id
                      WHERE ee.record_id = f.entity_id AND e.status <> 'superseded'
                        AND ({hidden_cat_sql})
                        AND NOT (({ep_id_sql}) AND lower(trim(COALESCE(o.sensitive_category, ''))) = 'party')
                        AND EXISTS (
                          SELECT 1 FROM event_participants ep
                          LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                          WHERE ep.event_id = e.id AND COALESCE(pc.is_living, 1) = 1
                        )
                        AND NOT EXISTS (
                          SELECT 1 FROM event_participants ep
                          LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                          WHERE ep.event_id = e.id AND COALESCE(pc.is_living, 1) = 0
                        )
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM event_evidence ee
                      JOIN events e ON e.id = ee.event_id
                      JOIN event_participants ep ON ep.event_id = e.id
                      LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                      WHERE ee.record_id = f.entity_id AND e.status <> 'superseded'
                        AND COALESCE(pc.is_living, 1) = 0
                    )
                  )""",
            hidden_cats + list(ep_records.keys()),
        )
        # Enrich the rows of visible election_party records (when party is shown, or a participant is deceased).
        party_hidden = "party" in hidden_cats
        for rid_ep, ep_obj in ep_records.items():
            if party_hidden:
                has_dead = con.execute(
                    """SELECT 1 FROM event_evidence ee
                       JOIN events e ON e.id = ee.event_id
                       JOIN event_participants ep ON ep.event_id = e.id
                       LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                       WHERE ee.record_id = ? AND e.status <> 'superseded'
                         AND COALESCE(pc.is_living, 1) = 0
                       LIMIT 1""",
                    (rid_ep,),
                ).fetchone()
                if not has_dead:
                    continue
            row_fts = con.execute(
                "SELECT title, body, original FROM visitor_new WHERE entity_type='record' AND entity_id=?",
                (rid_ep,),
            ).fetchone()
            if not row_fts:
                continue
            new_title = format_election_party_title(row_fts[0] or "", ep_obj)
            orig_body = row_fts[2] if row_fts[2] is not None else (row_fts[1] or "")
            new_body = format_election_party_summary(orig_body, ep_obj)
            folded_body = _fold_search(new_body)
            con.execute("DELETE FROM visitor_new WHERE entity_type='record' AND entity_id=?", (rid_ep,))
            con.execute(
                "INSERT INTO visitor_new VALUES ('record', ?, ?, ?, ?, ?)",
                (rid_ep, new_title, folded_body, new_body if folded_body != new_body else None, _fold_search(new_title)),
            )

        # Refresh organizations: omit organisations referenced exclusively by hidden living/private roles.
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'organization'")
        if show_on_web:
            # When living people are shown on web, only hidden sensitive categories hide living members.
            con.execute(
                f"""INSERT INTO visitor_new
                    SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                    FROM search_fts f
                    JOIN organizations o ON o.id = f.entity_id
                    WHERE f.entity_type = 'organization'
                      AND (
                        NOT EXISTS (
                          SELECT 1 FROM events e WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                        )
                        OR NOT ({hidden_cat_sql})
                        OR EXISTS (
                          SELECT 1
                          FROM events e
                          JOIN event_participants ep ON ep.event_id = e.id
                          JOIN persons p ON p.id = ep.person_id
                          LEFT JOIN person_computed pc ON pc.person_id = p.id
                          WHERE e.organization_id = f.entity_id
                            AND e.status <> 'superseded'
                            AND COALESCE(pc.is_living, 1) = 0
                            AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default'
                        )
                        OR EXISTS (
                          SELECT 1 FROM events e
                          WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                            AND NOT EXISTS (SELECT 1 FROM event_participants ep WHERE ep.event_id = e.id)
                        )
                      )""",
                hidden_cats,
            )
        else:
            # When show_on_web is false, omit organisations referenced exclusively by living/private persons or private records.
            con.execute(
                """INSERT INTO visitor_new
                   SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                   FROM search_fts f
                   WHERE f.entity_type = 'organization'
                     AND (
                       NOT EXISTS (
                         SELECT 1 FROM events e WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                       )
                       OR EXISTS (
                         SELECT 1
                         FROM events e
                         JOIN event_participants ep ON ep.event_id = e.id
                         JOIN persons p ON p.id = ep.person_id
                         LEFT JOIN person_computed pc ON pc.person_id = p.id
                         WHERE e.organization_id = f.entity_id
                           AND e.status <> 'superseded'
                           AND COALESCE(pc.is_living, 1) = 0
                           AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default'
                           AND (
                             NOT EXISTS (SELECT 1 FROM event_evidence ee WHERE ee.event_id = e.id AND ee.record_id IS NOT NULL)
                             OR EXISTS (
                               SELECT 1 FROM event_evidence ee JOIN records r ON r.id = ee.record_id
                               WHERE ee.event_id = e.id AND COALESCE(r.private, 0) = 0
                             )
                           )
                       )
                     )"""
            )
        # Before the news, which drop an item that links to a record or organisation left out here.
        if restricted:
            leave_out("record", restricted.records | restricted.blank_records)
            leave_out("organization", restricted.organizations)
    if kinds & {"story", "organizations", "events", "persons", "relationships", "records", "volumes", "project"}:
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'story'")
        con.execute(
            "INSERT INTO visitor_new SELECT entity_type, entity_id, title, body, original, title_terms "
            "FROM search_fts WHERE entity_type = 'story' AND entity_id NOT IN ('data/novinky.md', 'data/news.md')"
        )
        news_rows = con.execute(
            "SELECT path, title, body FROM stories WHERE path IN ('data/novinky.md', 'data/news.md')"
        ).fetchall()
        if news_rows:
            hidden_rids = {
                r[0] for r in con.execute(
                    "SELECT id FROM records WHERE COALESCE(private, 0) = 0 AND id NOT IN "
                    "(SELECT entity_id FROM visitor_new WHERE entity_type = 'record')"
                )
            }
            hidden_org_slugs = set()
            for oid, slug in con.execute(
                "SELECT id, slug FROM organizations WHERE id NOT IN "
                "(SELECT entity_id FROM visitor_new WHERE entity_type = 'organization')"
            ):
                if oid:
                    hidden_org_slugs.add(oid)
                    if oid.startswith("org_"):
                        hidden_org_slugs.add(oid[4:])
                if slug:
                    hidden_org_slugs.add(slug)
            url_pol = proj.get("url_policy") if isinstance(proj, dict) and isinstance(proj.get("url_policy"), dict) else {}
            rec_prefs = sorted({url_pol.get("record_prefix") or "/zdroj/", "/zdroj/", "/acte/", "/source/", "/record/"})
            org_prefs = sorted({url_pol.get("organization_prefix") or "/organizace/", "/organizace/", "/organisation/", "/organization/"})
            rec_link_re = re.compile(r"\((?:" + "|".join(re.escape(p) for p in rec_prefs) + r")([^/)]+)/?\)")
            org_link_re = re.compile(r"\((?:" + "|".join(re.escape(p) for p in org_prefs) + r")([^/)]+)/?\)")

            def _news_block_hidden(block: str) -> bool:
                if any(m.group(1) in hidden_rids for m in rec_link_re.finditer(block)):
                    return True
                if any(m.group(1) in hidden_org_slugs for m in org_link_re.finditer(block)):
                    return True
                return False

            for npath, ntitle, nbody in news_rows:
                raw_text = (nbody or "").lstrip("\ufeff").replace("\r\n", "\n")
                out_lines: List[str] = []
                cur_item: List[str] = []

                def _flush_news():
                    if not cur_item:
                        return
                    joined = "\n".join(cur_item)
                    cur_item.clear()
                    if not _news_block_hidden(joined):
                        out_lines.append(joined)

                for line in raw_text.split("\n"):
                    s = line.strip()
                    if not s or s.startswith("# ") or s.startswith("## "):
                        _flush_news()
                        out_lines.append(line)
                    elif re.match(r"^[-*]\s+", s):
                        _flush_news()
                        cur_item.append(line)
                    else:
                        cur_item.append(line)
                _flush_news()
                filtered_body = "\n".join(out_lines)
                folded_body = _fold_search(filtered_body)
                con.execute(
                    "INSERT INTO visitor_new VALUES (?,?,?,?,?,?)",
                    (
                        "story",
                        npath,
                        ntitle or npath,
                        folded_body,
                        filtered_body if folded_body != filtered_body else None,
                        _fold_search(ntitle or npath),
                    ),
                )
    if kinds & ({"research"} | who_shows):
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'research'")
        # Read the final rows after legacy duplicate IDs have been resolved.
        for key, title, raw in con.execute(
            "SELECT id, public_title, extra_json FROM research_items WHERE public_flag = 1 ORDER BY id"
        ):
            extra = json.loads(raw)
            step = extra.get("public_remaining") if isinstance(extra, dict) else None
            body = title + (" " + step if isinstance(step, str) and step.strip() else "")
            folded = _fold_search(body)
            con.execute("INSERT INTO visitor_new VALUES ('research', ?, ?, ?, ?, ?)",
                        (key, title, folded, body if folded != body else None, _fold_search(title)))
        if restricted:
            leave_out("research", restricted.research_items)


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
