"""Locked edits to canonical registries and existing records."""
import contextlib
import copy
import datetime
import glob
import json
import os
import re
import sqlite3
import subprocess
import tempfile

from .calendars import date_text_error, fold_ascii, read_precision
from .consistency import recorded_error
from .db import connect_db, default_db_path, is_post_sync_deferred, sync_db
from .layout import media_heads
from .unnamed import linked_record, name_error, outcome_error
from .ontology import load_ontology
from .writer import (
    OUTSIDE_DATE_KEYS,
    _normalize_date_field,
    _normalize_person_names,
    _normalize_transcription,
    _principal_birth_years,
    coverage_warnings,
    event_place_error,
    extraction_warnings,
    id_error,
    validate_relationship_fields,
    person_slug,
    record_event_errors,
    slug_error,
    validate_cadastral_metadata,
    validate_date_dict,
)
from .write_checks import check_changes, refresh_reasoner
from .storage import CanonicalStore, append_jsonl, read_json, workspace_lock, write_json_atomic



def _sync_result(root, db_path, reasoner=False):
    if is_post_sync_deferred():
        return {}
    try:
        return {'sync': (refresh_reasoner if reasoner else sync_db)(root, db_path=db_path)}
    except Exception as exc:
        return {'sync_error': str(exc)}


_REGISTRY_SCALAR_FIELDS = {
    "volumes": ("archive", "portal", "title", "description", "url", "iiif_manifest"),
    "places": ("name", "country", "admin_code", "parent_place_id", "lat", "lon"),
    "addresses": ("place_id", "kind", "label", "house_number", "lat", "lon", "precision", "source", "note"),
    "organizations": ("name", "kind", "seat_place_id", "seat_address_id", "from_year", "to_year", "url", "summary", "slug"),
    "branches": ("line_slug", "slug", "name", "relation_type", "description"),
    "documents": ("caption",),
}
_JURISDICTION_SCALAR_FIELDS = ("kind", "name", "from_year", "to_year", "seat_place_id", "denomination")


def _is_sqlite_scalar(value):
    if value is None or isinstance(value, (str, float, bytes)):
        return True
    if isinstance(value, int):
        return -(1 << 63) <= value < (1 << 63)
    return False


REGISTRIES = {"volumes": "volume", "places": "place", "addresses": "address", "organizations": "organization", "documents": "document", "branches": "branch"}


def _registry_entries(kind, data):
    if isinstance(data, list) and kind == "documents":
        entries = {}
        for row in data:
            key = row.get("id") if isinstance(row, dict) else None
            if not isinstance(key, str) or not key.strip():
                raise ValueError("Missing document ID")
            if key in entries:
                raise ValueError(f"Ambiguous document ID: {key}")
            entries[key] = row
        return entries
    if not isinstance(data, dict):
        raise ValueError(f"Expected an object for {kind}")
    for key, row in data.items():
        if not isinstance(row, dict) or row.get("id", key) != key:
            raise ValueError(f"{REGISTRIES[kind].capitalize()} ID does not match key: {key}")
    return data


def inspect_registry(root, kind, entity_id=None):
    if kind not in REGISTRIES:
        raise ValueError("Unknown registry")
    with workspace_lock(root):
        path = getattr(CanonicalStore(root), kind + "_path")()
        entries = _registry_entries(kind, read_json(path, {}))
        if entity_id is None:
            return [dict(entries[key], id=key) for key in sorted(entries)]
        if entity_id not in entries:
            raise ValueError(f"Unknown {REGISTRIES[kind]}: {entity_id}")
        return dict(entries[entity_id], id=entity_id)


def _patch_fields(entry, fields, prefix=""):
    changed = []
    for key, value in fields.items():
        if isinstance(value, dict) and isinstance(entry.get(key), dict):
            changed.extend(_patch_fields(entry[key], value, prefix + key + "."))
        elif key not in entry or type(value) is not type(entry[key]) or value != entry[key]:
            entry[key] = value
            changed.append(prefix + key)
    return changed


_LINK_TARGETS = dict(REGISTRIES, persons="person", records="record")


def _registry_links(obj, *, strict=True):
    """Yield (target, id) for every `*_id` and `*_ids` reference in a registry entry, at any depth."""
    if isinstance(obj, list):
        for item in obj:
            yield from _registry_links(item, strict=strict)
    elif isinstance(obj, dict):
        for field, value in obj.items():
            if value is None:
                continue
            for target, name in _LINK_TARGETS.items():
                suffix = "_" + name + "_id"
                if ("_" + field).endswith(suffix) and value != "":
                    yield target, value
                elif ("_" + field).endswith(suffix + "s"):
                    if not isinstance(value, list):
                        if strict:
                            raise ValueError(f"{field} must be a list")
                        continue
                    for item in value:
                        yield target, item
            yield from _registry_links(value, strict=strict)


def unknown_volume_refs(root):
    """Registry entries that name volumes missing from data/volumes.json, with those volume IDs."""
    store = CanonicalStore(root)
    volumes = read_json(store.volumes_path(), {})
    found = []
    for kind in REGISTRIES:
        data = read_json(getattr(store, kind + "_path")(), {})
        rows = data.items() if isinstance(data, dict) else ((row.get("id"), row) for row in data if isinstance(row, dict))
        for key, row in rows:
            unknown = [value for target, value in _registry_links(row, strict=False)
                       if target == "volumes" and (not isinstance(value, str) or value not in volumes)]
            if unknown:
                found.append({"registry": kind, "id": key, "volume_ids": unknown})
    return found


def _validate_registry_entry(store, kind, entries, key, *, old=None):
    row = entries[key]
    registries = {kind: entries}

    def check(target, value):
        target_name = _LINK_TARGETS[target]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid {target_name} ID")
        if (target, value) in stored:
            return
        if target == "records":
            _find_record(store, value)
            return
        if target == "persons":
            data = read_json(store.person_shard_path(value), {})
        else:
            if target not in registries:
                path = getattr(store, target + "_path")()
                registries[target] = _registry_entries(target, read_json(path, {}))
            data = registries[target]
        if value not in data:
            raise ValueError(f"Unknown {target_name}: {value}")

    # A reference belongs to the entry, regardless of its position in a list.
    stored = {(target, value) for target, value in _registry_links(old, strict=False) if isinstance(value, str) and value.strip()}
    if old and kind == "branches" and isinstance(old.get("founder_ids"), list):
        stored.update(("persons", uid) for uid in old["founder_ids"] if isinstance(uid, str))
    if old and kind == "organizations" and isinstance(old.get("sources"), list):
        stored.update(("records", uid) for uid in old["sources"] if isinstance(uid, str) and uid.strip())
    for target, value in _registry_links(row):
        check(target, value)
    for field in _REGISTRY_SCALAR_FIELDS.get(kind, ()):
        if field in row and not _is_sqlite_scalar(row[field]):
            raise ValueError(f"Invalid field type in {kind} entry {key}")
    if kind == "volumes":
        if "private" in row and row["private"] is not None and type(row["private"]) is not bool:
            raise ValueError("Volume private flag must be a boolean")
        extra = row.get("extra")
        if isinstance(extra, dict) and "private" in extra and extra["private"] is not None and type(extra["private"]) is not bool:
            raise ValueError("Volume extra.private flag must be a boolean")
    if kind == "branches":
        if row.get("line_slug") not in {line["slug"] for line in store.load_project().get("lineages", [])}:
            raise ValueError("Unknown branch line_slug")
        if not row.get("name") or not re.fullmatch(r"[\w-]+", row.get("slug", "")):
            raise ValueError("Branch name and slug are required")
        if any(other != key and b.get("line_slug") == row["line_slug"] and b.get("slug") == row["slug"]
               for other, b in entries.items()):
            raise ValueError("Duplicate branch slug")
        if row.get("relation_type") not in {"direct", "collateral", "side", "probable", "unlinked", "by_marriage",
                                           "bocni", "prob", "none"}:
            raise ValueError("Invalid branch relation_type")
        founders = row.get("founder_ids")
        if not isinstance(founders, list) or not founders:
            raise ValueError("Expected a non-empty founder_ids list")
        for founder in founders:
            try:
                check("persons", founder)
            except ValueError as exc:
                raise ValueError(f"Invalid founder_ids: {exc}") from exc
    if kind == "places":
        jurisdictions = row.get("jurisdictions")
        if jurisdictions is not None:
            if not isinstance(jurisdictions, list) or not all(isinstance(j, dict) for j in jurisdictions):
                raise ValueError("jurisdictions must be a list of objects")
            for jur in jurisdictions:
                for field in _JURISDICTION_SCALAR_FIELDS:
                    if field in jur and not _is_sqlite_scalar(jur[field]):
                        raise ValueError(f"Invalid field type in {kind} entry {key}")
        seen = {key}
        parent = row.get("parent_place_id")
        kept_parent = old and old.get("parent_place_id") == parent
        while parent not in (None, ""):
            if kept_parent and isinstance(parent, str) and parent not in entries:
                break
            check("places", parent)
            if parent in seen:
                raise ValueError(f"Place parent cycle at {parent}")
            seen.add(parent)
            parent = entries.get(parent, {}).get("parent_place_id")
    if kind == "addresses":
        error = validate_cadastral_metadata(row.get("cadastral"))
        if error:
            raise ValueError(error)
        for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
            for eid, event in read_json(path, {}).items():
                if (event.get("address_id") == key and event.get("place_id")
                        and event["place_id"] != row.get("place_id")):
                    raise ValueError(f"Address {key} would disagree with the place of event {eid}")
    if kind == "organizations":
        from .organizations import _all_records, validate_organization_entry
        places = read_json(store.places_path(), {})
        addresses = read_json(store.addresses_path(), {})
        validate_organization_entry(key, row, entries, places, addresses, _all_records(store), stored_links=stored)


def upsert_registry(root, kind, entity_id, fields, db_path=None, *, unset=(), dry_run=False):
    if kind not in REGISTRIES:
        raise ValueError("Unknown registry")
    if not isinstance(entity_id, str) or not entity_id.strip() or not isinstance(fields, dict):
        raise ValueError("Expected an ID and an object")
    if fields.get("id", entity_id) != entity_id:
        raise ValueError(f"{REGISTRIES[kind].capitalize()} ID does not match key")
    store = CanonicalStore(root)
    path = getattr(store, kind + "_path")()
    with workspace_lock(root):
        data = read_json(path, {})
        entries = _registry_entries(kind, data)
        entry = entries.setdefault(entity_id, {})
        old = copy.deepcopy(entry)
        changed = _patch_fields(entry, dict(fields, id=entity_id))
        for field in unset:
            if field == "id":
                raise ValueError("Cannot unset the ID")
            obj = entry
            parts = field.split(".")
            for part in parts[:-1]:
                obj = obj.get(part) if isinstance(obj, dict) else None
            if not isinstance(obj, dict) or parts[-1] not in obj or not all(parts):
                raise ValueError(f"Unknown field: {field}")
            if any(field == name or field.startswith(name + ".") or name.startswith(field + ".")
                   for name in changed):
                raise ValueError(f"Cannot set and unset {field}")
            del obj[parts[-1]]
            changed.append(field)
        _validate_registry_entry(store, kind, entries, entity_id, old=old)
        if isinstance(data, list):
            data = list(entries.values())
        try:
            check_changes(root, {path: data}, db_path=db_path, allow_soft=True)
        except (sqlite3.ProgrammingError, OverflowError) as exc:
            raise ValueError(f"Invalid field type in {kind} entry {entity_id}") from exc
        plan = {"id": entity_id, "file": f"data/{kind}.json", "changed": sorted(changed)}
        if dry_run:
            return dict(plan, dry_run=True)
        write_json_atomic(path, data)
        return dict(plan, **_sync_result(root, db_path))


