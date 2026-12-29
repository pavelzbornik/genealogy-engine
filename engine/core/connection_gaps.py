"""Compare cited parent observations with accepted links. Notes supply pointers only."""

import re
from collections import Counter, defaultdict
from datetime import date
from itertools import chain

from .connection_clauses import clauses
from .connection_leads import UNAVAILABLE

PARENTS = {"father", "mother"}
HOUSE = re.compile(r"\b(?:house|maison|casa|haus|č\.?\s*p\.?|dům)\s*(?:no\.?|n°|#)?\s*(\d+\w*)\b", re.IGNORECASE)
DEATH = re.compile(
    rf"(?:^|[.;\n]|{HOUSE.pattern}\s*,)\s*(?:died|death|décès|mort[oa]?|zemřel[ao]?|gestorben|†)\s*:?\s*"
    r"(?P<date>\d{4}(?:-\d\d-\d\d)?)\b",
    re.IGNORECASE,
)


def _notes(con, g, person):
    houses = defaultdict(set)
    observed = {event["address_id"] for event in g.events.values()}
    for aid, place, number in con.execute("SELECT id,place_id,house_number FROM addresses"):
        if aid in observed and place in g.places:
            houses[number].add((place, aid))
    for pid, text in con.execute("SELECT id,notes FROM persons WHERE notes!='' ORDER BY id"):
        if pid not in g.names or (person and person != pid) or (g.mask and pid in g.mask.quiet_persons):
            continue
        if not g.safe(text):
            continue
        rows, commands = [], []
        places = {g.events[e]["place_id"] for e in g.by_person[pid]}
        for number in sorted(set(HOUSE.findall(text))):
            matches = [a for p, a in houses[number] if p in places]
            if len(matches) == 1:
                rows.append({"type": "pointer", "field": "notes", "address_id": matches[0]})
                commands.append(["connections", "house", matches[0], "--json"])
        if not set(g.extras[pid].get("restricted_events") or []) & {"death", "burial", "succession"}:
            for value in sorted({m["date"] for m in DEATH.finditer(text)}):
                try:
                    date.fromisoformat(value if len(value) > 4 else value + "-01-01")
                except ValueError:
                    continue
                rows.append({"type": "pointer", "field": "notes", "death_date": value, "check": "death"})
                commands.append(["connections", "person", pid, "--json"])
        for rid in sorted(set(re.findall(r"[\w-]+(?:\.[\w-]+)*", text)) & g.records):
            rows.append({"type": "pointer", "field": "notes", "record_id": rid})
        if rows:
            yield {
                "kind": "pointer",
                "ids": [pid, "notes"],
                "observations": rows,
                "next_queries": commands,
                "note": "Use these note pointers to check the original records before proposing a link.",
            }


def _participants(g, events):
    for eid in sorted(events):
        if g.events[eid]["kind"] not in ("birth", "baptism"):
            continue
        children = [p for p, role in g.parts[eid] if role == "principal"]
        if len(children) != 1:
            continue
        child = children[0]
        for pid, role in sorted(g.parts[eid]):
            if role in PARENTS and pid != child:
                for rid in sorted(g.confidence[eid]):
                    yield g.observation(
                        eid, rid, type="participant", subject_id=child, role=role, candidates=[pid]
                    )


def _review(g, pid, role, candidates, rows):
    readings = {row.pop("_reading", None) for row in rows}
    flags = g.extras[pid].get("unnamed_parents")
    mark = flags.get(role) if isinstance(flags, dict) else None
    if isinstance(mark, dict) and mark and (not mark.get("record_id") or mark["record_id"] in g.records):
        return "unnamed_parent"
    roles = PARENTS if role == "parent" else {role}
    known = set().union(*(g.parents[pid, r] for r in roles))
    available = sum(not g.parents[pid, r] for r in roles)
    if not available:
        if candidates or "different_parent" in readings:
            return "different_parent"
        return "uncertain_reading"
    if any(
        sum(bool(match) and known.isdisjoint(match) for match in row.get("matches", [])) > available
        for row in rows
    ):
        return "different_parent"
    if (role in PARENTS and len(candidates) > 1) or any(
        len(match) > 1 for row in rows for match in row.get("matches", [])
    ):
        return "competing_candidates"
    return "missing_link"


def _ranked(g, groups):
    sizes = Counter(g.family.values())
    cited = defaultdict(set)
    for link in g.links.values():
        if link["kind"] == "parent_child" and link["role"] in PARENTS and link["citations"]:
            cited[link["to"]].add(link["from"])
    couples = {frozenset(pair) for pair in cited.values() if len(pair) == 2}
    results = []
    for (pid, role), rows in groups.items():
        candidates = sorted({p for r in rows for p in r["candidates"]})
        reason = _review(g, pid, role, candidates, rows)
        other = set().union(*(g.parents[pid, r] for r in PARENTS - {role}))
        reasons = [reason]
        if other:
            reasons.append("other_parent_linked")
            if any(frozenset([a, b]) in couples for a in candidates for b in other):
                reasons.append("other_children")
        reach = sum(sizes[f] for f in {g.family[p] for p in candidates} - {g.family[pid]})
        score = (reason != "missing_link", -len(reasons), -reach, pid, role)
        records = {r["record_id"] for r in rows}
        item = {
            "kind": "gap",
            "ids": [pid, role],
            "subject_id": pid,
            "role": role,
            "candidates": candidates,
            "reasons": reasons,
            "record_count": len(records),
            "observations": rows,
            "connected_people": reach,
            "note": "Check the parent role in the cited acts. Different records can repeat one source.",
        }
        results.append((score, item))
    return [item for _, item in sorted(results)]


def gaps(con, g, scope):
    person, record = scope.get("person"), scope.get("record")
    if person:
        g.require(person)
    if record and record not in g.records:
        raise ValueError(UNAVAILABLE)
    g.prepare_text(con)
    events = g.by_record[record] if record else g.by_person[person] if person else g.events
    groups = defaultdict(list)
    pointers = {}
    records = {record} if record else {r for e in events for r in g.confidence[e]} if person else g.records
    for row in chain(_participants(g, events), clauses(con, g, records, discovery=True)):
        pid, role = row["subject_id"], row["role"]
        if (person and pid != person) or (record and record != row["record_id"]):
            continue
        if not pid:
            rid = row["record_id"]
            pointers[rid] = {
                "kind": "pointer",
                "ids": [rid, "unassigned"],
                "observations": [row],
                "note": "Check the reading and the speaker in the original act.",
            }
            continue
        roles = PARENTS if role == "parent" else {role}
        known = set().union(*(g.parents[pid, r] for r in roles))
        candidates = [p for p in row["candidates"] if not any((pid, r, p) in g.rejected for r in roles)]
        if role == "parent":
            row["matches"] = [[p for p in match if p in candidates] for match in row["matches"]]
        unmatched = any(not match for match in row.get("matches", []))
        if row["candidates"] and set(candidates) <= known and (not unmatched or not candidates):
            continue
        if not candidates and not row.get("_reading") and len(row.get("matches", [])) < 2 and all(
            g.parents[pid, r] for r in roles
        ):
            continue
        row["candidates"] = candidates
        groups[pid, role].append(row)
    result = _ranked(g, groups)
    result.extend(pointers.values())
    if not record:
        result.extend(_notes(con, g, person))
    return result
