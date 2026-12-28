"""What to do with the texts of a redacted GEDCOM export that name a withheld person.

`NamesakeTexts` rules out the texts that cannot mean the withheld person. `Findings` groups what is left for a
person to read, and the functions at the end keep that person's decisions in data/gedcom-review.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from typing import Any, Collection, Dict, FrozenSet, List, Optional, Set, Tuple

from .calendars import (_DATE_FILLERS, _DATE_WORDS, _RANGE_WORDS, MONTH_NAMES, REPUBLICAN_MONTHS, ROMAN_MAP,
                        fold_ascii, parse_date)
from .publication_privacy import WithheldNames, _fold, _name_forms, _name_words, _text_forms
from .reasoner import ABOUT_MARGIN
from .storage import read_json, workspace_lock, write_json_atomic

# Entries a clerk wrote at the date of the record. The date of a photo, an interview, an index or an imported source
# says nothing about when its title or text was written.
REGISTER_KINDS = frozenset({
    "birth", "baptism", "marriage", "banns", "divorce", "death", "burial", "residence", "census", "occupation",
    "military", "migration", "legitimation", "property", "cadastre", "succession", "fiscal", "page_text"})
PRIVATE_VOLUMES = frozenset({"external_tree", "family_document", "family_tree", "interview", "gravestone"})
_YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
_DASH = re.compile("[‐‑‒–—−]")
_SHORT_RANGE = re.compile(r"(?<!\d)(\d{4})\s*[-/]\s*(\d\d)(?!\d)(?!-\d)")
_REPUBLICAN = re.compile(r"\b(?:ans?\s+|(?<=-)\s*)([ivx]{1,4}|\d{1,2})\b(?!\s*[/.]\s*\d)")
_REPUBLICAN_WORDS = {"ans", *REPUBLICAN_MONTHS, *(roman.lower() for roman in ROMAN_MAP)}
_LATIN_MONTHS = ("januar", "februar", "marti", "april", "maii", "maius", "junii", "julii", "august", "septemb", "octob",
                 "novemb", "decemb")
_OPEN = ("suiv", "onward", "later", "dosud", "since", "nadale", "jusqu", "stolet", "siecle", "centur", "jahrhund", "leta", "let")
# Words of a date, and words beside it that say nothing about its end.
_IN_DATES = {*_DATE_WORDS, *_DATE_FILLERS, *_RANGE_WORDS, *MONTH_NAMES, *"""of de and et und a az st nd rd th er e bris ber acte actes act
    no num numero page pages folio fol scan vue sn zapis entry naissances baptemes mariages deces sepultures""".split()}
_CODE = re.compile(r"[0-9a-f]{12}")
# Titles as people write them for register entries, folded. "By", "for" and "from" are left out: they lead to a remark.
_ACTS = frozenset("""baptism birth marriage burial death banns census wedding
    krest krtu narozeni oddaci oddavky snatek svatba pohreb umrti smrt ohlasky scitani
    bapteme naissance mariage deces inhumation sepulture bans recensement
    battesimo nascita matrimonio morte sepoltura taufe geburt trauung heirat tod begrabnis beerdigung volkszahlung""".split())
_ACT_WORDS = frozenset("""of and the son daughter child wife husband widow widower father mother parents with entry record in at
    a i s se v ve na syn syna dcera dcery dite manzel manzelka vdova vdovec otec otce matka matky rodice zapis x
    de du des d l la le les et fils fille enfant epoux epouse veuve veuf pere mere parents avec acte a
    di del della e figlio figlia moglie marito padre madre atto der die des und sohn tochter kind frau mann witwe vater
    mutter eltern mit eintrag""".split())
_NEAR = 120  # characters around a name in which a year belongs to it
# Near a name, these speak of a descendant or of today. The first are beginnings of words.
_LATER = ("vnuk", "vnuc", "vnouc", "pravn", "grandson", "granddau", "grandchil", "descend", "potom", "opsal", "opis", "prepis",
          "prepsal", "copi", "copy", "fotogr", "photo", "zije", "ziji", "living", "soucasn", "actuel", "aujourd", "majitel")
_LATER_WORDS = frozenset("petit petite arriere nephew niece neveu niece synovec neter dnes nyni today now lives vit foto dle podle "
                         "selon according by par pro for pour".split())
_KIN_WORDS = frozenset("""syn syna synem synu synove son sons fils dcera dcery daughter fille child deti dite enfant bratr bratra
    brother frere sestra sister soeur otec otce father pere manzel husband epoux of de""".split())
OLDER, NAMESAKE = "older_than_the_person", "about_a_published_namesake"
_TOO_OFTEN = "the entry does not have the name as often"

Finding = Tuple[str, str, str]  # (entry and field, its text, id of the withheld person)


def _years(text: Any) -> List[int]:
    return [int(y) for y in _YEAR.findall(str(text or ""))]


def _earliest_births(con, people: Collection[str]) -> Dict[str, int]:
    """The first year each person can have been born, where the tree sets one.

    `est_birth_min` holds only hard limits, never a default: the person's own accepted birth, a record they were alive
    in less the highest age (115), and the births of accepted parents and children with the lowest and highest age of a
    parent. It is empty when nothing limits it or the limits contradict each other. Ages in whole years can be one year
    out, so an estimate without a birth of the person's own gets a spare year.
    """
    earliest = {r[0]: r[1] - 1 for r in con.execute(
        "SELECT person_id, est_birth_min FROM person_computed WHERE est_birth_min IS NOT NULL") if r[0] in people}
    events = [r for r in con.execute("""
        SELECT ep.person_id, e.kind = 'birth' AND ep.role = 'principal', e.status = 'accepted', e.year, e.year_end, e.precision
        FROM events e JOIN event_participants ep ON ep.event_id = e.id WHERE e.status <> 'superseded' AND e.year IS NOT NULL
    """) if r[0] in earliest]
    for pid, birth, accepted, year, end, precision in events:
        if birth and accepted and precision in ("exact", "month", "year") and year == earliest[pid] + 1:
            earliest[pid] = year
    for pid, birth, accepted, year, end, precision in events:
        if pid not in earliest:
            continue
        if birth and not accepted:  # another opinion on the birth, which the estimate leaves out
            if precision in ("exact", "month", "year", "approx", "after", "range"):
                earliest[pid] = min(earliest[pid], year - ABOUT_MARGIN if precision == "approx" else min(year, end or year))
            else:
                del earliest[pid]
        elif year < earliest[pid] and not (birth and precision in ("before", "approx")):
            del earliest[pid]  # named before the birth, so one of the two is wrong
    for pid, year in con.execute("SELECT pr.person_id, r.year FROM person_records pr JOIN records r ON r.id = pr.record_id"):
        if year is not None and year < earliest.get(pid, year):
            del earliest[pid]
    return earliest


def _written(record: Dict[str, Any]) -> Optional[int]:
    """The latest year the entry can be from, None when its date does not say."""
    iso, text = record.get("date_iso") or "", _DASH.sub("-", record.get("date_text") or "").strip()
    if not text:  # the database keeps no precision, so a year or month can stand for "about"
        full = re.fullmatch(r"(\d{4})(-\d\d(-\d\d)?)?", iso)
        return int(full[1]) + (0 if full[3] else ABOUT_MARGIN) if full else None
    words = [fold_ascii(word) for word in re.findall(r"[^\W\d_]+", text)]  # "" for a word in another script
    if text.endswith(("-", "+")):
        return None
    republican = [ROMAN_MAP.get(year.upper()) or int(year if year.isdigit() else 0) for year in _REPUBLICAN.findall(fold_ascii(text))]
    known = _IN_DATES | (_REPUBLICAN_WORDS if republican else set())
    if any(word not in known and not word.startswith(_LATIN_MONTHS) for word in words):
        # "Mil huit cent vingt et le vingt quatre octobre": whoever recorded the entry has read it into the ISO date. A
        # full day counts as it is, and a year or month gets spare years. Not when the wording leaves the end open, or when
        # a year in figures stands beside a rough ISO date.
        full = re.fullmatch(r"(\d{4})(-\d\d(-\d\d)?)?", iso)
        if not full or any(word.startswith(_OPEN) or _DATE_WORDS.get(word) == "after" for word in words):
            return None
        if full[3]:
            return max([int(full[1]), *_years(text)])
        return None if _years(text) else int(full[1]) + ABOUT_MARGIN
    if any(_DATE_WORDS.get(word) == "after" for word in words) and (republican or parse_date(text)["precision"] != "range"):
        return None
    # Year X ended in September 1802.
    years = [1792 + year for year in republican] if all(1 <= year <= 14 for year in republican) else []
    # "1849-57" and "1849/50": the second year is short, and "1989-15" ends in the next century. "1849-05" is a month.
    for first, last in _SHORT_RANGE.findall(text):
        if int(last) > 12 or "/" in text:
            end = int(first[:2] + last)
            years.append(end if end >= int(first) else end + 100)
    years += _years(text)
    if not years:
        return None
    about = "?" in text or any(_DATE_WORDS.get(word) == "approx" for word in words)
    return max(years + _years(iso)) + (ABOUT_MARGIN if about else 0)


class NamesakeTexts:
    """Whether a text that has the name of a withheld person can mean them, by what the tree knows about the text.

    Two things rule the person out:

    - The date of a register entry, when it is before their birth. It vouches for the translation. A title or summary is
      written today and can say who copied the entry. It counts when the entry itself has the name, in its transcription
      or through a linked person who is not withheld. A title also counts when it has nothing but words for an act,
      names, places and numbers. A year in the text from the person's lifetime leaves the question open.
    - A published person with that name who is linked to the record, or whose note it is, whatever the date. Each of them
      explains one mention. It stays open when something near the name fits only the withheld person: a later year, a
      word such as "grandson" or "today", or a place or relative that the published person does not have.

    `translation`, `title`, `summary` and `notes` return (OLDER or NAMESAKE, "") when the text cannot mean the person, and
    otherwise (None, why the finding stays).
    """

    def __init__(self, con, records: Dict[str, Dict[str, Any]], withheld: WithheldNames, hidden: Collection[str], czech: bool):
        self._withheld, self._czech = withheld, czech
        self._earliest = _earliest_births(con, hidden)
        volumes = {}
        for vid, extra in con.execute("SELECT id, extra_json FROM volumes"):
            try:
                volumes[vid] = json.loads(extra or "{}").get("kind")
            except (ValueError, AttributeError):
                volumes[vid] = "external_tree"  # unreadable, so it vouches for nothing
        self._records = records
        self._year = {rid: _written(rec) for rid, rec in records.items()}
        self._official = {rid for rid, rec in records.items()
                          if rec.get("kind") in REGISTER_KINDS and rec.get("extraction_state") != "cited"
                          and volumes.get(rec.get("volume_id")) not in PRIVATE_VOLUMES}
        self._names: Dict[str, str] = {}
        self._name_words: Set[str] = set()
        everybody = []
        for row in con.execute("SELECT id, sex, full_name, given_name, surname, maiden_surname FROM persons"):
            pid, _, *names = row
            everybody.append(dict(zip(("id", "sex", "full_name", "given_name", "surname", "maiden_surname"), row)))
            if pid not in hidden:
                self._names[pid] = names[0]
            for word in _name_words(" ".join(name or "" for name in names)):
                self._name_words.update(_name_forms(word, czech))
        self._life = {r[0]: (r[1], r[2]) for r in con.execute("SELECT person_id, birth_year, death_year FROM person_computed")}
        self._place_words = {word for r in con.execute("SELECT name FROM places") for word in _name_words(r[0])}
        self._linked: Dict[str, Set[str]] = defaultdict(set)
        for pid, rid in con.execute("SELECT person_id, record_id FROM person_records UNION SELECT ep.person_id, ee.record_id "
                                    "FROM event_participants ep JOIN event_evidence ee ON ee.event_id = ep.event_id"):
            if pid in self._names:
                self._linked[rid].add(pid)
        self._places: Dict[str, Set[str]] = defaultdict(set)
        for pid, name in con.execute("SELECT DISTINCT ep.person_id, p.name FROM event_participants ep "
                                     "JOIN events e ON e.id = ep.event_id JOIN places p ON p.id = e.place_id"):
            self._places[pid].add(" ".join(_name_words(name)))
        self._kin: Dict[str, Set[str]] = defaultdict(set)
        for a, b in con.execute("SELECT from_person_id, to_person_id FROM relationships WHERE status = 'accepted'"):
            self._kin[a].add(b)
            self._kin[b].add(a)
        near = {other for pid in hidden for other in self._kin.get(pid, ())}
        self._relatives = WithheldNames([p for p in everybody if p["id"] in near], czech=czech)
        self._full_names = {p["id"]: p["full_name"] for p in everybody}

    def _by_date(self, rid: str, text: Any, pid: str) -> str:
        """Why the date of the record leaves it open whether the text means the person, or ""."""
        written, birth = self._year[rid], self._earliest.get(pid)
        if rid not in self._official:
            return "the record is no official entry"
        if written is None:
            record = self._records[rid]
            return ("the date of the record is not understood" if record.get("date_text") or record.get("date_iso")
                    else "the record has no date")
        if birth is None:
            return "the person has no earliest birth"
        if written >= birth:
            return "the record is from the person's lifetime"
        return "the text has a year from the person's lifetime" if any(year >= birth for year in _years(text)) else ""

    def _explained(self, text: Any, pid: str, people: Collection[str], written: Optional[int], note: bool = False) -> bool:
        """The published `people` with that name account for each mention, and nothing near a mention fits only `pid`."""
        same = [other for other in people if pid in self._withheld.find(self._names[other])]
        around = self._withheld.around(text, pid)
        if not around or len(around) > len(same):
            return False
        lives = [self._life.get(other, (None, None)) for other in same]
        latest = max([year for year in (written, *(death for _, death in lives)) if year is not None], default=None)
        born, own = self._earliest.get(pid), self._life.get(pid, (None, None))[0]
        for before, after, _ in around:
            for year in _years(before[-_NEAR:]) + _years(after[:_NEAR]):
                if year == own and all(birth != own for birth, _ in lives):
                    return False
                if (latest is None or year > latest) and (born is None or year >= born):
                    return False
            leading, following = _name_words(before)[-4:], _name_words(after)[:4]
            if any(word.startswith(_LATER) or word in _LATER_WORDS for word in leading + following):
                return False
            if note and any(word in _KIN_WORDS for word in leading):
                return False
        words = f" {' '.join(_name_words(text))} "
        shared = set().union(*(self._places.get(other, ()) for other in same))
        if any(place and f" {place} " in words for place in self._places.get(pid, set()) - shared):
            return False
        family = {self._full_names[k] for other in same for k in (other, *self._kin.get(other, ())) if k in self._full_names}
        return not any(self._full_names[k] not in family for k in self._relatives.find(text) & self._kin.get(pid, set()))

    def _settled(self, rid: str, text: Any, pid: str, why: str) -> Tuple[Optional[str], str]:
        if not why:
            return OLDER, ""
        return (NAMESAKE, "") if self._explained(text, pid, self._linked[rid], self._year[rid]) else (None, why)

    def translation(self, rid: str, text: Any, pid: str) -> Tuple[Optional[str], str]:
        return self._settled(rid, text, pid, self._by_date(rid, text, pid))

    def _description(self, rid: str, text: Any, pid: str) -> str:
        why = self._by_date(rid, text, pid)
        if why:
            return why
        readings = [self._records[rid].get(field) for field in ("orig_text", "translation_text")]
        known = max(0 if self._by_date(rid, reading, pid) else self._withheld.mentions(reading, pid) for reading in readings)
        # One mention more than the record has can be a remark about somebody else.
        return "" if self._withheld.mentions(text, pid) <= known else _TOO_OFTEN

    def summary(self, rid: str, text: Any, pid: str) -> Tuple[Optional[str], str]:
        return self._settled(rid, text, pid, self._description(rid, text, pid))

    def title(self, rid: str, text: Any, pid: str) -> Tuple[Optional[str], str]:
        why = self._description(rid, text, pid)
        return self._settled(rid, text, pid, "" if why == _TOO_OFTEN and self._only_an_act(str(text)) else why)

    def notes(self, owner: str, text: Any, pid: str) -> Tuple[Optional[str], str]:
        return (NAMESAKE, "") if self._explained(text, pid, [owner], None, note=True) else (None, "")

    def _only_an_act(self, title: str) -> bool:
        """"Baptism of Ann Moss, daughter of Jan Moss". One unknown word, as in "copied by", or a bracket is a doubt."""
        if re.search(r"[^\w\s.,:;'’*†+&/–-]", title):
            return False
        words = [(word, _fold(word)) for word in re.findall(r"[^\W\d_]+", title)]
        return (any(plain in _ACTS for _, plain in words) or bool(re.search(r"[*†]", title))) and all(
            plain in _ACTS or plain in _ACT_WORDS or word[0].isupper()
            and (plain in self._place_words or _text_forms(plain, self._czech) & self._name_words) for word, plain in words)


def _code(finding: Finding) -> str:
    """Belongs to one text in one place and one person, so an edit or the same words elsewhere need a new review."""
    return hashlib.sha256("\0".join(finding).encode("utf-8")).hexdigest()[:12]


class Findings:
    """The findings of one export that nobody has reviewed."""

    def __init__(self, found: Set[Finding], settled: Dict[Finding, str], reviewed: Collection[str], names: Dict[str, str],
                 namesakes: Dict[str, List[str]], withheld: WithheldNames, kept: Dict[Finding, str]):
        coded = sorted((finding, _code(finding)) for finding in found)
        self._open = [(finding, code) for finding, code in coded if code not in reviewed]
        self._reviewed = len(coded) - len(self._open)
        self._settled = Counter(settled.values())
        self._names, self._withheld, self._kept = names, withheld, kept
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
                            "withheld_people": len(people), "only_given_name_and_birth_year": sum(not any(place.by_name for place in self._withheld.around(text, pid)) for (_, text, pid), _ in self._open),
                            OLDER: self._settled[OLDER], NAMESAKE: self._settled[NAMESAKE], "reviewed": self._reviewed},
                "fields": dict(fields.most_common()),
                "kept": dict(Counter(self._kept[finding] for finding, _ in self._open if finding in self._kept).most_common()),
                "people": grouped}


def short_answer(review: Dict[str, Any], people: int = 10) -> Dict[str, Any]:
    """The report without names, texts and codes, for the terminal."""
    first = [{"id": p["id"], "findings": p["findings"], "texts": len(p["cases"]), "same_name_as": p["same_name_as"][:3],
              "for_example": p["cases"][0]["entries"][0]} for p in review["people"][:people]]
    more = len(review["people"]) - len(first)
    return {"summary": review["summary"], "fields": review["fields"], "kept": review["kept"], "people": first, **({"more_people": more} if more else {})}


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