def _find_record(store, record_id):
    matches = []
    for path in sorted(glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
        records = read_json(path, {})
        if record_id in records:
            matches.append((path, records))
    if not matches:
        raise ValueError("Unknown record: " + record_id)
    if len(matches) > 1:
        raise ValueError(f"Ambiguous record {record_id}: " + ", ".join(os.path.basename(p) for p, _ in matches))
    path, records = matches[0]
    if records[record_id].get("id", record_id) != record_id:
        raise ValueError(f"Record ID does not match key: {record_id}")
    return path, records


def show_record(root, record_id):
    with workspace_lock(root):
        _, records = _find_record(CanonicalStore(root), record_id)
        return records[record_id]


def _patch_transcription(current, patch):
    if isinstance(patch, str):
        patch = {"orig": patch}
    if not isinstance(patch, dict) or not patch or set(patch) - {"orig", "translation", "orig_lang"}:
        raise ValueError("Expected transcription text or an object with orig, translation or orig_lang")
    result = _normalize_transcription(current) or {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, str):
            result[key] = value
        else:
            raise ValueError(f"Expected text or null for transcription.{key}")
    return result


def _check_extraction_state(record_id, old, new):
    """Allow only complete and partial, and keep the states that say nobody has extracted the record here yet."""
    states = ("complete", "partial")
    if new not in states:
        raise ValueError("Invalid extraction_state: use complete or partial. The engine sets the other states itself.")
    if (old or "complete") not in states:
        raise ValueError(f"Record {record_id} has extraction_state {old}, which the engine set because the record was "
                         "not extracted in this workspace. Read the source and apply a bundle with record apply.")


def _completeness_warnings(store, rec, events, ont):
    """What `record apply` warns about when a record is marked complete."""
    exceptions = read_json(store.exceptions_path(), [])
    exceptions = list(exceptions.values()) if isinstance(exceptions, dict) else exceptions
    bundle = {"events": events}
    return extraction_warnings(bundle, rec, ont, exceptions) + coverage_warnings(
        bundle, rec, ont, lambda pid: read_json(store.person_shard_path(pid), {}).get(pid), exceptions)


def update_record(root, record_id, patch, dry_run=False, db_path=None):
    """Patch one record under the workspace lock. Keep all graph shards untouched."""
    fields = {"title", "summary", "url", "scan", "kind", "date", "transcription", "volume_id", "private",
              "extraction_state"}
    if not isinstance(patch, dict) or not patch or set(patch) - fields:
        raise ValueError("Expected a non-empty record patch with only: " + ", ".join(sorted(fields)))
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, records = _find_record(store, record_id)
        old = records[record_id]
        rec = dict(old)
        ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
        for key, value in patch.items():
            if key == "extraction_state":
                _check_extraction_state(record_id, old.get(key), value)
                rec[key] = value
            elif value is None and key not in ("kind", "volume_id"):
                rec.pop(key, None)
            elif key == "private":
                if type(value) is not bool:
                    raise ValueError("Expected boolean or null for private")
                rec[key] = value
            elif key == "transcription":
                updated = _patch_transcription(old.get(key), value)
                if not updated:
                    rec.pop(key, None)
                elif updated != _normalize_transcription(old.get(key)):
                    rec[key] = updated
            elif not isinstance(value, str):
                raise ValueError(f"Expected text for {key}")
            elif key == "date":
                message = date_text_error(value)
                if message:
                    raise ValueError(message)
                date = _normalize_date_field(value)
                if date.get("year") is None:
                    raise ValueError("Invalid record date")
                datetime.date(date["year"], date["month"] if date.get("month") is not None else 1,
                              date["day"] if date.get("day") is not None else 1)
                rec[key] = date
            elif key == "kind" and value not in ont.record_kinds:
                raise ValueError("Unknown record kind")
            else:
                rec[key] = value

        misplaced = [key for key in OUTSIDE_DATE_KEYS if key in rec] if "date" in patch else []
        for key in misplaced:
            del rec[key]
        volumes = read_json(store.volumes_path(), {})
        volume = rec.get("volume_id")
        if "volume_id" in patch and volume not in volumes:
            raise ValueError(f"Unknown volume for record {record_id}")
        events = []
        record_file = os.path.relpath(path, root).replace(os.sep, "/")
        blockers = [record_file]
        for rel, source, kind in store.iter_canonical_files():
            if kind == "events":
                for eid, event in read_json(source, {}).items():
                    if any(_cites(e, record_id) for e in event.get("evidence") or []):
                        events.append(event)
                        blockers.append(f"{eid} ({rel})")
        if volume != old.get("volume_id"):
            raise ValueError(f"Cannot move record {record_id} to {volume}. Shards to relocate: " + ", ".join(blockers))

        family = volumes.get(volume, {}).get("portal") == "family"
        places = read_json(store.places_path(), {})

        def findings(record):
            errors = record_event_errors({"record": dict(record, id=record_id), "events": events}, ont, places, family)
            # A date correction changes the message even for an existing secondary citation conflict.
            return {(e["code"], e.get("event_id", e["message"])) for e in errors}

        errors = findings(rec) - findings(old)
        if errors:
            raise ValueError(f"Record {record_id}: " + ", ".join(sorted({code for code, _ in errors})))
        changed = sorted([k for k in patch if (k in old) != (k in rec) or old.get(k) != rec.get(k)] + misplaced)
        if ("transcription" in changed or patch.get("extraction_state") == "partial") and rec.pop(
                "extraction_verified", None):
            changed.append("extraction_verified")
        result = {"id": record_id, "file": record_file, "changed": changed, "dry_run": dry_run}
        if patch.get("extraction_state") == "complete":
            result["warnings"] = _completeness_warnings(store, dict(rec, id=record_id), events, ont)
        records[record_id] = rec
        check_changes(root, {path: records}, db_path=db_path)
        if changed and not dry_run:
            write_json_atomic(path, records)
            result.update(_sync_result(root, db_path, reasoner=True))
        return result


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
        path, records = _find_record(store, record_id)
        records[record_id].update(boxes=[[round(v, 3) for v in b] for b in boxes],
                                  crop_status="ok", crop_note=note)
        write_json_atomic(path, records)
        return dict({"id": record_id}, **_sync_result(root, db_path))


def clear_boxes(root, record_id, reason=None, dry_run=False, db_path=None):
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, records = _find_record(store, record_id)
        rec = records[record_id]
        original = dict(rec)
        changed = sorted({"boxes", "crop_note", "crop_status"} & rec.keys())
        for field in changed:
            del rec[field]
        result = {"id": record_id, "file": os.path.relpath(path, root).replace(os.sep, "/"),
                  "changed": changed, "dry_run": dry_run}
        if changed and not dry_run:
            write_json_atomic(path, records)
            try:
                result["log_id"] = _append_removal_log(store, _removal_text("highlights for", record_id, reason),
                                                        rec.get("volume_id"), [record_id])
            except BaseException:
                records[record_id] = original
                write_json_atomic(path, records)
                raise
            result.update(_sync_result(root, db_path))
        return result


def record_media(root, record_id, remove=False, dry_run=False, reason=None, db_path=None):
    """Inspect both layouts and refuse the entire removal if any file cannot be recovered."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        _, records = _find_record(store, record_id)
        if id_error("record", record_id) or ":" in record_id:
            raise ValueError("Unsafe media filename")
        files, blockers = [], []
        for kind in ("sources", "crops"):
            for folder in media_heads(kind):
                rel = f"{folder}/{record_id}.jpg"
                path = os.path.join(store.root, rel)
                if os.path.islink(os.path.dirname(path)) or os.path.islink(path):
                    blockers.append(f"{rel}: symbolic link")
                elif os.path.lexists(path):
                    files.append(rel)
                    if not os.path.isfile(path) or not _committed(store.root, rel):
                        blockers.append(f"{rel}: no matching committed file")
        result = {"id": record_id, "media": files, "blockers": blockers, "dry_run": dry_run}
        if not remove or dry_run:
            return result
        if blockers:
            raise ValueError("Cannot remove media: " + ", ".join(blockers))
        if files:
            # Keep each original until all renames and the log append have succeeded.
            moved = {}
            with tempfile.TemporaryDirectory(dir=store.root) as staging:
                try:
                    for rel in files:
                        original = os.path.join(store.root, rel)
                        backup = os.path.join(staging, str(len(moved)))
                        os.replace(original, backup)
                        moved[original] = backup
                    result["log_id"] = _append_removal_log(store, _removal_text("media for", record_id, reason),
                                                            records[record_id].get("volume_id"), [record_id])
                except BaseException:
                    for original, backup in moved.items():
                        os.replace(backup, original)
                    raise
            result.update(_sync_result(root, db_path))
        return result


FS_ID_RE = re.compile(r"[A-Z0-9]{4}-[A-Z0-9]{2,4}")


def _validate_fs_id(fs_id):
    if fs_id is not None and (not isinstance(fs_id, str) or not FS_ID_RE.fullmatch(fs_id)):
        raise ValueError(f"Invalid FamilySearch ID '{fs_id}' (expected format like XXXX-XXX or XXXX-XXXX)")


def set_fs_ids(root, assignments, db_path=None):
    """Set or clear FamilySearch IDs for one or more persons in a single locked write + sync."""
    normalized = []
    seen_pids = {}
    for person_id, raw_fs in assignments:
        if not isinstance(person_id, str) or not person_id.strip():
            raise ValueError(f"Invalid person_id {person_id!r} (expected non-empty string)")
        fs_id = None if raw_fs in (None, "") else raw_fs
        _validate_fs_id(fs_id)
        if person_id in seen_pids and seen_pids[person_id] != fs_id:
            raise ValueError(f"Conflicting FamilySearch ID assignments for person '{person_id}' in batch")
        if person_id not in seen_pids:
            seen_pids[person_id] = fs_id
            normalized.append((person_id, fs_id))
    if not normalized:
        raise ValueError("No FamilySearch ID assignments given")

    store = CanonicalStore(root)
    with workspace_lock(root):
        shard_cache = {}
        all_persons = {}
        for other_path in sorted(glob.glob(os.path.join(store.data_dir, "persons", "*.json"))):
            data = read_json(other_path, {})
            shard_cache[other_path] = data
            all_persons.update(data)

        for person_id, _ in normalized:
            path = store.person_shard_path(person_id)
            if path not in shard_cache:
                shard_cache[path] = read_json(path, {})
            if person_id not in shard_cache[path]:
                raise ValueError("Unknown person: " + person_id)

        # Check final FS ID uniqueness across all persons (allowing swaps/moves within the batch).
        batch_map = dict(normalized)
        fs_owners = {}
        for other_id, other in all_persons.items():
            if other_id in batch_map:
                continue
            existing_fs = (other.get("external_ids") or {}).get("familysearch")
            if existing_fs:
                fs_owners[existing_fs] = other_id

        batch_fs_owners = {}
        for person_id, fs_id in normalized:
            if fs_id is None:
                continue
            if fs_id in batch_fs_owners:
                raise ValueError(f"Duplicate FamilySearch ID '{fs_id}' in batch ({batch_fs_owners[fs_id]}, {person_id})")
            if fs_id in fs_owners:
                raise ValueError("FamilySearch ID already used by " + fs_owners[fs_id])
            batch_fs_owners[fs_id] = person_id

        touched_paths = set()
        for person_id, fs_id in normalized:
            path = store.person_shard_path(person_id)
            persons = shard_cache[path]
            external = persons[person_id]["external_ids"] = persons[person_id].get("external_ids") or {}
            if fs_id is None:
                external.pop("familysearch", None)
            else:
                external["familysearch"] = fs_id
            touched_paths.add(path)

        for path in sorted(touched_paths):
            write_json_atomic(path, shard_cache[path])
        result = _sync_result(root, db_path)
    return dict(
        {"updated": [{"id": pid, "fs_id": fid} for pid, fid in normalized], "count": len(normalized)},
        **result,
    )


def set_fs_id(root, person_id, fs_id, db_path=None):
    res = set_fs_ids(root, [(person_id, fs_id)], db_path=db_path)
    extra = {k: v for k, v in res.items() if k not in ("updated", "count")}
    return dict({"id": person_id}, **extra)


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


def unlink_person_record(root, person_id, record_id, db_path=None):
    """Remove a legacy person-record link from `data/legacy_record_links.json`."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        if person_id not in read_json(store.person_shard_path(person_id), {}):
            raise ValueError("Unknown person: " + person_id)
        path = store.legacy_record_links_path()
        links = read_json(path, [])
        kept = [x for x in links if not (x.get("person_id") == person_id and x.get("record_id") == record_id)]
        removed = len(links) - len(kept)
        if removed == 0:
            raise ValueError(f"No legacy link from {person_id} to {record_id}")
        if read_json(store.person_shard_path(person_id), {})[person_id].get("name_status"):
            check_changes(root, {path: kept}, db_path=db_path)
        write_json_atomic(path, kept)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "record_id": record_id, "removed": removed}, **result)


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


def remove_name_variant(root, person_id, name, record_id=None, db_path=None):
    """Delete the name variants equal to `name` (dict or string entries); `record_id` keeps only that record's."""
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

        def matches(v):
            if isinstance(v, dict):
                return v.get("name") == name and (not record_id or v.get("record_id") == record_id)
            return v == name and not record_id

        kept = [v for v in variants if not matches(v)]
        removed = len(variants) - len(kept)
        if removed == 0:
            where = f" from record {record_id}" if record_id else ""
            raise ValueError(f"No name variant {name!r}{where} on {person_id}")
        persons[person_id]["name_variants"] = kept
        write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "name": name, "record_id": record_id, "removed": removed}, **result)


def set_person_note(root, person_id, text, append=False, db_path=None):
    """Replace a person's notes with `text`, add it as a new paragraph (`append`), or clear them (`text` None)."""
    if text is not None:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Note text is required; use --clear (or text null) to remove the notes")
        text = text.strip()
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        old = persons[person_id].get("notes") or ""
        if text is None:
            new = ""
        elif append and old.strip():
            new = old.rstrip() + "\n\n" + text
        else:
            new = text
        if new != old:
            persons[person_id]["notes"] = new
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "notes": new, "previous": old}, **result)


def edit_side_note(root, person_id, old=None, new=None, reason=None, card=None, dry_run=False, db_path=None, rename=None):
    """Replace the passage `old` with `new` in one SIDE card, on the person who holds it (`side_notes`) and in every
    copy a relative shows (`side_text`). `person_id` is any of them; `card` names the card when several match.
    `rename` gives the card named `card` a new title, alone or together with the text."""
    from .research import _paths, _registry

    edits_text = old is not None or new is not None
    if not edits_text and rename is None:
        raise ValueError("Give --old and --new to correct the text, or --card and --rename to correct the title")
    for name, value in ((("old", old), ("new", new)) if edits_text else ()) + (("reason", reason),):
        if not isinstance(value, str) or (name != "new" and not value.strip()):
            raise ValueError(f"The {name} text is required")
    if edits_text and old == new:
        raise ValueError("The old and new text are the same")
    if rename is not None:
        if not isinstance(rename, str) or not rename.strip():
            raise ValueError("The new title is required")
        if not isinstance(card, str) or not card.strip():
            raise ValueError("--rename needs --card with the present title of the card")
        rename = rename.strip()
        if rename == card.strip():
            raise ValueError("The old and new title are the same")

    def title(entry):
        return str(entry.get("name") or "").strip()

    def people(pid, entry):
        return {pid, entry.get("anchor_id"), *(entry.get("linked") or [])}

    store = CanonicalStore(root)
    with workspace_lock(root):
        shards = {path: read_json(path, {}) for path in sorted(glob.glob(os.path.join(store.data_dir, "persons", "*.json")))}
        persons = {pid: (path, p) for path, items in shards.items() for pid, p in items.items()}
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        shown = persons[person_id][1]
        found = [(person_id, c) for c in shown.get("side_notes") or []]
        found += [(c.get("anchor_id"), c) for c in shown.get("side_text") or []]
        named = [(anchor, c) for anchor, c in found if card is None or title(c) == card.strip()]
        if rename is not None:   # the title picks the card before the passage does; the person's own card comes first
            named = [(anchor, c) for anchor, c in named if anchor == person_id] or named
            holders = sorted({str(anchor) for anchor, _ in named})
            if len(holders) > 1:
                raise ValueError(f"{person_id} shows cards named {card!r} of several people; give the ID of the one who "
                                 "holds the card to rename: " + ", ".join(holders))
        found = [(anchor, c) for anchor, c in named if not edits_text or old in (c.get("text") or "")]
        if not found and not edits_text:
            raise ValueError(f"No SIDE card of {person_id} is named {card!r}")
        if not found:
            titled = [title(c) for _, c in named if old in title(c)]
            if titled:
                raise ValueError(f"The old text stands only in the title of a SIDE card of {person_id}: {'; '.join(titled)}. "
                                 "To correct a title, give --card with the present title and --rename with the new one")
            raise ValueError(f"No SIDE card of {person_id} holds that text" + (f" under the name {card!r}" if card else ""))
        if rename is not None:
            found = found[:1]   # two cards of one holder are refused below
        if len(found) > 1:
            raise ValueError(f"Several SIDE cards of {person_id} hold that text; choose one with --card: "
                             + "; ".join(title(c) for _, c in found))
        anchor, chosen = found[0]
        name = title(chosen)
        held = persons[anchor][1].get("side_notes") or [] if anchor in persons else []
        if sum(title(c) == name for c in held) > 1:   # a copy names its card only by holder and title
            raise ValueError(f"{anchor} holds two or more cards named {name!r}, so their copies can't be told apart")
        if rename is not None and not any(title(c) == name for c in held):
            raise ValueError(f"{anchor} holds no card named {name!r}, so its copies can't be renamed with it")
        if rename is not None and any(title(c) == rename for c in held):
            raise ValueError(f"{anchor} already holds a card named {rename!r}, so their copies could not be told apart")
        copies = [(pid, c) for pid, (_, p) in persons.items()
                  for c in ((p.get("side_notes") or []) if pid == anchor else [])
                  + [t for t in p.get("side_text") or [] if t.get("anchor_id") == anchor] if title(c) == name]
        changed, warnings, research = [], [], []
        if rename is not None:
            warnings += [f"The copy on {pid} already had the new title; it now belongs to this card"
                         for pid, (_, p) in sorted(persons.items()) for c in p.get("side_text") or []
                         if c.get("anchor_id") == anchor and title(c) == rename]
            # The site hides a card that a research item names, so the item has to claim the new title as well. It keeps
            # the old one, so that the card is hidden at every moment of the write.
            items_path = _paths(root)[0]
            items = _registry(items_path)
            reached = set().union(*(people(pid, c) for pid, c in copies))
            for _, entry in copies:
                entry["name"] = rename
            for key, item in items.items():
                names = (item.get("extra") or {}).get("side_cards")
                if not isinstance(names, list) or not reached & set(item.get("person_ids") or []):
                    continue
                claimed = [str(n).strip() for n in names]
                if name in claimed and rename not in claimed:
                    item["extra"]["side_cards"] = names + [rename]
                    research.append(key)
        for pid, entry in sorted(copies, key=lambda item: (item[0] != anchor, item[0])):
            if not edits_text:
                changed.append(pid)
                continue
            text = entry.get("text") or ""
            count = text.count(old)
            if count > 1:
                raise ValueError(f"The old text occurs {count} times in the card {name!r}; quote a longer passage")
            if not count:
                warnings.append(f"The card on {pid} reads differently and does not hold the old text; its text was not changed")
                if rename is not None:
                    changed.append(pid)
                continue
            entry["text"] = text.replace(old, new)
            if not entry["text"].strip():
                raise ValueError("The edit would leave the card empty")
            changed.append(pid)
        result = {"anchor_id": anchor, "card": name, "persons": changed, "old": old, "new": new, "dry_run": dry_run}
        if rename is not None:
            result.update(rename=rename, research_items=sorted(research))
        if warnings:
            result["warnings"] = warnings
        if dry_run:
            return result
        changes = {items_path: items} if research else {}   # first, so no card shows a title before it is claimed
        changes.update((path, shards[path]) for path in sorted({persons[pid][0] for pid in changed}))
        originals = {path: read_json(path, {}) for path in changes}
        today = datetime.date.today().isoformat()
        log_path = store.log_month_path(today[:7])
        log_size = os.path.getsize(log_path) if os.path.isfile(log_path) else None
        cited = {"evidence": [{"record_id": r} for r in chosen.get("records") or []]}
        edits = ([f"title '{name}' -> '{rename}'"] if rename is not None else []) + ([f"'{old}' -> '{new}'"] if edits_text else [])
        try:
            for path, data in changes.items():
                write_json_atomic(path, data)
            result["log_id"] = _participant_log(store, cited, changed, f"SIDE card '{name}': {', '.join(edits)}. {reason.strip()}",
                                                kind="side_note_correction", today=today)
        except BaseException as error:
            stuck = False
            for path in reversed(changes):
                if stuck and research and path == items_path:
                    break   # a card may still have the new title, so its claim stays
                try:
                    write_json_atomic(path, originals[path])
                except OSError as restore_error:
                    stuck = True
                    if hasattr(error, "add_note"):
                        error.add_note(f"Could not restore {path}: {restore_error}")
            try:   # cut off a line that was written in part
                if os.path.isfile(log_path) and os.path.getsize(log_path) != log_size:
                    os.remove(log_path) if log_size is None else os.truncate(log_path, log_size)
            except OSError as restore_error:
                if hasattr(error, "add_note"):
                    error.add_note(f"Could not restore {log_path}: {restore_error}")
            raise
        return dict(result, **_sync_result(root, db_path))


