"""Marks: boxes on a record's scan with the reading of one line or word, or on a family photo with one face.

They stand in the record or the photo's entry in documents.json as `marks`, on a record in reading order. `boxes` is
something else: it outlines the whole entry. People place marks by hand; nothing here reads the picture. An ID is never
used again on the same image, because a removed mark may still be named in a note or a message; `last_mark` keeps the
highest number given.
"""
from __future__ import annotations

import glob
import html
import json
import math
import os
import re
from typing import Any, Dict, List, Optional

from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

KINDS = ("record", "photo")
FIELDS = {"record": ("box", "text", "person_id", "note", "uncertain"),
          "photo": ("box", "person_id", "name", "deceased", "unknown", "note", "uncertain")}
ANY_FIELD = tuple(dict.fromkeys(FIELDS["record"] + FIELDS["photo"]))
WHO = ("person_id", "name", "unknown")      # a face has exactly one of them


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


def readable_faces(value: Any) -> List[Dict[str, Any]]:
    """The faces of a stored list that a page can use, from left to right, as they are numbered."""
    faces = [m for m in (value if isinstance(value, list) else ())
             if isinstance(m, dict) and not set(m) - {"id", *FIELDS["photo"]} and _number(m) and valid_box(m.get("box"))
             and all(m.get(k) is None or isinstance(m[k], str) and m[k].strip() for k in ("person_id", "name", "note"))
             and all(type(m.get(k, False)) is bool for k in ("deceased", "unknown", "uncertain"))
             and sum(bool(m.get(k)) for k in WHO) == 1 and (m.get("name") or not m.get("deceased"))]
    return sorted(faces, key=lambda m: (m["box"][0] + m["box"][2], m["box"][1]))


def photo_people(photo: Dict[str, Any]) -> List[str]:
    """Everyone from the tree a photo shows: those it lists and those on its marks."""
    return list(dict.fromkeys([*(photo.get("person_ids") or []), *people_named(photo.get("marks"))]))


def people_named(marks: Any) -> List[str]:
    """Every person ID in stored marks, whatever their shape: damaged marks must not make anyone less hidden."""
    if isinstance(marks, dict):
        own = marks.get("person_id")
        return ([own] if isinstance(own, str) else []) + [p for v in marks.values() for p in people_named(v)]
    return [p for v in marks for p in people_named(v)] if isinstance(marks, list) else []


def _checked(store: CanonicalStore, kind: str, entry: Any) -> Dict[str, Any]:
    """One mark without its ID, with only the fields that say something."""
    if not isinstance(entry, dict):
        raise ValueError("Each mark must be an object with a box and " + ("a text" if kind == "record" else "who it is"))
    unknown = sorted(set(entry) - set(FIELDS[kind]))
    if unknown:
        raise ValueError(f"Unknown mark field: {', '.join(unknown)}; use {', '.join(FIELDS[kind])}")
    box = entry.get("box")
    rounded = [round(v, 4) for v in box] if valid_box(box) else None
    if not valid_box(rounded):
        raise ValueError(f"Invalid box {box!r}: expected left,top,right,bottom as fractions 0..1")
    for field in ("text", "name", "note"):
        value = entry.get(field)
        if (value is not None or field == "text" and kind == "record") and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"A mark's {field} must be nonblank text")
    for field in ("uncertain", "deceased", "unknown"):
        if entry.get(field) is not None and type(entry[field]) is not bool:
            raise ValueError(f"{field} must be true or false")
    if kind == "photo":
        if sum(bool(entry.get(k)) for k in WHO) != 1:
            raise ValueError("A face needs exactly one of person_id, name and unknown")
        if entry.get("deceased") and not entry.get("name"):
            raise ValueError("deceased belongs to a name; the tree knows whether a person_id is living")
    pid = entry.get("person_id")
    if pid is not None:
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError("Invalid person ID")
        if pid not in read_json(store.person_shard_path(pid), {}):
            raise ValueError("Unknown person: " + pid)
    mark = dict(entry, box=rounded)
    return {k: mark[k] for k in FIELDS[kind] if mark.get(k) not in (None, False)}


