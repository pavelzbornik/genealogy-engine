"""What to do with the texts of a redacted GEDCOM export that name a withheld person.

`EntryDates` rules out people who were not born when a register entry was written. `Findings` groups what is left for a
person to read, and the functions at the end keep that person's decisions in data/gedcom-review.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from typing import Any, Collection, Dict, FrozenSet, List, Optional, Set, Tuple

from .calendars import _DATE_FILLERS, _DATE_WORDS, MONTH_NAMES, fold_ascii, parse_date
from .publication_privacy import WithheldNames
from .reasoner import ABOUT_MARGIN, latest_year
from .storage import read_json, workspace_lock, write_json_atomic

# Entries a clerk wrote at the date of the record. The date of a photo, an interview, an index or an imported source
# says nothing about when its title or text was written.
REGISTER_KINDS = frozenset({
    "birth", "baptism", "marriage", "banns", "divorce", "death", "burial", "residence", "census", "occupation",
    "military", "migration", "legitimation", "property", "cadastre", "succession", "fiscal", "page_text"})
PRIVATE_VOLUMES = frozenset({"external_tree", "family_document", "family_tree", "interview", "gravestone"})
_YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
_IN_DATES = {*_DATE_WORDS, *_DATE_FILLERS, *MONTH_NAMES, *"of de and et und a az st nd rd th er".split()}
_CODE = re.compile(r"[0-9a-f]{12}")

Finding = Tuple[str, str, str]  # (entry and field, its text, id of the withheld person)


def _years(text: Any) -> List[int]:
    return [int(y) for y in _YEAR.findall(str(text or ""))]


def _earliest_births(con, people: Collection[str]) -> Dict[str, int]:
    """The first year each person can have been born, for those whose events and family allow only one answer."""
    earliest = {r[0]: r[1] for r in con.execute(
        "SELECT person_id, est_birth_min FROM person_computed WHERE est_birth_min IS NOT NULL") if r[0] in people}
    for pid, kind, role, year, end, precision in con.execute("""
        SELECT ep.person_id, e.kind, ep.role, e.year, e.year_end, e.precision
        FROM events e JOIN event_participants ep ON ep.event_id = e.id WHERE e.status <> 'superseded'
    """):
        if pid not in earliest:
            continue
        if kind == "birth" and role == "principal":
            if year is None or precision not in ("exact", "month", "year", "approx", "after", "range"):
                del earliest[pid]
            else:
                earliest[pid] = min(earliest[pid], year - ABOUT_MARGIN if precision == "approx" else min(year, end or year))
        elif year is not None and year < earliest[pid]:
            del earliest[pid]  # named before the birth, so one of the two is wrong
    for pid, year in con.execute("SELECT pr.person_id, r.year FROM person_records pr JOIN records r ON r.id = pr.record_id"):
        if year is not None and year < earliest.get(pid, year):
            del earliest[pid]
    return earliest


def _written(record: Dict[str, Any]) -> Optional[int]:
    """The latest year the entry can be from, None when its date does not say."""
    iso, text = record.get("date_iso") or "", record.get("date_text") or ""
    if not text:  # the database keeps no precision, so only a full date is sure
        return int(iso[:4]) if re.fullmatch(r"\d{4}-\d\d-\d\d", iso) else None
    words = {fold_ascii(word) for word in re.findall(r"[^\W\d_]+", text)}  # "" for a word in another script
    date = parse_date(text)
    if date.get("year") is None or date["precision"] == "unknown" or words - _IN_DATES or re.search(r"[?+]|[-–—]\s*$", text):
        return None
    if date["precision"] == "approx" and not any(_DATE_WORDS.get(word) == "approx" for word in words):
        return None  # the parser says "about" for a date it did not understand
    latest = latest_year(date["year"], date["precision"], date.get("year_end"))
    return None if latest is None else max([latest, *_years(text), *_years(iso)])


class EntryDates:
    """Whether a text of a record can mean a withheld person, by the date of the record.

    The date vouches for the translation of a register entry. A title or summary is written today and can say who copied
    the entry, so it counts only when the record itself has the name: in its transcription, or through a linked person
    who is not withheld.
    A year in the text from the person's lifetime, as in a marginal note, always leaves the question open.
    """

    def __init__(self, con, records: Dict[str, Dict[str, Any]], withheld: WithheldNames, hidden: Collection[str]):
        self._withheld = withheld
        self._earliest = _earliest_births(con, hidden)
        volumes = {}
        for vid, extra in con.execute("SELECT id, extra_json FROM volumes"):
            try:
                volumes[vid] = json.loads(extra or "{}").get("kind")
            except (ValueError, AttributeError):
                volumes[vid] = "external_tree"  # unreadable, so it vouches for nothing
        self._records = {
            rid: (written, rec) for rid, rec in records.items()
            if rec.get("kind") in REGISTER_KINDS and rec.get("extraction_state") != "cited"
            and volumes.get(rec.get("volume_id")) not in PRIVATE_VOLUMES and (written := _written(rec)) is not None}
        self._linked: Dict[str, Set[str]] = defaultdict(set)
        names = {r[0]: r[1] for r in con.execute("SELECT id, full_name FROM persons") if r[0] not in hidden}
        for pid, rid in con.execute("SELECT person_id, record_id FROM person_records"):
            if rid in self._records and pid in names:
                self._linked[rid].add(pid)
        self._names = names

    def translation(self, rid: str, text: Any, pid: str) -> bool:
        """The translated entry is from before the person's birth."""
        written, birth = self._records.get(rid, (None, None))[0], self._earliest.get(pid)
        return (written is not None and birth is not None and written < birth
                and not any(year >= birth for year in _years(text)))

    def description(self, rid: str, text: Any, pid: str) -> bool:
        """The title or summary repeats a name that the entry, from before the person's birth, has itself."""
        if not self.translation(rid, text, pid):
            return False
        record = self._records[rid][1]
        readings = [record.get(field) for field in ("orig_text", "translation_text")]
        known = max(self._withheld.mentions(reading)[pid] if self.translation(rid, reading, pid) else 0 for reading in readings)
        linked = sum(pid in self._withheld.find(self._names[other]) for other in self._linked[rid])
        # One mention more than the record has can be a remark about somebody else.
        return self._withheld.mentions(text)[pid] <= max(known, linked)


