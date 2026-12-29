"""Compare a bounded set of explicit hypotheses without selecting a winner."""

import json
from collections import defaultdict

from .connection_clauses import clauses
from .db import _INTERNAL_LOG_KINDS
from .ontology import load_ontology
from .reasoner import ABOUT_MARGIN, latest_year, life_bounds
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


def _life(g, facts, a, b, role, ont):
    parts = {p: [(g.events[e], r) for e, r in sorted(facts[p]["events"])] for p in (a, b)}
    if not all(any(e["year"] for e, _ in values) for values in parts.values()):
        return "unknowns"
    if role == "identity":
        parts[a].extend(parts.pop(b))
    # Keep the proposed relationship out of the evidence for its own age test.
    bounds = life_bounds(list(parts), parts, {}, {}, ont, spare_years=1)
    if any(bounds.b_min[p] > bounds.b_max[p] or bounds.d_min[p] > bounds.d_max[p] for p in parts):
        return "conflicts"
    if role != "identity":
        limits = ont.constraints["lifespan"]
        minimum = limits[f"{role}_age_min_hard"]
        # A birthday late in the year can leave the parent one year younger.
        maximum = limits[f"{role}_age_max_hard"] + 1
        posthumous = limits["father_posthumous_max_years"] if role == "father" else 0
        earliest = max(bounds.b_min[a], bounds.b_min[b] + minimum)
        latest = min(bounds.b_max[a], bounds.b_max[b] + maximum, bounds.d_max[b] + posthumous)
        if earliest > latest:
            return "conflicts"
        # A baptism only bounds birth from above. The inferred lifespan can
        # overlap the allowed ages without establishing a plausible age.
        if (
            bounds.b_min[a] - bounds.b_max[b] < minimum
            or bounds.b_max[a] - bounds.b_min[b] > maximum
            or bounds.b_max[a] > bounds.d_max[b] + posthumous
        ):
            return "unknowns"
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


def _check(rows, a, b, role, conflicts, attempts, ont):
    target = "marriage" if role != "identity" else "birth"
    local = [r for r in rows if r["type"] == "event" and r["role"] in ("principal", "bride", "groom", "spouse")]
    if "lifespan" in conflicts:
        for row in local:
            if row["role"] == "principal" and row["kind"] in ("death", "burial"):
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
    own = [r for r in local if r["participant_id"] == a and r["role"] == "principal" and r["year"]]
    if target == "marriage":
        minimum = min(ont.participant_roles[r]["min_age_hard"] for r in ("bride", "groom"))
        limits = (
            latest_year(r["year"], r["precision"], r["year_end"]) for r in own if r["kind"] in ("death", "burial")
        )
        last = min((y for y in limits if y is not None), default=None)
        if last is not None:
            check["to_year"] = last
    births = [r for r in own if r["kind"] in ("birth", "baptism")]
    births.sort(key=lambda r: r["kind"] != "birth")
    for row in births:
        if row["place_id"]:
            check["place_id"] = row["place_id"]
        year, precision = row["year"], row["precision"]
        precise = precision in ("exact", "month", "year")
        if target == "marriage":
            # A delayed baptism cannot establish the earliest possible marriage.
            if row["kind"] != "birth" or not (precise or precision in ("approx", "after", "range")):
                continue
            start = year + minimum - (ABOUT_MARGIN if precision == "approx" else 0)
            if last is not None and start > last:
                return {"kind": row["kind"], "record_id": row["record_id"], "reason": "check_named_parents"}
            if precise:
                check.update(from_year=start, to_year=min(year + 45, last) if last is not None else year + 45)
                break
        elif precise:
            check.update(from_year=year - 2, to_year=year)
            break
    return check


def _hypothesis(g, facts, attempts, a, b, role, mentions, ont):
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
    verdict[_life(g, facts, a, b, role, ont)].append("lifespan")
    for pid in (a, b):
        for eid, part in sorted(facts[pid]["events"]):
            for rid in sorted(g.confidence[eid]):
                rows.append(g.observation(eid, rid, type="event", participant_id=pid, role=part))
        for _, rid in g.adj[pid]:
            step = g.links[rid]
            if step["to"] == pid and step["kind"] == "parent_child":
                rows.append(step)
    if "lifespan" in verdict["conflicts"]:
        rows.sort(key=lambda r: (r["kind"] not in ("burial", "death"), r.get("participant_id") != b))
    check = _check(rows, a, b, role, verdict["conflicts"], attempts, ont)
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
    ont = load_ontology()
    return [_hypothesis(g, facts, attempts, a, b, role, mentions, ont) for b in candidates]
