"""Names and birth outcomes are independent claims. Labels never become names."""
from __future__ import annotations

import json
import re
from calendar import monthrange
from datetime import date
from functools import lru_cache

from .ontology import load_ontology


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


def birth_claims(con, ont=None):
    """Return accepted claims, contradictions and malformed entries, including private evidence."""
    claims, problems = {}, []
    for eid, kind, status, raw in con.execute("""
            SELECT id,kind,status,extra_json FROM events
            WHERE instr(extra_json,'birth_outcome') > 0 ORDER BY id"""):
        extra = json.loads(raw)
        if "birth_outcome" not in extra:
            continue
        claim = extra["birth_outcome"]
        people = [{"person_id": p[0], "role": "principal"} for p in con.execute(
            "SELECT person_id FROM event_participants WHERE event_id=? AND role='principal'", (eid,))]
        sources = [{"record_id": s[0]} for s in con.execute(
            "SELECT record_id FROM event_evidence JOIN records ON id=record_id WHERE event_id=?", (eid,))]
        problem = outcome_error(dict(kind=kind, participants=people, evidence=sources, birth_outcome=claim))
        if problem:
            problems.append((eid, [p["person_id"] for p in people], problem))
        elif status == "accepted":
            claims.setdefault(people[0]["person_id"], []).append((claim["kind"], eid, claim["record_id"]))
    conflicts = set()
    if claims and ont is None:
        ont = load_ontology()
    for pid, rows in claims.items():
        kinds = {row[0] for row in rows}
        if len(kinds) > 1 or ("stillborn" in kinds and later_life(con, pid, ont)):
            conflicts.add(pid)
    return claims, conflicts, problems


def _life_date_bound(kind, precision, year, year_end, month, day):
    """Latest possible birth or earliest possible death, using only firm bounds."""
    birth = kind == "birth"
    try:
        if precision == "exact":
            return date(year, month, day)
        if precision == "month":
            return date(year, month, monthrange(year, month)[1] if birth else 1)
        if precision == "range":
            if not (isinstance(year, int) and isinstance(year_end, int) and 1 <= year <= year_end <= 9999):
                return None
            year = year_end if birth else year
        elif precision not in ("year", "before" if birth else "after"):
            return None
        return date(year, 12, 31) if birth else date(year, 1, 1)
    except (TypeError, ValueError, OverflowError):
        # Missing or invalid components (including zero placeholders) prove no order.
        return None


def later_life(con, pid, ont=None):
    """A later burial is compatible with stillbirth. A demonstrably later death is not."""
    ont = ont or load_ontology()
    births, deaths = [], []
    for kind, role, age, precision, year, year_end, month, day in con.execute("""
            SELECT e.kind,ep.role,ep.age_text,e.precision,e.year,e.year_end,e.month,e.day
            FROM event_participants ep JOIN events e ON e.id=ep.event_id
            WHERE ep.person_id=? AND e.status='accepted'""", (pid,)):
        if role == "mentioned":
            continue
        # A deceased spouse or parent still lived past birth. Only the child's
        # own vital and post-death events can support a stillbirth.
        post_death = ont.event_kinds.get(kind, {}).get("sets_life_bound") == "post_death"
        if role != "principal" or (kind not in VITAL and not post_death):
            return True
        if kind in ("death", "burial") and age and _positive_age(age):
            return True
        if kind in ("birth", "death"):
            bound = _life_date_bound(kind, precision, year, year_end, month, day)
            if bound is not None:
                (births if kind == "birth" else deaths).append(bound)
    return bool(births and deaths and max(deaths) > min(births)) or bool(con.execute(
        "SELECT 1 FROM relationships WHERE kind='parent_child' AND status='accepted' AND from_person_id=?", (pid,)
    ).fetchone())


def outcomes(con):
    claims, conflicts, _ = birth_claims(con)
    return {pid: rows[0][0] for pid, rows in claims.items() if pid not in conflicts}


@lru_cache(maxsize=1)
def _all_age_units():
    from .ontology import Ontology

    return Ontology({}, {}).age_units()


def _positive_age(text):
    from .numbers import parse_ages

    if re.search(r"\d[./-]\d", text):
        return False
    units = _all_age_units()
    return _short_age(text, units) is not None or any(n > 0 for n, _ in parse_ages(text, units))


def _short_age(text, units):
    """Only print an unambiguous single age. Never pass free text through to a label."""
    from .calendars import fold_ascii
    from .numbers import parse_number

    match = re.fullmatch(r"([a-z]+|[0-9]{1,3})\s+([a-z]+)\.?", fold_ascii(text or "").strip().lower())
    if not match:
        return None
    numeral, word = match.groups()
    unit = units.get(word)
    if unit not in ("minute", "hour", "day", "week"):
        return None
    english = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
    n = english.index(numeral) if numeral in english else parse_number(numeral)
    return (n, unit) if n and n > 0 else None


