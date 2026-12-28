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

See `batch --help` for operations and keys. Paths are relative to the workspace root.
Object arguments take a path or an inline object.

Another process can still write between the rehearsal and the real run; if a step then fails, the report says which
steps were already written.
"""
from __future__ import annotations

import contextlib
import contextvars
import glob
import os
import shutil
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .db import default_db_path, deferred_post_sync, without_stored_findings
from .scratch import BATCH_PREFIX, scratch_dir, sweep_stale
from .storage import read_json
from .write_checks import deferred_check_changes
from . import cases, edits, marks, research, surnames
from .merge import rename_person


class ManifestError(ValueError):
    """The manifest is malformed; nothing ran."""


# op: (required keys, optional keys)
OPS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "record apply": (("bundle",), ("allow_homonym", "relocate_events")),
    "record media": (("src", "record_id"), ("crop", "contrast")),
    "record boxes": (("record_id",), ("boxes", "note", "entry", "clear", "reason")),
    "mark add": (("kind", "id"), ("box", "text", "person_id", "note", "uncertain", "entry", "after")),
    "mark edit": (("kind", "id", "mark_id"), ("box", "text", "person_id", "note", "uncertain", "after")),
    "mark remove": (("kind", "id", "mark_id"), ("reason",)),
    "person name-variant": (("person_id", "name"), ("record_id", "remove")),
    "person set-name": (("person_id",), ("given_name", "surname", "full_name", "maiden_surname", "keep_variant", "slug", "refresh_slug")),
    "person note": (("person_id", "text"), ("append",)),
    "person side-note": (("person_id", "old", "new", "reason"), ("card",)),
    "person sex": (("person_id", "sex"), ()),
    "person living": (("person_id", "living"), ()),
    "person privacy": (("person_id", "privacy"), ("reason",)),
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
    "registry upsert": (("kind", "id", "entry"), ("unset",)),
    "record update": (("record_id", "patch"), ()),
    "record remove": (("record_id", "keep_media"), ("cascade", "reason")),
    "record verify": (("record_id",), ("clear",)),
    "record reading": (("record_id",), ("confidence", "review", "note", "read_by", "clear")),
    "record cause": (("record_id",), ("status", "original", "translation", "confidence", "note", "clear")),
    "person fs-id": (("assignments",), ()),
    "person link-record": (("person_id", "record_id"), ()),
    "person unnamed-parent": (("person_id", "role"), ("record_id", "note", "public", "clear")),
    "person accept-conflict": (("person_id", "kind"), ("reason", "remove")),
    "person set-recorded": (("event_id", "person_id", "recorded"), ()),
    "person set-occupation": (("event_id", "person_id", "occupation"), ("role",)),
    "person merge": (("keep_id", "drop_id"), ("reason", "allow_soft")),
    "person rename-id": (("old_id", "new_id"), ("reason",)),
    "person remove": (("person_id", "reason"), ("allow_soft",)),
    "event update": (("event_id", "entry"), ("allow_soft",)),
    "event remove": (("event_id", "reason"), ("allow_soft",)),
    "event supersede": (("event_id", "reason"), ("allow_soft",)),
    "relationship add": (("entry",), ("allow_soft",)),
    "relationship update": (("rel_id", "entry", "reason"), ("allow_soft",)),
    "relationship add-evidence": (("rel_id", "entry"), ("reason", "allow_soft")),
    "relationship remove-evidence": (("rel_id", "record_id", "reason"), ("allow_soft",)),
    "exception update": (("exception_id", "patch"), ()),
    "exception remove": (("exception_id", "reason"), ("allow_soft",)),
    "log fix": (("log_id", "patch", "reason"), ()),
    "log cancel": (("log_id", "reason"), ()),
    "registry remove": (("kind", "id"), ("reason",)),
    "registry merge": (("kind", "keep_id", "drop_id"), ("reason", "allow_soft")),
    "organization add": (("id", "entry"), ()),
    "organization edit": (("id", "entry"), ("unset",)),
    "organization merge": (("keep_id", "drop_id"), ("reason",)),
    "organization remove": (("id",), ("force", "reason")),
    "research add": (("entry",), ()),
    "research fix": (("event_id", "entry"), ()),
    "research item update": (("id", "entry"), ()),
    "research item remove": (("id",), ()),
    "research item archive": (("id",), ()),
    "research item reopen": (("id",), ()),
    "research source set": (("id", "entry"), ()),
    "research source remove": (("id",), ()),
    "research request set": (("id", "entry"), ()),
    "research request remove": (("id",), ()),
    "case new": (("case_id", "subject"), ("notes",)),
    "case update": (("case_id", "patch"), ()),
    "case archive": (("case_id",), ()),
    "case reopen": (("case_id",), ()),
    "case remove": (("case_id",), ()),
    "case candidate": (("case_id", "candidate_id"), ("label", "status", "reason")),
    "case remove-candidate": (("case_id", "candidate_id"), ()),
    "case record": (("case_id", "target", "record_id"), ("summary", "houses", "people")),
    "case update-record": (("case_id", "target", "record_id", "patch"), ("occurrence",)),
    "case detach": (("case_id", "target", "record_id"), ("occurrence",)),
    "case task": (("case_id", "candidate_id", "layer", "description"), ()),
    "case update-task": (("case_id", "task_id", "patch"), ()),
    "case done": (("case_id", "task_id"), ("outcome",)),
    "case reopen-task": (("case_id", "task_id"), ()),
    "case remove-task": (("case_id", "task_id"), ()),
    "surname names": (("line",), ("names", "clear")),
    "surname origin": (("line",), ("text", "sources", "clear", "meaning", "category", "status")),
    "surname import kotik": (("lines",), ("book",)),
    "surname clear-book": (("line",), ()),
    "surname import fr-insee": (("dep", "nat"), ("lines",)),
    "surname import cz-mvcr": (("obec", "dnar"), ("lines",)),
    "surname clear-stats": (("line",), ()),
    "surname remove": (("line",), ()),
    "invites rename": (("id", "name"), ()),
    "invites revoke": (("id",), ()),
}
OPS["event merge"] = OPS["person merge-events"]
EXCLUSIONS = {
    **{"desk " + action: "The private session queue and its history live outside canonical data."
       for action in ("assess", "withdraw", "claim", "release", "result", "correct")},
    "merge undo": "The rehearsal leaves out the merge records. Run the undo with --dry-run instead.",
    "invites add": "Issues a one-time key that must not enter a batch report.",
    "invites renew": "Replaces a one-time key that cannot be replayed.",
}
BOOL_KEYS = {"allow_homonym", "relocate_events", "contrast", "remove", "append", "allow_soft",
             "cascade", "keep_media", "clear", "public", "refresh_slug", "force", "uncertain"}
PATH_KEYS = ("src", "dep", "nat", "obec", "dnar")
OBJECT_KEYS = ("bundle", "entry", "changes", "patch", "recorded", "assignments")


def manifest_help():
    lines = ["Operations and keys (optional keys in brackets):"]
    for op, (required, optional) in sorted(OPS.items()):
        keys = " ".join(required) + "".join(f" [{key}]" for key in optional)
        lines.append(f"  {op}: {keys}")
    lines.append("Surname names, sources and lines are lists of strings. Omit lines to import all lineages.")
    lines.append("Record removal requires keep_media=true. Media deletion needs Git and runs separately.")
    lines.extend(f"  {op} excluded: {reason}" for op, reason in EXCLUSIONS.items())
    return "\n".join(lines)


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
        for key in BOOL_KEYS.intersection(step):
            if type(step[key]) is not bool:
                problems.append(f"step {n} ({op}): {key} must be a boolean")
        for key, value in step.items():
            if (key.endswith("_id") or key == "id") and key in required:
                if not isinstance(value, str) or not value.strip():
                    problems.append(f"step {n} ({op}): expected a nonempty {key}")
            elif key in ("layer", "occurrence") and type(value) is not int:
                problems.append(f"step {n} ({op}): {key} must be an integer")
            elif key == "keep_variant" and value is not None and type(value) is not bool:
                problems.append(f"step {n} ({op}): keep_variant must be a boolean or null")
            elif op.startswith("surname ") and key == "line" and (not isinstance(value, str) or not value.strip()):
                problems.append(f"step {n} ({op}): expected a nonempty line")
            elif op.startswith("surname ") and key in ("names", "sources", "lines"):
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    problems.append(f"step {n} ({op}): {key} must be a list of strings")
                elif key == "lines" and not value:
                    problems.append(f"step {n} ({op}): lines must be a nonempty list of strings")
            elif op.startswith("surname ") and key != "clear" and not isinstance(value, str):
                problems.append(f"step {n} ({op}): {key} must be text")
            elif op.startswith("case ") and key not in ("layer", "occurrence", "people", "houses", "patch"):
                if not isinstance(value, str):
                    problems.append(f"step {n} ({op}): {key} must be text")
        if op == "record remove" and step.get("keep_media") is not True:
            problems.append(f"step {n} ({op}): keep_media must be true; deleting scans needs Git")
        if op == "record boxes":
            if step.get("clear"):
                if {"entry", "boxes", "note"}.intersection(step):
                    problems.append(f"step {n} ({op}): give boxes or clear")
            elif ("boxes" not in step and "entry" not in step) or "reason" in step:
                problems.append(f"step {n} ({op}): give boxes or entry, or clear with an optional reason")
        if "unset" in step and (not isinstance(step["unset"], list) or not all(isinstance(k, str) for k in step["unset"])):
            problems.append(f"step {n} ({op}): unset must be a list of dotted field names")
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
            if key in out and not isinstance(out[key], dict):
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


_WRITERS = {
    "surname names": surnames.set_names,
    "surname origin": surnames.set_origin,
    "surname import kotik": surnames.import_book,
    "surname clear-book": surnames.clear_book,
    "surname clear-stats": surnames.clear_stats,
    "surname remove": surnames.remove_entry,
    "record update": edits.update_record,
    "record remove": edits.remove_record,
    "record verify": edits.set_verified,
    "record reading": edits.set_reading_status,
    "record cause": edits.set_cause_of_death,
    "person note": edits.set_person_note,
    "person side-note": edits.edit_side_note,
    "person set-name": edits.set_person_name,
    "person sex": edits.set_person_sex,
    "person living": edits.set_person_living,
    "person privacy": edits.set_person_privacy,
    "person unlink-record": edits.unlink_person_record,
    "person link-record": edits.link_person_record,
    "person unnamed-parent": edits.set_unnamed_parent,
    "person accept-conflict": edits.accept_conflict,
    "person set-recorded": edits.set_participant_recorded,
    "person set-occupation": edits.set_participant_occupation,
    "person rename-id": rename_person,
    "exception update": edits.edit_exception,
}


def _case_step(root, action, fields):
    if action in ("update", "archive", "reopen", "remove"):
        return cases.change_case(root, action=action, **fields)
    if action in ("update-record", "detach"):
        return cases.change_record(root, action=action, **fields)
    if action in ("update-task", "reopen-task", "remove-task"):
        return cases.change_task(root, action=action, **fields)
    writer = {"new": cases.create_case, "candidate": cases.add_candidate, "remove-candidate": cases.remove_candidate,
              "record": cases.add_record, "task": cases.add_task, "done": cases.complete_task}[action]
    return writer(root, **fields)


def _run_step(root: str, db_path: str, step: Dict[str, Any]) -> Any:
    from .edits import (add_event_evidence, add_event_participant, add_name_variant, correct_person_event,
                        merge_events, remove_event_evidence, remove_event_participant, remove_name_variant,
                        remove_relationship,
                        retarget_relationship, set_boxes, set_participant_age,
                        set_participant_role, upsert_registry)
    from .research import write_event
    from .writer import append_search_log, apply_record_bundle, change_search_log

    defer_reasoner = _DEFER_REASONER.get()
    op = step["op"]
    if op == "record apply":
        return apply_record_bundle(root, step["bundle"], db_path=db_path, allow_homonym=bool(step.get("allow_homonym")),
                                   relocate_events=step.get("relocate_events", False))
    if op == "record media":
        from ..adapters.common.crop import save_record_media
        if not _record_exists(root, step["record_id"]):
            raise ValueError("Unknown record: " + step["record_id"] + " (apply its bundle in an earlier step)")
        saved = save_record_media(root, step["src"], step["record_id"], crop=step.get("crop"),
                                  contrast=bool(step.get("contrast")))
        warnings = marks.scan_warnings(root, step["record_id"])
        return dict(saved, warnings=warnings) if warnings else saved
    if op.startswith("mark "):
        fields = {k: step[k] for k in marks.FIELDS if k in step}
        if op == "mark add":
            if "entry" in step and fields:
                raise ValueError("Give one mark, or entry with a list of marks")
            entries = step["entry"].get("marks") if "entry" in step else [fields]
            return marks.add_marks(root, step["kind"], step["id"], entries, after=step.get("after"), db_path=db_path)
        if op == "mark edit":
            return marks.edit_mark(root, step["kind"], step["id"], step["mark_id"], fields, after=step.get("after"),
                                   db_path=db_path)
        return marks.remove_mark(root, step["kind"], step["id"], step["mark_id"], reason=step.get("reason"), db_path=db_path)
    if op == "record boxes":
        if step.get("clear"):
            return edits.clear_boxes(root, step["record_id"], reason=step.get("reason"), db_path=db_path)
        data = step.get("entry") or {}
        return set_boxes(root, step["record_id"], step.get("boxes", data.get("boxes")),
                         step.get("note", data.get("note", "")), db_path=db_path)
    if op == "person name-variant":
        edit = remove_name_variant if step.get("remove") else add_name_variant
        return edit(root, step["person_id"], step["name"], record_id=step.get("record_id"), db_path=db_path)
    if op == "person fs-id":
        return edits.set_fs_ids(root, step["assignments"].items(), db_path=db_path)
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
    if op in ("person merge-events", "event merge"):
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
        return upsert_registry(root, step["kind"], step["id"], step["entry"], db_path=db_path,
                               unset=step.get("unset", ()))
    fields = dict(step)
    del fields["op"]
    group, action = op.split(" ", 1)
    if group == "case":
        return _case_step(root, action, fields)
    if group == "invites":
        from . import invites
        from .storage import workspace_lock
        with workspace_lock(root):
            if action == "rename":
                invites.rename(root, step["id"], step["name"])
            else:
                invites.revoke(root, step["id"])
        return {"id": step["id"]}

    fields["db_path"] = db_path
    if op == "surname names":
        fields.setdefault("names", ())
    if op == "surname import fr-insee":
        from ..adapters.fr.insee_noms import provider
        return surnames.import_stats(root, provider(fields.pop("dep"), fields.pop("nat")), **fields)
    if op == "surname import cz-mvcr":
        from ..adapters.cz.mvcr_names import provider
        return surnames.import_stats(root, provider(fields.pop("obec"), fields.pop("dnar")), **fields)
    if op in _WRITERS:
        return _WRITERS[op](root, **fields)
    if op == "person merge":
        from .merge import merge_person
        return merge_person(root, fields.pop("keep_id"), fields.pop("drop_id"), **fields)
    if op == "exception remove":
        return edits.edit_exception(root, remove=True, **fields)
    if op in ("person remove", "event remove", "event supersede"):
        return edits.edit_graph_entry(root, group, fields.pop(group + "_id"), action, **fields)
    if op == "event update":
        return edits.update_event(root, fields.pop("event_id"), fields.pop("entry"),
                                  defer_reasoner=defer_reasoner, **fields)
    if op in ("relationship add", "relationship update", "relationship add-evidence", "relationship remove-evidence"):
        entry = {"record_id": step["record_id"]} if action == "remove-evidence" else step["entry"]
        return edits.edit_relationship(root, action, step.get("rel_id"), entry, step.get("reason"),
                                       db_path=db_path, allow_soft=step.get("allow_soft", False),
                                       defer_reasoner=defer_reasoner)
    if op in ("log fix", "log cancel"):
        return change_search_log(root, step["log_id"], step.get("patch"), reason=step["reason"], db_path=db_path)
    if op == "registry remove":
        return edits.remove_registry(root, fields.pop("kind"), fields.pop("id"), **fields)
    if op == "registry merge":
        from .place_merge import merge_address, merge_place
        merge = {"addresses": merge_address, "places": merge_place}.get(fields.pop("kind"))
        if not merge:
            raise ValueError("Merge only places or addresses")
        return merge(root, fields.pop("keep_id"), fields.pop("drop_id"), **fields)
    if group == "organization":
        from . import organizations
        if action == "add":
            return organizations.add_organization(root, step["id"], step["entry"], db_path=db_path)
        if action == "edit":
            return organizations.edit_organization(root, step["id"], step["entry"], unset=step.get("unset", ()), db_path=db_path)
        if action == "merge":
            return organizations.merge_organizations(root, step["keep_id"], step["drop_id"], reason=step.get("reason"), db_path=db_path)
        if action == "remove":
            return organizations.remove_organization(root, step["id"], force=bool(step.get("force")), reason=step.get("reason"), db_path=db_path)
    if op == "research add":
        return research.add_item(root, step["entry"], db_path=db_path)
    if op == "research fix":
        return write_event(root, step["entry"], target=step["event_id"], db_path=db_path)
    if op == "research request set":
        return research.set_request(root, step["id"], step["entry"], db_path=db_path)
    if op == "research request remove":
        return research.remove_request(root, step["id"], db_path=db_path)
    if op in ("research item archive", "research item reopen"):
        return research.change_item_status(root, step["id"], action.split()[1], db_path=db_path)
    if group == "research":
        entity, operation = action.split()
        return research.edit_research(root, entity, step["id"], step.get("entry"),
                                      remove=operation == "remove", db_path=db_path)
    raise ValueError("unknown op " + op)


def _error_text(exc: BaseException) -> str:
    errors = getattr(exc, "errors", None)
    if errors:
        return "; ".join(f"{e.get('code', '')}: {e.get('message', e)}" if isinstance(e, dict) else str(e) for e in errors)
    if isinstance(exc, SystemExit):
        return type(exc).__name__ if exc.code is None else str(exc.code)
    return str(exc) or type(exc).__name__


_DEFERRED_OPS = frozenset({
    "event update",
    "event merge",
    "relationship add",
    "relationship update",
    "relationship add-evidence",
    "relationship remove-evidence",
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

# Operations that neither read nor write SQLite.
_PURE_FILE_OPS = frozenset({
    "record media",
    "invites rename",
    "invites revoke",
}) | frozenset(op for op in OPS if op.startswith("case "))

# Operations that only read/write canonical JSON/JSONL and sync SQLite after writing;
# consecutive runs of these (optionally interspersed with _PURE_FILE_OPS) sync once at the run boundary.
_HARD_ONLY_CHECK_OPS = frozenset({
    "registry upsert",
    "person living",
    "person privacy",
    "surname names",
    "surname origin",
    "surname import kotik",
    "surname clear-book",
    "surname import fr-insee",
    "surname import cz-mvcr",
    "surname clear-stats",
    "surname remove",
})
_SOFT_STRICT_CHECK_OPS = _DEFERRED_OPS | frozenset({
    "record update",
    "person set-occupation",
})
_REFRESH_OPS = _SOFT_STRICT_CHECK_OPS | frozenset({"registry remove", "person set-recorded", "organization merge",
                                                   "organization remove"})
# Steps that join only with each other. A check after each of them finds nothing that the end of the run would miss: no
# hard rule reads the marks on a record or what an organization says about itself. `_joins_free` keeps the exceptions.
_FREE_NEW_OPS = frozenset({
    "record reading",
    "organization add",
    "organization edit",
    "organization merge",
    "organization remove",
})
_FREE_OPS = _FREE_NEW_OPS | frozenset({"record boxes", "record cause", "record verify"})
# Free steps that leave alone what `record reading` reads from the database: the events, for its warnings.
_EVENT_NEUTRAL_OPS = _FREE_OPS - {"organization merge", "organization remove"}
_DEFER_SYNC_OPS = _SOFT_STRICT_CHECK_OPS | _HARD_ONLY_CHECK_OPS | frozenset({
    "registry remove",
    "record boxes",
    "mark add",
    "mark edit",
    "mark remove",
    "record verify",
    "record cause",
    "person name-variant",
    "person fs-id",
    "person link-record",
    "person unlink-record",
    "person note",
    "person side-note",
    "person set-name",
    "person sex",
    "person living",
    "person privacy",
    "person unnamed-parent",
    "person set-recorded",
    "research add",
    "research event",
    "research fix",
    "research item update",
    "research item remove",
    "research item archive",
    "research item reopen",
    "research source set",
    "research source remove",
    "research request set",
    "research request remove",
})


def _joins_free(root: str, step: Dict[str, Any], named: Dict[str, set]) -> bool:
    """Whether this one of the `_FREE_NEW_OPS` can wait for the sync at the end of the run."""
    if step["op"] == "record reading":
        # The step takes any value, and the database refuses what is no text.
        return all(step.get(key) is None or isinstance(step[key], str)
                   for key in ("confidence", "review", "note", "read_by"))
    if step["op"] == "organization add":
        # A hard rule asks whether the organization of an event exists, so an ID that events already name is checked.
        if "ids" not in named:
            try:
                named["ids"] = {event.get("organization_id")
                                for path in glob.glob(os.path.join(root, "data", "events", "*", "*.json"))
                                for event in (read_json(path, {}) or {}).values()}
            except Exception:  # noqa: BLE001 – the step alone meets the same damaged file and reports it
                return False
        return step["id"] not in named["ids"]
    return True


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
             on_result: Callable[[int, Dict[str, Any]], None], defer_reasoner: bool = False,
             rehearsal: bool = False, allow_soft: bool = False, batch_allow_soft: bool = False,
             join_free: bool = True) -> bool:
    """Run the steps in order. With `join_free` off, the `_FREE_NEW_OPS` sync and check one by one."""
    from .db import sync_db

    deferred_ops = _DEFER_SYNC_OPS | _FREE_NEW_OPS if join_free else _DEFER_SYNC_OPS
    if join_free and any(step["op"] == "record reading" for step in steps):
        try:
            sync_db(root, db_path=db_path)   # its warnings read the events from the database
        except Exception:  # noqa: BLE001 – each step then syncs itself and reports the error
            deferred_ops = _DEFER_SYNC_OPS
    pending: set = set()
    named: Dict[str, set] = {}   # the organizations that events name, until a step may change the events
    stale = False   # a sync failed, so the database is behind the files
    dirty = False
    dirty_refresh = False
    dirty_last_idx = -1
    run_needs_check = False
    run_strict_soft = False
    before_run_reasoner: Optional[Dict[str, Any]] = None

    def flush(*, on_failure: bool = False) -> bool:
        nonlocal dirty, dirty_refresh, dirty_last_idx, run_needs_check, run_strict_soft, before_run_reasoner, stale
        if not dirty:
            return True
        last_idx = dirty_last_idx
        refresh = dirty_refresh
        needs_check = run_needs_check
        strict_soft = run_strict_soft
        before_snap = before_run_reasoner
        dirty = False
        dirty_refresh = False
        dirty_last_idx = -1
        run_needs_check = False
        run_strict_soft = False
        before_run_reasoner = None
        pending.clear()
        if rehearsal:
            if on_failure:
                return True
            try:
                if needs_check and not defer_reasoner and before_snap is not None:
                    after_snap = _reasoner_snapshot(root, db_path)
                    err = _check_batch_reasoner(before_snap, after_snap, allow_soft=not strict_soft)
                    if err:
                        on_result(last_idx, {"status": "failed", "error": err})
                        return False
                else:
                    sync_db(root, db_path=db_path)
            except (Exception, SystemExit) as exc:  # noqa: BLE001
                on_result(last_idx, {"status": "failed", "error": _error_text(exc)})
                return False
            return True
        try:
            sync_db(root, db_path=db_path, refresh=refresh)
            stale = False
        except Exception as exc:  # noqa: BLE001 – canonical files are already written
            stale = True
            on_result(last_idx, {"warning": "written, but the SQLite sync failed: " + str(exc)})
        return True

    with _deferred_reasoner(defer_reasoner):
        for n, step in enumerate(steps):
            op = step["op"]
            if op in _PURE_FILE_OPS:
                try:
                    result = _run_step(root, db_path, step)
                except (Exception, SystemExit) as exc:  # noqa: BLE001
                    on_result(n, {"status": "failed", "error": _error_text(exc)})
                    flush(on_failure=True)
                    return False
                outcome: Dict[str, Any] = {"status": done, "result": result}
                if isinstance(result, dict) and result.get("sync_error"):
                    outcome["warning"] = "written, but the SQLite sync failed: " + str(result["sync_error"])
                on_result(n, outcome)
                continue

            joins = op in deferred_ops and (op not in _FREE_NEW_OPS or _joins_free(root, step, named))
            if op not in _EVENT_NEUTRAL_OPS:
                named.clear()
            if joins and ((op in _FREE_NEW_OPS and pending - _FREE_OPS)
                          or (op not in _FREE_OPS and pending & _FREE_NEW_OPS)
                          or (op == "record reading" and pending - _EVENT_NEUTRAL_OPS)):
                if not flush():
                    return False
            if not joins or (op == "record reading" and stale):
                if not flush():
                    return False
                try:
                    result = _run_step(root, db_path, step)
                except (Exception, SystemExit) as exc:  # noqa: BLE001
                    on_result(n, {"status": "failed", "error": _error_text(exc)})
                    return False
                outcome = {"status": done, "result": result}
                if isinstance(result, dict) and result.get("sync"):
                    stale = False
                if isinstance(result, dict) and result.get("sync_error"):
                    stale = True
                    outcome["warning"] = "written, but the SQLite sync failed: " + str(result["sync_error"])
                on_result(n, outcome)
                continue

            step_strict_soft = op in _SOFT_STRICT_CHECK_OPS and not (allow_soft or bool(step.get("allow_soft")))
            step_checked = op in _HARD_ONLY_CHECK_OPS or op in _SOFT_STRICT_CHECK_OPS
            # Keep checked runs separated from unchecked steps and from different soft-violation strictness
            # so allowed soft findings never leak across boundaries and failures point to the checked step.
            if rehearsal and not defer_reasoner and run_needs_check and (
                not step_checked or run_strict_soft != step_strict_soft
            ):
                if not flush():
                    return False
            # Ops in _SOFT_STRICT_CHECK_OPS - _DEFERRED_OPS (record update, person set-occupation) do not
            # accept allow_soft; when a _DEFERRED_OPS step sets allow_soft=True, keep their own strict check.
            bypass_guard = (
                rehearsal and defer_reasoner and batch_allow_soft and not allow_soft
                and op in (_SOFT_STRICT_CHECK_OPS - _DEFERRED_OPS)
            )
            if bypass_guard and not flush():
                return False
            if rehearsal and not defer_reasoner and step_checked and not run_needs_check:
                try:
                    before_run_reasoner = _reasoner_snapshot(root, db_path)
                except (Exception, SystemExit) as exc:  # noqa: BLE001
                    on_result(n, {"status": "failed", "error": _error_text(exc)})
                    return False

            try:
                with deferred_post_sync(True), deferred_check_changes(not bypass_guard):
                    result = _run_step(root, db_path, step)
            except (Exception, SystemExit) as exc:  # noqa: BLE001
                on_result(n, {"status": "failed", "error": _error_text(exc)})
                flush(on_failure=True)
                return False
            dirty = True
            dirty_last_idx = n
            pending.add(op)
            if op in _REFRESH_OPS:
                dirty_refresh = True
            if step_checked:
                run_needs_check = True
                if step_strict_soft:
                    run_strict_soft = True
            outcome = {"status": done, "result": result}
            if isinstance(result, dict) and result.get("sync_error"):
                outcome["warning"] = "written, but the SQLite sync failed: " + str(result["sync_error"])
            on_result(n, outcome)

    return flush()


def _scratch_copy(root: str, db_path: str, scratch: str) -> str:
    if os.path.isfile(os.path.join(root, "project.json")):
        shutil.copy2(os.path.join(root, "project.json"), os.path.join(scratch, "project.json"))
    if os.path.isdir(os.path.join(root, "data")):
        # No step reads the undo records of earlier merges, and they can outweigh the data.
        shutil.copytree(os.path.join(root, "data"), os.path.join(scratch, "data"),
                        ignore=lambda folder, _names: {"merges"} if folder == os.path.join(root, "data") else set())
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
    root = os.path.abspath(root)
    db_path = db_path or default_db_path(root)
    steps = check_manifest(root, manifest)
    report = [{"step": n, "op": s["op"], "status": "not run"} for n, s in enumerate(steps, 1)]
    has_deferred = any(s["op"] in _DEFERRED_OPS for s in steps)
    batch_allow_soft = allow_soft or any(bool(s.get("allow_soft")) for s in steps if s["op"] in _DEFERRED_OPS)

    def record(n: int, outcome: Dict[str, Any]) -> None:
        report[n].update(outcome)

    def rehearse(join_free: bool) -> bool:
        for r in report:
            r.update(status="not run")
            for key in ("result", "warning", "error"):
                r.pop(key, None)
        with scratch_dir(BATCH_PREFIX) as scratch:
            scratch_db = _scratch_copy(root, db_path, scratch)
            before_reasoner = _reasoner_snapshot(scratch, scratch_db) if has_deferred else None
            with without_stored_findings():
                ok = _run_all(scratch, scratch_db, steps, "rehearsed", record,
                              defer_reasoner=has_deferred, rehearsal=True, allow_soft=allow_soft,
                              batch_allow_soft=batch_allow_soft, join_free=join_free)
            if ok and has_deferred and before_reasoner is not None:
                after_reasoner = _reasoner_snapshot(scratch, scratch_db)
                err = _check_batch_reasoner(before_reasoner, after_reasoner, allow_soft=batch_allow_soft)
                if err:
                    last_deferred = max(i for i, s in enumerate(steps) if s["op"] in _DEFERRED_OPS)
                    record(last_deferred, {"status": "failed", "error": err})
                    ok = False
        return ok

    sweep_stale()
    rehearsed = rehearse(join_free=True)
    if not rehearsed and any(s["op"] in _FREE_NEW_OPS for s in steps):
        # A joined run can only name its last step. Going one by one finds the step that failed.
        rehearsed = rehearse(join_free=False)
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
    applied = _run_all(root, db_path, steps, "applied", record,
                       defer_reasoner=has_deferred, rehearsal=False, allow_soft=allow_soft)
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