def _owner(store: CanonicalStore, kind: str, owner_id: str):
    from .edits import _find_record, _registry_entries

    if kind not in KINDS:
        raise ValueError(f"Marks belong to: {', '.join(KINDS)}")
    if kind == "photo":
        path = store.documents_path()
        rows = _registry_entries("documents", read_json(path, {}))
        if owner_id not in rows:
            raise ValueError(f"Unknown document: {owner_id}")
    else:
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


def _no_order(kind: str, after: Optional[str]) -> None:
    if kind == "photo" and after is not None:
        raise ValueError("Faces are numbered from left to right, so --after has no meaning on a photo")


def _number(mark: Dict[str, Any]) -> int:
    mid = str(mark.get("id") or "")
    return int(mid[1:]) if re.fullmatch("m[1-9][0-9]{0,8}", mid) else 0


def _write(path, rows):
    """Older workspaces keep the photos as a list, and it stays one."""
    write_json_atomic(path, list(rows.values()) if isinstance(read_json(path, {}), list) else rows)


def _photo_warnings(store, row, changed, db_path) -> List[str]:
    """What the website will not show, or shows although a marked person is living."""
    from .db import connect_db, default_db_path

    said = [f"The website says \"Name not shown\" for {m['name']}. If they have died, add --deceased."
            for m in readable_faces(row.get("marks")) if m["id"] in changed and m.get("name") and not m.get("deceased")]
    con = connect_db(db_path or default_db_path(store.root))
    try:
        named = _living_in_caption(con, row.get("caption"), photo_people(row))
    finally:
        con.close()
    return said + [f"The caption names {name}, who is living. The website shows captions as they are." for name in named]


def _living_in_caption(con, caption, people) -> List[str]:
    from .history import name_index, name_mentions

    living = con.execute(f"SELECT p.id, p.full_name FROM persons p JOIN person_computed c ON c.person_id = p.id "
                         f"WHERE c.is_living <> 0 AND p.id IN ({','.join('?' * len(people))}) ORDER BY p.id", people).fetchall()
    found = name_mentions(caption or "", name_index((row[0], row[1]) for row in living))
    return [row[1] for row in living if row[0] in found]


def _save(root, store, kind, path, rows, owner_id, marks, result, dry_run, db_path, removed=None):
    from .edits import _append_removal_log, _removal_text, _sync_result

    old = rows[owner_id]
    result = dict(result, id=owner_id, file=os.path.relpath(path, store.root).replace(os.sep, "/"), dry_run=dry_run)
    if dry_run:
        return result
    row = {k: v for k, v in old.items() if k != "marks"}
    if marks:
        row["marks"] = marks
    if kind == "photo":
        people = photo_people(row)
        linked = [p for p in people if p not in (row.get("person_ids") or [])]
        if linked:
            row["person_ids"] = people
            result["linked"] = linked
    rows[owner_id] = row
    _write(path, rows)
    if removed:
        mark_id, reason = removed
        try:
            result["log_id"] = _append_removal_log(store, _removal_text("mark", f"{mark_id} on {kind} {owner_id}", reason),
                                                   row.get("volume_id"), [owner_id] if kind == "record" else None)
        except BaseException:
            rows[owner_id] = old
            _write(path, rows)
            raise
    result = dict(result, **_sync_result(root, db_path))
    if kind == "photo" and not result.get("sync_error"):
        gone = [m["person_id"] for m in old.get("marks") or [] if m.get("person_id") and removed and m.get("id") == removed[0]]
        warnings = [f"The photo is still linked to {p}. `registry upsert documents` changes that." for p in gone
                    if p not in [m.get("person_id") for m in marks]] + _photo_warnings(store, row, result.get("added") or [result.get("mark")], db_path)
        if warnings:
            result["warnings"] = warnings
    return result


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
        _no_order(kind, after)
        last = rows[owner_id].get("last_mark")
        last = max([last if type(last) is int else 0, *map(_number, marks)])
        new = [dict({"id": f"m{last + n}"}, **_checked(store, kind, entry)) for n, entry in enumerate(entries, 1)]
        at = _place(marks, after)
        rows[owner_id] = dict(rows[owner_id], last_mark=last + len(new))
        return _save(root, store, kind, path, rows, owner_id, marks[:at] + new + marks[at:],
                     {"added": [m["id"] for m in new]}, dry_run, db_path)


