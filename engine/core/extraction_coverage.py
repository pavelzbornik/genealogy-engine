"""Extraction coverage: ages, occupations and names that a record's text has and its structured events lack.

Each check builds what the text says (from `transcription.orig` and `translation`) and what the bundle holds
(participants, their `age_text` and `occupation`, occupation and detail fields of events), and reports what the
text has with nothing matching in the bundle. Language patterns come from `engine/ontology/coverage/<lang>.json`.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .numbers import FRACTIONS_RE, parse_age, parse_ages, parse_number
from .ontology import Ontology

CHECKS = ("age", "occupation", "name")
# Warning rules of the checks that record apply and the extraction audit report; names stay in record coverage.
COVERAGE_RULES = {"age": "age_not_extracted", "occupation": "occupation_not_extracted"}
# Characters that NFKD does not reduce to ASCII on its own.
_SPECIAL = {"ß": "ss", "œ": "oe", "Œ": "oe", "æ": "ae", "Æ": "ae", "’": "'", "‘": "'", "ł": "l", "Ł": "l",
            "đ": "d", "Đ": "d", "ø": "o", "Ø": "o"}
_WORD_RE = re.compile(r"[^\W\d_]+")
# Titles of a saint at the start of a run: a parish, a place or a patron, not a person.
_SAINTS = {"saint", "sainte", "st", "ste", "san", "santa", "santo", "sankt", "sv", "svaty", "svata", "svateho",
           "swaty", "swata", "swateho", "sanctus", "sancta", "sancti", "sanctae"}
# Folded month abbreviations of register dates ("am 3. Aug.", "Sept. 1790").
_MONTH_ABBREVIATIONS = {"jan", "jann", "febr", "feb", "mart", "mar", "apr", "aug", "augu", "sept", "sep", "oct",
                        "octob", "okt", "nov", "novemb", "dec", "decemb", "dez", "jun", "jul"}
_LATIN_ENDINGS = ("ibus", "orum", "arum", "us", "um", "ae", "am", "em", "es", "is", "i", "o", "a", "e", "s", "x")


@dataclass(frozen=True)
class Finding:
    """Something the text has and the bundle lacks. `start`/`end` index `orig` or `translation` (`field`)."""

    check: str
    text: str
    field: str
    start: int
    end: int
    value: str

    def as_dict(self) -> Dict[str, Any]:
        return {"check": self.check, "text": self.text, "field": self.field, "start": self.start, "end": self.end,
                "value": self.value}


@dataclass
class Participant:
    names: List[str] = field(default_factory=list)
    age_text: str = ""
    occupation: str = ""
    role: str = ""


def fold_map(text: str) -> Tuple[str, List[int]]:
    """Accent-free lowercase `text` and, for each folded character, the index of the character it came from
    (with one extra entry for the end), so a match in folded text maps back to the original."""
    out: List[str] = []
    index: List[int] = []
    for i, ch in enumerate(text or ""):
        piece = " " if FRACTIONS_RE.match(ch) else _SPECIAL.get(ch)
        if piece is None:
            piece = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
        for c in piece.lower():
            out.append(c)
            index.append(i)
    index.append(len(text or ""))
    return "".join(out), index


def _fold(text: str) -> str:
    return fold_map(text)[0]


# ---------------------------------------------------------------- ages

def _bundle_ages(participants: Sequence[Participant], units: Dict[str, str]) -> Set[Tuple[int, str]]:
    return {age for p in participants for age in parse_ages(p.age_text or "", units)}


def _text_ages(text: str, field_name: str, ont: Ontology) -> List[Tuple[Tuple[int, str], int, int]]:
    folded, index = fold_map(text)
    found: List[Tuple[Tuple[int, str], int, int]] = []
    for rx, units in ont.age_patterns():
        for m in rx.finditer(folded):
            if folded[m.start("n") - 1:m.start("n")] == "/":
                continue  # the denominator of "10/12 roku", months as twelfths of a year
            unit = m.groupdict().get("unit") or ""
            age = parse_age(f"{m.group('n')} {unit}", units)
            if age:
                found.append((age, index[m.start()], index[m.end()]))
    return sorted(found, key=lambda a: a[1])


# ---------------------------------------------------------------- occupations

def _normalize(word: str, endings: Sequence[Tuple[str, str]]) -> str:
    for suffix, repl in endings:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + repl
    return word


class _Occupations:
    """Occupation terms grouped by their language's endings, so a word is normalised the way its stem was."""

    def __init__(self, ont: Ontology) -> None:
        self.groups: List[Tuple[Tuple[Tuple[str, str], ...], Dict[str, str]]] = []
        by_endings: Dict[Tuple[Tuple[str, str], ...], Dict[str, str]] = {}
        for stem, endings in ont.occupations():
            key = tuple(endings)
            by_endings.setdefault(key, {})[_normalize(stem, key)] = stem
        self.groups = list(by_endings.items())

    def term(self, word: str) -> Optional[str]:
        for endings, stems in self.groups:
            norm = _normalize(word, endings)
            # Below four letters a stem of one language is a common word of another ("mil" from Latin "miles").
            stem = stems.get(norm) if len(norm) >= 4 else None
            if stem:
                return stem
        return None

    def terms_in(self, text: str) -> Set[str]:
        return {t for t in (self.term(w) for w in _WORD_RE.findall(_fold(text))) if t}


