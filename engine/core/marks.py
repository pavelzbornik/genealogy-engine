"""Marks: boxes on a record's scan, each with the reading of one line or word and, if known, the person meant.

They stand in the record as `marks`, in reading order. `boxes` is something else: it outlines the whole entry. People
place marks by hand; nothing here reads the picture. An ID is never used again on the same record, because a removed
mark may still be named in a note or a message; `last_mark` keeps the highest number given.
"""
from __future__ import annotations

import html
import json
import math
import os
from typing import Any, Dict, List, Optional

from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

KINDS = ("record",)
FIELDS = ("box", "text", "person_id", "note", "uncertain")


def valid_box(box: Any) -> bool:
    return (isinstance(box, list) and len(box) == 4
            and all(type(v) in (int, float) and math.isfinite(v) for v in box)
            and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)


def parse_box(text: str) -> List[float]:
    try:
        return [float(v) for v in text.split(",")]
    except ValueError:
        raise ValueError(f"Invalid box {text!r}: expected left,top,right,bottom as fractions 0..1") from None


def readable_marks(value: Any) -> List[Dict[str, Any]]:
    """The marks of a stored list that a page or a query can use. Damaged ones are for `audit` to name."""
    return [m for m in (value if isinstance(value, list) else ())
            if isinstance(m, dict) and isinstance(m.get("id"), str) and valid_box(m.get("box"))
            and isinstance(m.get("text"), str) and m["text"].strip()
            and all(isinstance(m.get(k, ""), str) for k in ("person_id", "note"))
            and type(m.get("uncertain", False)) is bool]


def _checked(store: CanonicalStore, entry: Any) -> Dict[str, Any]:
    """One mark without its ID, with only the fields that say something."""
    if not isinstance(entry, dict):
        raise ValueError("Each mark must be an object with a box and a text")
    unknown = sorted(set(entry) - set(FIELDS))
    if unknown:
        raise ValueError(f"Unknown mark field: {', '.join(unknown)}; use {', '.join(FIELDS)}")
    box = entry.get("box")
    rounded = [round(v, 4) for v in box] if valid_box(box) else None
    if not valid_box(rounded):
        raise ValueError(f"Invalid box {box!r}: expected left,top,right,bottom as fractions 0..1")
    for field in ("text", "note"):
        value = entry.get(field)
        if (field == "text" or value is not None) and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"A mark's {field} must be nonblank text")
    if type(entry.get("uncertain", False)) is not bool:
        raise ValueError("uncertain must be true or false")
    pid = entry.get("person_id")
    if pid is not None:
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError("Invalid person ID")
        if pid not in read_json(store.person_shard_path(pid), {}):
            raise ValueError("Unknown person: " + pid)
    mark = dict(entry, box=rounded)
    return {k: mark[k] for k in FIELDS if mark.get(k) not in (None, False)}


def _owner(store: CanonicalStore, kind: str, owner_id: str):
    from .edits import _find_record

    if kind not in KINDS:
        raise ValueError(f"Marks belong to: {', '.join(KINDS)}")
    path, rows = _find_record(store, owner_id)
    marks = rows[owner_id].get("marks") or []
    if not isinstance(marks, list) or not all(isinstance(m, dict) for m in marks):
        raise ValueError(f"The marks of {owner_id} are damaged; run audit")
    return path, rows, marks


def _index(marks: List[Dict[str, Any]], mark_id: str) -> int:
    for i, mark in enumerate(marks):
        if mark.get("id") == mark_id:
            return i
    raise ValueError(f"Unknown mark: {mark_id}")


def _place(marks: List[Dict[str, Any]], after: Optional[str]) -> int:
    if after is None:
        return len(marks)
    return 0 if after == "first" else _index(marks, after) + 1


def _number(mark: Dict[str, Any]) -> int:
    mid = str(mark.get("id") or "")
    return int(mid[1:]) if mid[:1] == "m" and mid[1:].isdecimal() else 0


def _save(root, store, path, rows, owner_id, marks, result, dry_run, db_path, removed=None):
    from .edits import _append_removal_log, _removal_text, _sync_result

    old = rows[owner_id]
    result = dict(result, id=owner_id, file=os.path.relpath(path, store.root).replace(os.sep, "/"), dry_run=dry_run)
    if dry_run:
        return result
    row = {k: v for k, v in old.items() if k != "marks"}
    if marks:
        row["marks"] = marks
    rows[owner_id] = row
    write_json_atomic(path, rows)
    if removed:
        mark_id, reason = removed
        try:
            result["log_id"] = _append_removal_log(store, _removal_text("mark", f"{mark_id} on record {owner_id}", reason),
                                                   row.get("volume_id"), [owner_id])
        except BaseException:
            rows[owner_id] = old
            write_json_atomic(path, rows)
            raise
    return dict(result, **_sync_result(root, db_path))


def list_marks(root, kind, owner_id):
    with workspace_lock(root):
        _, _, marks = _owner(CanonicalStore(root), kind, owner_id)
        return {"id": owner_id, "marks": marks}