def project_reader_facts(con, ont):
    """Project only eligible facts. Never put source IDs, age text or editorial labels in the reader column."""
    from .restricted import event_marks, restricted_evidence

    marked = {pid: (given, surname, full, raw) for pid, given, surname, full, raw in con.execute(
        "SELECT id,given_name,surname,full_name,extra_json FROM persons WHERE instr(extra_json,'name_status')>0")}
    claims, conflicts, _ = birth_claims(con, ont)
    if not marked and not claims:
        return
    records, events = restricted_evidence(con)
    records.update(r[0] for r in con.execute("SELECT id FROM records WHERE private<>0"))
    living = {}
    for rid, pid in con.execute("""SELECT pr.record_id,pr.person_id FROM person_records pr
            JOIN person_computed pc ON pc.person_id=pr.person_id WHERE pc.is_living=1"""):
        living.setdefault(rid, set()).add(pid)
    # Resolve twins together. A record can establish both stillbirths, but never overrides
    # a living mark, a restriction, contradictory evidence or a third living participant.
    eligible = {}
    for pid in marked.keys() | claims.keys():
        row = con.execute("""SELECT p.extra_json,p.privacy,p.living_override,pc.is_living
            FROM persons p JOIN person_computed pc ON p.id=pc.person_id WHERE p.id=?""", (pid,)).fetchone()
        if not row or row[1] not in ("", "default"):
            continue
        hidden = event_marks(row[0])
        if hidden is None:
            continue
        restricted = bool(hidden.intersection(VITAL))
        eligible[pid] = (restricted, row[2], row[3])
        if pid not in conflicts and not restricted and row[2] is None:
            for outcome, eid, rid in claims.get(pid, ()):
                if outcome == "stillborn" and eid not in events and rid in living:
                    living[rid].discard(pid)

    def visible(rid):
        return rid not in records and not living.get(rid)

    units = ont.age_units()
    for pid, (restricted, override, is_living) in eligible.items():
        facts = {}
        if pid in marked:
            given, surname, full, raw = marked[pid]
            status = json.loads(raw).get("name_status")
            if status and not name_error(dict(given_name=given, surname=surname, full_name=full, name_status=status)):
                rid = status.get("record_id")
                facts["name_status"] = ("never_named" if rid and not restricted and visible(rid)
                                        and linked_record(con, pid, rid) else "unknown")
        if pid not in conflicts and not restricted:
            for outcome, eid, rid in claims.get(pid, ()):
                if visible(rid) and eid not in events:
                    facts["birth_outcome"] = outcome
                    break
        still = facts.get("birth_outcome") == "stillborn"
        if is_living and not (still and override is None):
            continue
        if facts and not restricted:
            kinds = {r[0] for r in con.execute("""SELECT e.kind FROM events e JOIN event_participants ep
                ON ep.event_id=e.id WHERE ep.person_id=? AND ep.role='principal' AND e.status='accepted'
                AND e.kind IN ('death','burial')""", (pid,))}
            if kinds == {"burial"}:
                facts["burial_only"] = True
        if facts and not restricted and not still and pid not in conflicts:
            ages = set()
            for eid, text in con.execute("""SELECT e.id,ep.age_text FROM events e
                    JOIN event_participants ep ON ep.event_id=e.id WHERE ep.person_id=? AND ep.role='principal'
                    AND e.status='accepted' AND e.kind='death' AND ep.age_text IS NOT NULL""", (pid,)):
                proofs = [r[0] for r in con.execute("""SELECT r.id FROM event_evidence ee
                          LEFT JOIN records r ON r.id=ee.record_id WHERE ee.event_id=?""", (eid,))]
                if eid not in events and any(r and visible(r) for r in proofs):
                    ages.add(_short_age(text, units))
            if len(ages) == 1 and None not in ages:
                facts["death_age"] = ages.pop()
        if facts:
            con.execute("""UPDATE person_computed SET reader_facts_json=?,
                        is_living=CASE WHEN ? THEN 0 ELSE is_living END WHERE person_id=?""",
                        (json.dumps(facts), still, pid))


_LABELS = {
    "cs": ("Jméno neznámé", "Křestní jméno neznámé", "Bez uděleného jména", "Mrtvě narozené dítě", "Živě narozené dítě"),
    "fr": ("Nom inconnu", "Prénom inconnu", "Aucun prénom donné", "Enfant mort-né", "Enfant né vivant"),
    "en": ("Name unknown", "Given name unknown", "Never named", "Stillborn", "Born alive"),
}


def reader_label(name, raw, locale):
    """Plain text for print and compact charts, after the reader's privacy checks."""
    facts = json.loads(raw or "{}")
    missing, partial, never, still, live = _LABELS.get((locale or "cs").lower().split("-")[0], _LABELS["en"])
    status = facts.get("name_status")
    description = never if status == "never_named" else partial if status == "unknown" else ""
    label = (name + (f" ({description})" if description else "")) if name else (
        never if status == "never_named" else missing)
    outcome = {"stillborn": still, "live_birth": live}.get(facts.get("birth_outcome"))
    return f"{label} · {outcome}" if outcome else label