def _code(finding: Finding) -> str:
    """Belongs to one text in one place and one person, so an edit or the same words elsewhere need a new review."""
    return hashlib.sha256("\0".join(finding).encode("utf-8")).hexdigest()[:12]


class Findings:
    """The findings of one export that nobody has reviewed."""

    def __init__(self, found: Set[Finding], older: Set[Finding], reviewed: Collection[str], names: Dict[str, str],
                 namesakes: Dict[str, List[str]], withheld: WithheldNames):
        coded = sorted((finding, _code(finding)) for finding in found)
        self._open = [(finding, code) for finding, code in coded if code not in reviewed]
        self._reviewed, self._older = len(coded) - len(self._open), len(older)
        self._names, self._withheld = names, withheld
        self._same = {pid: namesakes.get(" ".join((names.get(pid) or "?").split()).casefold(), []) for _, _, pid in found}

    def __bool__(self) -> bool:
        return bool(self._open)

    def problems(self) -> List[str]:
        """One line per finding, with entries and ids and never the text or the withheld name."""
        return [f"{where}: names {pid} (review code {code}"
                + (f"; same name as {', '.join(self._same[pid])}" if self._same[pid] else "") + ")"
                for (where, _, pid), code in self._open]

    def report(self) -> Dict[str, Any]:
        """By person, most findings first, each text once. Unlike `problems` it holds the names and texts."""
        people: Dict[str, Dict[str, List[Tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
        fields: Counter = Counter()
        for (where, text, pid), code in self._open:
            people[pid][text].append((where, code))
            entry, field = where.split(", ", 1)
            fields[f"{entry.split(' ')[0]} {field}" if " + " not in where else "several fields together"] += 1
        grouped = [{"id": pid, "name": self._names.get(pid) or "", "same_name_as": self._same[pid],
                    "findings": sum(map(len, texts.values())), "reviewed": False,
                    "cases": [{"text": text, "entries": [w for w, _ in places], "codes": [c for _, c in places], "reviewed": False}
                              for text, places in sorted(texts.items(), key=lambda t: (-len(t[1]), t[0]))]}
                   for pid, texts in people.items()]
        grouped.sort(key=lambda p: (-p["findings"], p["id"]))
        return {"summary": {"findings": len(self._open), "texts": len({text for (_, text, _), _ in self._open}),
                            "withheld_people": len(people), "only_given_name_and_birth_year": sum(not self._withheld.mentions(text)[pid] for (_, text, pid), _ in self._open),
                            "older_than_the_person": self._older, "reviewed": self._reviewed},
                "fields": dict(fields.most_common()), "people": grouped}


def short_answer(review: Dict[str, Any], people: int = 10) -> Dict[str, Any]:
    """The report without names, texts and codes, for the terminal."""
    first = [{"id": p["id"], "findings": p["findings"], "texts": len(p["cases"]), "same_name_as": p["same_name_as"][:3],
              "for_example": p["cases"][0]["entries"][0]} for p in review["people"][:people]]
    more = len(review["people"]) - len(first)
    return {"summary": review["summary"], "fields": review["fields"], "people": first, **({"more_people": more} if more else {})}


def write_findings(path: Any, review: Dict[str, Any]) -> None:
    """The whole report. It has names of living people in it, so it belongs in a private folder."""
    note = ("Private: this file has names of withheld people in it. Set reviewed to true on a text, or on a person for all "
            "texts listed here, when it means somebody else. Then run export gedcom --mark-reviewed with this file.")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"note": note, **review}, f, ensure_ascii=False, indent=1)
        f.write("\n")


def _store(root: Any) -> str:
    return os.path.join(str(root), "data", "gedcom-review.json")


def reviewed_codes(root: Any) -> FrozenSet[str]:
    try:
        stored = read_json(_store(root), {})
    except ValueError as exc:
        raise ValueError(f"{_store(root)} is damaged. Restore it, or delete it to review again: {exc}") from exc
    codes = stored.get("reviewed") if isinstance(stored, dict) else None
    return frozenset(map(str, codes)) if isinstance(codes, list) else frozenset()


def mark_reviewed(root: Any, path: Any) -> int:
    """Store the codes of what is marked in a file from `write_findings`, and return how many it marks."""
    def marked(entry: Any) -> bool:
        if not isinstance(entry, dict) or not isinstance(entry.get("reviewed", False), bool):
            raise ValueError("reviewed has to be true or false")
        return entry.get("reviewed", False)

    try:
        with open(path, encoding="utf-8-sig") as f:
            people = json.load(f)["people"]
        codes = {code for person in people for whole in [marked(person)] for case in person["cases"]
                 if marked(case) or whole for code in case["codes"]}
        if not all(isinstance(code, str) and _CODE.fullmatch(code) for code in codes):
            raise ValueError("a review code is damaged")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{path} is not a file from export gedcom --findings: {exc}") from exc
    if codes:
        with workspace_lock(str(root)):
            write_json_atomic(_store(root), {"version": 1, "reviewed": sorted(codes | reviewed_codes(root))})
    return len(codes)