_NAME_PLACEHOLDERS = frozenset({
    "nn", "n n", "neznamy", "neznama", "nezname",
    "unknown", "inconnu", "inconnue", "unbekannt", "ignoto", "ignota",
})


def _is_placeholder_name_part(value):
    text = (value or "").strip()
    if not text:
        return True
    folded = fold_ascii(text).lower().strip(" .?-\u2013\u2014")
    if not folded:
        return True
    norm = " ".join(re.findall(r"[a-z0-9]+", folded))
    return not norm or norm in _NAME_PLACEHOLDERS


def _should_keep_old_name_variant(old_given, old_surname, old_full, new_full):
    if not old_full or old_full == new_full:
        return False
    if _is_placeholder_name_part(old_given) or _is_placeholder_name_part(old_surname):
        return False
    if fold_ascii(old_given).lower() == fold_ascii(old_surname).lower():
        return False
    old_words = set(re.findall(r"[a-z0-9]+", fold_ascii(old_full).lower()))
    new_words = set(re.findall(r"[a-z0-9]+", fold_ascii(new_full).lower()))
    if old_words and old_words <= new_words:
        return False
    return True


def set_person_name(
    root,
    person_id,
    given_name=None,
    surname=None,
    full_name=None,
    maiden_surname=None,
    keep_variant=None,
    slug=None,
    refresh_slug=False,
    db_path=None,
    name_status=None,
    record_id=None,
):
    """Update a person's primary given_name, surname, full_name, maiden_surname and optionally slug.

    Preserves the previous primary name in `name_variants` when `keep_variant=True`, or by default
    (`keep_variant=None`) when the previous name was a complete, non-placeholder name distinct from
    the new one. When the slug changes, keeps the old slug in `legacy_ids` so existing links keep
    resolving and warns about stories or notes that still reference it.
    """
    if (given_name is None and surname is None and full_name is None
            and maiden_surname is None and slug is None and not refresh_slug and name_status is None):
        raise ValueError(
            "Specify at least one of given_name, surname, full_name, maiden_surname, slug, or refresh_slug"
        )
    if slug is not None and refresh_slug:
        raise ValueError("Pass either slug or refresh_slug, not both")
    for field_name, value in (("given_name", given_name), ("surname", surname),
                              ("full_name", full_name), ("maiden_surname", maiden_surname)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{field_name} must be text")
    if keep_variant is not None and not isinstance(keep_variant, bool):
        raise ValueError("keep_variant must be true or false")

    store = CanonicalStore(root)
    with workspace_lock(root):
        person_paths = sorted(glob.glob(os.path.join(store.data_dir, "persons", "*.json")))
        shards = {p: read_json(p, {}) for p in person_paths}
        path = store.person_shard_path(person_id)
        if path not in shards:
            shards[path] = read_json(path, {})
        persons = shards[path]
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)

        person = persons[person_id]
        old_given = (person.get("given_name") or "").strip()
        old_surname = (person.get("surname") or "").strip()
        old_full = (person.get("full_name") or f"{old_given} {old_surname}".strip()).strip()
        old_maiden = person.get("maiden_surname")
        old_slug = person.get("slug")

        if given_name is None and surname is None and full_name is not None:
            new_full = full_name.strip()
            split = _normalize_person_names({"full_name": new_full})
            if split.get("given_name") or split.get("surname"):
                new_given = (split.get("given_name") or "").strip()
                new_surname = (split.get("surname") or "").strip()
            else:
                new_given = old_given
                new_surname = old_surname
        else:
            new_given = given_name.strip() if given_name is not None else old_given
            new_surname = surname.strip() if surname is not None else old_surname
            if full_name is not None:
                new_full = full_name.strip()
            elif given_name is not None or surname is not None:
                new_full = f"{new_given} {new_surname}".strip()
            else:
                new_full = old_full

        previous_status = person.get("name_status")
        status = previous_status
        if record_id is not None and name_status != "never_named":
            raise ValueError("--record requires --name-status never_named")
        if name_status == "clear":
            status = None
        elif name_status is not None:
            status = {"kind": name_status}
            if record_id is not None:
                status["record_id"] = record_id
        elif new_given and status:
            if status.get("kind") == "never_named":
                raise ValueError("Correct never_named explicitly with --name-status clear")
            status = None
        if status is not None:
            problem = name_error(dict(given_name=new_given, surname=new_surname, full_name=new_full, name_status=status))
            if problem:
                raise ValueError(problem)
            if record_id is not None:
                sync_db(root, db_path=db_path)
                with contextlib.closing(connect_db(db_path or default_db_path(root), read_only=True)) as con:
                    if not linked_record(con, person_id, record_id):
                        raise ValueError("name_status must cite a record linked to the person")
        elif not (new_given or new_surname or new_full):
            raise ValueError("Person name cannot be empty")
        if not new_full:
            new_full = f"{new_given} {new_surname}".strip()

        new_slug = old_slug
        if slug is not None or refresh_slug:
            taken = set()
            for shard_data in shards.values():
                for other_id, other in shard_data.items():
                    if other_id == person_id:
                        continue
                    taken.add(other_id)
                    if other.get("slug"):
                        taken.add(other["slug"])
                    for leg in other.get("legacy_ids") or []:
                        taken.add(str(leg))
            if slug is not None:
                msg = slug_error(person_id, slug, taken)
                if msg:
                    raise ValueError(msg)
                new_slug = slug
            else:
                all_events = [
                    ev
                    for ep in sorted(glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")))
                    for ev in (read_json(ep, {}) or {}).values()
                    if (ev.get("status") or "accepted") == "accepted"
                ]
                birth_year = _principal_birth_years(all_events).get(person_id)
                candidate = {"given_name": new_given, "surname": new_surname, "full_name": new_full}
                computed = person_slug(candidate, birth_year, taken)
                if computed:
                    new_slug = computed

        changed = previous_status != status
        if status is None:
            person.pop("name_status", None)
        else:
            person["name_status"] = status
        if (person.get("given_name") or "") != new_given:
            person["given_name"] = new_given
            changed = True
        if (person.get("surname") or "") != new_surname:
            person["surname"] = new_surname
            changed = True
        if (person.get("full_name") or "") != new_full:
            person["full_name"] = new_full
            changed = True
        if maiden_surname is not None:
            clean_maiden = maiden_surname.strip()
            if clean_maiden:
                if person.get("maiden_surname") != clean_maiden:
                    person["maiden_surname"] = clean_maiden
                    changed = True
            elif "maiden_surname" in person:
                person.pop("maiden_surname", None)
                changed = True

        added_variant = None
        should_keep = (
            bool(old_full and old_full != new_full)
            if keep_variant is True
            else False
            if keep_variant is False
            else _should_keep_old_name_variant(old_given, old_surname, old_full, new_full)
        )
        if should_keep and not (status or previous_status or name_status):
            variants = person.get("name_variants")
            if not isinstance(variants, list):
                variants = []
            already = any(
                (v.get("name") == old_full) if isinstance(v, dict) else (v == old_full)
                for v in variants
            )
            if not already:
                variants.append({"name": old_full})
                person["name_variants"] = variants
                added_variant = old_full
                changed = True

        warnings = []
        if new_slug != old_slug:
            person["slug"] = new_slug
            legacy = list(person.get("legacy_ids") or [])
            if old_slug and old_slug != person_id and old_slug not in legacy:
                legacy.append(old_slug)
            if new_slug in legacy:
                legacy = [x for x in legacy if x != new_slug]
            if legacy or "legacy_ids" in person:
                person["legacy_ids"] = legacy
            changed = True

            if old_slug:
                url_pol = store.load_project().get("url_policy") or {}
                prefixes = {"osoba", "person", "personne", "pribuzny", "relative", "parent"}
                for key in ("ancestor_prefix", "relative_prefix"):
                    val = str(url_pol.get(key) or "").strip("/")
                    if val:
                        prefixes.add(val)
                pref_pat = "|".join(re.escape(p) for p in sorted(prefixes))
                link_re = re.compile(rf"/(?:{pref_pat})/{re.escape(old_slug)}(?:/|(?![\w.-]))")
                for rel, abs_path, kind in store.iter_canonical_files():
                    if kind == "story":
                        with open(abs_path, encoding="utf-8-sig") as f:
                            if link_re.search(f.read()):
                                warnings.append(
                                    f"{rel} links to old slug '{old_slug}' "
                                    f"(preserved in legacy_ids; update to '{new_slug}' when convenient)"
                                )
                for shard_data in shards.values():
                    for pid in sorted(shard_data):
                        if link_re.search(str(shard_data[pid].get("notes") or "")):
                            warnings.append(
                                f"notes of person {pid} link to old slug '{old_slug}' "
                                f"(preserved in legacy_ids; update to '{new_slug}' when convenient)"
                            )

        if changed:
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)

    out = {
        "id": person_id,
        "given_name": new_given,
        "surname": new_surname,
        "full_name": new_full,
        "slug": person.get("slug"),
        "previous": {
            "given_name": old_given,
            "surname": old_surname,
            "full_name": old_full,
            "slug": old_slug,
        },
        "added_variant": added_variant,
        "warnings": warnings,
    }
    if previous_status or name_status:
        out["name_status"] = status
        out["previous"]["name_status"] = previous_status
    if maiden_surname is not None or old_maiden is not None:
        out["maiden_surname"] = person.get("maiden_surname")
        out["previous"]["maiden_surname"] = old_maiden
    return dict(out, **result)


def set_person_sex(root, person_id, sex, db_path=None):
    """Correct a person's recorded sex (M, F or U), for example after a census column was misread.

    Refuses a value that contradicts the person's role as father or mother in a relationship."""
    if sex not in ("M", "F", "U"):
        raise ValueError("Sex must be M, F or U")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        clash = {"M": "mother", "F": "father"}.get(sex)
        if clash:
            for rel_path in glob.glob(os.path.join(store.data_dir, "relationships", "*.json")):
                for rel in read_json(rel_path, {}).values():
                    if rel.get("from_person_id") == person_id and rel.get("role") == clash:
                        raise ValueError(f"{person_id} is the {clash} in relationship {rel.get('id')}; "
                                         f"fix that relationship before setting sex {sex}")
        old = persons[person_id].get("sex") or "U"
        if sex != old:
            persons[person_id]["sex"] = sex
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "sex": sex, "previous": old}, **result)


def set_person_living(root, person_id, living, db_path=None):
    """Set living_override to True or False, or None to go back to the computed rule.

    Use it for a person whom the dates of their records and relatives place wrongly, or who has none at all."""
    if living is not None and not isinstance(living, bool):
        raise ValueError("living must be true, false or null")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        old = persons[person_id].get("living_override")
        if living != old:
            persons[person_id]["living_override"] = living
            check_changes(root, {path: persons}, db_path=db_path, allow_soft=True)
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "living_override": living, "previous": old}, **result)


def set_person_privacy(root, person_id, privacy, reason="", dry_run=False, db_path=None):
    """Hide one person from the website whatever `living_policy` says ("restricted"), or lift that ("default").

    The answer says what disappears with them, and which texts may still name them and need an edit by hand."""
    if privacy not in ("restricted", "default"):
        raise ValueError("privacy must be restricted or default")
    from .restricted import restriction_report
    store = CanonicalStore(root)
    with contextlib.nullcontext() if dry_run else workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        old = persons[person_id].get("privacy") or "default"
        result = {"id": person_id, "privacy": privacy, "previous": old}
        target = db_path or default_db_path(root)
        if privacy == "restricted" and os.path.isfile(target):
            with contextlib.closing(connect_db(target, read_only=True)) as con:
                if con.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone():
                    result.update(restriction_report(con, person_id, os.path.join(os.path.dirname(target), "books")))
        if dry_run:
            return dict(result, dry_run=True)
        if privacy != old:
            if privacy == "default":
                del persons[person_id]["privacy"]
            else:
                persons[person_id]["privacy"] = privacy
            check_changes(root, {path: persons}, db_path=db_path, allow_soft=True)
            write_json_atomic(path, persons)
            now = datetime.datetime.now(datetime.timezone.utc)
            row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": datetime.date.today().isoformat(), "kind": "privacy",
                   "persons": [], "person_ids": [person_id], "outcome": "unspecified",
                   "text": f"Privacy of a person set to {privacy}." + (f" {reason.strip()}" if (reason or "").strip() else "")}
            append_jsonl(store.log_month_path(row["date"][:7]), row)
            result["log_id"] = row["id"]
        return dict(result, **_sync_result(root, db_path))


