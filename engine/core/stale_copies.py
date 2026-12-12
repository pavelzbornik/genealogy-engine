"""Events that copy a record's reading into their text but cite no record.

Events migrated from older biographies (`ev_bio_*`, `ev_leg_*`) often hold a copy of a record's reading in `detail`
or `conflict_note` and cite no record (every `evidence.record_id` is null). A corrected reading of that record never
reaches them, so the profile keeps showing the old text. These helpers find such events for the people of a record,
so `record apply` and `record reading` can name them and the commands that fix them.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

UNCERTAIN_MARK = "(?)"
_WORD_RE = re.compile(r"\w{3,}", re.UNICODE)


def _words(text: str) -> Set[str]:
    return {w.casefold() for w in _WORD_RE.findall(text or "")}


def record_reading_text(summary: Any, orig: Any, translation: Any) -> str:
    return f"{summary or ''}\n{orig or ''}\n{translation or ''}"


def record_person_ids(con, record_id: str) -> Set[str]:
    """People who take part in an event citing the record."""
    return {str(r[0]) for r in con.execute(
        "SELECT DISTINCT ep.person_id FROM event_evidence ee JOIN event_participants ep ON ep.event_id = ee.event_id "
        "WHERE ee.record_id = ?", (record_id,))}


def unlinked_events(con, person_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """Events of these people that cite no record and have text in detail or conflict_note."""
    ids = sorted(set(person_ids))
    if not ids:
        return []
    rows = con.execute(
        f"SELECT DISTINCT e.id, ep.person_id, e.year, e.detail, e.conflict_note FROM events e "
        f"JOIN event_participants ep ON ep.event_id = e.id "
        f"WHERE ep.person_id IN ({','.join('?' * len(ids))}) "
        f"AND (COALESCE(e.detail, '') <> '' OR COALESCE(e.conflict_note, '') <> '') "
        f"AND NOT EXISTS (SELECT 1 FROM event_evidence ee WHERE ee.event_id = e.id "
        f"AND COALESCE(ee.record_id, '') <> '') ORDER BY e.id, ep.person_id", ids)
    return [{"event_id": str(r[0]), "person_id": str(r[1]), "year": r[2],
             "text": f"{r[3] or ''}\n{r[4] or ''}"} for r in rows]


def fix_hint(person_id: str, event_id: str, record_id: str) -> str:
    return (f"Fix the text with `person correct-event {person_id} {event_id} '{{\"detail\": \"...\"}}'`, "
            f"or cite the record with `person add-evidence {person_id} {event_id} "
            f"'{{\"record_id\": \"{record_id}\", \"confidence\": \"doc\"}}'`.")


def stale_copy_warnings(con, record_id: str, person_ids: Iterable[str],
                        old_text: Optional[str] = None, new_text: Optional[str] = None) -> List[str]:
    """Warn about unlinked events whose text holds words the old reading had and the new one lacks, or "(?)".

    Without an old and a new text, only "(?)" counts.
    """
    removed = _words(old_text or "") - _words(new_text or "") if old_text is not None else set()
    warnings: List[str] = []
    seen: Set[str] = set()
    for ev in unlinked_events(con, person_ids):
        if ev["event_id"] in seen:
            continue
        hits = sorted(w for w in set(_WORD_RE.findall(ev["text"])) if w.casefold() in removed)
        uncertain = UNCERTAIN_MARK in ev["text"]
        if not hits and not uncertain:
            continue
        seen.add(ev["event_id"])
        why = []
        if hits:
            why.append(f"words the old reading had: {', '.join(hits)}")
        if uncertain:
            why.append(f"an uncertain reading {UNCERTAIN_MARK}")
        warnings.append(
            f"Event {ev['event_id']} of {ev['person_id']} cites no record, and its detail or conflict_note holds "
            f"{' and '.join(why)}. It may copy the reading of {record_id}, which does not reach it. "
            + fix_hint(ev["person_id"], ev["event_id"], record_id))
    return warnings
