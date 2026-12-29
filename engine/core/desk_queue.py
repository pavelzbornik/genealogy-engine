"""Private next-session queue and assessment history shared by linked worktrees."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from .layout import folder, main_checkout


class QueueConflict(ValueError):
    """The operation no longer applies to the current queue or claim."""


def _text(data, key, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"Invalid {key}")
    return value.strip()


def _references(data, required=False):
    refs = data.get("references", [])
    if not isinstance(refs, list) or (required and not refs) or any(not isinstance(r, str) or not r.strip() for r in refs):
        raise ValueError("Invalid references")
    return refs


def _assessment(data, today):
    status = _text(data, "status")
    if status not in ("ai", "manual", "waiting", "exhausted", "unknown"):
        raise ValueError("Invalid assessment status")
    reviewed = _text(data, "date") if "date" in data else today
    return {
        "item_id": _text(data, "item_id"), "status": status, "actor": _text(data, "actor"),
        "date": date.fromisoformat(reviewed).isoformat(), "fingerprint": _text(data, "fingerprint"),
        "source": _text(data, "source", status != "unknown"),
        "instruction": _text(data, "instruction", status == "ai"),
        "reason": _text(data, "reason", status != "ai"), "references": _references(data, status == "exhausted"),
        "reopen": _text(data, "reopen", status == "exhausted"),
    }


def _block_reason(task, check):
    if not isinstance(check, dict):
        return "Eligibility not verified"
    if check.get("fingerprint") != task["fingerprint"]:
        return "Snapshot changed"
    if check.get("eligible") is not True:
        return _text(check, "reason", False) or "Eligibility not verified"
    return ""


def _claim(tasks, data, event):
    """Use only the caller's live checks for the exact revision under the write lock."""
    session = _text(data, "session")
    checks = data.get("checks")
    if not isinstance(checks, dict):
        raise ValueError("Invalid checks")
    event.update(session=session, skipped=[])
    for task in tasks:
        if task["status"] == "claimed":
            continue
        item = task["item_id"]
        reason = _block_reason(task, checks.get(item))
        if reason:
            task.update(status="blocked", reason=reason)
            event["skipped"].append({"item_id": item, "reason": reason})
            continue
        task.pop("reason", None)
        task.update(status="claimed", session=session, claim_id=uuid4().hex, claimed_at=event["at"])
        event.update(item_id=item, task=task)
        return True
    return bool(event["skipped"])


def _task_change(tasks, data, event):
    action = event["action"]
    item = event["item_id"] = _text(data, "item_id")
    task = next((t for t in tasks if t["item_id"] == item), None)
    if action == "add":
        if task:
            return False
        task = dict(item_id=item, title=_text(data, "title", False), source=_text(data, "source"),
                    instruction=_text(data, "instruction"), instruction_revision=event["revision"],
                    fingerprint=_text(data, "fingerprint"), references=_references(data), status="queued")
        tasks.append(task)
    elif not task:
        raise QueueConflict("Task no longer in queue")
    elif action in ("release", "result"):
        if task["status"] != "claimed" or task["claim_id"] != data.get("claim_id"):
            raise QueueConflict("Obsolete claim")
        if action == "release":
            event.update(actor=_text(data, "actor"), reason=_text(data, "reason"))
            released = task.copy()
            for key in ("claim_id", "session", "claimed_at"):
                del released[key]
            released["status"] = "queued"
            tasks[tasks.index(task)] = released
        else:
            event.update(result=_text(data, "result"), references=_references(data, required=True),
                         uncertainty=_text(data, "uncertainty", False), remaining=_text(data, "remaining", False))
            tasks.remove(task)
    elif task["status"] == "claimed":
        raise QueueConflict("Release the claim before editing")
    elif action == "edit":
        task.update(instruction=_text(data, "instruction"), instruction_revision=event["revision"])
    elif action == "move":
        position = data.get("position")
        if type(position) is not int or not 0 <= position < len(tasks):
            raise ValueError("Invalid position")
        tasks.remove(task)
        tasks.insert(position, task)
        event["position"] = position
    else:
        tasks.remove(task)
    event["task"] = task
    return True