def set_unnamed_parent(root, person_id, role, record_id=None, note=None, public=False, clear=False, db_path=None):
    """Mark that the records never name a person's father or mother (an illegitimate child never
    legitimized, a foundling), citing the record that leaves the parent out, or clear the mark.

    Refuses while an accepted parent_child relationship already gives that parent."""
    if role not in ("father", "mother"):
        raise ValueError("Role must be father or mother")
    if not clear and not record_id:
        raise ValueError("Give the record that leaves the parent out (--record), or --clear")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.person_shard_path(person_id)
        persons = read_json(path, {})
        if person_id not in persons:
            raise ValueError("Unknown person: " + person_id)
        person = persons[person_id]
        marks = dict(person.get("unnamed_parents") or {})
        previous = marks.get(role)
        if clear:
            marks.pop(role, None)
            value = None
        else:
            if not any(record_id in read_json(p, {}) for p in
                       glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
                raise ValueError("Unknown record: " + record_id)
            for rel_path in glob.glob(os.path.join(store.data_dir, "relationships", "*.json")):
                for rel in read_json(rel_path, {}).values():
                    if (rel.get("kind") == "parent_child" and rel.get("to_person_id") == person_id
                            and rel.get("role") == role and (rel.get("status") or "accepted") == "accepted"):
                        raise ValueError(f"{person_id} has a {role} in relationship {rel.get('id')}; "
                                         f"remove that relationship before marking the {role} as not named")
            value = {"record_id": record_id}
            if note:
                value["note"] = note
            if public:
                value["public"] = True
            marks[role] = value
        if marks:
            person["unnamed_parents"] = marks
        else:
            person.pop("unnamed_parents", None)
        if value != previous:
            write_json_atomic(path, persons)
        result = _sync_result(root, db_path)
    return dict({"id": person_id, "role": role, "unnamed_parent": value, "previous": previous}, **result)


def correct_person_event(root, person_id, event_id, changes, db_path=None, allow_soft=False, defer_reasoner=False):
    return update_event(root, event_id, changes, db_path=db_path, allow_soft=allow_soft,
                        person_id=person_id, defer_reasoner=defer_reasoner)


def update_event(root, event_id, changes, dry_run=False, db_path=None, allow_soft=False,
                 person_id=None, defer_reasoner=False):
    allowed = ("date", "place_id", "status", "conflict_note", "detail", "kind", "address_id",
               "address_unresolved", "organization_id", "organization_role", "occupation", "birth_outcome")
    if not isinstance(changes, dict) or not changes or set(changes) - set(allowed):
        extra = sorted(set(changes) - set(allowed)) if isinstance(changes, dict) else []
        raise ValueError("Expected an object with " + ", ".join(allowed)
                         + (f"; cannot change {', '.join(extra)} here. Cite or drop a record with "
                            "`person add-evidence` and `person remove-evidence`; use `record apply` with the full "
                            "record bundle for participants or other fields." if extra else ""))
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, old = _find_event(store, event_id)
        if person_id is not None:
            _graph_entry(store, "person", person_id)
            if not any(p.get("person_id") == person_id for p in old.get("participants", [])):
                raise ValueError("Unknown event for person: " + event_id)
        ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
        ev = dict(old)
        for key, value in changes.items():
            if value is None and key not in ("kind", "status"):
                ev.pop(key, None)
            elif key == "birth_outcome":
                ev[key] = value
            elif key == "date":
                if not isinstance(value, str) and not (person_id is not None and isinstance(value, dict)):
                    raise ValueError("Expected a date string or null")
                date_errs = validate_date_dict(value, f"event '{event_id}'")
                if date_errs:
                    raise ValueError("; ".join(e["message"] for e in date_errs))
                date = _normalize_date_field(value)
                if date.get("precision") == "unknown" or date.get("year") is None:
                    raise ValueError("Unrecognized date; send null to clear the date")
                parts = [date.get(k) for k in ("year", "month", "day")]
                if any(type(n) is not int or not 1 <= n <= 9999 for n in parts if n is not None):
                    raise ValueError("Invalid event date components")
                datetime.date(*(n if n is not None else 1 for n in parts))
                ev[key] = date
            elif not isinstance(value, str) or (key not in ("detail", "conflict_note") and not value.strip()):
                raise ValueError(f"{key} must be non-empty text")
            elif key == "status" and value not in ont.core["event_statuses"]:
                raise ValueError("Unknown status. Choose from " + ", ".join(ont.core["event_statuses"]))
            else:
                ev[key] = value

        misplaced = [key for key in OUTSIDE_DATE_KEYS if key in ev] if "date" in changes else []
        for key in misplaced:
            del ev[key]
        kind = ont.event_kinds.get(ev.get("kind"), {})
        if "kind" in changes:
            if not kind:
                raise ValueError("Unknown event kind")
            roles = [p.get("role") for p in ev.get("participants", [])]
            if set(roles) - set(kind["allowed_roles"]) or set(kind.get("required_roles", [])) - set(roles):
                raise ValueError("Participant roles do not match the proposed event kind")
            for role, bounds in kind.get("role_cardinality", {}).items():
                if roles.count(role) > bounds[1]:
                    raise ValueError("Too many participants for role " + role)
            for field in ("cadastral", "estate"):
                if ev.get(field) is not None and field not in kind.get("structured_fields", []):
                    raise ValueError(f"The proposed event kind cannot hold {field} data")
        location_changed = changes.keys() & {"place_id", "address_id", "address_unresolved", "kind"}
        if location_changed or ("date" in changes and kind.get("requires_place_or_year")):
            place_error = event_place_error(ev, kind)
            if place_error:
                raise ValueError("This event " + place_error)
        if location_changed:
            place, address = ev.get("place_id"), ev.get("address_id")
            if place and place not in read_json(store.places_path(), {}):
                raise ValueError("Unknown place: " + place)
            if address:
                entry = read_json(store.addresses_path(), {}).get(address)
                if entry is None or (place and entry.get("place_id") != place):
                    raise ValueError("Unknown address or address belongs to another place")
                if ev.get("address_unresolved"):
                    raise ValueError("Clear address_unresolved or address_id with null")
        if changes.keys() & {"organization_id", "organization_role"}:
            org_id = ev.get("organization_id")
            if org_id:
                orgs = read_json(store.organizations_path(), {})
                if org_id not in orgs:
                    raise ValueError("Unknown organization: " + org_id)
        if "birth_outcome" in ev:
            problem = outcome_error(ev)
            if problem:
                raise ValueError(problem)
            _require_record(store, ev["birth_outcome"]["record_id"])
        events[event_id] = ev
        changed = sorted([k for k in changes if (k in old) != (k in ev) or old.get(k) != ev.get(k)] + misplaced)
        result = {"id": event_id, "file": os.path.relpath(path, root).replace(os.sep, "/"),
                  "changed": changed, "dry_run": dry_run}
        if not defer_reasoner:
            check_changes(root, {path: events}, db_path=db_path, allow_soft=allow_soft)
        if changed and not dry_run:
            write_json_atomic(path, events)
            result.update(_sync_result(root, db_path, reasoner=not defer_reasoner))
        return result


def set_participant_occupation(root, event_id, person_id, occupation, role=None, dry_run=False, db_path=None):
    if occupation is not None and (not isinstance(occupation, str) or not occupation.strip()):
        raise ValueError("Expected a non-empty occupation or --clear")
    with workspace_lock(root):
        path, events, ev = _find_event(CanonicalStore(root), event_id)
        at = _one_participation(ev, event_id, person_id, role, "--role")
        part = ev["participants"][at]
        previous = dict(part)
        if occupation is None:
            part.pop("occupation", None)
        else:
            part["occupation"] = occupation.strip()
        result = {"id": event_id, "person_id": person_id, "role": part["role"], "dry_run": dry_run,
                  "file": os.path.relpath(path, root).replace(os.sep, "/"),
                  "changed": ["occupation"] if previous != part else []}
        check_changes(root, {path: events}, db_path=db_path)
        if previous != part and not dry_run:
            write_json_atomic(path, events)
            result.update(_sync_result(root, db_path, reasoner=True))
        return result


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


def add_event_evidence(root, person_id, event_id, entry, db_path=None, allow_soft=False, defer_reasoner=False):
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
        if not defer_reasoner:
            check_changes(root, {path: events}, db_path=db_path, allow_soft=allow_soft)
        write_json_atomic(path, events)
        return dict({"id": event_id, "evidence": citation}, **_sync_result(root, db_path, reasoner=not defer_reasoner))


def _require_record(store, rid):
    if not any(rid in read_json(p, {}) for p in glob.glob(os.path.join(store.data_dir, "records", "*.json"))):
        raise ValueError("Unknown record: " + rid)


def add_event_participant(root, event_id, entry, db_path=None, allow_soft=False, defer_reasoner=False):
    """Add one participant to an existing event, optionally creating the person. The rest of the event stays."""
    from .writer import id_error, person_slug, slug_error

    keys = ("person_id", "role", "occupation", "age_text", "recorded", "new_person")
    if not isinstance(entry, dict):
        raise ValueError("Expected an object with person_id (or new_person), role, and optional occupation, age_text")
    extra = sorted(set(entry) - set(keys))
    if extra:
        raise ValueError(f"Unknown key {', '.join(extra)}; allowed: {', '.join(keys)}")
    new_person = entry.get("new_person")
    if new_person is not None:
        if not isinstance(new_person, dict) or not new_person.get("id"):
            raise ValueError("new_person must be an object with id, full_name and sex")
        problem = name_error(new_person)
        if problem:
            raise ValueError(problem)
        if new_person.get("sex", "U") not in ("M", "F", "U"):
            raise ValueError("new_person sex must be M, F or U")
    person_id = entry.get("person_id") or (new_person or {}).get("id")
    if new_person is not None and person_id != new_person["id"]:
        raise ValueError("person_id and new_person.id differ; give one of them")
    if not isinstance(person_id, str) or not person_id:
        raise ValueError("person_id (or new_person) is required")
    for key in ("occupation", "age_text"):
        if entry.get(key) is not None and not isinstance(entry[key], str):
            raise ValueError(f"{key} must be text")
    if "recorded" in entry and recorded_error(entry["recorded"]):
        raise ValueError(recorded_error(entry["recorded"]))
    store = CanonicalStore(root)
    with workspace_lock(root):
        found = None
        for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
            events = read_json(path, {})
            if event_id in events:
                found = path, events, events[event_id]
                break
        if found is None:
            raise ValueError("Unknown event: " + event_id)
        path, events, ev = found
        kind = load_ontology(store.load_project().get("adapters") or ("cz", "fr")).event_kinds.get(ev.get("kind"), {})
        role = entry.get("role")
        if role not in kind.get("allowed_roles", []):
            raise ValueError(f"Role {role!r} is not allowed on a {ev.get('kind')} event; use one of: "
                             + ", ".join(kind.get("allowed_roles", [])))
        parts = ev.get("participants") if isinstance(ev.get("participants"), list) else []
        if any(p.get("person_id") == person_id and p.get("role") == role for p in parts):
            raise ValueError(f"{person_id} is already a {role} on event {event_id}")
        bounds = (kind.get("role_cardinality") or {}).get(role)
        if bounds and sum(p.get("role") == role for p in parts) >= bounds[1]:
            raise ValueError(f"Event {event_id} already has {bounds[1]} {role} participant(s)")
        person_paths = glob.glob(os.path.join(store.data_dir, "persons", "*.json"))
        changes = {}
        if new_person is None:
            if person_id not in read_json(store.person_shard_path(person_id), {}):
                raise ValueError("Unknown person: " + person_id + " (give new_person to create it)")
        else:
            err = id_error("Person", person_id)
            if err:
                raise ValueError(err["message"])
            people = {pid: p for pp in person_paths for pid, p in read_json(pp, {}).items()}
            if person_id in people:
                raise ValueError(f"Person {person_id} already exists; give person_id instead of new_person")
            taken = set(people) | {p.get("slug") for p in people.values() if p.get("slug")}
            taken |= {str(leg) for p in people.values() for leg in (p.get("legacy_ids") or [])}
            person = dict(new_person)
            rid = (person.get("name_status") or {}).get("record_id")
            if rid:
                if not any(e.get("record_id") == rid for e in ev.get("evidence") or []):
                    raise ValueError("name_status requires a record cited by this event")
                _require_record(store, rid)
            if person.get("slug") is not None:
                msg = slug_error(person_id, person["slug"], taken)
                if msg:
                    raise ValueError(msg)
            if not person.get("slug"):
                slug = person_slug(person, None, taken)
                if slug:
                    person["slug"] = slug
            shard = store.person_shard_path(person_id)
            changes[shard] = dict(read_json(shard, {}), **{person_id: person})
        part = {"person_id": person_id, "role": role}
        part.update({k: entry[k] for k in ("occupation", "age_text", "recorded") if entry.get(k)})
        ev["participants"] = parts + [part]
        changes[path] = events
        if not defer_reasoner:
            check_changes(root, changes, db_path=db_path, allow_soft=allow_soft)
        for change_path, data in changes.items():
            write_json_atomic(change_path, data)
        return dict({"id": event_id, "participant": part}, **_sync_result(root, db_path, reasoner=not defer_reasoner))


def set_participant_recorded(root, event_id, person_id, recorded, db_path=None):
    """Replace what one record says about a participant (`recorded`); an empty object removes it."""
    err = recorded_error(recorded) if recorded != {} else None
    if err:
        raise ValueError(err)
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, ev = _find_person_event(root, store, person_id, event_id)
        for part in ev.get("participants", []):
            if part.get("person_id") != person_id:
                continue
            if recorded:
                part["recorded"] = dict(recorded)
            else:
                part.pop("recorded", None)
        write_json_atomic(path, events)
        return dict({"id": event_id, "person_id": person_id, "recorded": recorded or None},
                    **_sync_result(root, db_path, reasoner=True))


def set_participant_age(root, event_id, person_id, age_text, role=None, db_path=None, allow_soft=False,
                        defer_reasoner=False):
    """Set or replace one participant's stated age (`age_text`, as the record gives it); None removes it.
    A person who takes part twice in the event needs `role` to say which participation."""
    if age_text is not None and (not isinstance(age_text, str) or not age_text.strip()):
        raise ValueError("age_text must be non-empty text; use --clear to remove it")
    store = CanonicalStore(root)
    with workspace_lock(root):
        found = None
        for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
            events = read_json(path, {})
            if event_id in events:
                found = path, events, events[event_id]
                break
        if found is None:
            raise ValueError("Unknown event: " + event_id)
        path, events, ev = found
        parts = [p for p in ev.get("participants") or []
                 if p.get("person_id") == person_id and (role is None or p.get("role") == role)]
        if not parts:
            raise ValueError(f"{person_id} is not a participant of event {event_id}"
                             + (f" with role {role}" if role else ""))
        if len(parts) > 1:
            raise ValueError(f"{person_id} takes part in event {event_id} as "
                             + ", ".join(p.get("role", "?") for p in parts) + "; give --role to pick one")
        if age_text is None:
            parts[0].pop("age_text", None)
        else:
            parts[0]["age_text"] = age_text.strip()
        if not defer_reasoner:
            check_changes(root, {path: events}, db_path=db_path, allow_soft=allow_soft)
        write_json_atomic(path, events)
        return dict({"id": event_id, "person_id": person_id, "role": parts[0].get("role"),
                     "age_text": parts[0].get("age_text")},
                    **_sync_result(root, db_path, reasoner=not defer_reasoner))


def _graph_entry(store, kind, entity_id, required=True):
    """Locate a single canonical row, including stale copies in other shards."""
    found = None
    for _, path, shard_kind in store.iter_canonical_files():
        if shard_kind != kind + "s":
            continue
        rows = read_json(path, {})
        if entity_id in rows:
            if found is not None:
                raise ValueError(f"Ambiguous {kind} ID: {entity_id}")
            row = rows[entity_id]
            if not isinstance(row, dict) or row.get("id", entity_id) != entity_id:
                raise ValueError(f"{kind.capitalize()} ID does not match key: {entity_id}")
            found = path, rows, row
    if found is None and required:
        raise ValueError(f"Unknown {kind}: {entity_id}")
    return found


def edit_graph_entry(root, kind, entity_id, action, reason, dry_run=False, db_path=None, allow_soft=False):
    """Remove an unreferenced person or event, or retire an event in place."""
    from .place_merge import _load, _locations, _log

    if (kind, action) not in (("person", "remove"), ("event", "remove"), ("event", "supersede")):
        raise ValueError("Unknown graph edit")
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("--reason is required")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, row = _graph_entry(store, kind, entity_id)
        rel = os.path.relpath(path, store.root).replace(os.sep, "/")
        month = datetime.date.today().isoformat()[:7]
        result = {"id": entity_id, "action": action, "files": [rel, f"data/log/{month}.jsonl"]}
        if kind == "event":
            result["person_ids"] = [p["person_id"] for p in row.get("participants") or [] if p.get("person_id")]
            result["record_ids"] = [e["record_id"] for e in row.get("evidence") or [] if e.get("record_id")]
        updated = rows.copy()
        if action == "remove":
            del updated[entity_id]
            files = _load(store)
            files[path] = updated
            blockers = _locations(store.root, files, entity_id)
            if blockers:
                raise ValueError(f"{kind.capitalize()} {entity_id} in {rel} is still referenced:\n"
                                 + "\n".join("  - " + loc for loc in blockers))
            text = _removal_text(kind, entity_id, reason)
            log_kind = "removal"
        else:
            if row.get("status") == "superseded":
                raise ValueError(f"Event {entity_id} is already superseded")
            updated[entity_id] = dict(row, status="superseded")
            result["status"] = "superseded"
            text = f"Superseded event {entity_id}. {reason}"
            log_kind = "event_supersede"
        changes = {path: updated}
        check_changes(root, changes, db_path=db_path, allow_soft=allow_soft)
        if dry_run:
            return dict(result, dry_run=True, log_id=None)
        _write_changes(store, changes)
        try:
            result["log_id"] = _log(store, log_kind, text)
        except BaseException:
            write_json_atomic(path, rows)
            raise
        return dict(result, **_sync_result(root, db_path, reasoner=True))


def _find_event(store, event_id):
    return _graph_entry(store, "event", event_id)


def _one_participation(ev, event_id, person_id, role, flag):
    """The index of `person_id`'s participation (with `role`, when given); raise when there is none or several."""
    at = [i for i, p in enumerate(ev.get("participants") or [])
          if p.get("person_id") == person_id and (role is None or p.get("role") == role)]
    if not at:
        raise ValueError(f"{person_id} is not a participant of event {event_id}" + (f" with role {role}" if role else ""))
    if len(at) > 1:
        raise ValueError(f"{person_id} takes part in event {event_id} as "
                         + ", ".join(ev["participants"][i].get("role", "?") for i in at) + f"; give {flag} to pick one")
    return at[0]


def _missing_role_warnings(ev, event_id, kind):
    roles = {p.get("role") for p in ev.get("participants") or []}
    return [f"Event {event_id} now has no {r}; add one with `person add-participant` or `person set-role`"
            for r in kind.get("required_roles", []) if r not in roles]


def _participant_log(store, ev, person_ids, text, kind="participant_correction", today=None):
    """Write a research log row for a correction, citing the event's records."""
    now = datetime.datetime.now(datetime.timezone.utc)
    record_ids = [e["record_id"] for e in ev.get("evidence") or [] if isinstance(e, dict) and e.get("record_id")]
    row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": today or datetime.date.today().isoformat(),
           "kind": kind, "persons": [{"id": p, "role": "mentioned", "how": "id"} for p in person_ids],
           "outcome": "unspecified", "volume_id": "", "record_ids": record_ids, "text": text}
    append_jsonl(store.log_month_path(row["date"][:7]), row)
    return row["id"]


