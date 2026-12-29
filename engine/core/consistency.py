"""Cross-record consistency: what each record says about a participant, compared across one person's records.

A participant's `recorded` object holds the name and origin as that record writes them. Forms of one person are
normalised (diacritics, bracket readings, the adapters' spelling pairs and case endings, given-name equivalents)
and grouped; an abbreviated word (`Joh.`, `Nepom:`) matches any word it begins. A person is inconsistent when the
forms make 3 or more groups, or 2 groups of one form each: a majority reading is normal, three readings of one name
from three scans is a misreading to check on the scans. Origins and house numbers change over a life, so they are
inconsistent only when a reading comes back after another one had replaced it (A, B, A).
"""
from __future__ import annotations

import difflib
import functools
import hashlib
import itertools
import json
import math
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from typing import AbstractSet, Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from .extraction_coverage import _fold, name_key
from .numbers import FRACTIONS_RE, parse_ages
from .ontology import Ontology

RECORDED_KEYS = ("given", "surname", "birth_surname", "origin", "origin_place_id", "house")
# Rule per compared part; `cross_record_*` rules are `info`: they list, they never block a write.
PART_RULES = {"given": "cross_record_name", "surname": "cross_record_name",
              "birth_surname": "cross_record_birth_surname", "birth_year": "cross_record_birth_year",
              "origin": "cross_record_origin", "house": "cross_record_origin"}
SIMILAR_RATIO = 0.8
SIMILAR_MIN_LEN = 5
YEAR_TOLERANCE = 2
OLD_AGE = 60
OLD_YEAR_TOLERANCE = 5
MIN_STEM = 3  # letters an adapter ending must leave, so short names don't fold together
_ENDING_KINDS = {"surname": "surname_endings", "given": "given_endings", "place": "place_endings"}
_WORD = re.compile(r"(?:…|\.\.\.)?[^\W\d_]+(?:[.:]|…|\.\.\.)?")
_PARTIAL_MARKS = ".:…"
_BRACKET = re.compile(r"\[([^\[\]]*)\]")
_FRACTION = re.compile(r"(\d+)\s*/\s*(\d+)")
_MAX_READINGS = 16
PRIVATE_FORM = "(private record)"
# An event's primary source: the record its participants' `recorded` forms are read from (needs alias `e`).
PRIMARY_RECORD_SQL = "SELECT MIN(ev.record_id) FROM event_evidence ev WHERE ev.event_id = e.id"


def recorded_error(value: Any) -> Optional[str]:
    """Return why a participant's `recorded` object is invalid, or None when it is fine."""
    if not isinstance(value, dict):
        return "recorded must be an object with keys " + ", ".join(RECORDED_KEYS)
    extra = sorted(set(value) - set(RECORDED_KEYS))
    if extra:
        return f"recorded has unknown key {', '.join(extra)}; allowed: {', '.join(RECORDED_KEYS)}"
    bad = sorted(k for k, v in value.items() if not isinstance(v, str) or not v.strip())
    if bad:
        return f"recorded {', '.join(bad)} must be non-empty text"
    return None


# ---------------------------------------------------------------- caches

_TEXT_CACHE_SIZE = 100_000  # distinct written forms kept per ontology
_MAX_CACHES = 8


class _Cache:
    """What one ontology's folding rules made of the texts and persons seen so far in this process. Every entry
    is keyed by all the input its value is computed from, so a change to the data gives a new key and no entry
    needs to be invalidated. Callers share the values and must not change them."""

    def __init__(self, ont: Ontology) -> None:
        self.stems = functools.lru_cache(_TEXT_CACHE_SIZE)(lambda value, kind: _name_stems(value, kind, ont))
        self.words = functools.lru_cache(_TEXT_CACHE_SIZE)(lambda value, kind: _split_words(value, kind, ont))
        self.place_keys = functools.lru_cache(_TEXT_CACHE_SIZE)(lambda text: _fold_place_text(text, ont))
        self.recorded = functools.lru_cache(_TEXT_CACHE_SIZE)(json.loads)
        # person id -> (input, groups); one entry per person, replaced when the input differs
        self.persons: Dict[str, Tuple[Any, List[Tuple[str, List[List[Dict[str, Any]]], Any]]]] = {}


_CACHES: Dict[str, _Cache] = {}


def _cache(ont: Ontology) -> _Cache:
    """The cache for `ont`, shared by every Ontology with the same adapters and language files: each write step
    loads its own Ontology object."""
    cached = getattr(ont, "_consistency_cache", None)
    if cached is None:
        rules = json.dumps([ont.adapters, ont._coverage_files()], ensure_ascii=False)
        key = hashlib.sha1(rules.encode("utf-8")).hexdigest()
        cached = _CACHES.get(key)
        if cached is None:
            while len(_CACHES) >= _MAX_CACHES:
                _CACHES.pop(next(iter(_CACHES)), None)
            cached = _CACHES[key] = _Cache(ont)
        ont._consistency_cache = cached  # type: ignore[attr-defined]
    return cached


# ---------------------------------------------------------------- normalisation

