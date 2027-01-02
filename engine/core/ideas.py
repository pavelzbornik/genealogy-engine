"""Suggest highlights ("fun facts") from the direct line, ported from rodokmen-skill's tools/napady.py.

Every suggestion comes from the data and may rest on an uncertain date or a wrong link. The agent checks
each one in the record before writing it up in data/curiosities.md (or data/zajimavosti.md).
"""
from __future__ import annotations

import datetime
import json
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .vocab import canonical_historical_event_kind, read_field, read_text_field

# Epidemic years seen across Central and Western Europe. A project adds its own through
# project.json historical_events with druh "nemoc" (disease) or "valka" (war).
DEFAULT_EPIDEMICS = {1832: "cholera", 1849: "cholera", 1854: "cholera", 1918: "Spanish flu", 1919: "Spanish flu"}

OWN_ROLES = ("principal", "groom", "bride", "spouse", "resident")
MARRIAGE_ROLES = ("principal", "groom", "bride", "spouse")
YEAR_PRECISIONS = ("exact", "month", "year")
MAX_ITEMS = 12

CATEGORIES = (
    "Child born before the wedding",
    "Wedding shortly before a birth",
    "Born nine months after the wedding",
    "Very young bride or groom",
    "Marriage late in life",
    "Large age gap between spouses",
    "Married more than once",
    "Long life",
    "Mother died soon after a birth",
    "Death in an epidemic or war year",
    "Born at Christmas",
    "Legitimation",
    "Family in one house",
    "Ancestor who appears more than once",
    "Earliest documented ancestors",
    "Trades and positions by lineage",
)


def _exact(ev: Dict[str, Any]) -> Optional[datetime.date]:
    iso = ev.get("date_iso") or ""
    if ev.get("precision") != "exact" or len(iso) != 10:
        return None
    try:
        return datetime.date.fromisoformat(iso)
    except ValueError:
        return None


def _year(ev: Dict[str, Any]) -> Optional[int]:
    return ev.get("year") if ev.get("precision") in YEAR_PRECISIONS else None


def _age(start: datetime.date, end: datetime.date) -> int:
    """Completed years from start to end, negative when end comes first."""
    if end < start:
        return -_age(end, start)
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def _hazard_years(project: Dict[str, Any]) -> Dict[int, Tuple[str, str]]:
    """{year: (label, "nemoc" | "valka")} from the defaults and project.json historical_events."""
    years = {y: (label, "nemoc") for y, label in DEFAULT_EPIDEMICS.items()}
    for item in project.get("historical_events") or []:
        kind = canonical_historical_event_kind(read_field(item, "kind", "druh"))
        if kind == "mor":
            kind = "nemoc"
        if kind not in ("nemoc", "valka"):
            continue
        start = read_field(item, "from", "od")
        end = read_field(item, "to", "do")
        if end is None:
            end = start
        if isinstance(start, int) and isinstance(end, int):
            title = read_text_field(item, "title", "nazev")
            for y in range(start, end + 1):
                if kind == "nemoc" or y not in years:
                    years[y] = (title, kind)
    return years


def in_lineage(k: int, lk: int) -> bool:
    """True when Kekule number k descends from lineage anchor lk (k's binary form starts with lk's)."""
    return k >= lk and k >> (k.bit_length() - lk.bit_length()) == lk


