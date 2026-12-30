"""Declarative ontology & temporal constraint reasoner for genealogy-engine.

Implements three deterministic reasoning layers over SQLite:
  1. Temporal interval propagation (CSP fixpoint over birth/death bounds with explanation chains).
  2. Role, sex, causality, and graph structure semantics (cycles, >2 bio parents, alive-at-event).
  3. Jurisdictional and geographic plausibility (parish/commune bounds, haversine jumps, CZ/FR historical regimes).
"""
from __future__ import annotations

import datetime
import json
import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Collection, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from .calendars import fold_ascii
from .consistency import PRIMARY_RECORD_SQL, person_conflicts
from .unnamed import linked_record
from .ontology import Ontology, given_name_sex_by_language, load_ontology

_US_DETAIL_RE = re.compile(
    r"(?i:\b(?:Iowa|Howard\s+Co|Chickasaw|Winneshiek|Minnesota|Illinois|"
    r"Nebraska|Wisconsin|Ohio|Michigan|North\s+Dakota|South\s+Dakota|"
    r"USA|U\.S\.A\.|United\s+States)\b)|\b(?:IA|MN)\b"
)
_EUROPEAN_COUNTRIES = frozenset({"CZ", "AT", "DE", "SK", "FR", "IT", "PL", "HU"})
_REGISTRY_ACTS = {
    kind: pair
    for pair in (("birth", "baptism"), ("marriage", "banns"), ("death", "burial"))
    for kind in pair
}

INF = 100000
# Years on either side that an "about" date may be off.
ABOUT_MARGIN = 10


@dataclass
class Finding:
    severity: str   # "hard" | "soft" | "info"
    rule_id: str
    entity_ids: List[str]
    message: str
    explanation_chain: List[str] = field(default_factory=list)
    exception_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "rule_id": self.rule_id,
            "entity_ids": sorted(self.entity_ids),
            "message": self.message,
            "explanation_chain": self.explanation_chain,
            "exception_id": self.exception_id,
        }


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _iso_date(iso: Optional[str]) -> Optional[datetime.date]:
    if not iso or len(iso) != 10:
        return None
    try:
        return datetime.date.fromisoformat(iso)
    except ValueError:
        return None


def _inferred_given_name_sex(given_name: str, languages: Sequence[str]) -> Optional[str]:
    """Require every part to have the same known sex. The first language listing a part decides."""
    by_language = given_name_sex_by_language()
    cleaned = re.sub(r"\([^()]*\)", " ", given_name or "").strip()
    inferred = None
    for part in re.split(r"[\s-]+", cleaned):
        if not part.isalpha():
            return None
        name = fold_ascii(part)
        sex = next((by_language[lang][name] for lang in languages if name in by_language.get(lang, {})), None)
        if not sex or (inferred and inferred != sex):
            return None
        inferred = sex
    return inferred


def _load_exceptions(con: sqlite3.Connection) -> Dict[Tuple[str, Tuple[str, ...]], str]:
    exc: Dict[Tuple[str, Tuple[str, ...]], str] = {}
    for row in con.execute("SELECT id, rule_id, entity_ids_json FROM exceptions"):
        eids = tuple(sorted(json.loads(row["entity_ids_json"] or "[]")))
        exc[(row["rule_id"], eids)] = row["id"]
    return exc


def latest_year(year: int, precision: Optional[str], year_end: Optional[int] = None) -> Optional[int]:
    """The latest year a date can mean, None when it has no such limit."""
    if precision == "after":
        return None
    if precision == "range":
        return max(year, year_end) if year_end else None
    return year + ABOUT_MARGIN if precision == "approx" else year


class LifeBounds(NamedTuple):
    """Bounds per person id, -INF or INF where nothing is known, each with the reason for it."""
    b_min: Dict[str, int]
    b_max: Dict[str, int]
    d_min: Dict[str, int]
    d_max: Dict[str, int]
    b_min_why: Dict[str, str]
    b_max_why: Dict[str, str]
    d_min_why: Dict[str, str]
    d_max_why: Dict[str, str]