def _reopen_accepted(root, store, person_ids, db_path):
    """Drop the accepted cross-record conflicts of `person_ids` whose reading groups no longer match a current
    conflict, so a change to the evidence puts the conflict back in front of a reader. Returns the dropped ids."""
    from .consistency import person_conflicts

    exc_path = store.exceptions_path()
    stored = read_json(exc_path, [])
    items = list(stored.values()) if isinstance(stored, dict) else list(stored)
    person_ids = set(person_ids)

    def accepted(ex):
        return (isinstance(ex, dict) and str(ex.get("rule_id", "")).startswith("cross_record_")
                and person_ids & set(ex.get("entity_ids") or [])
                and any(str(e).startswith("forms:") for e in ex.get("entity_ids") or []))

    if not any(accepted(ex) for ex in items):
        return []
    sync_db(root, db_path=db_path)
    con = connect_db(db_path or default_db_path(root), read_only=True)
    try:
        ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
        current = {(c.rule_id, c.person_id, "forms:" + c.digest) for c in person_conflicts(con, ont, person_ids)}
    finally:
        con.close()
    dropped = []
    for ex in items:
        if accepted(ex):
            ids = ex.get("entity_ids") or []
            forms = next(e for e in ids if str(e).startswith("forms:"))
            if not any((ex["rule_id"], pid, forms) in current for pid in ids if pid in person_ids):
                dropped.append(ex)
    if dropped:
        write_json_atomic(exc_path, [ex for ex in items if ex not in dropped])
    return [ex.get("id") for ex in dropped]


def _finish_participant_change(root, store, path, events, event_id, ev, person_id, affected, text, db_path,
                               allow_soft, defer_reasoner):
    """Check and write the event, reopen accepted conflicts of `affected` (everyone on the event before the
    change, since a spouse's role changes how a woman's surname is read) and log the change."""
    problem = outcome_error(ev)
    if problem:
        raise ValueError(problem)
    if not defer_reasoner:
        check_changes(root, {path: events}, db_path=db_path, allow_soft=allow_soft)
    write_json_atomic(path, events)
    reopened = _reopen_accepted(root, store, affected, db_path)
    if reopened:
        text += " Reopened accepted conflict(s): " + ", ".join(reopened) + "."
    log_id = _participant_log(store, ev, [person_id], text)
    return {"reopened": reopened, "log_id": log_id}


def set_participant_role(root, event_id, person_id, role, from_role=None, reason=None, db_path=None,
                         allow_soft=False, defer_reasoner=False):
    """Change one participant's role on an existing event; age, occupation and `recorded` stay. A person who
    takes part twice needs `from_role`. The change goes to the research log."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, ev = _find_event(store, event_id)
        at = _one_participation(ev, event_id, person_id, from_role, "--from-role")
        parts = ev["participants"]
        old = parts[at].get("role")
        kind = load_ontology(store.load_project().get("adapters") or ("cz", "fr")).event_kinds.get(ev.get("kind"), {})
        if role not in kind.get("allowed_roles", []):
            raise ValueError(f"Role {role!r} is not allowed on a {ev.get('kind')} event; use one of: "
                             + ", ".join(kind.get("allowed_roles", [])))
        if any(p.get("person_id") == person_id and p.get("role") == role for p in parts):
            raise ValueError(f"{person_id} is already a {role} on event {event_id}")
        bounds = (kind.get("role_cardinality") or {}).get(role)
        if bounds and sum(p.get("role") == role for p in parts) >= bounds[1]:
            holders = ", ".join(p.get("person_id", "?") for p in parts if p.get("role") == role)
            raise ValueError(f"Event {event_id} already has {bounds[1]} {role} participant(s) ({holders}); "
                             "change or remove that participant first")
        parts[at]["role"] = role
        reason = (reason or "").strip()
        text = (f"Changed the role of {person_id} on event {event_id} from {old} to {role}."
                + (f" {reason}" if reason else ""))
        affected = {p.get("person_id") for p in parts if p.get("person_id")}
        done = _finish_participant_change(root, store, path, events, event_id, ev, person_id, affected, text,
                                          db_path, allow_soft, defer_reasoner)
        return dict({"id": event_id, "person_id": person_id, "role": role, "previous": old,
                     "warnings": _missing_role_warnings(ev, event_id, kind)}, **done,
                    **_sync_result(root, db_path, reasoner=not defer_reasoner))


def remove_event_participant(root, event_id, person_id, reason, role=None, db_path=None, allow_soft=False,
                             defer_reasoner=False):
    """Remove one participant attached to an event by mistake; the person stays. `reason` goes to the research
    log. A person who takes part twice needs `role`. The last participant stays: supersede the event instead."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("--reason is required: say why the person does not belong to the event")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, events, ev = _find_event(store, event_id)
        at = _one_participation(ev, event_id, person_id, role, "--role")
        parts = ev["participants"]
        if len(parts) == 1:
            raise ValueError(f"{person_id} is the only participant of event {event_id}. Mark the event with "
                             "`person correct-event` and {\"status\": \"superseded\"} instead")
        affected = {p.get("person_id") for p in parts if p.get("person_id")}
        removed = parts.pop(at)
        kind = load_ontology(store.load_project().get("adapters") or ("cz", "fr")).event_kinds.get(ev.get("kind"), {})
        text = f"Removed {person_id} ({removed.get('role')}) from event {event_id}. {reason}"
        done = _finish_participant_change(root, store, path, events, event_id, ev, person_id, affected, text,
                                          db_path, allow_soft, defer_reasoner)
        warnings = _missing_role_warnings(ev, event_id, kind)
        if not any(p.get("person_id") == person_id
                   for evp in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json"))
                   for e in read_json(evp, {}).values() for p in e.get("participants") or []):
            warnings.append(f"{person_id} takes part in no other event. The correction log still refers to them. "
                            "Use `person merge` if they are a duplicate.")
        return dict({"id": event_id, "removed": {"person_id": person_id, "role": removed.get("role")},
                     "warnings": warnings}, **done, **_sync_result(root, db_path, reasoner=not defer_reasoner))


# Event fields two records of one event must agree on; any other field the kept event lacks is filled in.
_MERGE_MUST_AGREE = ("birth_outcome", "kind", "date", "place_id", "address_id", "organization_id", "status")
# Participant fields that must agree; another differing field keeps the kept event's value with a warning.
_MERGE_PART_MUST_AGREE = ("age_text", "age")