def collect_ideas(con, project: Dict[str, Any]) -> Dict[str, List[str]]:
    """Return {category: [suggestion, ...]} for the deceased direct ancestors in the synced SQLite database."""
    anc: Dict[str, Dict[str, Any]] = {}
    by_k: Dict[int, str] = {}
    for row in con.execute(
        "SELECT p.id, p.full_name, pc.primary_kekule, pc.all_kekules_json, pc.derived_status, "
        "pc.birth_year, pc.death_year, p.sex FROM persons p JOIN person_computed pc ON pc.person_id = p.id "
        "WHERE pc.is_direct_ancestor = 1 AND pc.primary_kekule IS NOT NULL AND pc.is_living = 0"
    ):
        anc[row[0]] = {"name": f"{row[1]} [{row[0]}]", "k": int(row[2]), "ks": json.loads(row[3] or "[]"),
                       "status": row[4], "birth_year": row[5], "death_year": row[6], "sex": row[7]}
        by_k[int(row[2])] = row[0]
    if not anc:
        return {}

    events: Dict[str, Dict[str, Any]] = {}
    own: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    occupations: Dict[str, set] = defaultdict(set)
    marks = ",".join("?" * len(anc))
    for row in con.execute(
        "SELECT e.id, e.kind, e.date_iso, e.year, e.precision, e.address_id, e.occupation, "
        "ep.person_id, ep.role, ep.occupation FROM events e JOIN event_participants ep ON ep.event_id = e.id "
        f"WHERE e.status = 'accepted' AND ep.person_id IN ({marks})",
        list(anc),
    ):
        ev = events.setdefault(row[0], {"id": row[0], "kind": row[1], "date_iso": row[2], "year": row[3],
                                        "precision": row[4], "address_id": row[5], "occupation": row[6],
                                        "people": {}})
        ev["people"][row[7]] = row[8]
        # A spouse, groom or bride owns only the marriage; at a death they are the widow(er).
        own_role = row[8] in OWN_ROLES and (row[1] == "marriage" or row[8] not in ("spouse", "groom", "bride"))
        if own_role and ev not in own[row[7]]:
            own[row[7]].append(ev)
            if row[1] == "occupation" and row[6]:
                occupations[row[7]].add(row[6].strip())
        if row[9]:
            occupations[row[7]].add(row[9].strip())
    for evs in own.values():
        evs.sort(key=lambda ev: ev["date_iso"] or "~")  # earliest dated event first when two conflict

    def first(pid: str, kinds: Tuple[str, ...], fn) -> Any:
        for kind in kinds:
            for ev in own.get(pid, []):
                if ev["kind"] == kind and fn(ev) is not None:
                    return fn(ev)
        return None

    def marriages(pid: str) -> List[Dict[str, Any]]:
        return [ev for ev in own.get(pid, []) if ev["kind"] == "marriage" and ev["people"].get(pid) in MARRIAGE_ROLES]

    ideas: Dict[str, List[str]] = defaultdict(list)
    hazards = _hazard_years(project)
    couples = defaultdict(int)
    for a, b in con.execute(
            "SELECT from_person_id, to_person_id FROM relationships WHERE kind = 'couple' AND status = 'accepted'"):
        couples[a] += 1
        couples[b] += 1

    for pid, p in sorted(anc.items(), key=lambda kv: kv[1]["k"]):
        k, name = p["k"], p["name"]
        born = first(pid, ("birth", "baptism"), _exact)
        died = first(pid, ("death", "burial"), _exact)

        # Wedding of the parents against the birth of their child in the direct line.
        if k >= 2 and k % 2 == 0 and (k + 1) in by_k and (k // 2) in by_k:
            mother, child = by_k[k + 1], by_k[k // 2]
            child_born = first(child, ("birth", "baptism"), _exact)
            for ev in marriages(pid):
                wed = _exact(ev)
                if not wed or not child_born or mother not in ev["people"]:
                    continue
                days = (child_born - wed).days
                parents = f"{name} and {anc[mother]['name']}"
                if -3650 < days < 0:
                    ideas["Child born before the wedding"].append(
                        f"{anc[child]['name']} was born {-days} days before the wedding of {parents} ({wed})")
                elif 0 <= days < 245:
                    ideas["Wedding shortly before a birth"].append(
                        f"{anc[child]['name']} was born {days} days after the wedding of {parents} ({wed})")
                elif 255 <= days <= 280:
                    ideas["Born nine months after the wedding"].append(
                        f"{anc[child]['name']} was born {days} days after the wedding of {parents} ({wed})")
            wife_born = first(mother, ("birth", "baptism"), _exact)
            if born and wife_born and abs(_age(born, wife_born)) >= 12:
                older = name if wife_born > born else anc[mother]["name"]
                ideas["Large age gap between spouses"].append(
                    f"{name} and {anc[mother]['name']}: {abs(_age(born, wife_born))} years apart ({older} older)")

        weddings = marriages(pid)
        for ev in weddings:
            wed = _exact(ev)
            if born and wed:
                age = _age(born, wed)
                if age < 19:
                    ideas["Very young bride or groom"].append(f"{name} married at {age} ({wed})")
                elif age > 45:
                    ideas["Marriage late in life"].append(f"{name} married at {age} ({wed})")
        if len(weddings) >= 2 or couples.get(pid, 0) >= 2:
            ideas["Married more than once"].append(
                f"{name}: {max(len(weddings), couples.get(pid, 0))} marriages or partnerships")

        if born and died and _age(born, died) >= 85:
            ideas["Long life"].append(f"{name} lived to {_age(born, died)} ({born} – {died})")
        elif not (born and died) and p["birth_year"] and p["death_year"] and p["death_year"] - p["birth_year"] >= 86:
            ideas["Long life"].append(f"{name} lived to about {p['death_year'] - p['birth_year']} "
                                      f"({p['birth_year']} – {p['death_year']})")

        if k >= 3 and k % 2 == 1 and (k // 2) in by_k and died:
            child_born = first(by_k[k // 2], ("birth", "baptism"), _exact)
            if child_born and 0 <= (died - child_born).days <= 60:
                ideas["Mother died soon after a birth"].append(
                    f"{name} died {(died - child_born).days} days after the birth of {anc[by_k[k // 2]]['name']}")

        death_year = first(pid, ("death", "burial"), _year)
        if death_year in hazards:
            label, kind = hazards[death_year]
            # A war year only counts for men of fighting age; an epidemic year counts for everyone.
            soldier = p["sex"] == "M" and p["birth_year"] and 16 <= death_year - p["birth_year"] <= 50
            if kind == "nemoc" or soldier:
                ideas["Death in an epidemic or war year"].append(
                    f"{name} died in {death_year}: {label}? Check the cause in the record")

        if born and born.month == 12 and born.day in (24, 25):
            ideas["Born at Christmas"].append(f"{name} was born on {born}")

        for ev in own.get(pid, []):
            if ev["kind"] == "legitimation":
                ideas["Legitimation"].append(f"{name}: legitimation recorded {ev['date_iso'] or ev['year'] or ''}".strip())

        if len(p["ks"]) > 1:
            ideas["Ancestor who appears more than once"].append(
                f"{name} is ancestor number {', '.join(str(x) for x in p['ks'])}")

    # A house shared by three or more consecutive generations along a father line.
    labels = {r[0]: " ".join(x for x in (r[1], r[2]) if x) for r in con.execute(
        "SELECT a.id, pl.name, a.label FROM addresses a LEFT JOIN places pl ON pl.id = a.place_id")}
    houses = {pid: {ev["address_id"] for ev in evs if ev["address_id"]} for pid, evs in own.items()}
    for start in sorted(k for k in by_k if k == 1 or k % 2 == 1):
        chain, k = [], start
        while k in by_k:
            chain.append(by_k[k])
            k *= 2
        for i, pid in enumerate(chain):
            for addr in sorted(houses.get(pid, ())):
                if i and addr in houses.get(chain[i - 1], ()):
                    continue
                run = chain[i:]
                j = 0
                while j < len(run) and addr in houses.get(run[j], ()):
                    j += 1
                if j >= 3:
                    ideas["Family in one house"].append(
                        f"{labels.get(addr, addr)}: {j} generations ({', '.join(anc[c]['name'] for c in run[:j])})")

    dated = []
    for pid, p in anc.items():
        if p["status"] != "doc":
            continue
        year = first(pid, ("birth", "baptism", "marriage"), _year)
        if year:
            dated.append((year, p["k"], pid))
    for year, _, pid in sorted(dated)[:3]:
        ideas["Earliest documented ancestors"].append(f"{anc[pid]['name']}: {year}")

    # The most specific configured lineage wins (an anchor at k=9 beats one at k=4).
    lineages = sorted(((int(lin["legacy_k"]), lin.get("name") or lin.get("slug"))
                       for lin in project.get("lineages") or [] if lin.get("legacy_k")), reverse=True)
    trades: Dict[str, set] = defaultdict(set)
    for pid, occ in occupations.items():
        k = anc[pid]["k"]
        line = next((name for lk, name in lineages if in_lineage(k, lk)), "Root family" if k < 8 else "Other ancestors")
        trades[line].update(o for o in occ if o)
    for line, occ in sorted(trades.items()):
        if occ:
            ideas["Trades and positions by lineage"].append(f"{line}: {', '.join(sorted(occ))}"[:300])

    return {cat: list(dict.fromkeys(ideas[cat])) for cat in CATEGORIES if ideas.get(cat)}


def format_ideas(ideas: Dict[str, List[str]]) -> str:
    if not ideas:
        return ("Nothing yet. Record dated births, marriages and deaths of direct ancestors first, "
                "then run `engine ideas` again.\n")
    out = []
    for title, items in ideas.items():
        out.append(f"## {title}")
        out.extend(f" - {item}" for item in items[:MAX_ITEMS])
        if len(items) > MAX_ITEMS:
            out.append(f" - … and {len(items) - MAX_ITEMS} more (use --json for all)")
        out.append("")
    out.append("These are suggestions from the data. Check each one in the record, then write it up as a short "
               "story in data/curiosities.md (data/zajimavosti.md in Czech workspaces).")
    return "\n".join(out) + "\n"
