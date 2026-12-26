"""Deterministic, reasoner-verified text backfill for legacy_backfill records.

Promotes migrated `extraction_state='legacy_backfill'` records that have clear
linked persons, structured dates, places, and house numbers into canonical
structured `events` in `data/events/by-volume/<volume_id>.json` and marks those
records `extraction_state='complete'`.

Any ambiguous record or any record whose extracted event would introduce a new
hard reasoner error is automatically skipped and reported in the review queue.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from .calendars import PRECISIONS, baptism_date_from_birth_pair, fold_ascii, read_precision
from .db import connect_db, default_db_path, sync_db
from .reasoner import run_reasoner
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

_HOUSE_RE = re.compile(
    r"(?:čp\.?|č\.p\.?|č\.\s*d\.?|no\.?|nr\.?|n°|dům|domu)\s*(\d+[a-z]?)\b",
    re.I,
)
_GODPARENT_CTX_RE = re.compile(r"(?:kmotr|pathe|patin|levans|testis|witness|svědek|zeuge)", re.I)
_INFANT_DEATH_RE = re.compile(r"(?:mrtv[eě]\s+narozen|dvoj[cč]at|nemluvn|\bd[ií]t[eě](?:te)?\b)", re.I)


def _fold_umlaut(text: str) -> str:
    return text.replace("ue", "u").replace("oe", "o").replace("ae", "a")


def _norm_tokens(text: str) -> Set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", fold_ascii(text or "")) if len(t) >= 3}


def _build_place_matcher(places: Dict[str, Dict[str, Any]]) -> List[Tuple[str, str, re.Pattern]]:
    """Build sorted list of (place_id, norm_name, regex) longest-first for unambiguous matching."""
    entries: List[Tuple[int, str, str, re.Pattern]] = []
    for pid, pl in places.items():
        if not isinstance(pl, dict):
            continue
        names: List[str] = []
        if pl.get("name"):
            names.append(str(pl["name"]))
        for alias in pl.get("aliases") or []:
            if alias:
                names.append(str(alias))
        for hn in pl.get("historical_names") or []:
            if isinstance(hn, str) and hn:
                names.append(hn)
            elif isinstance(hn, dict) and hn.get("name"):
                names.append(str(hn["name"]))
        decl = pl.get("declension_re")
        if decl:
            try:
                entries.append((len(str(pl.get("name") or pid)) + 10, pid, fold_ascii(str(pl.get("name") or pid)), re.compile(rf"\b(?:{decl})\b", re.I)))
            except re.error:
                pass
        for nm in names:
            folded = fold_ascii(nm).strip()
            if len(folded) < 3:
                continue
            # Stem last character lightly for Czech/German inflections (Lhota/Lhote, Pisek/Pisku)
            esc = re.escape(folded)
            pat = re.compile(rf"\b{esc}(?:[aeiuy]|em|ov[aeiu]?|ach|ich)?\b", re.I)
            entries.append((len(folded), pid, folded, pat))
    entries.sort(key=lambda x: -x[0])
    return [(pid, nm, pat) for _, pid, nm, pat in entries]


def _build_address_index(addresses: Dict[str, Dict[str, Any]]) -> Dict[Tuple[str, str], str]:
    """Map (place_id, normalized_house_number) -> address_id."""
    idx: Dict[Tuple[str, str], str] = {}
    for aid, addr in addresses.items():
        if not isinstance(addr, dict):
            continue
        pid = addr.get("place_id")
        hn = str(addr.get("house_number") or "").strip().lower()
        if not hn and addr.get("label"):
            m = _HOUSE_RE.search(str(addr["label"]))
            if m:
                hn = m.group(1).lower()
        if pid and hn:
            idx[(str(pid), hn)] = aid
    return idx


def _match_place_and_address(
    rec: Dict[str, Any],
    place_matchers: List[Tuple[str, str, re.Pattern]],
    addr_index: Dict[Tuple[str, str], str],
    volume_place: Dict[str, str],
) -> Tuple[Optional[str], Optional[str]]:
    """Resolve canonical place_id and optional address_id from record title/summary/id/volume."""
    rid = str(rec.get("id") or "")
    title = str(rec.get("title") or "")
    summary = str(rec.get("summary") or "")
    trans = ""
    if isinstance(rec.get("transcription"), dict):
        trans = str(rec["transcription"].get("translation") or "")

    # 1. Check record ID prefix first (supports multi-word prefixes and German ue/oe/ae umlaut spellings)
    rid_folded = fold_ascii(rid)
    rid_umlaut = _fold_umlaut(rid_folded)
    matched_place: Optional[str] = None
    for pid, norm_nm, _ in place_matchers:
        pref = norm_nm.replace(" ", "_")
        pref_u = _fold_umlaut(pref)
        if len(pref) >= 4 and (rid_folded.startswith(pref + "_") or rid_umlaut.startswith(pref_u + "_")):
            matched_place = pid
            break

    # 2. Match against folded title, then summary, then translation
    for blob in (fold_ascii(title), fold_ascii(summary), fold_ascii(trans)):
        if matched_place:
            break
        if not blob:
            continue
        for pid, _, pat in place_matchers:
            if pat.search(blob):
                matched_place = pid
                break

    # 3. Fallback to volume's default place_id if known
    if not matched_place:
        vid = str(rec.get("volume_id") or "")
        if vid in volume_place:
            matched_place = volume_place[vid]

    matched_addr: Optional[str] = None
    if matched_place:
        # Look for house number in title first, then first 260 chars of summary/translation
        for blob in (title, summary[:260], trans[:260]):
            if not blob:
                continue
            m = _HOUSE_RE.search(blob)
            if m:
                hn = m.group(1).lower()
                if (matched_place, hn) in addr_index:
                    matched_addr = addr_index[(matched_place, hn)]
                    break

    return matched_place, matched_addr


def _name_match_score(person: Dict[str, Any], text_tokens: Set[str]) -> int:
    giv = _norm_tokens(person.get("given_name") or "")
    sur = _norm_tokens(person.get("surname") or "")
    score = 0
    for t in giv:
        # Handle Czech fleeting-e stems (Hynek->hynk, Pavel->pavl, Karel->karl)
        fleeting = (t[:-2] + t[-1]) if len(t) >= 5 and t[-2] == "e" else t
        if (
            t in text_tokens
            or any(tok.startswith(t[:3]) for tok in text_tokens if len(t) >= 3)
            or any(tok.startswith(fleeting) for tok in text_tokens if len(fleeting) >= 4)
        ):
            score += 3
            break
    for t in sur:
        # Strip Czech feminine -ova for stem match
        stem = t[:-3] if len(t) > 5 and t.endswith("ova") else t
        fleeting_s = (stem[:-2] + stem[-1]) if len(stem) >= 5 and stem[-2] == "e" else stem
        if (
            stem in text_tokens
            or any(tok.startswith(stem[:4]) for tok in text_tokens if len(stem) >= 4)
            or any(tok.startswith(fleeting_s) for tok in text_tokens if len(fleeting_s) >= 4)
        ):
            score += 2
            break
    return score


def _person_alive_in_year(person: Dict[str, Any], year: Optional[int], *, is_birth_event: bool = False, is_death_event: bool = False) -> bool:
    if year is None:
        return True
    by = person.get("birth_year")
    dy = person.get("death_year")
    if by is not None:
        if is_birth_event:
            if abs(year - by) > 2:
                return False
        else:
            if year < by:
                return False
    if dy is not None:
        if is_death_event:
            if abs(year - dy) > 2:
                return False
        else:
            if year > dy:
                return False
    return True


def _extract_event_for_record(
    rec: Dict[str, Any],
    linked_pids: List[str],
    persons: Dict[str, Dict[str, Any]],
    parents_of: Dict[str, Dict[str, str]],
    couples: Set[Tuple[str, str]],
    place_matchers: List[Tuple[str, str, re.Pattern]],
    addr_index: Dict[Tuple[str, str], str],
    volume_place: Dict[str, str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Build a single ontology-compliant event for a legacy_backfill record, or return (None, reason)."""
    rid = str(rec.get("id") or "")
    kind = str(rec.get("kind") or "other").strip().lower()
    date_obj = rec.get("date") if isinstance(rec.get("date"), dict) else {}
    year = date_obj.get("year")
    iso = date_obj.get("iso")
    month, day = date_obj.get("month"), date_obj.get("day")
    if kind == "baptism":
        # The record date is often the birth day of a "born / baptised" pair; the event takes the second day.
        transcription = rec.get("transcription") if isinstance(rec.get("transcription"), dict) else {}
        baptised = baptism_date_from_birth_pair(iso, str(date_obj.get("orig_text") or ""),
                                                str(transcription.get("orig") or ""))
        if baptised:
            iso = baptised
            year, month, day = (int(x) for x in baptised.split("-"))

    valid_pids = [pid for pid in dict.fromkeys(linked_pids) if pid in persons]
    if not valid_pids:
        return None, "no_linked_persons"

    if kind in ("baptism", "birth", "marriage", "death", "burial", "census") and year is None:
        return None, "missing_year"
    if read_precision(date_obj.get("precision")) not in PRECISIONS:
        return None, "unknown_precision"

    place_id, address_id = _match_place_and_address(rec, place_matchers, addr_index, volume_place)
    if kind in ("baptism", "marriage", "burial", "census") and not place_id:
        return None, "missing_place"

    title_text = str(rec.get("title") or "")
    title_tokens = _norm_tokens(title_text) | _norm_tokens(rid)
    participants: List[Dict[str, Any]] = []
    used: Set[str] = set()

    if kind in ("baptism", "birth"):
        # Identify principal (child): prefer birth_year match ±1 + title/id name match
        scored: List[Tuple[int, str]] = []
        for pid in valid_pids:
            p = persons[pid]
            sc = _name_match_score(p, title_tokens)
            by = p.get("birth_year")
            if by is not None and year is not None:
                diff = abs(by - year)
                if diff == 0:
                    sc += 20
                elif diff == 1:
                    sc += 12
                else:
                    sc -= 15
            # Penalize people who are parents of another linked person
            for other in valid_pids:
                if other != pid and pid in parents_of.get(other, {}).values():
                    sc -= 25
            scored.append((sc, pid))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if scored and scored[0][0] >= 3 and len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None, "ambiguous_principal"
        if not scored or scored[0][0] < 3 or not _person_alive_in_year(persons[scored[0][1]], year, is_birth_event=True):
            # Linked person(s) are only parents/godparents/relatives (child not yet a person node) -> safe mention event
            kind = "other"
            for pid in valid_pids:
                participants.append({"person_id": pid, "role": "mentioned"})
        else:
            principal_id = scored[0][1]
            participants.append({"person_id": principal_id, "role": "principal"})
            used.add(principal_id)

            p_rels = parents_of.get(principal_id, {})
            for role_key, exp_sex in (("father", "M"), ("mother", "F")):
                par_id = p_rels.get(role_key)
                if par_id and par_id in valid_pids and par_id not in used:
                    par = persons[par_id]
                    if par.get("sex") in (exp_sex, "U"):
                        # Basic biological sanity: parent born <= year - 13 and not dead long before
                        p_by = par.get("birth_year")
                        p_dy = par.get("death_year")
                        if (p_by is None or year is None or year - p_by >= 13) and (
                            p_dy is None or year is None or (year <= p_dy + (1 if role_key == "father" else 0))
                        ):
                            participants.append({"person_id": par_id, "role": role_key})
                            used.add(par_id)

            for pid in valid_pids:
                if pid not in used:
                    participants.append({"person_id": pid, "role": "mentioned"})
                    used.add(pid)

    elif kind == "marriage":
        # Find couple pair (M + F) among linked persons
        pair: Optional[Tuple[str, str]] = None
        best_pair_score = -1
        tied_pair = False
        for a in valid_pids:
            for b in valid_pids:
                if a == b:
                    continue
                pa, pb = persons[a], persons[b]
                if pa.get("sex") == "F" or pb.get("sex") == "M":
                    continue
                if pa.get("sex") != "M" or pb.get("sex") != "F":
                    continue
                if year is not None:
                    if not _person_alive_in_year(pa, year) or not _person_alive_in_year(pb, year):
                        continue
                    if (pa.get("birth_year") is not None and year - pa["birth_year"] < 14) or (
                        pb.get("birth_year") is not None and year - pb["birth_year"] < 14
                    ):
                        continue
                sc = _name_match_score(pa, title_tokens) + _name_match_score(pb, title_tokens)
                if (a, b) in couples or (b, a) in couples:
                    sc += 25
                # Never pair parents of another linked child who is named in the wedding title/id
                for other in valid_pids:
                    if other in (a, b):
                        continue
                    op = parents_of.get(other, {})
                    if a in op.values() and b in op.values() and _name_match_score(persons[other], title_tokens) >= 3:
                        sc -= 60
                if sc > best_pair_score:
                    best_pair_score = sc
                    pair = (a, b)
                    tied_pair = False
                elif sc == best_pair_score:
                    tied_pair = True
        if tied_pair and best_pair_score >= 10:
            return None, "ambiguous_couple"
        if not pair or best_pair_score < 10:
            # Only one spouse, parent, or witness is in persons -> safe source-mention event
            kind = "other"
            for pid in valid_pids:
                participants.append({"person_id": pid, "role": "mentioned"})
        else:
            groom_id, bride_id = pair
            participants.append({"person_id": groom_id, "role": "groom"})
            participants.append({"person_id": bride_id, "role": "bride"})
            used.update((groom_id, bride_id))
            for pid in valid_pids:
                if pid not in used:
                    participants.append({"person_id": pid, "role": "mentioned"})
                    used.add(pid)

    elif kind in ("death", "burial"):
        is_infant_death = bool(_INFANT_DEATH_RE.search(title_text))
        scored = []
        for pid in valid_pids:
            p = persons[pid]
            sc = _name_match_score(p, title_tokens)
            dy = p.get("death_year")
            if dy is not None and year is not None:
                diff = abs(dy - year)
                if diff == 0:
                    sc += 20
                elif diff == 1:
                    sc += 12
                else:
                    sc -= 15
            if p.get("birth_year") is not None and year is not None:
                if year < p["birth_year"]:
                    sc -= 30
                if is_infant_death and (year - p["birth_year"]) > 4:
                    sc -= 60
            scored.append((sc, pid))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if scored and scored[0][0] >= 3 and len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None, "ambiguous_deceased"
        if not scored or scored[0][0] < 3 or not _person_alive_in_year(persons[scored[0][1]], year, is_death_event=True):
            # Linked person(s) are parents/relatives of an unnamed/uncreated deceased child -> safe mention event
            kind = "other"
            for pid in valid_pids:
                participants.append({"person_id": pid, "role": "mentioned"})
        else:
            principal_id = scored[0][1]
            participants.append({"person_id": principal_id, "role": "principal"})
            used.add(principal_id)
            for pid in valid_pids:
                if pid not in used:
                    role = "spouse" if ((principal_id, pid) in couples or (pid, principal_id) in couples) else "mentioned"
                    participants.append({"person_id": pid, "role": role})
                    used.add(pid)

    elif kind == "census":
        alive_residents = [
            pid for pid in valid_pids
            if _person_alive_in_year(persons[pid], year)
        ]
        if not alive_residents:
            return None, "no_alive_census_residents"
        for pid in alive_residents:
            participants.append({"person_id": pid, "role": "resident"})
            used.add(pid)
        for pid in valid_pids:
            if pid not in used:
                participants.append({"person_id": pid, "role": "mentioned"})
                used.add(pid)

    else:
        # "other" / military / property / etc. -> safe mentioned/principal event
        ev_kind = "other"
        if year is None and not place_id:
            return None, "other_missing_date_and_place"
        if len(valid_pids) == 1:
            participants.append({"person_id": valid_pids[0], "role": "principal"})
        else:
            for pid in valid_pids:
                participants.append({"person_id": pid, "role": "mentioned"})
        kind = ev_kind

    ev_id = f"ev_bf_{rid}"
    event = {
        "id": ev_id,
        "kind": kind,
        "date": {
            "iso": iso,
            "year": year,
            "month": month,
            "day": day,
            "precision": read_precision(date_obj.get("precision")) if date_obj.get("precision") else ("exact" if iso and len(str(iso)) == 10 else ("year" if year else "unknown")),
            "orig_calendar": date_obj.get("orig_calendar") or "gregorian",
            "orig_text": date_obj.get("orig_text") or (str(iso) if iso else ""),
        },
        "place_id": place_id,
        "address_id": address_id,
        "detail": (str(rec.get("title") or "")[:200]).strip(),
        "participants": participants,
        "evidence": [{"record_id": rid, "confidence": "doc", "note": "backfilled from canonical transcription"}],
        "status": "accepted",
    }
    return event, None


