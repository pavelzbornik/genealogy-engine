"""What a person's own restriction (`privacy`, `restricted_events`) takes off the website.

The site applies the same rules to every query (engine/web/src/lib/restricted.ts); the sync uses this module for the
visitors' search index, which a view can't filter. tests/test_restricted_search.py compares the two.
"""
from __future__ import annotations

import json
import re
from typing import FrozenSet, NamedTuple, Optional, Pattern, Set, Tuple

# The person whose event it is. A parent, godparent or witness only takes part in it.
SUBJECT = ("principal", "bride", "groom", "resident", "household_head")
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
    quiet_persons: FrozenSet[str]  # they stay, but their notes give a restricted year


def event_marks(extra: Optional[str]) -> Optional[FrozenSet[str]]:
    """The restricted kinds of events in `extra_json`, with those that tell the same date, or None when unreadable."""
    try:
        found = json.loads(extra or "{}").get("restricted_events")
    except (ValueError, AttributeError):
        return None
    if found is None:
        return frozenset()
    if not isinstance(found, list):
        return None
    return frozenset(kind for name in found for kind in _EVENTS_OF.get(str(name), (str(name),)))


def _marks(con) -> Tuple[Set[str], Set[Tuple[str, str]]]:
    people = {r[0] for r in con.execute("SELECT id FROM persons WHERE privacy <> 'default' AND privacy <> ''")}
    kinds: Set[Tuple[str, str]] = set()
    for pid, extra in con.execute("SELECT id, extra_json FROM persons WHERE instr(extra_json, 'restricted_events') > 0"):
        found = event_marks(extra)
        if found is None:
            people.add(pid)  # hide rather than show
        else:
            kinds.update((pid, kind) for kind in found)  # also of someone hidden: a shared event stays restricted
    return people, kinds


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


def _quiet(con, kinds: Set[Tuple[str, str]], events: Set[str]) -> Set[str]:
    quiet = set()
    for pid in {p for p, _ in kinds}:
        notes = con.execute("SELECT notes FROM persons WHERE id = ?", (pid,)).fetchone()[0] or ""
        born, died = con.execute("SELECT birth_year, death_year FROM person_computed WHERE person_id = ?", (pid,)).fetchone() or (None, None)
        years = {born} if (pid, "birth") in kinds else set()
        years |= {died} if (pid, "death") in kinds else set()
        years |= {year for eid, year in con.execute(
            "SELECT e.id, e.year FROM event_participants ep JOIN events e ON e.id = ep.event_id WHERE ep.person_id = ?", (pid,)) if eid in events}
        if any(year is not None and str(year) in notes for year in years):
            quiet.add(pid)
    return quiet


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


def restricted_ids(con) -> Optional[Restricted]:
    """What to leave out, or None when nobody is marked."""
    people, kinds = _marks(con)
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
    # An event of theirs that only a hidden record proves, such as the residence in a death certificate, has its date.
    for eid in near:
        kind = (con.execute("SELECT kind FROM events WHERE id = ?", (eid,)).fetchone() or (None,))[0]
        parts = con.execute("SELECT person_id, role FROM event_participants WHERE event_id = ?", (eid,)).fetchall()
        proofs = {r[0] for r in con.execute("SELECT record_id FROM event_evidence WHERE event_id = ?", (eid,))}
        if proofs and proofs <= named and _subjects(kind, parts) & {pid for pid, _ in kinds}:
            events.add(eid)
    blank = {rid for rid in named if (con.execute("SELECT private FROM records WHERE id = ?", (rid,)).fetchone() or (0,))[0]}
    records, gone = named - blank, events | only_theirs  # `named` holds the private ones too

    organizations = set()
    for oid, sources in con.execute("SELECT id, sources_json FROM organizations"):
        linked = con.execute("SELECT id, status FROM events WHERE organization_id = ?", (oid,)).fetchall()
        cited = _ids(sources)
        if ((any(eid in gone for eid, _ in linked) or cited & named)
                and not any(eid not in gone and status != "superseded" for eid, status in linked) and not cited - named):
            organizations.add(oid)
    items = {r[0] for r in con.execute("SELECT item_id, person_id FROM research_item_persons") if r[1] in people}
    log = {r[0] for r in con.execute("SELECT log_id, person_id FROM search_log_persons") if r[1] in people}
    called = _called(con, people)
    for lid, person_ids, record_ids, text in con.execute("SELECT id, person_ids_json, record_ids_json, text FROM search_log"):
        if (called and called.search(text or "")) or _ids(person_ids) & people or _ids(record_ids) & named:
            log.add(lid)
    return Restricted(*map(frozenset, (people, events, records, blank, organizations, items, log, _quiet(con, kinds, events))))
