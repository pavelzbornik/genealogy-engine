"""FamilySearch local-tree bridge reading directly from unified genealogy-engine SQLite.

Produces canonical local person snapshots (never including living persons, respecting FS privacy rules)
for `fs_sync.py` after Phase 3 cutover.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from typing import Any, Dict, List

from .db import connect_db, default_db_path, sync_db


def export_fs_local_view(con: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Return canonical non-living local persons keyed by `person_id`, with parents, spouses, vitals, and FS IDs."""
    persons = [
        dict(r)
        for r in con.execute("""
            SELECT p.id, p.given_name, p.surname, p.full_name, p.sex, p.familysearch_id,
                   pc.in_main_component, pc.primary_kekule, pc.is_living, pc.derived_status,
                   pc.birth_year, pc.birth_date, pc.birth_place_id,
                   pc.death_year, pc.death_date, pc.death_place_id
            FROM persons p
            JOIN person_computed pc ON pc.person_id = p.id
            WHERE pc.is_living = 0
            ORDER BY p.id
        """)
    ]
    places = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM places")}
    parents: Dict[str, Dict[str, str]] = defaultdict(dict)
    spouses: Dict[str, List[str]] = defaultdict(list)
    for r in con.execute("SELECT kind, from_person_id, to_person_id, role FROM relationships WHERE status='accepted'"):
        if r["kind"] == "parent_child" and r["role"] in ("father", "mother"):
            parents[r["to_person_id"]][r["role"]] = r["from_person_id"]
        elif r["kind"] == "couple":
            spouses[r["from_person_id"]].append(r["to_person_id"])
            spouses[r["to_person_id"]].append(r["from_person_id"])

    out: Dict[str, Dict[str, Any]] = {}
    for p in persons:
        pid = p["id"]
        out[pid] = {
            "id": pid,
            "full_name": p["full_name"],
            "given_name": p["given_name"],
            "surname": p["surname"],
            "sex": p["sex"],
            "fs_id": p["familysearch_id"],
            "kekule": p["primary_kekule"],
            "in_main_component": bool(p["in_main_component"]),
            "status": p["derived_status"],
            "birth": {"date": p["birth_date"], "year": p["birth_year"], "place": places.get(p["birth_place_id"] or "")},
            "death": {"date": p["death_date"], "year": p["death_year"], "place": places.get(p["death_place_id"] or "")},
            "parents": dict(parents.get(pid, {})),
            "spouses": sorted(set(spouses.get(pid, []))),
        }
    return out


