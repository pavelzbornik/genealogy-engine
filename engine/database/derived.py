"""Recompute person, record and lineage data on the sync connection."""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
from collections import defaultdict, deque
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..core.calendars import gedcom_text_calendar, parse_date
from ..core.unnamed import project_reader_facts
from ..core.marks import people_named
from ..core.ontology import Ontology

MAX_KEKULE = 2 ** 18


def _mark_links(con):
    """(person, record, confidence) for each person named on a mark, a damaged mark included."""
    for rec_id, raw in con.execute("SELECT record_id, marks_json FROM private_record_marks").fetchall():
        marks = json.loads(raw)
        for mark in marks if isinstance(marks, list) else [marks]:
            for pid in people_named(mark):
                yield pid, rec_id, "prob" if isinstance(mark, dict) and mark.get("uncertain") else "doc"


def _best_confidence(confs: Iterable[str], ont: Ontology) -> str:
    best = "unk"
    for c in confs:
        if ont.confidence_better(c, best):
            best = c
    return best


def _gedcom_privacy_date(text: str) -> Optional[Dict[str, Any]]:
    """Bounds for redaction only. Both a Julian conversion and a dual year can cross January."""
    from ..core.reasoner import ABOUT_MARGIN

    if not gedcom_text_calendar(text):
        return None
    years = [int(y) for y in re.findall(r"\b[0-9]{4}\b", text)]
    if not years:
        return None
    precision = parse_date(re.sub(r"^@#D[^@]+@\s*", "", text))["precision"]
    first, last = min(years), max(max(years), min(years) + 1)
    if precision == "after":
        return {"year": first, "precision": "after"}
    if precision == "before":
        return {"year": last, "precision": "before"}
    margin = ABOUT_MARGIN if precision == "approx" else 0
    return {"year": first - margin, "year_end": last + margin, "precision": "range"}


def _possibly_living(
    con: sqlite3.Connection,
    ont: Ontology,
    persons: Dict[str, Dict[str, Any]],
    parents_by_child: Dict[str, List[Tuple[str, str]]],
    spouses: Dict[str, Set[str]],
    privacy_dates: Dict[str, Dict[str, Any]],
    cutoff: int,
    today_year: int,
) -> Set[str]:
    """People whose family and records allow a birth after `cutoff`, for those without a birth year of their own.

    Someone whose latest possible birth is unknown follows a record that names them after the cutoff, a parent or a
    partner.
    Without any such evidence nobody is included."""
    from ..core.reasoner import INF, life_bounds

    events: Dict[str, List[Tuple[Dict[str, Any], str]]] = defaultdict(list)
    for row in con.execute("""
        SELECT e.id, e.kind, e.year, e.year_end, e.precision, ep.person_id, ep.role
        FROM events e JOIN event_participants ep ON ep.event_id = e.id
        WHERE e.status = 'accepted'
    """):
        if row["person_id"] in persons:
            event = dict(row)
            if row["id"] in privacy_dates:
                event.update(privacy_dates[row["id"]])
            events[row["person_id"]].append((event, row["role"]))
    parents: Dict[str, Dict[str, List[str]]] = {"father": defaultdict(list), "mother": defaultdict(list)}
    for child, links in parents_by_child.items():
        for parent, role in links:
            if role in parents:
                parents[role][child].append(parent)
    bounds = life_bounds(persons, events, parents["father"], parents["mother"], ont, spare_years=1)

    def unlimited(pid: str) -> bool:
        return bounds.b_max[pid] >= INF

    found = {
        pid for pid in persons
        if bounds.b_min[pid] > cutoff or cutoff < bounds.b_max[pid] < INF
        or unlimited(pid) and any((ev["year_end"] or ev["year"] or 0) > cutoff for ev, _ in events.get(pid, ()))
    }
    # On to children and partners who have no limit of their own. Never up: parents could then follow without end.
    children: Dict[str, List[str]] = defaultdict(list)
    for child, links in parents_by_child.items():
        for parent, _ in links:
            children[parent].append(child)
    queue = deque(found)
    while queue:
        pid = queue.popleft()
        for other in (*children.get(pid, ()), *spouses.get(pid, ())):
            if other not in found and unlimited(other):
                found.add(other)
                queue.append(other)
    return {pid for pid in found if bounds.d_max[pid] >= today_year}


