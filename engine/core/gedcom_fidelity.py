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

    def issue_list(self, hidden: Set[str] = frozenset()) -> List[Dict[str, Any]]:
        return [{**v, "refs": sorted(r for r in v["refs"] if r not in hidden)} for _, v in sorted(self.issues.items())]


def _refusal(code: str, message: str, correction: str = "", entry: Optional[str] = None,
             line: Optional[int] = None) -> Dict[str, Any]:
    return gp.Refusal(code, message, correction, entry, line).as_dict()


QUAY = {"3": "doc", "2": "prob", "1": "fam", "0": "mh"}
EVENT_TAGS = {"INDI": INDI_EVENTS | {"OCCU"}, "FAM": FAM_EVENTS}
EVENT_KINDS = {"BIRT": "birth", "CHR": "baptism", "BAPM": "baptism", "DEAT": "death", "BURI": "burial",
               "RESI": "residence", "OCCU": "occupation", "MARR": "marriage", "DIV": "divorce"}
NOTES_VOLUME_TITLE = "Citations without a source record"


def _text(node: Optional[Node]) -> str:
    """A value with its CONT/CONC continuation lines."""
    if node is None:
        return ""
    out = node.value or ""
    for c in node.children:
        if c.tag == "CONT":
            out += "\n" + c.value
        elif c.tag == "CONC":
            out += c.value
    return out


def _bare(xref: Optional[str]) -> str:
    return (xref or "").strip("@")


def _slug(text: str) -> str:
    from .import_gedcom import _slugify
    return _slugify(text)


@dataclass
class Plan:
    """What an import writes, decided once so the report and the workspace can never disagree."""
    source_name: str
    volumes: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    records: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    record_volume: Dict[str, str] = field(default_factory=dict)
    evidence_by_event: Dict[Tuple[str, str, int], List[Dict[str, Any]]] = field(default_factory=dict)
    person_links: List[Dict[str, str]] = field(default_factory=list)
    note_texts: Dict[str, str] = field(default_factory=dict)
    documents: List[Dict[str, Any]] = field(default_factory=list)   # {"id", "source", "ext", "entry"}
    report: Dict[str, Any] = field(default_factory=dict)

    def evidence(self, kind: str, owner: str, index: int, confidence: str) -> List[Dict[str, Any]]:
        """Evidence for the importer's `index`-th event of record `owner` (bare id, INDI or FAM)."""
        return [dict(e) for e in self.evidence_by_event.get((kind, owner, index), ())] or [
            {"record_id": None, "confidence": confidence, "note": self.source_name}]

    def note_text(self, value: Optional[str]) -> str:
        """A note as the importer should keep it: a shared note's text, or the text as written."""
        v = value or ""
        if _POINTER_RE.match(v):
            return self.note_texts.get(v, "")
        return v

    def notes(self, values: List[str]) -> List[str]:
        return [t for t in (self.note_text(v) for v in values) if t]