def life_bounds(
    persons: Collection[str],
    parts_by_person: Dict[str, List[Tuple[Dict[str, Any], str]]],
    bio_fathers: Dict[str, List[str]],
    bio_mothers: Dict[str, List[str]],
    ont: Ontology,
    spare_years: int = 0,
) -> LifeBounds:
    """Earliest and latest possible birth and death years from accepted events and family links.

    `spare_years` loosens the latest years that follow from a maximum age. Whole years can be one short: a mother born
    in December 1871 is still 55 in January 1927.
    """
    lc = ont.constraints.get("lifespan", {})
    max_age_hard = int(lc.get("max_age_hard", 115))
    m_min_h, m_max_h = int(lc.get("mother_age_min_hard", 12)), int(lc.get("mother_age_max_hard", 55))
    f_min_h, f_max_h = int(lc.get("father_age_min_hard", 13)), int(lc.get("father_age_max_hard", 85))
    f_post_yr = int(lc.get("father_posthumous_max_years", 1))
    b_min: Dict[str, int] = {pid: -INF for pid in persons}
    b_max: Dict[str, int] = {pid: INF for pid in persons}
    d_min: Dict[str, int] = {pid: -INF for pid in persons}
    d_max: Dict[str, int] = {pid: INF for pid in persons}
    b_min_why: Dict[str, str] = {}
    b_max_why: Dict[str, str] = {}
    d_min_why: Dict[str, str] = {}
    d_max_why: Dict[str, str] = {}

    def tighten_min(arr: Dict[str, int], why_map: Dict[str, str], pid: str, val: int, why: str) -> bool:
        if val > arr[pid]:
            arr[pid] = val
            why_map[pid] = why
            return True
        return False

    def tighten_max(arr: Dict[str, int], why_map: Dict[str, str], pid: str, val: int, why: str) -> bool:
        if val < arr[pid]:
            arr[pid] = val
            why_map[pid] = why
            return True
        return False

    # Seed from accepted events
    for pid, ev_list in parts_by_person.items():
        for ev, role in ev_list:
            y = ev["year"]
            if y is None:
                continue
            prec = ev["precision"]
            k = ev["kind"]
            if role == "principal" and k == "birth":
                if prec in ("exact", "month", "year"):
                    tighten_min(b_min, b_min_why, pid, y, f"birth={y} ({ev['id']})")
                    tighten_max(b_max, b_max_why, pid, y, f"birth={y} ({ev['id']})")
                elif prec == "before":
                    tighten_max(b_max, b_max_why, pid, y, f"birth before {y} ({ev['id']})")
                elif prec == "after":
                    tighten_min(b_min, b_min_why, pid, y, f"birth after {y} ({ev['id']})")
                elif prec == "range" and ev.get("year_end"):
                    tighten_min(b_min, b_min_why, pid, y, f"birth>={y} ({ev['id']})")
                    tighten_max(b_max, b_max_why, pid, int(ev["year_end"]), f"birth<={ev['year_end']} ({ev['id']})")
                elif prec == "approx":
                    tighten_min(b_min, b_min_why, pid, y - ABOUT_MARGIN, f"birth~{y} ({ev['id']})")
                    tighten_max(b_max, b_max_why, pid, y + ABOUT_MARGIN, f"birth~{y} ({ev['id']})")
            elif role == "principal" and k == "baptism" and prec in ("exact", "month", "year"):
                tighten_max(b_max, b_max_why, pid, y, f"baptism={y} ({ev['id']})")
                tighten_min(d_min, d_min_why, pid, y, f"alive at baptism={y} ({ev['id']})")
            elif role == "principal" and k == "baptism" and prec in ("before", "range"):
                y_hi = latest_year(y, prec, ev.get("year_end"))
                if y_hi is not None:
                    tighten_max(b_max, b_max_why, pid, y_hi, f"baptism<={y_hi} ({ev['id']})")
            elif role == "principal" and k == "death":
                if prec in ("exact", "month", "year"):
                    tighten_min(d_min, d_min_why, pid, y, f"death={y} ({ev['id']})")
                    tighten_max(d_max, d_max_why, pid, y, f"death={y} ({ev['id']})")
                elif prec == "before":
                    tighten_max(d_max, d_max_why, pid, y, f"death before {y} ({ev['id']})")
                elif prec == "after":
                    tighten_min(d_min, d_min_why, pid, y, f"death after {y} ({ev['id']})")
                elif prec == "range" and ev.get("year_end"):
                    tighten_min(d_min, d_min_why, pid, y, f"death>={y} ({ev['id']})")
                    tighten_max(d_max, d_max_why, pid, int(ev["year_end"]), f"death<={ev['year_end']} ({ev['id']})")
                elif prec == "approx":
                    tighten_min(d_min, d_min_why, pid, y - ABOUT_MARGIN, f"death~{y} ({ev['id']})")
                    tighten_max(d_max, d_max_why, pid, y + ABOUT_MARGIN, f"death~{y} ({ev['id']})")
            elif role == "principal" and (k == "burial" or ont.event_kinds.get(k, {}).get("sets_life_bound") == "post_death") and prec in ("exact", "month", "year"):
                tighten_max(d_max, d_max_why, pid, y, f"{k}={y} ({ev['id']})")
            elif role == "principal" and (k == "burial" or ont.event_kinds.get(k, {}).get("sets_life_bound") == "post_death") and prec in ("before", "range", "approx"):
                y_hi = latest_year(y, prec, ev.get("year_end"))
                if y_hi is not None:
                    tighten_max(d_max, d_max_why, pid, y_hi, f"{k}<={y_hi} ({ev['id']})")
            elif prec in ("exact", "month", "year"):
                r_spec = ont.participant_roles.get(role, {})
                if r_spec.get("must_be_alive"):
                    min_h = int(r_spec.get("min_age_hard", 0))
                    tighten_max(b_max, b_max_why, pid, y - min_h, f"{role} in {k} ({y})")
                    tighten_min(d_min, d_min_why, pid, y, f"alive as {role} in {k} ({y})")

    # Propagate inequalities to fixpoint (bounded iterations so cycles can't loop forever)
    for _ in range(20):
        changed = False
        for pid in persons:
            if b_min[pid] > -INF:
                changed |= tighten_min(d_min, d_min_why, pid, b_min[pid], f"death >= {b_min_why.get(pid, 'birth')}")
            if d_max[pid] < INF:
                changed |= tighten_max(b_max, b_max_why, pid, d_max[pid], f"birth <= {d_max_why.get(pid, 'death')}")
            if b_max[pid] < INF:
                changed |= tighten_max(d_max, d_max_why, pid, b_max[pid] + max_age_hard + spare_years,
                                       f"max_age({max_age_hard}) + {b_max_why.get(pid, 'birth')}")
            if d_min[pid] > -INF:
                changed |= tighten_min(b_min, b_min_why, pid, d_min[pid] - max_age_hard,
                                       f"{d_min_why.get(pid, 'death')} - max_age({max_age_hard})")

        for child_id, moms in bio_mothers.items():
            for m in moms:
                if b_min[m] > -INF:
                    changed |= tighten_min(b_min, b_min_why, child_id, b_min[m] + m_min_h,
                                           f"mother {m} birth>={b_min[m]} + {m_min_h}")
                if b_max[m] < INF:
                    changed |= tighten_max(b_max, b_max_why, child_id, b_max[m] + m_max_h + spare_years,
                                           f"mother {m} birth<={b_max[m]} + {m_max_h}")
                if d_max[m] < INF:
                    changed |= tighten_max(b_max, b_max_why, child_id, d_max[m],
                                           f"mother {m} death<={d_max[m]}")
                if b_max[child_id] < INF:
                    changed |= tighten_max(b_max, b_max_why, m, b_max[child_id] - m_min_h,
                                           f"child {child_id} birth<={b_max[child_id]} - {m_min_h}")
                if b_min[child_id] > -INF:
                    changed |= tighten_min(b_min, b_min_why, m, b_min[child_id] - m_max_h,
                                           f"child {child_id} birth>={b_min[child_id]} - {m_max_h}")
                    changed |= tighten_min(d_min, d_min_why, m, b_min[child_id],
                                           f"alive at child {child_id} birth>={b_min[child_id]}")

        for child_id, dads in bio_fathers.items():
            for f in dads:
                if b_min[f] > -INF:
                    changed |= tighten_min(b_min, b_min_why, child_id, b_min[f] + f_min_h,
                                           f"father {f} birth>={b_min[f]} + {f_min_h}")
                if b_max[f] < INF:
                    changed |= tighten_max(b_max, b_max_why, child_id, b_max[f] + f_max_h + spare_years,
                                           f"father {f} birth<={b_max[f]} + {f_max_h}")
                if d_max[f] < INF:
                    changed |= tighten_max(b_max, b_max_why, child_id, d_max[f] + f_post_yr,
                                           f"father {f} death<={d_max[f]} + {f_post_yr}")
                if b_max[child_id] < INF:
                    changed |= tighten_max(b_max, b_max_why, f, b_max[child_id] - f_min_h,
                                           f"child {child_id} birth<={b_max[child_id]} - {f_min_h}")
                if b_min[child_id] > -INF:
                    changed |= tighten_min(b_min, b_min_why, f, b_min[child_id] - f_max_h,
                                           f"child {child_id} birth>={b_min[child_id]} - {f_max_h}")
                    changed |= tighten_min(d_min, d_min_why, f, b_min[child_id] - f_post_yr,
                                           f"father alive by child {child_id} birth>={b_min[child_id]} - {f_post_yr}")
        if not changed:
            break
    return LifeBounds(b_min, b_max, d_min, d_max, b_min_why, b_max_why, d_min_why, d_max_why)


