"""Read-only accounting of a GEDCOM input: what it holds, what the importer keeps and what it cannot use.

`account(package, profile)` decodes the tree, checks its structure and version, resolves every media link,
checks the linked photos offline, and returns one JSON-serialisable report (schema 1). Every line of the tree
is either consumed by the importer or reported under its tag path, so nothing is dropped without a trace.
`redact(report)` keeps counts and reason codes only, for any channel that must not carry family details.

The consumption rules below describe the importer as it is. A tag moves from "reported" to "consumed" in the
same change that teaches the importer to keep it.

See docs/superpowers/specs/2026-12-19-gedcom-source-media-fidelity-design.md.
"""
from __future__ import annotations

import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from . import gedcom_package as gp
from .gedcom_package import Package, check_image

SCHEMA = 1
PROFILES = ("publication", "local")
CATEGORIES = ("sources", "citations", "media", "notes", "other")

_LINE_RE = re.compile(r"^\s*(\d+)\s+(?:(@[^@\s]+@)\s+)?([A-Za-z0-9_]+)(?:\s(.*))?$")
_POINTER_RE = re.compile(r"^@[^@\s]+@$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]+:")

INDI_EVENTS = {"BIRT", "CHR", "BAPM", "DEAT", "BURI", "RESI"}
FAM_EVENTS = {"MARR", "DIV"}
VITAL = {"BIRT", "CHR", "BAPM", "DEAT", "BURI"}
MAX_LEVEL = 99   # GEDCOM levels have at most two digits
FIX_TREE_ALONE = "Replace the damaged file, or retry with the tree alone."


@dataclass
class Node:
    level: int
    xref: Optional[str]
    tag: str
    value: str
    line: int
    parent: Optional["Node"] = None
    children: List["Node"] = field(default_factory=list)
    consumed: bool = False

    @property
    def path(self) -> Tuple[str, ...]:
        tags: List[str] = []
        node: Optional[Node] = self
        while node is not None:
            tags.append(node.tag)
            node = node.parent
        return tuple(reversed(tags))

    @property
    def record(self) -> "Node":
        node = self
        while node.parent is not None:
            node = node.parent
        return node

    @property
    def pointer(self) -> Optional[str]:
        return self.value if _POINTER_RE.match(self.value or "") else None


# --- Decoding ---------------------------------------------------------------------------------------------