def _load_graph_context(conn: sqlite3.Connection, store: CanonicalStore) -> Dict[str, Any]:
    persons: Dict[str, Dict[str, Any]] = {}
    for r in conn.execute(
        """
        SELECT p.id, p.given_name, p.surname, p.sex, pc.birth_year, pc.death_year, pc.derived_status
        FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
        """
    ).fetchall():
        persons[str(r["id"])] = {
            "id": str(r["id"]),
            "given_name": str(r["given_name"] or ""),
            "surname": str(r["surname"] or ""),
            "sex": str(r["sex"] or "U"),
            "birth_year": r["birth_year"],
            "death_year": r["death_year"],
            "derived_status": str(r["derived_status"] or "unk"),
        }

    parents_of: Dict[str, Dict[str, str]] = {}
    couples: Set[Tuple[str, str]] = set()
    for r in conn.execute(
        "SELECT kind, from_person_id, to_person_id, role FROM relationships WHERE status = 'accepted'"
    ).fetchall():
        k = str(r["kind"])
        f_id, t_id = str(r["from_person_id"]), str(r["to_person_id"])
        role = str(r["role"] or "")
        if k == "parent_child" and role in ("father", "mother"):
            parents_of.setdefault(t_id, {})[role] = f_id
        elif k == "couple":
            couples.add((f_id, t_id))
            couples.add((t_id, f_id))

    linked_by_rec: Dict[str, List[str]] = {}
    for r in conn.execute("SELECT person_id, record_id FROM person_records").fetchall():
        linked_by_rec.setdefault(str(r["record_id"]), []).append(str(r["person_id"]))

    already_ev_recs: Set[str] = {
        str(r["record_id"])
        for r in conn.execute("SELECT DISTINCT record_id FROM event_evidence WHERE record_id IS NOT NULL").fetchall()
    }

    places = read_json(store.places_path(), {}) or {}
    addresses = read_json(store.addresses_path(), {}) or {}
    volumes = read_json(store.volumes_path(), {}) or {}
    place_matchers = _build_place_matcher(places)
    volume_place: Dict[str, str] = {}
    for vid, v in volumes.items():
        if not isinstance(v, dict):
            continue
        if v.get("place_id") and v["place_id"] in places:
            volume_place[str(vid)] = str(v["place_id"])
            continue
        vblob = fold_ascii(f"{v.get('parish') or ''} {v.get('title') or ''}")
        if vblob.strip():
            for pid, _, pat in place_matchers:
                if pat.search(vblob):
                    volume_place[str(vid)] = pid
                    break

    return {
        "persons": persons,
        "parents_of": parents_of,
        "couples": couples,
        "linked_by_rec": linked_by_rec,
        "already_ev_recs": already_ev_recs,
        "place_matchers": place_matchers,
        "addr_index": _build_address_index(addresses),
        "volume_place": volume_place,
    }


