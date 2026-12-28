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
from typing import Any, Collection, Dict, FrozenSet, Iterable, List, Mapping, Sequence, Set, Tuple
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
_YEAR_REACH = 40  # characters between a given name and a birth year that belong together

Forms = FrozenSet[str]


def _fold(text: Any) -> str:
    """Lower case without accents. Other scripts stay, unlike in `calendars.fold_ascii`."""
    plain = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in plain if unicodedata.category(c) not in ("Mn", "Cf")).casefold().translate(_LETTERS)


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


@lru_cache(maxsize=100_000)
def _name_forms(word: str, czech: bool) -> Forms:
    stem = word[:-1] if czech and len(word) > 2 and word[-1] in "aeiouy" else word
    return frozenset({word, _without_fleeting_e(stem)} if czech else {word})


def _alternatives(value: Any) -> List[Tuple[str, ...]]:
    """The name without its parentheses, and what they hold: "Jana (Hana)" is Jana or Hana."""
    text = str(value or "")
    return [w for w in map(_name_words, [re.sub(r"\([^)]*\)", " ", text), *re.findall(r"\(([^)]*)\)", text)]) if w]


class WithheldNames:
    """Finds names of withheld people in plain text, for exports that pass on what people wrote.

    `clearance_problems` looks for each full name in one finished page. This class checks many short texts against
    all names at once. It ignores case, accents and punctuation, and it knows a person by

    - given name and surname or maiden name in either order, also with one more word between them ("Pavel Karel Novák";
      with the surname first only after a comma, "Novák, Ing. Pavel", or "Karel Novák and Pavel Dvořák" would count),
    - for a given name of several parts, all parts or their initials ("Jean-Claude Moss", "Jean Claude Moss", "J.-C. Moss").
      The first part alone counts only while no published name has it with the same surname,
    - the full name and each recorded name variant,
    - the first given name within 40 characters of the birth year, unless it is part of a name in `published_names` and
      the number is said to be something else ("Josef Moss, scan 1938").

    `czech=True` also accepts common Czech case endings ("Pavla Nováka"). A name of one word counts unless a name in
    `published_names` contains that word, as in `clearance_problems`. It can't find a given name on its own, a
    nickname that is not recorded, or a description such as "his eldest grandson".
    """

    def __init__(self, people: Iterable[Mapping[str, Any]], published_names: Iterable[str] = (), czech: bool = False):
        self._czech = czech
        self._names: Dict[str, Set[Tuple[Tuple[Forms, ...], int, str]]] = {}
        self._years: Dict[str, List[Tuple[Forms, str]]] = {}
        self._found: Dict[str, Counter] = {}
        self._mentions: Dict[str, Dict[str, List[Tuple[str, str]]]] = {}
        self._others: Dict[str, Set[Tuple[Tuple[Forms, ...], int]]] = {}  # published names by given name, and its place
        published: Set[str] = set()
        self._ends: Set[Tuple[str, Tuple[str, ...]]] = set()  # first word of each published name, with every ending
        for words in {_name_words(name) for name in published_names}:
            published.update(words)
            self._ends.update((words[0], words[n:]) for n in range(1, len(words)))
            if len(words) > 1:
                forms = tuple(_name_forms(w, czech) for w in words)
                for form in forms[0]:
                    self._others.setdefault(form, set()).update(((forms, 0), ((forms[-1], forms[0]), 1)))
        for person in people:
            self._add(person, published)

    def _add(self, person: Mapping[str, Any], published: Set[str]) -> None:
        pid = str(person["id"])
        variants = [v.get("name") if isinstance(v, Mapping) else v for v in person.get("name_variants") or ()]
        whole = [w for v in (person.get("full_name"), *variants) for w in _alternatives(v)]
        single = [w for v in variants for w in _alternatives(v) if len(w) == 1]
        given = _alternatives(person.get("given_name"))
        family = _alternatives(person.get("surname")) + _alternatives(person.get("maiden_surname"))
        for first in given + single:
            for last in family + single:
                if first != last:
                    # "Jean Moss" is no evidence for Jean-Claude Moss when a published Jean Moss exists.
                    short = {first[:1]} if len(first) == 1 or (first[0], last) not in self._ends else set()
                    for g in {first} | short:
                        whole += [g + last, last + g]
                        self._index(g + last, pid, gap=len(g))
                        self._index(last + g, pid, gap=-len(last))
                    if len(first) > 1:
                        letters = tuple(w[0] for w in first)
                        for g in (letters, first[:1] + letters[1:], ("".join(letters),)):
                            self._index(g + last, pid)
                            self._index(last + g, pid)
        for words in set(whole):
            if len(words) > 1:
                self._index(words, pid)
                joined = "".join(words)
                if len(joined) >= 8:  # an address or a file name; a shorter one is too often another word
                    self._index((joined,), pid)
            elif len(words[0]) > 2 and words[0] not in published and not (given and family):
                self._index(words, pid)
        year = person.get("birth_year")
        if year:
            for first in given + single:
                if len(first[0]) > 1:
                    self._years.setdefault(str(year), []).append((_name_forms(first[0], self._czech), pid))

    def _index(self, words: Tuple[str, ...], pid: str, gap: int = 0) -> None:
        """`gap` is how many words stand before the extra word, negative when a comma has to follow them."""
        if all(len(w) == 1 for w in words):  # "N. N."
            return
        forms = tuple(_name_forms(w, self._czech) for w in words)
        for form in forms[0]:
            self._names.setdefault(form, set()).add((forms, gap, pid))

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
            mentions: Dict[str, List[Tuple[str, str]]] = {}
            for reading in readings:
                in_reading, named = self._scan(reading)
                found |= in_reading
                mentions.update((pid, places) for pid, places in named.items() if len(places) > len(mentions.get(pid, ())))
            self._found[text], self._mentions[text] = found, mentions
        return self._found[text]

    def around(self, text: Any, pid: str) -> List[Tuple[str, str]]:
        """The separate places in the text that name the person, each as the folded text before and after the name."""
        self.matches(text)
        return self._mentions[str(text or "")].get(pid, [])

    def mentions(self, text: Any, pid: str) -> int:
        """How many separate places name the person. `matches` counts one place once per fitting form of the name, and a
        given name beside the birth year too."""
        return len(self.around(text, pid))

    def _scan(self, text: str) -> Tuple[Counter, Dict[str, List[Tuple[str, str]]]]:
        text = _fold(text)
        words = [(m.group(), m.start(), m.end()) for m in _WORD.finditer(text)]
        forms = [_text_forms(w, self._czech) for w, _, _ in words]

        def at(start: int, name: Sequence[Forms]) -> bool:
            return len(forms) >= start + len(name) and all(forms[start + i] & part for i, part in enumerate(name))

        def matches(start: int, name: Tuple[Forms, ...], gap: int) -> bool:
            if not gap:
                return at(start, name)
            extra = start + abs(gap)
            return (at(start, name[:abs(gap)]) and at(extra + 1, name[abs(gap):]) and words[extra][0].isalpha()
                    and (gap > 0 or text[words[extra - 1][2]] == ","))

        found: Counter = Counter()
        mentions: Dict[str, List[Tuple[str, str]]] = {}
        spans: Dict[str, List[Tuple[int, int]]] = {}  # by person: end and start of each match, in words
        for i, here in enumerate(forms):
            for name, gap, pid in {entry for form in here for entry in self._names.get(form, ())}:
                if matches(i, name, gap):
                    found[pid] += 1
                    spans.setdefault(pid, []).append((i + len(name) + bool(gap), i))
            for given, pid in self._years.get(words[i][0], ()):
                near = self._near(text, words, forms, i, given, at)
                if near:
                    found[pid] += near
        for pid, places in spans.items():
            free = 0
            for end, start in sorted(places):
                if start >= free:
                    mentions.setdefault(pid, []).append((text[:words[start][1]], text[words[end - 1][2]:]))
                    free = end
        return found, mentions

    def _near(self, text: str, words: List[Tuple[str, int, int]], forms: List[Forms], year: int, given: Forms, at) -> int:
        """How often the given name stands near the year."""
        count = 0
        for step in (-1, 1):
            i = year + step
            while 0 <= i < len(words):
                gap = words[year][1] - words[i][2] if step < 0 else words[i][1] - words[year][2]
                if gap > _YEAR_REACH:
                    break
                if forms[i] & given and not self._somebody_else(text, words, forms, i, year, at):
                    count += 1
                i += step
        return count

    def _somebody_else(self, text: str, words: List[Tuple[str, int, int]], forms: List[Forms], i: int, year: int, at) -> bool:
        """The given name at `i` is part of a published person's name, and the number is said to be no birth year. A
        married or changed name can be unknown to the tree, so any other wording leaves the question open."""
        if not any(i >= place and at(i - place, name) for form in forms[i] for name, place in self._others.get(form, ())):
            return False
        # From three words before the first of the two to three words after the last, nothing may speak of a birth.
        around = words[max(0, min(i, year) - 3):max(i, year) + 4]
        if "*" in text[max(0, around[0][1] - 2):around[-1][2] + 2] or any(_BIRTH.match(word) for word, _, _ in around):
            return False
        before = year - 1
        while before >= 0 and words[before][0] in _FILLERS - _NUMBERED:
            before -= 1
        return before >= 0 and words[before][0] in _NUMBERED
