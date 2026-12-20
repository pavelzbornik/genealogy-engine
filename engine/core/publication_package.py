"""Approved edition packages, written only after the owner approved the exact shared files.

package(out_dir, dest_dir) writes <dest>/<publication_id>-v<edition_version>/ with
  manifest.json      "family-edition" v1: the edition and a hash of each part's manifest
  print/             "genealogy-print-handoff" v1: quote facts and the approved artwork, no names
  reader/            "genealogy-reader-package" v1: the people, chapters and pictures the shared book prints

Nothing is uploaded. The reader holds only what the shared book prints, taken from the shared book model, so
withheld people, their links and hidden dates cannot reach it. No HTML, GEDCOM, report or proof file is packaged.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import __version__ as ENGINE_VERSION
from .publication_approval import approval_status

EDITION_FORMAT = "family-edition"
READER_MAX_PX = 1600
PRINT_FORMAT = "genealogy-print-handoff"
READER_FORMAT = "genealogy-reader-package"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry(base: Path, rel: str, role: str) -> Dict[str, Any]:
    data = (base / rel).read_bytes()
    return {"path": rel, "sha256": _sha(data), "bytes": len(data), "role": role}


def _content_sha(files: List[Dict[str, Any]]) -> str:
    return _sha("".join(f"{f['sha256']}  {f['path']}\n" for f in sorted(files, key=lambda f: f["path"])).encode())


def _write_json(path: Path, data: Any) -> bytes:
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return raw


def strip_image_metadata(data: bytes, suffix: str) -> bytes:
    """Remove EXIF, XMP, IPTC, comments and text chunks without touching the pixels. JPEG and PNG."""
    suffix = suffix.lower()
    if suffix in (".jpg", ".jpeg") and data[:2] == b"\xff\xd8":
        out, i = bytearray(b"\xff\xd8"), 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if marker == 0xDA:                     # start of scan: the rest is image data
                out += data[i:]
                return bytes(out)
            length = int.from_bytes(data[i + 2:i + 4], "big")
            segment = data[i:i + 2 + length]
            if not (0xE1 <= marker <= 0xEF or marker == 0xFE):   # keep APP0 (JFIF) and coding segments
                out += segment
            i += 2 + length
        return bytes(out + data[i:])
    if suffix == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n":
        out, i = bytearray(data[:8]), 8
        while i + 8 <= len(data):
            length = int.from_bytes(data[i:i + 4], "big")
            kind = data[i + 4:i + 8]
            if kind not in (b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"):
                out += data[i:i + 12 + length]
            i += 12 + length
        return bytes(out)
    return data


def _reader_image(path: Path, suffix: str) -> Optional[bytes]:
    """The picture for a family reading site: at most 1600 px on its long edge, without metadata. A larger picture
    is downscaled with ImageMagick; without it the picture is left out rather than passed on too large."""
    import subprocess
    import tempfile
    from .gedcom_package import check_image

    info = check_image(str(path), profile="local")
    if not info.get("width") or not info.get("height"):
        return None
    if max(info["width"], info["height"]) <= READER_MAX_PX:
        return strip_image_metadata(path.read_bytes(), suffix)
    if not shutil.which("magick"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp) / "reader.jpg"
        res = subprocess.run(["magick", str(path), "-strip", "-resize", f"{READER_MAX_PX}x{READER_MAX_PX}>",
                              "-quality", "88", str(dst)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode != 0 or not dst.is_file():
            return None
        return strip_image_metadata(dst.read_bytes(), ".jpg")


def _shared_model(out: Path) -> Any:
    from .book_model import build_book_model
    from .db import connect_db
    con = connect_db(str(out / "work" / "engine.sqlite"), read_only=True)
    try:
        return build_book_model(con, str(out / "work" / "ws"), scope="family", rendition="shared"), con
    except Exception:
        con.close()
        raise


def _tree(model: Any, con: Any) -> Dict[str, Any]:
    printed: Dict[str, Any] = {}
    for group in model.register_groups:
        for entry in group.entries:
            if entry.anchor_id.startswith("p-"):
                printed.setdefault(entry.anchor_id[2:], entry)
    rows = {r["id"]: r for r in con.execute(
        "SELECT id, given_name, surname, sex FROM persons WHERE id IN (%s)" % ",".join("?" * len(printed)),
        list(printed))} if printed else {}
    parents: Dict[str, List[Optional[str]]] = {pid: [None, None] for pid in printed}
    partners: Dict[str, List[str]] = {pid: [] for pid in printed}
    children: Dict[str, List[str]] = {pid: [] for pid in printed}
    for rel in con.execute("SELECT kind, from_person_id, to_person_id FROM relationships ORDER BY id"):
        a, b = rel["from_person_id"], rel["to_person_id"]
        if a not in printed or b not in printed:
            continue
        if rel["kind"] == "parent_child":
            slot = 1 if (rows.get(a) or {})["sex"] == "F" else 0
            if parents[b][slot] is None:
                parents[b][slot] = a
            children[a].append(b)
        elif rel["kind"] == "couple":
            partners[a].append(b)
            partners[b].append(a)
    people = []
    for pid, entry in printed.items():
        row = rows.get(pid)
        person = {"id": pid, "display_name": entry.name, "years_label": entry.vital_line,
                  "sex": (row["sex"] if row else "U") or "U", "parent_ids": parents[pid],
                  "partner_ids": partners[pid], "child_ids": children[pid]}
        if entry.kekule:
            person["ahnentafel"] = entry.kekule
        if entry.kekule == 1:
            person["role"] = "root"
        people.append(person)
    root = next((p["id"] for p in people if p.get("role") == "root"), people[0]["id"] if people else None)
    return {"people": people, "root": root,
            "selection_note": "Only people printed in this edition are listed; others are not included."}


def _stories(model: Any, report: Dict[str, Any], reader: Path, printed: set) -> List[Dict[str, Any]]:
    chapters = []
    for ch in model.chapters:
        for sb in ch.stories:
            if not sb.paragraphs:
                continue
            slug = re.sub(r"[^a-z0-9]+", "-", Path(sb.path).stem.lower()).strip("-") or "story"
            # The chapter is about the focus couple; list them when the shared book prints them.
            people = [pid for pid in (report.get("settings") or {}).get("partners") or [] if pid in printed]
            lines = [f"## {text}" if kind == "h2" else re.sub(r"<[^>]+>", "", text) for kind, text in sb.paragraphs]
            body = "---\ntitle: %s\npeople: [%s]\nbook_pages: []\n---\n\n" % (sb.title, ", ".join(people))
            (reader / "stories").mkdir(exist_ok=True)
            (reader / "stories" / f"{slug}.md").write_text(body + "\n\n".join(lines) + "\n", encoding="utf-8")
            chapters.append({"title": sb.title, "story": slug, "first_page": None, "people": people})
    return chapters


def package(out_dir: Any, dest_dir: Any) -> Dict[str, Any]:
    """Write the approved edition's index, print handoff and reader package. Refuses without a valid approval."""
    out, dest = Path(out_dir), Path(dest_dir)
    status = approval_status(out)
    if not status["valid"]:
        return {"packaged": False, "reason": status["reason"]}
    if not (out / "work" / "engine.sqlite").is_file():
        return {"packaged": False, "reason": "workspace_missing"}
    report = json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))
    saved = json.loads((out / "publish.json").read_text(encoding="utf-8"))
    edition_dir = dest / f"{status['publication_id']}-v{status['edition_version']}"
    if edition_dir.exists():
        shutil.rmtree(edition_dir)
    (edition_dir / "print").mkdir(parents=True)
    (edition_dir / "reader").mkdir()
    approved = status["files"]
    edition = {"rendition": "shared", "publication_id": status["publication_id"],
               "edition_version": status["edition_version"],
               "title": (saved.get("settings") or {}).get("title") or (report.get("settings") or {}).get("title")
               or "Family book", "edition_label": f"Edition {status['edition_version']}",
               "language": (report.get("settings") or {}).get("language", "en"),
               "created_at": status["approved_at"], "approved_at": status["approved_at"],
               "engine_version": ENGINE_VERSION}

    # Print handoff: quote facts and approved artwork only.
    items = []
    book = next((l for l in report["layouts"] if l["id"] == "book"), None)
    if "proof/shared/book-interior.pdf" in approved and book:
        shutil.copyfile(out / "proof/shared/book-interior.pdf", edition_dir / "print/book-interior.pdf")
        shutil.copyfile(out / "proof/shared/book-cover.pdf", edition_dir / "print/book-cover.pdf")
        items.append({"id": "book", "product": "book",
                      "quote": {"trim_mm": book["trim_mm"], "bleed_mm": book.get("bleed_mm", 0),
                                "pages": book["volumes"][0]["interior_pages"], "color": "4/4",
                                "paper_hint": None, "binding_hint": "perfect"},
                      "artwork": [_entry(edition_dir / "print", "book-interior.pdf", "interior"),
                                  _entry(edition_dir / "print", "book-cover.pdf", "cover")]})
    poster = next((l for l in report["layouts"] if l["id"] == "poster" and l.get("trim_mm")), None)
    if "proof/poster.pdf" in approved and poster:
        shutil.copyfile(out / "proof/poster.pdf", edition_dir / "print/poster.pdf")
        items.append({"id": "poster", "product": "poster",
                      "quote": {"trim_mm": poster["trim_mm"], "bleed_mm": poster.get("bleed_mm", 0),
                                "pages": poster.get("sheets", 1), "color": "4/0", "paper_hint": None,
                                "binding_hint": "none"},
                      "artwork": [_entry(edition_dir / "print", "poster.pdf", "poster")]})
    artwork = [a for item in items for a in item["artwork"]]
    print_raw = _write_json(edition_dir / "print/manifest.json", {
        "format": PRINT_FORMAT, "version": 1, "edition": dict(edition, content_sha256=_content_sha(artwork)),
        "items": items})

    # Reader package: what the shared book prints, nothing else.
    reader = edition_dir / "reader"
    model, con = _shared_model(out)
    try:
        tree = _tree(model, con)
    finally:
        con.close()
    printed = {p["id"] for p in tree["people"]}
    _write_json(reader / "tree.json", tree)
    _write_json(reader / "contents.json", {"chapters": _stories(model, report, reader, printed)})
    files = [_entry(reader, "tree.json", "tree"), _entry(reader, "contents.json", "contents")]
    files += [_entry(reader, p.relative_to(reader).as_posix(), "story") for p in sorted((reader / "stories").glob("*.md"))]
    skipped_portraits = 0
    for photo in _printed_photos(out):
        owners = [pid for pid in photo.get("person_ids", []) if pid in printed
                  and not next(p for p in tree["people"] if p["id"] == pid).get("portrait")]
        suffix = Path(photo["path"]).suffix.lower()
        if not owners or suffix not in (".jpg", ".jpeg"):
            continue                               # the reader takes jpg and webp; PNG portraits are left out
        data = _reader_image(Path(photo["path"]), suffix)
        if data is None:
            skipped_portraits += 1
            continue
        rel = f"media/{_sha(data)}.jpg"
        (reader / "media").mkdir(exist_ok=True)
        (reader / rel).write_bytes(data)
        person = next(p for p in tree["people"] if p["id"] == owners[0])
        person["portrait"] = rel
        files.append(_entry(reader, rel, "portrait"))
    _write_json(reader / "tree.json", tree)
    files[0] = _entry(reader, "tree.json", "tree")
    if "proof/shared/book-interior.pdf" in approved:
        shutil.copyfile(out / "proof/shared/book-interior.pdf", reader / "book.pdf")
        files.append(_entry(reader, "book.pdf", "book"))
    if "proof/poster.pdf" in approved:
        shutil.copyfile(out / "proof/poster.pdf", reader / "poster.pdf")
        files.append(_entry(reader, "poster.pdf", "poster"))
    reader_raw = _write_json(reader / "manifest.json", {
        "format": READER_FORMAT, "version": 1, "edition": dict(edition, content_sha256=_content_sha(files)),
        "files": files})

    _write_json(edition_dir / "manifest.json", {
        "format": EDITION_FORMAT, "version": 1, "edition": edition,
        "parts": {"print": {"manifest": "print/manifest.json", "sha256": _sha(print_raw)},
                  "reader": {"manifest": "reader/manifest.json", "sha256": _sha(reader_raw)}}})
    return {"packaged": True, "path": str(edition_dir), "publication_id": status["publication_id"],
            "edition_version": status["edition_version"], "print_items": [i["id"] for i in items],
            "portraits_left_out": skipped_portraits}


def _printed_photos(out: Path) -> List[Dict[str, Any]]:
    from .db import connect_db
    from .publication import _approved_photos
    con = connect_db(str(out / "work" / "engine.sqlite"), read_only=True)
    try:
        photos, _ = _approved_photos(out / "work" / "ws", con)
    finally:
        con.close()
    return photos