def edit_mark(root, kind, owner_id, mark_id, changes, after=None, dry_run=False, db_path=None):
    """Change fields of one mark (None clears a person or a note) or move it in the reading order.

    On a photo a new answer to who it is replaces the old one."""
    if not changes and after is None:
        raise ValueError("Nothing to change")
    if after == mark_id:
        raise ValueError("A mark cannot stand after itself")
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, marks = _owner(store, kind, owner_id)
        _no_order(kind, after)
        at = _index(marks, mark_id)
        old = marks[at]
        if kind == "photo" and any(changes.get(k) for k in WHO):
            changes = {**dict.fromkeys(WHO + ("deceased",)), **changes}
        new = dict({"id": mark_id}, **_checked(store, kind, {**{k: v for k, v in old.items() if k != "id"}, **changes}))
        changed = {k for k in FIELDS[kind] if old.get(k) != new.get(k)}
        order = marks[:at] + marks[at + 1:]
        order.insert(at if after is None else _place(order, after), new)
        if [m.get("id") for m in order] != [m.get("id") for m in marks]:
            changed.add("order")
        result = {"mark": mark_id, "changed": sorted(changed)}
        return _save(root, store, kind, path, rows, owner_id, order, result, dry_run, db_path)


def remove_mark(root, kind, owner_id, mark_id, reason=None, dry_run=False, db_path=None):
    store = CanonicalStore(root)
    with workspace_lock(root):
        path, rows, marks = _owner(store, kind, owner_id)
        at = _index(marks, mark_id)
        last = rows[owner_id].get("last_mark")
        rows[owner_id] = dict(rows[owner_id], last_mark=max([last if type(last) is int else 0, *map(_number, marks)]))
        return _save(root, store, kind, path, rows, owner_id, marks[:at] + marks[at + 1:], {"mark": mark_id}, dry_run, db_path,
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

    from .layout import find_media, folder

    marks = list_marks(root, kind, owner_id)["marks"]
    scan = find_media(root, "crops", owner_id + ".jpg") or find_media(root, "sources", owner_id + ".jpg")
    if not scan and kind == "photo":     # an imported photo keeps its own format
        scan = next((str(p) for p in sorted(Path(folder(root, "documents")).glob(glob.escape(owner_id) + ".*"))), None)
    if not scan:
        raise ValueError(f"{owner_id} has no {'picture' if kind == 'photo' else 'scan'}")
    boxes, lines = [], []
    for n, mark in enumerate(readable_faces(marks) if kind == "photo" else readable_marks(marks), 1):
        left, top, right, bottom = (v * 100 for v in mark["box"])
        boxes.append(f'<i style="left:{left:.4g}%;top:{top:.4g}%;width:{right - left:.4g}%;height:{bottom - top:.4g}%">'
                     f"<b>{n}</b></i>")
        label = mark["text"] if kind == "record" else mark.get("name") or mark.get("person_id") or "unknown"
        details = [mark["id"], mark.get("person_id") if kind == "record" else None, "deceased" if mark.get("deceased") else None, mark.get("note"), "uncertain" if mark.get("uncertain") else None]
        lines.append(f"<li>{html.escape(label)} <small>{html.escape(' · '.join(d for d in details if d))}</small></li>")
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


def face_problems(con) -> List[tuple]:
    """(code, photo ID, what is wrong) for faces that a page cannot use, and captions that name someone living."""
    people = {row[0] for row in con.execute("SELECT id FROM persons")}
    found = []
    for did, caption, raw in con.execute("SELECT id, caption, marks_json FROM documents WHERE marks_json <> '[]' ORDER BY id").fetchall():
        stored = json.loads(raw)
        if not isinstance(stored, list):
            found.append(("face_invalid", did, "its marks must be a list"))
        for n, mark in enumerate(stored if isinstance(stored, list) else (), 1):
            mid = str(mark.get("id") or n) if isinstance(mark, dict) else str(n)
            if not readable_faces([mark]):
                found.append(("face_invalid", did, f"mark {mid}: it needs an ID such as m1, a box inside the picture and exactly one of person_id, "
                              "name and unknown, and only known fields of the right type"))
            elif mark.get("person_id") and mark["person_id"] not in people:
                found.append(("face_person_missing", did, f"mark {mid}: unknown person {mark['person_id']}"))
        for name in _living_in_caption(con, caption, photo_people({"marks": stored})):
            found.append(("photo_caption_names_living", did, f"the caption names {name}, who is living and marked in the photo"))
    return found


def _letters(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())
