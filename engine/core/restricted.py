"""What a person's own restriction (`privacy`, `restricted_events`) takes off the website.

The site applies the same rules to every query (engine/web/src/lib/restricted.ts); the sync uses this module for the
visitors' search index, which a view can't filter. tests/test_restricted_search.py compares the two.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Pattern, Set, Tuple

from .calendars import fold_ascii

# The person whose event it is. A parent, godparent or witness only takes part in it.
SUBJECT = ("principal", "bride", "groom", "resident")
_COUPLE = ("marriage", "banns", "divorce")  # events of both spouses; elsewhere a spouse only takes part
_EVENTS_OF = {"birth": ("birth", "baptism"), "baptism": ("birth", "baptism"),
              "death": ("death", "burial", "succession"), "burial": ("death", "burial", "succession")}


class Restricted(NamedTuple):
    """Ids by table. `blank_records` are private anyway: the site keeps them as evidence, without their text."""
    persons: FrozenSet[str]
    events: FrozenSet[str]
    records: FrozenSet[str]
    blank_records: FrozenSet[str]
    organizations: FrozenSet[str]
    research_items: FrozenSet[str]
    search_log: FrozenSet[str]


def _marks(con) -> Tuple[Set[str], Set[Tuple[str, str]]]:
    people = {r[0] for r in con.execute("SELECT id FROM persons WHERE privacy <> 'default' AND privacy <> ''")}
    kinds: Set[Tuple[str, str]] = set()
    for pid, extra in con.execute("SELECT id, extra_json FROM persons WHERE instr(extra_json, 'restricted_events') > 0"):
        try:
            found = json.loads(extra).get("restricted_events")
            found = [] if found is None else found
            if not isinstance(found, list):
                raise ValueError
        except (ValueError, AttributeError):
            people.add(pid)  # unreadable: hide rather than show
            continue
        kinds.update((pid, kind) for name in found for kind in _EVENTS_OF.get(str(name), (str(name),)))
    return people, {(pid, kind) for pid, kind in kinds if pid not in people}


def _ids(raw: Optional[str]) -> Set[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return set()
    return {str(v) for v in value} if isinstance(value, list) else set()


def _subjects(kind: Optional[str], participants) -> Set[str]:
    return {pid for pid, role in participants if role in SUBJECT or (role == "spouse" and kind in _COUPLE)}


def _cited(con, kinds: Set[Tuple[str, str]]) -> Set[str]:
    """Records of a restricted kind that are cited for the parents or linked by hand, without an event of their own."""
    found = set()
    for pid, kind in kinds:
        own = {k for p, k in kinds if p == pid}
        for (rid,) in con.execute(
                "SELECT r.id FROM records r WHERE r.kind = ? AND (r.id IN (SELECT record_id FROM person_records WHERE person_id = ?) "
                "OR r.id IN (SELECT re.record_id FROM relationship_evidence re JOIN relationships rel ON rel.id = re.relationship_id "
                "WHERE rel.kind = 'parent_child' AND rel.to_person_id = ?))", (kind, pid, pid)).fetchall():
            others = any(
                event_kind in own and _subjects(event_kind, con.execute(
                    "SELECT person_id, role FROM event_participants WHERE event_id = ?", (eid,)).fetchall()) - {pid}
                for eid, event_kind in con.execute(
                    "SELECT e.id, e.kind FROM event_evidence ee JOIN events e ON e.id = ee.event_id WHERE ee.record_id = ?", (rid,)).fetchall())
            if not others:
                found.add(rid)
    return found


def _called(con, people: Set[str]) -> Optional[Pattern[str]]:
    """Finds what a text can call them by: id, page name, old ids and full name. A bare number says too little, and an
    old id or page name that is one ordinary word stands for much else."""
    names = set(people)
    for pid in people:
        slug, full_name = con.execute("SELECT slug, full_name FROM persons WHERE id = ?", (pid,)).fetchone()
        old = [r[0] for r in con.execute("SELECT legacy_id FROM person_legacy_ids WHERE person_id = ?", (pid,))]
        names.update(n for n in [slug, *old] if n and not n.isalpha() and not n.isdigit())
        if " " in (full_name or "").strip():
            names.add(full_name)
    return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(map(re.escape, sorted(names)))) if names else None


def restricted_ids(con, also: Iterable[str] = ()) -> Optional[Restricted]:
    """What to leave out, or None when nobody is marked. `also` counts more people as marked."""
    people, kinds = _marks(con)
    people |= set(also)
    kinds = {(pid, kind) for pid, kind in kinds if pid not in people}
    if not people and not kinds:
        return None
    concerned = people | {pid for pid, _ in kinds}
    marks = ",".join("?" * len(concerned))
    near = {r[0] for r in con.execute(f"SELECT DISTINCT event_id FROM event_participants WHERE person_id IN ({marks})", sorted(concerned))}
    events, only_theirs = set(), set()
    for eid in near:
        kind, org = con.execute("SELECT kind, organization_id FROM events WHERE id = ?", (eid,)).fetchone() or (None, None)
        parts = con.execute("SELECT person_id, role FROM event_participants WHERE event_id = ?", (eid,)).fetchall()
        subjects = _subjects(kind, parts)
        if (subjects & people and not subjects - people) or any((pid, kind) in kinds for pid in subjects):
            events.add(eid)
        if not {pid for pid, _ in parts} - people:
            only_theirs.add(eid)
    named = {r[0] for r in con.execute(
        f"SELECT record_id FROM person_records WHERE person_id IN ({','.join('?' * len(people))})", sorted(people))}
    named |= {rid for eid in events for (rid,) in con.execute(
        "SELECT record_id FROM event_evidence WHERE event_id = ? AND record_id IS NOT NULL", (eid,))}
    named |= _cited(con, kinds)
    blank = {rid for rid in named if (con.execute("SELECT private FROM records WHERE id = ?", (rid,)).fetchone() or (0,))[0]}
    records, gone = named - blank, events | only_theirs

    organizations = set()
    for oid, sources in con.execute("SELECT id, sources_json FROM organizations"):
        linked = con.execute("SELECT id, status FROM events WHERE organization_id = ?", (oid,)).fetchall()
        cited = _ids(sources)
        if ((any(eid in gone for eid, _ in linked) or cited & records)
                and not any(eid not in gone and status != "superseded" for eid, status in linked) and not cited - records):
            organizations.add(oid)
    items = {r[0] for r in con.execute("SELECT item_id, person_id FROM research_item_persons") if r[1] in people}
    log = {r[0] for r in con.execute("SELECT log_id, person_id FROM search_log_persons") if r[1] in people}
    called = _called(con, people)
    for lid, person_ids, record_ids, text in con.execute("SELECT id, person_ids_json, record_ids_json, text FROM search_log"):
        if (called and called.search(text or "")) or _ids(person_ids) & people or _ids(record_ids) & records:
            log.add(lid)
    return Restricted(*map(frozenset, (people, events, records, blank, organizations, items, log)))


# Texts that people write. No rule can tell whether a name in them means this person, so the command lists them.
_TEXTS = (
    ("story {}", "SELECT path, coalesce(title, '') || ' ' || coalesce(body, '') FROM stories", None),
    ("person {}, notes", "SELECT id, notes FROM persons", "persons"),
    ("event {}", "SELECT id, detail FROM events", "events"),
    ("record {}", "SELECT id, coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(orig_text, '') || ' ' "
                  "|| coalesce(translation_text, '') FROM records WHERE private = 0", "records"),
    ("place {}", "SELECT id, extra_json FROM places", None),
    ("address {}", "SELECT id, coalesce(history_json, '') || ' ' || extra_json FROM addresses", None),
    ("organization {}", "SELECT id, coalesce(name, '') || ' ' || coalesce(summary, '') FROM organizations", "organizations"),
    ("branch {}", "SELECT id, coalesce(name, '') || ' ' || coalesce(description, '') FROM branches", None),
    ("research item {}", "SELECT id, public_title FROM research_items WHERE public_flag = 1", "research_items"),
    ("research event {}", "SELECT id, public_text FROM research_events", None),
    ("document {}", "SELECT id, caption FROM documents", None),
    ("project.json", "SELECT key, value FROM _meta WHERE key = 'project_json'", None),
)
MAX_UNSURE = 200


def restriction_report(con, person_id: str, books_dir: str) -> Dict[str, Any]:
    """What a mark on this person takes off the site, and the texts that may still name them."""
    before, after = restricted_ids(con), restricted_ids(con, also=[person_id])
    hides = {name: len(getattr(after, name) - (getattr(before, name) if before else frozenset()))
             for name in ("events", "records", "organizations", "research_items", "search_log")}
    slug, given, surname, maiden, full_name, variants = con.execute(
        "SELECT slug, given_name, surname, maiden_surname, full_name, name_variants_json FROM persons WHERE id = ?", (person_id,)).fetchone()

    def flat(text: Any) -> str:
        return " ".join(fold_ascii(str(text or "")).split())

    names = [full_name] + [v.get("name") if isinstance(v, dict) else v for v in json.loads(variants or "[]")]
    names += [n for n in (person_id, slug) if n and not n.isalpha() and not n.isdigit()]
    sure = {flat(n) for n in names if n and (" " in str(n).strip() or n in (person_id, slug))}
    parts = {word for n in (given, surname, maiden, full_name) for word in re.findall(r"[a-z]{3,}", flat(n))}
    whole = re.compile(r"(?<![a-z0-9])(?:%s)(?![a-z0-9])" % "|".join(map(re.escape, sorted(filter(None, sure))))) if any(sure) else None
    found: List[Dict[str, Any]] = []
    maybe: List[Dict[str, Any]] = []
    for label, sql, table in _TEXTS:
        gone = getattr(after, table) if table else frozenset()
        for key, text in con.execute(sql):
            if key in gone or not text:
                continue
            line = flat(text)
            if whole and whole.search(line):
                found.append({"in": label.format(key)})
            elif parts:
                words = sorted(parts & set(re.findall(r"[a-z]+", line)))
                if words:
                    maybe.append({"in": label.format(key), "words": words})
    maybe.sort(key=lambda m: (-len(m["words"]), m["in"]))
    mentions: Dict[str, Any] = {"sure": sorted(found, key=lambda m: m["in"]), "unsure": maybe[:MAX_UNSURE]}
    if len(maybe) > MAX_UNSURE:
        mentions["unsure_total"] = len(maybe)
    books = None
    try:
        with open(os.path.join(books_dir, "catalog.json"), encoding="utf-8") as f:
            guard = json.load(f).get("guard") or {}
        if person_id in (guard.get("people") or []) or person_id in (guard.get("living") or []):
            books = "All books of the site go offline until the next build."
    except (OSError, ValueError, AttributeError):
        pass
    return {"hides": hides, "mentions": mentions, "books": books}
