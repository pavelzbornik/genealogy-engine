"""Approved edition packages.

prepare_reader(...)        at proof time, writes the reader files to proof/shared/reader/, so approval binds them
package(out_dir, dest_dir) after approval, writes <dest>/<publication_id>-v<edition_version>/ with
  manifest.json            "family-edition" v1: the edition and a hash of each part's manifest
  print/                   "genealogy-print-handoff" v1: quote facts and the approved artwork, no names
  reader/                  "genealogy-reader-package" v1: the people, chapters and pictures the shared book prints

Every packaged file is a byte-for-byte copy of a file the owner approved. Packaging copies into a temporary folder,
checks each copy against the approval, and only then moves the folder into place. Nothing is uploaded. No HTML,
GEDCOM, report or private proof file is packaged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import __version__ as ENGINE_VERSION
from .publication_approval import approval_status

EDITION_FORMAT = "family-edition"
PRINT_FORMAT = "genealogy-print-handoff"
READER_FORMAT = "genealogy-reader-package"
READER_MAX_PX = 1600
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")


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


# --- images -------------------------------------------------------------------------------------------------------

def _strip_jpeg(data: bytes) -> bytes:
    """Drop APP1-APP15 and COM segments everywhere in the stream. After each SOS header the bytes are scan data,
    including stuffed FF 00 and restart markers, up to the next real marker."""
    out, i, n = bytearray(b"\xff\xd8"), 2, len(data)
    in_scan = False
    while i < n:
        if in_scan:
            j = i
            while j + 1 < n and not (data[j] == 0xFF and data[j + 1] not in (0x00, 0xFF)
                                     and not 0xD0 <= data[j + 1] <= 0xD7):
                j += 1
            if j + 1 >= n:
                out += data[i:]
                break
            out += data[i:j]
            i, in_scan = j, False
            continue
        if data[i] != 0xFF:                          # stray byte between segments: keep it
            out.append(data[i])
            i += 1
            continue
        marker = data[i + 1] if i + 1 < n else 0xD9
        if marker == 0xFF:                           # fill byte
            i += 1
            continue
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            out += data[i:i + 2]
            i += 2
            continue
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if not (0xE1 <= marker <= 0xEF or marker == 0xFE):
            out += data[i:i + 2 + length]
        i += 2 + length
        in_scan = marker == 0xDA
    return bytes(out)


def strip_image_metadata(data: bytes, suffix: str) -> bytes:
    """Remove EXIF, XMP, IPTC, comments and text chunks without touching the pixels. JPEG and PNG."""
    suffix = suffix.lower()
    if suffix in (".jpg", ".jpeg") and data[:2] == b"\xff\xd8":
        return _strip_jpeg(data)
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


def _reader_image(path: Path) -> Optional[bytes]:
    """A JPEG for a family reading site: at most 1600 px on its long edge, without metadata. A larger picture is
    downscaled with ImageMagick; without it the picture is left out rather than passed on too large."""
    import subprocess
    from .gedcom_package import check_image

    info = check_image(str(path), profile="local")
    if info.get("format") != "jpeg" or not info.get("width") or not info.get("height"):
        return None
    if max(info["width"], info["height"]) <= READER_MAX_PX:
        return strip_image_metadata(path.read_bytes(), ".jpg")
    if not shutil.which("magick"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp) / "reader.jpg"
        res = subprocess.run(["magick", str(path), "-strip", "-resize", f"{READER_MAX_PX}x{READER_MAX_PX}>",
                              "-quality", "88", str(dst)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode != 0 or not dst.is_file():
            return None
        return strip_image_metadata(dst.read_bytes(), ".jpg")


# --- reader files, prepared with the proof ------------------------------------------------------------------------

def _plain(text: str) -> str:
    """Story text without link targets, raw URLs or tags: the label stays, the address goes."""
    return _URL.sub("", re.sub(r"<[^>]+>", "", _LINK.sub(r"\1", text))).replace("  ", " ").strip()


def _reader_stories(reader: Path, model: Any, story_people: List[str]) -> Tuple[List[Dict[str, Any]],
                                                                             List[Tuple[Path, str]]]:
    """One Markdown file per story the shared book prints: its lead (as the book prints it) and its paragraphs,
    under a slug that stays unique when two stories share a file name."""
    chapters: List[Dict[str, Any]] = []
    files: List[Tuple[Path, str]] = []
    used: set = set()
    for ch in model.chapters:
        for sb in ch.stories:
            if not sb.paragraphs and not sb.lead:
                continue
            base = re.sub(r"[^a-z0-9]+", "-", Path(sb.path).stem.lower()).strip("-") or "story"
            slug, n = base, 1
            while slug in used:
                n += 1
                slug = f"{base}-{n}"
            used.add(slug)
            title = _plain(sb.title).replace("\n", " ")
            blocks = ([_plain(sb.lead)] if sb.lead else []) + [
                f"## {_plain(text)}" if kind == "h2" else _plain(text) for kind, text in sb.paragraphs]
            (reader / "stories").mkdir(exist_ok=True)
            (reader / "stories" / f"{slug}.md").write_text(
                f"---\ntitle: {title}\npeople: [{', '.join(story_people)}]\nbook_pages: []\n---\n\n"
                + "\n\n".join(blocks) + "\n", encoding="utf-8")
            files.append((reader / "stories" / f"{slug}.md", "reader_story"))
            chapters.append({"title": title, "story": slug, "first_page": None, "people": story_people})
    return chapters, files


def prepare_reader(out: Path, con: Any, ws: Path, edition: str, photos: List[Dict[str, Any]],
                   partners: List[str]) -> List[Tuple[Path, str]]:
    """Write tree.json, contents.json, stories and portraits for the shared book to proof/shared/reader/.
    Everything comes from the shared book model of the selected edition, so it matches the approved PDF."""
    from .book_model import build_book_model, strings_for

    reader = out / "proof" / "shared" / "reader"
    shutil.rmtree(reader, ignore_errors=True)
    reader.mkdir(parents=True)
    model = build_book_model(con, str(ws), scope="family", edition=edition, rendition="shared")
    printed: Dict[str, Any] = {}
    for group in model.register_groups:
        for entry in group.entries:
            if entry.anchor_id.startswith("p-"):
                printed.setdefault(entry.anchor_id[2:], entry)
    ids = list(printed)
    sex = {r["id"]: r["sex"] for r in con.execute(
        "SELECT id, sex FROM persons WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)} if ids else {}
    parents = {pid: [None, None] for pid in ids}
    partner_ids: Dict[str, List[str]] = {pid: [] for pid in ids}
    children: Dict[str, List[str]] = {pid: [] for pid in ids}
    for rel in con.execute("SELECT kind, from_person_id, to_person_id FROM relationships ORDER BY id"):
        a, b = rel["from_person_id"], rel["to_person_id"]
        if a not in printed or b not in printed:
            continue
        if rel["kind"] == "parent_child":
            slot = 1 if sex.get(a) == "F" else 0
            if parents[b][slot] is None:
                parents[b][slot] = a
            children[a].append(b)
        elif rel["kind"] == "couple":
            partner_ids[a].append(b)
            partner_ids[b].append(a)
    people = []
    for pid, entry in printed.items():
        person = {"id": pid, "display_name": entry.name, "years_label": entry.vital_line, "sex": sex.get(pid) or "U",
                  "parent_ids": parents[pid], "partner_ids": partner_ids[pid], "child_ids": children[pid]}
        if entry.kekule:
            person["ahnentafel"] = entry.kekule
        if entry.kekule == 1:
            person["role"] = "root"
        people.append(person)
    files: List[Tuple[Path, str]] = []
    for photo in photos:
        owner = next((p for p in people if p["id"] in (photo.get("person_ids") or []) and not p.get("portrait")), None)
        data = _reader_image(Path(photo["path"])) if owner else None
        if data is None:
            continue
        rel = f"media/{_sha(data)}.jpg"
        (reader / "media").mkdir(exist_ok=True)
        (reader / rel).write_bytes(data)
        owner["portrait"] = rel
        files.append((reader / rel, "reader_portrait"))
    root = next((p["id"] for p in people if p.get("role") == "root"), people[0]["id"] if people else None)
    _write_json(reader / "tree.json", {"people": people, "root": root,
                                       "selection_note": strings_for(model.locale)["selection_note"]})
    chapters, story_files = _reader_stories(reader, model, [pid for pid in partners if pid in printed])
    files += story_files
    _write_json(reader / "contents.json", {"chapters": chapters})
    return [(reader / "tree.json", "reader_tree"), (reader / "contents.json", "reader_contents")] + files


# --- packaging ----------------------------------------------------------------------------------------------------

def package(out_dir: Any, dest_dir: Any) -> Dict[str, Any]:
    """Write the approved edition. Refuses without a valid approval, or when a copy differs from what was approved."""
    out, dest = Path(out_dir), Path(dest_dir)
    status = approval_status(out)
    if not status["valid"]:
        return {"packaged": False, "reason": status["reason"]}
    report = json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))
    approved: Dict[str, str] = status["files"]
    settings = report.get("settings") or {}
    edition = {"rendition": "shared", "publication_id": status["publication_id"],
               "edition_version": status["edition_version"], "title": settings.get("title") or "Family book",
               "edition_label": f"Edition {status['edition_version']}", "language": settings.get("language", "en"),
               "created_at": status["approved_at"], "approved_at": status["approved_at"],
               "engine_version": ENGINE_VERSION}
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / f"{status['publication_id']}-v{status['edition_version']}"
    tmp = Path(tempfile.mkdtemp(prefix=".edition-", dir=str(dest)))
    copies: List[Tuple[str, Path]] = []

    def copy(rel: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out / rel, target)
        copies.append((rel, target))

    try:
        items = []
        book = next((l for l in report["layouts"] if l["id"] == "book"), None)
        if "proof/shared/book-interior.pdf" in approved and book:
            copy("proof/shared/book-interior.pdf", tmp / "print/book-interior.pdf")
            copy("proof/shared/book-cover.pdf", tmp / "print/book-cover.pdf")
            items.append({"id": "book", "product": "book",
                          "quote": {"trim_mm": book["trim_mm"], "bleed_mm": book.get("bleed_mm", 0),
                                    "pages": book["volumes"][0]["interior_pages"], "color": "4/4",
                                    "paper_hint": None, "binding_hint": "perfect"},
                          "artwork": [_entry(tmp / "print", "book-interior.pdf", "interior"),
                                      _entry(tmp / "print", "book-cover.pdf", "cover")]})
        for item in ("poster", "name-poster"):
            poster = next((l for l in report["layouts"] if l["id"] == item and l.get("trim_mm")), None)
            if f"proof/{item}.pdf" in approved and poster:
                copy(f"proof/{item}.pdf", tmp / f"print/{item}.pdf")
                items.append({"id": item, "product": "poster",
                              "quote": {"trim_mm": poster["trim_mm"], "bleed_mm": poster.get("bleed_mm", 0),
                                        "pages": poster.get("sheets", 1), "color": "4/0", "paper_hint": None,
                                        "binding_hint": "none"},
                              "artwork": [_entry(tmp / "print", f"{item}.pdf", "poster")]})

        reader_files: List[Dict[str, Any]] = []
        roles = {"tree.json": "tree", "contents.json": "contents"}
        for rel in sorted(r for r in approved if r.startswith("proof/shared/reader/")):
            inner = rel[len("proof/shared/reader/"):]
            copy(rel, tmp / "reader" / inner)
            role = roles.get(inner) or ("story" if inner.startswith("stories/") else "portrait")
            reader_files.append(_entry(tmp / "reader", inner, role))
        if "proof/shared/book-interior.pdf" in approved:
            copy("proof/shared/book-interior.pdf", tmp / "reader/book.pdf")
            reader_files.append(_entry(tmp / "reader", "book.pdf", "book"))
        for name, role in (("poster.pdf", "poster"), ("name-poster.pdf", "name_poster"), ("who-is-who.pdf", "name_list")):
            if f"proof/{name}" in approved:
                copy(f"proof/{name}", tmp / "reader" / name)
                reader_files.append(_entry(tmp / "reader", name, role))

        # Every packaged byte must be the byte the owner approved.
        for rel, target in copies:
            if _sha(target.read_bytes()) != approved[rel]:
                shutil.rmtree(tmp, ignore_errors=True)
                return {"packaged": False, "reason": "files_changed"}

        artwork = [a for item in items for a in item["artwork"]]
        print_raw = _write_json(tmp / "print/manifest.json", {
            "format": PRINT_FORMAT, "version": 1, "edition": dict(edition, content_sha256=_content_sha(artwork)),
            "items": items})
        reader_raw = _write_json(tmp / "reader/manifest.json", {
            "format": READER_FORMAT, "version": 1, "edition": dict(edition, content_sha256=_content_sha(reader_files)),
            "files": reader_files})
        _write_json(tmp / "manifest.json", {
            "format": EDITION_FORMAT, "version": 1, "edition": edition,
            "parts": {"print": {"manifest": "print/manifest.json", "sha256": _sha(print_raw)},
                      "reader": {"manifest": "reader/manifest.json", "sha256": _sha(reader_raw)}}})
        if final.exists():
            shutil.rmtree(final)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    portraits = sum(1 for f in reader_files if f["role"] == "portrait")
    return {"packaged": True, "path": str(final), "publication_id": status["publication_id"],
            "edition_version": status["edition_version"], "print_items": [i["id"] for i in items],
            "portraits": portraits}