def fs_id_duplicates(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Return any FamilySearch ID assigned to more than one canonical person."""
    rows = con.execute("""
        SELECT familysearch_id, GROUP_CONCAT(id, ',') AS pids, COUNT(*) AS cnt
        FROM persons
        WHERE familysearch_id IS NOT NULL AND familysearch_id <> ''
        GROUP BY familysearch_id
        HAVING COUNT(*) > 1
    """).fetchall()
    return [{"fs_id": r["familysearch_id"], "person_ids": r["pids"].split(","), "count": r["cnt"]} for r in rows]


def load_local_from_engine(root, db_path=None):
    """Build the sync tool's local person dictionary from the engine projection."""
    sync_db(str(root), db_path=str(db_path) if db_path else None)
    with closing(connect_db(str(db_path or default_db_path(str(root))), read_only=True)) as con:
        view = export_fs_local_view(con)
        local = {}
        for pid, p in view.items():
            keys = [["kekule", str(p["kekule"])]] if p["kekule"] else []
            keys += [["ged", r[0]] for r in con.execute(
                "SELECT legacy_id FROM person_legacy_ids WHERE person_id=? ORDER BY legacy_id", (pid,))]
            if not keys:
                keys = [["engine", pid]]
            birth = p["birth"]["date"] or (str(p["birth"]["year"]) if p["birth"]["year"] else None)
            if birth and not birth.startswith("+"):
                birth = "+" + birth
            local[pid] = dict(name=p["full_name"], st=p["status"], living=False,
                              birth=birth, fs=p["fs_id"], keys=keys, facts=[], sources=[],
                              records=[], parents=[x for x in p["parents"].values() if x in view],
                              spouses=[x for x in p["spouses"] if x in view], children=[], relation_evidence={},
                              unmapped_keys=[], in_main_component=p["in_main_component"])
        for pid, person in local.items():
            for parent in person["parents"]:
                local[parent]["children"].append(pid)
        for row in con.execute("""SELECT DISTINCT pr.person_id, r.id, r.url, r.title,
                                         r.scan, r.orig_text, r.translation_text, v.title
                                  FROM person_records pr JOIN records r ON r.id=pr.record_id
                                  LEFT JOIN volumes v ON v.id=r.volume_id
                                  WHERE pr.confidence='doc' AND pr.via <> 'relationship'"""):
            pid, record, url, title, scan, original, translation, volume = row
            if pid in local:
                local[pid]["records"].append(record)
                if url:
                    local[pid]["sources"].append(dict(url=url, title=title or record, record=record,
                                                       reason="Zápis přečtený ze snímku", scan=scan,
                                                       volume_title=volume, transcription=original,
                                                       translation=translation))
        kinds = {"birth": "Birth", "baptism": "Christening", "death": "Death", "burial": "Burial", "marriage": "Marriage"}
        for row in con.execute("""SELECT ep.person_id, e.kind, e.date_iso, e.year, r.id, r.url, r.title, e.id
                                  FROM events e JOIN event_participants ep ON ep.event_id=e.id
                                  JOIN event_evidence ee ON ee.event_id=e.id AND ee.confidence='doc'
                                  JOIN records r ON r.id=ee.record_id
                                  WHERE e.status='accepted'
                                    AND (ep.role='principal' OR (e.kind='marriage'
                                         AND ep.role IN ('spouse', 'groom', 'bride')))"""):
            pid, kind, date, year, record, url, title, event_id = row
            if pid not in local or kind not in kinds or not url or not (date or year):
                continue
            fact = dict(type=kinds[kind], date="+" + str(date or year).lstrip("+"), image=url,
                        reason=title or record, record=record)
            if kind == "marriage":
                partners = [r[0] for r in con.execute("SELECT person_id FROM event_participants WHERE event_id=? AND person_id<>?", (event_id, pid)) if r[0] in local]
                if len(partners) == 1:
                    fact["spouse"] = partners[0]
            local[pid]["facts"].append(fact)
        for row in con.execute("""SELECT rel.kind, rel.from_person_id, rel.to_person_id, r.id, r.url, r.title
                                  FROM relationships rel
                                  JOIN relationship_evidence re ON re.relationship_id=rel.id AND re.confidence='doc'
                                  JOIN records r ON r.id=re.record_id
                                  WHERE rel.status='accepted' AND r.url IS NOT NULL AND r.url <> ''"""):
            rkind, from_id, to_id, rec_id, url, title = row
            if from_id not in local or to_id not in local:
                continue
            ev_obj = dict(image=url, reason=title or rec_id, record=rec_id)
            if rkind == "parent_child":
                local[to_id]["relation_evidence"].setdefault(from_id, ev_obj)
                local[from_id]["relation_evidence"].setdefault(to_id, ev_obj)
            elif rkind == "couple":
                local[from_id]["relation_evidence"].setdefault(to_id, ev_obj)
                local[to_id]["relation_evidence"].setdefault(from_id, ev_obj)
        return local


def write_mappings_to_engine(root, mappings, db_path=None):
    """Validate the entire batch before saving canonical IDs."""
    from .edits import set_fs_id

    target = str(db_path or default_db_path(str(root)))
    sync_db(str(root), db_path=target)
    resolved = []
    with closing(connect_db(target, read_only=True)) as con:
        for mapping in mappings:
            key = str(mapping.get("local") or mapping.get("key") or "")
            row = con.execute("SELECT p.id, pc.is_living, p.familysearch_id FROM persons p JOIN person_computed pc ON pc.person_id=p.id WHERE p.id=?", (key,)).fetchone()
            if row is None and key.startswith("k:"):
                row = con.execute("SELECT p.id, pc.is_living, p.familysearch_id FROM persons p JOIN person_computed pc ON pc.person_id=p.id WHERE pc.primary_kekule=?", (key[2:],)).fetchone()
            if row is None:
                legacy = key[2:] if key.startswith("g:") else key
                row = con.execute("SELECT p.id, pc.is_living, p.familysearch_id FROM persons p JOIN person_computed pc ON pc.person_id=p.id JOIN person_legacy_ids l ON l.person_id=p.id WHERE l.legacy_id=?", (legacy,)).fetchone()
            fs_id = mapping.get("fs")
            if row is None or row[1] != 0:
                raise ValueError("Unknown or living person: " + key)
            if not isinstance(fs_id, str) or not re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]{2,4}", fs_id):
                raise ValueError("Invalid ID mapping")
            if row[2] and row[2] != fs_id:
                raise ValueError("FamilySearch ID conflict: " + key)
            owner = con.execute("SELECT id FROM persons WHERE familysearch_id=? AND id<>?", (fs_id, row[0])).fetchone()
            if owner or any((other_id == row[0] and other_fs != fs_id) or
                            (other_id != row[0] and other_fs == fs_id)
                            for other_id, other_fs in resolved):
                raise ValueError("FamilySearch ID conflict: " + key)
            resolved.append((row[0], fs_id))
    for pid, fs_id in dict.fromkeys(resolved):
        set_fs_id(str(root), pid, fs_id, db_path=target)


