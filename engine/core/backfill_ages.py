"""Fill participants' stated ages (`age_text`) from the act's transcription where only one reading fits.

Older events (legacy backfill, GEDCOM import, migration) carry participants without `age_text`, although the
act they cite states the age. `backfill_ages` reads `transcription.orig` of the one `doc` record an accepted
marriage, death or burial cites, finds its age phrases with the extraction-coverage age patterns, and fills:

- death or burial: the `principal`, when the act states exactly one age;
- marriage: the `groom` and the `bride`, when the act states exactly two ages, in that order.

Before each age, the last given name of the act's participants must be the target's, with the target's surname
in the text and no kinship word between that name and the age. A death register's labelled age column needs
no name. On a marriage, a groom named after a "son" word or a bride after a "daughter" word, or both after either,
is skipped (`named_as_parent`): the act is then their child's marriage, cited for theirs, and the age the
child's.

It writes the years as digits ("23"), never overwrites an `age_text`, and lists every case it skips with a
reason, so an agent can place the rest with `person set-age` after reading the act.
"""
from __future__ import annotations

import glob
import os
import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .extraction_coverage import text_ages
from .numbers import _fold, parse_ages, parse_number
from .ontology import Ontology, load_ontology
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes, refresh_reasoner

KIND_ROLES = {"death": ("principal",), "burial": ("principal",), "marriage": ("groom", "bride")}
# Reasons an agent can act on by reading the act; the others are only counted.
LISTED_REASONS = ("ages_ambiguous", "name_not_before_age", "named_as_parent", "infant_age", "shared_record",
                  "several_doc_records", "participants_unclear")

_UNIT_RANK = {"year": 0, "month": 1, "week": 2, "day": 3, "hour": 4, "minute": 5}
_AND = r",?\s*(?:a|et|und|e|and)\s+"
_JOINER = r"(?:" + _AND + r"|\s+)"
# A number before a smaller unit joins only through a joining word: "20 a 3 měsíce", not "č. 5 3 měsíce".
_BEFORE = re.compile(r"(\w+)\s*" + _AND + r"$")
_AFTER = re.compile(r"^" + _JOINER + r"(\w+)\s+(\w+)")

Pair = Tuple[int, str]
# Folded kinship words: one between a participant's name and an age means the age may be a relative's
# ("Jean Dupont, fils de Pierre Dupont, âgé de 60 ans").
_KIN = re.compile(r"(?:fils|fille|pere|mere|veuve?|epou|syn|syna|dcer|otec|otce|matk|vdov|manzel|sohn|tochter|vater"
                  r"|mutter|witwe|ehefrau|figli|padre|madre|vedov|moglie|filius|filia|pater|mater|vidu|uxor|son"
                  r"|daughter|father|mother|widow|wife)\w*")
# Folded "son of" / "daughter of" words: a participant named after one in the couple's part of a marriage act is
# a parent ("Marie Roux, fille de Pierre Roux et de Anne Morel, âgée de 20 ans").
_SON = re.compile(r"(?:fils|syn|syna|synem|sohns?|sohnes|figli[o]?|fili(?:us|um|i|o)|sons?)")
_DAUGHTER = re.compile(r"(?:filles?|dcz?er\w*|tochter|figlia|fili(?:a|ae|am)|daughters?)")
# A death register's age column ("[Věk] 85", or "stáří 80 let" right after a column break "|") states the
# deceased's age, whoever the row names before it. Prose such as "âgé de 40 ans", "age 40" or "otec Jan ve
# stáří 30 let" is no column: it may be someone else's age.
_AGE_LABEL = re.compile(r"\s*\[\s*(?:vek|stari)\s*\]")
_AGE_BARE = re.compile(r"\s*stari\b")
_COLUMN_BREAK = re.compile(r"(?:^|[|\n])\s*$")


def age_phrases(text: str, ont: Ontology) -> List[Tuple[str, List[Pair]]]:
    """The age phrases of `text` in order, each as (text as written, [(number, unit), ...])."""
    return [(text[start:end], pairs) for start, end, pairs in _age_spans(text, ont)]


def _age_spans(text: str, ont: Ontology) -> List[Tuple[int, int, List[Pair]]]:
    """Each age phrase of `text` as (start, end, pairs).

    Matches that overlap or sit next to each other in falling units ("81 ans 10 mois") form one phrase, and a
    bare number joined to a smaller unit ("20 a 3 měsíce") joins the phrase it precedes."""
    units = ont.age_units()
    spans: List[List[int]] = []
    for _age, start, end in text_ages(text, "orig", ont):
        if spans:
            last = spans[-1]
            gap = text[last[1]:start]
            if start <= last[1] or (re.fullmatch(_JOINER, gap) and _falls(text[last[0]:last[1]], text[start:end], units)):
                last[1] = max(last[1], end)
                continue
        spans.append([start, end])
    phrases: List[Tuple[int, int, List[Pair]]] = []
    for start, end in spans:
        pairs = parse_ages(text[start:end], units)
        if pairs and pairs[0][1] != "year":
            m = _BEFORE.search(text[:start])
            if m and parse_number(m.group(1)) is not None:
                start = m.start()
        elif pairs and pairs[-1][1] == "year":
            m = _AFTER.match(text[end:])
            if m and parse_number(m.group(1)) is not None and _unit_of(m.group(2), units) in ("month", "week", "day"):
                end += m.end()
        pairs = parse_ages(text[start:end], units)
        if pairs:
            phrases.append((start, end, pairs))
    return phrases


