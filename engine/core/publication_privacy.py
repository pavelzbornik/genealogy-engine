"""Who shared publications withhold.

A privacy restriction from the source and the living rule are separate facts. Either one withholds a person.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from typing import Any, Collection, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple
from urllib.parse import unquote_plus

PRIVACY_API_VERSION = 1


def is_restricted(person: Mapping[str, Any]) -> bool:
    """True when the person's `privacy` is anything but "default", so an unknown value never publishes anyone."""
    return (person.get("privacy") or "default") != "default" or _event_kinds(person) is None


def _event_kinds(person):
    """None means the mark is unreadable. Withhold the whole person in that case."""
    kinds = person.get("restricted_events")
    extra = person.get("extra_json")
    if kinds is None and extra and "restricted_events" in extra:
        try:
            kinds = json.loads(extra).get("restricted_events")
        except (ValueError, AttributeError):
            return None
    if kinds is None:
        return []
    return kinds if isinstance(kinds, list) and all(isinstance(k, str) and k.strip() for k in kinds) else None


def restricted_events(person: Mapping[str, Any]) -> FrozenSet[str]:
    """Kinds of events the source restricted for this person (e.g. "birth"), from the canonical field or the
    `extra_json` column that sync stores it in. The marker carries no date, place or text."""
    return frozenset(_event_kinds(person) or ())


def is_withheld(person: Mapping[str, Any]) -> bool:
    """True when the person is living (`is_living`) or restricted."""
    return bool(person.get("is_living")) or is_restricted(person)


class SharedEditionBlocked(Exception):
    """A shared rendition failed clearance. `problems` name ids and rules, never the withheld values."""

    def __init__(self, problems: Sequence[str]):
        self.problems = list(problems)
        super().__init__("Shared edition blocked: " + "; ".join(self.problems))


def _plain(markup: str) -> str:
    text = re.sub(r"<(style|script)\b.*?</\1>", " ", markup, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))


def clearance_problems(markup: str, withheld: Iterable[Mapping[str, Any]], published_names: Collection[str],
                       labels: Iterable[str]) -> List[str]:
    """Clues to withheld people in generated shared output; an empty list means clearance passed.

    `withheld` are mappings with `id` and `full_name`. A name that a published person shares is no clue.
    Names are compared ignoring case and spacing.
    `labels` are proof-only wordings; each is looked for in the text and in the markup.
    This covers what a renderer generates. It cannot establish that free text, a scan or an image is safe.
    """
    def norm(value: Any) -> str:
        return " ".join(str(value or "").split()).casefold()

    text = norm(_plain(markup))
    published = {norm(n) for n in published_names}
    published_words = {w for n in published for w in n.split()}
    problems: List[str] = []
    for person in withheld:
        pid = str(person.get("id") or "")
        name = norm(person.get("full_name"))
        # The plain look first: a tree can hold thousands of living people, and a pattern for each is slow.
        if pid and f'p-{pid}"' in markup and re.search(r'(?:id="|#)p-%s"' % re.escape(pid), markup):
            problems.append(f"{pid}: anchor present in the shared file")
        # A one-word name (a surname-only record, say) counts unless a published name contains that word.
        if name and name in text and name not in published and (" " in name or name not in published_words) \
                and re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), text):
            problems.append(f"{pid}: name appears in the shared file")
    for label in labels:
        if label and (label in text or label in markup):
            problems.append(f"proof-only label present: {label!r}")
    return problems


# --- records that involve living people ---------------------------------------------------------------------------

