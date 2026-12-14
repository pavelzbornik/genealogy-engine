"""Run a JSON manifest of engine write steps: rehearse all of them on a scratch copy, then write.

A manifest replaces the shell scripts that chained `record media`, `record boxes`, `person name-variant`, `log add`
and `research event`. Those scripts stopped halfway on the first bad step and left the workspace half written.

`run_manifest` first checks the manifest's shape. It then copies `project.json`, `data/` and the SQLite cache into a
temporary directory and runs every step there with the same engine functions the CLI uses, so a step can rely on a
record or person that an earlier step creates. Only when every step succeeds there does it run them on the workspace.

Manifest:

    {"steps": [
      {"op": "record apply", "bundle": "work/bundle.json"},
      {"op": "record media", "src": "work/scans/vue-25.jpg", "record_id": "rec_1", "crop": "0.1,0.2,0.9,0.6"},
      {"op": "record boxes", "record_id": "rec_1", "boxes": [[0.1, 0.2, 0.5, 0.4]], "note": ""},
      {"op": "person name-variant", "person_id": "I246", "name": "Izabeo", "record_id": "rec_1"},
      {"op": "person name-variant", "person_id": "I246", "name": "Isabeau", "remove": true},
      {"op": "log add", "entry": "work/log.json", "persons": ["I246:searched"], "outcome": "found"},
      {"op": "research event", "entry": {...}}
    ]}

The other ops are `person correct-event`, `person add-evidence`, `person remove-evidence`,
`person add-participant`, `person set-age`, `person set-role`, `person remove-participant`,
`person merge-events`, `relationship retarget`, `relationship remove` and `registry upsert`.

Paths are relative to the workspace root. `bundle`, `entry` and `changes` take a path or an inline object.

Another process can still write between the rehearsal and the real run; if a step then fails, the report says which
steps were already written.
"""
from __future__ import annotations

import contextlib
import contextvars
import glob
import os
import shutil
import tempfile
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .db import default_db_path
from .storage import read_json
from .writer import ValidationError


class ManifestError(ValueError):
    """The manifest is malformed; nothing ran."""


# op: (required keys, optional keys)
OPS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "record apply": (("bundle",), ("allow_homonym",)),
    "record media": (("src", "record_id"), ("crop", "contrast")),
    "record boxes": (("record_id",), ("boxes", "note", "entry")),
    "person name-variant": (("person_id", "name"), ("record_id", "remove")),
    "person set-name": (("person_id",), ("given_name", "surname", "full_name", "maiden_surname", "keep_variant", "slug", "refresh_slug")),
    "person note": (("person_id", "text"), ("append",)),
    "person sex": (("person_id", "sex"), ()),
    "person living": (("person_id", "living"), ()),
    "person unlink-record": (("person_id", "record_id"), ()),
    "person correct-event": (("person_id", "event_id", "changes"), ("allow_soft",)),
    "person add-evidence": (("person_id", "event_id", "entry"), ("allow_soft",)),
    "person remove-evidence": (("person_id", "event_id", "record_id"), ("allow_soft",)),
    "person add-participant": (("event_id", "entry"), ("allow_soft",)),
    "person set-age": (("event_id", "person_id", "age_text"), ("role", "allow_soft")),
    "person set-role": (("event_id", "person_id", "role"), ("from_role", "reason", "allow_soft")),
    "person remove-participant": (("event_id", "person_id", "reason"), ("role", "allow_soft")),
    "person merge-events": (("keep_event_id", "drop_event_id", "reason"), ("allow_soft",)),
    "relationship retarget": (("rel_id", "reason"), ("from_person_id", "to_person_id", "evidence", "allow_soft")),
    "relationship remove": (("rel_id", "reason"), ("allow_soft",)),
    "log add": (("entry",), ("persons", "outcome", "same_attempt")),
    "research event": (("entry",), ()),
    "registry upsert": (("kind", "id", "entry"), ()),
}
PATH_KEYS = ("src",)
OBJECT_KEYS = ("bundle", "entry", "changes")


def log_entry_with_persons(entry: Dict[str, Any], persons: List[str], outcome: Optional[str] = None,
                           same_attempt: Optional[str] = None) -> Dict[str, Any]:
    """Add `ID[:searched|:mentioned]` persons and an outcome to a log entry, as `log add --person` does."""
    entry = dict(entry)
    rows = entry.get("persons") or []
    rows = list(rows) if isinstance(rows, list) else [rows]
    for value in persons:
        parts = value.rsplit(":", 1)
        pid, role = (parts[0], parts[1]) if len(parts) == 2 and parts[1] in ("searched", "mentioned") else (value, "searched")
        rows.append({"id": pid, "role": role, "how": "id"})
    entry["persons"] = rows
    if outcome is not None:
        entry["outcome"] = outcome
    if same_attempt is not None:
        entry["same_attempt"] = same_attempt
    return entry


