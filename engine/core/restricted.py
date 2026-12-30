"""What a person's own restriction (`privacy`, `restricted_events`) and `living_policy.show_on_web` take off the website.

The site applies the same rules to every query (engine/web/src/lib/restricted.ts); the sync uses this module for the
visitors' search index, which a view can't filter. tests/test_restricted_search.py compares the two.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Any, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Set, Tuple

from .calendars import fold_ascii
from .event_restrictions import event_kinds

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
    found = event_kinds(extra)
    if found is None:
        return None
    return frozenset(kind for name in found for kind in _EVENTS_OF.get(name, (name,)))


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
        dates = con.execute("SELECT birth_year, birth_year_end, death_year, death_year_end "
                            "FROM person_computed WHERE person_id = ?", (pid,)).fetchone() or (None,) * 4
        years = set(dates[:2]) if (pid, "birth") in kinds else set()
        if (pid, "death") in kinds:
            years.update(dates[2:])
        for eid, year, end in con.execute(
                "SELECT e.id, e.year, e.year_end FROM event_participants ep JOIN events e ON e.id = ep.event_id WHERE ep.person_id = ?", (pid,)):
            if eid in events:
                years.update((year, end))
        if any(year is not None and str(year) in notes for year in years):
            quiet.add(pid)
    return quiet


class _Names:
    """Finds whole names in a text. One pattern of all names is too slow once every living person is among them, so this
    looks up each word of the text among the first words of the names."""

    _START = re.compile(r"[\w-]+|[^\w-]")

    def __init__(self, names: Iterable[str]):
        self._by_start: Dict[str, List[str]] = {}
        for name in names:
            self._by_start.setdefault(self._START.match(name).group(), []).append(name)

    def search(self, text: str) -> bool:
        after_word = False
        for found in self._START.finditer(text):
            word = found.group()
            is_word = word[0] == "-" or word[0] == "_" or word[0].isalnum()
            for name in () if after_word else self._by_start.get(word, ()):
                end = found.start() + len(name)
                if text.startswith(name, found.start()) and not re.match(r"[\w-]", text[end:end + 1]):
                    return True
            after_word = is_word
        return False


_LETTERS = str.maketrans({"ł": "l", "ø": "o", "ß": "ss", "ς": "σ"})  # no accent to take off, or lost in capitals


def _fold_other(char: "re.Match[str]") -> str:
    kind = unicodedata.category(char.group())
    return "" if kind[0] == "M" or kind == "Cf" else char.group()


def fold_name(text: str) -> str:
    """A text to compare names in: small letters without accents, one space for any run of spaces and line breaks.
    `foldName` in engine/web/src/lib/nameSpelling.ts does the same; tests/fixtures/name_spellings.json tests both."""
    text = unicodedata.normalize("NFKD", text.replace("\u200b", " "))
    if not text.isascii():
        text = re.sub(r"[^\x00-\x7f]", _fold_other, text)
    return " ".join(text.lower().translate(_LETTERS).split())


class _Called:
    """What a text can call hidden people by. Ids and page names count as they are, because folded they could be anybody's
    first name. A full name counts in any spelling."""

    def __init__(self, exact: Iterable[str], full_names: Iterable[str]):
        self._exact, self._full = _Names(exact), _Names(full_names)

    def search(self, text: str) -> bool:
        return self._exact.search(text) or self._full.search(fold_name(text))


def _called(con, people: Iterable[str]) -> Optional[_Called]:
    """Finds what a text can call them by: id, page name, old ids and full name. A bare number says too little, and an
    old id or page name that is one ordinary word stands for much else."""
    names, full_names = set(people), set()
    for pid in people:
        slug, full_name = con.execute("SELECT slug, full_name FROM persons WHERE id = ?", (pid,)).fetchone()
        old = [r[0] for r in con.execute("SELECT legacy_id FROM person_legacy_ids WHERE person_id = ?", (pid,))]
        names.update(n for n in [slug, *old] if n and not n.isalpha() and not n.isdigit())
        folded = fold_name(full_name or "")
        if " " in folded:
            names.add(full_name)    # also as it is written, so that folding never finds less
            full_names.add(folded)
    return _Called(filter(None, names), full_names) if names else None


def _strings(value: Any) -> Iterable[str]:
    """Every decoded text in a JSON value. In the JSON text itself an escaped line break would join the next word."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for part in value.values() if isinstance(value, dict) else value:
            yield from _strings(part)


def _evidence(con, people, kinds):
    """Events and records withheld by a person or event mark, including facts known only from withheld records."""
    concerned = people | {pid for pid, _ in kinds}
    near = {r[0] for pid in concerned for r in con.execute("SELECT event_id FROM event_participants WHERE person_id = ?", (pid,))}
    events, only_theirs = set(), set()
    for eid in near:
        kind, org = con.execute("SELECT kind, organization_id FROM events WHERE id = ?", (eid,)).fetchone() or (None, None)
        parts = con.execute("SELECT person_id, role FROM event_participants WHERE event_id = ?", (eid,)).fetchall()
        subjects = _subjects(kind, parts)
        if (subjects & people and not subjects - people) or any((pid, kind) in kinds for pid in subjects):
            events.add(eid)
        if not {pid for pid, _ in parts} - people:
            only_theirs.add(eid)
    named = {r[0] for pid in people for r in con.execute("SELECT record_id FROM person_records WHERE person_id = ?", (pid,))}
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
    return named, events, only_theirs