def import_text(raw: bytes) -> Tuple[str, str]:
    """The text the importer reads: UTF-16 when a byte order mark says so, else UTF-8, else Latin-1."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "UTF-16"
        except UnicodeDecodeError:
            return raw.decode("latin-1"), "LATIN-1"
    try:
        return raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "LATIN-1"


def decode_gedcom(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    """Decode a tree as the importer does, and say whether that matches its byte order mark and declared CHAR.

    `problem` is "charset_unsupported" when the declaration and the bytes disagree, or the declared set is one the
    engine does not decode (ANSEL ...), and "charset_missing" when there is no CHAR line."""
    text, used = import_text(raw)
    head_end = re.search(r"(?m)^\s*0\s", text[1:])   # the header runs to the next level-0 record
    header = text[: head_end.start() + 1] if head_end else text
    m = re.search(r"(?m)^\s*1\s+CHAR\s+(\S+)", header)
    declared = m.group(1) if m else None
    want = (declared or "").upper().replace("-", "")
    info: Dict[str, Any] = {"declared": declared, "charset": used, "problem": None}
    if used == "LATIN-1":
        ok = False
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        ok = want in ("", "UNICODE", "UTF16")
    elif raw.startswith(b"\xef\xbb\xbf"):
        ok = want in ("", "UTF8")
    elif want == "ASCII":
        ok = all(b < 0x80 for b in raw)
        info["charset"] = "ASCII" if ok else used
    else:
        ok = want in ("", "UTF8")
    if not ok:
        info["problem"] = "charset_unsupported"
    elif not declared:
        info["problem"] = "charset_missing"
    return text, info


# --- Parsing ----------------------------------------------------------------------------------------------

@dataclass
class Parsed:
    records: List[Node]
    total_lines: int
    unparsed: List[int]
    jumps: List[int]


def parse_lines(text: str) -> Parsed:
    records: List[Node] = []
    stack: List[Node] = []
    unparsed: List[int] = []
    jumps: List[int] = []
    total = 0
    for no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        total += 1
        m = _LINE_RE.match(raw)
        if not m:
            unparsed.append(no)
            continue
        level = int(m.group(1))
        if level > MAX_LEVEL:
            unparsed.append(no)
            continue
        node = Node(level, m.group(2), m.group(3), (m.group(4) or "").strip(), no)
        if level == 0:
            records.append(node)
            stack = [node]
            continue
        if not stack:
            unparsed.append(no)
            continue
        if level > stack[-1].level + 1:
            jumps.append(no)
        while stack and stack[-1].level >= level:
            stack.pop()
        if not stack:
            unparsed.append(no)
            continue
        node.parent = stack[-1]
        stack[-1].children.append(node)
        stack.append(node)
    return Parsed(records, total, unparsed, jumps)


# --- What the importer keeps ------------------------------------------------------------------------------

def _name_parts(value: str) -> Tuple[str, str]:
    """Given name and surname exactly as the importer splits them."""
    from .import_gedcom import _split_ged_name
    return _split_ged_name(value)


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _last(node: Node, tag: str, nonempty: bool = False) -> Optional[Node]:
    found = None
    for c in node.children:
        if c.tag == tag and (c.value or not nonempty):
            found = c
    return found


def kept_nodes(records: List[Node]) -> Set[int]:
    """Ids of the nodes whose content the importer keeps, following import_gedcom line by line.

    A record the importer reads twice keeps only its last copy; a family event needs both partners; an event
    needs a date, a place or (for an occupation) a value; FAMC/FAMS count when the family lists the person back."""
    kept: Set[int] = set()
    last: Dict[Tuple[str, str], Node] = {}
    for r in records:
        if r.xref and r.tag in ("INDI", "FAM"):
            last[(r.tag, r.xref)] = r
    indis = {x for t, x in last if t == "INDI"}

    def partner(fam: Node, tag: str) -> Optional[Node]:
        node = _last(fam, tag, nonempty=True)
        return node if node is not None and node.pointer in indis else None

    def keep(node: Optional[Node]) -> None:
        if node is not None:
            kept.add(id(node))

    for r in records:
        if r.tag == "TRLR":
            keep(r)
        elif r.tag == "HEAD":
            keep(r)
            for c in r.children:
                if c.tag in ("GEDC", "SOUR", "CHAR"):
                    keep(c)
                    for g in c.children:
                        if (c.tag, g.tag) in (("GEDC", "VERS"), ("GEDC", "FORM"), ("SOUR", "VERS"), ("SOUR", "NAME")):
                            keep(g)
        elif r.tag == "INDI" and r.xref and last.get(("INDI", r.xref)) is r:
            keep(r)
            name_seen = False
            has_note = False
            for c in r.children:
                if c.tag == "NAME" and not name_seen and any(_name_parts(c.value)):
                    name_seen = True
                    keep(c)
                    given, surname = _name_parts(c.value)
                    for g in c.children:
                        if (g.tag == "GIVN" and _same(g.value, given)) or (g.tag == "SURN" and _same(g.value, surname)):
                            keep(g)   # repeats part of the NAME value the importer reads
                elif c.tag == "SEX" and c.value in ("M", "F", "U"):
                    keep(c)
                elif c.tag == "NOTE" and c.pointer is None and (c.value or has_note):
                    has_note = True
                    keep(c)
                    for g in c.children:
                        if g.tag in ("CONT", "CONC"):
                            keep(g)
                elif c.tag in ("FAMC", "FAMS"):
                    fam = last.get(("FAM", c.value))
                    if fam is not None:
                        if c.tag == "FAMC":
                            linked = any(ch.pointer == r.xref for ch in fam.children if ch.tag == "CHIL") and \
                                (partner(fam, "HUSB") is not None or partner(fam, "WIFE") is not None)
                        else:
                            linked = any(p is not None and p.pointer == r.xref
                                         for p in (partner(fam, "HUSB"), partner(fam, "WIFE")))
                        if linked:
                            keep(c)
                elif c.tag in INDI_EVENTS or c.tag == "OCCU":
                    date, place = _last(c, "DATE", True), _last(c, "PLAC", True)
                    detail = c.tag == "OCCU" and bool(c.value)
                    if date is None and place is None and not detail:
                        if c.tag in ("DEAT", "BURI"):
                            keep(c)   # still marks the person as dead
                        continue
                    keep(c)
                    keep(date)
                    keep(place)
                    note = _last(c, "NOTE", True)
                    if note is not None and note.pointer is None and not detail:
                        keep(note)
        elif r.tag == "FAM" and r.xref and last.get(("FAM", r.xref)) is r:
            keep(r)
            husb, wife = partner(r, "HUSB"), partner(r, "WIFE")
            keep(husb)
            keep(wife)
            for c in r.children:
                if c.tag == "CHIL" and c.pointer in indis and (husb or wife):
                    keep(c)
                elif c.tag in FAM_EVENTS and husb and wife:
                    date, place = _last(c, "DATE", True), _last(c, "PLAC", True)
                    if date is not None or place is not None:
                        keep(c)
                        keep(date)
                        keep(place)
    return kept


# --- Path resolution --------------------------------------------------------------------------------------

def resolve_path(package: Package, value: Optional[str], base: str = "root") -> Dict[str, Any]:
    """Resolve a media path inside the package without touching the network or anything outside it.

    `base="gedcom"` resolves relative to the tree's folder (GEDCOM FILE values); `base="root"` relative to the
    package root (manifest paths). Returns {"outcome", "path", "normalised"}; `path` is root-relative.
    """
    def out(outcome: str, path: Optional[str] = None, normalised: bool = False) -> Dict[str, Any]:
        return {"outcome": outcome, "path": path, "normalised": normalised}

    v = (value or "").strip()
    if not v:
        return out("missing_file")
    if _SCHEME_RE.match(v):
        return out("remote_not_fetched")
    normalised = "\\" in v
    v = v.replace("\\", "/")
    if v.startswith("/") or re.match(r"^[A-Za-z]:", v):
        return out("unsafe_path", normalised=normalised)
    base_dir = posixpath.dirname(package.gedcom or "") if base == "gedcom" else ""
    joined = posixpath.normpath(posixpath.join(base_dir, v))
    if joined == ".." or joined.startswith("../"):
        return out("unsafe_path", normalised=normalised)
    if package.root is None:
        return out("missing_file", normalised=normalised)
    files = [e.path for e in package.entries if e.kind == "file"]
    if joined in files:
        return out("present", joined, normalised)
    folded = gp._fold(joined)
    matches = [f for f in files if gp._fold(f) == folded]
    if len(matches) == 1:
        return out("present", matches[0], True)
    if len(matches) > 1:
        return out("ambiguous_path", normalised=normalised)
    return out("missing_file", joined, normalised)


# --- The report -------------------------------------------------------------------------------------------

class _Tally:
    def __init__(self) -> None:
        self.cats = {c: {"read": 0, "mapped": 0, "skipped": 0, "flagged": 0} for c in CATEGORIES}
        self.issues: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def add(self, category: str, kind: str, reason: Optional[str], ref: Optional[str]) -> None:
        if category in self.cats:
            self.cats[category]["read"] += 1
            self.cats[category][kind] += 1
        if reason:
            self.note(category, reason, ref)

    def note(self, category: str, reason: str, ref: Optional[str], count: int = 1) -> None:
        item = self.issues.setdefault((category, reason), {"category": category, "reason": reason,
                                                           "refs": set(), "count": 0})
        item["count"] += count
        if ref:
            item["refs"].add(ref)

    def issue_list(self) -> List[Dict[str, Any]]:
        return [{**v, "refs": sorted(v["refs"])} for _, v in sorted(self.issues.items())]


def _refusal(code: str, message: str, correction: str = "", entry: Optional[str] = None,
             line: Optional[int] = None) -> Dict[str, Any]:
    return gp.Refusal(code, message, correction, entry, line).as_dict()


def account(package: Package, profile: str = "publication", decoder=None) -> Dict[str, Any]:
    """Account for one opened input. Read-only; `profile` is "publication" (strict, default) or "local"."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}")
    strict = profile == "publication"
    tally = _Tally()
    refusals: List[Dict[str, Any]] = [r.as_dict() for r in package.refusals]
    files = sorted(e.path for e in package.entries if e.kind == "file")
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "profile": profile,
        "verdict": "accepted",
        "refusals": refusals,
        "input": {"kind": package.input_kind, "gedcom": package.gedcom, "version": None, "charset": None,
                  "charset_declared": None, "bytes": package.input_bytes,
                  "selection_digest": package.selection_digest, "tree_candidates": list(package.tree_candidates)},
        "lines": {"total": 0, "consumed": 0, "reported": 0},
        "categories": tally.cats,
        "issues": [],
        "unsupported": [],
        "inventory": {"gedcom": package.gedcom, "files": files, "individuals": [], "families": [],
                      "media_links": [], "entries": [], "unassigned": 0},
    }

    def finish() -> Dict[str, Any]:
        report["issues"] = tally.issue_list()
        report["verdict"] = "refused" if refusals else "accepted"
        return report

    if refusals:
        return finish()
    if strict and package.input_kind == "folder":
        refusals.append(_refusal("input_unsupported", "A folder cannot be published as it is.",
                                 "Choose the .ged file, or a ZIP of the tree and its photos."))
        return finish()
    if strict and package.input_bytes > gp.PUBLICATION_MAX_INPUT:
        refusals.append(_refusal("archive_limit",
                                 f"The selected file is larger than {gp.PUBLICATION_MAX_INPUT // (1024 * 1024)} MB.",
                                 "Export the tree without photos, or choose fewer photos."))
        return finish()

    with open(package.gedcom_path, "rb") as f:   # type: ignore[arg-type]
        raw = f.read()
    text, enc = decode_gedcom(raw)
    report["input"].update(charset=enc["charset"], charset_declared=enc["declared"])
    if enc["problem"] == "charset_unsupported":
        if strict:
            refusals.append(_refusal("charset_unsupported", "The tree's character encoding is not supported.",
                                     "Export the tree again with UTF-8 encoding."))
            return finish()
        tally.note("tree", "charset_unsupported", None)
    elif enc["problem"] == "charset_missing":
        tally.note("tree", "charset_missing", None)

    parsed = parse_lines(text)
    records = parsed.records
    by_xref: Dict[str, Node] = {}
    structure: List[Tuple[Optional[int], str]] = []
    for no in parsed.unparsed:
        structure.append((no, "A line cannot be read."))
    for no in parsed.jumps:
        structure.append((no, "A line skips a level."))
    for rec in records:
        if rec.xref:
            if rec.xref in by_xref:
                structure.append((rec.line, f"The record {rec.xref} appears twice."))
            else:
                by_xref[rec.xref] = rec
    head = records[0] if records and records[0].tag == "HEAD" else None
    version = None
    if head is None:
        structure.append((records[0].line if records else None, "The tree does not start with a header."))
    else:
        gedc = next((c for c in head.children if c.tag == "GEDC"), None)
        vers = next((c for c in gedc.children if c.tag == "VERS"), None) if gedc else None
        version = vers.value if vers else None
        if not version:
            structure.append((head.line, "The header does not give the GEDCOM version."))
    if not records or records[-1].tag != "TRLR":
        structure.append((None, "The tree has no end record (TRLR); the file may be cut short."))
    usable = any(r.tag == "INDI" and any((c.tag == "NAME" and c.value.strip("/ ")) or c.tag in VITAL
                                         for c in r.children) for r in records)
    if not usable:
        structure.append((None, "The tree holds no usable person."))
    report["input"]["version"] = version
    structure.sort(key=lambda s: (s[0] is None, s[0] or 0))
    if structure:
        if strict:
            no, msg = structure[0]
            refusals.append(_refusal("structure_invalid", msg, "Export the tree again from your genealogy program.",
                                     line=no))
        else:
            tally.note("tree", "structure_invalid", None, len(structure))
    if version and not refusals:
        if strict and version != "5.5.1":
            refusals.append(_refusal("version_unsupported", f"GEDCOM {version} is not supported for publication.",
                                     gp.FIX_VERSION if version.startswith("7") else
                                     "Export GEDCOM 5.5.1 from your genealogy program."))
        elif not strict and version not in ("5.5", "5.5.1"):
            tally.note("tree", "version_unsupported", None)

    # Mark what the importer keeps, then group the rest by the first line its parent kept.
    kept = kept_nodes(records)
    consumed = 0
    reported_roots: List[Node] = []
    todo: List[Tuple[Node, bool]] = [(rec, True) for rec in reversed(records)]
    while todo:   # iterative, so no nesting depth can exhaust the stack
        node, parent_kept = todo.pop()
        node.consumed = parent_kept and id(node) in kept
        if node.consumed:
            consumed += 1
        elif parent_kept:
            reported_roots.append(node)
        todo.extend((child, node.consumed) for child in reversed(node.children))
    reported_roots.sort(key=lambda n: n.line)
    report["lines"] = {"total": parsed.total_lines, "consumed": consumed, "reported": parsed.total_lines - consumed}

    unsupported: Dict[str, Dict[str, Any]] = {}
    for node in reported_roots:
        key = ".".join(node.path)
        item = unsupported.setdefault(key, {"path": key, "count": 0, "refs": set()})
        item["count"] += 1
        if node.record.xref:
            item["refs"].add(node.record.xref)
    report["unsupported"] = [{**v, "refs": sorted(v["refs"])} for _, v in sorted(unsupported.items())]

    # Categories that do not depend on the photo checks.
    def walk_all(node: Node):
        todo = [node]
        while todo:
            current = todo.pop()
            yield current
            todo.extend(reversed(current.children))

    media_nodes: List[Node] = []
    for rec in records:
        if rec.tag == "SOUR" and rec.level == 0:
            tally.add("sources", "flagged", "unsupported_tag", rec.xref)
        if rec.tag == "HEAD":
            continue
        for node in walk_all(rec):
            if node.level == 0:
                continue
            ptr = node.pointer
            if node.tag == "SOUR":
                missing = ptr is not None and (ptr not in by_xref or by_xref[ptr].tag != "SOUR")
                tally.add("citations", "flagged", "unresolved_xref" if missing else "unsupported_tag", rec.xref)
            elif node.tag == "NOTE" and ptr is not None:
                missing = ptr not in by_xref or by_xref[ptr].tag != "NOTE"
                tally.add("notes", "flagged", "unresolved_xref" if missing else "unsupported_tag", rec.xref)
            elif node.tag == "OBJE":
                media_nodes.append(node)
            elif node.tag in ("FAMC", "FAMS", "HUSB", "WIFE", "CHIL") and node.level == 1 and ptr:
                want = "FAM" if node.tag in ("FAMC", "FAMS") else "INDI"
                if ptr not in by_xref or by_xref[ptr].tag != want:
                    tally.note("tree", "unresolved_xref", rec.xref)
    for node in reported_roots:
        tag = node.tag
        if node.level == 0 and tag in ("SOUR", "NOTE", "OBJE"):
            continue
        if tag in ("SOUR", "OBJE") or (tag == "NOTE" and node.pointer):
            continue
        tally.add("other", "flagged", "unsupported_tag", node.record.xref)

    # Media links: one per FILE line, owners merged across pointers to one OBJE record.
    owners_of: Dict[str, Set[str]] = defaultdict(set)
    for node in media_nodes:
        ptr = node.pointer
        if ptr is not None:
            if ptr in by_xref and by_xref[ptr].tag == "OBJE":
                owners_of[ptr].add(node.record.xref or "")
            else:
                tally.add("media", "flagged", "unresolved_xref", node.record.xref)
    links: List[Dict[str, Any]] = []
    file_lines: List[Tuple[Node, List[str], Optional[str]]] = []
    for node in media_nodes:
        if node.pointer is None:
            for f in (c for c in node.children if c.tag == "FILE"):
                file_lines.append((f, [node.record.xref] if node.record.xref else [], None))
    for rec in records:
        if rec.tag == "OBJE" and rec.xref:
            for f in (c for c in rec.children if c.tag == "FILE"):
                file_lines.append((f, sorted(o for o in owners_of.get(rec.xref, ()) if o), rec.xref))
    file_lines.sort(key=lambda t: t[0].line)
    for f, refs, record in file_lines:
        res = resolve_path(package, f.value, base="gedcom")
        links.append({"refs": refs, "record": record, "value": f.value,
                      "path": res["path"] if res["outcome"] in ("present", "missing_file") else None,
                      "outcome": res["outcome"], "normalised": res["normalised"]})

    images: Dict[str, Dict[str, Any]] = {}
    counted: Set[str] = set()
    for link in links:
        key = ("file:" + link["path"]) if link["outcome"] == "present" else ("value:" + gp._fold(link["value"]))
        owner = link["refs"][0] if link["refs"] else link["record"]
        if key in counted:
            continue
        counted.add(key)
        if link["outcome"] != "present":
            tally.add("media", "flagged", link["outcome"], owner)
            continue
        path = link["path"]
        if path not in images:
            images[path] = check_image(_abs(package, path), profile=profile, decoder=decoder)
        status = images[path]["status"]
        if status == "ok":
            tally.add("media", "skipped", "not_approved", owner)
            continue
        tally.add("media", "flagged", status, owner)
        if strict:
            refusals.append(_refusal(status, str(images[path].get("message") or "The photo cannot be used."),
                                     FIX_TREE_ALONE if status == "unsupported_format" else gp.FIX_DECODER,
                                     entry=path))

    # Inventory for the publishing layer.
    refs_by_path: Dict[str, Set[str]] = defaultdict(set)
    for link in links:
        if link["outcome"] == "present":
            refs_by_path[link["path"]].update(link["refs"])
    entries = []
    unassigned = 0
    for e in package.entries:
        item: Dict[str, Any] = {"path": e.path, "size": e.size}
        if e.kind == "dir":
            item["role"] = "directory"
        elif e.path == package.gedcom:
            item["role"] = "gedcom"
        elif e.path in refs_by_path:
            item.update(role="gedcom_media", refs=sorted(refs_by_path[e.path]), image=images.get(e.path))
        elif e.path == "publication.json":
            item["role"] = "manifest_candidate"
        else:
            item["role"] = "unassigned"
            unassigned += 1
        entries.append(item)
    if unassigned:
        tally.note("package", "unassigned", None, unassigned)
    report["inventory"].update(
        individuals=sorted(r.xref for r in records if r.tag == "INDI" and r.xref),
        families=sorted(r.xref for r in records if r.tag == "FAM" and r.xref),
        media_links=links, entries=sorted(entries, key=lambda x: x["path"]), unassigned=unassigned)
    return finish()