def add_marks(root, kind, owner_id, entries, after=None, dry_run=False, db_path=None):
    """Add marks in the given order, at the end or after another mark ("first" puts them before all)."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected at least one mark")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, marks = _owner(store, kind, owner_id)
        last = rows[owner_id].get("last_mark")
        last = max([last if type(last) is int else 0, *map(_number, marks)])
        new = [dict({"id": f"m{last + n}"}, **_checked(store, entry)) for n, entry in enumerate(entries, 1)]
        at = _place(marks, after)
        rows[owner_id] = dict(rows[owner_id], last_mark=last + len(new))
        return _save(root, store, path, rows, owner_id, marks[:at] + new + marks[at:],
                     {"added": [m["id"] for m in new]}, dry_run, db_path)


def edit_mark(root, kind, owner_id, mark_id, changes, after=None, dry_run=False, db_path=None):
    """Change fields of one mark (None clears a person or a note) or move it in the reading order."""
    if not changes and after is None:
        raise ValueError("Nothing to change")
    if after == mark_id:
        raise ValueError("A mark cannot stand after itself")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, marks = _owner(store, kind, owner_id)
        at = _index(marks, mark_id)
        old = marks[at]
        new = dict({"id": mark_id}, **_checked(store, {**{k: v for k, v in old.items() if k != "id"}, **changes}))
        changed = {k for k in FIELDS if old.get(k) != new.get(k)}
        order = marks[:at] + marks[at + 1:]
        order.insert(at if after is None else _place(order, after), new)
        if [m.get("id") for m in order] != [m.get("id") for m in marks]:
            changed.add("order")
        result = {"mark": mark_id, "changed": sorted(changed)}
        return _save(root, store, path, rows, owner_id, order, result, dry_run, db_path)


def remove_mark(root, kind, owner_id, mark_id, reason=None, dry_run=False, db_path=None):
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, marks = _owner(store, kind, owner_id)
        at = _index(marks, mark_id)
        last = rows[owner_id].get("last_mark")
        rows[owner_id] = dict(rows[owner_id], last_mark=max([last if type(last) is int else 0, *map(_number, marks)]))
        return _save(root, store, path, rows, owner_id, marks[:at] + marks[at + 1:], {"mark": mark_id}, dry_run, db_path,
                     removed=(mark_id, reason))


def scan_warnings(root, record_id) -> List[str]:
    """What to say after a record got a new scan: its marks were placed on the old one."""
    try:
        count = len(list_marks(root, "record", record_id)["marks"])
    except ValueError:   # a scan can be saved before its record exists
        return []
    if not count:
        return []
    return [f"{record_id} has {count} mark{'' if count == 1 else 's'} placed on the earlier scan. Check them with "
            f"`mark preview record {record_id} -o work/marks.html`."]


def preview_marks(root, kind, owner_id, out_path):
    """Write a local page that shows the numbered boxes on the scan, to check where they were placed."""
    from pathlib import Path

    from .layout import find_media

    marks = list_marks(root, kind, owner_id)["marks"]
    scan = find_media(root, "crops", owner_id + ".jpg") or find_media(root, "sources", owner_id + ".jpg")
    if not scan:
        raise ValueError(f"{owner_id} has no scan")
    boxes, lines = [], []
    for n, mark in enumerate(readable_marks(marks), 1):
        left, top, right, bottom = (v * 100 for v in mark["box"])
        boxes.append(f'<i style="left:{left:.4g}%;top:{top:.4g}%;width:{right - left:.4g}%;height:{bottom - top:.4g}%">'
                     f"<b>{n}</b></i>")
        details = [mark["id"], mark.get("person_id"), mark.get("note"), "uncertain" if mark.get("uncertain") else None]
        lines.append(f"<li>{html.escape(mark['text'])} <small>{html.escape(' · '.join(d for d in details if d))}</small></li>")
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Marks on {html.escape(owner_id)}</title><style>
body{{font:16px/1.5 sans-serif;margin:1rem}}div{{position:relative;display:inline-block}}img{{display:block;max-width:100%}}
i{{position:absolute;box-sizing:border-box;border:2px solid #d7302a}}
i b{{position:absolute;left:-2px;top:-1.3em;font:bold 12px/1.3 sans-serif;background:#d7302a;color:#fff;padding:0 .3em}}
</style><h1>{html.escape(owner_id)}</h1><div><img src="{html.escape(Path(scan).resolve().as_uri())}" alt="">{''.join(boxes)}</div>
<ol>{''.join(lines)}</ol></html>
"""
    out = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    return {"id": owner_id, "marks": len(boxes), "file": out}


def mark_problems(con) -> List[tuple]:
    """(code, record ID, mark ID, what is wrong) for marks that a page cannot use or that contradict the record."""
    people = {row[0] for row in con.execute("SELECT id FROM persons")}
    found = []
    for rid, raw, orig in con.execute(
            "SELECT m.record_id, m.marks_json, COALESCE(NULLIF(r.orig_text, ''), p.orig_text, '') FROM private_record_marks m "
            "JOIN records r ON r.id = m.record_id LEFT JOIN private_record_texts p ON p.record_id = m.record_id ORDER BY m.record_id"):
        stored = json.loads(raw)
        written = _letters(orig)
        for n, mark in enumerate(stored if isinstance(stored, list) else [stored], 1):
            mid = str(mark.get("id") or n) if isinstance(mark, dict) else str(n)
            if not readable_marks([mark]):
                found.append(("mark_invalid", rid, mid, "it needs an ID, a box inside the scan and a text, and its other fields must be of the right type"))
                continue
            if mark.get("person_id") is not None and mark["person_id"] not in people:
                found.append(("mark_person_missing", rid, mid, f"unknown person {mark['person_id']}"))
            if written and _letters(mark["text"]) not in written:
                found.append(("mark_not_in_transcription", rid, mid, "the record's transcription does not contain its text"))
    return found


def _letters(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())
