"""publication.json version 1: the optional author file in a publishing package.

The package reader (open_package and account, import layer) finds the GEDCOM and builds the inventory. This module
checks the author's declarations against that inventory and resolves them into plain arguments for the importer and
the book. It reads no GEDCOM itself.

An inventory is a dict:
    gedcom        root-relative path of the package's only GEDCOM
    files         every regular file in the package, root-relative, "/" separated
    individuals   set of INDI xrefs
    families      set of FAM xrefs
    gedcom_media  set of root-relative paths of local files the GEDCOM's media records reference

A refusal is {"field", "reason", "message"}. Lists of refusals keep the order of the published checks, so the first
one is the one to show.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

FORMAT = "genealogy-publication-input"
VERSION = 1
LANGUAGES = ("cs", "fr", "en")
RIGHTS = ("permitted", "review_required", "withheld")
KINDS = ("photo", "illustration", "document")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
KNOWN_FIELDS = {"format", "version", "tree", "audience", "language", "title", "focus", "chapters", "media", "example"}
MAX_CHAPTER_BYTES = 1024 * 1024
MAX_TITLE = 120

_UNSAFE_MARKDOWN = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>|!\[[^\]]*\]\([^)]*\)")


def _refusal(field: str, reason: str, message: str) -> Dict[str, str]:
    return {"field": field, "reason": reason, "message": message}


def _check_chapter_file(field: str, rel: Any, inventory: Dict[str, Any], root: Optional[Path]) -> Optional[Dict[str, str]]:
    if not isinstance(rel, str) or not rel.startswith("stories/") or not rel.endswith(".md"):
        return _refusal(field, "not_under_stories", "A chapter must be a Markdown file under stories/.")
    if rel not in inventory["files"]:
        return _refusal(field, "missing_file", f"{rel} is missing from the package.")
    if root is None:
        return None
    data = (root / rel).read_bytes()
    if len(data) > MAX_CHAPTER_BYTES:
        return _refusal(field, "chapter_too_large", f"{rel} is larger than 1 MB.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return _refusal(field, "markdown_not_utf8", f"{rel} is not UTF-8 text. Save it as UTF-8.")
    if _UNSAFE_MARKDOWN.search(text):
        return _refusal(field, "markdown_unsafe",
                        f"{rel} contains HTML or an embedded image. Use plain Markdown and add pictures as media.")
    return None


PLACEMENT_KEYS = {"file", "section", "paragraph"}


def _chapter_sections(root: Path, rel: Any) -> Optional[Dict[Optional[str], int]]:
    """Paragraph counts per second-level section of a chapter, as the book splits it. None = before any section."""
    from .story_markdown import atx_heading, story_blocks

    if not isinstance(rel, str) or not (root / rel).is_file():
        return None
    try:
        body = (root / rel).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None
    if body.startswith("---"):
        parts = body.split("---", 2)
        body = parts[2] if len(parts) == 3 else body
    counts: Dict[Optional[str], int] = {None: 0}
    current: Optional[str] = None
    seen_text = False
    for block in story_blocks(body):
        heading = atx_heading(block) if "\n" not in block else None
        if heading:
            if heading[0] == 1 and not seen_text and current is None:
                continue                                  # the chapter title
            current = heading[1]
            counts.setdefault(current, 0)
            continue
        if block.strip():
            seen_text = True
            counts[current] = counts.get(current, 0) + 1
    return counts


def _check_placement(spot: str, item: Dict[str, Any], sections: Dict[Optional[str], int]) -> List[Dict[str, str]]:
    section = item.get("section")
    if section is not None and not isinstance(section, str):
        return [_refusal(f"{spot}.section", "placement_invalid", "A section must be the text of a heading.")]
    if section is not None and section not in sections:
        return [_refusal(f"{spot}.section", "section_unknown",
                         f'The chapter has no section headed "{section}".')]
    paragraph = item.get("paragraph")
    if paragraph is not None:
        count = sections.get(section, 0)
        if not isinstance(paragraph, int) or isinstance(paragraph, bool) or not 1 <= paragraph <= count:
            where = f'section "{section}"' if section is not None else "the opening of the chapter"
            return [_refusal(f"{spot}.paragraph", "paragraph_out_of_range",
                             f"{where} has {count} paragraph{'s' if count != 1 else ''}; choose 1 to {count}.")]
    return []


def _known(value: Any, known: Any) -> bool:
    """True when value is text naming one of `known`; any other JSON value is simply unknown."""
    return isinstance(value, str) and value in known


def validate_manifest(manifest: Any, inventory: Dict[str, Any], root: Optional[Path] = None) -> List[Dict[str, str]]:
    """Check publication.json against the inventory. `root` is the unpacked package, used to read chapter files."""
    if not isinstance(manifest, dict):
        return [_refusal("", "manifest_invalid", "publication.json must be a JSON object.")]
    out: List[Dict[str, str]] = []
    if manifest.get("format") != FORMAT:
        out.append(_refusal("format", "format_unsupported", f'"format" must be "{FORMAT}".'))
        return out
    version = manifest.get("version")
    if not (isinstance(version, int) and not isinstance(version, bool) and version == VERSION):
        out.append(_refusal("version", "version_unsupported",
                            "This publication.json version is not supported. Version 1 is."))
        return out
    if manifest.get("tree") != inventory["gedcom"]:
        out.append(_refusal("tree", "tree_mismatch", f'"tree" must name the package\'s GEDCOM, {inventory["gedcom"]}.'))
    if manifest.get("audience") != "private-draft":
        out.append(_refusal("audience", "audience_invalid",
                            '"audience" must be "private-draft". Sharing is decided after the proof, not in the file.'))
    language = manifest.get("language")
    if language is not None and language not in LANGUAGES:
        out.append(_refusal("language", "language_unsupported", '"language" must be cs, fr or en.'))
    title = manifest.get("title")
    if title is not None and (not isinstance(title, str) or len(title) > MAX_TITLE):
        out.append(_refusal("title", "title_invalid", "The title must be text of at most 120 characters."))
    if "example" in manifest and not isinstance(manifest["example"], bool):
        out.append(_refusal("example", "example_invalid", '"example" must be true or false.'))
    focus = manifest.get("focus")
    if focus is not None:
        ok = (isinstance(focus, dict) and len(focus) == 1
              and (_known(focus.get("family"), inventory["families"])
                   or _known(focus.get("person"), inventory["individuals"])))
        if not ok:
            out.append(_refusal("focus", "focus_unknown", "The focus must name one family or one person in the tree."))

    media = manifest.get("media", [])
    chapters = manifest.get("chapters", [])
    if not isinstance(chapters, list):
        out.append(_refusal("chapters", "chapters_invalid", '"chapters" must be a list.'))
        chapters = []
    media_files = [m.get("file") for m in media if isinstance(m, dict)] if isinstance(media, list) else []

    illustrated = set()
    for i, chapter in enumerate(chapters):
        field = f"chapters[{i}]"
        if not isinstance(chapter, dict):
            out.append(_refusal(field, "chapter_invalid", "Each chapter must be an object."))
            continue
        refusal = _check_chapter_file(f"{field}.file", chapter.get("file"), inventory, root)
        if refusal:
            out.append(refusal)
        if "family" not in chapter:
            out.append(_refusal(f"{field}.family", "family_required", "Each chapter needs the family it is about."))
        elif not _known(chapter["family"], inventory["families"]):
            out.append(_refusal(f"{field}.family", "family_unknown", f'{chapter["family"]} is not a family in the tree.'))
        sections = _chapter_sections(root, chapter.get("file")) if root is not None else None
        illustrations = chapter.get("illustrations") or []
        if not isinstance(illustrations, list):
            out.append(_refusal(f"{field}.illustrations", "illustrations_invalid", '"illustrations" must be a list.'))
            illustrations = []
        for j, item in enumerate(illustrations):
            spot = f"{field}.illustrations[{j}]"
            if isinstance(item, dict) and set(item) - PLACEMENT_KEYS:
                out.append(_refusal(spot, "placement_invalid",
                                    "A placement takes only file, section and paragraph."))
                continue
            path = item.get("file") if isinstance(item, dict) else item
            if path not in media_files:
                out.append(_refusal(spot, "illustration_undeclared", f"{path} is not declared in media."))
                continue
            illustrated.add(path)
            if isinstance(item, dict) and sections is not None:
                out.extend(_check_placement(spot, item, sections))

    if not isinstance(media, list):
        out.append(_refusal("media", "media_invalid", '"media" must be a list.'))
        media = []
    seen = set()
    for i, entry in enumerate(media):
        field = f"media[{i}]"
        if not isinstance(entry, dict):
            out.append(_refusal(field, "media_invalid", "Each media entry must be an object."))
            continue
        rel = entry.get("file")
        if not isinstance(rel, str) or rel not in inventory["files"]:
            out.append(_refusal(f"{field}.file", "missing_file", f"{rel} is missing from the package."))
            continue
        if not rel.lower().endswith(IMAGE_SUFFIXES):
            out.append(_refusal(f"{field}.file", "unsupported_format", "Pictures must be JPEG, PNG or WebP."))
        if rel in seen:
            out.append(_refusal(f"{field}.file", "duplicate_file", f"{rel} is declared twice."))
        seen.add(rel)
        if rel not in inventory["gedcom_media"] and not rel.startswith("media/"):
            out.append(_refusal(f"{field}.file", "not_under_media", "An added picture must be under media/."))
        if "kind" in entry and entry["kind"] not in KINDS:
            out.append(_refusal(f"{field}.kind", "kind_invalid", '"kind" must be photo, illustration or document.'))
        if "rights" in entry and entry["rights"] not in RIGHTS:
            out.append(_refusal(f"{field}.rights", "rights_invalid",
                                '"rights" must be permitted, review_required or withheld.'))
        if "person" in entry and not _known(entry["person"], inventory["individuals"]):
            out.append(_refusal(f"{field}.person", "person_unknown", f'{entry["person"]} is not a person in the tree.'))
        elif "person" not in entry and rel not in inventory["gedcom_media"] and rel not in illustrated:
            out.append(_refusal(field, "media_unplaced",
                                f"{rel} is not shown anywhere. Attach it to a person or a chapter."))
    return out


def check_assignment(inventory: Dict[str, Any], manifest: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Every file must be the GEDCOM, publication.json, an image the GEDCOM references, or declared in the manifest."""
    allowed = {inventory["gedcom"]} | set(inventory["gedcom_media"])
    if manifest:
        allowed.add("publication.json")
        for key in ("chapters", "media"):
            entries = manifest.get(key)
            if isinstance(entries, list):   # malformed declarations are refused by validate_manifest, not here
                allowed |= {e.get("file") for e in entries if isinstance(e, dict)}
    return [_refusal(rel, "unassigned",
                     f"{rel} is not used by the family tree or publication.json. "
                     "Send the tree alone, or link the pictures and paste the story in the selection screen.")
            for rel in inventory["files"] if rel not in allowed]