def merge_events(root, keep_id, drop_id, reason, dry_run=False, db_path=None, allow_soft=False,
                 defer_reasoner=False):
    """Fold `drop_id` into `keep_id` when two records describe one event (two reports of one wedding). The kept
    event gains the other's citations, its participants and any field it lacks; `drop_id` is deleted and the
    exceptions that named it name `keep_id`. Events that disagree on kind, date, place, address, status or a
    participant's age are refused. `reason` goes to the research log."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("--reason is required: say why the two events are one")
    if keep_id == drop_id:
        raise ValueError(f"Cannot merge event {keep_id} into itself")
    store = CanonicalStore(root)
    with workspace_lock(root):
        keep_path, keep_events, keep = _find_event(store, keep_id)
        drop_path, drop_events, drop = _find_event(store, drop_id)
        if keep_path == drop_path:
            drop_events = keep_events
            drop = keep_events[drop_id]
        for event in (keep, drop):
            problem = outcome_error(event)
            if problem:
                raise ValueError(problem)
        for field in _MERGE_MUST_AGREE:
            a, b = keep.get(field), drop.get(field)
            if field == "birth_outcome" and a and b:
                # The kept claim names one source. The evidence union below retains both.
                a, b = a.get("kind"), b.get("kind")
            if field == "date":
                a, b = _date_meaning(a), _date_meaning(b)
            if a and b and a != b:
                raise ValueError(f"Events {keep_id} and {drop_id} differ in {field} ({a!r} vs {b!r}); correct one "
                                 "with `person correct-event` first if they are the same event")
        merged = json.loads(json.dumps(keep))
        warnings = []
        for field, value in drop.items():
            if field in ("id", "participants", "evidence"):
                continue
            if field == "date":
                if not _date_meaning(merged.get("date")) and _date_meaning(value):
                    errors = validate_date_dict(value, f"event '{drop_id}'")
                    if errors:
                        raise ValueError("; ".join(e["message"] for e in errors))
                    merged["date"] = _normalize_date_field(value)
                continue
            if merged.get(field) in (None, "", [], {}):
                if value not in (None, "", [], {}):
                    merged[field] = value
            elif value not in (None, "", [], {}) and value != merged[field]:
                warnings.append(f"{field}: kept {merged[field]!r}, dropped {value!r} from {drop_id}")

        evidence = list(merged.get("evidence") or [])
        cited = {e.get("record_id") for e in evidence if isinstance(e, dict)}
        for e in drop.get("evidence") or []:
            if isinstance(e, dict) and e.get("record_id") not in cited:
                evidence.append(e)
                cited.add(e.get("record_id"))
        merged["evidence"] = evidence

        kind = load_ontology(store.load_project().get("adapters") or ("cz", "fr")).event_kinds.get(merged.get("kind"), {})
        parts = merged.setdefault("participants", [])
        added = []
        for p in drop.get("participants") or []:
            same = next((q for q in parts if q.get("person_id") == p.get("person_id")
                         and q.get("role") == p.get("role")), None)
            who = f"{p.get('person_id')} ({p.get('role')})"
            if same is None:
                bounds = (kind.get("role_cardinality") or {}).get(p.get("role"))
                if bounds and sum(q.get("role") == p.get("role") for q in parts) >= bounds[1]:
                    holders = ", ".join(q.get("person_id", "?") for q in parts if q.get("role") == p.get("role"))
                    raise ValueError(f"Event {keep_id} already has {bounds[1]} {p.get('role')} ({holders}) and "
                                     f"{drop_id} names {p.get('person_id')}; merge the people or fix the role first")
                parts.append(dict(p))
                added.append({"person_id": p.get("person_id"), "role": p.get("role")})
                continue
            for field, value in p.items():
                if value in (None, "", [], {}):
                    continue
                if same.get(field) in (None, "", [], {}):
                    same[field] = value
                elif same[field] != value:
                    if field in _MERGE_PART_MUST_AGREE:
                        raise ValueError(f"{who} has {field} {same[field]!r} on {keep_id} but {value!r} on "
                                         f"{drop_id}; fix it with `person set-age` first")
                    warnings.append(f"{who} {field}: kept {same[field]!r}, dropped {value!r} from {drop_id}")

        result = {"id": keep_id, "merged": drop_id, "added_participants": added, "warnings": warnings}
        new_keep = dict(keep_events, **{keep_id: merged})
        new_drop = new_keep if keep_path == drop_path else dict(drop_events)
        del new_drop[drop_id]
        changes = {keep_path: new_keep, drop_path: new_drop}
        exc_path = store.exceptions_path()
        exc_existed = os.path.isfile(exc_path)
        stored = read_json(exc_path, [])
        exc_items = json.loads(json.dumps(list(stored.values()) if isinstance(stored, dict) else list(stored)))
        repointed = []
        for ex in exc_items:
            ids = ex.get("entity_ids") if isinstance(ex, dict) else None
            if ids and drop_id in ids:
                ex["entity_ids"] = list(dict.fromkeys(keep_id if i == drop_id else i for i in ids))
                repointed.append(ex.get("id"))
        if repointed:
            changes[exc_path] = exc_items
        if not defer_reasoner:
            check_changes(root, changes, db_path=db_path, allow_soft=allow_soft)
        if dry_run:
            return dict(result, dry_run=True, event=merged, repointed_exceptions=repointed,
                        files=sorted(os.path.relpath(p, root).replace(os.sep, "/") for p in changes))

        record_ids = [e["record_id"] for e in evidence if isinstance(e, dict) and e.get("record_id")]
        people = sorted({p.get("person_id") for p in parts if p.get("person_id")})
        now = datetime.datetime.now(datetime.timezone.utc)
        text = (f"Merged event {drop_id} into {keep_id}: {json.dumps(drop, ensure_ascii=False, sort_keys=True)}. "
                f"{reason}" + (" Kept on conflict: " + "; ".join(warnings) + "." if warnings else ""))
        row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": datetime.date.today().isoformat(),
               "kind": "event_merge", "persons": [{"id": p, "role": "mentioned", "how": "id"} for p in people],
               "outcome": "unspecified", "volume_id": "", "record_ids": record_ids, "text": text}
        originals = {keep_path: keep_events, drop_path: drop_events, exc_path: stored}
        # The log row holds the dropped event in full, so it goes first: no event is deleted
        # before a durable copy of it exists.
        append_jsonl(store.log_month_path(row["date"][:7]), row)
        try:
            _write_changes(store, changes)
        except BaseException as error:
            # Try to put every file back, even when one restore fails, so neither event is lost.
            for path in changes:
                try:
                    if path == exc_path and not exc_existed:
                        if os.path.isfile(path):
                            os.remove(path)
                    else:
                        write_json_atomic(path, originals[path])
                except OSError as restore_error:
                    if hasattr(error, "add_note"):
                        error.add_note(f"Could not restore {path}: {restore_error}; "
                                       f"the dropped event is in log row {row['id']}")
            raise
        result["warnings"] = warnings + _missing_role_warnings(merged, keep_id, kind)
        return dict(result, repointed_exceptions=repointed, log_id=row["id"],
                    **_sync_result(root, db_path, reasoner=not defer_reasoner))


def _date_meaning(date):
    """What a date says, apart from how a record spelled it; None when it names no time at all."""
    if not isinstance(date, dict):
        return date or None
    if not date.get("iso") and not date.get("year"):
        return None
    return (date.get("iso"), date.get("year"), read_precision(date.get("precision")), date.get("year_end"))


def show_relationship(root, rel_id):
    with workspace_lock(root):
        return _graph_entry(CanonicalStore(root), "relationship", rel_id)[2]


def _check_link(store, rel_id, rel, role):
    a, b = rel.get("from_person_id"), rel.get("to_person_id")
    if not all(isinstance(pid, str) and pid.strip() for pid in (a, b)):
        raise ValueError("from_person_id and to_person_id are required")
    if a == b:
        raise ValueError(f"Relationship {rel_id} cannot link {a} to itself")
    parent = _graph_entry(store, "person", a)[2]
    _graph_entry(store, "person", b)
    count = 0
    for path in glob.glob(os.path.join(store.data_dir, "relationships", "*.json")):
        for other_id, other in read_json(path, {}).items():
            if other_id == rel_id or other.get("kind") != rel["kind"]:
                continue
            if {other.get("from_person_id"), other.get("to_person_id")} == {a, b}:
                raise ValueError(f"Relationship {other_id} already links {a} and {b}")
            if (other.get("to_person_id") == b and other.get("role") == rel["role"]
                    and other.get("status", "accepted") == "accepted"):
                count += 1
    if rel.get("status", "accepted") == "accepted" and "expected_sex" in role:
        if parent.get("sex") in ("M", "F") and parent["sex"] != role["expected_sex"]:
            raise ValueError(f"Person {a} has incompatible sex for role {rel['role']}")
        if count >= role["max_per_child"]:
            raise ValueError(f"Too many parents with role {rel['role']} for {b}")


def _check_citation(store, citation):
    if not isinstance(citation, dict) or set(citation) - {"record_id", "confidence", "note"}:
        raise ValueError("Expected evidence with record_id, confidence and optional note")
    rid = citation.get("record_id")
    if not isinstance(rid, str) or not rid.strip():
        raise ValueError("record_id is required")
    if citation.get("confidence") not in [c for c in load_ontology().core["confidence_order"] if c != "unk"]:
        raise ValueError("Invalid confidence")
    if not isinstance(citation.get("note", ""), str):
        raise ValueError("note must be text")
    _graph_entry(store, "record", rid)
    return rid


def _edit_citation(store, rel, action, entry):
    rid = entry.get("record_id")
    if not isinstance(rid, str) or not rid.strip():
        raise ValueError("record_id is required")
    replace = entry.get("replace", False)
    if not isinstance(replace, bool):
        raise ValueError("replace must be true or false")
    remove = action == "remove-evidence"
    allowed = {"record_id"} if remove else {"record_id", "replace", "confidence", "note"}
    if set(entry) - allowed:
        raise ValueError("Unknown evidence fields")
    evidence = list(rel.get("evidence") or [])
    matches = [i for i, e in enumerate(evidence) if e.get("record_id") == rid]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous citation: {rid}")
    if (remove or replace) and not matches:
        raise ValueError(f"Relationship does not cite {rid}")
    if remove:
        if len(evidence) == 1:
            raise ValueError(f"Cannot remove the last source {rid}; use relationship remove")
        evidence.pop(matches[0])
    else:
        if matches and not replace:
            raise ValueError(f"Relationship already cites {rid}; use replace to correct it")
        old = evidence[matches[0]] if replace else {}
        citation = {k: old[k] for k in ("record_id", "confidence", "note") if k in old}
        citation.update({k: v for k, v in entry.items() if k != "replace"})
        if citation.get("note") is None:
            citation.pop("note", None)
        _check_citation(store, citation)
        if replace:
            evidence[matches[0]] = dict(old, **citation)
            if "note" not in citation:
                evidence[matches[0]].pop("note", None)
        else:
            evidence.append(citation)
    rel["evidence"] = evidence
    return remove or replace


def _patch_proof(old, patch):
    result = dict(old) if isinstance(old, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            result[key] = _patch_proof(result.get(key), value)
        else:
            result[key] = value
    return result


def edit_relationship(root, action, rel_id, entry, reason=None, dry_run=False, db_path=None,
                      allow_soft=False, defer_reasoner=False):
    if not isinstance(entry, dict) or not entry:
        raise ValueError("Expected a non-empty relationship object")
    store = CanonicalStore(root)
    with workspace_lock(root):
        fields = {"kind", "role", "status", "notes", "proof"}
        if action == "add":
            rel_id = entry.get("id")
            err = id_error("Relationship", rel_id)
            if err:
                raise ValueError(err["message"])
            if _graph_entry(store, "relationship", rel_id, required=False):
                raise ValueError(f"Relationship {rel_id} already exists")
            path = store.relationship_shard_path(rel_id)
            rows = read_json(path, {})
            old = {}
            fields.update(("id", "from_person_id", "to_person_id", "evidence"))
        else:
            path, rows, old = _graph_entry(store, "relationship", rel_id)
        rel = old.copy()
        if action in ("add-evidence", "remove-evidence"):
            logged = _edit_citation(store, rel, action, entry)
        elif action in ("add", "update"):
            logged = action == "update"
            if set(entry) - fields:
                raise ValueError("Unknown relationship fields: " + ", ".join(sorted(set(entry) - fields)))
            for key, value in entry.items():
                if value is None and key in ("notes", "proof"):
                    rel.pop(key, None)
                elif key == "proof" and isinstance(value, dict):
                    rel[key] = _patch_proof(old.get(key), value)
                else:
                    rel[key] = value
            rel.setdefault("status", "accepted")
            role = validate_relationship_fields(rel)
            _check_link(store, rel_id, rel, role)
            if action == "add":
                evidence = rel.get("evidence")
                if not isinstance(evidence, list) or not evidence:
                    raise ValueError("Provide at least one evidence citation")
                if len({_check_citation(store, e) for e in evidence}) != len(evidence):
                    raise ValueError("Duplicate evidence record_id")
        else:
            raise ValueError("Unknown relationship action")
        if logged and not (reason or "").strip():
            raise ValueError("--reason is required")
        changed = sorted(k for k in old.keys() | rel.keys() if old.get(k) != rel.get(k))
        updated = dict(rows, **{rel_id: rel})
        if not defer_reasoner:
            check_changes(root, {path: updated}, db_path=db_path, allow_soft=allow_soft)
        people = {rel["from_person_id"], rel["to_person_id"]}
        records = [e["record_id"] for e in rel.get("evidence") or [] if e.get("record_id")]
        if action.endswith("-evidence"):
            records = [entry["record_id"]]
        result = _relationship_result(store, path, rel_id, people, records, logged)
        result.update(action=action, changed=changed)
        if dry_run or not changed:
            return dict(result, dry_run=dry_run)
        write_json_atomic(path, updated)
        if logged:
            detail = ", ".join(changed)
            if action.endswith("-evidence"):
                detail = entry["record_id"]
                if action == "add-evidence":
                    action = "replace-evidence"
            text = f"Relationship {rel_id} {action} ({detail}). {reason}"
            try:
                result["log_id"] = _relationship_log(store, people, records, text)
            except BaseException:
                write_json_atomic(path, rows)
                raise
        result["reopened"] = _reopen_accepted(root, store, people, db_path)
        return dict(result, **_sync_result(root, db_path, reasoner=not defer_reasoner))


def _relationship_result(store, path, rel_id, people, records, logged=True):
    files = [os.path.relpath(path, store.root).replace(os.sep, "/")]
    if logged:
        files.append(f"data/log/{datetime.date.today().isoformat()[:7]}.jsonl")
    return {"id": rel_id, "person_ids": sorted(people), "record_ids": records, "files": files}


def _relationship_log(store, person_ids, record_ids, text):
    now = datetime.datetime.now(datetime.timezone.utc)
    row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": datetime.date.today().isoformat(),
           "kind": "relationship_correction",
           "persons": [{"id": p, "role": "mentioned", "how": "id"} for p in sorted(person_ids)],
           "outcome": "unspecified", "volume_id": "", "record_ids": record_ids, "text": text}
    append_jsonl(store.log_month_path(row["date"][:7]), row)
    return row["id"]


def _evidence_text(evidence):
    return ", ".join(f"{e.get('record_id') or 'no record'} ({e.get('confidence') or '?'})"
                     for e in evidence or [] if isinstance(e, dict)) or "none"


def retarget_relationship(root, rel_id, from_person=None, to_person=None, reason=None, evidence=None, db_path=None,
                          allow_soft=False, defer_reasoner=False, dry_run=False):
    """Point a relationship at another person: `from_person` is the parent (or first partner), `to_person` the
    child (or second partner). Kind, role and id stay. `evidence` ({record_id, confidence, note}) replaces the
    old citations, which supported the old claim. The change goes to the research log."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("--reason is required: say what the sources show")
    if not from_person and not to_person:
        raise ValueError("Give --from or --to: the person the relationship should name instead")
    citation = None
    if evidence is not None:
        if not isinstance(evidence, dict) or set(evidence) - {"record_id", "confidence", "note"}:
            raise ValueError("evidence must be an object with record_id, confidence and optional note")
        if not isinstance(evidence.get("record_id"), str) or not evidence["record_id"].strip():
            raise ValueError("evidence needs a record_id: the record that shows the new link")
        levels = [c for c in load_ontology().core["confidence_order"] if c != "unk"]
        if evidence.get("confidence") not in levels:
            raise ValueError(f"confidence must be one of: {', '.join(levels)}")
        citation = {"record_id": evidence["record_id"].strip(), "confidence": evidence["confidence"],
                    "note": evidence.get("note") or ""}
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rels, rel = _graph_entry(store, "relationship", rel_id)
        old = {"from_person_id": rel.get("from_person_id"), "to_person_id": rel.get("to_person_id")}
        new = {"from_person_id": from_person or old["from_person_id"], "to_person_id": to_person or old["to_person_id"]}
        if new == old:
            raise ValueError(f"Relationship {rel_id} already links {old['from_person_id']} and {old['to_person_id']}")
        _check_link(store, rel_id, dict(rel, **new), validate_relationship_fields(rel))
        if citation:
            _check_citation(store, citation)
        old_evidence = rel.get("evidence") or []
        rel.update(new)
        if citation:
            rel["evidence"] = [citation]
        if not defer_reasoner:
            check_changes(root, {path: rels}, db_path=db_path, allow_soft=allow_soft)
        people = set(old.values()) | set(new.values())
        if dry_run:
            records = {e["record_id"] for e in old_evidence + rel.get("evidence", []) if e.get("record_id")}
            return dict(_relationship_result(store, path, rel_id, people, sorted(records)), dry_run=True)
        write_json_atomic(path, rels)
        reopened = _reopen_accepted(root, store, people, db_path)
        moved = "; ".join(f"{k.split('_')[0]} {old[k]} -> {new[k]}" for k in old if old[k] != new[k])
        text = (f"Retargeted relationship {rel_id} ({rel.get('kind')}, {rel.get('role')}): {moved}. {reason} "
                f"Old evidence: {json.dumps(old_evidence, ensure_ascii=False, sort_keys=True)}."
                + (f" New evidence: {_evidence_text(rel['evidence'])}." if citation else "")
                + (f" Reopened accepted conflict(s): {', '.join(reopened)}." if reopened else ""))
        record_ids = [e["record_id"] for e in rel.get("evidence") or [] if isinstance(e, dict) and e.get("record_id")]
        log_id = _relationship_log(store, people, record_ids, text)
        warnings = [] if citation else [f"Relationship {rel_id} keeps its old evidence ({_evidence_text(old_evidence)}), "
                                        "which supported the old claim; give --evidence to cite the record that "
                                        "shows the new one"]
        return dict({"id": rel_id, "previous": old, "from_person_id": new["from_person_id"],
                     "to_person_id": new["to_person_id"], "evidence": rel.get("evidence"), "reopened": reopened,
                     "log_id": log_id, "warnings": warnings}, **_sync_result(root, db_path, reasoner=not defer_reasoner))