def occupations_for(ont: Ontology) -> _Occupations:
    """The occupation terms of `ont`, built once per Ontology."""
    cached = getattr(ont, "_occupations_cache", None)
    if cached is None:
        cached = ont._occupations_cache = _Occupations(ont)
    return cached


def _capitalised(text: str, start: int) -> bool:
    return start < len(text) and text[start].isupper()


def _in_name(text: str, start: int, end: int, given: Set[str] = frozenset()) -> bool:
    """True when the capitalised word at start..end is joined to another capitalised word by a space or a
    hyphen before it ("Pierre Marchand", "Rey-Maréchal"), or follows an abbreviated given name ("Jos. Kolář"),
    so it is part of a name. `given` holds the folded given names an abbreviation can stand for; a month
    abbreviation ("Aug.", "Sept.") is not one."""
    if not _capitalised(text, start):
        return False
    before = re.search(r"([^\W\d_]+)(\.?)[ \t-]+$", text[max(0, start - 40):start])
    if not before or not before.group(1)[0].isupper():
        return False
    if not before.group(2):
        return True
    # "Kind. Bauern", "Rel. Häusler": a period after a word that is not a given name ends a word, not a name.
    abbr = _fold(before.group(1))
    return len(abbr) >= 2 and abbr not in _MONTH_ABBREVIATIONS and any(g.startswith(abbr) for g in given)


def _before_re(patterns: Sequence[str]) -> Optional["re.Pattern[str]"]:
    """A regex that matches when the folded text ends with one of `patterns` (place or maiden-name words)."""
    return re.compile(rf"(?:{'|'.join(patterns)})\s*$") if patterns else None


def _label_spans(text: str) -> List[Tuple[int, int]]:
    """Column labels: a short bracket that starts a line or a table cell ("[Úředníci] Karel Novák"). A bracket
    with a question mark is an uncertain reading ("| [Kovář?] |"), not a label."""
    return [(m.start(1), m.end(1)) for m in re.finditer(r"(?:^|\|)[ \t]*(\[[^\]\n]*\])", text, re.M)
            if len(_WORD_RE.findall(m.group(1))) <= 4 and "?" not in m.group(1)]


# ---------------------------------------------------------------- names

def name_key(token: str) -> str:
    """A spelling-tolerant key for one name token: folded, `ph` read as `f`, `th` as `t`, `y` as `i`, `w` as
    `v`, Latin case endings and final vowels, s and x dropped while three letters remain, doubled letters made
    single."""
    key = _fold(token)
    for a, b in (("ph", "f"), ("th", "t"), ("y", "i"), ("w", "v")):
        key = key.replace(a, b)
    # Strip endings until none applies, so "Rosie" and "Rosi" both end as "ros".
    stripped = True
    while stripped:
        stripped = False
        for ending in _LATIN_ENDINGS:
            if key.endswith(ending) and len(key) - len(ending) >= 3:
                key = key[: -len(ending)]
                stripped = True
                break
    return re.sub(r"(.)\1+", r"\1", key)


