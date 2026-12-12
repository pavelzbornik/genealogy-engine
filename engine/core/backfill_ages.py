"""Fill participants' stated ages (`age_text`) from the act's transcription where only one reading fits.

Older events (legacy backfill, GEDCOM import, migration) carry participants without `age_text`, although the
act they cite states the age. `backfill_ages` reads `transcription.orig` of the one `doc` record an accepted
marriage, death or burial cites, finds its age phrases with the extraction-coverage age patterns, and fills:

- death or burial: the `principal`, when the act states exactly one age;
- marriage: the `groom` and the `bride`, when the act states exactly two ages, in that order.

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
LISTED_REASONS = ("ages_ambiguous", "infant_age", "shared_record", "several_doc_records")

_UNIT_RANK = {"year": 0, "month": 1, "week": 2, "day": 3}
_AND = r",?\s*(?:a|et|und|e|and)\s+"
_JOINER = r"(?:" + _AND + r"|\s+)"
# A number before a smaller unit joins only through a joining word: "20 a 3 měsíce", not "č. 5 3 měsíce".
_BEFORE = re.compile(r"(\w+)\s*" + _AND + r"$")
_AFTER = re.compile(r"^" + _JOINER + r"(\w+)\s+(\w+)")

Pair = Tuple[int, str]


def age_phrases(text: str, ont: Ontology) -> List[Tuple[str, List[Pair]]]:
    """The age phrases of `text` in order, each as (text as written, [(number, unit), ...]).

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
    phrases: List[Tuple[str, List[Pair]]] = []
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
            phrases.append((text[start:end], pairs))
    return phrases


def _unit_of(word: str, units: Dict[str, str]) -> Optional[str]:
    return units.get(_fold(word))


def _falls(first: str, second: str, units: Dict[str, str]) -> bool:
    a, b = parse_ages(first, units), parse_ages(second, units)
    return bool(a and b) and _UNIT_RANK.get(b[0][1], 0) > _UNIT_RANK.get(a[-1][1], 0)


def _years(pairs: List[Pair]) -> Optional[int]:
    return next((n for n, unit in pairs if unit == "year"), None)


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
        shards = {path: read_json(path, {}) for path in sorted(glob.glob(os.path.join(store.data_dir, "events", "*", "*.json")))}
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
                phrases: List[Tuple[str, List[Pair]]] = []
                if not docs:
                    reason = "no_doc_record"
                elif len(docs) > 1:
                    reason = "several_doc_records"
                elif citing[rec_id] > 1:
                    reason = "shared_record"
                elif not _orig(records.get(rec_id) or {}).strip():
                    reason = "no_transcription"
                else:
                    phrases = age_phrases(_orig(records[rec_id]), ont)
                    if not phrases:
                        reason = "no_age"
                    elif len(phrases) != len(roles) or any(sum(p.get("role") == r for p in targets) != 1 for r in roles):
                        reason = "ages_ambiguous"
                for part in targets:
                    row = {"event_id": ev_id, "person_id": part.get("person_id"), "role": part.get("role"),
                           "record_id": rec_id or (docs or [None])[0]}
                    if part.get("age_text"):
                        counts["has_age"] += 1
                        continue
                    why = reason
                    phrase, pairs = phrases[roles.index(part["role"])] if not why else ("", [])
                    years = _years(pairs) if not why else None
                    if not why and years is None:
                        why = "infant_age"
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
