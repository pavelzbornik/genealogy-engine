"""Homonymous-couple disambiguation BFS research cases (ported from rodokmen-skill #126).

Stores each case as a Git-friendly JSON file under `data/research/cases/<case_id>.json`:
- anchors: records known to belong to the target ancestor
- candidates: competing same-name couples (`open`, `excluded`, `confirmed` + reason)
- records: transcribed entries attached to `anchor` or a candidate id, with participants and houses
- tasks: BFS queue by layer (1 = own records, 2 = children/godparents/witnesses/siblings, 3 = parents/in-laws)
"""
from __future__ import annotations

import datetime
import os
import re
from typing import Any, Dict, List, Optional

from .calendars import fold_ascii
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

CANDIDATE_STATUSES = ("open", "excluded", "confirmed")
_CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _cases_dir(root: str) -> str:
    return os.path.join(CanonicalStore(root).research_dir(), "cases")


def _case_path(root: str, case_id: str) -> str:
    if not _CASE_ID_RE.fullmatch(case_id or ""):
        raise ValueError(f"Invalid case id '{case_id}': use ASCII letters, digits, '_', '-', '.'")
    return os.path.join(_cases_dir(root), f"{case_id}.json")


def _norm_token(text: str) -> str:
    return re.sub(r"\s+", " ", fold_ascii(text or "").lower()).strip()


def show_case(root: str, case_id: str) -> Dict[str, Any]:
    path = _case_path(root, case_id)
    if not os.path.isfile(path):
        raise ValueError(f"Unknown case: {case_id}")
    data = read_json(path, {})
    if data.get("id") != case_id:
        raise ValueError(f"Mismatched case id: {case_id}")
    return data


def list_cases(root: str) -> List[str]:
    d = _cases_dir(root)
    if not os.path.isdir(d):
        return []
    return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))


def create_case(root: str, case_id: str, subject: str, notes: str = "") -> Dict[str, Any]:
    path = _case_path(root, case_id)
    with workspace_lock(root):
        if os.path.exists(path):
            raise ValueError(f"Case already exists: {case_id}")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        data = {
            "id": case_id,
            "subject": subject,
            "notes": notes,
            "created_at": now,
            "anchors": [],
            "candidates": {},
            "tasks": [],
        }
        write_json_atomic(path, data)
        return data


def _patch(entry, patch, required, optional):
    if not isinstance(patch, dict) or not patch:
        raise ValueError("Expected a nonempty JSON object")
    for key, value in patch.items():
        if key not in required and key not in optional:
            raise ValueError(f"Unknown field: {key}")
        if value is None and key in optional:
            entry.pop(key, None)
        elif key == "layer":
            if type(value) is not int or value not in (1, 2, 3):
                raise ValueError("Invalid BFS layer")
            entry[key] = value
        elif key == "houses":
            if not isinstance(value, list) or not all(isinstance(h, str) for h in value):
                raise ValueError("Invalid houses")
            entry[key] = value
        elif key == "people":
            if not isinstance(value, list) or not all(
                isinstance(p, dict) and isinstance(p.get("name"), str)
                and p["name"].strip() and isinstance(p.get("role", ""), str) for p in value
            ):
                raise ValueError("Invalid people")
            entry[key] = value
        elif not isinstance(value, str) or (key in required and not value.strip()):
            raise ValueError(f"Invalid {key}")
        else:
            entry[key] = value


def _finish(root, data, action, dry_run, blockers=(), **details):
    path = _case_path(root, data["id"])
    if not dry_run:
        if blockers:
            raise ValueError("Blocked by " + ", ".join(blockers))
        if action == "remove":
            os.remove(path)
        else:
            write_json_atomic(path, data)
    return {"id": data["id"], "action": action, "dry_run": dry_run,
            "file": os.path.relpath(path, root), "blockers": list(blockers), **details}


def change_case(root, case_id, action, patch=None, dry_run=False):
    with workspace_lock(root):
        data = show_case(root, case_id)
        if action == "remove":
            blockers = [f"anchor {r['record_id']}" for r in data["anchors"]]
            blockers.extend(f"candidate {cid}" for cid in data["candidates"])
            blockers.extend(f"task {t['id']}" for t in data["tasks"])
            return _finish(root, data, action, dry_run, blockers)
        if action == "update":
            _patch(data, patch, {"subject"}, {"notes"})
            fields = sorted(patch)
        elif action in ("archive", "reopen"):
            data["archived"] = action == "archive"
            fields = ["archived"]
        else:
            raise ValueError("Unknown case action")
        return _finish(root, data, action, dry_run, fields=fields)