def _distance_at_most_one(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


def names_match(a: str, b: str) -> bool:
    """Equal keys, or keys one edit apart when the shorter has three letters or more and the longer four."""
    return a == b or (min(len(a), len(b)) >= 3 and max(len(a), len(b)) >= 4 and _distance_at_most_one(a, b))


def _name_keys(names: Iterable[str]) -> Set[str]:
    return {name_key(w) for name in names for w in _WORD_RE.findall(name or "") if len(w) >= 2}


def _bracket_spans(text: str) -> List[Tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"\[[^\]\n]*\]", text)]


def _name_runs(text: str) -> List[Tuple[int, int, List[Tuple[int, int]]]]:
    """Runs of capitalised words joined by spaces or hyphens, with lowercase particles (de, du, von, di)
    between two capitalised words: (start, end, word spans)."""
    words = [(m.start(), m.end()) for m in _WORD_RE.finditer(text)]
    runs: List[Tuple[int, int, List[Tuple[int, int]]]] = []
    i = 0
    while i < len(words):
        s, e = words[i]
        if not text[s].isupper():
            i += 1
            continue
        span = [(s, e)]
        j = i + 1
        while j < len(words):
            gap = text[span[-1][1]:words[j][0]]
            if not re.fullmatch(r"[ \t-]+", gap):
                break
            ws, we = words[j]
            if text[ws].isupper():
                span.append((ws, we))
                j += 1
                continue
            particle = text[ws:we].lower() in ("de", "du", "des", "la", "le", "von", "van", "di", "da", "del")
            if (particle and j + 1 < len(words) and re.fullmatch(r"[ \t-]+", text[we:words[j + 1][0]])
                    and text[words[j + 1][0]].isupper()):
                j += 1
                continue
            break
        runs.append((span[0][0], span[-1][1], span))
        i = j
    return runs


def _group_ids(ont: Ontology) -> Tuple[Dict[str, Set[int]], Dict[str, int]]:
    """Ids of the given-name groups ("Wenceslaus" and "Václav" share one): by folded form, and by name key for
    case forms ("Wenceslaum"). A key that two groups share is left out: "Johann" and "Johanna" both give
    `johan`, and a participant Jan must not cover a godmother Johanna."""
    cached = getattr(ont, "_group_ids_cache", None)
    if cached is None:
        forms: Dict[str, Set[int]] = {}
        keys: Dict[str, Set[int]] = {}
        for gid, group in enumerate(ont.given_name_groups()):
            for form in group:
                forms.setdefault(form, set()).add(gid)
                keys.setdefault(name_key(form), set()).add(gid)
        cached = ont._group_ids_cache = (forms, {k: next(iter(g)) for k, g in keys.items() if len(g) == 1})
    return cached


def _word_groups(word: str, ont: Ontology) -> Set[int]:
    forms, keys = _group_ids(ont)
    folded = _fold(word)
    if folded in forms:
        return forms[folded]
    gid = keys.get(name_key(word))
    return {gid} if gid is not None else set()


