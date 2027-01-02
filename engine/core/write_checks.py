"""Validate candidate canonical changes before applying them to a workspace."""
import contextlib
import contextvars
import os

from .db import (
    _delete_for_file,
    _load_file_into_db,
    _recompute_derived,
    connect_db,
    default_db_path,
    sync_db,
)
from .ontology import load_ontology
from .reasoner import run_reasoner
from .scratch import CHECK_PREFIX, scratch_dir
from .scratch_snapshot import snapshot_db
from .storage import CanonicalStore, write_json_atomic

_DEFER_CHECKS: contextvars.ContextVar[bool] = contextvars.ContextVar("engine_defer_check_changes", default=False)


@contextlib.contextmanager
def deferred_check_changes(enabled: bool = True):
    """Skip per-step `check_changes` during a batch run; the batch checks the reasoner once at the run boundary."""
    token = _DEFER_CHECKS.set(enabled)
    try:
        yield
    finally:
        _DEFER_CHECKS.reset(token)


def _findings(db_path):
    con = connect_db(db_path)
    try:
        return run_reasoner(con, write_results=False)
    finally:
        con.close()


def _kind_for_rel(rel_path: str) -> str:
    rel = rel_path.replace("\\", "/")
    if rel == "project.json":
        return "project"
    if rel.startswith("data/persons/"):
        return "persons"
    if rel.startswith("data/relationships/"):
        return "relationships"
    if rel.startswith("data/events/"):
        return "events"
    if rel.startswith("data/records/"):
        return "records"
    if rel == "data/volumes.json":
        return "volumes"
    if rel == "data/places.json":
        return "places"
    if rel == "data/addresses.json":
        return "addresses"
    if rel == "data/organizations.json":
        return "organizations"
    if rel == "data/branches.json":
        return "branches"
    if rel == "data/exceptions.json":
        return "exceptions"
    if rel == "data/documents.json":
        return "documents"
    if rel == "data/surnames.json":
        return "surnames"
    if rel == "data/legacy_record_links.json":
        return "record_links"
    if rel.startswith("data/research/"):
        return "research"
    if rel.startswith("data/log/"):
        return "log"
    return "story"


def check_changes(root, changes, write_file=write_json_atomic, person_aliases=None, db_path=None, allow_soft=False,
                  known=(), diff=None):
    """Fast dry-run ontology check: clones existing engine.sqlite (never mutates root) and applies delta.

    Returns the findings the changes resolve, as [rule_id, entity_ids]; `known` takes such findings and lets them come back.
    A dict passed as `diff` receives the soft and info findings the changes add under "added", and the findings of
    every severity they settle under "resolved".
    """
    if _DEFER_CHECKS.get():
        return []
    store = CanonicalStore(root)
    proj = store.load_project()
    ont = load_ontology(proj.get("adapters") or ("cz", "fr"))

    live_db = db_path or default_db_path(root)
    with scratch_dir(CHECK_PREFIX) as temp:
        tmp_db = os.path.join(temp, "db.sqlite")
        if os.path.isfile(live_db):
            snapshot_db(live_db, tmp_db)
        sync_db(root, db_path=tmp_db)
        before = _findings(tmp_db)
        if changes and os.path.isfile(tmp_db):
            con = connect_db(tmp_db, read_only=False)
            try:
                with con:
                    for path, data in changes.items():
                        rel = os.path.relpath(path, root).replace("\\", "/")
                        target = os.path.join(temp, *rel.split("/"))
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        write_file(target, data)
                        kind = _kind_for_rel(rel)
                        _delete_for_file(con, rel, kind)
                        _load_file_into_db(con, rel, target, kind)
                    _recompute_derived(con, ont)
            finally:
                con.close()
        after = _findings(tmp_db)
        aliases = person_aliases or {}
        base = {
            (f["rule_id"], tuple(sorted({aliases.get(entity, entity) for entity in f["entity_ids"]})))
            for f in before["hard"] + before["soft"]
        } | {(rule_id, tuple(entity_ids)) for rule_id, entity_ids in known}
        new_hard = [f for f in after["hard"] if (f["rule_id"], tuple(f["entity_ids"])) not in base]
        if new_hard:
            raise ValueError("New hard violations: " + "; ".join(f["message"] for f in new_hard))
        if diff is not None:
            had = base | {(f["rule_id"], tuple(f["entity_ids"])) for f in before["info"]}
            now = {(f["rule_id"], tuple(f["entity_ids"])) for f in after["hard"] + after["soft"] + after["info"]}
            diff["added"] = [f for f in after["soft"] + after["info"] if (f["rule_id"], tuple(f["entity_ids"])) not in had]
            diff["resolved"] = sorted([rule_id, list(ids)] for rule_id, ids in {
                (f["rule_id"], tuple(f["entity_ids"])) for f in before["hard"] + before["soft"] + before["info"]} - now)
        if not allow_soft:
            new_soft = [f for f in after["soft"] if (f["rule_id"], tuple(f["entity_ids"])) not in base]
            if new_soft:
                raise ValueError(
                    "New soft violations: "
                    + "; ".join(f["message"] for f in new_soft)
                    + " (pass --allow-soft or add a confirmed exception in data/exceptions.json)"
                )
        left = {(f["rule_id"], tuple(f["entity_ids"])) for f in after["hard"] + after["soft"]}
        return sorted([rule_id, list(entity_ids)] for rule_id, entity_ids in
                      {(f["rule_id"], tuple(f["entity_ids"])) for f in before["hard"] + before["soft"]} - left)


def refresh_reasoner(root, db_path=None):
    return sync_db(root, db_path=db_path, refresh=True)
