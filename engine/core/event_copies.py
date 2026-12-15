"""Event IDs stored in more than one canonical event file, and their repair.

Sync loads every event file into one `events` table, so when an ID sits in two files the copy loaded last
wins and the other is silently lost. `record apply` writes an event to its record's volume file; a copy
left in another file is stale.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .storage import CanonicalStore, read_json, workspace_lock

EVENT_DIRS = ("data/events/by-volume/", "data/events/unlinked/")


def is_event_shard(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    name = rel.rsplit("/", 1)[-1]
    return rel.startswith(EVENT_DIRS) and rel.count("/") == 3 and name.endswith(".json") \
        and not name.startswith(".tmp_")


def event_copies(root: str) -> Dict[str, List[str]]:
    """{event id: [relative file, ...]} for each ID found in more than one canonical event file."""
    files: Dict[str, List[str]] = {}
    for rel, path, kind in CanonicalStore(root).iter_canonical_files():
        if kind == "events":
            for eid in read_json(path, {}) or {}:
                files.setdefault(eid, []).append(rel)
    return {eid: rels for eid, rels in sorted(files.items()) if len(rels) > 1}


def copy_message(eid: str, rels: List[str]) -> str:
    return (f"Event {eid} is stored in {', '.join(rels)}; sync keeps only one copy. Remove the stale one "
            "(`check --fix-event-copies` keeps the copy in the file its record's volume picks).")


def fix_event_copies(root: str) -> Dict[str, Any]:
    """Keep each duplicated event in the file `event_shard_path` picks for it and delete the other copies.

    An ID is left alone, and listed under `left`, unless exactly one copy sits in the file its own evidence
    points to (a copy in a volume file beats one in unlinked/). Each removed copy is listed with the fields in which it differed from the kept one."""
    store = CanonicalStore(root)
    removed: List[Dict[str, Any]] = []
    left: List[Dict[str, Any]] = []
    with workspace_lock(root):
        copies = event_copies(root)
        if not copies:
            return {"removed": removed, "left": left}
        record_to_volume: Dict[str, str] = {}
        for rel, path, kind in store.iter_canonical_files():
            if kind == "records":
                for rid, rec in (read_json(path, {}) or {}).items():
                    if isinstance(rec, dict) and rec.get("volume_id"):
                        record_to_volume[rid] = rec["volume_id"]
        for eid, rels in copies.items():
            stored = {rel: read_json(os.path.join(store.root, *rel.split("/")), {})[eid] for rel in rels}
            home = [rel for rel, ev in stored.items()
                    if os.path.normcase(os.path.abspath(store.event_shard_path(ev, record_to_volume)))
                    == os.path.normcase(os.path.join(store.root, *rel.split("/")))]
            # A copy whose record picks a volume file beats one that only lands in unlinked/ for lack of evidence.
            home = [rel for rel in home if rel.startswith(EVENT_DIRS[0])] or home
            if len(home) != 1:
                left.append({"id": eid, "files": rels})
                continue
            kept = stored[home[0]]
            for rel, ev in stored.items():
                if rel == home[0]:
                    continue
                store.delete_from_sharded_dict(os.path.join(store.root, *rel.split("/")), [eid])
                changed = sorted(k for k in set(ev) | set(kept) if ev.get(k) != kept.get(k))
                removed.append({"id": eid, "file": rel, "kept": home[0], "changed": changed})
    return {"removed": removed, "left": left}