def _name_findings(orig: str, people: List[Set[str]], people_groups: List[Set[int]], ont: Ontology,
                   occupations: _Occupations, given_keys: Set[str], given_words: Set[str]) -> List[Finding]:
    folded, index = fold_map(orig)
    # index maps folded -> original; build the reverse to find the folded position of an original offset.
    orig_to_folded: Dict[int, int] = {}
    for fi, oi in enumerate(index):
        orig_to_folded.setdefault(oi, fi)
    place_re = _before_re(ont.place_before())
    formula = ont.formula_words()
    titles = ont.title_words()
    brackets = _bracket_spans(orig)
    findings: List[Finding] = []
    seen: Set[str] = set()
    for start, end, spans in _name_runs(orig):
        if any(bs <= start < be for bs, be in brackets):
            continue
        if _fold(orig[spans[0][0]:spans[0][1]]) in _SAINTS:
            continue  # a parish or place named after a saint
        # Each word is a name word (True), a number word (None) or neither (False).
        kinds: List[Optional[bool]] = []
        for ws, we in spans:
            word = orig[ws:we]
            low = _fold(word)
            if (len(low) < 3 or low in formula or occupations.term(low) or re.fullmatch(r"[IVXLC]+", word)
                    or re.match(r"-\s*/", orig[we:we + 4])):  # a word broken across a register line: "Kate- / řiny"
                kinds.append(False)
            else:
                kinds.append(None if parse_number(low) is not None else True)
        # A number word next to a name word is a name ("Pavel Otto"); elsewhere it is a date ("Le Vingt Cinq").
        content: List[str] = []
        content_spans: List[Tuple[int, int]] = []
        for i, ((ws, we), kind) in enumerate(zip(spans, kinds)):
            if kind is None:
                kind = (i > 0 and kinds[i - 1] is True) or (i + 1 < len(kinds) and kinds[i + 1] is True)
            if kind:
                content.append(orig[ws:we])
                content_spans.append((ws, we))
        if not content:
            continue
        # A lone capitalised word, alone or next to formula words ("Ort Neudorf", "Mense Aprilis"), is mostly a
        # place, a heading or a formula word; report it only when it is a given name the workspace knows. An
        # abbreviation must be one exactly, since short keys match too much.
        if len(content) == 1:
            word = content[0]
            # A short word before a period or a colon is an abbreviation ("Lev:", "Mat."), not a sentence end.
            abbreviated = orig[content_spans[0][1]:content_spans[0][1] + 1] in (".", ":") and len(word) < 5
            given = (_fold(word) in given_words) if abbreviated else (name_key(word) in given_keys)
            # "Me Sabrou, notaire", "Herr Gruber", "pan Beneš": a surname after a title is a person.
            before = re.search(r"([^\W\d_]+)[ \t]+$", orig[max(0, content_spans[0][0] - 20):content_spans[0][0]])
            if not given and not (before and _fold(before.group(1)) in titles):
                continue
        if place_re and place_re.search(folded, 0, orig_to_folded.get(start, len(folded))):
            continue
        # One person (or place) must hold more than half of the words: "Pierre Roux" is not covered by a
        # participant Jean Roux, "Guilliaume Morel Rolier" is by Guillaume Morel-Rollier.
        words = [(name_key(w), _word_groups(w, ont)) for w in content]
        covered = max((sum(1 for wk, wg in words if any(names_match(wk, k) for k in keys) or wg & groups)
                       for keys, groups in zip(people, people_groups)), default=0)
        if covered * 2 > len(content):
            continue
        # Report the name without the formula words around it ("Parrain Claude Morel" -> "Claude Morel").
        start, end = content_spans[0][0], content_spans[-1][1]
        text = orig[start:end]
        if text in seen:
            continue
        seen.add(text)
        findings.append(Finding("name", text, "orig", start, end, text))
    return findings


# ---------------------------------------------------------------- entry point