class _Planner:
    def __init__(self, package: Package, records: List[Node], by_xref: Dict[str, Node], profile: str, decoder,
                 tally: "_Tally", refusals: List[Dict[str, Any]], approved_media, extra_media) -> None:
        self.package = package
        self.records = records
        self.by_xref = by_xref
        self.profile = profile
        self.strict = profile == "publication"
        self.decoder = decoder
        self.tally = tally
        self.refusals = refusals
        self.approved = list(approved_media or [])
        self.extra = list(extra_media or [])
        name = posixpath.basename(package.gedcom or "tree.ged")
        self.plan = Plan(source_name=name)
        self.slug = _slug(posixpath.splitext(name)[0])
        self.kept: Set[int] = set()
        self.hidden: Set[str] = set()          # xrefs of restricted people: never named in the report
        self.links: List[Dict[str, Any]] = []
        self.images: Dict[str, Dict[str, Any]] = {}

    # -- index ----------------------------------------------------------------------------------------------

    def index(self) -> None:
        from .import_gedcom import _resn, _restricts

        self.last: Dict[Tuple[str, str], Node] = {}
        for r in self.records:
            if r.xref and r.tag in ("INDI", "FAM"):
                self.last[(r.tag, r.xref)] = r
        self.indis = {x for t, x in self.last if t == "INDI"}

        def resn_of(node: Node) -> Set[str]:
            out: Set[str] = set()
            for c in node.children:
                if c.tag == "RESN":
                    out |= _resn(c.value)
            return out

        self.restricted_people = {x for (t, x), r in self.last.items() if t == "INDI" and _restricts(resn_of(r))}
        self.restricted_families = {x for (t, x), r in self.last.items() if t == "FAM" and _restricts(resn_of(r))}
        self.hidden = self.restricted_people | self.restricted_families
        # Volume ids are unique even when two sources differ only in case or match the notes volume.
        self.notes_volume = f"ged_{self.slug}_notes"
        taken = {self.notes_volume}
        self.volume_ids: Dict[str, str] = {}
        for r in self.records:
            if r.tag == "SOUR" and r.level == 0 and r.xref and r.xref not in self.volume_ids:
                base = f"ged_{self.slug}_{_slug(_bare(r.xref))}"
                vid, n = base, 2
                while vid in taken:
                    vid, n = f"{base}-{n}", n + 1
                taken.add(vid)
                self.volume_ids[r.xref] = vid
        # Event status, mirroring the importer: the restriction check comes before the empty-event check.
        self.event_status: Dict[int, Tuple[str, int]] = {}
        self.partners: Dict[int, Tuple[Optional[Node], Optional[Node]]] = {}
        for (t, x), r in self.last.items():
            fam_resn = resn_of(r) if t == "FAM" else set()
            husb = wife = None
            if t == "FAM":
                husb, wife = self.partner(r, "HUSB"), self.partner(r, "WIFE")
                self.partners[id(r)] = (husb, wife)
            idx = 0
            for c in r.children:
                if c.tag not in EVENT_TAGS[t]:
                    continue
                date, place = _last(c, "DATE", True), _last(c, "PLAC", True)
                if _restricts(fam_resn | resn_of(c)):
                    status = "restricted"
                elif t == "INDI":
                    status = "created" if (date or place or (c.tag == "OCCU" and c.value)) else "dropped"
                else:
                    status = "created" if (husb and wife and (date or place)) else "dropped"
                self.event_status[id(c)] = (status, idx)
                idx += 1

    def partner(self, fam: Node, tag: str) -> Optional[Node]:
        node = _last(fam, tag, nonempty=True)
        return node if node is not None and node.pointer in self.indis else None

    def keep(self, node: Optional[Node], subtree: bool = False) -> None:
        if node is None:
            return
        self.kept.add(id(node))
        if subtree:
            for c in node.children:
                self.keep(c, True)

    def keep_text(self, node: Node) -> None:
        """Keep a text line and its CONT/CONC lines: exactly what _text() reads."""
        self.keep(node)
        for c in node.children:
            if c.tag in ("CONT", "CONC"):
                self.keep(c)

    def people_of(self, record: Node) -> List[str]:
        """The importer's people a record's material belongs to (bare ids), restricted ones left out."""
        if record.tag == "INDI":
            return [] if record.xref in self.restricted_people else [_bare(record.xref)]
        if record.tag == "FAM":
            if record.xref in self.restricted_families:
                return []
            husb, wife = self.partners.get(id(record), (None, None))
            return [_bare(p.pointer) for p in (husb, wife) if p is not None and p.pointer not in self.restricted_people]
        return []

    def owner_restricted(self, node: Node) -> bool:
        """True when material under `node` belongs to a restricted person or to an event or family left out."""
        record = node.record
        if record.tag == "INDI" and record.xref in self.restricted_people:
            return True
        if record.tag == "FAM":
            if record.xref in self.restricted_families:
                return True   # a family's own RESN covers all of its material
            husb, wife = self.partners.get(id(record), (None, None))
            if any(p is not None and p.pointer in self.restricted_people for p in (husb, wife)):
                return True
        event = self.event_of(node)
        return event is not None and self.event_status.get(id(event), ("", 0))[0] == "restricted"

    def event_of(self, node: Node) -> Optional[Node]:
        current = node
        while current.parent is not None and current.parent.parent is not None:
            current = current.parent
        if current.parent is not None and current.tag in EVENT_TAGS.get(current.parent.tag, ()):
            return current
        return None

    # -- what the importer keeps ----------------------------------------------------------------------------

    def base_rules(self) -> None:
        for r in self.records:
            if r.tag == "TRLR":
                self.keep(r)
            elif r.tag == "HEAD":
                self.keep(r)
                for c in r.children:
                    if c.tag in ("GEDC", "SOUR", "CHAR"):
                        self.keep(c)
                        for g in c.children:
                            if (c.tag, g.tag) in (("GEDC", "VERS"), ("GEDC", "FORM"), ("SOUR", "VERS"),
                                                  ("SOUR", "NAME")):
                                self.keep(g)
            elif r.tag == "INDI" and r.xref and self.last.get(("INDI", r.xref)) is r:
                self.indi_rules(r)
            elif r.tag == "FAM" and r.xref and self.last.get(("FAM", r.xref)) is r:
                self.fam_rules(r)

    def indi_rules(self, r: Node) -> None:
        self.keep(r)
        name_seen = False
        has_note = False
        for c in r.children:
            if c.tag == "NAME" and not name_seen and any(_name_parts(c.value)):
                name_seen = True
                self.keep(c)
                given, surname = _name_parts(c.value)
                for g in c.children:
                    if (g.tag == "GIVN" and _same(g.value, given)) or (g.tag == "SURN" and _same(g.value, surname)):
                        self.keep(g)   # repeats part of the NAME value the importer reads
            elif c.tag == "SEX" and c.value in ("M", "F", "U"):
                self.keep(c)
            elif c.tag == "RESN":
                self.keep(c)
            elif c.tag == "NOTE":
                if c.pointer is not None:
                    if self.note_target(c) is not None:
                        has_note = True
                        self.keep(c)
                elif c.value or has_note:
                    has_note = True
                    self.keep(c)
                    for g in c.children:
                        if g.tag in ("CONT", "CONC"):
                            self.keep(g)
            elif c.tag in ("FAMC", "FAMS"):
                fam = self.last.get(("FAM", c.value))
                if fam is not None:
                    husb, wife = self.partners.get(id(fam), (None, None))
                    if c.tag == "FAMC":
                        linked = any(ch.pointer == r.xref for ch in fam.children if ch.tag == "CHIL") and \
                            (husb is not None or wife is not None)
                    else:
                        linked = any(p is not None and p.pointer == r.xref for p in (husb, wife))
                    if linked:
                        self.keep(c)
            elif c.tag in EVENT_TAGS["INDI"]:
                self.event_rules(c, detail=c.tag == "OCCU" and bool(c.value))

    def fam_rules(self, r: Node) -> None:
        self.keep(r)
        husb, wife = self.partners.get(id(r), (None, None))
        self.keep(husb)
        self.keep(wife)
        for c in r.children:
            if c.tag == "CHIL" and c.pointer in self.indis and (husb or wife):
                self.keep(c)
            elif c.tag == "RESN":
                self.keep(c)
            elif c.tag in FAM_EVENTS:
                self.event_rules(c, detail=False)

    def event_rules(self, c: Node, detail: bool) -> None:
        status = self.event_status[id(c)][0]
        if status == "restricted":
            self.keep(c, subtree=True)   # left out on purpose and reported only as a count
            return
        if status == "dropped":
            if c.tag in ("DEAT", "BURI"):
                self.keep(c)             # still marks the person as dead
            return
        self.keep(c)
        self.keep(_last(c, "DATE", True))
        self.keep(_last(c, "PLAC", True))
        for g in c.children:
            if g.tag == "RESN":
                self.keep(g)
        note = _last(c, "NOTE", True)
        if note is not None and not detail and c.parent is not None and c.parent.tag == "INDI":
            if note.pointer is None or self.note_target(note) is not None:
                self.keep(note)

    def note_target(self, node: Node) -> Optional[Node]:
        target = self.by_xref.get(node.pointer or "")
        return target if target is not None and target.tag == "NOTE" else None

    # -- sources and citations ------------------------------------------------------------------------------

    def volume_id(self, xref: str) -> str:
        return self.volume_ids[xref]

    def sources(self) -> None:
        for r in self.records:
            if r.tag != "SOUR" or r.level != 0 or not r.xref:
                continue
            self.keep(r)
            extra: Dict[str, Any] = {"cited_by": {"file": self.plan.source_name, "xref": r.xref}}
            title = archive = ""
            for c in r.children:
                if c.tag in ("TITL", "AUTH", "PUBL"):
                    self.keep_text(c)
                    value = _text(c)
                    if c.tag == "TITL":
                        title = value
                    else:
                        extra["author" if c.tag == "AUTH" else "publication"] = value
                elif c.tag == "NOTE":
                    target = self.note_target(c) if c.pointer else None
                    if c.pointer is None or target is not None:
                        if c.pointer is None:
                            self.keep_text(c)
                        else:
                            self.keep(c)
                        extra["note"] = _text(target) if target is not None else _text(c)
                elif c.tag == "REPO":
                    repo = self.by_xref.get(c.pointer or "")
                    if c.pointer and (repo is None or repo.tag != "REPO"):
                        self.tally.note("sources", "unresolved_xref", r.xref)
                        continue
                    self.keep(c)
                    calls = [g for g in c.children if g.tag == "CALN"]
                    for g in calls:
                        self.keep(g)
                    if calls:
                        extra["call_number"] = calls[-1].value
                    if repo is not None:
                        self.keep(repo)
                        name = _last(repo, "NAME", True)
                        self.keep(name)
                        archive = name.value if name is not None else ""
            self.plan.volumes[self.volume_id(r.xref)] = {
                "title": title or r.xref, "archive": archive, "portal": "gedcom", "kind": "external_tree",
                "extra": extra}
            self.tally.add("sources", "mapped", None, r.xref)

    def citations(self) -> None:
        from .import_gedcom import _parse_ged_date

        keys: Dict[Tuple[str, str], str] = {}
        counters: Dict[str, int] = defaultdict(int)
        kinds: Dict[str, Set[str]] = defaultdict(set)
        for rec in self.records:
            if rec.tag in ("HEAD", "TRLR"):
                continue
            for node in _descendants(rec):
                if node.level == 0 or node.tag != "SOUR":
                    continue
                owner = rec.xref if rec.xref not in self.hidden else None
                ptr = node.pointer
                if rec.tag not in ("INDI", "FAM") or self.last.get((rec.tag, rec.xref or "")) is not rec:
                    self.keep(node, subtree=True)   # counted under citations, not lost silently
                    self.tally.add("citations", "flagged", "no_target", owner)
                    continue
                if ptr is not None and (ptr not in self.by_xref or self.by_xref[ptr].tag != "SOUR"):
                    self.keep(node, subtree=True)
                    self.tally.add("citations", "flagged", "unresolved_xref", owner)
                    continue
                if self.owner_restricted(node):
                    self.keep(node, subtree=True)
                    self.tally.add("citations", "skipped", "restricted", owner)
                    continue
                event = self.event_of(node)
                status, index = self.event_status.get(id(event), ("", 0)) if event is not None else ("", 0)
                people = self.people_of(rec)
                if status != "created" and not people:
                    self.keep(node, subtree=True)
                    self.tally.add("citations", "flagged", "no_target", owner)
                    continue
                page_node = _last(node, "PAGE", True)
                data = _last(node, "DATA")
                text_node = _last(data, "TEXT", True) if data is not None else _last(node, "TEXT", True)
                date_node = _last(data, "DATE", True) if data is not None else None
                if ptr is None:
                    page = _text(node).strip()
                    key = ("", page)
                    vol = self.notes_volume
                    title = page
                else:
                    page = _text(page_node).strip()
                    key = (ptr, page)
                    vol = self.volume_id(ptr)
                    title = page or self.plan.volumes[vol]["title"]
                rid = keys.get(key)
                if rid is None:
                    counters[vol] += 1
                    rid = f"{vol}_{counters[vol]}"
                    keys[key] = rid
                    rec_json: Dict[str, Any] = {"id": rid, "volume_id": vol, "kind": "other", "title": title, "summary": "",
                                                "url": "", "extraction_state": "cited", "read_by": "GEDCOM import"}
                    if text_node is not None:
                        rec_json["transcription"] = {"orig": _text(text_node)}
                    if date_node is not None:
                        rec_json["date"] = _parse_ged_date(date_node.value)
                    self.plan.records[rid] = rec_json
                    self.plan.record_volume[rid] = vol
                    if vol not in self.plan.volumes:
                        self.plan.volumes[vol] = {"title": NOTES_VOLUME_TITLE, "archive": "", "portal": "gedcom",
                                                  "kind": "external_tree",
                                                  "extra": {"cited_by": {"file": self.plan.source_name}}}
                # The citation's own lines are kept; its NOTE and other extras are reported.
                self.keep(node)
                if ptr is None:
                    for g in node.children:
                        if g.tag in ("CONT", "CONC"):
                            self.keep(g)
                for g in (page_node, _last(node, "QUAY", True), data, text_node, date_node):
                    self.keep(g)
                if text_node is not None:
                    for g in text_node.children:
                        if g.tag in ("CONT", "CONC"):
                            self.keep(g)
                quay = _last(node, "QUAY", True)
                confidence = QUAY.get((quay.value if quay is not None else "").strip(), "mh")
                if status == "created":
                    kind = rec.tag
                    self.plan.evidence_by_event.setdefault((kind, _bare(rec.xref), index), []).append(
                        {"record_id": rid, "confidence": confidence, "note": self.plan.source_name})
                    kinds[rid].add(EVENT_KINDS.get(event.tag, "other"))
                else:
                    for pid in people:
                        link = {"person_id": pid, "record_id": rid, "origin": "gedcom"}
                        if link not in self.plan.person_links:
                            self.plan.person_links.append(link)
                    kinds[rid].add("other")
                self.tally.add("citations", "mapped", None, owner)
        for rid, ks in kinds.items():
            if len(ks) == 1:
                self.plan.records[rid]["kind"] = next(iter(ks))

    # -- shared notes ---------------------------------------------------------------------------------------

    def notes(self) -> None:
        for rec in self.records:
            if rec.tag in ("HEAD", "TRLR"):
                continue
            for node in _descendants(rec):
                if node.level == 0 or node.tag != "NOTE" or node.pointer is None:
                    continue
                owner = rec.xref if rec.xref not in self.hidden else None
                target = self.note_target(node)
                if target is None:
                    self.keep(node, subtree=True)
                    self.tally.add("notes", "flagged", "unresolved_xref", owner)
                elif id(node) in self.kept:
                    self.plan.note_texts[node.pointer] = _text(target)
                    self.keep(target)
                    for g in target.children:
                        if g.tag in ("CONT", "CONC"):
                            self.keep(g)
                    self.tally.add("notes", "mapped", None, owner)
                else:
                    self.tally.add("notes", "flagged", "unsupported_tag", owner)

    # -- media ----------------------------------------------------------------------------------------------

    def media(self) -> None:
        file_lines: List[Tuple[Node, List[Node], Optional[str]]] = []   # (FILE, owner nodes, OBJE record xref)
        pointed: Dict[str, List[Node]] = defaultdict(list)
        restricted_files: Set[str] = set()
        for rec in self.records:
            if rec.tag in ("HEAD", "TRLR") or (rec.tag == "OBJE" and rec.level == 0):
                continue
            for node in _descendants(rec):
                if node.level == 0 or node.tag != "OBJE":
                    continue
                if node.pointer is not None:
                    target = self.by_xref.get(node.pointer)
                    if target is None or target.tag != "OBJE":
                        owner = rec.xref if rec.xref not in self.hidden else None
                        self.keep(node, subtree=True)
                        self.tally.add("media", "flagged", "unresolved_xref", owner)
                        continue
                    pointed[node.pointer].append(node)
                    continue
                self.keep_obje(node)
                for f in node.children:
                    if f.tag == "FILE":
                        file_lines.append((f, [node], None))
        for rec in self.records:
            if rec.tag == "OBJE" and rec.level == 0 and rec.xref:
                self.keep_obje(rec)
                for f in rec.children:
                    if f.tag == "FILE":
                        file_lines.append((f, pointed.get(rec.xref, []), rec.xref))
                for node in pointed.get(rec.xref, []):
                    self.keep(node)
        file_lines.sort(key=lambda t: t[0].line)

        approvals: Dict[str, Dict[str, Any]] = {}
        for item in self.approved:
            res = resolve_path(self.package, item.get("path"), base="root")
            if res["outcome"] == "present":
                approvals[res["path"]] = item
            else:
                self.tally.note("media", "approval_refused", None)

        counted: Set[str] = set()
        docs_seen: Set[str] = set()
        for f, owners, record in file_lines:
            res = resolve_path(self.package, f.value, base="gedcom")
            open_owners = [o for o in owners if not self.owner_restricted(o)]
            key = ("file:" + res["path"]) if res["outcome"] == "present" else ("value:" + gp._fold(f.value))
            if owners and not open_owners:
                if key not in counted:
                    counted.add(key)
                    self.tally.add("media", "skipped", "restricted", None)
                if res["outcome"] == "present":
                    restricted_files.add(res["path"])
                continue
            refs = sorted({o.record.xref for o in open_owners if o.record.xref})
            self.links.append({"refs": refs, "record": record, "value": f.value,
                               "path": res["path"] if res["outcome"] in ("present", "missing_file") else None,
                               "outcome": res["outcome"], "normalised": res["normalised"]})
            if key in counted:
                continue
            counted.add(key)
            owner = refs[0] if refs else record
            if res["outcome"] != "present":
                self.tally.add("media", "flagged", res["outcome"], owner)
                continue
            path = res["path"]
            status = self.check(path)
            if status != "ok":
                self.tally.add("media", "flagged", status, owner)
                if path in approvals:
                    self.tally.note("media", "approval_refused", None)
                continue
            item = approvals.get(path)
            if item is None or item.get("rights") != "permitted":
                self.tally.add("media", "skipped", "not_approved", owner)
                continue
            people = sorted({p for o in open_owners for p in self.people_of(o.record)})
            title = _text(_last(f, "TITL", True)) or (_text(_last(f.parent, "TITL", True)) if f.parent else "")
            self.document(path, item, people, {"xref": record, "title": title or None, "supplied_by": "gedcom"},
                          title)
            docs_seen.add(path)
            self.tally.add("media", "mapped", None, owner)
        for path in approvals:
            if path in restricted_files and path not in docs_seen:
                self.tally.note("media", "approval_refused", None)
        linked = {link["path"] for link in self.links if link["outcome"] == "present"} | restricted_files
        for item in self.extra:
            res = resolve_path(self.package, item.get("path"), base="root")
            if res["outcome"] == "present" and res["path"] in linked:
                continue   # a GEDCOM file: its approval comes through approved_media
            if res["outcome"] != "present":
                self.tally.add("media", "flagged", res["outcome"], None)
                self.tally.note("media", "approval_refused", None)
                continue
            path = res["path"]
            given = list(item.get("person_ids") or ([item["person"]] if item.get("person") else []))
            xrefs = {f"@{_bare(str(x))}@" for x in given}
            if xrefs & self.restricted_people:
                self.tally.add("media", "skipped", "restricted", None)
                self.tally.note("media", "approval_refused", None)
                continue
            status = self.check(path)
            if status != "ok":
                self.tally.add("media", "flagged", status, None)
                continue
            if item.get("rights") != "permitted":
                self.tally.add("media", "skipped", "not_approved", None)
                continue
            people = sorted(_bare(x) for x in xrefs if x in self.indis)
            self.document(path, item, people, {"xref": None, "title": None, "supplied_by": "author"}, "")
            self.tally.add("media", "mapped", None, None)
        self.restricted_files = restricted_files

    def keep_obje(self, node: Node) -> None:
        self.keep(node)
        for c in node.children:
            if c.tag in ("FORM", "TITL"):
                self.keep(c)
            elif c.tag == "FILE":
                self.keep(c)
                for g in c.children:
                    if g.tag in ("FORM", "TITL"):
                        self.keep(g)
                        for t in g.children:
                            if t.tag in ("TYPE", "MEDI"):
                                self.keep(t)

    def check(self, path: str) -> str:
        if path not in self.images:
            self.images[path] = check_image(_abs(self.package, path), profile=self.profile, decoder=self.decoder)
            status = self.images[path]["status"]
            if status != "ok" and self.strict:
                self.refusals.append(_refusal(
                    status, str(self.images[path].get("message") or "The photo cannot be used."),
                    FIX_TREE_ALONE if status == "unsupported_format" else gp.FIX_DECODER, entry=path))
        return str(self.images[path]["status"])

    def document(self, path: str, item: Dict[str, Any], people: List[str], source: Dict[str, Any],
                 title: str) -> None:
        n = len(self.plan.documents) + 1
        doc_id = f"ged_{self.slug}_m{n}"
        entry: Dict[str, Any] = {
            "caption": item.get("caption") or title or "",
            "person_ids": people,
            "private": True,            # off the website until the author reviews it
            "approved_for_book": True,  # the author approved it for a book draft
            "source": {"file": self.plan.source_name, "path": path, **source},
        }
        if item.get("kind"):
            entry["kind"] = item["kind"]
        self.plan.documents.append({"id": doc_id, "source": _abs(self.package, path),
                                    "ext": posixpath.splitext(path)[1].lower(), "entry": entry})


