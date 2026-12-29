"""Compare a bounded set of explicit hypotheses without selecting a winner."""

import json
from collections import defaultdict

from .connection_clauses import clauses
from .db import _INTERNAL_LOG_KINDS
from .ontology import load_ontology
from .reasoner import life_bounds
from .restricted import fold_name


def _facts(con, g, people):
    facts = {p: defaultdict(set) for p in people}
    for eid, pid, role, job, main_job in con.execute(
        "SELECT e.id,p.person_id,p.role,p.occupation,e.occupation FROM event_participants p JOIN events e ON p.event_id=e.id"
    ):
        if pid not in facts or eid not in g.events:
            continue
        ev = g.events[eid]
        data = facts[pid]
        data["events"].add((eid, role))
        if ev["place_id"]:
            data["place"].add(ev["place_id"])
        resident = role in ("resident", "household_head") or (
            role == "principal" and ev["kind"] in ("census", "residence")
        )
        if resident and ev["address_id"] and ev["year"] and ev["precision"] in ("exact", "month", "year"):
            data["household"].add((ev["address_id"], ev["year"]))
        occupation = job or (main_job if role == "principal" else None)
        if g.safe(occupation):
            data["occupation"].add(fold_name(occupation))
    return facts


def _life(g, facts, a, b, role):
    # Simulate the single hypothesis using the same tolerances as the engine reasoner.
    parts = {p: [(g.events[e], r) for e, r in sorted(facts[p]["events"])] for p in (a, b)}
    if not all(any(e["year"] for e, _ in values) for values in parts.values()):
        return "unknowns"
    if role == "identity":
        parts[a].extend(parts.pop(b))
    bounds = life_bounds(
        list(parts),
        parts,
        {a: [b]} if role == "father" else {},
        {a: [b]} if role == "mother" else {},
        load_ontology(),
        spare_years=1,
    )
    if any(bounds.b_min[p] > bounds.b_max[p] or bounds.d_min[p] > bounds.d_max[p] for p in parts):
        return "conflicts"
    return "compatible"


def _history(con, g, people):
    attempts = defaultdict(dict)
    for pid, lid, kind, volume, raw, coverage in con.execute(
        "SELECT p.person_id,l.id,l.kind,v.portal,l.record_ids_json,l.coverage_json FROM search_log l "
        "JOIN search_log_persons p ON l.id=p.log_id LEFT JOIN volumes v ON l.volume_id=v.id "
        "WHERE p.how='id' ORDER BY l.id"
    ):
        if pid not in people or (g.mask and lid in g.mask.search_log) or kind in _INTERNAL_LOG_KINDS:
            continue
        if volume in ("family", "gedcom") or not set(json.loads(raw)) <= g.records or not g.safe(lid):
            continue
        for item in json.loads(coverage):
            if isinstance(item, dict):
                for purpose in item.get("purpose") or []:
                    if purpose in ("marriage", "birth", "burial", "death"):
                        attempts[pid, purpose][lid] = attempts[pid, purpose].get(lid, False) or bool(
                            item.get("gaps")
                        )
    return attempts


def _check(rows, a, b, role, conflicts, attempts):
    target = "marriage" if role != "identity" else "birth"
    local = [r for r in rows if r["type"] == "event" and r["role"] in ("principal", "bride", "groom", "spouse")]
    if "lifespan" in conflicts:
        for row in local:
            if row["kind"] in ("death", "burial"):
                return {"kind": row["kind"], "record_id": row["record_id"], "reason": "verify_lifespan"}
    for row in local:
        if row["participant_id"] == a and row["record_kind"] == target:
            return {"kind": target, "record_id": row["record_id"], "reason": "check_named_parents"}
    prior = sorted(set(attempts[a, target]) | set(attempts[b, target]))
    check = {
        "kind": target,
        "reason": "check_named_parents",
        "prior_attempts": prior,
        "has_gaps": any(attempts[a, target].values()) or any(attempts[b, target].values()),
        "coverage": "partial" if prior else "unknown",
    }
    for row in local:
        if row["participant_id"] != a or row["kind"] not in ("birth", "baptism") or not row["year"]:
            continue
        if row["place_id"]:
            check["place_id"] = row["place_id"]
        if row["precision"] in ("exact", "month", "year"):
            start, end = (12, 45) if target == "marriage" else (-2, 0)
            check.update(from_year=row["year"] + start, to_year=row["year"] + end)
            break
    return check


def _hypothesis(g, facts, attempts, a, b, role, mentions):
    left, right = facts[a], facts[b]
    verdict = {"support": [], "conflicts": [], "unknowns": [], "differences": [], "compatible": []}
    rows = []

    def match(field, x, y, disagree="differences"):
        result = "unknowns" if not x or not y else "support" if x & y else disagree
        verdict[result].append(field)

    if role == "identity":
        match("name", g.forms[a], g.forms[b])
        for parent in ("mother", "father"):
            match(parent, g.parents[a, parent], g.parents[b, parent], "conflicts")
        exclusions = [(g.extras[p].get("distinct_from"), q) for p, q in ((a, b), (b, a))]
        if any(value == q or (isinstance(value, list) and q in value) for value, q in exclusions):
            verdict["conflicts"].append("distinct_profiles")
    else:
        if (a, role, b) in g.rejected:
            verdict["conflicts"].append("rejected_relationship")
        match(role, g.parents[a, role], {b}, "conflicts")
        if mentions[b]:
            verdict["support"].append("name_in_clause")
            rows.extend(mentions[b])
        for eid in sorted(g.by_person[a]):
            if (
                g.events[eid]["kind"] in ("birth", "baptism")
                and (a, "principal") in g.parts[eid]
                and (b, role) in g.parts[eid]
            ):
                verdict["support"].append("participant")
                break
    for field in ("place", "household", "occupation"):
        match(field, left[field], right[field])
    verdict[_life(g, facts, a, b, role)].append("lifespan")
    for pid in (a, b):
        for eid, part in sorted(facts[pid]["events"]):
            for rid in sorted(g.confidence[eid]):
                rows.append(g.observation(eid, rid, type="event", participant_id=pid, role=part))
        for _, rid in g.adj[pid]:
            step = g.links[rid]
            if step["to"] == pid and step["kind"] == "parent_child":
                rows.append(step)
    rows.sort(key=lambda r: r["kind"] not in ("burial", "death") if "lifespan" in verdict["conflicts"] else False)
    check = _check(rows, a, b, role, verdict["conflicts"], attempts)
    return dict(
        kind="hypothesis",
        ids=[a, role, b],
        subject_id=a,
        candidate_id=b,
        role=role,
        observations=rows,
        next_check=check,
        **verdict,
        next_queries=[["connections", "gaps", "--person", a, "--json"]],
        note="Compare the original records. Compatible dates and shared context cannot identify someone alone.",
    )


def compare(con, g, scope):
    (a,) = scope["ids"]
    candidates, role = scope["candidate"], scope["role"]
    people = [a, *candidates]
    g.require(*people)
    g.prepare_text(con)
    facts = _facts(con, g, people)
    attempts = _history(con, g, people)
    mentions = defaultdict(list)
    if role != "identity":
        records = {r for e in g.by_person[a] for r in g.confidence[e]}
        for row in clauses(con, g, records):
            if row["subject_id"] == a:
                for pid in row["candidates"]:
                    mentions[pid].append(row)
    return [_hypothesis(g, facts, attempts, a, b, role, mentions) for b in candidates]