_BIRTH_ACTS = frozenset({"birth", "baptism", "legitimation"})
_COUPLE_ACTS = frozenset({"marriage", "banns", "divorce"})
_DEATH_ACTS = frozenset({"death", "burial", "succession", "gravestone"})  # they are about someone who is dead
_HOUSEHOLDS = frozenset({"census", "residence"})
# Kinds of events that are one act. A divorce is written on a marriage act later, so it is an act of its own.
_ONE_ACT = (_BIRTH_ACTS, frozenset({"marriage", "banns"}), frozenset({"divorce"}), _DEATH_ACTS, _HOUSEHOLDS)
_NAMED_ROLES = frozenset({"father", "mother", "godparent", "witness", "midwife", "heir", "mentioned"})
_ACTING_ROLES = frozenset({"principal", "groom", "bride", "household_head", "deceased"})
_SUBJECT, _MENTIONED, _UNKNOWN = "subject", "mentioned", "unknown"


class RecordRule(NamedTuple):
    """What a book does with a record that involves living people."""
    treatment: str  # "left_out": it is about a living person. "reduced": it only mentions living people.
    dated: bool  # the event is a dead person's, so its date and volume may stay
    living: Tuple[str, ...]


def _own_event(record_kind: str, event_kind: str) -> bool:
    """Whether the event is what the record was written for, and not a marginal note or a fact beside it."""
    act = next((kinds for kinds in _ONE_ACT if record_kind in kinds), None)
    return act is None or event_kind in act


def _event_part(record_kind: str, role: str, event_kind: str, clear: bool) -> Tuple[int, str]:
    """(how much the link says, the person's part in the record) for a participant of an event that cites the record.
    `clear` means that the record's own event has its subjects, so nobody else can be one."""
    if role in _NAMED_ROLES:
        return 0, _MENTIONED
    if role not in _ACTING_ROLES | {"child", "spouse", "resident"}:
        return 0, _UNKNOWN
    own_event = _own_event(record_kind, event_kind)
    if record_kind in _DEATH_ACTS:
        # Whoever is alive is not the person who died, unless the tree says so.
        return 0, _SUBJECT if own_event and role in _ACTING_ROLES else _MENTIONED
    if not own_event:
        # A marriage in the margin of a birth act, or the trade of a father at a baptism.
        return (0, _MENTIONED) if clear else (1, _UNKNOWN)
    if role == "child":
        return 0, (_SUBJECT if record_kind in _BIRTH_ACTS else
                   _MENTIONED if record_kind in _HOUSEHOLDS | _COUPLE_ACTS else _UNKNOWN)
    if role == "spouse":
        return 0, (_SUBJECT if record_kind in _COUPLE_ACTS else
                   _MENTIONED if record_kind in _BIRTH_ACTS | _HOUSEHOLDS else _UNKNOWN)
    if role == "resident":
        return 0, _MENTIONED if record_kind in _HOUSEHOLDS else _SUBJECT
    return 0, _SUBJECT


def _relative_part(record_kind: str, end: str) -> str:
    """The part of a person whose parent or couple link cites the record."""
    if record_kind in _DEATH_ACTS:
        return _MENTIONED
    if end == "child":
        return _SUBJECT if record_kind in _BIRTH_ACTS else _MENTIONED if record_kind in _HOUSEHOLDS else _UNKNOWN
    if end == "parent":
        return _MENTIONED if record_kind in _BIRTH_ACTS | {"marriage", "banns"} else _UNKNOWN
    return _SUBJECT if record_kind in _COUPLE_ACTS else _MENTIONED if record_kind in _BIRTH_ACTS else _UNKNOWN


def _part(record_kind: str, links: Iterable[Tuple[str, str, str]], clear: bool) -> str:
    """One answer from all links of a person: any link that makes them the subject wins, then the clearest link."""
    ranked = []
    for via, role, event_kind in links:
        if via == "event":
            ranked.append(_event_part(record_kind, role, event_kind or record_kind, clear))
        elif via == "relationship":
            ranked.append((2, _relative_part(record_kind, role)))
        else:  # linked by hand: the stored role is always "mentioned", so it says nothing
            ranked.append((3, _MENTIONED if record_kind in _DEATH_ACTS else _UNKNOWN))
    parts = {part for _, part in ranked}
    if _SUBJECT in parts:
        return _SUBJECT
    best = {part for rank, part in ranked if rank == min(ranked)[0]}
    return _UNKNOWN if _UNKNOWN in best else _MENTIONED