def _descendants(node: Node):
    todo = [node]
    while todo:
        current = todo.pop()
        yield current
        todo.extend(reversed(current.children))


def account(package: Package, profile: str = "publication", decoder=None) -> Dict[str, Any]:
    """Account for one opened input. Read-only; `profile` is "publication" (strict, default) or "local"."""
    return plan_import(package, profile=profile, decoder=decoder)[0]


def plan_import(package: Package, profile: str = "publication", decoder=None, approved_media=None,
                extra_media=None) -> Tuple[Dict[str, Any], Plan]:
    """The report and the plan of what an import writes. Read-only."""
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
        "inventory": {"gedcom": package.gedcom, "files": files, "individuals": [], "restricted_individuals": [],
                      "families": [], "media_links": [], "entries": [], "unassigned": 0},
    }
    plan = Plan(source_name=posixpath.basename(package.gedcom or "tree.ged"), report=report)
    hidden: Set[str] = set()

    def finish() -> Tuple[Dict[str, Any], Plan]:
        report["issues"] = tally.issue_list(hidden)
        report["verdict"] = "refused" if refusals else "accepted"
        plan.report = report
        return report, plan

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

    planner = _Planner(package, records, by_xref, profile, decoder, tally, refusals, approved_media, extra_media)
    planner.index()
    hidden |= planner.hidden
    planner.base_rules()
    planner.sources()
    planner.citations()
    planner.notes()
    planner.media()
    plan.volumes, plan.records, plan.record_volume = (planner.plan.volumes, planner.plan.records,
                                                      planner.plan.record_volume)
    plan.evidence_by_event, plan.person_links = planner.plan.evidence_by_event, planner.plan.person_links
    plan.note_texts, plan.documents = planner.plan.note_texts, planner.plan.documents

    for rec in records:
        if rec.tag in ("HEAD", "TRLR"):
            continue
        for node in _descendants(rec):
            ptr = node.pointer
            if node.tag in ("FAMC", "FAMS", "HUSB", "WIFE", "CHIL") and node.level == 1 and ptr:
                want = "FAM" if node.tag in ("FAMC", "FAMS") else "INDI"
                if ptr not in by_xref or by_xref[ptr].tag != want:
                    tally.note("tree", "unresolved_xref", rec.xref if rec.xref not in hidden else None)

    # Every line the importer does not keep is reported under the path of the first line its parent kept.
    consumed = 0
    reported_roots: List[Node] = []
    todo: List[Tuple[Node, bool]] = [(rec, True) for rec in reversed(records)]
    while todo:   # iterative, so no nesting depth can exhaust the stack
        node, parent_kept = todo.pop()
        node.consumed = parent_kept and id(node) in planner.kept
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
        if node.record.xref and node.record.xref not in hidden:
            item["refs"].add(node.record.xref)
        # Citations, notes and media count in their own categories; everything else counts here.
        if not (node.tag in ("SOUR", "OBJE") or (node.tag == "NOTE" and node.pointer)):
            tally.add("other", "flagged", "unsupported_tag",
                      node.record.xref if node.record.xref not in hidden else None)
    report["unsupported"] = [{**v, "refs": sorted(v["refs"])} for _, v in sorted(unsupported.items())]
    if plan.records:
        tally.note("citations", "awaiting_review", None, len(plan.records))

    # Inventory for the publishing layer.
    refs_by_path: Dict[str, Set[str]] = defaultdict(set)
    for link in planner.links:
        if link["outcome"] == "present":
            refs_by_path[link["path"]].update(link["refs"])
    entries = []
    unassigned = 0
    for e in package.entries:
        item2: Dict[str, Any] = {"path": e.path, "size": e.size}
        if e.kind == "dir":
            item2["role"] = "directory"
        elif e.path == package.gedcom:
            item2["role"] = "gedcom"
        elif e.path in refs_by_path:
            item2.update(role="gedcom_media", refs=sorted(refs_by_path[e.path]), image=planner.images.get(e.path))
        elif e.path in planner.restricted_files:
            item2["role"] = "withheld"   # linked only from restricted people: never offered, never named
        elif e.path == "publication.json":
            item2["role"] = "manifest_candidate"
        else:
            item2["role"] = "unassigned"
            unassigned += 1
        entries.append(item2)
    if unassigned:
        tally.note("package", "unassigned", None, unassigned)
    report["inventory"].update(
        individuals=sorted(r.xref for r in records if r.tag == "INDI" and r.xref),
        restricted_individuals=sorted(x for x in hidden if x in planner.restricted_people),
        families=sorted(r.xref for r in records if r.tag == "FAM" and r.xref),
        media_links=planner.links, entries=sorted(entries, key=lambda x: x["path"]), unassigned=unassigned)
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
            "restricted_people": len(report.get("inventory", {}).get("restricted_individuals", [])),
        },
    }