def expand_readings(text: str) -> List[str]:
    """Every reading of a transcribed form: `Br[u/a]mwell` gives Brumwell and Bramwell; `(?)` and bracket marks
    of a sure letter (`[L]andowa`) drop out."""
    text = re.sub(r"\(\?\)|\?", "", text or "").strip()
    parts = _BRACKET.split(text)
    choices = [[p] if i % 2 == 0 else [c.strip() for c in p.split("/")] or [""] for i, p in enumerate(parts)]
    out: List[str] = []
    for combo in itertools.islice(itertools.product(*choices), _MAX_READINGS):
        reading = re.sub(r"\s+", " ", "".join(combo)).strip()
        if reading and reading not in out:
            out.append(reading)
    return out


def _folding(ont: Ontology) -> Dict[str, Any]:
    """The adapters' `name_folding`: spelling patterns (regexes on one folded word, for the kinds of word listed
    third, or all) and pairs, case endings per kind of word (longest first), patterns on the finished key (kinds
    likewise), the words that join two alternative readings, words that are no part of a name (`snad`
    "perhaps", `st.`), and surname particles that may be written joined to the next word (`de la`, `du`)."""
    cached = getattr(ont, "_name_folding_cache", None)
    if cached is None:
        pairs: List[Tuple[str, str]] = []
        patterns: List[Tuple[Any, str, Optional[Tuple[str, ...]]]] = []
        key_patterns: List[Tuple[Any, str, Tuple[str, ...]]] = []
        alternatives: Set[str] = set()
        fillers: Set[str] = set()
        particles: Set[str] = set()
        endings: Dict[str, Set[str]] = {kind: set() for kind in _ENDING_KINDS}
        for ad in ont.adapters.values():
            nf = ad.get("name_folding") or {}
            pairs.extend((a, b) for a, b in nf.get("replace") or [])
            patterns.extend((re.compile(p[0]), p[1], tuple(p[2]) if len(p) > 2 else None)
                            for p in nf.get("replace_patterns") or [])
            key_patterns.extend((re.compile(p[0]), p[1], tuple(p[2]) if len(p) > 2 else tuple(_ENDING_KINDS))
                                for p in nf.get("key_patterns") or [])
            alternatives.update(nf.get("alternative_words") or [])
            fillers.update(nf.get("filler_words") or [])
            particles.update(nf.get("particles") or [])
            for kind, key in _ENDING_KINDS.items():
                endings[kind].update(nf.get(key) or [])
        alt = (re.compile(r"\s+(?:" + "|".join(sorted(map(re.escape, alternatives))) + r")\s+", re.IGNORECASE)
               if alternatives else None)
        cached = {"pairs": pairs, "patterns": patterns, "key_patterns": key_patterns, "alternatives": alt,
                  "fillers": fillers, "particles": particles,
                  "endings": {kind: sorted(e, key=len, reverse=True) for kind, e in endings.items()}}
        ont._name_folding_cache = cached  # type: ignore[attr-defined]
    return cached


def _alternatives(value: str, ont: Ontology, kind: str) -> List[str]:
    """Every reading of a form that gives alternatives: `A recte B` or `A neb B` (the adapters' words) and `A/B`
    outside brackets are two readings; each then gives its bracket readings (`expand_readings`). Text in
    parentheses is a second reading of a given name when each of its words is a known given name (`Andreas
    (Ondřej)`); in any other name it is a note and drops out (`Anna (Witwe)`, `Bramwell (Inwohner)`), since a note
    shared by two forms says nothing about the name. A name written only in parentheses (`(Kessler)`) is read as
    it stands, and a place keeps its parentheses, which name a district."""
    text = re.sub(r"\(\s*\?\s*\)", "", value or "")
    pieces: List[str] = []
    if kind != "place" and re.sub(r"\([^()]*\)", "", text).strip():
        for note in re.findall(r"\(([^()]*)\)", text):
            words = [w for r in expand_readings(note) for w in _bare_words(r, ont, kind)]
            if kind == "given" and words and all(_is_given(w, ont) for w in words):
                pieces.append(note)
        text = re.sub(r"\([^()]*\)", " ", text)
    depth, cur = 0, ""
    for ch in text:
        depth += (ch == "[") - (ch == "]" and depth > 0)
        if ch == "/" and depth == 0:
            pieces.insert(0, cur)
            cur = ""
        else:
            cur += ch
    pieces.insert(0, cur)
    alt = _folding(ont)["alternatives"]
    out: List[str] = []
    for piece in pieces:
        for part in alt.split(piece) if alt else [piece]:
            for reading in expand_readings(part):
                if reading not in out:
                    out.append(reading)
    return out[:_MAX_READINGS]