def officiant_links(con: Any) -> Set[Tuple[str, str]]:
    """(record id, person id) of everyone who is in a record only as the officiant. An official without dates counts
    as living, so they never decide what a book prints of a record."""
    roles: Dict[Tuple[str, str], Set[str]] = {}
    for rid, pid, via, role in con.execute(
            "SELECT record_id, person_id, via, role FROM person_records WHERE (record_id, person_id) IN "
            "(SELECT record_id, person_id FROM person_records WHERE role = 'officiant')"):
        if via != "legacy":
            roles.setdefault((rid, pid), set()).add(role)
    return {key for key, found in roles.items() if found == {"officiant"}}


def living_record_rules(con: Any) -> Dict[str, RecordRule]:
    """{record id: rule} for every public record that involves a living person other than as its officiant.

    A record about a living person stays out of a book. One that only mentions living people is reduced to a plain
    source. A person whose part is unclear counts as the subject. docs/book-export.md lists the roles by kind.
    """
    involved = ("SELECT pr.record_id FROM person_records pr JOIN persons p ON p.id = pr.person_id "
                "LEFT JOIN person_computed c ON c.person_id = p.id WHERE coalesce(c.is_living, 1)")
    kinds = {rid: str(kind or "other").lower() for rid, kind in con.execute(
        f"SELECT id, kind FROM records WHERE private = 0 AND id IN ({involved})")}
    if not kinds:
        return {}
    officiants = officiant_links(con)
    living = {pid for (pid,) in con.execute(
        "SELECT p.id FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id WHERE coalesce(c.is_living, 1)")}
    links: Dict[str, Dict[str, Set[Tuple[str, str, str]]]] = {}
    known: Set[Tuple[str, str, str]] = set()

    def link(rid: str, pid: str, via: str, role: str, event_kind: str = "") -> None:
        if rid in kinds and (rid, pid) not in officiants and role != "officiant":
            links.setdefault(rid, {}).setdefault(pid, set()).add((via, role, event_kind))

    main: Dict[str, Set[str]] = {}  # the subjects of each act's own accepted event
    for rid, pid, role, kind, status in con.execute(
            f"SELECT ee.record_id, ep.person_id, ep.role, e.kind, e.status FROM event_evidence ee JOIN events e ON e.id = ee.event_id "
            f"JOIN event_participants ep ON ep.event_id = e.id WHERE ee.record_id IN ({involved})"):
        known.add((rid, pid, "event"))
        kind = str(kind or "").lower()
        link(rid, pid, "event", role or "", kind)
        if rid in kinds and status == "accepted" and _own_event(kinds[rid], kind) \
                and _event_part(kinds[rid], role or "", kind, False)[1] == _SUBJECT:
            main.setdefault(rid, set()).add(pid)
    # `person_records` stores the parent's role for both ends of a parent link, so the ends come from the link itself.
    for rid, kind, first, second in con.execute(
            f"SELECT re.record_id, r.kind, r.from_person_id, r.to_person_id FROM relationship_evidence re "
            f"JOIN relationships r ON r.id = re.relationship_id WHERE re.record_id IN ({involved})"):
        ends = ("parent", "child") if kind == "parent_child" else ("partner", "partner")
        for pid, end in zip((first, second), ends):
            known.add((rid, pid, "relationship"))
            link(rid, pid, "relationship", end)
    for rid, pid, via, role in con.execute(
            f"SELECT record_id, person_id, via, role FROM person_records WHERE record_id IN ({involved})"):
        if (rid, pid, via) not in known:
            link(rid, pid, via, role or "")

    rules = {}
    for rid, people in links.items():
        kind = kinds[rid]
        # A household can have several heads or principals, so there an unclear part stays unclear.
        needed = 1 if kind in _BIRTH_ACTS else 2 if kind in _COUPLE_ACTS else None
        clear = needed is not None and len(main.get(rid, ())) >= needed
        parts = {pid: _part(kind, found, clear) for pid, found in people.items()}
        shown = tuple(sorted(pid for pid in parts if pid in living))
        if not shown:
            continue
        about = any(parts[pid] != _MENTIONED for pid in shown)
        dated = any(part == _SUBJECT or kind == "census" for pid, part in parts.items() if pid not in living)
        rules[rid] = RecordRule("left_out" if about else "reduced", dated and not about, shown)
    return rules