def _candidate(data, candidate_id):
    if candidate_id not in data["candidates"]:
        raise ValueError(f"Unknown candidate '{candidate_id}' in case '{data['id']}'")
    return data["candidates"][candidate_id]


def remove_candidate(root, case_id, candidate_id, dry_run=False):
    with workspace_lock(root):
        data = show_case(root, case_id)
        candidate = _candidate(data, candidate_id)
        blockers = [f"record {r['record_id']}" for r in candidate["records"]]
        blockers.extend(f"task {t['id']}" for t in data["tasks"] if t["candidate_id"] == candidate_id)
        del data["candidates"][candidate_id]
        return _finish(root, data, "remove-candidate", dry_run, blockers, candidate_id=candidate_id)


def add_candidate(
    root: str,
    case_id: str,
    candidate_id: str,
    label: Optional[str] = None,
    status: Optional[str] = None,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    if status is not None and status not in CANDIDATE_STATUSES:
        raise ValueError(f"Invalid candidate status '{status}' (expected {', '.join(CANDIDATE_STATUSES)})")
    path = _case_path(root, case_id)
    with workspace_lock(root):
        data = show_case(root, case_id)
        cand = data["candidates"].get(candidate_id) or {
            "id": candidate_id,
            "label": label or candidate_id,
            "status": "open",
            "reason": "",
            "records": [],
        }
        if label is not None:
            cand["label"] = label
        if status is not None:
            cand["status"] = status
        if reason is not None:
            cand["reason"] = reason
        data["candidates"][candidate_id] = cand
        write_json_atomic(path, data)
        return cand


def _records(data, target):
    return data["anchors"] if target == "anchor" else _candidate(data, target)["records"]


_RECORD_FIELDS = {"summary", "houses", "people"}


def change_record(root, case_id, target, record_id, action, occurrence=None, patch=None, dry_run=False):
    with workspace_lock(root):
        data = show_case(root, case_id)
        records = _records(data, target)
        matches = [i for i, record in enumerate(records) if record["record_id"] == record_id]
        if not matches:
            raise ValueError(f"Unknown attachment {record_id} on {target}")
        if occurrence is None and len(matches) > 1:
            raise ValueError(f"Multiple attachments for {record_id}: select --occurrence 1..{len(matches)}")
        number = 1 if occurrence is None else occurrence
        if not 1 <= number <= len(matches):
            raise ValueError("Invalid attachment occurrence")
        index = matches[number - 1]
        if action == "detach":
            del records[index]
        elif action == "update-record":
            _patch(records[index], patch, set(), _RECORD_FIELDS)
        else:
            raise ValueError("Unknown attachment action")
        return _finish(root, data, action, dry_run, target=target, record_id=record_id,
                       occurrence=number, fields=sorted(patch or {}))


def add_record(
    root: str,
    case_id: str,
    target: str,
    record_id: str,
    summary: str = "",
    houses: Optional[List[str]] = None,
    people: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    path = _case_path(root, case_id)
    with workspace_lock(root):
        data = show_case(root, case_id)
        records = _records(data, target)
        if not record_id.strip():
            raise ValueError("Missing record id")
        if any(record["record_id"] == record_id for record in records):
            raise ValueError(f"Duplicate attachment {record_id} on {target}")
        entry = {"record_id": record_id}
        _patch(entry, {"summary": summary, "houses": houses or [],
                       "people": [] if people is None else people}, set(), _RECORD_FIELDS)
        records.append(entry)
        write_json_atomic(path, data)
        return entry


def _last_task_number(data):
    numbers = [int(t["id"][1:]) for t in data["tasks"] if re.fullmatch(r"t[0-9]+", t["id"])]
    return max([data.get("last_task_number", 0), *numbers])


def add_task(
    root: str,
    case_id: str,
    candidate_id: str,
    layer: int,
    description: str,
) -> Dict[str, Any]:
    if type(layer) is not int or layer not in (1, 2, 3):
        raise ValueError("BFS task layer must be 1 (own), 2 (children/godparents/witnesses/siblings), or 3 (parents/in-laws)")
    path = _case_path(root, case_id)
    with workspace_lock(root):
        data = show_case(root, case_id)
        _candidate(data, candidate_id)
        task = {
            "id": f"t{_last_task_number(data) + 1}",
            "candidate_id": candidate_id,
            "layer": int(layer),
            "description": description,
            "done": False,
            "outcome": "",
        }
        data["tasks"].append(task)
        write_json_atomic(path, data)
        return task


def _task(data, task_id):
    matches = [task for task in data["tasks"] if task["id"] == task_id]
    if not matches:
        raise ValueError(f"Unknown task '{task_id}' in case '{data['id']}'")
    if len(matches) > 1:
        raise ValueError(f"Ambiguous task '{task_id}'")
    return matches[0]


def complete_task(root: str, case_id: str, task_id: str, outcome: Optional[str] = None) -> Dict[str, Any]:
    with workspace_lock(root):
        data = show_case(root, case_id)
        task = _task(data, task_id)
        task["done"] = True
        if outcome is not None:
            task["outcome"] = outcome
        write_json_atomic(_case_path(root, case_id), data)
        return task


def change_task(root, case_id, task_id, action, patch=None, dry_run=False):
    with workspace_lock(root):
        data = show_case(root, case_id)
        task = _task(data, task_id)
        if action == "remove-task":
            # Remember the high-water mark even if the last remaining task goes away.
            data["last_task_number"] = _last_task_number(data)
            data["tasks"].remove(task)
            fields = []
        elif action == "reopen-task":
            task["done"] = False
            fields = ["done"]
        elif action == "update-task":
            _patch(task, patch, {"candidate_id", "layer", "description"}, {"outcome"})
            _candidate(data, task["candidate_id"])
            fields = sorted(patch)
        else:
            raise ValueError("Unknown task action")
        return _finish(root, data, action, dry_run, task_id=task_id, fields=fields)


def case_status(root: str, case_id: str) -> Dict[str, Any]:
    data = show_case(root, case_id)
    open_cands = {cid for cid, c in data["candidates"].items() if c.get("status") == "open"}
    pending = [t for t in data["tasks"] if not t.get("done") and t.get("candidate_id") in open_cands]
    if data.get("archived"):
        pending = []
    current_layer = min((t["layer"] for t in pending), default=None)
    next_tasks = [t for t in pending if t["layer"] == current_layer] if current_layer is not None else []
    return {
        "id": data["id"],
        "subject": data["subject"],
        "archived": data.get("archived", False),
        "anchor_count": len(data["anchors"]),
        "candidates": {
            cid: {
                "label": c["label"],
                "status": c["status"],
                "reason": c.get("reason", ""),
                "record_count": len(c.get("records") or []),
            }
            for cid, c in data["candidates"].items()
        },
        "current_layer": current_layer,
        "next_tasks": next_tasks,
        "done_tasks": sum(1 for t in data["tasks"] if t.get("done")),
        "total_tasks": len(data["tasks"]),
    }


def case_overlap(root: str, case_id: str) -> Dict[str, Any]:
    data = show_case(root, case_id)
    anchor_houses = {_norm_token(h) for rec in data["anchors"] for h in rec.get("houses") or [] if _norm_token(h)}
    anchor_people = {
        _norm_token(p.get("name", ""))
        for rec in data["anchors"]
        for p in rec.get("people") or []
        if _norm_token(p.get("name", ""))
    }
    scored: Dict[str, Any] = {}
    for cid, cand in data["candidates"].items():
        cand_houses = {_norm_token(h) for rec in cand.get("records") or [] for h in rec.get("houses") or [] if _norm_token(h)}
        cand_people = {
            _norm_token(p.get("name", ""))
            for rec in cand.get("records") or []
            for p in rec.get("people") or []
            if _norm_token(p.get("name", ""))
        }
        shared_houses = sorted(anchor_houses & cand_houses)
        shared_people = sorted(anchor_people & cand_people)
        scored[cid] = {
            "label": cand["label"],
            "status": cand["status"],
            "shared_houses": shared_houses,
            "shared_people": shared_people,
            "score": len(shared_houses) * 2 + len(shared_people),
        }
    return {"id": data["id"], "subject": data["subject"], "candidates": scored}