def engine_search_relatives(con, local):
    mapped = {key for key, p in local.items() if p.get("fs") and not p.get("mapping_conflicts")}
    hints = defaultdict(set)
    for row in con.execute("SELECT kind, from_person_id, to_person_id FROM relationships WHERE status='accepted'"):
        kind, first, second = row
        if first not in local or second not in local:
            continue
        if kind == "parent_child" and first in mapped:
            hints[second].add("rodič s ID")
        elif kind == "couple":
            if first in mapped:
                hints[second].add("partner s ID")
            if second in mapped:
                hints[first].add("partner s ID")
    return {key: sorted(values) for key, values in hints.items()}


# A log counts as a FamilySearch search when it says so in English or, in old workspace logs, in Czech
# ("hledání", "nenalezen"). "\bsearch" needs a word start, so "FamilySearch" on its own does not count.
_SEARCH_WORDS = re.compile(r"\bsearch|\bnot found\b|\bno match|\bno results?\b|\bnothing found\b|hled|nena", re.I)


def engine_profile_history(con, local):
    marker_pattern = re.compile(r"<!-- fs-profile-search:v1 ([A-Za-z0-9_@:.-]+) ([a-f0-9]{24}) (\d{4}-\d{2}-\d{2}) -->")
    notes, completed = {}, {}
    aliases = {key: key for key in local}
    aliases.update({("g:" if group == "ged" else "k:") + str(value): key
                    for key, person in local.items() for group, value in person["keys"]
                    if group in ("ged", "kekule")})
    rows = con.execute("SELECT id, log_date, text, source_file FROM search_log ORDER BY log_date DESC, id DESC")
    for ident, date, body, source in rows:
        note = dict(line=ident, date=date)
        marker = marker_pattern.fullmatch(body.strip())
        if marker and marker[1] in aliases:
            key = aliases[marker[1]]
            completed.setdefault((key, marker[2]), note)
            notes.setdefault(key, []).append(dict(note, possible=False))
        elif re.search(r"\b(?:familysearch|fs)\b", body, re.I) and _SEARCH_WORDS.search(body):
            for pid, how in con.execute("SELECT person_id, how FROM search_log_persons WHERE log_id=?", (ident,)):
                if pid in local and len(notes.setdefault(pid, [])) < 3:
                    notes[pid].append(dict(note, possible=how == "name"))
    return notes, completed