# The elements in which a book prints the text of a story.
_STORY_TEXT = re.compile(r'<(p|div|h4) class="(?:story-lead|prose-p|pull-quote|story-h4)">.*?</\1>', re.S)


def record_problems(markup: str, images: Iterable[str], printed_ids: Collection[str],
                    records: Iterable[Mapping[str, Any]], names: Iterable[str] = ()) -> List[str]:
    """Traces of records about, or mentioning, living people in a shared book; an empty list means none.

    `records` are mappings with `id`, `left_out`, `url`, `summary`, `title` (summary and title empty when a printable
    record has the same) and `dates`, the forms the exact date is printed in. `images` are the source files of the
    printed pictures, `printed_ids` the records the book lists and `names` the published names, which a short summary
    can consist of. The text of stories is not searched for summaries and titles: the author wrote it and has to judge
    it. This cannot tell what an image shows, or recognise a copy of a scan under another name.
    """
    def norm(value: Any) -> str:
        return " ".join(str(value or "").split()).casefold()

    generated = _STORY_TEXT.sub(" ", markup)
    text, published = norm(_plain(generated)), {norm(name) for name in names}
    links = {html.unescape(href).strip() for href in re.findall(r'href="([^"]*)"', markup)}
    scans = {re.split(r"[\\/]", str(path))[-1].rsplit(".", 1)[0] for path in images}
    words = text.split(" ")
    runs = {" ".join(words[i:i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)}
    nodes = {norm(html.unescape(node)) for node in re.findall(r">([^<>]+)<", generated)}

    def printed(phrase: str) -> bool:
        """Whether the phrase is in the text. A tree can hold many thousands of records, so the words inside the phrase,
        which punctuation cannot touch, are looked up before the whole text is searched."""
        inner = phrase.split(" ")[1:-1][:3]
        return (not inner or " ".join(inner) in runs) and phrase in text

    problems: List[str] = []
    for record in records:
        rid = str(record["id"])
        summary, title = norm(record.get("summary")), norm(record.get("title"))
        if rid in scans:
            problems.append(f"{rid}: scan of a record that involves a living person")
        if record.get("url") and record["url"] in links:
            problems.append(f"{rid}: link to a page that names a living person")
        # A short summary can be part of any sentence, so it counts when it stands alone.
        if printed(summary) if len(summary) >= 40 else (summary.count(" ") > 1 and summary in nodes and summary not in published):
            problems.append(f"{rid}: summary of a record that involves a living person")
        if record.get("left_out"):
            dates = [norm(d) for d in record.get("dates") or () if d]
            if rid in printed_ids:
                problems.append(f"{rid}: record about a living person is listed")
            elif title and printed(title) and any(
                    d in text[max(0, m.start() - 200):m.end() + 200] for m in re.finditer(re.escape(title), text) for d in dates):
                problems.append(f"{rid}: title and date of a record about a living person")
    return problems


_LETTERS = str.maketrans({"đ": "d", "ð": "d", "ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th"})
_WORD = re.compile(r"[^\W\d_]+|\d+")
_CZECH_ENDINGS = ("ovi", "eho", "emu", "iho", "imu", "ymi", "imi", "ych", "em", "im", "ym", "ou", "uv",
                  "a", "e", "i", "o", "u", "y")
# "scan 1938", "a tree of the year 1938": what a four-digit number belongs to when it is no birth year, and the words
# that can stand between the two.
_NUMBERED = frozenset("""sn snimek snimku scan image img obr fol folio str strana page pag inv sign cislo no nr cp opis opisu
    kopie copy extract vypis vypisu rodokmen rodokmenu tree index census scitani matrika matriky register registre""".split())
_BIRTH = re.compile(r"nar|roz$|rozen|rodi|rod$|born|birth|bapt|krt|krest|pokrt|naiss|naqu|geb|nat[aou]?$|b$|n$|nee?$|ne[es]$")
_FILLERS = frozenset("z ze roku r v of from the year c cislo no nr de du l an annee".split())
_CONTEXT = 200  # characters kept on each side of a name
_LINKS = frozenset("a i et and und e y avec with mit con s se".split())  # they lead to another person
_YEAR_REACH = 40  # characters between a given name and a birth year that belong together

Forms = FrozenSet[str]


def _plain_letters(text: Any) -> str:
    """The text without accents and invisible characters, in its own case."""
    parts = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in parts if unicodedata.category(c) not in ("Mn", "Cf"))