def coverage_findings(orig: str, translation: str, participants: Sequence[Participant], ont: Ontology,
                      checks: Iterable[str] = CHECKS, occupation_details: Iterable[str] = (),
                      extra_names: Iterable[str] = (), given_names: Iterable[str] = ()) -> List[Finding]:
    """What `orig` and `translation` name that no participant holds.

    `occupation_details` are occupation and detail texts of the record's events; `extra_names` are names that
    are not participants but cover a capitalised word (places, addresses); `given_names` are the workspace's
    given names, the only single words the name check reports."""
    checks = set(checks)
    findings: List[Finding] = []
    sources = [(orig or "", "orig"), (translation or "", "translation")]
    if "age" in checks:
        have = _bundle_ages(participants, ont.age_units())
        seen_ages: Set[Tuple[int, str]] = set()
        for text, field_name in sources:
            for age, start, end in _text_ages(text, field_name, ont):
                if age in have or age in seen_ages:
                    continue
                seen_ages.add(age)
                findings.append(Finding("age", text[start:end], field_name, start, end, f"{age[0]} {age[1]}"))
    occupations = occupations_for(ont)
    if "occupation" in checks:
        have_terms: Set[str] = set()
        for text in [p.occupation for p in participants] + list(occupation_details):
            have_terms |= occupations.terms_in(text or "")
        person_words = {_fold(w) for p in participants for n in p.names for w in _WORD_RE.findall(n or "")}
        given = {form for group in ont.given_name_groups() for form in group}
        place_re, surname_re = _before_re(ont.place_before()), _before_re(ont.surname_before())
        seen_terms: Set[str] = set()
        for text, field_name in sources:
            folded, index = fold_map(text)
            labels = _label_spans(text)
            for m in _WORD_RE.finditer(folded):
                term = occupations.term(m.group(0))
                if not term or term in have_terms or term in seen_terms:
                    continue
                start, end = index[m.start()], index[m.end()]
                # A word of a participant's name is a name, not an occupation, even in lowercase: old registers
                # are often transcribed without capitals ("anne mercier", "claudine couturier").
                if m.group(0) in person_words or _in_name(text, start, end, given):
                    continue
                # A maiden surname ("rozená Kolář", "geb. Schneider"), a village after a place word ("ze Sluh"),
                # a column label ("[Úředníci]").
                if surname_re and surname_re.search(folded, 0, m.start()):
                    continue
                if place_re and _capitalised(text, start) and place_re.search(folded, 0, m.start()):
                    continue
                if any(ls <= start < le for ls, le in labels):
                    continue
                seen_terms.add(term)
                findings.append(Finding("occupation", text[start:end], field_name, start, end, term))
    if "name" in checks:
        names = [p.names for p in participants] + [[n] for n in extra_names]
        people = [_name_keys(ns) for ns in names]
        people_groups = [{g for n in ns for w in _WORD_RE.findall(n or "") for g in _word_groups(w, ont)}
                         for ns in names]
        findings.extend(_name_findings(orig or "", people, people_groups, ont, occupations, _name_keys(given_names),
                                       {_fold(w) for n in given_names for w in _WORD_RE.findall(n or "")}))
    return findings


# ---------------------------------------------------------------- bundles and stored records

def _person_names(person: Dict[str, Any]) -> List[str]:
    names = [person.get(k) or "" for k in ("full_name", "given_name", "surname", "maiden_surname")]
    variants = person.get("name_variants") or []
    if isinstance(variants, str):
        variants = json.loads(variants or "[]")
    for v in variants:
        names.append(v.get("name", "") if isinstance(v, dict) else str(v))
    return [n for n in names if n]


def participants_from_bundle(bundle: Dict[str, Any],
                             person: Callable[[str], Optional[Dict[str, Any]]]) -> Tuple[List[Participant], List[str]]:
    """Participants of a bundle's events and the occupation and detail texts of those events. `person` looks up
    a stored person by id; the bundle's `new_persons` come first."""
    new = {p.get("id"): p for p in bundle.get("new_persons") or []}
    participants: List[Participant] = []
    details: List[str] = []
    for ev in bundle.get("events") or []:
        details += [ev.get("occupation") or "", ev.get("detail") or ""]
        for part in ev.get("participants") or []:
            pid = part.get("person_id")
            found = new.get(pid) or (person(pid) if pid else None) or {}
            participants.append(Participant(_person_names(found), str(part.get("age_text") or ""),
                                            part.get("occupation") or "", part.get("role") or ""))
    return participants, [d for d in details if d]