def engine_evidence_queue(con):
    """Canonical-engine equivalent of `fs_sync.sqlite_evidence_queue` (never includes living persons)."""
    from .calendars import fold_ascii

    rows = con.execute("""
        WITH births AS (
            SELECT ep.person_id AS pid, MIN(e.date_iso) AS birth
            FROM events e
            JOIN event_participants ep ON ep.event_id = e.id AND ep.role = 'principal'
            WHERE e.kind = 'birth' AND e.status = 'accepted'
              AND e.date_iso GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            GROUP BY ep.person_id
            HAVING COUNT(DISTINCT e.date_iso) = 1
        ), edges AS (
            SELECT to_person_id AS person, from_person_id AS relative, 'rodič' AS relation
            FROM relationships WHERE kind = 'parent_child' AND status = 'accepted'
            UNION
            SELECT from_person_id, to_person_id, 'partner'
            FROM relationships WHERE kind = 'couple' AND status = 'accepted'
            UNION
            SELECT to_person_id, from_person_id, 'partner'
            FROM relationships WHERE kind = 'couple' AND status = 'accepted'
        ), unique_ids AS (
            SELECT familysearch_id AS fs FROM persons
            WHERE familysearch_id IS NOT NULL AND familysearch_id <> ''
            GROUP BY familysearch_id HAVING COUNT(*) = 1
        )
        SELECT DISTINCT p.id, pc.primary_kekule, p.full_name, b.birth, e.relation,
                        rel.id, rel.full_name, rel.familysearch_id,
                        r.id, r.kind, COALESCE(NULLIF(r.date_iso, ''), r.date_text), r.url, r.orig_text
        FROM persons p
        JOIN person_computed pc ON pc.person_id = p.id
        JOIN births b ON b.pid = p.id
        JOIN edges e ON e.person = p.id
        JOIN persons rel ON rel.id = e.relative AND rel.id <> p.id
        JOIN person_computed rel_pc ON rel_pc.person_id = rel.id AND rel_pc.is_living = 0
        JOIN unique_ids u ON u.fs = rel.familysearch_id
        JOIN person_records pr ON pr.person_id = p.id
        JOIN records r ON r.id = pr.record_id
        WHERE pc.is_living = 0 AND COALESCE(p.familysearch_id, '') = '' AND TRIM(r.orig_text) <> ''
        ORDER BY p.id, e.relation, rel.id, r.id
    """)
    kind_map = {"birth": "N", "baptism": "N", "marriage": "O", "death": "Z", "burial": "Z", "census": "S"}
    people = {}
    for pid, k, name, birthday, relation, related, related_name, rel_fs, rec_id, rkind, rdate, url, orig in rows:
        if not birthday or not url or not str(url).startswith(("http://", "https://")) or not str(orig).strip():
            continue
        birth_key = "+" + str(birthday).lstrip("+")
        p = people.setdefault(
            pid,
            dict(
                gid=pid,
                local=pid,
                name=name,
                k=k,
                birth=birth_key,
                relatives={},
                records={},
                birth_records=[],
            ),
        )
        p["relatives"][(relation, related)] = dict(gid=related, name=related_name, fs=rel_fs, relation=relation)
        mapped_kind = kind_map.get(str(rkind or ""), str(rkind or ""))
        p["records"][rec_id] = dict(record=rec_id, kind=mapped_kind, date=rdate or "", image=url, orig=orig)

    for p in people.values():
        p["relatives"] = list(p["relatives"].values())
        p["records"] = list(p["records"].values())
        p["birth_records"] = [
            r["record"]
            for r in p["records"]
            if r["kind"] == "N" and r["date"] and ("+" + str(r["date"]).lstrip("+")) == p["birth"]
        ]
        rel_names = [set(re.findall(r"\w+", fold_ascii(r["name"]).lower())) for r in p["relatives"]]
        for record in p["records"]:
            excerpts = []
            for part in re.split(r"[\n|]", record["orig"]):
                words = set(re.findall(r"\w+", fold_ascii(part).lower()))
                if (
                    any(nm and nm <= words for nm in rel_names)
                    or words & {"narozeni", "narozen", "narozena", "geboren", "geburt", "birth"}
                ):
                    excerpts.append(part.strip())
            record["excerpts"] = excerpts[:6]
    ordered = sorted(
        people.values(),
        key=lambda p: (not p["birth_records"], not p["k"], p["k"] or 0, -len(p["relatives"]), p["name"], p["gid"]),
    )
    return dict(schema="rodokmen.fs-evidence-queue.v1", people=ordered)