def _fold(text: Any) -> str:
    """Lower case without accents. Other scripts stay, unlike in `calendars.fold_ascii`."""
    return _plain_letters(text).casefold().translate(_LETTERS)


def _name_words(text: Any) -> Tuple[str, ...]:
    return tuple(_WORD.findall(_fold(text)))


def _without_fleeting_e(word: str) -> str:
    """Pavel and Pavl(a), Marek and Mark(a)."""
    return re.sub(r"(?<=[^aeiouy])e(?=[lkrcn]$)", "", word) if len(word) > 3 else word


@lru_cache(maxsize=100_000)
def _text_forms(word: str, czech: bool) -> Forms:
    """What a word in a text can be a case of."""
    cut = {word[:-len(end)] for end in _CZECH_ENDINGS if word.endswith(end) and len(word) - len(end) > 1} if czech else set()
    return frozenset({word} | {_without_fleeting_e(w) for w in cut | {word}} if czech else {word})


@lru_cache(maxsize=200_000)
def _word_forms(word: str, capital: bool, czech: bool) -> Forms:
    """What a word in a text can match: a case of a name, "=" and the word itself, or "^" and a capital initial."""
    return _text_forms(word, czech) | {"=" + word} | ({"^" + word} if capital else set())


@lru_cache(maxsize=100_000)
def _name_forms(word: str, czech: bool) -> Forms:
    stem = word[:-1] if czech and len(word) > 2 and word[-1] in "aeiouy" else word
    return frozenset({word, _without_fleeting_e(stem)} if czech else {word})


@lru_cache(maxsize=100_000)
def _surname_forms(word: str, sex: str, czech: bool) -> Forms:
    """As `_name_forms`, but a Czech surname has other endings for a woman ("Novákové", "Dlouhé") than for a man
    ("Nováka", "Dlouhého"). A form after "=" has to stand in the text exactly. "Novákovi" can be both."""
    if not czech or len(word) < 3:
        return _name_forms(word, czech)
    stem = word[:-1]
    if sex == "F" or sex != "M" and word.endswith("ova"):
        if word.endswith("ova"):
            exact = {stem + end for end in ("a", "e", "ou", "i")}
        else:
            bare = {stem if word[-1] in "aeiouy" else word, _without_fleeting_e(word)}
            exact = {word} | {b + "ov" + end for b in bare for end in ("a", "e", "ou", "i")}
            if word[-1] in "ay":
                exact |= {stem + end for end in ("a", "e", "ou")}
    elif word.endswith("y"):
        exact = {stem + end for end in ("y", "eho", "emu", "ym", "em", "ych", "ymi")}
    else:
        return _name_forms(word, czech)
    return frozenset("=" + form for form in exact)


class _Name(NamedTuple):
    """One way to write a person's name. `surname_first` is None when the words are written as one."""
    parts: Tuple[Forms, ...]
    pid: str
    first: int = 1  # words before the space or comma between given name and surname
    gap: bool = False  # one more word stands there
    surname_first: Optional[bool] = None