def restricted_evidence(con) -> Tuple[Set[str], Set[str]]:
    """Record and event IDs withheld by source marks. Books apply living rules separately."""
    named, events, _ = _evidence(con, *_marks(con))
    return named, events


def restricted_ids(con, also: Iterable[str] = ()) -> Optional[Restricted]:
    """What to leave out, or None when nobody is marked. `also` counts more people as marked."""
    people, kinds = _marks(con)
    people |= set(also)
    if not people and not kinds:
        return None
    named, events, only_theirs = _evidence(con, people, kinds)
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
    # The log page also shows its id, the volume, the scans, the result, and the collection and pages of a coverage item,
    # so a name there hides the entry too.
    # Compare the decoded values: in the JSON text, the "n" of an escaped line break would join the name after it.
    for lid, person_ids, record_ids, coverage, *shown in con.execute(
            "SELECT l.id, l.person_ids_json, l.record_ids_json, l.coverage_json, l.id, l.volume_id, v.title, l.text, l.scans, l.result "
            "FROM search_log l LEFT JOIN volumes v ON v.id = l.volume_id"):
        if (called and any(map(called.search, [*filter(None, shown), *_strings(json.loads(coverage or "[]"))]))) or _ids(person_ids) & people or _ids(record_ids) & named:
            log.add(lid)
    return Restricted(*map(frozenset, (people, events, records, blank, organizations, items, log, _quiet(con, kinds, events))))


def living_ids(con) -> Set[str]:
    """Everyone living while the site does not show them, else nobody. Only a clear yes in the settings shows them."""
    row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
    try:
        if json.loads(row[0])["living_policy"]["show_on_web"] is True:
            return set()
    except (KeyError, TypeError, ValueError):
        pass
    return {r[0] for r in con.execute("SELECT p.id FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id "
                                      "WHERE coalesce(c.is_living, 1) <> 0")}


def hidden_ids(con) -> Optional[Restricted]:
    """What the site leaves out: everything about restricted people, and about living ones unless it shows them."""
    return restricted_ids(con, also=living_ids(con))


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


def _loaded(raw: Any) -> Any:
    """A stored JSON value, or None when it is damaged: a report must not stop someone from being hidden."""
    try:
        return json.loads(raw or "null")
    except ValueError:
        return None


def _keys(value: Any) -> Set[str]:
    """The ids in a list, or the keys of an object. Nothing for a damaged value."""
    return {str(v) for v in value} if isinstance(value, (list, dict)) else set()


def _log_texts(con, after: Restricted) -> Iterable[Tuple[str, str]]:
    """The log entries that stay, with what the site shows of them. Its own entries, such as those of a merge, it never shows."""
    from .db import _INTERNAL_LOG_KINDS
    for lid, kind, coverage, *shown in con.execute(
            "SELECT l.id, l.kind, l.coverage_json, l.id, l.volume_id, v.title, l.text, l.scans, l.result "
            "FROM search_log l LEFT JOIN volumes v ON v.id = l.volume_id"):
        if lid not in after.search_log and kind not in _INTERNAL_LOG_KINDS:
            yield f"log entry {lid}", " ".join([*filter(None, shown), *_strings(_loaded(coverage))])


def _side_cards(con, after: Restricted) -> Iterable[Tuple[str, str]]:
    """The side cards that stay, by the rule of `withoutFacts` on the site: a card goes with a hidden person or record it
    refers to, and when it calls a hidden person by name."""
    called = _called(con, set(after.persons))
    records = after.records | after.blank_records
    for pid, extra in con.execute("SELECT id, extra_json FROM persons WHERE instr(extra_json, 'side_') > 0"):
        data = _loaded(extra)
        if pid in after.persons or not isinstance(data, dict):
            continue
        for card in (c for key in ("side_notes", "side_text") if isinstance(data.get(key), list) for c in data[key]):
            if not isinstance(card, dict) or records & _keys(card.get("records")):
                continue
            refers = {str(card.get("anchor_id"))} | _keys(card.get("linked")) | _keys(card.get("matches"))
            written = list(_strings(card))
            if not refers & after.persons and not (called and any(map(called.search, written))):
                yield f"person {pid}, side card {card.get('name') or ''}".rstrip(), " ".join(written)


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

    def texts() -> Iterable[Tuple[str, Any]]:
        for label, sql, table in _TEXTS:
            gone = getattr(after, table) if table else frozenset()
            yield from ((label.format(key), text) for key, text in con.execute(sql) if key not in gone)
        yield from _log_texts(con, after)
        yield from _side_cards(con, after)

    for label, text in texts():
        line = flat(text)
        if whole and whole.search(line):
            found.append({"in": label})
        elif parts:
            words = sorted(parts & set(re.findall(r"[a-z]+", line)))
            if words:
                maybe.append({"in": label, "words": words})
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
