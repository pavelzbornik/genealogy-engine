"""Locked edits to canonical registries and existing records."""
import glob
import os
import re

from .db import sync_db
from .ontology import load_ontology
from .writer import _normalize_date_field
from .write_checks import check_changes, refresh_reasoner
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic



def _sync_result(root, db_path, reasoner=False):
    try:
        return {'sync': (refresh_reasoner if reasoner else sync_db)(root, db_path=db_path)}
    except Exception as exc:
        return {'sync_error': str(exc)}


def upsert_registry(root, kind, entity_id, fields, db_path=None):
    if kind not in ("volumes", "places", "addresses", "documents"):
        raise ValueError("Unknown registry")
    if not isinstance(entity_id, str) or not entity_id.strip() or not isinstance(fields, dict):
        raise ValueError("Expected an ID and an object")
    if kind in ("documents", "addresses") and fields.get("id", entity_id) != entity_id:
        raise ValueError(f"{kind[:-1].capitalize()} ID does not match key")
    store = CanonicalStore(root)
    path = getattr(store, kind + "_path")()
    with workspace_lock(root):
        if kind == "addresses":
            place_id = fields.get("place_id")
            if place_id and place_id not in read_json(store.places_path(), {}):
                raise ValueError("Unknown place: " + str(place_id))
        data = read_json(path, {})
        was_list = isinstance(data, list) and kind == "documents"
        if isinstance(data, list) and kind == "documents":
            data = {item["id"]: item for item in data}
        data[entity_id] = dict(data.get(entity_id, {}), **fields)
        if kind in ("documents", "addresses", "places", "volumes"):
            data[entity_id]["id"] = entity_id
        if was_list:
            data = list(data.values())
        write_json_atomic(path, data)
        result = _sync_result(root, db_path)
    return dict({"id": entity_id}, **result)


def set_boxes(root, record_id, boxes, note="", db_path=None):
    if not isinstance(boxes, list) or not boxes:
        raise ValueError("At least one box is required")
    for box in boxes:
        if (not isinstance(box, list) or len(box) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in box)):
            raise ValueError("Invalid box: expected x0,y0,x1,y1 in 0..1")
        rounded = [round(v, 3) for v in box]
        if not (0 <= rounded[0] < rounded[2] <= 1 and 0 <= rounded[1] < rounded[3] <= 1):
            raise ValueError("Invalid box after rounding")
    store = CanonicalStore(root)
    with workspace_lock(root):
        for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
            records = read_json(path, {})
            if record_id in records:
                records[record_id].update(boxes=[[round(v, 3) for v in b] for b in boxes],
                                          crop_status="ok", crop_note=note)
                write_json_atomic(path, records)
                result = _sync_result(root, db_path)
                return dict({"id": record_id}, **result)
        raise ValueError("Unknown record: " + record_id)


def set_fs_id(root, person_id, fs_id, db_path=None):
    if fs_id is not None and (not isinstance(fs_id, str) or not re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]{3}", fs_id)):
        raise ValueError("Invalid FamilySearch ID")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        if fs_id is not None:
            for other_path in glob.glob(os.path.join(store.data_dir, "persons", "*.json")):
                for other_id, other in read_json(other_path, {}).items():
                    if other_id != person_id and (other.get("external_ids") or {}).get("familysearch") == fs_id:
                        raise ValueError("FamilySearch ID already used by " + other_id)
        external = persons[person_id]["external_ids"] = persons[person_id].get("external_ids") or {}
        if fs_id is None:
            external.pop("familysearch", None)
        else:
            external["familysearch"] = fs_id
        write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id}, **result)


def link_person_record(root, person_id, record_id, db_path=None):
    store = CanonicalStore(root)
    with workspace_lock(root):
        if person_id not in read_json(store.person_shard_path(person_id), {}):
            raise ValueError("Unknown person: " + person_id)
        if not any(record_id in read_json(path, {}) for path in
                   glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
            raise ValueError("Unknown record: " + record_id)
        path = store.legacy_record_links_path()
        links = read_json(path, [])
        if not any(x["person_id"] == person_id and x["record_id"] == record_id for x in links):
            links.append({"person_id": person_id, "record_id": record_id, "origin": "engine"})
            write_json_atomic(path, links)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "record_id": record_id}, **result)


def add_name_variant(root, person_id, name, record_id=None, db_path=None):
    name = (name or "").strip()
    if not name:
        raise ValueError("Non-empty name variant is required")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        variants = persons[person_id].get("name_variants")
        if not isinstance(variants, list):
            variants = []
        entry = {"name": name}
        if record_id:
            entry["record_id"] = record_id
        already = any(
            (v.get("name") == name and (not record_id or v.get("record_id") == record_id))
            if isinstance(v, dict) else (v == name)
            for v in variants
        )
        if not already:
            variants.append(entry)
            persons[person_id]["name_variants"] = variants
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "name": name, "record_id": record_id}, **result)