class _Place(NamedTuple):
    """Where a text names a person: the folded text on both sides, and whether it is a name or only the given name
    beside the birth year."""
    before: str
    after: str
    by_name: bool


class _Word(NamedTuple):
    folded: str
    start: int
    end: int
    capital: bool


def _alternatives(value: Any) -> List[Tuple[str, ...]]:
    """The name without its parentheses, and what they hold: "Jana (Hana)" is Jana or Hana."""
    text = str(value or "")
    return [w for w in map(_name_words, [re.sub(r"\([^)]*\)", " ", text), *re.findall(r"\(([^)]*)\)", text)]) if w]


class WithheldNames:
    """Finds names of withheld people in plain text, for exports that pass on what people wrote.

    `clearance_problems` looks for each full name in one finished page. This class checks many short texts against
    all names at once. It ignores case, accents and punctuation, and it knows a person by

    - given name and surname or maiden name in either order, also with one more word between them ("Pavel Karel Novák",
      or "Novák, Ing. Pavel" with a comma after the surname). A given name directly in front ("Jan Pavel Novák") makes it
      somebody else, and so does a comma or another surname between two people ("Jan Novák, Pavel and ..."),
    - for a given name of several parts, all parts or their initials in capitals ("Jean-Claude Moss", "Jean Claude Moss", "J.-C. Moss").
      The first part alone counts only while no published name has it with the same surname,
    - the full name and each recorded name variant,
    - the first given name within 40 characters of the birth year, unless it is part of a name in `published_names` and
      the number is said to be something else ("Josef Moss, scan 1938").

    `czech=True` also accepts common Czech case endings ("Pavla Nováka"), for a surname those of the person's `sex`. A name of one word counts unless a name in
    `published_names` contains that word, as in `clearance_problems`. It can't find a given name on its own, a
    nickname that is not recorded, or a description such as "his eldest grandson".
    """

    def __init__(self, people: Iterable[Mapping[str, Any]], published_names: Iterable[str] = (), czech: bool = False):
        self._czech = czech
        self._names: Dict[str, Set[_Name]] = {}
        self._given: Set[str] = set()    # forms of the given names and surnames in the tree
        self._family: Set[str] = set()
        self._years: Dict[str, List[Tuple[Forms, str]]] = {}
        self._found: Dict[str, Counter] = {}
        self._mentions: Dict[str, Dict[str, List[_Place]]] = {}
        self._others: Dict[str, Set[Tuple[Tuple[Forms, ...], int]]] = {}  # published names by given name, and its place
        published: Set[str] = set()
        self._ends: Set[Tuple[str, Tuple[str, ...]]] = set()  # first word of each published name, with every ending
        for words in {_name_words(name) for name in published_names}:
            published.update(words)
            self._ends.update((words[0], words[n:]) for n in range(1, len(words)))
            if len(words) > 1:
                forms = tuple(_name_forms(w, czech) for w in words)
                self._given |= forms[0]
                self._family |= forms[-1]
                for form in forms[0]:
                    self._others.setdefault(form, set()).update(((forms, 0), ((forms[-1], forms[0]), 1)))
        for person in people:
            self._add(person, published)

    def _add(self, person: Mapping[str, Any], published: Set[str]) -> None:
        pid = str(person["id"])
        variants = [v.get("name") if isinstance(v, Mapping) else v for v in person.get("name_variants") or ()]
        whole = {w for v in (person.get("full_name"), *variants) for w in _alternatives(v)}
        single = [w for v in variants for w in _alternatives(v) if len(w) == 1]
        given = _alternatives(person.get("given_name"))
        family = _alternatives(person.get("surname")) + _alternatives(person.get("maiden_surname"))
        sex = str(person.get("sex") or "")

        def as_given(words: Tuple[str, ...]) -> Tuple[Forms, ...]:
            return tuple(_name_forms(w, self._czech) for w in words)

        def as_surname(words: Tuple[str, ...]) -> Tuple[Forms, ...]:
            return tuple(_surname_forms(w, sex, self._czech) for w in words)

        def index(first: Tuple[Forms, ...], last: Tuple[Forms, ...], gap: bool = False) -> None:
            self._index(_Name(first + last, pid, len(first), gap, False))
            self._index(_Name(last + first, pid, len(last), gap, True))

        for words in given:
            for form in as_given(words[:1]):
                self._given |= form
        for words in family:
            self._family |= _name_forms(words[-1], self._czech)
        for first in given + single:
            for last in family + single:
                if first == last:
                    continue
                # "Jean Moss" is no evidence for Jean-Claude Moss when a published Jean Moss exists.
                short = {first[:1]} if len(first) == 1 or (first[0], last) not in self._ends else set()
                for g in {first} | short:
                    index(as_given(g), as_surname(last))
                    index(as_given(g), as_surname(last), gap=True)
                    for joined in ("".join(g + last), "".join(last + g)):
                        if len(joined) >= 8:  # an address or a file name; a shorter one is too often another word
                            self._index(_Name((frozenset({joined}),), pid))
                if len(first) > 1:
                    initials = tuple(frozenset({"^" + w[0]}) for w in first)
                    index(initials, as_surname(last))
                    index(as_given(first[:1]) + initials[1:], as_surname(last))
        given_words = {w for words in given for w in words}
        for words in whole:
            if len(words) == 1:
                if len(words[0]) > 2 and words[0] not in published and not (given and family):
                    self._index(_Name(as_given(words), pid))
            elif any(len(w) > 1 for w in words):  # not "N. N."
                last = as_given(words[-1:]) if words[-1] in given_words else as_surname(words[-1:])
                self._index(_Name(as_given(words[:-1]) + last, pid, len(words) - 1, False, False))
        year = person.get("birth_year")
        if year:
            for first in given + single:
                if len(first[0]) > 1:
                    self._years.setdefault(str(year), []).append((_name_forms(first[0], self._czech), pid))

    def _index(self, name: _Name) -> None:
        for form in name.parts[0]:
            self._names.setdefault(form, set()).add(name)

    def find(self, text: Any) -> FrozenSet[str]:
        """Ids of the withheld people whose name is in the text."""
        return frozenset(self.matches(text))

    def matches(self, text: Any) -> Counter:
        """How often the text names each withheld person, by id. More matches than its parts have means that the parts
        say something new together."""
        text = str(text or "")
        if text not in self._found:
            readings = {text}
            if "<" in text or "&" in text:
                readings.add(_plain(text))
            if "%" in text or "+" in text:
                readings.add(unquote_plus(text))
            found: Counter = Counter()
            mentions: Dict[str, List[_Place]] = {}
            for reading in readings:
                in_reading, named = self._scan(reading)
                found |= in_reading
                mentions.update((pid, places) for pid, places in named.items() if len(places) > len(mentions.get(pid, ())))
            self._found[text], self._mentions[text] = found, mentions
        return self._found[text]

    def around(self, text: Any, pid: str) -> List[_Place]:
        """The separate places in the text that name the person."""
        self.matches(text)
        return self._mentions[str(text or "")].get(pid, [])

    def mentions(self, text: Any, pid: str) -> int:
        """How many separate places name the person. `matches` counts one place once per fitting form of the name."""
        return len(self.around(text, pid))

    def _scan(self, text: str) -> Tuple[Counter, Dict[str, List[_Place]]]:
        text = _plain_letters(text)
        words = [_Word(m.group().casefold().translate(_LETTERS), m.start(), m.end(), m.group()[0].isupper())
                 for m in _WORD.finditer(text)]
        forms = [_word_forms(w.folded, w.capital, self._czech) for w in words]

        def at(start: int, name: Sequence[Forms]) -> bool:
            return len(forms) >= start + len(name) and all(forms[start + i] & part for i, part in enumerate(name))

        found: Counter = Counter()
        mentions: Dict[str, List[_Place]] = {}
        spans: Dict[str, List[Tuple[int, int]]] = {}  # by person: end and start of each match, in words
        beside_year: Dict[str, Set[int]] = {}
        for i, here in enumerate(forms):
            for name in {entry for form in here for entry in self._names.get(form, ())}:
                if (at(i, name.parts[:name.first]) and at(i + name.first + name.gap, name.parts[name.first:])
                        and self._one_person(text, words, forms, i, name)):
                    found[name.pid] += 1
                    spans.setdefault(name.pid, []).append((i + len(name.parts) + name.gap, i))
            for given, pid in self._years.get(words[i].folded, ()):
                near = self._near(text, words, forms, i, given, at)
                if near:
                    found[pid] += len(near)
                    beside_year.setdefault(pid, set()).update(near)
        for pid in found:
            places, free = [], 0
            for end, start in sorted(spans.get(pid, ())):
                if start >= free:
                    places.append((start, end, True))
                    free = end
            places += [(i, i + 1, False) for i in sorted(beside_year.get(pid, ())) if not any(a <= i < b for a, b, _ in places)]
            mentions[pid] = [_Place(_fold(text[max(0, words[a].start - _CONTEXT):words[a].start]),
                                    _fold(text[words[b - 1].end:words[b - 1].end + _CONTEXT]), by_name) for a, b, by_name in places]
        return found, mentions

    def _one_person(self, text: str, words: List[_Word], forms: List[Forms], start: int, name: _Name) -> bool:
        """The words of the match belong to one person, by what stands between, before and after them."""
        if name.surname_first is None:
            return True
        middle, end = start + name.first, start + len(name.parts) + name.gap

        def between(i: int) -> str:  # what stands in front of word i
            return text[words[i - 1].end:words[i].start]

        def touches(i: int) -> bool:
            return 0 < i < len(words) and not between(i).strip(" \t\n\r\xa0-")

        if name.gap and (not words[middle].folded.isalpha() or words[middle].folded in _LINKS):
            return False
        if name.surname_first:
            if name.gap and "," not in between(middle):
                return False
            # "Petit, Jean Roux" and "Petit, Jean-Marc": the given name goes on as somebody else's.
            if touches(end) and ("-" in between(end) or words[end].capital and forms[end] & self._family):
                return False
        elif name.gap and any("," in between(i) for i in range(start + 1, end)):
            return False
        if touches(start):
            if "-" in between(start) and not name.surname_first:
                return False
            if words[start - 1].capital and forms[start - 1] & self._given:
                return False
        return True

    def _near(self, text: str, words: List[_Word], forms: List[Forms], year: int, given: Forms, at) -> List[int]:
        """Where the given name stands near the year."""
        places = []
        for step in (-1, 1):
            i = year + step
            while 0 <= i < len(words):
                gap = words[year][1] - words[i][2] if step < 0 else words[i][1] - words[year][2]
                if gap > _YEAR_REACH:
                    break
                if forms[i] & given and not self._somebody_else(text, words, forms, i, year, at):
                    places.append(i)
                i += step
        return places

    def _somebody_else(self, text: str, words: List[_Word], forms: List[Forms], i: int, year: int, at) -> bool:
        """The given name at `i` is part of a published person's name, and the number is said to be no birth year. A
        married or changed name can be unknown to the tree, so any other wording leaves the question open."""
        if not any(i >= place and at(i - place, name) for form in forms[i] for name, place in self._others.get(form, ())):
            return False
        # From three words before the first of the two to three words after the last, nothing may speak of a birth.
        low, high = max(0, min(i, year) - 3), min(len(words), max(i, year) + 4)
        span = text[words[low - 1].end if low else 0:words[high].start if high < len(words) else len(text)]
        if "*" in span or any(_BIRTH.match(word.folded) for word in words[low:high]):
            return False
        before = year - 1
        while before >= 0 and words[before][0] in _FILLERS - _NUMBERED:
            before -= 1
        return before >= 0 and words[before][0] in _NUMBERED