class DeskQueue:
    """Revisioned queue with a single undo step and an append-only event per change.

    The ordered list is small. Save it as one value so undo restores the exact order
    and instruction revisions. Keep history separate so undo cannot erase a pickup.
    """

    @staticmethod
    def _path(root):
        return Path(folder(main_checkout(root) or root, "work"), "desk.sqlite3")

    @classmethod
    def peek(cls, root):
        """A missing or interrupted desk must not prevent a regular research handoff."""
        path = cls._path(root)
        if not path.is_file() or path.is_symlink():
            return {"revision": 0, "tasks": []}
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
                revision, tasks = con.execute("SELECT revision, tasks FROM queue WHERE id=1").fetchone()
                return {"revision": revision, "tasks": json.loads(tasks)}
        except (sqlite3.Error, TypeError, ValueError):
            return {"revision": None, "tasks": [], "warning": "Queue unavailable. Check the private workspace."}

    def __init__(self, root):
        self.path = self._path(root)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600))
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY, revision INTEGER, "
                        "tasks TEXT, undo TEXT)")
            con.execute("INSERT OR IGNORE INTO queue VALUES (1, 0, '[]', NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS history (revision INTEGER PRIMARY KEY, action TEXT, "
                        "item_id TEXT, event TEXT)")

    @staticmethod
    def _state(con, history_after=0):
        revision, tasks, undo = con.execute("SELECT revision, tasks, undo FROM queue WHERE id=1").fetchone()
        history = [json.loads(row[0]) for row in con.execute(
            "SELECT event FROM history WHERE revision > ? ORDER BY revision", (history_after,))]
        return dict(revision=revision, tasks=json.loads(tasks), history=history, can_undo=undo is not None)

    def state(self, history_after=0):
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("BEGIN")
            return self._state(con, history_after)

    def priorities(self):
        with closing(sqlite3.connect(self.path)) as con:
            rows = con.execute("""
                SELECT item_id, json_extract(event, '$.priority') FROM history WHERE revision IN (
                    SELECT MAX(revision) FROM history WHERE json_type(event, '$.priority') = 'text' GROUP BY item_id
                )
            """)
            return {item: priority for item, priority in rows if priority}

    def assessments(self):
        """Return the last assessment per question unless the last action withdrew it."""
        with closing(sqlite3.connect(self.path)) as con:
            rows = con.execute("""
                SELECT item_id, event FROM history WHERE action='assess' AND revision IN (
                    SELECT MAX(revision) FROM history WHERE action IN ('assess','withdraw') GROUP BY item_id
                )
            """)
            return {item: json.loads(event)["assessment"] for item, event in rows}

    def change(self, action, payload):
        """Apply one action to the revision the caller read. Return state plus claimed on claim."""
        if not isinstance(payload, dict) or type(payload.get("revision")) is not int:
            raise ValueError("Missing or invalid revision")
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            revision, saved, undo = con.execute("SELECT revision, tasks, undo FROM queue WHERE id=1").fetchone()
            if payload["revision"] != revision:
                raise QueueConflict("Queue changed, reload before retrying")
            tasks = json.loads(saved)
            event = dict(revision=revision + 1, action=action, at=datetime.now(timezone.utc).isoformat())
            changed = True
            if action in ("add", "edit", "move", "remove", "release", "result"):
                changed = _task_change(tasks, payload, event)
                undo = None if action in ("release", "result") else saved
            elif action == "undo":
                if undo is None:
                    raise QueueConflict("Nothing to undo")
                tasks, undo = json.loads(undo), None
            elif action == "claim":
                changed = _claim(tasks, payload, event)
                undo = None
            elif action == "priority":
                event.update(item_id=_text(payload, "item_id"), actor=_text(payload, "actor"))
            elif action == "assess":
                assessment = _assessment(payload, event["at"][:10])
                event.update(item_id=assessment["item_id"], assessment=assessment)
            elif action == "withdraw":
                item = _text(payload, "item_id")
                latest = con.execute("SELECT action FROM history WHERE item_id=? AND action IN ('assess','withdraw') "
                                     "ORDER BY revision DESC LIMIT 1", (item,)).fetchone()
                if latest != ("assess",):
                    raise QueueConflict("No current assessment")
                event.update(item_id=item, actor=_text(payload, "actor"), reason=_text(payload, "reason"))
            elif action == "correct":
                target = payload.get("target")
                row = type(target) is int and 0 < target <= revision and con.execute(
                    "SELECT item_id FROM history WHERE revision=? AND action IN ('claim','release','result')",
                    (target,)).fetchone()
                if not row or not row[0]:
                    raise ValueError("Invalid correction target")
                event.update(item_id=row[0], target=target, actor=_text(payload, "actor"), reason=_text(payload, "reason"))
            else:
                raise ValueError("Unknown queue action")
            if action == "priority" or (action in ("assess", "withdraw") and "priority" in payload):
                if payload.get("priority") not in ("", "low", "normal", "high"):
                    raise ValueError("Invalid priority")
                event["priority"] = payload["priority"]
            if changed:
                con.execute("INSERT INTO history VALUES (?, ?, ?, ?)",
                            (revision + 1, action, event.get("item_id"), json.dumps(event)))
                con.execute("UPDATE queue SET revision=?, tasks=?, undo=? WHERE id=1",
                            (revision + 1, json.dumps(tasks), undo))
            state = self._state(con)
            if action == "claim":
                state["claimed"] = event.get("task")
            return state
