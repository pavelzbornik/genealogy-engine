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
import hashlib
import itertools
import json
import math
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .extraction_coverage import _fold, name_key
from .numbers import parse_ages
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
_WORD = re.compile(r"[^\W\d_]+[.:]?")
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


def _folding(ont: Ontology) -> Tuple[List[Tuple[str, str]], Dict[str, List[str]]]:
    """The adapters' spelling pairs, and their case endings per kind of word (surname, given, place), longest
    first."""
    cached = getattr(ont, "_name_folding_cache", None)
    if cached is None:
        pairs: List[Tuple[str, str]] = []
        endings: Dict[str, Set[str]] = {kind: set() for kind in _ENDING_KINDS}
        for ad in ont.adapters.values():
            nf = ad.get("name_folding") or {}
            pairs.extend((a, b) for a, b in nf.get("replace") or [])
            for kind, key in _ENDING_KINDS.items():
                endings[kind].update(nf.get(key) or [])
        cached = (pairs, {kind: sorted(e, key=len, reverse=True) for kind, e in endings.items()})
        ont._name_folding_cache = cached  # type: ignore[attr-defined]
    return cached


def _given_map(ont: Ontology) -> Dict[str, str]:
    cached = getattr(ont, "_given_map_cache", None)
    if cached is None:
        cached = {}
        for i, group in enumerate(ont.given_name_groups()):
            for word in group:
                cached.setdefault(word, f"#{i}")
                cached.setdefault(name_key(word), f"#{i}")
        ont._given_map_cache = cached  # type: ignore[attr-defined]
    return cached


def _spelled(word: str, ont: Ontology) -> str:
    pairs, _ = _folding(ont)
    w = _fold(word.rstrip(".:"))
    for a, b in pairs:
        w = w.replace(a, b)
    return w


def _word_key(word: str, kind: str, ont: Ontology) -> str:
    w = _spelled(word, ont)
    for end in _folding(ont)[1].get(kind if kind in _ENDING_KINDS else "surname", []):
        if w.endswith(end) and len(w) - len(end) >= MIN_STEM:
            w = w[: -len(end)]
            break
    return name_key(w)