def _abs(package: Package, rel: str) -> str:
    import os
    return os.path.join(package.root or "", *rel.split("/"))


def redact(report: Dict[str, Any]) -> Dict[str, Any]:
    """Counts and reason codes only: no names, xrefs, file names, paths or digest."""
    media_by_reason = Counter()
    for item in report.get("issues", []):
        if item["category"] == "media":
            media_by_reason[item["reason"]] += item["count"]
    return {
        "schema": report["schema"],
        "profile": report["profile"],
        "verdict": report["verdict"],
        "refusals": dict(Counter(r["code"] for r in report["refusals"])),
        "input": {"kind": report["input"].get("kind"), "charset": report["input"].get("charset"),
                  "bytes": report["input"].get("bytes"),
                  # the header's text is the author's: only a plain version number passes
                  "version": (lambda v: v if v and re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){0,2}", v) else
                              ("other" if v else None))(report["input"].get("version"))},
        "lines": dict(report["lines"]),
        "categories": {k: dict(v) for k, v in report["categories"].items()},
        "issues": {f"{i['category']}.{i['reason']}": i["count"] for i in report.get("issues", [])},
        "summary": {
            "photo_links_remote": media_by_reason["remote_not_fetched"],
            "photo_links_missing": media_by_reason["missing_file"],
            "photos_in_package": media_by_reason["not_approved"],
            "unassigned_files": report.get("inventory", {}).get("unassigned", 0),
            "unsupported_tags": sum(u["count"] for u in report.get("unsupported", [])),
        },
    }