def remove_relationship(root, rel_id, reason, db_path=None, allow_soft=False, defer_reasoner=False, dry_run=False):
    """Delete a relationship that should not exist; both people stay. `reason` goes to the research log with the
    relationship as it was, so it can be restored by hand."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("--reason is required: say why the relationship is wrong")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rels, rel = _graph_entry(store, "relationship", rel_id)
        from .place_merge import _load, _locations

        del rels[rel_id]
        files = _load(store)
        files[path] = rels
        blockers = _locations(store.root, files, rel_id)
        if blockers:
            raise ValueError(f"Relationship {rel_id} is still referenced: " + ", ".join(blockers))
        if not defer_reasoner:
            check_changes(root, {path: rels}, db_path=db_path, allow_soft=allow_soft)
        people = {rel.get("from_person_id"), rel.get("to_person_id")} - {None}
        record_ids = [e["record_id"] for e in rel.get("evidence") or [] if isinstance(e, dict) and e.get("record_id")]
        if dry_run:
            return dict(_relationship_result(store, path, rel_id, people, record_ids), dry_run=True)
        _write_changes(store, {path: rels})
        reopened = _reopen_accepted(root, store, people, db_path)
        text = (f"Removed relationship {rel_id}: {json.dumps(rel, ensure_ascii=False, sort_keys=True)}. {reason}"
                + (f" Reopened accepted conflict(s): {', '.join(reopened)}." if reopened else ""))
        log_id = _relationship_log(store, people, record_ids, text)
        return dict({"id": rel_id, "removed": rel, "reopened": reopened, "log_id": log_id},
                    **_sync_result(root, db_path, reasoner=not defer_reasoner))


CONFLICT_KINDS = ("name", "birth_surname", "birth_year", "origin")


def _exception_index(stored):
    """Keep the original list or mapping for writes, and reject ambiguous identities."""
    index = {}
    for key, entry in (stored.items() if isinstance(stored, dict) else enumerate(stored)):
        eid = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(eid, str) or not eid or eid in index or (isinstance(stored, dict) and key != eid):
            raise ValueError(f"Missing, mismatched or ambiguous exception ID: {eid}")
        if not isinstance(entry.get("rule_id"), str) or not entry["rule_id"].strip():
            raise ValueError(f"Invalid rule ID for exception {eid}")
        index[eid] = key
    return index


def inspect_exception(root, exception_id=None):
    with workspace_lock(root):
        stored = read_json(CanonicalStore(root).exceptions_path(), [])
        index = _exception_index(stored)
        if exception_id is None:
            return [stored[index[eid]] for eid in sorted(index)]
        if exception_id not in index:
            raise ValueError("Unknown exception: " + exception_id)
        return stored[index[exception_id]]


def edit_exception(root, exception_id, patch=None, remove=False, reason=None, dry_run=False,
                   allow_soft=False, db_path=None):
    """Correct an approval's explanation or citation without changing the finding it suppresses."""
    from .place_merge import _log

    store = CanonicalStore(root)
    with workspace_lock(root):
        path = store.exceptions_path()
        stored = read_json(path, [])
        index = _exception_index(stored)
        if exception_id not in index:
            raise ValueError("Unknown exception: " + exception_id)
        key = index[exception_id]
        old = stored[key]
        rule = old["rule_id"]
        if rule.startswith("cross_record_"):
            raise ValueError("Manage cross-record exceptions with person accept-conflict and its --remove flag")
        updated = stored.copy()
        result = {"id": exception_id, "rule_id": rule, "files": ["data/exceptions.json"], "dry_run": dry_run}
        if remove:
            if not (reason or "").strip():
                raise ValueError("--reason is required to remove an exception")
            del updated[key]
            result["files"].append(f"data/log/{datetime.date.today().isoformat()[:7]}.jsonl")
            result["removed"] = exception_id
        else:
            if not isinstance(patch, dict) or not patch or patch.keys() - {"reason", "record_id"}:
                raise ValueError("Patch reason or record_id. Rule and entity IDs identify the finding and stay fixed")
            entry = old.copy()
            if "reason" in patch:
                if not isinstance(patch["reason"], str) or not patch["reason"].strip():
                    raise ValueError("Expected a non-empty reason")
                entry["reason"] = patch["reason"].strip()
            if "record_id" in patch:
                record_id = patch["record_id"]
                if record_id is None:
                    entry.pop("record_id", None)
                elif isinstance(record_id, str):
                    _find_record(store, record_id)
                    entry["record_id"] = record_id
                else:
                    raise ValueError("Expected a record ID or null")
            updated[key] = entry
            result["changed"] = sorted(k for k in patch if (k in old) != (k in entry) or old.get(k) != entry.get(k))
        check_changes(root, {path: updated}, db_path=db_path, allow_soft=allow_soft)
        if dry_run or updated == stored:
            return result
        write_json_atomic(path, updated)
        if remove:
            try:
                result["log_id"] = _log(store, "removal", _removal_text("exception", exception_id, reason))
            except BaseException:
                write_json_atomic(path, stored)
                raise
        return dict(result, **_sync_result(root, db_path, reasoner=True))


def accept_conflict(root, person_id, kind, reason=None, remove=False, db_path=None, *, part=None):
    """Accept a person's current cross-record conflict of `kind` (an exception per conflicting part), or with
    `remove` drop the accepted ones. The exception names the current reading groups, so a new group lapses it."""
    from .consistency import person_conflicts

    if kind not in CONFLICT_KINDS:
        raise ValueError(f"Unknown conflict kind {kind!r}; use one of: {', '.join(CONFLICT_KINDS)}")
    if part is not None and (kind != "name" or part not in ("given", "surname")):
        raise ValueError("--part given or surname applies only to name conflicts")
    if not remove and not (reason or "").strip():
        raise ValueError("--reason is required: say what the scans showed")
    rule_id = "cross_record_" + kind
    store = CanonicalStore(root)
    with workspace_lock(root):
        if person_id not in read_json(store.person_shard_path(person_id), {}):
            raise ValueError("Unknown person: " + person_id)
        exc_path = store.exceptions_path()
        stored = read_json(exc_path, [])
        items = list(stored.values()) if isinstance(stored, dict) else list(stored)
        added = []
        conflicts = []
        if not remove or part:
            sync_db(root, db_path=db_path)
            con = connect_db(db_path or default_db_path(root), read_only=True)
            try:
                proj = store.load_project()
                ont = load_ontology(proj.get("adapters") or ("cz", "fr"))
                conflicts = [c for c in person_conflicts(con, ont, [person_id]) if c.rule_id == rule_id]
            finally:
                con.close()
            if part:
                others = {c.digest for c in conflicts if c.part != part}
                conflicts = [c for c in conflicts if c.part == part]
                if any(c.digest in others for c in conflicts):
                    raise ValueError("Both name parts have the same forms and cannot be managed separately")
            if not conflicts and not remove:
                raise ValueError(f"{person_id} has no {part or kind} conflict")
        # A digest alone identifies only a current reading. Remember the part on new
        # decisions so a later reading can replace it without dropping the other part.
        selected = {"forms:" + c.digest for c in conflicts}
        kept = [ex for ex in items if not (isinstance(ex, dict) and ex.get("rule_id") == rule_id
                                           and person_id in (ex.get("entity_ids") or [])
                                           and (not part or ex.get("part") == part
                                                or selected.intersection(ex["entity_ids"])))]
        if not remove:
            today = datetime.date.today().isoformat()
            added = [{"id": f"exc_xrec_{person_id}_{kind}_{c.digest}", "rule_id": rule_id,
                      "entity_ids": sorted([person_id, "forms:" + c.digest]), "reason": reason.strip(),
                      **({"part": c.part} if kind == "name" else {}),
                      "approved_at": today} for c in conflicts]
        elif len(kept) == len(items):
            raise ValueError(f"{person_id} has no accepted {part or kind} conflict")
        write_json_atomic(exc_path, kept + added)
        return dict({"person_id": person_id, "rule_id": rule_id, "accepted": [a["id"] for a in added],
                     "removed": len(items) - len(kept)}, **_sync_result(root, db_path, reasoner=True))


def remove_event_evidence(root, person_id, event_id, record_id, db_path=None, allow_soft=False, defer_reasoner=False):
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
        problem = outcome_error(ev)
        if problem:
            raise ValueError(problem)
        if not defer_reasoner:
            check_changes(root, {path: events}, db_path=db_path, allow_soft=allow_soft)
        write_json_atomic(path, events)
        return dict({"id": event_id, "removed": record_id}, **_sync_result(root, db_path, reasoner=not defer_reasoner))


# Shard folders where a file left with no entries is deleted instead of kept as "{}".
_SHARD_DIRS = ("records", "events", "relationships", "persons")


def _cites(item, record_id):
    return isinstance(item, dict) and item.get("record_id") == record_id


def _write_changes(store, changes):
    """Write changed canonical files; delete a shard left empty so Git shows the file gone."""
    for path, data in changes.items():
        rel = os.path.relpath(path, store.data_dir).replace("\\", "/")
        if data == {} and rel.split("/")[0] in _SHARD_DIRS:
            if os.path.isfile(path):
                os.remove(path)
        else:
            write_json_atomic(path, data)


def _append_removal_log(store, text, volume_id, record_ids=None):
    now = datetime.datetime.now(datetime.timezone.utc)
    row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": datetime.date.today().isoformat(),
           "kind": "removal", "persons": [], "outcome": "unspecified", "volume_id": volume_id, "text": text}
    if record_ids:
        row["record_ids"] = record_ids
    append_jsonl(store.log_month_path(row["date"][:7]), row)
    return row["id"]


def _committed(root, rel):
    """True when Git tracks the file and its committed copy matches, so deleting it can be undone."""
    try:
        for args in (["ls-files", "--error-unmatch", "--", rel], ["diff", "--quiet", "HEAD", "--", rel]):
            if subprocess.run(["git", "-C", root] + args, capture_output=True).returncode != 0:
                return False
        # A clean diff can hide assume-unchanged or skip-worktree files.
        git = ["git", "-C", root]
        head = subprocess.run(git + ["rev-parse", "--verify", "HEAD:./" + rel], capture_output=True, check=True)
        actual = subprocess.run(git + ["hash-object", "--", rel], capture_output=True, check=True)
        return actual.stdout == head.stdout
    except (OSError, subprocess.CalledProcessError):
        return False


def _removal_text(kind, entity_id, reason):
    reason = (reason or "").strip()
    return f"Removed {kind} {entity_id}." + (f" {reason}" if reason else "")


def _detach(shards, record_id, label, blockers, removed, detached):
    """Remove items whose only evidence is the record and strip it from the others. Returns changed paths."""
    changed = set()
    for path, items in shards.items():
        for item_id in sorted(items):
            evidence = items[item_id].get("evidence") or []
            if not any(_cites(src, record_id) for src in evidence):
                continue
            rest = [src for src in evidence if not _cites(src, record_id)]
            if rest:
                items[item_id]["evidence"] = rest
                detached.append(item_id)
                blockers.append(f"{label} {item_id} cites it")
            else:
                del items[item_id]
                removed.append(item_id)
                blockers.append(f"{label} {item_id} cites it (its only evidence)")
            changed.add(path)
    return changed


def remove_record(root, record_id, cascade=False, keep_media=False, reason=None, dry_run=False, db_path=None):
    """Remove a record. Referrers block unless `cascade` removes or detaches them; persons are never deleted."""
    store = CanonicalStore(root)
    data = store.data_dir

    def shards(pattern):
        return {path: read_json(path, {}) for path in sorted(glob.glob(os.path.join(data, *pattern.split("/"))))}

    with workspace_lock(root):
        records = shards("records/*.json")
        rec_path = next((p for p, items in records.items() if record_id in items), None)
        if rec_path is None:
            raise ValueError("Unknown record: " + record_id)
        volume_id = records[rec_path][record_id].get("volume_id") or ""
        del records[rec_path][record_id]
        changes = {rec_path: records[rec_path]}
        blockers = []
        res = {"id": record_id, "volume_id": volume_id, "removed_events": [], "detached_events": [],
               "removed_relationships": [], "detached_relationships": [], "removed_links": [],
               "cleared_name_variants": [], "cleared_unnamed_parents": [], "removed_exceptions": [],
               "detached_organizations": [], "detached_branches": []}

        events = shards("events/*/*.json")
        relationships = shards("relationships/*.json")
        before_people = {p.get("person_id") for items in events.values() for ev in items.values()
                         for p in ev.get("participants") or []}
        before_people |= {pid for items in relationships.values() for rel in items.values()
                          for pid in (rel.get("from_person_id"), rel.get("to_person_id"))}
        res["cleared_birth_outcomes"] = []
        res["cleared_name_statuses"] = []
        for path, items in events.items():
            for eid, event in items.items():
                if _cites(event.get("birth_outcome"), record_id):
                    del event["birth_outcome"]
                    blockers.append(f"birth_outcome of {eid} cites it")
                    res["cleared_birth_outcomes"].append(eid)
                    changes[path] = items
        res["cleared_birth_outcomes"].sort()
        for path in _detach(events, record_id, "event", blockers, res["removed_events"], res["detached_events"]):
            changes[path] = events[path]
        for path in _detach(relationships, record_id, "relationship", blockers,
                            res["removed_relationships"], res["detached_relationships"]):
            changes[path] = relationships[path]

        links_path = store.legacy_record_links_path()
        links = read_json(links_path, [])
        kept_links = [row for row in links if not _cites(row, record_id)]
        if len(kept_links) != len(links):
            res["removed_links"] = sorted({row["person_id"] for row in links if _cites(row, record_id)})
            blockers += [f"legacy link {pid} -> {record_id}" for pid in res["removed_links"]]
            changes[links_path] = kept_links

        persons = shards("persons/*.json")
        for path, items in persons.items():
            for pid in sorted(items):
                if _cites(items[pid].get("name_status"), record_id):
                    blockers.append(f"name_status of {pid} cites it")
                    res["cleared_name_statuses"].append(pid)
                    items[pid]["name_status"] = {"kind": "unknown"}
                    changes[path] = items
                variants = items[pid].get("name_variants")
                hits = [v for v in variants if _cites(v, record_id)] if isinstance(variants, list) else []
                for variant in hits:
                    del variant["record_id"]
                if hits:
                    res["cleared_name_variants"].append(pid)
                    blockers.append(f"name variant of {pid} cites it")
                    changes[path] = items
                # A mark that a parent is not named rests on this record alone, so it goes with it.
                marks = items[pid].get("unnamed_parents")
                cited = [r for r, m in marks.items() if _cites(m, record_id)] if isinstance(marks, dict) else []
                for role in cited:
                    del marks[role]
                    blockers.append(f"unnamed {role} of {pid} cites it")
                if cited:
                    if not marks:
                        del items[pid]["unnamed_parents"]
                    res["cleared_unnamed_parents"].append(pid)
                    changes[path] = items

        exc_path = store.exceptions_path()
        exceptions = read_json(exc_path, [])
        exc_items = list(exceptions.values()) if isinstance(exceptions, dict) else exceptions
        removed_events = set(res["removed_events"])

        def gone_events(ex):
            return sorted(removed_events & set(ex.get("entity_ids") or [])) if isinstance(ex, dict) else []

        def dropped_exc(ex):
            return _cites(ex, record_id) or bool(gone_events(ex))

        # Record-cited exceptions first, then those left naming an event this removal deletes.
        dropped = ([ex for ex in exc_items if _cites(ex, record_id)]
                   + [ex for ex in exc_items if not _cites(ex, record_id) and gone_events(ex)])
        if dropped:
            res["removed_exceptions"] = [ex.get("id") for ex in dropped]
            blockers += [f"exception {ex.get('id')} names it" if _cites(ex, record_id)
                         else f"exception {ex.get('id')} names removed event {', '.join(gone_events(ex))}"
                         for ex in dropped]
            if isinstance(exceptions, dict):
                changes[exc_path] = {k: v for k, v in exceptions.items() if not dropped_exc(v)}
            else:
                changes[exc_path] = [ex for ex in exceptions if not dropped_exc(ex)]

        orgs_path = store.organizations_path()
        orgs_data = read_json(orgs_path, {}) if os.path.isfile(orgs_path) else {}
        orgs_changed = False
        for oid in sorted(orgs_data if isinstance(orgs_data, dict) else []):
            org = orgs_data[oid]
            if not isinstance(org, dict) or not isinstance(org.get("sources"), list):
                continue
            if record_id in org["sources"]:
                org["sources"] = [s for s in org["sources"] if s != record_id]
                res["detached_organizations"].append(oid)
                blockers.append(f"organization {oid} cites it in sources")
                orgs_changed = True
        if orgs_changed:
            changes[orgs_path] = orgs_data

        branches_path = store.branches_path()
        branches = read_json(branches_path, {})
        for bid in sorted(branches if isinstance(branches, dict) else []):
            extra = branches[bid].get("extra") if isinstance(branches[bid], dict) else None
            rids = extra.get("record_ids") if isinstance(extra, dict) else None
            if isinstance(rids, list) and record_id in rids:
                extra["record_ids"] = [rid for rid in rids if rid != record_id]
                res["detached_branches"].append(bid)
                blockers.append(f"branch {bid} lists it in extra.record_ids")
                changes[branches_path] = branches

        if blockers and not cascade:
            raise ValueError(f"Record {record_id} is still referenced:\n"
                             + "\n".join("  - " + b for b in blockers)
                             + "\nRerun with --cascade to remove or detach them (add --dry-run to see the plan first).")

        after_people = {p.get("person_id") for items in events.values() for ev in items.values()
                        for p in ev.get("participants") or []}
        after_people |= {pid for items in relationships.values() for rel in items.values()
                         for pid in (rel.get("from_person_id"), rel.get("to_person_id"))}
        res["orphaned_persons"] = sorted(p for p in before_people - after_people if p)

        link_re = re.compile("/" + re.escape(record_id) + r"(?![\w-])")
        warnings = []
        for rel, abs_path, kind in store.iter_canonical_files():
            if kind == "story":
                with open(abs_path, encoding="utf-8-sig") as f:
                    if link_re.search(f.read()):
                        warnings.append(f"{rel} links to record {record_id}")
        for items in persons.values():
            for pid in sorted(items):
                if link_re.search(str(items[pid].get("notes") or "")):
                    warnings.append(f"notes of person {pid} link to record {record_id}")
        res["warnings"] = warnings

        media = [f"{folder}/{record_id}.jpg" for kind in ("sources", "crops") for folder in media_heads(kind)
                 if os.path.isfile(os.path.join(store.root, folder, record_id + ".jpg"))]   # both spellings (issue #17)
        res["deleted_media"] = []
        for rel in ([] if keep_media else media):
            if _committed(store.root, rel):
                res["deleted_media"].append(rel)
            else:
                # Git cannot bring back a scan that was never committed, so it stays.
                warnings.append(f"{rel} kept: Git could not confirm it is committed, so deleting it might not be undone. "
                                "Delete it by hand if it is not needed, before another record reuses the id.")

        check_changes(root, changes, db_path=db_path)
        if dry_run:
            return dict(res, dry_run=True, log_id=None)

        _write_changes(store, changes)
        res["log_id"] = _append_removal_log(store, _removal_text("record", record_id, reason), volume_id,
                                            record_ids=[record_id])
        for rel in list(res["deleted_media"]):
            try:
                os.remove(os.path.join(store.root, *rel.split("/")))
            except OSError as exc:
                res["deleted_media"].remove(rel)
                warnings.append(f"{rel} could not be deleted: {exc}")
        return dict(res, **_sync_result(root, db_path, reasoner=True))