def _given_map(ont: Ontology) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Given-name class (`#3`) by form (folded, and spelled by the adapters' patterns) and by name key or adapter
    key. A key two classes share has no class: Johannes and Johanna both give `johan`, Louis and Louise `lou`, so
    an unlisted `Johannam` or `Louize` must not take the masculine class."""
    cached = getattr(ont, "_given_map_cache", None)
    if cached is None:
        forms: Dict[str, str] = {}
        keys: Dict[str, Set[str]] = {}
        classes = ont.given_name_classes()
        for i, group in enumerate(classes):
            for word in group:
                forms.setdefault(word, f"#{i}")
        for i, group in enumerate(classes):
            for word in group:
                forms.setdefault(_spelled(word, ont, "given"), f"#{i}")
                for key in (name_key(word), _word_key(word, "given", ont)):
                    keys.setdefault(key, set()).add(f"#{i}")
        cached = (forms, {k: next(iter(c)) for k, c in keys.items() if len(c) == 1})
        ont._given_map_cache = cached  # type: ignore[attr-defined]
    return cached


def _given_class(word: str, ont: Ontology, key: Optional[str] = None) -> Optional[str]:
    forms, keys = _given_map(ont)
    return (forms.get(_fold(word)) or forms.get(_spelled(word, ont, "given"))
            or keys.get(key if key is not None else _word_key(word, "given", ont)))


def _is_given(word: str, ont: Ontology) -> bool:
    return _given_class(word, ont) is not None


def _applies(kind: Optional[str], kinds: Optional[Tuple[str, ...]]) -> bool:
    """Whether a folding pattern listed for `kinds` (None: all) applies to a word of `kind`; a kind with no
    endings of its own counts as a surname."""
    return kinds is None or kind in kinds or (kind not in _ENDING_KINDS and "surname" in kinds)


def _spelled(word: str, ont: Ontology, kind: Optional[str] = None) -> str:
    folding = _folding(ont)
    w = _fold(word.strip(_PARTIAL_MARKS))
    for rx, rep, kinds in folding["patterns"]:
        if _applies(kind, kinds):
            w = rx.sub(rep, w)
    for a, b in folding["pairs"]:
        w = w.replace(a, b)
    return w


def _word_key(word: str, kind: str, ont: Ontology) -> str:
    folding = _folding(ont)
    w = _spelled(word, ont, kind)
    for end in folding["endings"].get(kind if kind in _ENDING_KINDS else "surname", []):
        if w.endswith(end) and len(w) - len(end) >= MIN_STEM:
            w = w[: -len(end)]
            break
    key = name_key(w)
    for rx, rep, kinds in folding["key_patterns"]:
        if _applies(kind, kinds):
            key = rx.sub(rep, key)
    return key


def _plain(word: str, ont: Ontology, kind: Optional[str] = None) -> str:
    """A word spelled as `name_key` spells it, but with no ending dropped: what an abbreviation is a prefix of."""
    w = _spelled(word, ont, kind)
    for a, b in (("ph", "f"), ("th", "t"), ("y", "i"), ("w", "v")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def _tokens(reading: str, ont: Ontology, kind: Optional[str] = None) -> List[Tuple[str, str]]:
    """The words of one reading as (written, bare): a word broken by a hyphen before a small letter is joined
    (`Bram-wellowá`), unless both halves of a given name are given names (`marie-anne` in a lowercase
    transcription), and the adapters' filler words (`snad`, `st.`) drop out."""
    def join(m):
        a, b = m.group(1), m.group(2)
        if b[0].isupper() or (kind == "given" and _is_given(a, ont) and _is_given(b, ont)):
            return m.group(0)
        return a

    reading = re.sub(r"([^\W\d_]+)-\s*(?=([^\W\d_]+))", join, reading)
    fillers = _folding(ont)["fillers"]
    out = []
    for w in _WORD.findall(reading):
        bare = w.strip(_PARTIAL_MARKS)
        # a word known only by its last letter or two (`…a`) would fit almost any name
        if bare and _fold(bare) not in fillers and not (w[0] in _PARTIAL_MARKS and len(bare) < 3):
            out.append((w, bare))
    return out


def _bare_words(reading: str, ont: Ontology, kind: Optional[str] = None) -> List[str]:
    return [bare for _, bare in _tokens(reading, ont, kind)]


def _once(items: List[Any], keys: List[str]) -> List[Any]:
    """`items` without those whose key repeats an earlier one (`Bramwell Bramwel` is one surname)."""
    seen: Set[str] = set()
    out = []
    for item, key in zip(items, keys):
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def name_stems(value: str, kind: str, ont: Ontology) -> FrozenSet[str]:
    """Normalised stems of one written form, one per reading; given names also give their equivalence class (`#3`
    for Joannes, Johann and Jan) and their words in any order (`Maria Anna` is `Anna Maria`); a surname that starts
    with the adapters' particles also gives them joined to the next word (`de la Haye` is `Delahaye`)."""
    return _cache(ont).stems(value, kind)


def _name_stems(value: str, kind: str, ont: Ontology) -> FrozenSet[str]:
    stems: Set[str] = set()
    gmap = kind == "given" and bool(_given_map(ont)[0])
    particles = _folding(ont)["particles"] if kind == "surname" else set()
    for reading in _alternatives(value, ont, kind):
        words = _bare_words(reading, ont, kind)
        if not words:
            continue
        keys = [_word_key(w, kind, ont) for w in words]
        words, keys = _once(words, keys), _once(keys, keys)
        stems.add(" ".join(keys))
        if gmap:
            mapped = [_given_class(w, ont, k) or k for w, k in zip(words, keys)]
            stems.update((" ".join(mapped), " ".join(sorted(keys)), " ".join(sorted(mapped))))
        lead = 0
        while lead < len(words) - 1 and _fold(words[lead]) in particles:
            lead += 1
        if lead:
            stems.add(" ".join([_word_key("".join(words[:lead + 1]), kind, ont)] + keys[lead + 1:]))
    stems.discard("")
    return frozenset(stems)


def _similar(a: AbstractSet[str], b: AbstractSet[str]) -> bool:
    if a & b:
        return True
    for x in a:
        for y in b:
            if (len(x) >= SIMILAR_MIN_LEN and len(y) >= SIMILAR_MIN_LEN and "#" not in x + y
                    and difflib.SequenceMatcher(None, x, y).ratio() >= SIMILAR_RATIO):
                return True
    return False


def _union_groups(items: Sequence[Dict[str, Any]], same) -> List[List[Dict[str, Any]]]:
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in itertools.combinations(range(len(items)), 2):
        if same(items[i], items[j]):
            parent[find(i)] = find(j)
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for i, item in enumerate(items):
        groups.setdefault(find(i), []).append(item)
    return sorted(groups.values(), key=len, reverse=True)


def _clique_groups(items: Sequence[Dict[str, Any]], same) -> List[List[Dict[str, Any]]]:
    """Groups in which every member agrees with every other, so a chain of close neighbours cannot join two
    estimates that contradict each other. Items are taken in order of their earliest year."""
    groups: List[List[Dict[str, Any]]] = []
    for item in sorted(items, key=lambda f: (f["_lo"], f["_hi"])):
        for group in groups:
            if all(same(item, other) for other in group):
                group.append(item)
                break
        else:
            groups.append([item])
    return sorted(groups, key=len, reverse=True)


_Word = Tuple[str, str, Optional[str], Optional[str]]


def _reading_words(value: str, kind: str, ont: Ontology) -> Tuple[Tuple[_Word, ...], ...]:
    """Per reading, its words as (plain spelling, key, given-name class, partial). A partial word is `prefix` when
    it ends in `.`, `:` or `…` (`Joh.`, `Brun…`), `suffix` when it starts with `…` (`…wellová`)."""
    return _cache(ont).words(value, kind)


def _split_words(value: str, kind: str, ont: Ontology) -> Tuple[Tuple[_Word, ...], ...]:
    out = []
    for reading in _alternatives(value, ont, kind):
        words = []
        for w, bare in _tokens(reading, ont, kind):
            key = _word_key(bare, kind, ont)
            partial = "suffix" if w[0] in _PARTIAL_MARKS else ("prefix" if w != bare else None)
            words.append((_plain(bare, ont, kind), key, _given_class(bare, ont, key) if kind == "given" else None, partial))
        words = _once(words, [w[1] + (w[3] or "") for w in words])
        if words:
            out.append(tuple(words))
    return tuple(out)


def _word_fits(a, b) -> bool:
    if a[3] == "prefix":
        return b[0].startswith(a[0])
    if a[3] == "suffix":
        return b[0].endswith(a[0])
    return a[1] == b[1] or (a[2] is not None and a[2] == b[2])


def _fits(short: Dict[str, Any], full: Dict[str, Any], fewer: bool = False) -> bool:
    """Whether some reading of `short` fits inside some reading of `full`: each of its words matches a different
    word of `full`, in any order (a partial word by its letters, any other by key or given-name class). With
    `fewer`, `short` must also leave words of `full` over (`Anna` inside `Anna Maria`)."""
    def place(r, f, i: int, used: frozenset) -> bool:
        return i == len(r) or any(j not in used and _word_fits(r[i], f[j]) and place(r, f, i + 1, used | {j})
                                  for j in range(len(f)))

    return any((len(r) < len(f) if fewer else len(r) <= len(f)) and place(r, f, 0, frozenset())
               for r in short["_words"] for f in full["_words"])


def _merge_contained(groups: List[List[Dict[str, Any]]]) -> List[List[Dict[str, Any]]]:
    """Join a group of given names to the one group whose names hold all of its words (`Anna` to `Anna Maria`);
    one that fits inside several (`Anna` with `Anna Maria` and `Anna Theresia`) stays apart."""
    merged = True
    while merged:
        merged = False
        for g in sorted(groups, key=len):
            homes = [h for h in groups if h is not g
                     and all(any(not m.get("_part") and _fits(x, m, fewer=True) for m in h) for x in g)]
            if len(homes) == 1:
                for x in g:
                    x["_part"] = True
                homes[0].extend(g)
                groups.remove(g)
                merged = True
                break
    return groups


def name_groups(forms: Sequence[Dict[str, Any]], kind: str, ont: Ontology) -> List[List[Dict[str, Any]]]:
    """Group written forms (`{"value", ...}`) whose stems are equal or similar; largest group first. Given names
    that are part of a longer reading join it when it is the only one they fit. A form with a partial word
    (`Joh.`, `Brun[…]`) joins the one group it fits and never joins two groups; when it fits several (`A.` with Anna
    and Antonia) it supports none of them and is left out."""
    keyed = [dict(f, _stems=name_stems(f["value"], kind, ont), _words=_reading_words(f["value"], kind, ont))
             for f in forms]
    keyed = [f for f in keyed if f["_stems"]]
    short = [f for f in keyed if any(w[3] for r in f["_words"] for w in r)]
    groups = _union_groups([f for f in keyed if f not in short], lambda a, b: _similar(a["_stems"], b["_stems"]))
    if kind == "given":
        groups = _merge_contained(groups)
    rest = []
    for f in short:
        homes = [g for g in groups if any(not m.get("_part") and (_similar(f["_stems"], m["_stems"]) or _fits(f, m)
                                                                  or (kind == "given" and _fits(m, f, fewer=True)))
                                          for m in g)]
        if not homes:
            rest.append(f)
        elif len(homes) == 1:
            f["_part"] = True
            homes[0].append(f)
    groups += _union_groups(rest, lambda a, b: _similar(a["_stems"], b["_stems"]))
    return sorted(groups, key=len, reverse=True)


def inconsistent(groups: Sequence[Sequence[Any]]) -> bool:
    """Three or more groups, or two groups of one form each (no majority)."""
    return len(groups) >= 3 or (len(groups) == 2 and all(len(g) == 1 for g in groups))


def age_birth_range(age_text: Optional[str], event_year: Optional[int],
                    ont: Ontology) -> Optional[Tuple[int, int, float]]:
    """(earliest, latest birth year, age in years) implied by an age at an event of `event_year`."""
    if not age_text or not event_year:
        return None
    # "21 10/12" is 21 years and 10/12 of a year, not three ages; "24½" is 24 and a half
    fractions = [int(n) / int(d) for n, d in _FRACTION.findall(age_text) if 0 < int(n) < int(d)]
    fractions += [unicodedata.numeric(ch) for ch in FRACTIONS_RE.findall(age_text)]
    ages = parse_ages(_FRACTION.sub(" ", age_text), ont.age_units())
    if not ages:
        return None
    per_year = {"year": 1.0, "month": 1 / 12, "week": 7 / 365.25, "day": 1 / 365.25, "hour": 1 / 8766,
                "minute": 1 / 525960}
    years = sum(n * per_year.get(unit, 1.0) for n, unit in ages) + sum(fractions)
    if not fractions and all(unit == "year" for _, unit in ages):
        whole = int(years)
        return event_year - whole - 1, event_year - whole, years
    born = event_year - years
    return math.floor(born - 0.5), math.floor(born + 0.5), years


# ---------------------------------------------------------------- per person

@dataclass
class Conflict:
    rule_id: str
    person_id: str
    part: str
    forms: List[Dict[str, Any]]
    digest: str
    groups: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def message(self) -> str:
        return self.describe()

    def visible_forms(self, hidden: Iterable[str] = ()) -> List[Dict[str, Any]]:
        """The forms, with the value and record id of a form from a `hidden` (private) record replaced."""
        hidden = set(hidden)
        return [dict(f, value=PRIVATE_FORM, record_id=PRIVATE_FORM) if f.get("record_id") in hidden else f
                for f in self.forms]

    def describe(self, hidden: Iterable[str] = ()) -> str:
        shown = "; ".join(f"{f['value']} ({f.get('record_id') or 'profile'}"
                          f"{', ' + str(f['year']) if f.get('year') else ''})" for f in self.visible_forms(hidden))
        return f"{self.person_id}: {self.groups} different {self.part.replace('_', ' ')} readings across records: {shown}"


def _digest(signatures: Iterable[str]) -> str:
    return hashlib.sha1("|".join(sorted(signatures)).encode("utf-8")).hexdigest()[:10]


def _conflict(person_id: str, part: str, groups: List[List[Dict[str, Any]]], signature) -> Conflict:
    forms = []
    for gi, group in enumerate(groups, 1):
        for f in sorted(group, key=lambda f: (f.get("year") or 0, f.get("record_id") or "")):
            forms.append({k: v for k, v in f.items() if not k.startswith("_")} | {"group": gi})
    return Conflict(PART_RULES[part], person_id, part, forms, _digest(signature(g) for g in groups), len(groups))


def _name_signature(group: List[Dict[str, Any]]) -> str:
    """The group's smallest stem; a partial form or a shorter name that joined the group does not change it."""
    full = [f for f in group if not f.get("_part") and not any(w[3] for r in f.get("_words", ()) for w in r)]
    return min(min(f["_stems"]) for f in full or group)


def _place_text_keys(text: str, ont: Ontology) -> FrozenSet[str]:
    return _cache(ont).place_keys(text)


def _fold_place_text(text: str, ont: Ontology) -> FrozenSet[str]:
    before = [re.compile(p) for p in ont.place_before()]
    keys: Set[str] = set()
    for reading in _alternatives(text, ont, "place"):
        words = _bare_words(reading, ont)
        while len(words) > 1 and any(rx.fullmatch(_fold(words[0])) for rx in before):
            words = words[1:]
        key = " ".join(_word_key(w, "place", ont) for w in words)
        if key:
            keys.add(key)
    return frozenset(keys)


def _add_origin_aliases(forms: List[Dict[str, Any]], ont: Ontology) -> None:
    """Match locality descriptions to a single attested commune without joining ambiguous short names."""
    known = {key for f in forms if not f["_id"] for key in f["_keys"]}
    qualified = {}
    for f in forms:
        if f["_id"]:
            continue
        text = f["value"]
        parts = re.split(r"-(?:sous|sur|les)-", text, maxsplit=1, flags=re.I)
        if len(parts) == 2:
            for key in _place_text_keys(parts[0], ont) & known:
                qualified.setdefault(key, set()).update(f["_keys"])
        elif "," in text or re.match(r"bourg de ", text, re.I):
            parts = re.sub(r"^bourg de ", "", text, flags=re.I).split(",")
            matches = {k for part in parts for k in _place_text_keys(part, ont)} & known
            if len(matches) == 1:
                f["_keys"].update(matches)
        elif short := re.fullmatch(r"(.+?)\s+\([A-Za-z]{2}\)", text):
            # A census may shorten the name and add a country code.
            prefixes = tuple(k + " " for k in _place_text_keys(short[1], ont))
            matches = {k for k in known if k.startswith(prefixes)} - f["_keys"]
            if len(matches) == 1:
                f["_keys"].update(matches)
    for f in forms:
        if not f["_id"]:
            for key in list(f["_keys"]):
                if len(qualified.get(key, ())) == 1:
                    f["_keys"].update(qualified[key])


def _house_keys(text: str) -> Set[str]:
    keys = set()
    for reading in expand_readings(text):
        digits = re.sub(r"\D", "", reading)
        keys.add(digits or _fold(reading).strip())
    keys.discard("")
    return keys


def _all_groups(con: sqlite3.Connection, ont: Ontology, person_ids: Optional[Iterable[str]] = None):
    """Per person id: (part, groups, signature) for every compared part with forms."""
    wanted = set(person_ids) if person_ids is not None else None
    persons: Dict[str, Dict[str, Any]] = {}
    for pid, given, surname, maiden, sex in con.execute(
            "SELECT id, given_name, surname, maiden_surname, sex FROM persons"):
        persons[pid] = {"given": given or "", "surname": surname or "", "maiden": maiden or "", "sex": sex or "U"}
    places = {pid: name for pid, name in con.execute("SELECT id, name FROM places")}
    rows = con.execute(
        """SELECT ep.person_id, ep.role, ep.age_text, ep.recorded_json, e.id, e.kind, e.year,
                  (""" + PRIMARY_RECORD_SQL + """)
           FROM event_participants ep JOIN events e ON e.id = ep.event_id
           WHERE e.status != 'superseded'""").fetchall()
    cache = _cache(ont)
    parts: Dict[str, List[Tuple[Any, ...]]] = {}
    spouses: Dict[str, Set[str]] = {}
    by_event: Dict[str, List[Tuple[str, str]]] = {}
    for pid, role, age, rec_json, eid, ekind, year, rec_id in rows:
        parts.setdefault(pid, []).append((role, age, rec_json, eid, ekind, year, rec_id or eid))
        by_event.setdefault(eid, []).append((pid, role))
    for members in by_event.values():
        grooms = [p for p, r in members if r == "groom"]
        brides = [p for p, r in members if r == "bride"]
        for g in grooms:
            for b in brides:
                spouses.setdefault(g, set()).add(b)
                spouses.setdefault(b, set()).add(g)
    for a, b in con.execute("SELECT from_person_id, to_person_id FROM relationships "
                            "WHERE kind = 'couple' AND status != 'rejected'"):
        spouses.setdefault(a, set()).add(b)
        spouses.setdefault(b, set()).add(a)

    out: Dict[str, List[Tuple[str, List[List[Dict[str, Any]]], Any]]] = {}
    for pid in sorted(parts if wanted is None else wanted & set(parts)):
        person = persons.get(pid)
        if person is None:
            continue
        # Everything `_person_groups` reads, so equal input means equal groups.
        mine = tuple(parts[pid])
        origin_ids = {cache.recorded(row[2]).get("origin_place_id") for row in mine if row[2]}
        origin_places = {i: places[i] for i in origin_ids if i in places}
        spouse_names: Set[str] = set()
        for sp in spouses.get(pid, ()):
            spouse_names.add(persons.get(sp, {}).get("surname", ""))
            spouse_names.update(cache.recorded(row[2]).get("surname", "") for row in parts.get(sp, ()) if row[2])
        key = (tuple(person.values()), mine, frozenset(origin_places.items()), frozenset(spouse_names))
        known = cache.persons.get(pid)
        if known is None or known[0] != key:
            known = cache.persons[pid] = (key, _person_groups(person, mine, spouse_names, origin_places, ont))
        out[pid] = known[1]
    return out


def returns(groups: Sequence[Sequence[Dict[str, Any]]]) -> bool:
    """Whether a reading comes back after another one replaced it: some group has a form dated strictly between
    the first and last year of another group (A, B, A). Readings that change once and stay are a life history."""
    years = [[f["year"] for f in g if f.get("year")] for g in groups]
    return any(min(a) < y < max(a) for i, a in enumerate(years) if a
               for j, b in enumerate(years) if j != i for y in b)


def _flagged(part: str, groups: Sequence[Sequence[Any]]) -> bool:
    if part == "birth_year":
        return len(groups) >= 2
    if part in ("origin", "house"):
        return inconsistent(groups) and returns(groups)
    return inconsistent(groups)


def person_conflicts(con: sqlite3.Connection, ont: Ontology,
                     person_ids: Optional[Iterable[str]] = None) -> List[Conflict]:
    """Every cross-record conflict of the workspace (or of `person_ids`), ordered by person and part."""
    return [_conflict(pid, part, groups, signature)
            for pid, found in _all_groups(con, ont, person_ids).items()
            for part, groups, signature in found if _flagged(part, groups)]


def new_form_warnings(con: sqlite3.Connection, ont: Ontology, record_id: str,
                      person_ids: Iterable[str]) -> List[str]:
    """Warn when `record_id` gives a person a form that matches none of the forms of their other records."""
    warnings: List[str] = []
    for pid, found in _all_groups(con, ont, person_ids).items():
        for part, groups, _ in found:
            if len(groups) < 2:
                continue
            for group in groups:
                if all(f.get("record_id") == record_id for f in group):
                    others = "; ".join(f"{f['value']} ({f.get('record_id') or 'profile'})"
                                       for g in groups if g is not group for f in g)
                    new = ", ".join(sorted({str(f["value"]) for f in group}))
                    warnings.append(f"Record {record_id} gives {pid} the {part.replace('_', ' ')} {new}, which "
                                    f"matches none of their other records: {others}. Check the scans; the write "
                                    "went through.")
    return warnings


def _person_groups(person: Dict[str, Any], rows: Sequence[Tuple[Any, ...]], spouse_names: Iterable[str],
                   places: Dict[str, str], ont: Ontology) -> List[Tuple[str, List[List[Dict[str, Any]]], Any]]:
    """(part, groups, signature) per compared part of one person, from these arguments alone: `_all_groups` keeps
    the result for as long as they stay the same."""
    recorded = _cache(ont).recorded
    mine = [{"role": role, "age": age, "recorded": recorded(rec_json) if rec_json else {}, "event_id": eid,
             "kind": kind, "year": year, "record_id": rec_id}
            for role, age, rec_json, eid, kind, year, rec_id in rows]
    found: List[Tuple[str, List[List[Dict[str, Any]]], Any]] = []
    profile = {"record_id": None, "year": None}

    # A profile with no given name whose surname is a given name that none of the person's records gives as a
    # surname has the given name in the wrong field.
    recorded_surnames = [p["recorded"][k] for p in mine for k in ("surname", "birth_surname") if p["recorded"].get(k)]

    def misplaced_given(value: str) -> bool:
        words = _bare_words(value or "", ont)
        return (len(words) == 1 and _is_given(words[0], ont)
                and not any(_similar(name_stems(v, "surname", ont), name_stems(value, "surname", ont))
                            for v in recorded_surnames))

    if not person["given"] and misplaced_given(person["surname"]):
        person = dict(person, given=person["surname"], surname="")

    # Given names. A profile given name is read without notes in parentheses and without a last word that is
    # one of the person's surnames, from the profile or their records ("Jan Novák (?)" is Jan).
    profile_given = re.sub(r"\s+", " ", re.sub(r"\([^()]*\)", " ", person["given"])).strip()
    words = profile_given.split()
    if len(words) > 1:
        values = [person["surname"], person["maiden"]]
        values += [p["recorded"].get(k) for p in mine for k in ("surname", "birth_surname")]
        surname_ends = {s.split()[-1] for v in values if v for s in name_stems(v, "surname", ont)}
        if name_stems(words[-1], "surname", ont) & surname_ends:
            profile_given = " ".join(words[:-1])
    given = [dict(profile, value=profile_given)] if profile_given else []
    given += [{"value": p["recorded"]["given"], "record_id": p["record_id"], "year": p["year"]}
              for p in mine if p["recorded"].get("given")]
    found.append(("given", name_groups(given, "given", ont), _name_signature))

    # Surnames matching a husband's are married names. A passing mention or a bride in an
    # unclassified act can be identified through a husband even without a link to him.
    female = person["sex"] == "F"
    spouse_stems: Set[str] = set()
    for v in spouse_names:
        if v:
            spouse_stems |= name_stems(v, "surname", ont)

    def married(value: str) -> bool:
        return bool(spouse_stems) and _similar(name_stems(value, "surname", ont), spouse_stems)

    surnames: List[Dict[str, Any]] = []
    births: List[Dict[str, Any]] = []
    if female:
        if person["maiden"]:
            births.append(dict(profile, value=person["maiden"]))
        elif person["surname"] and not married(person["surname"]):
            births.append(dict(profile, value=person["surname"]))
    elif person["surname"]:
        surnames.append(dict(profile, value=person["surname"]))
    for p in mine:
        rec = p["recorded"]
        if rec.get("birth_surname"):
            (births if female else surnames).append(
                {"value": rec["birth_surname"], "record_id": p["record_id"], "year": p["year"]})
        sn = rec.get("surname")
        if sn:
            form = {"value": sn, "record_id": p["record_id"], "year": p["year"]}
            if not female:
                surnames.append(form)
            elif p["kind"] in ("property", "succession", "other") and p["role"] in ("mentioned", "bride", "heir", "spouse"):
                continue
            elif not married(sn) and not re.search(r"\bvdova\s+po\b", sn, re.I):
                births.append(form)
    for part, forms in (("surname", surnames), ("birth_surname", births)):
        found.append((part, name_groups(forms, "surname", ont), _name_signature))

    # Birth year: the person's own birth or baptism, and every age given at an event.
    years: List[Dict[str, Any]] = []
    for p in mine:
        if p["role"] == "principal" and p["kind"] in ("birth", "baptism") and p["year"]:
            years.append({"value": str(p["year"]), "record_id": p["record_id"], "year": p["year"],
                          "_lo": p["year"], "_hi": p["year"], "_age": 0.0})
        rng = age_birth_range(p["age"], p["year"], ont)
        if rng:
            lo, hi, age = rng
            years.append({"value": f"{lo}–{hi} (age {p['age']})", "record_id": p["record_id"], "year": p["year"],
                          "_lo": lo, "_hi": hi, "_age": age})

    def year_compatible(a, b):
        gap = max(0, a["_lo"] - b["_hi"], b["_lo"] - a["_hi"])
        tol = OLD_YEAR_TOLERANCE if max(a["_age"], b["_age"]) > OLD_AGE else YEAR_TOLERANCE
        return gap <= tol

    found.append(("birth_year", _clique_groups(years, year_compatible),lambda g: str(min(f["_lo"] for f in g) // 5)))

    # Origin, then house numbers within one origin.
    origins: List[Dict[str, Any]] = []
    for p in mine:
        rec = p["recorded"]
        place_id = rec.get("origin_place_id")
        if not (place_id or rec.get("origin")):
            continue
        keys = set()
        if rec.get("origin"):
            keys |= _place_text_keys(rec["origin"], ont)
        if place_id and places.get(place_id):
            keys |= _place_text_keys(places[place_id], ont)
        origins.append({"value": rec.get("origin") or places.get(place_id) or place_id, "record_id": p["record_id"],
                        "year": p["year"], "_id": place_id, "_keys": keys, "_house": rec.get("house"),
                        "_residence": p["kind"] == "residence" or (p["role"] == "witness" and not place_id)})

    def same_origin(a, b):
        if a["_id"] and b["_id"]:
            return a["_id"] == b["_id"]
        return _similar(a["_keys"], b["_keys"])

    # House numbers still belong to the actual locality, including a residence.
    groups = _union_groups(origins, same_origin) if any(f["_house"] for f in origins) else []
    comparable = [f for f in origins if not f["_residence"]]
    if len(comparable) > 1:
        _add_origin_aliases(comparable, ont)
    origin_groups = _union_groups(comparable, same_origin)
    found.append(("origin", origin_groups, lambda g: min(f["_id"] or min(f["_keys"] or {""}) for f in g)))
    for group in groups:
        houses = [dict(f, value=f["_house"], _hk=_house_keys(f["_house"])) for f in group if f["_house"]]
        found.append(("house", _union_groups(houses, lambda a, b: bool(a["_hk"] & b["_hk"])),
                      lambda g: min(min(f["_hk"]) for f in g)))
    return [(part, groups, sig) for part, groups, sig in found if groups]


# ---------------------------------------------------------------- backfill

def export_records(con: sqlite3.Connection, persons: str = "kekule") -> List[Dict[str, Any]]:
    """One entry per record with text: its transcription and the participants of the events it is the primary
    source of, for a text model to fill `recorded`. An event's primary source is its lowest cited record id, the
    record its recorded forms are compared under. `persons="kekule"` keeps records that cite an event of a
    direct-line person."""
    if persons not in ("kekule", "all"):
        raise ValueError("--persons must be kekule or all")
    rows = con.execute(
        "SELECT DISTINCT ee.record_id, ep.event_id, ep.person_id, ep.role, p.full_name, "
        "pc.primary_kekule IS NOT NULL "
        "FROM event_evidence ee JOIN events e ON e.id = ee.event_id "
        "JOIN event_participants ep ON ep.event_id = ee.event_id "
        "LEFT JOIN persons p ON p.id = ep.person_id LEFT JOIN person_computed pc ON pc.person_id = ep.person_id "
        "WHERE e.status != 'superseded' AND ee.record_id = "
        f"({PRIMARY_RECORD_SQL}) "
        "ORDER BY ee.record_id, ep.event_id, ep.person_id, ep.role").fetchall()
    by_record: Dict[str, Dict[str, Any]] = {}
    for rec_id, ev_id, pid, role, name, on_line in rows:
        entry = by_record.setdefault(rec_id, {"participants": [], "line": False})
        entry["participants"].append({"event_id": ev_id, "person_id": pid, "role": role, "name": name or ""})
        entry["line"] = entry["line"] or bool(on_line)
    out = []
    for rec_id, entry in by_record.items():
        if persons == "kekule" and not entry["line"]:
            continue
        year, kind, orig, translation = record_text(con, rec_id)
        if orig or translation:
            out.append({"record_id": rec_id, "kind": kind, "year": year, "orig": orig, "translation": translation,
                        "participants": entry["participants"]})
    return out


def record_text(con: sqlite3.Connection, record_id: str) -> Tuple[Optional[int], str, str, str]:
    """(year, kind, orig, translation) of a record, private family volumes included; empty when unknown."""
    row = con.execute(
        "SELECT r.year, r.kind, COALESCE(NULLIF(r.orig_text, ''), p.orig_text, ''), "
        "COALESCE(NULLIF(r.translation_text, ''), p.translation_text, '') "
        "FROM records r LEFT JOIN private_record_texts p ON p.record_id = r.id WHERE r.id = ?",
        (record_id,)).fetchone()
    return tuple(row) if row else (None, "", "", "")  # type: ignore[return-value]


def _words(text: str) -> List[str]:
    return re.findall(r"\w+", _fold(text or ""))


def value_in_text(key: str, value: str, text: str) -> bool:
    """Whether a recorded value occurs in the record's text: the words of some reading of it run in order as whole
    words through some reading of the text, folded (case, diacritics); for `house` every number in it. Each text
    token keeps its bracket readings whole, so words of two alternatives never combine."""
    if key == "house":
        numbers = re.findall(r"\d+", value)
        found = set(re.findall(r"\d+", text or ""))
        return bool(numbers) and all(n in found for n in numbers)
    tokens = [[_words(r) for r in expand_readings(t)] or [[]]
              for t in re.findall(r"(?:\[[^\]]*\]|\S)+", text or "")]

    def rest_from(t: int, words: List[str]) -> bool:  # `words` continue at the start of token t
        if not words:
            return True
        if t == len(tokens):
            return False
        return any(r[:len(words)] == words[:len(r)] and rest_from(t + 1, words[len(r):]) for r in tokens[t])

    for words in map(_words, expand_readings(value)):
        for t, readings in enumerate(tokens):
            for r in readings:
                for j in range(len(r)):
                    tail = r[j:]
                    if tail[:len(words)] == words[:len(tail)] and rest_from(t + 1, words[len(tail):]):
                        if words:
                            return True
    return False