def correct_person_event(root, person_id, event_id, changes, db_path=None):
    allowed = ("date", "place_id", "status", "conflict_note", "detail")
    if not isinstance(changes, dict) or not changes or set(changes) - set(allowed):
        extra = sorted(set(changes) - set(allowed)) if isinstance(changes, dict) else []
        raise ValueError("Expected an object with " + ", ".join(allowed)
                         + (f"; cannot change {', '.join(extra)} here. Cite or drop a record with "
                            "`person add-evidence` and `person remove-evidence`; use `record apply` with the full "
                            "record bundle for participants or other fields." if extra else ""))
    statuses = load_ontology().core["event_statuses"]
    if "status" in changes and changes["status"] not in statuses:
        raise ValueError(f"Unknown status {changes['status']!r}; use one of: {', '.join(statuses)}")
    for key in ("conflict_note", "detail"):
        if key in changes and changes[key] is not None and not isinstance(changes[key], str):
            raise ValueError(f"{key} must be text, or null to remove it")
    store = CanonicalStore(root)
    with workspace_lock(root):
        if person_id not in read_json(store.person_shard_path(person_id), {}):
            raise ValueError("Unknown person: " + person_id)
        place = changes.get("place_id")
        if place is not None and place not in read_json(store.places_path(), {}):
            raise ValueError("Unknown place: " + str(place))
        for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
            events = read_json(path, {})
            ev = events.get(event_id)
            if ev and any(p.get("person_id") == person_id for p in ev.get("participants", [])):
                if "date" in changes:
                    date = _normalize_date_field(changes["date"])
                    if date.get("precision") == "unknown":
                        raise ValueError("Unrecognized date")
                    ev["date"] = date
                if "place_id" in changes:
                    ev["place_id"] = place
                if "status" in changes:
                    ev["status"] = changes["status"]
                for key in ("conflict_note", "detail"):
                    if key in changes:
                        if changes[key] is None:
                            ev.pop(key, None)
                        else:
                            ev[key] = changes[key]
                check_changes(root, {path: events})
                write_json_atomic(path, events)
                return dict({"id": event_id}, **_sync_result(root, db_path, reasoner=True))
        raise ValueError("Unknown event for person: " + event_id)


def _find_person_event(root, store, person_id, event_id):
    """Return (shard path, shard data, event) for an event the person takes part in; raise if there is none."""
    if person_id not in read_json(store.person_shard_path(person_id), {}):
        raise ValueError("Unknown person: " + person_id)
    for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
        events = read_json(path, {})
        ev = events.get(event_id)
        if ev and any(p.get("person_id") == person_id for p in ev.get("participants", [])):
            return path, events, ev
    raise ValueError("Unknown event for person: " + event_id)


def add_event_evidence(root, person_id, event_id, entry, db_path=None):
    """Cite one record on an existing event. `replace: true` updates an existing citation's confidence and note."""
    keys = ("record_id", "confidence", "note", "replace")
    if not isinstance(entry, dict):
        raise ValueError("Expected an object with record_id, confidence and optional note")
    extra = sorted(set(entry) - set(keys))
    if extra:
        raise ValueError(f"Unknown key {', '.join(extra)}; allowed: {', '.join(keys)}")
    record_id = entry.get("record_id")
    if not isinstance(record_id, str) or not record_id.strip():
        raise ValueError("record_id is required")
    levels = [c for c in load_ontology().core["confidence_order"] if c != "unk"]
    if entry.get("confidence") not in levels:
        raise ValueError(f"confidence must be one of: {', '.join(levels)}")
    note = entry.get("note", "")
    if note is None:
        note = ""
    if not isinstance(note, str):
        raise ValueError("note must be text")
    replace = entry.get("replace", False)
    if not isinstance(replace, bool):
        raise ValueError("replace must be true or false")
    citation = {"record_id": record_id, "confidence": entry["confidence"], "note": note}
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, ev = _find_person_event(root, store, person_id, event_id)
        if not any(record_id in read_json(p, {}) for p in
                   glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
            raise ValueError("Unknown record: " + record_id)
        evidence = ev.get("evidence") if isinstance(ev.get("evidence"), list) else []
        at = next((i for i, e in enumerate(evidence) if isinstance(e, dict) and e.get("record_id") == record_id), None)
        if replace and at is None:
            raise ValueError(f"Event {event_id} does not cite {record_id}; leave out \"replace\" to add it")
        if not replace and at is not None:
            raise ValueError(f"Event {event_id} already cites {record_id}; send \"replace\": true to change "
                             "its confidence or note")
        if at is None:
            evidence.append(citation)
        else:
            evidence[at] = citation
        ev["evidence"] = evidence
        check_changes(root, {path: events})
        write_json_atomic(path, events)
        return dict({"id": event_id, "evidence": citation}, **_sync_result(root, db_path, reasoner=True))


def remove_event_evidence(root, person_id, event_id, record_id, db_path=None):
    """Drop one record's citation from an existing event. The last citation stays: an event needs a source."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, ev = _find_person_event(root, store, person_id, event_id)
        evidence = ev.get("evidence") if isinstance(ev.get("evidence"), list) else []
        kept = [e for e in evidence if not (isinstance(e, dict) and e.get("record_id") == record_id)]
        if len(kept) == len(evidence):
            raise ValueError(f"Event {event_id} does not cite {record_id}")
        if not kept:
            raise ValueError(f"{record_id} is the only citation of event {event_id}. Add the right record with "
                             "`person add-evidence` first, or mark the event with `person correct-event` "
                             "and {\"status\": \"superseded\"}")
        ev["evidence"] = kept
        check_changes(root, {path: events})
        write_json_atomic(path, events)
        return dict({"id": event_id, "removed": record_id}, **_sync_result(root, db_path, reasoner=True))