def _plain(word: str, ont: Ontology) -> str:
    """A word spelled as `name_key` spells it, but with no ending dropped: what an abbreviation is a prefix of."""
    w = _spelled(word, ont)
    for a, b in (("ph", "f"), ("th", "t"), ("y", "i"), ("w", "v")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def name_stems(value: str, kind: str, ont: Ontology) -> Set[str]:
    """Normalised stems of one written form, one per bracket reading; given names also give their
    equivalence class (`#3` for Joannes, Johann and Jan)."""
    stems: Set[str] = set()
    gmap = _given_map(ont) if kind == "given" else {}
    for reading in expand_readings(value):
        words = [w.rstrip(".:") for w in _WORD.findall(reading)]
        if not words:
            continue
        keys = [_word_key(w, kind, ont) for w in words]
        stems.add(" ".join(keys))
        if gmap:
            mapped = [gmap.get(_fold(w)) or gmap.get(k) or k for w, k in zip(words, keys)]
            stems.add(" ".join(mapped))
    stems.discard("")
    return stems


def _similar(a: Set[str], b: Set[str]) -> bool:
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


def _reading_words(value: str, kind: str, ont: Ontology) -> List[List[Tuple[str, str, Optional[str], bool]]]:
    """Per reading, its words as (plain spelling, key, given-name class, abbreviated)."""
    gmap = _given_map(ont) if kind == "given" else {}
    out = []
    for reading in expand_readings(value):
        words = []
        for w in _WORD.findall(reading):
            bare = w.rstrip(".:")
            key = _word_key(bare, kind, ont)
            words.append((_plain(bare, ont), key, gmap.get(_fold(bare)) or gmap.get(key), w != bare))
        if words:
            out.append(words)
    return out


def _abbreviation_matches(short: Dict[str, Any], full: Dict[str, Any]) -> bool:
    """Whether some reading of `short` (with abbreviated words) fits some reading of `full` word by word: an
    abbreviated word begins the other word, any other word has its key or given-name class."""
    def fits(a, b) -> bool:
        if a[3]:
            return b[0].startswith(a[0])
        return a[1] == b[1] or (a[2] is not None and a[2] == b[2])

    return any(len(r) == len(f) and all(fits(a, b) for a, b in zip(r, f))
               for r in short["_words"] if any(w[3] for w in r)
               for f in full["_words"])


def name_groups(forms: Sequence[Dict[str, Any]], kind: str, ont: Ontology) -> List[List[Dict[str, Any]]]:
    """Group written forms (`{"value", ...}`) whose stems are equal or similar; largest group first. A form with an
    abbreviated word joins the one group it fits and never joins two groups; when it fits several (`A.` with Anna
    and Antonia) it supports none of them and is left out."""
    keyed = [dict(f, _stems=name_stems(f["value"], kind, ont), _words=_reading_words(f["value"], kind, ont))
             for f in forms]
    keyed = [f for f in keyed if f["_stems"]]
    short = [f for f in keyed if any(w[3] for r in f["_words"] for w in r)]
    groups = _union_groups([f for f in keyed if f not in short], lambda a, b: _similar(a["_stems"], b["_stems"]))
    rest = []
    for f in short:
        homes = [g for g in groups if any(_similar(f["_stems"], m["_stems"]) or _abbreviation_matches(f, m)
                                          for m in g)]
        if not homes:
            rest.append(f)
        elif len(homes) == 1:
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
    # "21 10/12" is 21 years and 10/12 of a year, not three ages
    fractions = [int(n) / int(d) for n, d in _FRACTION.findall(age_text) if 0 < int(n) < int(d)]
    ages = parse_ages(_FRACTION.sub(" ", age_text), ont.age_units())
    if not ages:
        return None
    per_year = {"year": 1.0, "month": 1 / 12, "week": 7 / 365.25, "day": 1 / 365.25}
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
    """The group's smallest stem; an abbreviation that joined the group does not change it."""
    full = [f for f in group if not any(w[3] for r in f.get("_words", ()) for w in r)]
    return min(min(f["_stems"]) for f in full or group)


def _place_text_keys(text: str, ont: Ontology) -> Set[str]:
    before = [re.compile(p) for p in ont.place_before()]
    keys: Set[str] = set()
    for reading in expand_readings(text):
        words = re.findall(r"[^\W\d_]+", reading)
        while len(words) > 1 and any(rx.fullmatch(_fold(words[0])) for rx in before):
            words = words[1:]
        key = " ".join(_word_key(w, "place", ont) for w in words)
        if key:
            keys.add(key)
    return keys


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
    parts: Dict[str, List[Dict[str, Any]]] = {}
    spouses: Dict[str, Set[str]] = {}
    by_event: Dict[str, List[Tuple[str, str]]] = {}
    for pid, role, age, rec_json, eid, ekind, year, rec_id in rows:
        recorded = json.loads(rec_json) if rec_json else {}
        parts.setdefault(pid, []).append({"role": role, "age": age, "recorded": recorded, "event_id": eid,
                                          "kind": ekind, "year": year, "record_id": rec_id or eid})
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
        if person is not None:
            out[pid] = _person_groups(pid, person, parts[pid], persons, parts, spouses, places, ont)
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


def _person_groups(pid, person, mine, persons, parts, spouses, places, ont):
    found: List[Tuple[str, List[List[Dict[str, Any]]], Any]] = []
    profile = {"record_id": None, "year": None}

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

    # Surnames: a woman's surname that matches a husband's is her married name; the rest is her birth surname.
    female = person["sex"] == "F"
    spouse_stems: Set[str] = set()
    for sp in spouses.get(pid, ()):
        values = [persons.get(sp, {}).get("surname", "")]
        values += [p["recorded"].get("surname", "") for p in parts.get(sp, [])]
        for v in values:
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
            elif not married(sn):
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
                        "year": p["year"], "_id": place_id, "_keys": keys, "_house": rec.get("house")})

    def same_origin(a, b):
        if a["_id"] and b["_id"]:
            return a["_id"] == b["_id"]
        return _similar(a["_keys"], b["_keys"])

    groups = _union_groups(origins, same_origin)
    found.append(("origin", groups, lambda g: min(f["_id"] or min(f["_keys"] or {""}) for f in g)))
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
