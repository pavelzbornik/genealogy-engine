"""Safe offline Geneanet GEDCOM import & diff against canonical engine.sqlite.

Respects Geneanet Terms of Service: performs ZERO scraping or automated web requests.
Operates exclusively on a local GEDCOM (.ged) file exported by the user.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...core.calendars import fold_ascii, parse_date
from ...core.db import connect_db
from .tables_decennales import normalize_fr_surname

_GED_LINE_RE = re.compile(r"^(\d+)\s+(?:(@[^@]+@)\s+)?([A-Z0-9_]+)(?:\s+(.*))?$")


def _clean_ged_name(raw: str) -> Tuple[str, str]:
    """Split GEDCOM 'Jean /DUPONT/' into (given_name, surname)."""
    text = (raw or "").strip()
    m = re.search(r"/([^/]*)/", text)
    if m:
        surname = m.group(1).strip()
        given = (text[:m.start()] + " " + text[m.end():]).strip()
        given = re.sub(r"\s+", " ", given)
        return given, surname
    parts = text.split()
    if len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1]
    return text, ""


def _parse_ged_date_value(raw: str) -> Dict[str, Any]:
    """Parse GEDCOM date including @#DFRENCH R@ Republican calendar tags."""
    val = (raw or "").strip()
    val = re.sub(r"^@#D[^@]+@\s*", "", val).strip()
    # Map GEDCOM 4-char French Republican month codes (VEND, BRUM, FRIM, NIVO, PLUV, VENT, GERM, FLOR, PRAI, MESS, THER, FRUC, COMP)
    ged_rep_map = {
        "VEND": "Vendemiaire", "BRUM": "Brumaire", "FRIM": "Frimaire",
        "NIVO": "Nivose", "PLUV": "Pluviose", "VENT": "Ventose",
        "GERM": "Germinal", "FLOR": "Floreal", "PRAI": "Prairial",
        "MESS": "Messidor", "THER": "Thermidor", "FRUC": "Fructidor",
        "COMP": "Complementaire",
    }
    m = re.match(r"^(\d{1,2})\s+([A-Z]{4})\s+(\d{1,2}|[IVX]+)$", val, re.I)
    if m and m.group(2).upper() in ged_rep_map:
        val = f"{m.group(1)} {ged_rep_map[m.group(2).upper()]} an {m.group(3)}"
    return parse_date(val)


def parse_gedcom_file(path: str) -> Dict[str, Any]:
    """Parse a local GEDCOM 5.5/5.5.1 file (UTF-8 or Latin-1) into individuals and families."""
    raw_bytes = Path(path).read_bytes()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    individuals: Dict[str, Dict[str, Any]] = {}
    families: Dict[str, Dict[str, Any]] = {}
    cur_kind: Optional[str] = None
    cur_obj: Optional[Dict[str, Any]] = None
    cur_event: Optional[str] = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _GED_LINE_RE.match(line)
        if not m:
            continue
        level = int(m.group(1))
        xref = (m.group(2) or "").strip("@")
        tag = m.group(3)
        val = (m.group(4) or "").strip()

        if level == 0:
            cur_event = None
            if tag == "INDI" and xref:
                cur_kind = "INDI"
                cur_obj = {
                    "id": xref,
                    "given_name": "",
                    "surname": "",
                    "sex": "U",
                    "birth": {},
                    "death": {},
                    "famc": [],
                    "fams": [],
                    "occupations": [],
                    "notes": [],
                }
                individuals[xref] = cur_obj
            elif tag == "FAM" and xref:
                cur_kind = "FAM"
                cur_obj = {
                    "id": xref,
                    "husb": None,
                    "wife": None,
                    "children": [],
                    "marriage": {},
                }
                families[xref] = cur_obj
            else:
                cur_kind = None
                cur_obj = None
            continue

        if cur_obj is None:
            continue

        if cur_kind == "INDI":
            if level == 1:
                cur_event = None
                if tag == "NAME" and not cur_obj["surname"] and not cur_obj["given_name"]:
                    g, s = _clean_ged_name(val)
                    cur_obj["given_name"] = g
                    cur_obj["surname"] = s
                elif tag == "SEX" and val in ("M", "F"):
                    cur_obj["sex"] = val
                elif tag in ("BIRT", "CHR"):
                    cur_event = "birth"
                elif tag in ("DEAT", "BURI"):
                    cur_event = "death"
                elif tag == "FAMC" and val:
                    cur_obj["famc"].append(val.strip("@"))
                elif tag == "FAMS" and val:
                    cur_obj["fams"].append(val.strip("@"))
                elif tag == "OCCU" and val:
                    cur_obj["occupations"].append(val)
                elif tag == "NOTE" and val:
                    cur_obj["notes"].append(val)
            elif level == 2 and cur_event in ("birth", "death"):
                ev = cur_obj[cur_event]
                if tag == "DATE" and not ev.get("date"):
                    ev["date"] = _parse_ged_date_value(val)
                elif tag == "PLAC" and not ev.get("place"):
                    ev["place"] = val
        elif cur_kind == "FAM":
            if level == 1:
                cur_event = None
                if tag == "HUSB" and val:
                    cur_obj["husb"] = val.strip("@")
                elif tag == "WIFE" and val:
                    cur_obj["wife"] = val.strip("@")
                elif tag == "CHIL" and val:
                    cur_obj["children"].append(val.strip("@"))
                elif tag == "MARR":
                    cur_event = "marriage"
            elif level == 2 and cur_event == "marriage":
                if tag == "DATE" and not cur_obj["marriage"].get("date"):
                    cur_obj["marriage"]["date"] = _parse_ged_date_value(val)
                elif tag == "PLAC" and not cur_obj["marriage"].get("place"):
                    cur_obj["marriage"]["place"] = val

    return {"individuals": individuals, "families": families}