def _steps_of(manifest: Any) -> List[Dict[str, Any]]:
    steps = manifest.get("steps") if isinstance(manifest, dict) else manifest
    if not isinstance(steps, list) or not steps:
        raise ManifestError("A manifest is a non-empty list of steps, or an object with a non-empty \"steps\" list")
    return steps


def check_manifest(root: str, manifest: Any) -> List[Dict[str, Any]]:
    """Check every step's op and keys and load file arguments. Return steps with absolute paths and inline objects."""
    problems: List[str] = []
    resolved: List[Dict[str, Any]] = []
    for n, step in enumerate(_steps_of(manifest), 1):
        if not isinstance(step, dict):
            problems.append(f"step {n}: expected an object")
            continue
        op = step.get("op")
        if not isinstance(op, str) or op not in OPS:
            problems.append(f"step {n}: unknown op {op!r}; use one of: {', '.join(OPS)}")
            continue
        required, optional = OPS[op]
        missing = [k for k in required if k not in step]
        unknown = [k for k in step if k != "op" and k not in required + optional]
        if missing:
            problems.append(f"step {n} ({op}): missing {', '.join(missing)}")
        if unknown:
            problems.append(f"step {n} ({op}): unknown key {', '.join(unknown)}; allowed: {', '.join(required + optional)}")
        if op == "record boxes" and "boxes" not in step and "entry" not in step:
            problems.append(f"step {n} ({op}): give boxes or entry")
        out = dict(step)
        for key in PATH_KEYS:
            if isinstance(out.get(key), str):
                out[key] = os.path.join(root, out[key])
        for key in OBJECT_KEYS:
            if isinstance(out.get(key), str):
                path = os.path.join(root, out[key])
                try:
                    out[key] = read_json(path)
                except ValueError as exc:
                    problems.append(f"step {n} ({op}): {out[key]} is not valid JSON ({exc})")
                    continue
                if out[key] is None:
                    problems.append(f"step {n} ({op}): file not found: {step[key]}")
            if key in out and out[key] is not None and not isinstance(out[key], dict):
                problems.append(f"step {n} ({op}): {key} must be a path to a JSON object, or an object")
        if "persons" in out and (not isinstance(out["persons"], list) or not all(isinstance(p, str) for p in out["persons"])):
            problems.append(f"step {n} ({op}): persons must be a list like [\"I12:searched\"]")
        resolved.append(out)
    if problems:
        raise ManifestError("Manifest not run:\n  " + "\n  ".join(problems))
    return resolved


def _record_exists(root: str, record_id: str) -> bool:
    return any(record_id in (read_json(p, {}) or {})
               for p in glob.glob(os.path.join(root, "data", "records", "*.json")))


_DEFER_REASONER: contextvars.ContextVar[bool] = contextvars.ContextVar("engine_batch_defer_reasoner", default=False)


@contextlib.contextmanager
def _deferred_reasoner(enabled: bool) -> Iterator[None]:
    tok = _DEFER_REASONER.set(enabled)
    try:
        yield
    finally:
        _DEFER_REASONER.reset(tok)


