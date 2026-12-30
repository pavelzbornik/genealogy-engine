"""Names and birth outcomes are independent claims. Labels never become names."""
from __future__ import annotations

import json


VITAL = ("birth", "baptism", "death", "burial")


def name_error(person):
    status = person.get("name_status")
    if "name_status" not in person:
        if not any(isinstance(person.get(k), str) and person[k].strip()
                   for k in ("given_name", "surname", "full_name")):
            return "new_person needs a name or an explicit name_status"
        return None
    if not isinstance(status, dict) or status.get("kind") not in ("unknown", "never_named"):
        return "name_status must specify unknown or never_named"
    if status["kind"] == "never_named":
        if not isinstance(status.get("record_id"), str) or not status["record_id"].strip():
            return "name_status never_named requires a record_id"
    if set(status) != ({"kind"} if status["kind"] == "unknown" else {"kind", "record_id"}):
        return "Unexpected fields in name_status"
    full, given, surname = (person.get(k) or "" for k in ("full_name", "given_name", "surname"))
    if not all(isinstance(s, str) for s in (full, given, surname)) or given.strip() or (
            full.strip() and full.strip() != surname.strip()):
        return "With name_status keep only a known surname, without a given name or description"
    return None


def principal(event):
    people = [p.get("person_id") for p in event.get("participants") or [] if p.get("role") == "principal"]
    return people[0] if len(people) == 1 else None


def outcome_error(event):
    if "birth_outcome" not in event:
        return None
    value = event["birth_outcome"]
    if (not isinstance(value, dict) or set(value) != {"kind", "record_id"}
            or value.get("kind") not in ("stillborn", "live_birth")):
        return "birth_outcome requires stillborn or live_birth and a record_id"
    if event.get("kind") not in VITAL or not principal(event):
        return "birth_outcome requires a birth, baptism, death or burial with one principal"
    rid = value["record_id"]
    if not isinstance(rid, str) or not rid.strip() or not any(
            e.get("record_id") == rid for e in event.get("evidence") or []):
        return "birth_outcome must cite a record in the event evidence"
    return None


def linked_record(con, pid, rid):
    return con.execute("""SELECT 1 FROM person_records pr JOIN records r ON r.id=pr.record_id
                          WHERE pr.person_id=? AND pr.record_id=? LIMIT 1""", (pid, rid)).fetchone() is not None


def outcomes(con):
    """Accepted outcomes keyed by person. A missing conclusion is distinct from live birth."""
    values = {}
    for pid, raw, rid in con.execute("""
        SELECT p.person_id,e.extra_json,ee.record_id FROM events e
        JOIN event_participants p ON p.event_id=e.id AND p.role='principal'
        JOIN event_evidence ee ON ee.event_id=e.id
        JOIN records r ON r.id=ee.record_id
        WHERE e.status='accepted' AND e.kind IN ('birth','baptism','death','burial')
          AND e.extra_json LIKE '%birth_outcome%'"""):
        claim = json.loads(raw).get("birth_outcome")
        if isinstance(claim, dict) and claim.get("record_id") == rid and claim.get("kind") in ("stillborn", "live_birth"):
            values.setdefault(pid, set()).add(claim["kind"])
    return {pid: next(iter(kinds)) for pid, kinds in values.items() if len(kinds) == 1}
