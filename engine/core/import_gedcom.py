"""Generic GEDCOM 5.5/5.5.1 importer into a canonical genealogy-engine workspace.

Supports Geneanet/GeneWeb, Gramps, Heredis, and MyHeritage exports:
- Parses INDI, FAM, BIRT, CHR/BAPM, MARR, DEAT (including `1 DEAT Y`), BURI, RESI, OCCU, NOTE (CONC/CONT).
- Supports French Republican calendar dates (`@#DFRENCH R@`).
- Keeps individual `RESN privacy`/`RESN confidential` as `privacy: restricted`, which books withhold whatever the
  living rule says. Event- and family-level restrictions have no canonical field: those events are left out.
- Parses Geneanet 5-part French `PLAC` strings (`Commune, INSEE, Departement, Region, France`) into canonical `places.json` with `admin_code`.
- Auto-selects or resolves `--root-person` and can seed `project.json -> lineages` from grandparents/great-grandparents.
"""
from __future__ import annotations

import contextlib
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, Iterator, List, Optional, Set, Tuple

from .calendars import fold_ascii, gedcom_text_calendar, parse_date
from .db import connect_db, default_db_path, sync_db
from .export_gedcom import ALL_MASKED_NAMES, LIVING_MASKED_NAMES, PROTECTED_MASKED_NAMES
from .reasoner import run_reasoner
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

_GED_LINE_RE = re.compile(r"^(\d+)\s+(?:(@[^@]+@)\s+)?([A-Z0-9_]+)(?:\s+(.*))?$")
_INSEE_RE = re.compile(r"^\d{5}$")

_COUNTRY_MAP = {
    "france": "FR",
    "belgique": "BE",
    "belgium": "BE",
    "italie": "IT",
    "italy": "IT",
    "suisse": "CH",
    "switzerland": "CH",
    "allemagne": "DE",
    "germany": "DE",
    "autriche": "AT",
    "austria": "AT",
    "czech republic": "CZ",
    "czechia": "CZ",
    "cesko": "CZ",
    "republique tcheque": "CZ",
    "usa": "US",
    "united states": "US",
    "etats-unis": "US",
    "pologne": "PL",
    "poland": "PL",
    "espagne": "ES",
    "spain": "ES",
}

_LINEAGE_COLORS = [
    "#EFB45F", "#C86D51", "#6D9DC5", "#7EA172",
    "#B57BA6", "#D49A6A", "#5B8E7D", "#9B7EBD",
]

# GEDCOM 5.5.1 RESN values. `locked` only guards against editing; any other value counts as a privacy restriction.
_RESN_EDIT_ONLY = {"locked"}

_GED_REP_MONTHS = {
    "VEND": "Vendemiaire", "BRUM": "Brumaire", "FRIM": "Frimaire",
    "NIVO": "Nivose", "PLUV": "Pluviose", "VENT": "Ventose",
    "GERM": "Germinal", "FLOR": "Floreal", "PRAI": "Prairial",
    "MESS": "Messidor", "THER": "Thermidor", "FRUC": "Fructidor",
    "COMP": "Complementaire",
}


def _slugify(text: str) -> str:
    ascii_s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_s).strip("-")
    return slug or "item"


def _normalize_surname(raw: str) -> str:
    """Title-case ALL-CAPS GEDCOM surnames while preserving mixed-case names and French particles."""
    s = (raw or "").strip()
    if not s:
        return ""
    if s.isupper() and len(s) > 1:
        particles = {"de", "du", "des", "la", "le", "les", "d'", "l'"}
        words = []
        for idx, tok in enumerate(re.split(r"(\s+|-)", s)):
            if tok in (" ", "-") or not tok.strip():
                words.append(tok)
                continue
            low = tok.lower()
            if idx > 0 and low in particles:
                words.append(low)
            elif "'" in tok:
                p1, p2 = tok.split("'", 1)
                words.append((p1.lower() if p1.lower() in ("d", "l") else p1.capitalize()) + "'" + p2.capitalize())
            else:
                words.append(low.capitalize())
        return "".join(words)
    return s


def _split_ged_name(raw: str) -> Tuple[str, str]:
    text = (raw or "").strip()
    m = re.search(r"/([^/]*)/", text)
    if m:
        surname = _normalize_surname(m.group(1).strip())
        given = re.sub(r"\s+", " ", (text[:m.start()] + " " + text[m.end():]).strip())
        return given, surname
    parts = text.split()
    if len(parts) >= 2:
        return " ".join(parts[:-1]), _normalize_surname(parts[-1])
    return text, ""


def _parse_ged_date(raw: str) -> Dict[str, Any]:
    val = (raw or "").strip()
    calendar = gedcom_text_calendar(val)
    if calendar:
        return dict(parse_date(None), orig_text=val, orig_calendar=calendar)
    val = re.sub(r"^@#D[^@]+@\s*", "", val).strip()
    m = re.match(r"^(\d{1,2})\s+([A-Z]{4})\s+(\d{1,2}|[IVX]+)$", val, re.I)
    if m and m.group(2).upper() in _GED_REP_MONTHS:
        val = f"{m.group(1)} {_GED_REP_MONTHS[m.group(2).upper()]} an {m.group(3)}"
    return parse_date(val)