def _run_step(root: str, db_path: str, step: Dict[str, Any]) -> Any:
    from .edits import (add_event_evidence, add_event_participant, add_name_variant, correct_person_event,
                        merge_events, remove_event_evidence, remove_event_participant, remove_name_variant,
                        remove_relationship,
                        retarget_relationship, set_boxes, set_participant_age,
                        set_participant_role, set_person_living, set_person_name, set_person_note, set_person_sex,
                        unlink_person_record, upsert_registry)
    from .research import write_event
    from .writer import append_search_log, apply_record_bundle

    defer_reasoner = _DEFER_REASONER.get()
    op = step["op"]
    if op == "record apply":
        return apply_record_bundle(root, step["bundle"], db_path=db_path, allow_homonym=bool(step.get("allow_homonym")))
    if op == "record media":
        from ..adapters.common.crop import save_record_media
        if not _record_exists(root, step["record_id"]):
            raise ValueError("Unknown record: " + step["record_id"] + " (apply its bundle in an earlier step)")
        return save_record_media(root, step["src"], step["record_id"], crop=step.get("crop"),
                                 contrast=bool(step.get("contrast")))
    if op == "record boxes":
        data = step.get("entry") or {}
        return set_boxes(root, step["record_id"], step.get("boxes", data.get("boxes")),
                         step.get("note", data.get("note", "")), db_path=db_path)
    if op == "person name-variant":
        edit = remove_name_variant if step.get("remove") else add_name_variant
        return edit(root, step["person_id"], step["name"], record_id=step.get("record_id"), db_path=db_path)
    if op == "person set-name":
        return set_person_name(
            root,
            step["person_id"],
            given_name=step.get("given_name"),
            surname=step.get("surname"),
            full_name=step.get("full_name"),
            maiden_surname=step.get("maiden_surname"),
            keep_variant=step.get("keep_variant"),
            slug=step.get("slug"),
            refresh_slug=bool(step.get("refresh_slug")),
            db_path=db_path,
        )
    if op == "person note":
        return set_person_note(root, step["person_id"], step["text"], append=bool(step.get("append")), db_path=db_path)
    if op == "person sex":
        return set_person_sex(root, step["person_id"], step["sex"], db_path=db_path)
    if op == "person living":
        return set_person_living(root, step["person_id"], step["living"], db_path=db_path)
    if op == "person unlink-record":
        return unlink_person_record(root, step["person_id"], step["record_id"], db_path=db_path)
    if op == "person correct-event":
        return correct_person_event(root, step["person_id"], step["event_id"], step["changes"], db_path=db_path,
                                    allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person add-evidence":
        return add_event_evidence(root, step["person_id"], step["event_id"], step["entry"], db_path=db_path,
                                  allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person add-participant":
        return add_event_participant(root, step["event_id"], step["entry"], db_path=db_path,
                                     allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person set-age":
        return set_participant_age(root, step["event_id"], step["person_id"], step["age_text"], role=step.get("role"),
                                   db_path=db_path, allow_soft=bool(step.get("allow_soft")),
                                   defer_reasoner=defer_reasoner)
    if op == "person set-role":
        return set_participant_role(root, step["event_id"], step["person_id"], step["role"],
                                    from_role=step.get("from_role"), reason=step.get("reason"), db_path=db_path,
                                    allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person remove-participant":
        return remove_event_participant(root, step["event_id"], step["person_id"], step["reason"],
                                        role=step.get("role"), db_path=db_path,
                                        allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person merge-events":
        return merge_events(root, step["keep_event_id"], step["drop_event_id"], step["reason"], db_path=db_path,
                            allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "relationship retarget":
        return retarget_relationship(root, step["rel_id"], from_person=step.get("from_person_id"),
                                     to_person=step.get("to_person_id"), reason=step["reason"],
                                     evidence=step.get("evidence"), db_path=db_path,
                                     allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "relationship remove":
        return remove_relationship(root, step["rel_id"], step["reason"], db_path=db_path,
                                   allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "person remove-evidence":
        return remove_event_evidence(root, step["person_id"], step["event_id"], step["record_id"], db_path=db_path,
                                     allow_soft=bool(step.get("allow_soft")), defer_reasoner=defer_reasoner)
    if op == "log add":
        entry = log_entry_with_persons(step["entry"], step.get("persons") or [], step.get("outcome"),
                                       step.get("same_attempt"))
        return append_search_log(root, entry, db_path=db_path)
    if op == "research event":
        return write_event(root, step["entry"], db_path=db_path)
    if op == "registry upsert":
        return upsert_registry(root, step["kind"], step["id"], step["entry"], db_path=db_path)
    raise ValueError("unknown op " + op)


def _error_text(exc: BaseException) -> str:
    errors = getattr(exc, "errors", None)
    if errors:
        return "; ".join(f"{e.get('code', '')}: {e.get('message', e)}" if isinstance(e, dict) else str(e) for e in errors)
    if isinstance(exc, SystemExit):
        return type(exc).__name__ if exc.code is None else str(exc.code)
    return str(exc) or type(exc).__name__


_DEFERRED_OPS = frozenset({
    "person correct-event",
    "person add-evidence",
    "person add-participant",
    "person set-age",
    "person set-role",
    "person remove-participant",
    "person merge-events",
    "person remove-evidence",
    "relationship retarget",
    "relationship remove",
})


def _reasoner_snapshot(root: str, db_path: str) -> Dict[str, Any]:
    from .db import connect_db, sync_db
    from .reasoner import run_reasoner

    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        return run_reasoner(con, write_results=False)
    finally:
        con.close()


def _check_batch_reasoner(before: Dict[str, Any], after: Dict[str, Any], allow_soft: bool) -> Optional[str]:
    base = {(f["rule_id"], tuple(f["entity_ids"])) for f in before["hard"] + before["soft"]}
    new_hard = [f for f in after["hard"] if (f["rule_id"], tuple(f["entity_ids"])) not in base]
    if new_hard:
        return "New hard violations: " + "; ".join(f["message"] for f in new_hard)
    if not allow_soft:
        new_soft = [f for f in after["soft"] if (f["rule_id"], tuple(f["entity_ids"])) not in base]
        if new_soft:
            return (
                "New soft violations: "
                + "; ".join(f["message"] for f in new_soft)
                + " (pass --allow-soft or add a confirmed exception in data/exceptions.json)"
            )
    return None


def _run_all(root: str, db_path: str, steps: List[Dict[str, Any]], done: str,
             on_result: Callable[[int, Dict[str, Any]], None], defer_reasoner: bool = False) -> bool:
    with _deferred_reasoner(defer_reasoner):
        for n, step in enumerate(steps):
            try:
                result = _run_step(root, db_path, step)
            except (Exception, SystemExit) as exc:  # noqa: BLE001 – every failure must end in a per-step report
                on_result(n, {"status": "failed", "error": _error_text(exc)})
                return False
            outcome = {"status": done, "result": result}
            if isinstance(result, dict) and result.get("sync_error"):
                outcome["warning"] = "written, but the SQLite sync failed: " + str(result["sync_error"])
            on_result(n, outcome)
    return True


def _scratch_copy(root: str, db_path: str, scratch: str) -> str:
    if os.path.isfile(os.path.join(root, "project.json")):
        shutil.copy2(os.path.join(root, "project.json"), os.path.join(scratch, "project.json"))
    if os.path.isdir(os.path.join(root, "data")):
        shutil.copytree(os.path.join(root, "data"), os.path.join(scratch, "data"))
    os.makedirs(os.path.join(scratch, "work"), exist_ok=True)
    scratch_db = os.path.join(scratch, "work", "engine.sqlite")
    for suffix in ("", "-wal", "-shm"):   # WAL mode: the main file alone can be stale
        if os.path.isfile(db_path + suffix):
            shutil.copy2(db_path + suffix, scratch_db + suffix)
    return scratch_db


def run_manifest(
    root: str,
    manifest: Any,
    db_path: Optional[str] = None,
    dry_run: bool = False,
    allow_soft: bool = False,
) -> Dict[str, Any]:
    """Rehearse every step on a scratch copy; if all pass and not `dry_run`, run them on the workspace."""
    from .write_checks import refresh_reasoner

    root = os.path.abspath(root)
    db_path = db_path or default_db_path(root)
    steps = check_manifest(root, manifest)
    report = [{"step": n, "op": s["op"], "status": "not run"} for n, s in enumerate(steps, 1)]
    has_deferred = any(s["op"] in _DEFERRED_OPS for s in steps)
    batch_allow_soft = allow_soft or any(bool(s.get("allow_soft")) for s in steps if s["op"] in _DEFERRED_OPS)

    def record(n: int, outcome: Dict[str, Any]) -> None:
        report[n].update(outcome)

    with tempfile.TemporaryDirectory(prefix="engine-batch-") as scratch:
        scratch_db = _scratch_copy(root, db_path, scratch)
        before_reasoner = _reasoner_snapshot(scratch, scratch_db) if has_deferred else None
        rehearsed = _run_all(scratch, scratch_db, steps, "rehearsed", record, defer_reasoner=has_deferred)
        if rehearsed and has_deferred and before_reasoner is not None:
            after_reasoner = _reasoner_snapshot(scratch, scratch_db)
            err = _check_batch_reasoner(before_reasoner, after_reasoner, allow_soft=batch_allow_soft)
            if err:
                last_deferred = max(i for i, s in enumerate(steps) if s["op"] in _DEFERRED_OPS)
                record(last_deferred, {"status": "failed", "error": err})
                rehearsed = False
    if not rehearsed:
        failed = next(r for r in report if r["status"] == "failed")
        return {"ok": False, "dry_run": dry_run, "steps": report,
                "message": f"Step {failed['step']} ({failed['op']}) failed in the rehearsal. Nothing was written."}
    if dry_run:
        return {"ok": True, "dry_run": True, "steps": report,
                "message": f"All {len(steps)} steps passed the rehearsal. Nothing was written (--dry-run)."}
    for r in report:
        r.update(status="not run")
        r.pop("result", None)
        r.pop("warning", None)
    applied = _run_all(root, db_path, steps, "applied", record, defer_reasoner=has_deferred)
    if applied and has_deferred:
        refresh_reasoner(root, db_path=db_path)
    if not applied:
        failed = next(r for r in report if r["status"] == "failed")
        written = failed["step"] - 1
        return {"ok": False, "dry_run": False, "steps": report,
                "message": f"Step {failed['step']} ({failed['op']}) failed on the workspace after passing the rehearsal "
                           f"(the workspace changed in between?). "
                           + ("Step 1 was" if written == 1 else f"Steps 1-{written} were")
                           + " written; fix and rerun the rest."
                           if written else f"Step 1 ({failed['op']}) failed on the workspace. Nothing was written."}
    return {"ok": True, "dry_run": False, "steps": report, "message": f"All {len(steps)} steps applied."}