def recompute_derived(con: sqlite3.Connection, ont: Ontology) -> None:
    """Recompute person_computed, person_records, and address_events in one fast pass."""
    proj_row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row else {}
    root_id = proj.get("root_person_id")
    url_pol = proj.get("url_policy") or {}
    anc_prefix = url_pol.get("ancestor_prefix", "/osoba/")
    rel_prefix = url_pol.get("relative_prefix", "/pribuzny/")
    presumed_dead_years = int((proj.get("living_policy") or {}).get("presumed_dead_after_years", 100))
    today_year = datetime.date.today().year

    # 1. Rebuild person_records & address_events via SQL
    con.execute("DELETE FROM person_records")
    con.execute("""
        INSERT OR IGNORE INTO person_records(person_id, record_id, via, role, confidence)
        SELECT ep.person_id, ee.record_id, 'event', ep.role, ee.confidence
        FROM event_participants ep
        JOIN event_evidence ee ON ee.event_id = ep.event_id
        WHERE ee.record_id IS NOT NULL AND ee.record_id <> ''
    """)
    con.execute("""
        INSERT OR IGNORE INTO person_records(person_id, record_id, via, role, confidence)
        SELECT r.to_person_id, re.record_id, 'relationship', r.role, re.confidence
        FROM relationships r
        JOIN relationship_evidence re ON re.relationship_id = r.id
        WHERE re.record_id IS NOT NULL AND re.record_id <> ''
    """)
    con.execute("""
        INSERT OR IGNORE INTO person_records(person_id, record_id, via, role, confidence)
        SELECT r.from_person_id, re.record_id, 'relationship', r.role, re.confidence
        FROM relationships r
        JOIN relationship_evidence re ON re.relationship_id = r.id
        WHERE re.record_id IS NOT NULL AND re.record_id <> ''
    """)
    con.execute("""
        INSERT OR IGNORE INTO person_records(person_id, record_id, via, role, confidence)
        SELECT person_id, record_id, 'legacy', 'mentioned', 'doc'
        FROM legacy_record_links
        WHERE record_id IS NOT NULL AND record_id <> ''
    """)
    # A person named on a mark is named by the record, so whatever hides the person hides the record too.
    con.executemany(
        "INSERT OR IGNORE INTO person_records(person_id, record_id, via, role, confidence) VALUES (?, ?, 'mark', 'mentioned', ?)",
        _mark_links(con))

    con.execute("DELETE FROM address_events")
    con.execute("""
        INSERT OR IGNORE INTO address_events(address_id, event_id, year, kind)
        SELECT address_id, id, year, kind
        FROM events
        WHERE address_id IS NOT NULL AND address_id <> '' AND status <> 'superseded'
    """)

    # 2. Load graph for Kekule, connected component, living, and primary vitals
    persons: Dict[str, Dict[str, Any]] = {}
    for row in con.execute("SELECT id, slug, sex, living_override FROM persons"):
        persons[row["id"]] = dict(row)

    parents_by_child: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    children_by_parent: Dict[str, List[str]] = defaultdict(list)
    spouses: Dict[str, Set[str]] = defaultdict(set)
    rel_confs_by_person: Dict[str, List[str]] = defaultdict(list)

    rel_confs: Dict[str, List[str]] = defaultdict(list)
    for row in con.execute("SELECT relationship_id, confidence FROM relationship_evidence"):
        rel_confs[row["relationship_id"]].append(row["confidence"])

    for row in con.execute(
        "SELECT id, kind, from_person_id, to_person_id, role FROM relationships WHERE status='accepted'"
    ):
        rid, kind, a, b, role = row["id"], row["kind"], row["from_person_id"], row["to_person_id"], row["role"]
        if a not in persons or b not in persons:
            continue
        confs = rel_confs.get(rid, ["unk"])
        rel_confs_by_person[a].extend(confs)
        rel_confs_by_person[b].extend(confs)
        if kind == "parent_child":
            parents_by_child[b].append((a, role))
            children_by_parent[a].append(b)
        elif kind == "couple":
            spouses[a].add(b)
            spouses[b].add(a)

    # Connected component from root_id (Velka rodina)
    in_main: Set[str] = set()
    if root_id and root_id in persons:
        q = deque([root_id])
        in_main.add(root_id)
        while q:
            cur = q.popleft()
            nbrs = [p for p, _ in parents_by_child.get(cur, [])] + children_by_parent.get(cur, []) + list(spouses.get(cur, ()))
            for nb in nbrs:
                if nb not in in_main:
                    in_main.add(nb)
                    q.append(nb)

    # All Kekule numbers (implex aware)
    kekules: Dict[str, Set[int]] = defaultdict(set)
    if root_id and root_id in persons:
        stack = [(root_id, 1)]
        while stack:
            cur, k = stack.pop()
            if k in kekules[cur] or k > MAX_KEKULE:
                continue
            kekules[cur].add(k)
            for p_id, role in parents_by_child.get(cur, []):
                if role in ("adoptive_father", "adoptive_mother"):
                    continue
                is_mom = role == "mother" or (role != "father" and persons[p_id]["sex"] == "F")
                nk = 2 * k + 1 if is_mom else 2 * k
                stack.append((p_id, nk))

    # Blood relatives (ancestors of root + all descendants of any ancestor)
    blood_set: Set[str] = set(kekules.keys())
    if blood_set:
        q = deque(blood_set)
        while q:
            cur = q.popleft()
            for ch in children_by_parent.get(cur, []):
                if ch not in blood_set:
                    blood_set.add(ch)
                    q.append(ch)

    # Vital events per person + confidence resolution (doc > prob > fam > mh)
    ev_confs: Dict[str, str] = {}
    ev_conf_lists: Dict[str, List[str]] = defaultdict(list)
    for row in con.execute("SELECT event_id, confidence FROM event_evidence"):
        ev_conf_lists[row["event_id"]].append(row["confidence"])
    for eid, clist in ev_conf_lists.items():
        ev_confs[eid] = _best_confidence(clist, ont)

    vitals: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    all_ev_confs_by_person: Dict[str, List[str]] = defaultdict(list)
    has_death_event: Set[str] = set()
    cutoff = today_year - presumed_dead_years
    privacy_dates: Dict[str, Dict[str, Any]] = {}
    recent_text_births: Set[str] = set()

    for row in con.execute("""
        SELECT e.id, e.kind, e.status, e.date_iso, e.year, e.year_end, e.precision, e.orig_date, e.place_id, ep.person_id, ep.role
        FROM events e
        JOIN event_participants ep ON ep.event_id = e.id
        WHERE e.status <> 'superseded'
    """):
        pid = row["person_id"]
        conf = ev_confs.get(row["id"], "unk")
        all_ev_confs_by_person[pid].append(conf)
        if row["year"] is None and row["precision"] == "unknown" and row["orig_date"]:
            bounds = _gedcom_privacy_date(row["orig_date"])
            if bounds:
                privacy_dates[row["id"]] = bounds
                if (row["role"] == "principal" and row["kind"] in ("birth", "baptism")
                        and bounds.get("year_end", bounds["year"]) > cutoff):
                    recent_text_births.add(pid)
        if row["role"] == "principal" and row["kind"] in ("birth", "baptism", "death", "burial"):
            bucket = "birth" if row["kind"] in ("birth", "baptism") else "death"
            if bucket == "death" and row["status"] == "accepted":
                has_death_event.add(pid)
            ev_year = row["year"]
            if ev_year is None and isinstance(row["date_iso"], str):
                m_yr = re.match(r"^(\d{4})(?:-|$)", row["date_iso"].strip())
                if m_yr:
                    ev_year = int(m_yr.group(1))
            vitals[pid][bucket].append({
                "kind": row["kind"],
                "status": row["status"],
                "date_iso": row["date_iso"],
                "year": ev_year,
                "year_end": row["year_end"],
                "precision": row["precision"],
                "place_id": row["place_id"],
                "conf": conf,
                "rank": ont.confidence_rank.get(conf, 99),
                # "před 1740" or "asi 1773" must not win over an exact date of the same confidence
                "vague": 0 if row["precision"] in ("exact", "month", "year") else 1,
            })

    def compatible(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        """Two events could be the same fact: equal full dates, or years at most one apart, or no date to compare."""
        da, db_ = a["date_iso"] or "", b["date_iso"] or ""
        if len(da) == 10 and len(db_) == 10:
            return da == db_
        if a["year"] is not None and b["year"] is not None:
            return abs(a["year"] - b["year"]) <= 1
        return True

    def pick_vital(items: List[Dict[str, Any]], kind: str) -> Tuple[Optional[int], Optional[str], Optional[str], bool, List[Dict[str, Any]], bool]:
        if not items:
            return None, None, None, False, [], False
        ranked = sorted(items, key=lambda x: (
            x["status"] != "accepted", x["rank"], x["vague"], x["kind"] != kind, not x["date_iso"],
        ))
        accepted = [x for x in ranked if x["status"] == "accepted"]
        direct = [x for x in accepted if x["kind"] == kind]
        rite = [x for x in accepted if x["kind"] != kind]
        top = direct[0] if direct else None
        dated = top if top and top["year"] is not None else rite[0] if rite else None
        year = dated["year"] if dated else None
        conflict = any(x["status"] == "disputed" for x in items)
        for group in (direct, rite):
            if group:
                top_dates = {
                    x["date_iso"] for x in group
                    if x["rank"] == group[0]["rank"] and x["date_iso"] and len(x["date_iso"]) == 10
                }
                conflict = conflict or len(top_dates) > 1
        place = top["place_id"] if top else None
        derived = False
        if top and not place:
            # The best-sourced event may lack a place another event of the same kind gives (a tree import, say).
            # Only when every compatible event agrees on the place; two different places leave it unset.
            places = {x["place_id"] for x in direct if x is not top and x["place_id"] and compatible(top, x)}
            if len(places) == 1:
                place, derived = places.pop(), True
        # A disputed birth year can still trigger living-person redaction.
        sources = [x for x in (dated, ranked[0]) if x and x["year"] is not None]
        return year, top["date_iso"] if top else None, place, conflict, sources, derived

    from ..core.reasoner import latest_year

    maybe_living = _possibly_living(con, ont, persons, parents_by_child, spouses, privacy_dates, cutoff, today_year)

    con.execute("DELETE FROM person_computed")
    rows_to_insert = []
    for pid, p in persons.items():
        b_yr, b_iso, b_pl, b_conf, births, b_derived = pick_vital(vitals[pid]["birth"], "birth")
        d_yr, d_iso, d_pl, d_conf, deaths, d_derived = pick_vital(vitals[pid]["death"], "death")
        ks = sorted(kekules.get(pid, ()))
        primary_k = ks[0] if ks else None
        is_anc = 1 if primary_k is not None else 0

        # Unified living rule
        if p["living_override"] is not None:
            living = bool(p["living_override"])
        elif pid in has_death_event:
            living = False
        elif pid in recent_text_births:
            living = True
        else:
            # A birth counts by its latest possible year. Without one ("after 1920", or no birth date at all) the family
            # and the records decide.
            latest = [latest_year(x["year"], x["precision"], x["year_end"]) for x in births]
            living = any((x["year"] if year is None else year) > cutoff for x, year in zip(births, latest))
            if not births or latest[0] is None:
                living = living or pid in maybe_living

        all_confs = all_ev_confs_by_person.get(pid, []) + rel_confs_by_person.get(pid, [])
        d_status = _best_confidence(all_confs, ont) if all_confs else "unk"

        # Same as the web's personUrl: the slug, or the id when there is none.
        token = p.get("slug") or pid
        prof_url = f"{anc_prefix}{token}/" if is_anc else f"{rel_prefix}{token}/"

        rows_to_insert.append((
            pid,
            1 if pid in in_main else 0,
            is_anc,
            primary_k,
            json.dumps(ks),
            "",  # blood_relation computed on demand or by relationship helper
            1 if pid in blood_set else 0,
            1 if living else 0,
            d_status,
            b_yr, b_iso, b_pl,
            d_yr, d_iso, d_pl,
            None, None, None, None,
            1 if (b_conf or d_conf) else 0,
            prof_url,
            1 if b_derived else 0,
            1 if d_derived else 0,
            *((births[0]["precision"], births[0]["year_end"]) if b_yr is not None else (None, None)),
            *((deaths[0]["precision"], deaths[0]["year_end"]) if d_yr is not None else (None, None)),
        ))

    con.executemany(
        """INSERT INTO person_computed(
            person_id, in_main_component, is_direct_ancestor, primary_kekule, all_kekules_json,
            blood_relation, is_blood, is_living, derived_status,
            birth_year, birth_date, birth_place_id, death_year, death_date, death_place_id,
            est_birth_min, est_birth_max, est_death_min, est_death_max, has_conflict, profile_url,
            birth_place_derived, death_place_derived,
            birth_precision, birth_year_end, death_precision, death_year_end
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        rows_to_insert,
    )
    project_reader_facts(con, ont)


def store_line(con, root):
    """Refresh `parent_steps` and `line_ends`. Searches and research items that visitors must not see give no reason,
    and neither does an item that nobody has published."""
    from ..core.ancestry_query import chart_steps, line_end_reasons
    from ..core.restricted import hidden_ids

    con.execute("DELETE FROM parent_steps")
    con.execute("DELETE FROM line_ends")
    row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    start = json.loads(row[0]).get("root_person_id") if row else None
    if not start or not con.execute("SELECT 1 FROM person_computed WHERE person_id=? AND is_direct_ancestor=1", (start,)).fetchone():
        return
    con.executemany("INSERT INTO parent_steps(child_id, parent_id, step) VALUES (?,?,?)",
                    [(child, parent, step) for (child, parent), step in chart_steps(con, start)["links"].items()])
    hidden = hidden_ids(con)
    unpublished = {row[0] for row in con.execute(
        "SELECT id FROM research_items WHERE public_flag <> 1 OR trim(coalesce(public_title, '')) = ''")}
    quiet = (set(hidden.search_log) if hidden else set(), unpublished | (set(hidden.research_items) if hidden else set()))
    con.executemany("INSERT INTO line_ends(person_id, missing, code, years) VALUES (?,?,?,?)",
                    [(pid, ",".join(end["missing"]), end["code"] or "", end["years"])
                     for pid, end in line_end_reasons(con, root, *quiet).items()])