def _resn(val: str) -> Set[str]:
    return {tok.strip().lower() for tok in (val or "").split(",") if tok.strip()}


def _restricts(resn: Set[str]) -> bool:
    return bool(resn - _RESN_EDIT_ONLY)


def _parse_place(raw_plac: str, places: Dict[str, Dict[str, Any]], default_country: str = "FR",
                 kept: FrozenSet[str] = frozenset()) -> Optional[str]:
    """Parse a GEDCOM PLAC string (including Geneanet 5-part French format) into places dict.

    `kept` holds the ids --merge must leave unchanged. Such a place is reused only when it already carries this text
    as its name or an alias; any other text gets a place of its own.
    """
    text = (raw_plac or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return None

    name = parts[0]
    admin_code: Optional[str] = None
    country = default_country
    dept = ""
    region = ""

    if len(parts) >= 2 and _INSEE_RE.match(parts[1]):
        admin_code = parts[1]
        if len(parts) >= 3:
            dept = parts[2]
        if len(parts) >= 4:
            region = parts[3]

    last_folded = fold_ascii(parts[-1])
    if last_folded in _COUNTRY_MAP:
        country = _COUNTRY_MAP[last_folded]

    base_slug = _slugify(name)
    pid = f"pl_{base_slug}"
    if pid in places and admin_code and places[pid].get("admin_code") and places[pid]["admin_code"] != admin_code:
        pid = f"pl_{base_slug}-{admin_code}"
    n = 2
    while kept and pid in places:
        place = places[pid]
        if pid in kept:
            if text in (place.get("name"), *(place.get("aliases") or [])):
                return pid
        elif not (admin_code and place.get("admin_code") and place["admin_code"] != admin_code):
            break   # a place this import added
        pid, n = f"pl_{base_slug}-{n}", n + 1

    if pid not in places:
        entry: Dict[str, Any] = {
            "id": pid,
            "name": name,
            "country": country,
            "lat": None,
            "lon": None,
            "aliases": [text] if text != name else [],
            "jurisdictions": [],
        }
        if admin_code:
            entry["admin_code"] = admin_code
        if dept:
            entry["departement"] = dept
        if region:
            entry["region"] = region
        places[pid] = entry
    else:
        aliases = list(places[pid].get("aliases") or [])
        if text != name and text not in aliases:
            aliases.append(text)
            places[pid]["aliases"] = aliases
        if admin_code and not places[pid].get("admin_code"):
            places[pid]["admin_code"] = admin_code
    return pid


def parse_gedcom(gedcom_path: str) -> Dict[str, Any]:
    """Parse a full GEDCOM 5.5/5.5.1 file into structured individuals and families."""
    from .gedcom_fidelity import import_text   # UTF-16 by byte order mark, else UTF-8, else Latin-1

    with open(gedcom_path, "rb") as f:
        text, _ = import_text(f.read())

    individuals: Dict[str, Dict[str, Any]] = {}
    families: Dict[str, Dict[str, Any]] = {}
    cur_kind: Optional[str] = None
    cur_obj: Optional[Dict[str, Any]] = None
    cur_sub: Optional[Dict[str, Any]] = None
    in_note = False

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue
        m = _GED_LINE_RE.match(line.strip())
        if not m:
            continue
        level = int(m.group(1))
        xref = (m.group(2) or "").strip("@")
        tag = m.group(3)
        val = (m.group(4) or "").strip()

        if level == 0:
            cur_sub = None
            in_note = False
            if tag == "INDI" and xref:
                cur_kind = "INDI"
                cur_obj = {
                    "id": xref,
                    "given_name": "",
                    "surname": "",
                    "sex": "U",
                    "dead_flag": False,
                    "events": [],
                    "occupations": [],
                    "notes": [],
                    "famc": [],
                    "fams": [],
                    "resn": set(),
                }
                individuals[xref] = cur_obj
            elif tag == "FAM" and xref:
                cur_kind = "FAM"
                cur_obj = {
                    "id": xref,
                    "husb": None,
                    "wife": None,
                    "children": [],
                    "events": [],
                    "resn": set(),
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
                cur_sub = None
                in_note = False
                if tag == "NAME" and not cur_obj["given_name"] and not cur_obj["surname"]:
                    g, s = _split_ged_name(val)
                    cur_obj["given_name"] = g
                    cur_obj["surname"] = s
                elif tag == "SEX" and val in ("M", "F"):
                    cur_obj["sex"] = val
                elif tag == "RESN":
                    cur_obj["resn"] |= _resn(val)
                elif tag in ("BIRT", "CHR", "BAPM", "DEAT", "BURI", "RESI"):
                    kind_map = {
                        "BIRT": "birth", "CHR": "baptism", "BAPM": "baptism",
                        "DEAT": "death", "BURI": "burial", "RESI": "residence",
                    }
                    if tag in ("DEAT", "BURI"):
                        cur_obj["dead_flag"] = True
                    cur_sub = {"kind": kind_map[tag], "date": None, "place": None, "note": "", "tag": tag}
                    cur_obj["events"].append(cur_sub)
                elif tag == "OCCU":
                    cur_sub = {"kind": "occupation", "date": None, "place": None, "detail": val, "tag": tag}
                    if val:
                        cur_obj["occupations"].append(val)
                    cur_obj["events"].append(cur_sub)
                elif tag == "NOTE":
                    in_note = True
                    if val:
                        cur_obj["notes"].append(val)
                elif tag == "FAMC" and val:
                    cur_obj["famc"].append(val.strip("@"))
                elif tag == "FAMS" and val:
                    cur_obj["fams"].append(val.strip("@"))
            elif level == 2:
                if in_note and cur_obj["notes"]:
                    if tag == "CONT":
                        cur_obj["notes"][-1] += "\n" + val
                    elif tag == "CONC":
                        cur_obj["notes"][-1] += val
                elif cur_sub is not None:
                    if tag == "DATE" and val:
                        cur_sub["date"] = _parse_ged_date(val)
                    elif tag == "PLAC" and val:
                        cur_sub["place"] = val
                    elif tag == "NOTE" and val:
                        cur_sub["note"] = val
                    elif tag == "RESN":
                        cur_sub["resn"] = _resn(val)
        elif cur_kind == "FAM":
            if level == 1:
                cur_sub = None
                if tag == "HUSB" and val:
                    cur_obj["husb"] = val.strip("@")
                elif tag == "WIFE" and val:
                    cur_obj["wife"] = val.strip("@")
                elif tag == "CHIL" and val:
                    cur_obj["children"].append(val.strip("@"))
                elif tag == "RESN":
                    cur_obj["resn"] |= _resn(val)
                elif tag in ("MARR", "DIV"):
                    cur_sub = {"kind": "marriage" if tag == "MARR" else "divorce", "date": None, "place": None, "tag": tag}
                    cur_obj["events"].append(cur_sub)
            elif level == 2 and cur_sub is not None:
                if tag == "DATE" and val:
                    cur_sub["date"] = _parse_ged_date(val)
                elif tag == "PLAC" and val:
                    cur_sub["place"] = val
                elif tag == "RESN":
                    cur_sub["resn"] = _resn(val)

    return {"individuals": individuals, "families": families}


def _resolve_root_person(
    individuals: Dict[str, Dict[str, Any]],
    families: Dict[str, Dict[str, Any]],
    root_spec: Optional[str],
) -> str:
    if root_spec:
        clean = root_spec.strip().strip("@")
        if clean in individuals:
            return clean
        # Match by folded full name
        target = fold_ascii(clean)
        matches = [
            pid for pid, p in individuals.items()
            if fold_ascii(f"{p['given_name']} {p['surname']}".strip()) == target
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"Multiple persons match --root-person '{root_spec}': {matches}")
        raise ValueError(f"Could not find --root-person '{root_spec}' in GEDCOM")

    # Auto-pick leaf individual with maximum number of ancestors
    parents_of: Dict[str, List[str]] = {}
    for fam in families.values():
        pars = [x for x in (fam.get("husb"), fam.get("wife")) if x and x in individuals]
        for ch in fam.get("children") or []:
            if ch in individuals:
                parents_of.setdefault(ch, []).extend(pars)

    def count_anc(pid: str) -> int:
        seen: Set[str] = set()
        stack = list(parents_of.get(pid, []))
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            stack.extend(parents_of.get(u, []))
        return len(seen)

    best_id = next(iter(individuals))
    best_cnt = -1
    for pid in individuals:
        c = count_anc(pid)
        if c > best_cnt:
            best_cnt = c
            best_id = pid
    return best_id


def _build_auto_lineages(con: Any, root_pid: str) -> List[Dict[str, Any]]:
    """Create colored lineages from great-grandparents (k=8..15) or grandparents (k=4..7)."""
    rows = con.execute(
        """
        SELECT p.id, p.slug, p.surname, pc.primary_kekule
        FROM persons p
        JOIN person_computed pc ON pc.person_id = p.id
        WHERE pc.is_direct_ancestor = 1 AND pc.primary_kekule BETWEEN 4 AND 15
          AND p.privacy = 'default' -- a lineage named after a restricted person would print their surname
        ORDER BY pc.primary_kekule
        """
    ).fetchall()
    by_k = {int(r["primary_kekule"]): dict(r) for r in rows}
    # Prefer 8 great-grandparents if at least 4 exist, else 4 grandparents
    k_range = range(8, 16) if sum(1 for k in range(8, 16) if k in by_k) >= 4 else range(4, 8)
    lineages: List[Dict[str, Any]] = []
    used_slugs: Set[str] = set()
    for idx, k in enumerate(k_range):
        if k not in by_k:
            continue
        anc = by_k[k]
        sur = str(anc.get("surname") or anc["id"]).strip()
        slug = _slugify(sur)
        if slug in used_slugs:
            slug = f"{slug}-{k}"
        used_slugs.add(slug)
        # Side: paternal if binary representation of k starts with '10', maternal if '11'
        side = "paternal" if bin(k).startswith("0b10") else "maternal"
        lineages.append({
            "slug": slug,
            "name": sur,
            "anchor_person_id": str(anc["id"]),
            "legacy_k": k,
            "side": side,
            "color": _LINEAGE_COLORS[idx % len(_LINEAGE_COLORS)],
            "desc": "",
            "forms": [sur],
        })
    return lineages


def import_gedcom_to_workspace(
    gedcom_path: str,
    workspace_root: str,
    *,
    root_person: Optional[str] = None,
    confidence: str = "mh",
    auto_lineages: bool = True,
    replace_existing: bool = True,
    approved_media: Optional[List[Dict[str, Any]]] = None,
    extra_media: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Import a GEDCOM 5.5/5.5.1 tree, a folder holding one, or a ZIP of one, into an initialized workspace.

    Sources, citations, shared notes and approved media come in as gedcom_fidelity plans them; the result's
    `fidelity` key reports what was kept, skipped and flagged. `approved_media` and `extra_media` list files by
    their path in the package with `rights`; only `"permitted"` copies a file in.
    """
    import shutil
    import tempfile

    from .gedcom_fidelity import plan_import
    from .gedcom_package import open_package

    tmp = tempfile.mkdtemp(prefix="gedcom-import-")
    try:
        package = open_package(gedcom_path, tmp, max_input_bytes=None)
        if package.refusals:
            first = package.refusals[0]
            raise ValueError(f"{first.code}: {first.message} {first.correction}".strip())
        fidelity, plan = plan_import(package, profile="local", approved_media=approved_media,
                                     extra_media=extra_media)
        if not CanonicalStore(workspace_root).load_project():
            raise FileNotFoundError(f"Missing project.json in {workspace_root} — run `engine init` first.")
        with workspace_lock(workspace_root):   # held from the first read, so --merge adds to what is there now
            result = _import_tree(package.gedcom_path, workspace_root, root_person=root_person, confidence=confidence,
                                  auto_lineages=auto_lineages, replace_existing=replace_existing, plan=plan)
        result["gedcom_path"] = os.path.abspath(gedcom_path)
        result["fidelity"] = fidelity
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _normalized_person_name(person: Dict[str, Any]) -> str:
    given = str(person.get("given_name") or "").strip()
    surname = str(person.get("surname") or "").strip()
    full = f"{given} {surname}".strip() or str(person.get("full_name") or "").strip()
    return " ".join(full.split()).casefold()


def _is_masked_person(person: Dict[str, Any]) -> bool:
    return _normalized_person_name(person) in ALL_MASKED_NAMES


def _workspace_has_real_people(workspace_root: str) -> bool:
    """True when the workspace already holds people beyond an empty or newly initialized stub."""
    rel_dir = os.path.join(workspace_root, "data", "relationships")
    if os.path.isdir(rel_dir):
        for fn in os.listdir(rel_dir):
            if fn.endswith(".json") and (read_json(os.path.join(rel_dir, fn), {}) or {}):
                return True
    persons: Dict[str, Dict[str, Any]] = {}
    per_dir = os.path.join(workspace_root, "data", "persons")
    if os.path.isdir(per_dir):
        for fn in os.listdir(per_dir):
            if fn.endswith(".json"):
                persons.update(read_json(os.path.join(per_dir, fn), {}) or {})
    if not persons:
        return False
    if len(persons) > 1:
        return True
    only = next(iter(persons.values()))
    is_init_stub = (
        only.get("id") == "I1"
        and only.get("legacy_ids") == ["k:1"]
        and not only.get("notes")
        and not only.get("external_ids")
    )
    return not is_init_stub


def _import_tree(
    gedcom_path: str,
    workspace_root: str,
    *,
    root_person: Optional[str],
    confidence: str,
    auto_lineages: bool,
    replace_existing: bool,
    plan: Any,
) -> Dict[str, Any]:
    """Import one decoded tree, writing what `plan` (gedcom_fidelity.Plan) decided for its sources and media.

    The caller holds the workspace lock.
    """
    parsed = parse_gedcom(gedcom_path)
    indis = parsed["individuals"]
    fams = parsed["families"]
    if not indis:
        raise ValueError(f"No individuals found in GEDCOM: {gedcom_path}")

    store = CanonicalStore(workspace_root)
    proj = store.load_project()

    locale = str(proj.get("locale") or "en")
    default_country = {"fr": "FR", "cs": "CZ"}.get(locale, "US")
    keep_root = not replace_existing and bool(proj.get("root_person_id"))
    if keep_root and root_person:
        raise ValueError(f"--merge keeps the project's root person {proj['root_person_id']}. "
                         "Import again without --root-person.")
    chosen_root = proj["root_person_id"] if keep_root else _resolve_root_person(indis, fams, root_person)

    # What --merge adds to; a plain import replaces it and starts from nothing.
    existing = _Existing() if replace_existing else _read_existing(store)
    places = {} if replace_existing else (read_json(store.places_path(), {}) or {})
    kept_places = frozenset(places)
    persons_by_shard: Dict[str, Dict[str, Dict[str, Any]]] = {}
    rels_by_shard: Dict[str, Dict[str, Dict[str, Any]]] = {}
    events_by_shard: Dict[str, Dict[str, Dict[str, Any]]] = {}

    used_slugs: Set[str] = set(existing.tokens)
    ev_seq = 0
    rel_count = 0
    restricted_count = 0
    # Messages name GEDCOM ids and tags only, never the withheld facts.
    privacy_warnings: List[str] = []
    person_objs: Dict[str, Dict[str, Any]] = {}
    # Kinds of left-out events per person: a marker without a value, so books show no estimate in their place.
    restricted_kinds: Dict[str, Set[str]] = {}

    for pid, ind in indis.items():
        by = None
        for ev in ind["events"]:
            if (ev["kind"] in ("birth", "baptism") and ev.get("date") and ev["date"].get("year")
                    and not _restricts(ev.get("resn") or set())):
                by = ev["date"]["year"]
                break
        full_name = f"{ind['given_name']} {ind['surname']}".strip() or pid
        base_slug = _slugify(f"{full_name} {by}" if by else full_name)
        slug = base_slug
        n = 2
        while slug in used_slugs:
            slug = f"{base_slug}-{n}"
            n += 1
        used_slugs.add(slug)

        person_obj: Dict[str, Any] = {
            "id": pid,
            "slug": slug,
            "given_name": ind["given_name"],
            "surname": ind["surname"],
            "sex": ind["sex"],
            "legacy_ids": [],
            "name_variants": [],
            "external_ids": {},
            "notes": "\n\n".join(plan.notes(ind["notes"])).strip(),
        }
        if not ind["given_name"] and not ind["surname"]:
            person_obj["name_status"] = {"kind": "unknown"}
        if ind["dead_flag"]:
            person_obj["living_override"] = False
        norm_name = _normalized_person_name(ind)
        if norm_name in LIVING_MASKED_NAMES and not ind["dead_flag"]:
            person_obj["living_override"] = True
        if _restricts(ind["resn"]):
            # Kept apart from living_override: a restriction holds whether the person is living or not.
            person_obj["privacy"] = "restricted"
            restricted_count += 1
            privacy_warnings.append(f"{pid}: individual privacy restriction kept; books withhold this person.")
        elif norm_name in PROTECTED_MASKED_NAMES:
            person_obj["privacy"] = "restricted"
            restricted_count += 1
        elif ind["resn"]:
            privacy_warnings.append(f"{pid}: RESN {', '.join(sorted(ind['resn']))} is an edit lock, not a privacy "
                                    "restriction; imported without one.")
        persons_by_shard.setdefault(store.person_shard_path(pid), {})[pid] = person_obj
        person_objs[pid] = person_obj

        for ev_index, ev in enumerate(ind["events"]):
            has_date = bool(ev.get("date") and (ev["date"].get("year") or ev["date"].get("orig_text")))
            has_place = bool(ev.get("place"))
            has_detail = bool(ev.get("detail"))
            # Checked before the empty-event test: a source may mask a restricted event's values entirely.
            if _restricts(ev.get("resn") or set()):
                privacy_warnings.append(f"{pid}: restricted {ev['tag']} event left out; event-level restrictions "
                                        "are not supported.")
                restricted_kinds.setdefault(pid, set()).add(ev["kind"])
                continue
            if not (has_date or has_place or has_detail):
                continue
            ev_seq += 1
            ev_id = f"ev_ged_{existing.last_event + ev_seq:06d}"
            place_id = _parse_place(ev.get("place") or "", places, default_country, kept_places) if has_place else None
            date_obj = ev.get("date") or {
                "iso": None, "year": None, "month": None, "day": None,
                "precision": "unknown", "orig_calendar": "gregorian", "orig_text": "",
            }
            ev_obj: Dict[str, Any] = {
                "id": ev_id,
                "kind": ev["kind"],
                "date": date_obj,
                "place_id": place_id,
                "address_id": None,
                "detail": str(ev.get("detail") or plan.note_text(ev.get("note")) or "").strip(),
                "participants": [{"person_id": pid, "role": "principal"}],
                "evidence": plan.evidence("INDI", pid, ev_index, confidence),
                "status": "accepted",
            }
            events_by_shard.setdefault(store.event_shard_path(ev_obj, plan.record_volume), {})[ev_id] = ev_obj

    seen_rels: Set[str] = set()
    for fid, fam in fams.items():
        husb = fam.get("husb") if fam.get("husb") in indis else None
        wife = fam.get("wife") if fam.get("wife") in indis else None
        if husb and wife:
            rid = f"rel_couple_{husb}_{wife}"
            if rid not in seen_rels:
                seen_rels.add(rid)
                rel_count += 1
                rels_by_shard.setdefault(store.relationship_shard_path(rid), {})[rid] = {
                    "id": rid,
                    "kind": "couple",
                    "from_person_id": husb,
                    "to_person_id": wife,
                    "role": "marriage",
                    "evidence": [{"record_id": None, "confidence": confidence}],
                    "status": "accepted",
                }
        for ch in fam.get("children") or []:
            if ch not in indis:
                continue
            if husb:
                rid = f"rel_pc_{husb}_{ch}_father"
                if rid not in seen_rels:
                    seen_rels.add(rid)
                    rel_count += 1
                    rels_by_shard.setdefault(store.relationship_shard_path(rid), {})[rid] = {
                        "id": rid,
                        "kind": "parent_child",
                        "from_person_id": husb,
                        "to_person_id": ch,
                        "role": "father",
                        "evidence": [{"record_id": None, "confidence": confidence}],
                        "status": "accepted",
                    }
            if wife:
                rid = f"rel_pc_{wife}_{ch}_mother"
                if rid not in seen_rels:
                    seen_rels.add(rid)
                    rel_count += 1
                    rels_by_shard.setdefault(store.relationship_shard_path(rid), {})[rid] = {
                        "id": rid,
                        "kind": "parent_child",
                        "from_person_id": wife,
                        "to_person_id": ch,
                        "role": "mother",
                        "evidence": [{"record_id": None, "confidence": confidence}],
                        "status": "accepted",
                    }

        for ev_index, ev in enumerate(fam.get("events") or []):
            if _restricts(fam["resn"] | (ev.get("resn") or set())):
                privacy_warnings.append(f"{fid}: restricted {ev['tag']} event left out; family-level restrictions "
                                        "are not supported.")
                for spouse in (x for x in (husb, wife) if x):
                    restricted_kinds.setdefault(spouse, set()).add(ev["kind"])
                continue
            has_date = bool(ev.get("date") and (ev["date"].get("year") or ev["date"].get("orig_text")))
            has_place = bool(ev.get("place"))
            if not (has_date or has_place):
                continue
            if not (husb and wife):
                continue
            ev_seq += 1
            ev_id = f"ev_ged_{existing.last_event + ev_seq:06d}"
            place_id = _parse_place(ev.get("place") or "", places, default_country, kept_places) if has_place else None
            date_obj = ev.get("date") or {
                "iso": None, "year": None, "month": None, "day": None,
                "precision": "unknown", "orig_calendar": "gregorian", "orig_text": "",
            }
            participants = (
                [{"person_id": husb, "role": "groom"}, {"person_id": wife, "role": "bride"}]
                if ev["kind"] == "marriage"
                else [{"person_id": husb, "role": "spouse"}, {"person_id": wife, "role": "spouse"}]
            )
            ev_obj = {
                "id": ev_id,
                "kind": ev["kind"],
                "date": date_obj,
                "place_id": place_id,
                "address_id": None,
                "detail": "",
                "participants": participants,
                "evidence": plan.evidence("FAM", fid, ev_index, confidence),
                "status": "accepted",
            }
            events_by_shard.setdefault(store.event_shard_path(ev_obj, plan.record_volume), {})[ev_id] = ev_obj

    for pid, kinds in restricted_kinds.items():
        person_objs[pid]["restricted_events"] = sorted(kinds)

    has_masked_entries = any(_is_masked_person(ind) for ind in indis.values())

    if has_masked_entries and _workspace_has_real_people(workspace_root):
        raise ValueError(
            "Refusing to import a masked GEDCOM export into an existing workspace: real names and "
            "events of living or protected persons would be lost or duplicated. Export with --profile full "
            "or import into a new workspace."
        )
    if not replace_existing:
        _refuse_planned_collisions(store, workspace_root, plan, existing, person_objs, seen_rels)

    with _undo_on_failure(store, workspace_root):
        if replace_existing:
            for rel_dir in ("data/persons", "data/relationships", "data/events/unlinked"):
                abs_dir = os.path.join(workspace_root, *rel_dir.split("/"))
                if os.path.isdir(abs_dir):
                    for fn in os.listdir(abs_dir):
                        if fn.endswith(".json"):
                            os.unlink(os.path.join(abs_dir, fn))
            _remove_earlier_import(store, workspace_root)

        for shards in (persons_by_shard, rels_by_shard, events_by_shard):
            for path, shard in shards.items():
                if replace_existing:
                    write_json_atomic(path, shard)
                else:
                    store.upsert_sharded_dict(path, shard)
        write_json_atomic(store.places_path(), places)
        _write_planned_sources(store, workspace_root, plan, replace_existing)

        if not keep_root:
            proj["root_person_id"] = chosen_root
            store.save_project(proj)

        db_path = default_db_path(workspace_root)
        sync_db(workspace_root, db_path=db_path, force=True)

        con = connect_db(db_path, read_only=False)
        try:
            if auto_lineages and not keep_root and not proj.get("lineages"):
                proj["lineages"] = _build_auto_lineages(con, chosen_root)
                store.save_project(proj)
        finally:
            con.close()

        sync_db(workspace_root, db_path=db_path)

        con2 = connect_db(db_path, read_only=False)
        try:
            reasoner = run_reasoner(con2, write_results=True, only_main_component=True)
            stats = dict(
                con2.execute(
                    """
                    SELECT
                      COUNT(*) AS persons,
                      SUM(CASE WHEN in_main_component = 1 THEN 1 ELSE 0 END) AS main_component,
                      SUM(CASE WHEN is_direct_ancestor = 1 THEN 1 ELSE 0 END) AS direct_ancestors,
                      SUM(CASE WHEN is_living = 1 THEN 1 ELSE 0 END) AS living,
                      SUM(CASE WHEN est_birth_min IS NOT NULL OR est_birth_max IS NOT NULL THEN 1 ELSE 0 END) AS inferred_windows
                    FROM person_computed
                    """
                ).fetchone()
            )
        finally:
            con2.close()

    root_obj = person_objs.get(chosen_root) or existing.persons.get(chosen_root) or {}
    return {
        "gedcom_path": os.path.abspath(gedcom_path),
        "workspace": os.path.abspath(workspace_root),
        "root_person_id": chosen_root,
        "root_name": f"{root_obj.get('given_name') or ''} {root_obj.get('surname') or ''}".strip(),
        "counts": {
            "persons": len(indis),
            "relationships": rel_count,
            "events": ev_seq,
            "places": len(places),
            "lineages": len(proj.get("lineages") or []),
            "main_component": int(stats["main_component"] or 0),
            "direct_ancestors": int(stats["direct_ancestors"] or 0),
            "living": int(stats["living"] or 0),
            "inferred_windows": int(stats["inferred_windows"] or 0),
            "restricted": restricted_count,
        },
        "privacy_warnings": privacy_warnings,
        "reasoner": {
            "hard": reasoner["hard_count"],
            "soft": reasoner["soft_count"],
            "info": reasoner["info_count"],
            "hard_sample": reasoner["hard"][:10],
            "soft_sample": reasoner["soft"][:10],
        },
    }


# --- Sources, citations and media planned by gedcom_fidelity -----------------------------------------------

_IMPORTED = "ged_"   # every volume, record, event file and document an import writes starts with this


_EVENT_ID_RE = re.compile(r"^ev_ged_(\d+)$")


@dataclass
class _Existing:
    """What a workspace already holds, as far as --merge must not collide with it."""
    persons: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    relationships: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    tokens: Set[str] = field(default_factory=set)       # ids, slugs and legacy ids: each opens one person's page
    referenced: Set[str] = field(default_factory=set)   # person ids used by relationships, events or record links
    last_event: int = 0                                 # highest number in an ev_ged_ id


def _read_existing(store: CanonicalStore) -> _Existing:
    out = _Existing()
    events: Dict[str, Dict[str, Any]] = {}
    by_kind = {"persons": out.persons, "relationships": out.relationships, "events": events}
    for _, path, kind in store.iter_canonical_files():
        if kind in by_kind:   # every shard, since an entry may sit in another shard than its id gives
            by_kind[kind].update(read_json(path, {}) or {})
    for pid, person in out.persons.items():
        names = [str(t) for t in (pid, person.get("slug"), *(person.get("legacy_ids") or [])) if t]
        out.tokens.update(names)
        out.tokens.update(t.strip("@") for t in names)   # the website opens a legacy id `@I1@` as `I1` too
    for rel in out.relationships.values():
        out.referenced.update((rel.get("from_person_id"), rel.get("to_person_id")))
    for eid, event in events.items():
        out.referenced.update(part.get("person_id") for part in event.get("participants") or [])
        m = _EVENT_ID_RE.match(eid)
        if m:
            out.last_event = max(out.last_event, int(m.group(1)))
    out.referenced.update(row.get("person_id") for row in read_json(store.legacy_record_links_path(), []) or [])
    return out


@contextlib.contextmanager
def _undo_on_failure(store: CanonicalStore, workspace_root: str) -> Iterator[None]:
    """Put back every file an import writes or removes when the block fails, and rebuild the database from them."""
    import shutil
    import tempfile

    from .layout import folder

    root = os.path.abspath(workspace_root)
    doc_dir = folder(root, "documents")
    db_path = default_db_path(workspace_root)
    had_db = os.path.exists(db_path)

    def files() -> List[str]:
        found = [p for p in (store.project_path, store.volumes_path(), store.places_path(), store.documents_path(),
                             store.legacy_record_links_path(), _report_path(workspace_root)) if os.path.isfile(p)]
        for name in ("persons", "relationships", "events", "records"):
            for dirpath, _, names in os.walk(os.path.join(store.data_dir, name)):
                found.extend(os.path.join(dirpath, fn) for fn in names)
        if os.path.isdir(doc_dir):
            found.extend(os.path.join(doc_dir, fn) for fn in os.listdir(doc_dir) if fn.startswith(_IMPORTED))
        return found

    # In the workspace's work folder: moving the copies back then needs no free disk space.
    backup = tempfile.mkdtemp(prefix="gedcom-import-undo-", dir=store.work_dir)
    saved: Dict[str, str] = {}
    try:
        for path in files():
            copy = os.path.join(backup, os.path.relpath(path, root))
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            shutil.copy2(path, copy)
            saved[path] = copy
    except BaseException:
        shutil.rmtree(backup, ignore_errors=True)
        raise
    try:
        yield
    except BaseException as exc:
        try:
            for path in files():
                if path not in saved:
                    os.unlink(path)
            for path, copy in saved.items():
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.replace(copy, path)
        except OSError as undo_exc:
            raise RuntimeError(f"The import failed ({exc}) and undoing it failed too ({undo_exc}). "
                               f"Copy the files left in {backup} back into the workspace.") from exc
        shutil.rmtree(backup, ignore_errors=True)
        if had_db:
            try:
                sync_db(workspace_root, db_path=db_path, force=True)
            except Exception as db_exc:
                raise RuntimeError(f"The import failed ({exc}). The workspace's files are back as they were, but "
                                   f"rebuilding the database failed ({db_exc}): run `sync`.") from exc
        else:
            for ext in ("", "-wal", "-shm"):
                with contextlib.suppress(OSError):
                    os.unlink(db_path + ext)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def _remove_earlier_import(store: CanonicalStore, workspace_root: str) -> None:
    """Remove what an earlier GEDCOM import wrote, and nothing else."""
    from .layout import folder

    volumes = read_json(store.volumes_path(), {}) or {}
    kept = {k: v for k, v in volumes.items() if not k.startswith(_IMPORTED)}
    if kept != volumes:
        write_json_atomic(store.volumes_path(), kept)
    for rel_dir in ("data/records", "data/events/by-volume"):
        abs_dir = os.path.join(workspace_root, *rel_dir.split("/"))
        if os.path.isdir(abs_dir):
            for fn in os.listdir(abs_dir):
                if fn.startswith(_IMPORTED) and fn.endswith(".json"):
                    os.unlink(os.path.join(abs_dir, fn))
    links = read_json(store.legacy_record_links_path(), []) or []
    kept_links = [row for row in links if row.get("origin") != "gedcom"]
    if kept_links != links:
        write_json_atomic(store.legacy_record_links_path(), kept_links)
    docs = read_json(store.documents_path(), {}) or {}
    if isinstance(docs, dict):
        kept_docs = {k: v for k, v in docs.items() if not k.startswith(_IMPORTED)}
        if kept_docs != docs:
            write_json_atomic(store.documents_path(), kept_docs)
    doc_dir = folder(workspace_root, "documents")
    if os.path.isdir(doc_dir):
        for fn in os.listdir(doc_dir):
            if fn.startswith(_IMPORTED):
                os.unlink(os.path.join(doc_dir, fn))


def _refuse_planned_collisions(store: CanonicalStore, workspace_root: str, plan: Any, existing: _Existing,
                               person_ids: Iterable[str], rel_ids: Iterable[str]) -> None:
    """With --merge, refuse an import whose people, relationships, volumes, record files or documents already exist."""
    from .layout import folder

    clash = sorted(set(plan.volumes) & set(read_json(store.volumes_path(), {}) or {}))
    clash += sorted(v for v in {r["volume_id"] for r in plan.records.values()}
                    if os.path.exists(store.record_shard_path(v)) and v not in clash)
    docs = read_json(store.documents_path(), {}) or {}
    doc_dir = folder(workspace_root, "documents")
    clash += [d["id"] for d in plan.documents
              if (isinstance(docs, dict) and d["id"] in docs) or os.path.exists(os.path.join(doc_dir, d["id"] + d["ext"]))]
    people = sorted(set(person_ids) & existing.tokens)
    missing = sorted(set(person_ids) & existing.referenced - existing.tokens)
    rels = sorted(set(rel_ids) & set(existing.relationships))
    problems = []
    if people:
        problems.append(f"Person IDs already in use: {', '.join(people)}.")
    if missing:
        problems.append("Person IDs that existing relationships, events or record links use for someone missing from "
                        f"the workspace: {', '.join(missing)}.")
    if rels:
        problems.append(f"Relationship IDs already in use: {', '.join(rels)}.")
    if clash:
        problems.append(f"Material from an earlier GEDCOM import exists: {', '.join(clash[:5])}. "
                        "These IDs come from the file name.")
    if problems:
        raise ValueError("Nothing was imported. " + " ".join(problems) + " Change them in the GEDCOM file, or import "
                         "without --merge to replace the workspace's people, relationships and events.")


def _report_path(workspace_root: str) -> str:
    return os.path.join(os.path.abspath(workspace_root), "data", "gedcom-import.json")


def _write_planned_sources(store: CanonicalStore, workspace_root: str, plan: Any, replace_existing: bool) -> None:
    """Write the planned volumes, cited records, person links, documents and the import report."""
    import shutil

    from .layout import folder

    volumes = read_json(store.volumes_path(), {}) or {}
    if plan.volumes:
        volumes.update(plan.volumes)
        write_json_atomic(store.volumes_path(), volumes)
    by_volume: Dict[str, Dict[str, Any]] = {}
    for rid, rec in plan.records.items():
        by_volume.setdefault(rec["volume_id"], {})[rid] = rec
    for vid, shard in by_volume.items():
        write_json_atomic(store.record_shard_path(vid), shard)
    if plan.person_links:
        links = read_json(store.legacy_record_links_path(), []) or []
        links.extend(row for row in plan.person_links if row not in links)
        write_json_atomic(store.legacy_record_links_path(), links)
    if plan.documents:
        docs = read_json(store.documents_path(), {}) or {}
        doc_dir = folder(workspace_root, "documents")
        os.makedirs(doc_dir, exist_ok=True)
        for doc in plan.documents:
            shutil.copyfile(doc["source"], os.path.join(doc_dir, doc["id"] + doc["ext"]))   # unchanged copy
            docs[doc["id"]] = doc["entry"]
        write_json_atomic(store.documents_path(), docs)
    report = plan.report
    earlier = None if replace_existing else read_json(_report_path(workspace_root))
    if earlier:   # the people that report describes are still here
        report = {**report, "earlier": [{k: v for k, v in earlier.items() if k != "earlier"},
                                        *(earlier.get("earlier") or [])]}
    write_json_atomic(_report_path(workspace_root), report)