def run_reasoner(
    con: sqlite3.Connection,
    ont: Optional[Ontology] = None,
    write_results: bool = True,
    only_main_component: bool = False,
) -> Dict[str, Any]:
    """Run all three reasoning layers against `con`.

    When `write_results` is True, persists inferred search windows into `person_computed`
    and findings into `reasoner_findings`.
    """
    if not write_results or con.in_transaction:
        # Sync owns its transaction through the final manifest check.
        return _run_reasoner(con, ont, write_results, only_main_component)

    from .db import _advance_generation
    with con:
        # Reserve the writer before reading. Otherwise a sync can change
        # both the evidence and its privacy before we store the findings.
        con.execute("BEGIN IMMEDIATE")
        result = _run_reasoner(con, ont, write_results, only_main_component)
        _advance_generation(con, synced=False)
        return result


def _run_reasoner(
    con: sqlite3.Connection,
    ont: Optional[Ontology],
    write_results: bool,
    only_main_component: bool,
) -> Dict[str, Any]:
    proj_row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row else {}
    if ont is None:
        ont = load_ontology(proj.get("adapters") or ("cz", "fr"))

    lc = ont.constraints.get("lifespan", {})
    gc = ont.constraints.get("geography", {})
    max_age_hard = int(lc.get("max_age_hard", 115))
    max_age_soft = int(lc.get("max_age_soft", 100))
    m_min_h, m_min_s = int(lc.get("mother_age_min_hard", 12)), int(lc.get("mother_age_min_soft", 14))
    m_max_h, m_max_s = int(lc.get("mother_age_max_hard", 55)), int(lc.get("mother_age_max_soft", 50))
    f_min_h, f_min_s = int(lc.get("father_age_min_hard", 13)), int(lc.get("father_age_min_soft", 15))
    f_max_h, f_max_s = int(lc.get("father_age_max_hard", 85)), int(lc.get("father_age_max_soft", 75))
    f_post_yr = int(lc.get("father_posthumous_max_years", 1))
    f_post_days = int(lc.get("father_posthumous_max_days", 294))
    jump_mo_km = float(gc.get("max_same_month_jump_km_soft", 80))
    jump_yr_km = float(gc.get("max_same_year_jump_km_soft", 250))

    exceptions = _load_exceptions(con)
    findings: List[Finding] = []

    def add_finding(rule_id: str, entity_ids: List[str], message: str, chain: Optional[List[str]] = None) -> None:
        sev = ont.rule_severity(rule_id)
        key = (rule_id, tuple(sorted(set(entity_ids))))
        exc_id = exceptions.get(key) if sev in ("soft", "info") else None
        findings.append(Finding(sev, rule_id, sorted(set(entity_ids)), message, chain or [], exc_id))

    # Load persons & scope
    persons: Dict[str, Dict[str, Any]] = {}
    scope_ids: Set[str] = set()
    for row in con.execute("""
        SELECT p.id, p.given_name, p.surname, p.full_name, p.sex,
               COALESCE(pc.in_main_component, 0) AS in_main,
               COALESCE(pc.is_living, 0) AS is_living,
               pc.birth_year, pc.birth_date, pc.death_year, pc.death_date
        FROM persons p
        LEFT JOIN person_computed pc ON pc.person_id = p.id
    """):
        d = dict(row)
        persons[d["id"]] = d
        if not only_main_component or d["in_main"]:
            scope_ids.add(d["id"])

    # A correction must not leave the sole source for a naming claim attached to someone else.
    for pid, raw in con.execute("SELECT id, extra_json FROM persons WHERE extra_json LIKE '%name_status%'"):
        if pid not in scope_ids:
            continue
        status = json.loads(raw).get("name_status")
        if isinstance(status, dict) and status.get("kind") == "never_named":
            rid = status.get("record_id")
            if not isinstance(rid, str) or not linked_record(con, pid, rid):
                add_finding("unlinked_name_status", [pid], f"Correct name_status of {pid} before detaching its record")

    # Load accepted relationships
    bio_fathers: Dict[str, List[str]] = defaultdict(list)
    bio_mothers: Dict[str, List[str]] = defaultdict(list)
    all_parents: Dict[str, List[str]] = defaultdict(list)

    for row in con.execute(
        "SELECT id, kind, from_person_id, to_person_id, role FROM relationships WHERE status='accepted'"
    ):
        a, b, kind, role = row["from_person_id"], row["to_person_id"], row["kind"], row["role"]
        if a not in persons or b not in persons:
            continue
        if kind == "parent_child":
            all_parents[b].append(a)
            if role == "father":
                bio_fathers[b].append(a)
                if persons[a]["sex"] == "F":
                    add_finding("role_sex_mismatch", [a, b],
                                f"{persons[a]['full_name']} ({a}) has sex=F but role=father of {persons[b]['full_name']} ({b})")
            elif role == "mother":
                bio_mothers[b].append(a)
                if persons[a]["sex"] == "M":
                    add_finding("role_sex_mismatch", [a, b],
                                f"{persons[a]['full_name']} ({a}) has sex=M but role=mother of {persons[b]['full_name']} ({b})")

    # ---- Layer 2A: Graph cycles & biological parent cardinality ----
    color: Dict[str, int] = {}
    for start in sorted(all_parents.keys()):
        if start in color:
            continue
        stack = [(start, iter(all_parents.get(start, [])))]
        path: List[str] = [start]
        color[start] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                color[node] = 2
                stack.pop()
                path.pop()
            elif color.get(nxt) == 1:
                cyc = path[path.index(nxt):] + [nxt]
                add_finding("cycle_ancestor", cyc, f"Ancestor cycle detected: {' -> '.join(cyc)}", cyc)
            elif nxt not in color:
                color[nxt] = 1
                path.append(nxt)
                stack.append((nxt, iter(all_parents.get(nxt, []))))

    for child_id in sorted(scope_ids):
        if len(bio_fathers.get(child_id, [])) > 1:
            add_finding(
                "too_many_biological_parents",
                [child_id] + bio_fathers[child_id],
                f"{persons[child_id]['full_name']} ({child_id}) has {len(bio_fathers[child_id])} biological fathers",
            )
        if len(bio_mothers.get(child_id, [])) > 1:
            add_finding(
                "too_many_biological_parents",
                [child_id] + bio_mothers[child_id],
                f"{persons[child_id]['full_name']} ({child_id}) has {len(bio_mothers[child_id])} biological mothers",
            )

    # The project's own language first, then the register languages of its adapters.
    name_languages = list(dict.fromkeys([str(proj.get("locale") or "").lower()[:2]] + ont.languages()))
    checked_parents: Set[str] = set()
    for child_id in sorted(scope_ids):
        for parent_id in bio_fathers.get(child_id, []) + bio_mothers.get(child_id, []):
            if parent_id in checked_parents or parent_id not in scope_ids:
                continue
            checked_parents.add(parent_id)
            p = persons[parent_id]
            if p["sex"] not in ("M", "F"):
                continue
            given = p["given_name"] or p["full_name"].removesuffix(" " + p["surname"])
            inferred = _inferred_given_name_sex(given, name_languages)
            if inferred and inferred != p["sex"]:
                add_finding(
                    "parent_name_sex_mismatch",
                    [parent_id],
                    f"{p['full_name']} ({parent_id}) has sex={p['sex']} as a biological parent, "
                    f"but given name looks like {inferred} (possible swapped father/mother)",
                )

    # Load organizations (when table exists)
    orgs_by_id: Dict[str, Dict[str, Any]] = {}
    try:
        for row in con.execute("SELECT id, name, kind, from_year, to_year, summary, former_names_json FROM organizations"):
            d = dict(row)
            try:
                d["former_names"] = json.loads(d.get("former_names_json") or "[]")
            except (TypeError, ValueError):
                d["former_names"] = []
            orgs_by_id[d["id"]] = d
    except sqlite3.OperationalError:
        pass

    # Load accepted events & participants
    events_by_id: Dict[str, Dict[str, Any]] = {}
    try:
        ev_rows = con.execute("""
            SELECT e.id, e.kind, e.status, e.date_iso, e.year, e.year_end, e.month, e.precision,
                   e.orig_calendar, e.orig_date, e.place_id, e.address_id,
                   e.organization_id, e.organization_role, e.detail
            FROM events e
            WHERE e.status = 'accepted'
        """).fetchall()
    except sqlite3.OperationalError:
        ev_rows = con.execute("""
            SELECT e.id, e.kind, e.status, e.date_iso, e.year, e.year_end, e.month, e.precision,
                   e.orig_calendar, e.orig_date, e.place_id, e.address_id,
                   NULL AS organization_id, NULL AS organization_role, e.detail
            FROM events e
            WHERE e.status = 'accepted'
        """).fetchall()
    for row in ev_rows:
        events_by_id[row["id"]] = dict(row)

    ev_parts: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    parts_by_person: Dict[str, List[Tuple[Dict[str, Any], str]]] = defaultdict(list)
    for row in con.execute("SELECT event_id, person_id, role FROM event_participants"):
        eid, pid, role = row["event_id"], row["person_id"], row["role"]
        if eid in events_by_id and pid in persons:
            ev_parts[eid].append({"person_id": pid, "role": role})
            parts_by_person[pid].append((events_by_id[eid], role))

    # The exact checks below compare plain years, so a year that only comes from a vague date
    # ("asi 1694", "před 1740") would raise false hard findings. Vague dates still bound Layer 1.
    firm = ("exact", "month", "year")
    death_limits: Dict[str, Tuple[Optional[datetime.date], str]] = {}
    for pid, p in persons.items():
        principal_events = [e for e, role in parts_by_person.get(pid, []) if role == "principal"]
        for side, kinds in (("birth", ("birth", "baptism")), ("death", ("death", "burial"))):
            if p[side + "_year"] is None:
                continue
            if not any(
                e["kind"] in kinds and e["precision"] in firm and e["year"] == p[side + "_year"]
                for e in principal_events
            ):
                p[side + "_year"] = None
            if not any(e["kind"] == side and e["precision"] == "exact" and e["date_iso"] == p[side + "_date"]
                       for e in principal_events):
                p[side + "_date"] = None
        # A burial bounds death from above. Conflicting burial dates leave that bound uncertain.
        burials = {e["date_iso"] for e in principal_events if e["kind"] == "burial" and e["precision"] == "exact"}
        death_limits[pid] = (_iso_date(p["death_date"]), "death")
        if not p["death_date"] and len(burials) == 1:
            death_limits[pid] = (_iso_date(next(iter(burials))), "burial")

    # ---- Layer 2B: Role sex consistency, event ordering, participant age/alive ----
    for eid, ev in events_by_id.items():
        for part in ev_parts.get(eid, []):
            pid, role = part["person_id"], part["role"]
            if pid not in scope_ids:
                continue
            r_spec = ont.participant_roles.get(role, {})
            exp_sex = r_spec.get("expected_sex")
            if exp_sex and persons[pid]["sex"] in ("M", "F") and persons[pid]["sex"] != exp_sex:
                add_finding(
                    "role_sex_mismatch",
                    [pid, eid],
                    f"{persons[pid]['full_name']} ({pid}) has sex={persons[pid]['sex']} in event {eid} ({ev['kind']}) as {role}",
                )

    # Exact vital checks per person
    for pid in sorted(scope_ids):
        p = persons[pid]
        ev_list = parts_by_person.get(pid, [])
        births = [e for e, r in ev_list if r == "principal" and e["kind"] == "birth"]
        baptisms = [e for e, r in ev_list if r == "principal" and e["kind"] == "baptism"]
        deaths = [e for e, r in ev_list if r == "principal" and e["kind"] == "death"]
        burials = [e for e, r in ev_list if r == "principal" and e["kind"] == "burial"]

        b_yr, d_yr = p["birth_year"], p["death_year"]
        b_dt = _iso_date(p["birth_date"])
        d_dt, death_event = death_limits[pid]

        if b_dt and d_dt and d_dt < b_dt:
            add_finding("death_before_birth", [pid],
                        f"{p['full_name']} ({pid}): {death_event} {d_dt} precedes birth {b_dt}")
        elif b_yr is not None and d_yr is not None and d_yr < b_yr:
            add_finding("death_before_birth", [pid],
                        f"{p['full_name']} ({pid}): death year {d_yr} precedes birth year {b_yr}")

        if b_yr is not None and d_yr is not None:
            age = d_yr - b_yr
            if b_dt and d_dt and death_event == "death" and (d_dt.month, d_dt.day) < (b_dt.month, b_dt.day):
                age -= 1
            if age > max_age_hard:
                add_finding("max_age_hard", [pid], f"{p['full_name']} ({pid}): age {age} exceeds {max_age_hard}")
            elif age > max_age_soft:
                add_finding("max_age_soft", [pid], f"{p['full_name']} ({pid}): age {age} exceeds {max_age_soft}")

        for b in births:
            bd = _iso_date(b["date_iso"])
            for bp in baptisms:
                bpd = _iso_date(bp["date_iso"])
                if bd and bpd and bpd < bd:
                    add_finding("baptism_before_birth", [pid, b["id"], bp["id"]],
                                f"{p['full_name']} ({pid}): baptism {bpd} precedes birth {bd}")
        for d in deaths:
            dd = _iso_date(d["date_iso"])
            for bu in burials:
                bud = _iso_date(bu["date_iso"])
                if dd and bud and bud < dd:
                    add_finding("burial_before_death", [pid, d["id"], bu["id"]],
                                f"{p['full_name']} ({pid}): burial {bud} precedes death {dd}")

        # Participant alive & age at non-vital/marriage events
        from .organizations import is_modern_official_role

        for ev, role in ev_list:
            ev_spec = ont.event_kinds.get(ev["kind"], {})
            if (ev["kind"] in ("birth", "baptism", "death", "burial") or ev_spec.get("sets_life_bound") == "post_death") and role == "principal":
                continue
            org_id = ev.get("organization_id")
            org = orgs_by_id.get(org_id) if org_id else None
            ey = ev["year"]
            valid_precs = ("exact", "month", "year", "range") if org is not None else ("exact", "month", "year")
            if ey is None or ev["precision"] not in valid_precs:
                continue
            e_dt = _iso_date(ev["date_iso"])
            e_mo = ev.get("month")
            ev_end = ev.get("year_end")
            range_upper = ev_end if (ev["precision"] == "range" and ev_end is not None) else ey
            r_spec = ont.participant_roles.get(role, {})
            if r_spec.get("must_be_alive"):
                same_year_before_birth = (
                    org is not None
                    and b_dt is not None
                    and e_dt is None
                    and ey == b_dt.year
                    and e_mo is not None
                    and e_mo < b_dt.month
                )
                if org is not None and b_dt and e_dt and e_dt <= b_dt:
                    add_finding("participant_not_alive", [pid, ev["id"]],
                                f"{p['full_name']} ({pid}) as {role} in {ev['kind']} ({e_dt}) on or before birth ({b_dt})")
                elif same_year_before_birth:
                    add_finding("participant_not_alive", [pid, ev["id"]],
                                f"{p['full_name']} ({pid}) as {role} in {ev['kind']} ({ey}-{e_mo:02d}) before birth ({b_dt})")
                elif b_yr is not None and range_upper < b_yr:
                    add_finding("participant_not_alive", [pid, ev["id"]],
                                f"{p['full_name']} ({pid}) as {role} in {ev['kind']} ({ey}) before birth ({b_yr})")
                if d_yr is not None and ey > d_yr:
                    add_finding("participant_not_alive", [pid, ev["id"]],
                                f"{p['full_name']} ({pid}) as {role} in {ev['kind']} ({ey}) after death ({d_yr})")
                if b_yr is not None and ey >= b_yr and not same_year_before_birth:
                    age_at = ey - b_yr
                    min_h = r_spec.get("min_age_hard")
                    min_s = r_spec.get("min_age_soft")
                    if min_h is not None and age_at < min_h:
                        add_finding("participant_not_alive", [pid, ev["id"]],
                                    f"{p['full_name']} ({pid}) age {age_at} as {role} in {ev['kind']} ({ey}) < {min_h}")
                    elif min_s is not None and age_at < min_s:
                        rule = "marriage_age_soft" if role in ("groom", "bride") else "participant_min_age_soft"
                        add_finding(rule, [pid, ev["id"]],
                                    f"{p['full_name']} ({pid}) age {age_at} as {role} in {ev['kind']} ({ey}) < {min_s}")
                    if org is not None and is_modern_official_role(org.get("kind", ""), ev.get("organization_role")):
                        exact_age = age_at
                        if b_dt and e_dt:
                            exact_age = e_dt.year - b_dt.year - ((e_dt.month, e_dt.day) < (b_dt.month, b_dt.day))
                        if exact_age < 18 and not (b_dt and e_dt and e_dt <= b_dt):
                            add_finding(
                                "organization_modern_role_underage",
                                [pid, ev["id"], org_id],
                                f"{p['full_name']} ({pid}) age {exact_age} at modern official role in {org['name']} ({ey}) < 18",
                            )
            if org is not None:
                o_from, o_to = org.get("from_year"), org.get("to_year")
                if (o_from is not None and ey < o_from) or (o_to is not None and (ey > o_to or (ev_end is not None and ev_end > o_to))):
                    ev_span = f"{ey}–{ev_end}" if ev_end is not None and ev_end != ey else str(ey)
                    add_finding(
                        "organization_event_outside_years",
                        [pid, ev["id"], org_id],
                        f"Event {ev['id']} ({ev_span}) falls outside active years ({o_from or '?'}–{o_to or '?'}) of {org['name']} ({org_id})",
                    )

    # Direct parent-child chronological checks
    for child_id in sorted(scope_ids):
        ch = persons[child_id]
        cy, cdt = ch["birth_year"], _iso_date(ch["birth_date"])
        if cy is None:
            continue
        for mom_id in bio_mothers.get(child_id, []):
            m = persons[mom_id]
            my, mdy = m["birth_year"], m["death_year"]
            mddt, death_event = death_limits[mom_id]
            if my is not None:
                age = cy - my
                if age < m_min_h or age > m_max_h:
                    add_finding("parent_age_hard", [mom_id, child_id],
                                f"Mother {m['full_name']} ({mom_id}) age {age} at birth of {ch['full_name']} ({child_id})")
                elif age < m_min_s or age > m_max_s:
                    add_finding("parent_age_soft", [mom_id, child_id],
                                f"Mother {m['full_name']} ({mom_id}) age {age} at birth of {ch['full_name']} ({child_id})")
            if cdt and mddt and cdt > mddt:
                add_finding("child_after_mother_death", [mom_id, child_id],
                            f"{ch['full_name']} ({child_id}) born {cdt} after mother's {death_event} {mddt}")
            elif mdy is not None and cy > mdy:
                add_finding("child_after_mother_death", [mom_id, child_id],
                            f"{ch['full_name']} ({child_id}) born {cy} after mother's death {mdy}")

        for dad_id in bio_fathers.get(child_id, []):
            f = persons[dad_id]
            fy, fdy = f["birth_year"], f["death_year"]
            fddt, death_event = death_limits[dad_id]
            if fy is not None:
                age = cy - fy
                if age < f_min_h or age > f_max_h:
                    add_finding("parent_age_hard", [dad_id, child_id],
                                f"Father {f['full_name']} ({dad_id}) age {age} at birth of {ch['full_name']} ({child_id})")
                elif age < f_min_s or age > f_max_s:
                    add_finding("parent_age_soft", [dad_id, child_id],
                                f"Father {f['full_name']} ({dad_id}) age {age} at birth of {ch['full_name']} ({child_id})")
            if cdt and fddt and (cdt - fddt).days > f_post_days:
                add_finding("child_after_father_death", [dad_id, child_id],
                            f"{ch['full_name']} ({child_id}) born {cdt} > {f_post_days}d after father's {death_event} {fddt}")
            elif fdy is not None and cy > fdy + f_post_yr:
                add_finding("child_after_father_death", [dad_id, child_id],
                            f"{ch['full_name']} ({child_id}) born {cy} > {f_post_yr}y after father's death {fdy}")

    # ---- Layer 1: Temporal Interval Propagation (CSP fixpoint) ----
    b_min, b_max, d_min, d_max, b_min_why, b_max_why, d_min_why, d_max_why = life_bounds(
        persons, parts_by_person, bio_fathers, bio_mothers, ont)

    inferred_windows: Dict[str, Tuple[Optional[int], Optional[int], Optional[int], Optional[int]]] = {}
    for pid in sorted(scope_ids):
        p = persons[pid]
        if b_min[pid] > b_max[pid]:
            add_finding(
                "lifespan_interval_unsat",
                [pid],
                f"{p['full_name']} ({pid}): impossible birth interval [{b_min[pid]}..{b_max[pid]}]",
                [f"min={b_min[pid]}: {b_min_why.get(pid, '')}", f"max={b_max[pid]}: {b_max_why.get(pid, '')}"],
            )
        elif d_min[pid] > d_max[pid]:
            add_finding(
                "lifespan_interval_unsat",
                [pid],
                f"{p['full_name']} ({pid}): impossible death interval [{d_min[pid]}..{d_max[pid]}]",
                [f"min={d_min[pid]}: {d_min_why.get(pid, '')}", f"max={d_max[pid]}: {d_max_why.get(pid, '')}"],
            )
        eb_min = b_min[pid] if (b_min[pid] > -INF and b_min[pid] <= b_max[pid]) else None
        eb_max = b_max[pid] if (b_max[pid] < INF and b_min[pid] <= b_max[pid]) else None
        ed_min = d_min[pid] if (d_min[pid] > -INF and d_min[pid] <= d_max[pid]) else None
        ed_max = d_max[pid] if (d_max[pid] < INF and d_min[pid] <= d_max[pid]) else None
        inferred_windows[pid] = (eb_min, eb_max, ed_min, ed_max)

    # ---- Layer 3: Jurisdictional, Geographic & Historical Regime Plausibility ----
    places: Dict[str, Dict[str, Any]] = {}
    for row in con.execute("SELECT id, name, country, lat, lon FROM places"):
        places[row["id"]] = dict(row)

    jurisdictions: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in con.execute("SELECT place_id, kind, name, from_year, to_year, volume_ids_json FROM place_jurisdictions"):
        d = dict(row)
        d["volume_ids"] = set(json.loads(d["volume_ids_json"] or "[]"))
        jurisdictions[d["place_id"]].append(d)

    # Family testimony isn't kept by a parish or registry, so it has no jurisdiction to match.
    # Fiscal, cadastral, military, and census volumes are likewise not parish/civil-registry series.
    non_registry_kinds = frozenset({
        "cadastre", "succession", "fiscal", "military", "census",
        "database", "external_tree", "family_document", "family_tree", "interview", "gravestone",
    })
    rec_volume: Dict[str, Tuple[str, str, str, str]] = {}
    for row in con.execute("""
        SELECT r.id, r.volume_id, COALESCE(r.kind, '') AS rec_kind,
               COALESCE(v.title, '') AS vol_title, COALESCE(v.extra_json, '{}') AS vol_extra
        FROM records r LEFT JOIN volumes v ON v.id = r.volume_id
        WHERE COALESCE(v.portal, '') <> 'family'
    """):
        try:
            v_kind = str(json.loads(row["vol_extra"] or "{}").get("kind") or "").lower()
        except Exception:
            v_kind = ""
        rec_volume[row["id"]] = (row["volume_id"], row["vol_title"], v_kind, str(row["rec_kind"]).lower())

    ev_recs: Dict[str, List[str]] = defaultdict(list)
    parents_by_record: Dict[str, Set[str]] = defaultdict(set)
    for row in con.execute("SELECT event_id, record_id FROM event_evidence WHERE record_id IS NOT NULL"):
        eid, rid = row["event_id"], row["record_id"]
        ev_recs[eid].append(rid)
        if events_by_id.get(eid, {}).get("kind") in ("birth", "baptism"):
            parents_by_record[rid].update(p["person_id"] for p in ev_parts[eid] if p["role"] in ("father", "mother"))

    def indirect_birth(eid, rid):
        # A child's register can give the parent's age without documenting the parent's own birth there.
        return (events_by_id[eid]["kind"] in ("birth", "baptism")
                and any(p["role"] == "principal" and p["person_id"] in parents_by_record.get(rid, ())
                        for p in ev_parts[eid]))

    # A family date can stand alone. A register may give the missing place.
    register_volumes = {vid for rows in jurisdictions.values() for j in rows
                        if j["kind"] in ("parish", "civil_registry", "commune") for vid in j["volume_ids"]}
    register_kinds = {"parish", "parish_register", "civil_registry", "civil_register"}
    missing_place_ids = sorted(
        eid for eid, ev in events_by_id.items()
        if not ev["place_id"] and ont.event_kinds.get(ev["kind"], {}).get("requires_place_or_year")
        and (not only_main_component or any(p["person_id"] in scope_ids for p in ev_parts[eid]))
    )
    for eid in missing_place_ids:
        for rid in ev_recs.get(eid, []):
            vid, _, vkind, rkind = rec_volume.get(rid, ("", "", "", ""))
            if vkind in non_registry_kinds or rkind in non_registry_kinds or indirect_birth(eid, rid):
                continue
            if rkind in _REGISTRY_ACTS and rkind not in _REGISTRY_ACTS[events_by_id[eid]["kind"]]:
                continue
            if vid in register_volumes or vkind in register_kinds:
                add_finding("register_missing_place", [eid],
                            f"Check the register for the place of {events_by_id[eid]['kind']} {eid}")
                break

    # 3A: Jurisdiction + Historical regime checks on events
    cz_hist = ont.adapters.get("cz", {}).get("historical_rules", {})
    fr_hist = ont.adapters.get("fr", {}).get("historical_rules", {})
    for eid, ev in events_by_id.items():
        pl_id, yr = ev.get("place_id"), ev.get("year")
        if pl_id and yr and pl_id in jurisdictions and ev["kind"] in _REGISTRY_ACTS:
            reg_jurs = [
                j for j in jurisdictions[pl_id]
                if j["kind"] in ("parish", "civil_registry", "commune")
                and (j["from_year"] is None or yr >= j["from_year"])
                and (j["to_year"] is None or yr <= j["to_year"])
            ]
            reg_vids = set().union(*(j["volume_ids"] for j in reg_jurs)) if reg_jurs else set()
            if reg_vids:
                fiscal_vids = set().union(*(
                    j["volume_ids"] for j in jurisdictions[pl_id]
                    if j["kind"] in ("enregistrement", "cadastre")
                    and (j["from_year"] is None or yr >= j["from_year"])
                    and (j["to_year"] is None or yr <= j["to_year"])
                )) if jurisdictions[pl_id] else set()
                all_vids = reg_vids | fiscal_vids
                all_names = [fold_ascii(j["name"]) for j in reg_jurs if j["name"]]
                for rid in ev_recs.get(eid, []):
                    vid, vtitle, vkind, rkind = rec_volume.get(rid, ("", "", "", ""))
                    if vkind in non_registry_kinds or rkind in non_registry_kinds or indirect_birth(eid, rid):
                        continue
                    # A different act can mention the event (e.g. age at marriage).
                    # Keep checking unclassified records and the event's own register pair.
                    if rkind in _REGISTRY_ACTS and rkind not in _REGISTRY_ACTS[ev["kind"]]:
                        continue
                    if vid and vid not in all_vids:
                        ftitle = fold_ascii(vtitle)
                        if not any(nm and nm in ftitle for nm in all_names):
                            add_finding(
                                "jurisdiction_mismatch",
                                [eid, pl_id, rid],
                                f"Event {eid} ({yr}) in {places.get(pl_id, {}).get('name', pl_id)} cites volume {vid} ({vtitle}) not matching jurisdictions",
                            )
        # Historical calendar/regime checks
        if ev.get("orig_calendar") == "republican":
            dt = _iso_date(ev.get("date_iso"))
            if dt and (dt < datetime.date(1792, 9, 22) or dt > datetime.date(1805, 12, 31)):
                add_finding("historical_regime_mismatch", [eid],
                            f"Event {eid} uses French Republican calendar outside 1792-09-22..1805-12-31 ({dt})")
        if pl_id and pl_id in places:
            ctry = (places[pl_id].get("country") or "").upper()
            raw_detail = ev.get("detail") or ""
            detail_f = fold_ascii(raw_detail)
            if ctry in _EUROPEAN_COUNTRIES and raw_detail and _US_DETAIL_RE.search(raw_detail):
                add_finding(
                    "place_country_mismatch",
                    [eid, pl_id],
                    f"Event {eid} detail {raw_detail!r} points to the US, "
                    f"but place {pl_id} ({places[pl_id].get('name', pl_id)}) has country {ctry}",
                )
            if yr:
                if ctry == "CZ" and ev["kind"] == "marriage" and "civil" in detail_f:
                    earliest = int(cz_hist.get("civil_marriage_earliest_year", 1870))
                    if yr < earliest:
                        add_finding("historical_regime_mismatch", [eid, pl_id],
                                    f"Civil marriage in CZ before {earliest}: event {eid} ({yr})")
                if ctry == "CZ" and ("tereziansky katastr" in detail_f or "theresian cadastre" in detail_f):
                    tk_years = cz_hist.get("theresian_cadastre_rustical_fase_years") or [1713, 1715]
                    earliest_tk = int(tk_years[0])
                    if yr < earliest_tk:
                        add_finding("historical_regime_mismatch", [eid, pl_id],
                                    f"Theresian Cadastre cited before {earliest_tk}: event {eid} ({yr})")
                if ctry == "FR" and "etat civil" in detail_f and yr < 1792:
                    add_finding("historical_regime_mismatch", [eid, pl_id],
                                f"French état civil cited before 1792: event {eid} ({yr})")

    # 3B: Geographic jump plausibility per person
    for pid in sorted(scope_ids):
        ev_list = parts_by_person.get(pid, [])
        has_migration = any(e["kind"] == "migration" for e, _ in ev_list)
        dated_pts: List[Tuple[datetime.date, float, float, str, str]] = []
        for ev, role in ev_list:
            if role not in ("principal", "groom", "bride", "resident", "household_head"):
                continue
            dt = _iso_date(ev.get("date_iso"))
            pl_id = ev.get("place_id")
            if dt and pl_id and pl_id in places:
                pl = places[pl_id]
                if pl.get("lat") is not None and pl.get("lon") is not None:
                    dated_pts.append((dt, float(pl["lat"]), float(pl["lon"]), pl["name"], ev["id"]))
        dated_pts.sort(key=lambda x: x[0])
        for a, b in zip(dated_pts, dated_pts[1:]):
            days = (b[0] - a[0]).days
            if days <= 0:
                continue
            km = _haversine_km(a[1], a[2], b[1], b[2])
            if days <= 31 and km > jump_mo_km and not has_migration:
                add_finding(
                    "geographic_jump",
                    [pid, a[4], b[4]],
                    f"{persons[pid]['full_name']} ({pid}): {km:.0f} km jump in {days}d ({a[3]} {a[0]} -> {b[3]} {b[0]})",
                )
            elif days <= 365 and km > jump_yr_km and not has_migration:
                add_finding(
                    "geographic_jump",
                    [pid, a[4], b[4]],
                    f"{persons[pid]['full_name']} ({pid}): {km:.0f} km jump in {days}d ({a[3]} {a[0]} -> {b[3]} {b[0]})",
                )

    # Cross-record consistency: one person's names, birth year and origin as each record gives them.
    # Stored findings reach the website, so readings of private family records are left out of them. A form is
    # filed under its event's primary record, so an event citing any private record hides that record too.
    private_records = {row[0] for row in con.execute(
        "SELECT id FROM records WHERE private = 1 UNION "
        f"SELECT ({PRIMARY_RECORD_SQL}) FROM events e JOIN event_evidence x ON x.event_id = e.id "
        "JOIN records r ON r.id = x.record_id WHERE r.private = 1")}
    for conflict in person_conflicts(con, ont, scope_ids if only_main_component else None):
        add_finding(conflict.rule_id, [conflict.person_id, "forms:" + conflict.digest],
                    conflict.describe(private_records),
                    [f"{f['value']} — {f.get('record_id') or 'profile'} (group {f['group']})"
                     for f in conflict.visible_forms(private_records)])

    if write_results:
        con.executemany(
            """UPDATE person_computed
               SET est_birth_min=?, est_birth_max=?, est_death_min=?, est_death_max=?
               WHERE person_id=?""",
            [(w[0], w[1], w[2], w[3], pid) for pid, w in inferred_windows.items()],
        )
        con.execute("DELETE FROM reasoner_findings")
        con.executemany(
            """INSERT INTO reasoner_findings(
                severity, rule_id, entity_ids_json, message, explanation_chain_json, exception_id
            ) VALUES (?,?,?,?,?,?)""",
            [
                (f.severity, f.rule_id, json.dumps(f.entity_ids, ensure_ascii=False),
                 f.message, json.dumps(f.explanation_chain, ensure_ascii=False), f.exception_id)
                for f in findings
            ],
        )

    active_hard = [f for f in findings if f.severity == "hard"]
    active_soft = [f for f in findings if f.severity == "soft" and not f.exception_id]
    suppressed_soft = [f for f in findings if f.severity == "soft" and f.exception_id]
    info_list = [f for f in findings if f.severity == "info" and not f.exception_id]
    suppressed_info = [f for f in findings if f.severity == "info" and f.exception_id]
    return {
        "missing_place_ids": missing_place_ids,
        "hard_count": len(active_hard),
        "soft_count": len(active_soft),
        "suppressed_soft_count": len(suppressed_soft),
        "info_count": len(info_list),
        "hard": [f.to_dict() for f in active_hard],
        "soft": [f.to_dict() for f in active_soft],
        "suppressed_soft": [f.to_dict() for f in suppressed_soft],
        "info": [f.to_dict() for f in info_list],
        "suppressed_info_count": len(suppressed_info),
        "suppressed_info": [f.to_dict() for f in suppressed_info],
    }