def _unit_of(word: str, units: Dict[str, str]) -> Optional[str]:
    return units.get(_fold(word))


def _falls(first: str, second: str, units: Dict[str, str]) -> bool:
    a, b = parse_ages(first, units), parse_ages(second, units)
    return bool(a and b) and _UNIT_RANK.get(b[0][1], 0) > _UNIT_RANK.get(a[-1][1], 0)


def _years(pairs: List[Pair]) -> Optional[int]:
    return next((n for n, unit in pairs if unit == "year"), None)


def _stems(*names: Any) -> List[str]:
    """Folded stems (first five letters) of the words of `names`: "Nováková" and "Novák" share one."""
    words = {w for n in names if isinstance(n, str) for w in re.findall(r"\w+", _fold(n)) if len(w) >= 3}
    return sorted({w[:5] for w in words})


def _name_stems(person: Dict[str, Any], part: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """(given-name stems, surname stems) a record may write for a participant."""
    rec = part.get("recorded") if isinstance(part.get("recorded"), dict) else {}
    return (_stems(person.get("given_name"), rec.get("given")),
            _stems(person.get("surname"), rec.get("surname"), rec.get("birth_surname")))


def _named_last(text: str, target: str, names: Dict[str, Tuple[List[str], List[str]]]) -> bool:
    """Whether the last given name of the act's participants (`names`) in `text` is only `target`'s, `target`'s
    surname appears in `text` too, and no kinship word follows `target`'s first given name. A father or witness
    named before the age fails it, a namesake father ("Jean Dupont, fils de Jean Dupont") included."""
    given, surname = names.get(target, ([], []))
    words = re.findall(r"\w+", _fold(text))
    if surname and not any(w.startswith(st) for st in surname for w in words):
        return False
    if not given:
        return bool(surname)
    own = [i for i, w in enumerate(words) if any(w.startswith(st) for st in given)]
    if not own or any(_KIN.fullmatch(w) for w in words[own[0] + 1:]):
        return False
    for word in reversed(words):
        hits = {pid for pid, (g, _s) in names.items() if any(word.startswith(st) for st in g)}
        if hits:
            return hits == {target}
    return False


def _named_as_parent(text: str, role: str, target: str, spouse: Optional[str],
                     names: Dict[str, Tuple[List[str], List[str]]]) -> bool:
    """Whether `text`, the groom's or the bride's part of a marriage act, names `target` as a parent: after a
    "son" word for a groom or a "daughter" word for a bride ("Marie, dcera Petra a Rosalie"), or together with
    `spouse` after either word ("fils de Paul et de Louise"). Names match by given name, or surname when no given
    name is known. The groom's "fils de ..." after his age, in the bride's part, does not skip the bride."""
    words = re.findall(r"\w+", _fold(text))

    def mentions(pid: Optional[str]) -> List[int]:
        given, surname = names.get(pid, ([], [])) if pid else ([], [])
        return [i for i, w in enumerate(words) if any(w.startswith(st) for st in given or surname)]

    own, other = mentions(target), mentions(spouse)
    child = _SON if role == "groom" else _DAUGHTER
    if own and any(child.fullmatch(w) for w in words[:own[-1]]):
        return True
    return bool(own and other) and any((_SON.fullmatch(w) or _DAUGHTER.fullmatch(w))
                                       for w in words[:min(own[-1], other[-1])])


def _persons(store: CanonicalStore) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for path in glob.glob(os.path.join(store.data_dir, "persons", "*.json")):
        out.update({pid: p for pid, p in (read_json(path, {}) or {}).items() if isinstance(p, dict)})
    return out


def _records(store: CanonicalStore) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for path in glob.glob(os.path.join(store.data_dir, "records", "*.json")):
        for rec_id, rec in (read_json(path, {}) or {}).items():
            if isinstance(rec, dict):
                out[rec_id] = rec
    return out


def _orig(rec: Dict[str, Any]) -> str:
    tr = rec.get("transcription")
    text = tr.get("orig") if isinstance(tr, dict) else tr
    return text if isinstance(text, str) else ""


def _doc_records(ev: Dict[str, Any]) -> List[str]:
    return sorted({src.get("record_id") for src in ev.get("evidence") or []
                   if isinstance(src, dict) and src.get("confidence") == "doc" and src.get("record_id")})


def backfill_ages(root: str, db_path: Optional[str] = None, dry_run: bool = True,
                  kinds: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Fill `age_text` where the act leaves one reading (see the module docstring); a dry run writes nothing."""
    store = CanonicalStore(root)
    ont = load_ontology(store.load_project().get("adapters") or ("cz", "fr"))
    wanted = set(kinds or KIND_ROLES) & set(KIND_ROLES)
    filled: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    counts: Counter = Counter()
    with workspace_lock(root):
        records = _records(store)
        persons = _persons(store)
        shards = {path: read_json(path, {}) for path in sorted(glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")))}
        # Every participant of every event that cites a record, to tell the target from a parent or witness.
        named: Dict[str, Dict[str, Tuple[List[str], List[str]]]] = defaultdict(dict)
        for events in shards.values():
            for ev in events.values():
                if not isinstance(ev, dict):
                    continue
                for src in ev.get("evidence") or []:
                    rid = src.get("record_id") if isinstance(src, dict) else None
                    for part in ev.get("participants") or [] if rid else []:
                        pid = part.get("person_id")
                        given, surname = _name_stems(persons.get(pid) or {}, part)
                        old = named[rid].get(pid, ([], []))
                        named[rid][pid] = (sorted(set(old[0]) | set(given)), sorted(set(old[1]) | set(surname)))
        # Records that more than one accepted marriage, death or burial cites as `doc`.
        citing: Dict[str, int] = defaultdict(int)
        for events in shards.values():
            for ev in events.values():
                if isinstance(ev, dict) and ev.get("kind") in KIND_ROLES and ev.get("status", "accepted") == "accepted":
                    for rec_id in _doc_records(ev):
                        citing[rec_id] += 1
        changes: Dict[str, Dict[str, Any]] = {}
        for path, events in shards.items():
            for ev_id, ev in events.items():
                if not isinstance(ev, dict) or ev.get("kind") not in wanted \
                        or ev.get("status", "accepted") != "accepted":
                    continue
                roles = KIND_ROLES[ev["kind"]]
                targets = [p for p in ev.get("participants") or [] if p.get("role") in roles]
                if not targets:
                    continue
                docs = _doc_records(ev)
                rec_id = docs[0] if len(docs) == 1 else None
                reason = None
                phrases: List[Tuple[int, int, List[Pair]]] = []
                text = ""
                if not docs:
                    reason = "no_doc_record"
                elif len(docs) > 1:
                    reason = "several_doc_records"
                elif citing[rec_id] > 1:
                    reason = "shared_record"
                elif not _orig(records.get(rec_id) or {}).strip():
                    reason = "no_transcription"
                else:
                    text = _orig(records[rec_id])
                    phrases = _age_spans(text, ont)
                    if any(sum(p.get("role") == r for p in targets) != 1 for r in roles):
                        reason = "participants_unclear"
                    elif not phrases:
                        reason = "no_age"
                    elif len(phrases) != len(roles):
                        reason = "ages_ambiguous"
                for part in targets:
                    row = {"event_id": ev_id, "person_id": part.get("person_id"), "role": part.get("role"),
                           "record_id": rec_id or (docs or [None])[0]}
                    if part.get("age_text"):
                        counts["has_age"] += 1
                        continue
                    why = reason
                    phrase, pairs = "", []
                    if not why:
                        i = roles.index(part["role"])
                        start, end, pairs = phrases[i]
                        phrase = text[start:end]
                        # The participant's name must come between the previous age and this one, so a
                        # parent's or witness's age is never placed on the couple or the deceased.
                        before = text[phrases[i - 1][1] if i else 0:start]
                        folded = _fold(phrase)
                        column = ev["kind"] != "marriage" and bool(
                            _AGE_LABEL.match(folded)
                            or (_AGE_BARE.match(folded) and _COLUMN_BREAK.search(text[:start])))
                        if not column and not _named_last(before, part.get("person_id"), named[rec_id]):
                            why = "name_not_before_age"
                        elif ev["kind"] == "marriage" and _named_as_parent(
                                before, part["role"], part.get("person_id"),
                                next(p.get("person_id") for p in targets if p is not part), named[rec_id]):
                            why = "named_as_parent"
                        elif _years(pairs) is None:
                            why = "infant_age"
                    years = _years(pairs)
                    if why:
                        counts[why] += 1
                        if why in LISTED_REASONS:
                            skipped.append(dict(row, reason=why, **({"phrase": phrase} if phrase else {})))
                        continue
                    counts["filled"] += 1
                    filled.append(dict(row, age_text=str(years), phrase=phrase))
                    if not dry_run:
                        part["age_text"] = str(years)
                        changes[path] = events
        result: Dict[str, Any] = {"dry_run": dry_run, "counts": dict(counts), "filled": filled, "skipped": skipped}
        if dry_run or not changes:
            return result
        check_changes(root, changes, db_path=db_path, allow_soft=True)
        for path, events in changes.items():
            write_json_atomic(path, events)
    try:
        result["sync"] = refresh_reasoner(root, db_path=db_path)
    except Exception as exc:  # the ages are written; a failed refresh is reported, not raised
        result["sync_error"] = str(exc)
    return result