def participants_from_db(con: Any, record_id: str) -> Tuple[List[Participant], List[str]]:
    """Participants and event occupation and detail texts of the events that cite `record_id` in SQLite."""
    participants = [
        Participant(_person_names({"full_name": full, "given_name": given, "surname": sur, "maiden_surname": maiden,
                                   "name_variants": variants}), age or "", occ or "", role or "")
        for full, given, sur, maiden, variants, age, occ, role in con.execute(
            "SELECT p.full_name, p.given_name, p.surname, p.maiden_surname, p.name_variants_json, ep.age_text, "
            "ep.occupation, ep.role FROM event_evidence ee JOIN event_participants ep ON ep.event_id = ee.event_id "
            "LEFT JOIN persons p ON p.id = ep.person_id WHERE ee.record_id = ?", (record_id,))
    ]
    details = [t for occ, detail in con.execute(
        "SELECT e.occupation, e.detail FROM event_evidence ee JOIN events e ON e.id = ee.event_id "
        "WHERE ee.record_id = ?", (record_id,)) for t in (occ, detail) if t]
    return participants, details


# ---------------------------------------------------------------- record coverage

def _workspace_names(con: Any) -> Tuple[List[str], List[str]]:
    """Place names, address labels and aliases (they cover capitalised words), and the workspace's given names."""
    known = [n for (n,) in con.execute("SELECT name FROM places") if n]
    for label, extra in con.execute("SELECT label, extra_json FROM addresses"):
        known.append(label or "")
        known += (json.loads(extra or "{}") or {}).get("aliases") or []
    given = [n for (n,) in con.execute("SELECT DISTINCT given_name FROM persons") if n]
    return known, given


def record_coverage(root: str, target: str, db_path: Optional[str] = None) -> Tuple[str, List[Finding]]:
    """(record id, findings) for an unapplied bundle file or a stored record id, with all checks.

    Raises ValueError for a file that is not a record bundle or an unknown record id."""
    import os

    from .db import connect_db, default_db_path, sync_db
    from .ontology import load_ontology
    from .storage import CanonicalStore, read_json

    store = CanonicalStore(root)
    ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
    db_path = db_path or default_db_path(root)
    sync_db(root, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        known, given = _workspace_names(con)
        if os.path.isfile(target):
            try:
                bundle = read_json(target)
            except ValueError as exc:
                raise ValueError(f"{target} is not a record bundle: {exc}") from exc
            rec = bundle.get("record") if isinstance(bundle, dict) else None
            if not isinstance(rec, dict) or not rec.get("id"):
                raise ValueError(f"{target} is not a record bundle: it needs a `record` object with an `id`.")
            raw_tr = rec.get("transcription")
            if isinstance(raw_tr, str):
                tr = {"orig": raw_tr}
            elif isinstance(raw_tr, dict):
                tr = raw_tr
            else:
                tr = {}
            orig, translation = tr.get("orig") or "", tr.get("translation") or ""
            participants, details = participants_from_bundle(
                bundle, lambda pid: read_json(store.person_shard_path(pid), {}).get(pid))
            known += [p.get("full_name") or "" for p in bundle.get("new_persons") or []]
            rid = str(rec["id"])
        else:
            row = con.execute("SELECT orig_text, translation_text FROM records WHERE id = ?", (target,)).fetchone()
            if not row:
                raise ValueError(f"Unknown record: {target}")
            orig, translation = row[0] or "", row[1] or ""
            participants, details = participants_from_db(con, target)
            rid = target
    finally:
        con.close()
    return rid, coverage_findings(orig, translation, participants, ont, occupation_details=details,
                                  extra_names=known, given_names=given)


def format_findings(record_id: str, findings: Sequence[Finding]) -> str:
    if not findings:
        return f"{record_id}: nothing in the text is missing from the participants."
    lines = [f"{record_id}: {len(findings)} item(s) in the text that no participant holds."]
    for check in CHECKS:
        group = [f for f in findings if f.check == check]
        if not group:
            continue
        lines.append(f"{check}:")
        for f in group:
            extra = f"  ({f.value})" if f.check == "age" else ""
            lines.append(f"  {f.field} {f.start}-{f.end}  '{f.text}'{extra}")
    return "\n".join(lines)