def log_profile_search_to_engine(root, plan, key, db_path=None):
    """Append a verified negative manual FS profile search marker into canonical `search_log`."""
    import datetime as dt
    from .writer import append_search_log

    if plan.get("schema") != "rodokmen.fs-plan.v1" or not re.fullmatch(r"[A-Za-z0-9_@:.-]+", str(key or "")):
        raise ValueError("Use a local key from the sync plan.")
    row = next(
        (
            r
            for group in ("missing_ids", "missing_ids_other", "missing_ids_deferred")
            for r in plan.get(group, [])
            if r["local"] == key
        ),
        {},
    )
    scope = row.get("search_scope", "")
    if not re.fullmatch(r"[a-f0-9]{24}", scope):
        raise ValueError("The plan has no search with saved clues. Run a new diff.")

    target = str(db_path or default_db_path(str(root)))
    sync_db(str(root), db_path=target)
    marker_prefix = f"<!-- fs-profile-search:v1 {key} {scope} "
    with closing(connect_db(target, read_only=True)) as con:
        existing = con.execute(
            "SELECT 1 FROM search_log WHERE text LIKE ? LIMIT 1", (marker_prefix + "%",)
        ).fetchone()
    if existing:
        return False
    today = dt.date.today().isoformat()
    marker = f"<!-- fs-profile-search:v1 {key} {scope} {today} -->"
    append_search_log(
        str(root),
        {
            "id": f"fs_profile_search_{key}_{scope}",
            "date": today,
            "outcome": "not_found",
            "persons": [{"id": key, "role": "searched", "how": "id"}] if not str(key).startswith(("k:", "g:")) else [],
            "text": marker,
        },
        db_path=target,
    )
    return True


def log_fs_result_to_engine(root, result, plan, ledger_path, db_path=None):
    import hashlib
    from .storage import read_json, write_json_atomic
    from .writer import append_search_log

    if result.get("schema") != "rodokmen.fs-result.v1" or result.get("plan_id") != plan["id"]:
        raise ValueError("The result does not belong to the plan")
    allowed = {item["id"]: item for item in plan["items"]}
    entries = result.get("items", [])
    if any(entry.get("id") not in allowed for entry in entries):
        raise ValueError("The result has an item that is not in the plan")
    successful = [entry for entry in entries if entry.get("status") in ("applied", "skipped") or
                  (entry.get("status") == "unlinked" and (entry.get("new_pid") or entry.get("new_pids")))]
    if not successful:
        return
    marker = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    log_id = "fs_sync_" + marker
    target = str(db_path or default_db_path(str(root)))
    with closing(connect_db(target, read_only=True)) as con:
        exists = con.execute("SELECT 1 FROM search_log WHERE id=?", (log_id,)).fetchone()
    if not exists:
        append_search_log(str(root), {"id": log_id, "text": "FamilySearch synchronizace, plán " + plan["id"] +
                          ": " + str(len(successful)) + " potvrzených položek."}, db_path=target)
    ledger = read_json(str(ledger_path), {})
    for entry in successful:
        item = allowed[entry["id"]]
        if ledger.get(entry["id"], {}).get("status") in ("applied", "skipped"):
            continue
        ledger[entry["id"]] = dict(status=entry["status"], plan=plan["id"], kind=item["kind"],
                                    fs=item.get("pid"), image=item["image"],
                                    **{k: entry[k] for k in ("new_pid", "partner_pid", "new_pids") if entry.get(k)})
    write_json_atomic(str(ledger_path), ledger)
    # Persons created on FamilySearch get their new ID on the local person right away.
    mappings = []
    for entry in successful:
        item = allowed[entry["id"]]
        if item["kind"] not in ("new-person", "new-family"):
            continue
        if entry.get("new_pid") and item.get("local"):
            mappings.append({"local": item["local"], "fs": entry["new_pid"]})
        if entry.get("partner_pid") and (item.get("partner_new") or {}).get("local"):
            mappings.append({"local": item["partner_new"]["local"], "fs": entry["partner_pid"]})
        mappings += [{"local": key, "fs": fs_id} for key, fs_id in (entry.get("new_pids") or {}).items()]
    if mappings:
        write_mappings_to_engine(root, mappings, db_path=target)