def _name_tokens(given: str) -> List[str]:
    return [t for t in re.split(r"[\s-]+", fold_ascii(given)) if len(t) >= 2]


def _load_local_persons(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT p.id, p.given_name, p.surname, p.full_name, p.sex,
               pc.birth_year, pc.birth_date, pc.death_year, pc.death_date,
               pc.derived_status, pc.is_living,
               bp.name AS birth_place, dp.name AS death_place
        FROM persons p
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        LEFT JOIN places bp ON bp.id = pc.birth_place_id
        LEFT JOIN places dp ON dp.id = pc.death_place_id
        """
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "given_name": str(r["given_name"] or ""),
            "surname": str(r["surname"] or ""),
            "full_name": str(r["full_name"] or ""),
            "sex": str(r["sex"] or "U"),
            "birth_year": r["birth_year"],
            "birth_date": r["birth_date"],
            "death_year": r["death_year"],
            "death_date": r["death_date"],
            "derived_status": str(r["derived_status"] or "unk"),
            "is_living": bool(r["is_living"]),
            "birth_place": r["birth_place"] or "",
            "death_place": r["death_place"] or "",
            "norm_surname": normalize_fr_surname(str(r["surname"] or "")),
            "given_tokens": set(_name_tokens(str(r["given_name"] or ""))),
        })
    return out


def diff_geneanet_gedcom(
    gedcom_path: str,
    db_path: str,
    *,
    surname_filter: Optional[str] = None,
    year_tolerance: int = 2,
) -> Dict[str, Any]:
    """Compare a local Geneanet GEDCOM export against canonical engine.sqlite.

    Never mutates engine.sqlite or canonical files; marks doc-verified local facts as protected.
    """
    ged = parse_gedcom_file(gedcom_path)
    indis = ged["individuals"]
    fams = ged["families"]

    conn = connect_db(db_path)
    try:
        local_persons = _load_local_persons(conn)
    finally:
        conn.close()

    by_surname: Dict[str, List[Dict[str, Any]]] = {}
    for lp in local_persons:
        if lp["norm_surname"]:
            by_surname.setdefault(lp["norm_surname"], []).append(lp)

    filter_norm = normalize_fr_surname(surname_filter) if surname_filter else None

    matched_ged_to_local: Dict[str, str] = {}
    matched_identical: List[Dict[str, Any]] = []
    matched_discrepancies: List[Dict[str, Any]] = []
    matched_enrichments: List[Dict[str, Any]] = []

    for gid, g in indis.items():
        g_sur = normalize_fr_surname(g["surname"])
        if filter_norm and g_sur != filter_norm:
            continue
        cands = by_surname.get(g_sur, [])
        if not cands:
            continue
        g_tokens = set(_name_tokens(g["given_name"]))
        g_by = (g["birth"].get("date") or {}).get("year")
        g_dy = (g["death"].get("date") or {}).get("year")

        best: Optional[Tuple[int, Dict[str, Any]]] = None
        for lp in cands:
            if g["sex"] in ("M", "F") and lp["sex"] in ("M", "F") and g["sex"] != lp["sex"]:
                continue
            overlap = g_tokens & lp["given_tokens"]
            if g_tokens and lp["given_tokens"] and not overlap:
                continue
            score = len(overlap) * 10
            if g_by is not None and lp["birth_year"] is not None:
                diff_b = abs(g_by - lp["birth_year"])
                if diff_b > year_tolerance:
                    continue
                score += max(0, 20 - diff_b * 5)
            elif g_dy is not None and lp["death_year"] is not None:
                diff_d = abs(g_dy - lp["death_year"])
                if diff_d > year_tolerance:
                    continue
                score += max(0, 15 - diff_d * 5)
            else:
                # Require at least one year anchor or exact full given-name match
                if not overlap or g_tokens != lp["given_tokens"]:
                    continue
            if best is None or score > best[0]:
                best = (score, lp)

        if not best:
            continue

        lp = best[1]
        matched_ged_to_local[gid] = lp["id"]
        discrepancies: List[Dict[str, Any]] = []
        enrichments: List[Dict[str, Any]] = []

        g_biso = (g["birth"].get("date") or {}).get("iso")
        g_diso = (g["death"].get("date") or {}).get("iso")
        g_bpl = g["birth"].get("place") or ""
        g_dpl = g["death"].get("place") or ""

        if g_by is not None:
            if lp["birth_year"] is None:
                enrichments.append({"field": "birth_date", "geneanet": g_biso or str(g_by)})
            elif g_by != lp["birth_year"]:
                discrepancies.append({
                    "field": "birth_year",
                    "local": lp["birth_year"],
                    "geneanet": g_by,
                    "local_protected_doc": lp["derived_status"] == "doc",
                })
        if g_bpl and not lp["birth_place"]:
            enrichments.append({"field": "birth_place", "geneanet": g_bpl})

        if g_dy is not None:
            if lp["death_year"] is None:
                enrichments.append({"field": "death_date", "geneanet": g_diso or str(g_dy)})
            elif g_dy != lp["death_year"]:
                discrepancies.append({
                    "field": "death_year",
                    "local": lp["death_year"],
                    "geneanet": g_dy,
                    "local_protected_doc": lp["derived_status"] == "doc",
                })
        if g_dpl and not lp["death_place"]:
            enrichments.append({"field": "death_place", "geneanet": g_dpl})

        rec = {
            "gedcom_id": gid,
            "local_id": lp["id"],
            "name": f"{g['given_name']} {g['surname']}".strip(),
            "local_status": lp["derived_status"],
        }
        if discrepancies:
            rec["discrepancies"] = discrepancies
            matched_discrepancies.append(rec)
        if enrichments:
            rec_e = dict(rec)
            rec_e["enrichments"] = enrichments
            matched_enrichments.append(rec_e)
        if not discrepancies and not enrichments:
            matched_identical.append(rec)

    # New candidates: unmatched Geneanet individuals directly linked to a matched person via FAM
    new_candidates: List[Dict[str, Any]] = []
    seen_cand = set()
    for fam in fams.values():
        members = [x for x in [fam.get("husb"), fam.get("wife"), *fam.get("children", [])] if x]
        matched_in_fam = [m for m in members if m in matched_ged_to_local]
        if not matched_in_fam:
            continue
        for m in members:
            if m in matched_ged_to_local or m in seen_cand or m not in indis:
                continue
            seen_cand.add(m)
            g = indis[m]
            role = "child"
            if m == fam.get("husb"):
                role = "father/husband"
            elif m == fam.get("wife"):
                role = "mother/wife"
            new_candidates.append({
                "gedcom_id": m,
                "name": f"{g['given_name']} {g['surname']}".strip(),
                "sex": g["sex"],
                "birth_year": (g["birth"].get("date") or {}).get("year"),
                "birth_place": g["birth"].get("place") or "",
                "death_year": (g["death"].get("date") or {}).get("year"),
                "role_in_family": role,
                "linked_local_ids": [matched_ged_to_local[x] for x in matched_in_fam],
            })

    return {
        "gedcom_path": str(gedcom_path),
        "gedcom_individuals": len(indis),
        "gedcom_families": len(fams),
        "matched_count": len(matched_ged_to_local),
        "matched_identical": matched_identical,
        "matched_discrepancies": matched_discrepancies,
        "matched_enrichments": matched_enrichments,
        "new_candidates": new_candidates,
    }


def format_diff_markdown(diff: Dict[str, Any]) -> str:
    """Format a diff_geneanet_gedcom() result as a concise Markdown research report."""
    lines = [
        f"# Geneanet GEDCOM diff (`{Path(diff['gedcom_path']).name}`)",
        "",
        f"- People in the GEDCOM: **{diff['gedcom_individuals']}** (families: {diff['gedcom_families']})",
        f"- Matched with this workspace: **{diff['matched_count']}** "
        f"(identical: {len(diff['matched_identical'])}, conflicts: {len(diff['matched_discrepancies'])}, "
        f"additions: {len(diff['matched_enrichments'])})",
        f"- New candidates linked to matched people: **{len(diff['new_candidates'])}**",
        "",
    ]
    if diff["matched_discrepancies"]:
        lines.append("## Conflicts (values proven by a record, `doc`, are not overwritten)")
        for item in diff["matched_discrepancies"]:
            parts = []
            for d in item["discrepancies"]:
                lock = " [protected `doc`]" if d.get("local_protected_doc") else ""
                parts.append(f"{d['field']}: here `{d['local']}` vs. Geneanet `{d['geneanet']}`{lock}")
            lines.append(f"- **{item['name']}** (`{item['local_id']}`): " + "; ".join(parts))
        lines.append("")

    if diff["matched_enrichments"]:
        lines.append("## Leads to check in the registers (facts missing here)")
        for item in diff["matched_enrichments"]:
            parts = [f"{e['field']}=`{e['geneanet']}`" for e in item["enrichments"]]
            lines.append(f"- **{item['name']}** (`{item['local_id']}`): " + ", ".join(parts))
        lines.append("")

    if diff["new_candidates"]:
        lines.append("## New candidates from linked families")
        for c in diff["new_candidates"]:
            yrs = f"*{c['birth_year'] or '?'}–†{c['death_year'] or '?'}"
            pl = f", {c['birth_place']}" if c["birth_place"] else ""
            lines.append(
                f"- **{c['name']}** ({yrs}{pl}), role `{c['role_in_family']}` with `{', '.join(c['linked_local_ids'])}`"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"