def _iter_legacy_records(store: CanonicalStore) -> List[Tuple[str, str, Dict[str, Any]]]:
    """Return [(shard_path, record_id, record_dict)] for all extraction_state='legacy_backfill' records."""
    rec_dir = os.path.join(store.data_dir, "records")
    out: List[Tuple[str, str, Dict[str, Any]]] = []
    if not os.path.isdir(rec_dir):
        return out
    for fn in sorted(os.listdir(rec_dir)):
        if not fn.endswith(".json") or fn.startswith(".tmp_"):
            continue
        shard_path = os.path.join(rec_dir, fn)
        data = read_json(shard_path, {}) or {}
        for rid, rec in sorted(data.items()):
            if isinstance(rec, dict) and rec.get("extraction_state") == "legacy_backfill":
                out.append((shard_path, rid, rec))
    return out


def backfill_records(
    root: str,
    db_path: Optional[str] = None,
    *,
    dry_run: bool = True,
    limit: Optional[int] = None,
    kinds: Optional[List[str]] = None,
    verify_reasoner: bool = True,
) -> Dict[str, Any]:
    """Analyze or apply deterministic text backfill across legacy_backfill records."""
    db_p = db_path or default_db_path(root)
    sync_db(root, db_path=db_p)
    store = CanonicalStore(root)

    conn = connect_db(db_p, read_only=True)
    try:
        ctx = _load_graph_context(conn, store)
        baseline_hard: Set[Tuple[str, str]] = set()
        if verify_reasoner:
            base_rep = run_reasoner(conn, write_results=False, only_main_component=True)
            for f in base_rep.get("hard", []):
                baseline_hard.add((str(f.get("rule_id")), ",".join(sorted(str(x) for x in f.get("entity_ids") or []))))
    finally:
        conn.close()

    kind_set = {k.lower() for k in kinds} if kinds else None
    legacy_rows = _iter_legacy_records(store)

    planned: List[Tuple[str, str, str, Dict[str, Any]]] = []
    queued: List[Dict[str, Any]] = []
    queued_reasons: Dict[str, int] = {}

    for shard_path, rid, rec in legacy_rows:
        rkind = str(rec.get("kind") or "other").lower()
        if kind_set and rkind not in kind_set:
            continue
        if rid in ctx["already_ev_recs"]:
            planned.append((shard_path, rid, str(rec.get("volume_id") or "unknown"), {}))
            continue

        ev, reason = _extract_event_for_record(
            rec,
            ctx["linked_by_rec"].get(rid, []),
            ctx["persons"],
            ctx["parents_of"],
            ctx["couples"],
            ctx["place_matchers"],
            ctx["addr_index"],
            ctx["volume_place"],
        )
        if ev is None:
            queued_reasons[reason or "unknown"] = queued_reasons.get(reason or "unknown", 0) + 1
            queued.append({"record_id": rid, "kind": rkind, "reason": reason or "unknown"})
            continue

        planned.append((shard_path, rid, str(rec.get("volume_id") or "unknown"), ev))
        if limit is not None and len(planned) >= limit:
            break

    by_kind_ready: Dict[str, int] = {}
    with_addr = 0
    for _, _, _, ev in planned:
        ek = ev.get("kind", "already_linked") if ev else "already_linked"
        by_kind_ready[ek] = by_kind_ready.get(ek, 0) + 1
        if ev and ev.get("address_id"):
            with_addr += 1

    if dry_run or not planned:
        return {
            "dry_run": dry_run,
            "total_legacy_scanned": len(legacy_rows),
            "ready_count": len(planned),
            "ready_with_address": with_addr,
            "ready_by_kind": by_kind_ready,
            "queued_count": len(queued),
            "queued_by_reason": queued_reasons,
            "applied_count": 0,
            "rolled_back_reasoner": 0,
            "queued_sample": queued[:25],
        }

    # Apply atomically under workspace lock, then verify reasoner and roll back any event causing a new hard error
    applied_events_by_shard: Dict[str, Dict[str, Dict[str, Any]]] = {}
    record_updates_by_shard: Dict[str, List[str]] = {}
    ev_to_rec: Dict[str, Tuple[str, str, str]] = {}

    for shard_path, rid, vol_id, ev in planned:
        record_updates_by_shard.setdefault(shard_path, []).append(rid)
        if ev:
            ev_path = store.event_shard_path(ev, {rid: vol_id})
            applied_events_by_shard.setdefault(ev_path, {})[ev["id"]] = ev
            ev_to_rec[ev["id"]] = (shard_path, rid, ev_path)

    with workspace_lock(root):
        for ev_path, ev_map in applied_events_by_shard.items():
            store.upsert_sharded_dict(ev_path, ev_map)
        for rec_path, rids in record_updates_by_shard.items():
            cur = read_json(rec_path, {}) or {}
            changed = False
            for rid in rids:
                if rid in cur and isinstance(cur[rid], dict):
                    cur[rid]["extraction_state"] = "complete"
                    changed = True
            if changed:
                write_json_atomic(rec_path, cur)

        sync_db(root, db_path=db_p)

        rolled_back = 0
        if verify_reasoner:
            already_dropped: Set[str] = set()
            for _ in range(3):
                con2 = connect_db(db_p, read_only=True)
                try:
                    rep2 = run_reasoner(con2, write_results=False, only_main_component=True)
                finally:
                    con2.close()

                direct_ev_ids: Set[str] = set()
                bad_person_ids: Set[str] = set()
                for f in rep2.get("hard", []):
                    sig = (str(f.get("rule_id")), ",".join(sorted(str(x) for x in f.get("entity_ids") or [])))
                    if sig in baseline_hard:
                        continue
                    for eid in f.get("entity_ids") or []:
                        es = str(eid)
                        if es.startswith("ev_bf_"):
                            direct_ev_ids.add(es)
                        else:
                            bad_person_ids.add(es)
                    for line in f.get("explanation_chain") or []:
                        for m_ev in re.findall(r"\bev_bf_[A-Za-z0-9_.-]+\b", str(line)):
                            direct_ev_ids.add(m_ev)

                # Prefer surgical rollback of directly cited ev_bf_* events; only fall back to person-level
                # rollback of vital events if no ev_bf_* was explicitly cited in the hard finding.
                ev_ids_to_drop: Set[str] = {e for e in direct_ev_ids if e in ev_to_rec and e not in already_dropped}
                if not ev_ids_to_drop and bad_person_ids:
                    for ev_map in applied_events_by_shard.values():
                        for ev_id, ev in ev_map.items():
                            if ev_id in already_dropped or ev.get("kind") == "other":
                                continue
                            pids = {str(p.get("person_id")) for p in ev.get("participants") or []}
                            if pids & bad_person_ids:
                                ev_ids_to_drop.add(ev_id)

                if not ev_ids_to_drop:
                    break

                drop_by_ev_path: Dict[str, List[str]] = {}
                revert_by_rec_path: Dict[str, List[str]] = {}
                for ev_id in sorted(ev_ids_to_drop):
                    already_dropped.add(ev_id)
                    rec_path, rid, ev_path = ev_to_rec[ev_id]
                    drop_by_ev_path.setdefault(ev_path, []).append(ev_id)
                    revert_by_rec_path.setdefault(rec_path, []).append(rid)
                    queued_reasons["reasoner_hard_conflict"] = queued_reasons.get("reasoner_hard_conflict", 0) + 1
                    queued.append({"record_id": rid, "kind": "rolled_back", "reason": "reasoner_hard_conflict"})
                    rolled_back += 1

                for ev_path, keys in drop_by_ev_path.items():
                    store.delete_from_sharded_dict(ev_path, keys)
                for rec_path, rids in revert_by_rec_path.items():
                    cur = read_json(rec_path, {}) or {}
                    for rid in rids:
                        if rid in cur and isinstance(cur[rid], dict):
                            cur[rid]["extraction_state"] = "legacy_backfill"
                    write_json_atomic(rec_path, cur)

                sync_db(root, db_path=db_p)

        # Persist remaining queue for targeted follow-up (data/backfill_queue.json)
        queue_path = os.path.join(store.data_dir, "backfill_queue.json")
        write_json_atomic(queue_path, {
            "remaining_count": len(queued),
            "by_reason": queued_reasons,
            "items": queued,
        })

    return {
        "dry_run": False,
        "total_legacy_scanned": len(legacy_rows),
        "ready_count": len(planned),
        "ready_with_address": with_addr,
        "ready_by_kind": by_kind_ready,
        "applied_count": len(planned) - rolled_back,
        "rolled_back_reasoner": rolled_back,
        "queued_count": len(queued),
        "queued_by_reason": queued_reasons,
        "queued_sample": queued[:25],
    }