def remove_registry(root, kind, entity_id, reason=None, dry_run=False, db_path=None):
    """Refuse removal while any canonical file still refers to this entry."""
    from .place_merge import _load, _locations, _log

    if kind not in REGISTRIES:
        raise ValueError("Unknown registry")
    singular = REGISTRIES[kind]
    store = CanonicalStore(root)
    path = getattr(store, kind + "_path")()
    with workspace_lock(root):
        files = _load(store)
        data = files.get(path, {})
        entries = _registry_entries(kind, data)
        if entity_id not in entries:
            raise ValueError(f"Unknown {singular}: {entity_id}")
        del entries[entity_id]
        files[path] = list(entries.values()) if isinstance(data, list) else entries
        affected = [f"data/{kind}.json"]
        blockers = []
        if kind == "volumes":
            shard = store.record_shard_path(entity_id)
            if shard in files:
                affected.append(os.path.relpath(shard, root).replace("\\", "/"))
            for source, rows in files.items():
                rel = os.path.relpath(source, root).replace("\\", "/")
                if rel.startswith("data/records/"):
                    records = [rid for rid, rec in rows.items() if source == shard or rec.get("volume_id") == entity_id]
                    if records:
                        blockers.append(f"{len(records)} record(s): {', '.join(records)}. Remove with record remove.")
                elif rel.startswith("data/events/"):
                    blockers.extend(f"event {eid} has this volume_id" for eid, ev in rows.items()
                                    if ev.get("volume_id") == entity_id)
                elif rel == "data/places.json":
                    blockers.extend(f"place {pid} lists it in a jurisdiction" for pid, place in rows.items()
                                    if any(entity_id in (j.get("volume_ids") or [])
                                           for j in place.get("jurisdictions") or []))
                elif rel.startswith("data/log/"):
                    # Removal history keeps the former volume ID even after its last record goes.
                    files[source] = [row for row in rows if row.get("kind") != "removal"]
        if kind == "branches":
            from .book_metadata import frontmatter
            for rel, source, file_kind in store.iter_canonical_files():
                if file_kind == "story":
                    with open(source, encoding="utf-8-sig") as stream:
                        if frontmatter(stream.read()).get("branch") == entity_id:
                            blockers.append(rel)
        blockers.extend(_locations(root, files, entity_id))
        if blockers:
            hint = f" or use registry merge {kind}" if kind in ("places", "addresses") else ""
            raise ValueError(f"{singular.capitalize()} {entity_id} is still in use; move the references{hint}:\n"
                             + "\n".join("  - " + loc for loc in blockers))
        if dry_run:
            return {"id": entity_id, "files": affected, "dry_run": True, "log_id": None}
        write_json_atomic(path, files[path])
        text = _removal_text(singular, entity_id, reason)
        if kind == "volumes":
            if os.path.isfile(shard):
                os.remove(shard)
            log_id = _append_removal_log(store, text, entity_id)
        else:
            log_id = _log(store, "removal", text)
        return dict({"id": entity_id, "log_id": log_id}, **_sync_result(root, db_path, reasoner=True))


def remove_volume(root, volume_id, reason=None, dry_run=False, db_path=None):
    return remove_registry(root, "volumes", volume_id, reason, dry_run, db_path)


def set_verified(root, record_id, clear=False, db_path=None):
    """Mark a complete record as checked by hand against its scan (`extraction_verified: <today>`), or clear the
    mark, and log either. `extraction eval` measures the coverage checks on marked records."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
            records = read_json(path, {})
            if record_id not in records:
                continue
            rec = records[record_id]
            if clear:
                rec.pop("extraction_verified", None)
                text = f"Cleared the verified mark of record {record_id}."
            else:
                if (rec.get("extraction_state") or "complete") != "complete":
                    raise ValueError(f"Record {record_id} has extraction_state {rec.get('extraction_state')}; only a "
                                     "complete record can be marked verified.")
                rec["extraction_verified"] = datetime.date.today().isoformat()
                text = f"Marked record {record_id} verified: its extraction was checked by hand against the scan."
            write_json_atomic(path, records)
            now = datetime.datetime.now(datetime.timezone.utc)
            row = {"id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", "date": datetime.date.today().isoformat(),
                   "kind": "verification", "persons": [], "outcome": "unspecified",
                   "volume_id": rec.get("volume_id") or "", "record_ids": [record_id], "text": text}
            append_jsonl(store.log_month_path(row["date"][:7]), row)
            result = _sync_result(root, db_path)
            return dict({"id": record_id, "extraction_verified": rec.get("extraction_verified"),
                         "log_id": row["id"]}, **result)
    raise ValueError("Unknown record: " + record_id)


def _reading_stale_warnings(root, db_path, record_id):
    """Unlinked events of the record's people that still hold an uncertain reading "(?)"."""
    from .stale_copies import record_person_ids, stale_copy_warnings

    con = connect_db(db_path or default_db_path(root), read_only=True)
    try:
        return stale_copy_warnings(con, record_id, record_person_ids(con, record_id))
    finally:
        con.close()


def set_reading_status(
    root,
    record_id,
    confidence=None,
    review=None,
    note=None,
    read_by=None,
    clear=False,
    db_path=None,
):
    """Set or clear reading confidence and review status on an existing record, and log the change."""
    from .writer import READING_CONFIDENCE_VALUES, READING_REVIEW_VALUES

    if not clear:
        if confidence is not None and confidence != "" and confidence not in READING_CONFIDENCE_VALUES:
            raise ValueError(
                f"Invalid reading_confidence '{confidence}' (expected one of {', '.join(READING_CONFIDENCE_VALUES)})"
            )
        if review is not None and review != "" and review not in READING_REVIEW_VALUES:
            raise ValueError(
                f"Invalid reading_review '{review}' (expected one of {', '.join(READING_REVIEW_VALUES)})"
            )
        if confidence is None and review is None and note is None and read_by is None:
            raise ValueError("Specify at least one of --confidence, --review, --note, --read-by, or --clear.")

    store = CanonicalStore(root)
    with workspace_lock(root):
        for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
            records = read_json(path, {})
            if record_id not in records:
                continue
            rec = records[record_id]
            if clear:
                for key in ("reading_confidence", "reading_review", "reading_note", "read_by"):
                    rec.pop(key, None)
                text = f"Cleared reading status on record {record_id}."
            else:
                changes = []
                for key, val in (
                    ("reading_confidence", confidence),
                    ("reading_review", review),
                    ("reading_note", note),
                    ("read_by", read_by),
                ):
                    if val is None:
                        continue
                    if val == "":
                        rec.pop(key, None)
                    else:
                        rec[key] = val
                    changes.append(f"{key}={val or '(cleared)'}")
                text = f"Updated reading status on record {record_id}: {', '.join(changes)}."
            write_json_atomic(path, records)
            now = datetime.datetime.now(datetime.timezone.utc)
            row = {
                "id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}",
                "date": datetime.date.today().isoformat(),
                "kind": "reading_review",
                "persons": [],
                "outcome": "unspecified",
                "volume_id": rec.get("volume_id") or "",
                "record_ids": [record_id],
                "text": text,
            }
            append_jsonl(store.log_month_path(row["date"][:7]), row)
            result = _sync_result(root, db_path)
            warnings = [] if clear or "sync_error" in result else _reading_stale_warnings(root, db_path, record_id)
            return dict(
                {
                    "id": record_id,
                    "reading_confidence": rec.get("reading_confidence") or "",
                    "reading_review": rec.get("reading_review") or "",
                    "reading_note": rec.get("reading_note") or "",
                    "read_by": rec.get("read_by") or "",
                    "log_id": row["id"],
                    "warnings": warnings,
                },
                **result,
            )
    raise ValueError("Unknown record: " + record_id)


def set_cause_of_death(
    root,
    record_id,
    status=None,
    original=None,
    translation=None,
    confidence=None,
    note=None,
    clear=False,
    db_path=None,
):
    """Set or clear structured cause_of_death on an existing record, and log the change."""
    from .writer import validate_cause_of_death

    if not clear:
        if not status:
            raise ValueError("Specify --status (stated|illegible|blank|no_column) or --clear.")
        payload = {"status": status}
        if original:
            payload["original"] = original
        if translation:
            payload["translation"] = translation
        if confidence:
            payload["confidence"] = confidence
        if note:
            payload["note"] = note
        err = validate_cause_of_death(payload)
        if err:
            raise ValueError(err)
    else:
        payload = None

    store = CanonicalStore(root)
    with workspace_lock(root):
        for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
            records = read_json(path, {})
            if record_id not in records:
                continue
            rec = records[record_id]
            if clear:
                rec.pop("cause_of_death", None)
                text = f"Cleared cause_of_death on record {record_id}."
            else:
                rec["cause_of_death"] = payload
                text = f"Set cause_of_death on record {record_id} (status={payload['status']})."
            write_json_atomic(path, records)
            now = datetime.datetime.now(datetime.timezone.utc)
            row = {
                "id": f"log_{now.strftime('%Y%m%dT%H%M%S%f')}",
                "date": datetime.date.today().isoformat(),
                "kind": "cause_of_death",
                "persons": [],
                "outcome": "unspecified",
                "volume_id": rec.get("volume_id") or "",
                "record_ids": [record_id],
                "text": text,
            }
            append_jsonl(store.log_month_path(row["date"][:7]), row)
            result = _sync_result(root, db_path)
            return dict(
                {
                    "id": record_id,
                    "cause_of_death": rec.get("cause_of_death"),
                    "log_id": row["id"],
                },
                **result,
            )
    raise ValueError("Unknown record: " + record_id)


def import_recorded(root, lines, dry_run=False, db_path=None):
    """Backfill `recorded` from `consistency export` lines a text model filled. Each value must occur in its
    record's text (see `value_in_text`) and each target must be a participant of an event the record is the
    primary source of (the record `consistency export` lists it under); anything else, and a value that differs
    from one an earlier line gave, is refused and listed. Values merge into what the participant already has.
    Checks and writes run under the workspace lock, so the files written are the ones validated."""
    from .consistency import PRIMARY_RECORD_SQL, RECORDED_KEYS, record_text, value_in_text

    store = CanonicalStore(root)
    refused, accepted = [], {}
    with workspace_lock(root):
        sync_db(root, db_path=db_path)
        con = connect_db(db_path or default_db_path(root), read_only=True)
        try:
            places = dict(con.execute("SELECT id, name FROM places").fetchall())
            for line in lines:
                rec_id = line.get("record_id") if isinstance(line, dict) else None
                _year, _kind, orig, translation = (record_text(con, rec_id) if isinstance(rec_id, str)
                                                   else (None, "", "", ""))
                text = orig + "\n" + translation
                for part in (line.get("participants") or []) if isinstance(line, dict) else []:
                    ev_id, pid = part.get("event_id"), part.get("person_id")
                    where = {"record_id": rec_id, "event_id": ev_id, "person_id": pid}
                    cited = con.execute(
                        "SELECT 1 FROM events e JOIN event_participants ep ON ep.event_id = e.id "
                        f"WHERE e.id=? AND ep.person_id=? AND ({PRIMARY_RECORD_SQL})=?",
                        (ev_id, pid, rec_id)).fetchone()
                    recorded = part.get("recorded")
                    if not cited or not isinstance(recorded, dict):
                        refused.append(dict(where, key="*", value=None,
                                            reason="not a participant of an event this record is the primary "
                                                   "source of"))
                        continue
                    for key, value in recorded.items():
                        if key not in RECORDED_KEYS or not isinstance(value, str) or not value.strip():
                            reason = "unknown key" if key not in RECORDED_KEYS else "not a non-empty string"
                        elif key == "origin_place_id":
                            reason = ("unknown place" if value not in places else
                                      None if value_in_text("origin", places[value] or "", text)
                                      else "place name not found in the record's text")
                        else:
                            reason = None if value_in_text(key, value, text) else "not found in the record's text"
                        earlier = accepted.get((ev_id, pid), {}).get(key)
                        if not reason and earlier is not None and earlier != value.strip():
                            reason = "conflicts with an earlier line"
                        if reason:
                            refused.append(dict(where, key=key, value=value, reason=reason))
                        else:
                            accepted.setdefault((ev_id, pid), {})[key] = value.strip()
        finally:
            con.close()
        if not dry_run and accepted:
            files = {}
            for path in glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")):
                events = read_json(path, {})
                if any(ev_id in events for ev_id, _ in accepted):
                    files[path] = events
            for path, events in files.items():
                for (ev_id, pid), values in accepted.items():
                    for part in events.get(ev_id, {}).get("participants", []):
                        if part.get("person_id") == pid:
                            part["recorded"] = dict(part.get("recorded") or {}, **values)
                write_json_atomic(path, events)
    res = {"dry_run": bool(dry_run), "participants_filled": len(accepted),
           "values_written": sum(len(v) for v in accepted.values()), "refused": refused}
    if dry_run or not accepted:
        return res
    return dict(res, **_sync_result(root, db_path, reasoner=True))