def resolve_manifest(manifest: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Turn a checked manifest into the settings the publisher passes on."""
    manifest = manifest or {}
    chapters = []
    for n, c in enumerate(manifest.get("chapters") or [], 1):
        placements = [{"file": i, "section": None, "paragraph": None} if isinstance(i, str)
                      else {"file": i["file"], "section": i.get("section"), "paragraph": i.get("paragraph")}
                      for i in c.get("illustrations") or []]
        chapters.append({"name": f"chapter-{n}", "file": c["file"], "title": c.get("title"), "family": c.get("family"),
                         "illustrations": [p["file"] for p in placements], "placements": placements})
    by_rights: Dict[str, List[Dict[str, Any]]] = {r: [] for r in RIGHTS}
    for entry in manifest.get("media") or []:
        item = {"file": entry["file"], "caption": entry.get("caption", ""), "kind": entry.get("kind", "photo"),
                "rights": entry.get("rights", "review_required"), "person": entry.get("person")}
        by_rights[item["rights"]].append(item)
    return {
        "title": manifest.get("title"),
        "language": manifest.get("language", "en"),
        "focus": manifest.get("focus"),
        "chapters": chapters,
        "permitted": by_rights["permitted"],
        "review_required": by_rights["review_required"],
        "withheld": by_rights["withheld"],
        "example": bool(manifest.get("example", False)),
        "unknown_fields": sorted(k for k in manifest if k not in KNOWN_FIELDS),
    }


