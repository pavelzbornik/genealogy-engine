"""Project canonical files, record privacy and research events into SQLite."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from typing import Any, Dict, Optional, Tuple

from ..core.calendars import read_precision
from ..core.marks import photo_people, readable_marks
from ..core.storage import CanonicalStore, read_json, read_jsonl
from .indexing import index_text


def delete_for_file(con: sqlite3.Connection, rel_path: str, kind: str) -> None:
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


def volume_is_published(portal: str, extra_json: Optional[str]) -> bool:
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


def split_private_records(con: sqlite3.Connection) -> None:
    """Move the text of private records (private volume, record `"private": true`, or no volume) out of `records`,
    and back when published.

    Also sets `records.private`, which the web, books and GEDCOM export read to leave out their media and text.
    """
    volume_rows = con.execute("SELECT id, portal, extra_json FROM volumes").fetchall()
    published_volumes = {
        vid for vid, portal, extra_json in volume_rows
        if volume_is_published(portal, extra_json)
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


def iso_ymd(d: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], Optional[int]]:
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


def load_file_into_db(con: sqlite3.Connection, rel_path: str, abs_path: str, kind: str) -> None:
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
            index_text(con, "person", pid, rel_path, full_name, f"{full_name} {var_text} {notes} {fs_id or ''}")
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
            ev_yr, ev_mo, ev_dy = iso_ymd(d)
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
            rec_yr, _, _ = iso_ymd(d)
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
            index_text(con, "record", rec_id, rel_path, title, f"{rec_id} {title} {summary} {trans_t} {orig_t}")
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
        from ..core.organizations import (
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
            index_text(con, "organization", oid, rel_path, name, body)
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
                index_text(con, "research", it["id"], rel_path, it.get("title") or "",
                            f"{it['id']} {it.get('title', '')} {it.get('next_step') or ''}")
        elif base == "requests.json":
            for rq in _research_rows(abs_path):
                con.execute(
                    "INSERT OR REPLACE INTO research_requests(id, source_id, status, extra_json, source_file) VALUES (?,?,?,?,?)",
                    (rq["id"], rq.get("source_id"), rq.get("status") or "",
                     json.dumps(rq, ensure_ascii=False), rel_path),
                )
        elif base == "events.jsonl":
            from ..core.research import latest_events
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
        index_text(con, "story", rel_path, rel_path, title, body)


def _research_rows(path):
    data = read_json(path, {})
    return data.values() if isinstance(data, dict) else data


def refresh_research_status(con, root):
    from ..core.research import replay_events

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
