"""Deterministic v1 migration from legacy rodokmen files to canonical genealogy-engine layout.

NEVER mutates the source workspace. Always writes into a clean target directory (e.g. work/v1_test/)
so full parity verification and reasoner audits can run safely before any live cutover.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from .core.calendars import fold_ascii, parse_date
from .core.side_links import explicit_person_gids, link_side_notes
from .core.db import connect_db, default_db_path, sync_db
from .core.reasoner import run_reasoner
from .core.history import migrate_history_rows
from .core.storage import (
    CanonicalStore,
    append_jsonl,
    bucket_for_id,
    read_json,
    read_jsonl,
    safe_filename,
    write_json_atomic,
)

RECORD_KIND_MAP = {
    "N": "baptism",
    "O": "marriage",
    "Z": "death",
    "S": "census",
    "I": "index",
    "J": "other",
}

EVENT_KIND_MAP = {
    "narozeni": "birth",
    "krest": "baptism",
    "snatek": "marriage",
    "umrti": "death",
    "pohreb": "burial",
    "bydliste": "residence",
    "povolani": "occupation",
    "scitani": "census",
}

CONF_MAP = {
    "doc": "doc",
    "prob": "prob",
    "fam": "fam",
    "mh": "mh",
    "unk": "unk",
    "strom": "mh",
    "gedcom": "mh",
    "osoby_f": "doc",
    "SIDE": "doc",
}


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold_ascii(text)).strip("-") or "x"


def preserve_legacy_vital(event, source, pid, strong_vitals):
    """Keep the tree's vital event as superseded when a stronger fact exists."""
    result = dict(event)
    if source == 'gedcom' and event['kind'] in ('birth', 'baptism', 'marriage', 'death', 'burial') and strong_vitals.get((pid, event['kind'])):
        result['status'] = 'superseded'
    return result


def legacy_marriage_dates(people, gid_to_pid):
    """Preserve legacy dates for coverage without creating canonical events."""
    dates = {}
    for person in people.values():
        a = gid_to_pid.get(person.get("gid"))
        for spouse in person.get("spouses", []):
            b = gid_to_pid.get(people.get(spouse.get("id"), {}).get("gid"))
            date = parse_date(spouse.get("marr") or "")
            if not a or not b or a == b or not date.get("year"):
                continue
            dates.setdefault(a, {})[b] = spouse["marr"]
            dates.setdefault(b, {})[a] = spouse["marr"]
    return dates


def _legacy_pid_slug(pid: Any, full_name: str, pid_to_entry: Dict[str, Tuple[str, str]]) -> Optional[str]:
    """Old site's slug for this databaze pid, only when that relative has the same name.

    databaze.sqlite numbers pids by position, so a site.json built before new persons were added maps
    a pid to somebody else (e.g. p2760 reused after a merge/split).
    """
    entry = pid_to_entry.get(str(pid)) if pid else None
    if not entry:
        return None
    slug, name = entry
    return slug if _slugify(name) == _slugify(full_name) else None


_OTHER_RECORD_RE = re.compile(
    r"\b(?:podle|v|pri|ze?)\s+(?:krtu|krestu|oddavek|snatku|umrti|umrtnim|umrtniho|pohrbu|zapisu)\b"
)


_RELATIVE_RE = re.compile(
    r"\b(?:vnu|syn|dcer|manzel|otc|otec|matk|bratr|sestr|zet|snach|tchan|tchyn|dit|det|vdov|neter|svagr)"
)


def _bio_fact_role(text: str) -> str:
    """Role of a person in a fact from osoby.py. A fact read from a relative's later record ("podle křtu
    vnučky 1866", "v úmrtním zápisu manželky") only mentions them, often after their death. The person's
    own record ("30 let při sňatku 1860", "svědek při sňatku") stays principal."""
    folded = fold_ascii(text or "")
    if _OTHER_RECORD_RE.search(folded) and _RELATIVE_RE.search(folded):
        return "mentioned"
    return "principal"


def _clean_gid(gid: str) -> str:
    """Normalize GEDCOM '@I500015@' -> 'I500015' (preserving legacy '@I500015@' in legacy_ids)."""
    return gid.strip("@") if gid.startswith("@") and gid.endswith("@") else gid


def _exec_py(path: str) -> Dict[str, Any]:
    ns: Dict[str, Any] = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            exec(compile(f.read(), path, "exec"), ns)
    return ns


def _detect_country(place_name: str, place_entry: Dict[str, Any]) -> str:
    osm = fold_ascii(place_entry.get("osm") or place_entry.get("dotaz") or "")
    if any(k in osm for k in ("osterreich", "austria", "rakousk", "niederosterreich", "wien")):
        return "AT"
    if any(k in osm for k in ("france", "francie")):
        return "FR"
    if any(k in osm for k in ("united states", "iowa", "usa", "illinois", "nebraska", "wisconsin")):
        return "US"
    if any(k in osm for k in ("deutschland", "germany", "nemeck", "bayern", "sachsen")):
        return "DE"
    return "CZ"


def _merge_research_source(sources, source_id, source):
    entry = sources.setdefault(source_id, {
        "id": source_id, "name": source.get("nazev") or source_id,
        "kind": source.get("druh") or "", "url": source.get("odkaz") or "",
        "internal": source.get("interni") or {},
    })
    entry["contacts"] = source.get("kontakty") or []


def migrate_workspace(src_root: str, dst_root: str) -> Dict[str, Any]:
    """Deterministically migrate legacy project at `src_root` into canonical layout at `dst_root`."""
    src_root = os.path.abspath(src_root)
    dst_root = os.path.abspath(dst_root)
    if src_root == dst_root:
        raise ValueError("Refusing in-place migration: dst_root must differ from src_root")

    src_data = os.path.join(src_root, "data")
    tools_dir = os.path.join(src_root, "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)

    import databaze as legacy_db  # type: ignore

    os.makedirs(dst_root, exist_ok=True)
    store = CanonicalStore(dst_root)
    import shutil
    for stale_sub in ("persons", "relationships", "events", "records"):
        stale_dir = os.path.join(store.data_dir, stale_sub)
        if os.path.isdir(stale_dir):
            shutil.rmtree(stale_dir)

    # Load legacy raw files
    web_cfg = read_json(os.path.join(src_data, "web.json"), {})
    people_module = _exec_py(os.path.join(src_data, "osoby.py"))
    houses_module = _exec_py(os.path.join(src_data, "domy.py"))
    volumes_raw = read_json(os.path.join(src_data, "svazky.json"), {})
    records_raw = read_json(os.path.join(src_data, "zaznamy.json"), [])
    transcriptions_raw = read_json(os.path.join(src_data, "prepisy.json"), {})
    highlights_raw = read_json(os.path.join(src_data, "zvyrazneni.json"), {})
    places_raw = read_json(os.path.join(src_data, "mista.json"), {})
    parishes_raw = read_json(os.path.join(src_data, "fary.json"), {})
    branches_raw = read_json(os.path.join(src_data, "vetve.json"), {})
    branch_redirects = read_json(os.path.join(src_data, "vetve_presmerovani.json"), {})
    fs_raw = read_json(os.path.join(src_data, "familysearch.json"), {})
    searches_raw = read_json(os.path.join(src_data, "hledani.json"), [])
    history_events = read_json(os.path.join(src_data, "udalosti.json"), [])
    site_json = read_json(os.path.join(src_root, "web", "src", "data", "site.json"), {})
    site_lines: Dict[str, Dict[str, Any]] = site_json.get("lines") or {}
    site_k_to_slug: Dict[int, str] = {
        int(v["k"]): slug for slug, v in (site_json.get("people") or {}).items()
        if isinstance(v, dict) and v.get("k") is not None
    }
    site_pid_to_slug: Dict[str, Tuple[str, str]] = {
        str(v["id"]): (slug, str(v.get("name") or "")) for slug, v in (site_json.get("relatives") or {}).items()
        if isinstance(v, dict) and v.get("id")
    }
    vr_json = read_json(os.path.join(src_root, "web", "public", "velka-rodina.json"), {})
    vr_gid_to_slug: Dict[str, str] = {
        str(v["gid"]): str(v["page"])
        for v in (vr_json.get("people") or {}).values()
        if isinstance(v, dict) and v.get("gid") and v.get("page")
    }
    site_houses: Dict[str, Dict[str, Any]] = site_json.get("houses") or {}
    site_branches: Dict[str, Dict[str, Any]] = site_json.get("branchPages") or {}
    site_gid_to_slug: Dict[str, str] = {}
    for _bid, _bp in site_branches.items():
        if not isinstance(_bp, dict):
            continue
        for _pslug, _pinfo in (_bp.get("persons") or {}).items():
            if isinstance(_pinfo, dict) and _pinfo.get("id"):
                site_gid_to_slug.setdefault(str(_pinfo["id"]), str(_pslug))

    P_dict: Dict[int, Dict[str, Any]] = people_module.get("P", {})
    LINES_dict: Dict[int, Any] = people_module.get("LINES", {})
    SAME_dict: Dict[int, int] = {int(k): int(v) for k, v in (people_module.get("SAME") or {}).items()}
    SIDE_list: List[Dict[str, Any]] = people_module.get("SIDE", [])
    hypotheses_list: List[Dict[str, Any]] = people_module.get("HYPOTEZY", [])
    side_by_k: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for card_index, s_item in enumerate(SIDE_list):
        if isinstance(s_item, dict) and s_item.get("k") is not None:
            side_by_k[int(s_item["k"])].append({
                "poradi": card_index,  # same index as databaze.sqlite side.poradi
                "name": s_item.get("n") or "",
                "text": s_item.get("t") or "",
                "st": s_item.get("st") or "doc",
                "records": list(s_item.get("r") or []),
            })

    # Open legacy databaze.sqlite (builds/refreshes automatically if needed)
    con_old = legacy_db.otevri(rejstrik=False)
    try:
        old_persons = [dict(r) for r in con_old.execute("SELECT * FROM osoby")]
        old_aliases = [dict(r) for r in con_old.execute("SELECT * FROM aliasy")]
        old_parents = [dict(r) for r in con_old.execute("SELECT * FROM rodice")]
        old_families = [dict(r) for r in con_old.execute("SELECT * FROM rodiny")]
        old_spouses = [dict(r) for r in con_old.execute("SELECT * FROM manzele")]
        old_events = [dict(r) for r in con_old.execute("SELECT * FROM udalosti")]
        old_source_events = [dict(r) for r in con_old.execute("SELECT * FROM udalosti_pramenu")]
        old_person_records = [dict(r) for r in con_old.execute("SELECT * FROM zaznamy_osob")]
        old_research_sources = [dict(r) for r in con_old.execute("SELECT * FROM evidence_zdroje")]
        old_research_items = [dict(r) for r in con_old.execute("SELECT * FROM evidence_polozky")]
        old_research_item_persons = [dict(r) for r in con_old.execute("SELECT * FROM evidence_polozky_osoby")]
        old_research_requests = [dict(r) for r in con_old.execute("SELECT * FROM evidence_zadosti")]
        old_research_events = [dict(r) for r in con_old.execute("SELECT * FROM evidence_udalosti")]
        old_research_event_items = [dict(r) for r in con_old.execute("SELECT * FROM evidence_udalosti_polozky")]
        old_side_persons = [dict(r) for r in con_old.execute("SELECT * FROM side_osoby ORDER BY poradi, rowid")]
        old_coverage_records = legacy_db.zapisy_podle_osob(con_old)
        legacy_people = legacy_db.osoby_velke_rodiny(con_old)
        old_history = [dict(r) for r in con_old.execute("SELECT * FROM badani ORDER BY poradi")]
        old_history_links = [dict(r) for r in con_old.execute("SELECT * FROM badani_osoby")]
    finally:
        con_old.close()

    # Build canonical ID map
    gid_to_pid: Dict[str, str] = {}
    k_to_pid: Dict[int, str] = {}
    aliases_by_kept: Dict[str, List[str]] = defaultdict(list)
    for row in old_persons:
        gid = row["gid"]
        pid = _clean_gid(gid)
        gid_to_pid[gid] = pid
        if row.get("k") is not None:
            k_to_pid[int(row["k"])] = pid
    for al in old_aliases:
        kept_gid = al["gid_ponechany"]
        if kept_gid in gid_to_pid:
            aliases_by_kept[gid_to_pid[kept_gid]].append(al["gid"])

    # 1. project.json
    vr_cfg = web_cfg.get("velka_rodina") or {}
    root_gid = vr_cfg.get("koren", "@I1@")
    root_pid = gid_to_pid.get(root_gid, _clean_gid(root_gid))
    lineages = []
    line_colors = {8: "#EFB45F", 9: "#F09A78", 10: "#E58AA6", 11: "#B99AE0",
                   12: "#86B8E8", 13: "#6FCBB9", 14: "#9CD17A", 15: "#D3D46A"}
    story_config = web_cfg.get("pribeh") or {}
    main_story_k = story_config.get("rod")
    for k, lval in sorted(LINES_dict.items()):
        lname = lval[0] if isinstance(lval, (list, tuple)) else str(lval)
        ldesc = lval[1] if isinstance(lval, (list, tuple)) and len(lval) > 1 else ""
        lslug = _slugify(lname)
        story_url = None
        if main_story_k and int(k) == int(main_story_k) and os.path.isfile(os.path.join(src_data, "pribeh.md")):
            story_url = "/pribehy/"
        elif os.path.isfile(os.path.join(src_data, "pribehy", f"{lslug}.md")):
            story_url = f"/pribehy/{lslug}/"
        sl_meta = site_lines.get(lslug) or {}
        lineages.append({
            "slug": lslug,
            "name": lname,
            "desc": ldesc,
            "story": story_url,
            "side": "paternal" if int(k) < 12 else "maternal",
            "anchor_person_id": k_to_pid.get(int(k)),
            "legacy_k": int(k),
            "color": line_colors.get(int(k), "#86B8E8"),
            "forms": list(sl_meta.get("forms") or []),
            "surname_line": list(sl_meta.get("surnameLine") or []),
        })

    hypotheses_out = []
    for hyp in hypotheses_list:
        if isinstance(hyp, dict):
            hypotheses_out.append({
                "line_k": int(hyp.get("rod") or 0),
                "title": hyp.get("nadpis") or "",
                "text": hyp.get("text") or "",
                "items": [[str(a), str(b)] for a, b in (hyp.get("polozky") or [])],
                "records": list(hyp.get("zaznamy") or []),
            })

    project_cfg = {
        "schema_version": 1,
        "id": str(web_cfg.get("id") or _slugify(web_cfg.get("nazev", "family")) or "family"),
        "locale": str(web_cfg.get("locale") or "cs"),
        "name": web_cfg.get("nazev", "Rodokmen"),
        "root_person_id": root_pid,
        "adapters": ["cz", "at", "global"],
        "url_policy": {
            "ancestor_prefix": "/osoba/",
            "relative_prefix": "/pribuzny/",
            "house_prefix": "/dum/",
            "place_prefix": "/obec/",
            "record_prefix": "/zdroj/",
            "line_prefix": "/rod/",
        },
        "living_policy": {
            "show_on_web": True,
            "gedcom_redact_living": True,
            "presumed_dead_after_years": 100,
        },
        "lineages": lineages,
        "hypotheses": hypotheses_out,
        "historical_events": history_events,
        "branch_redirects": {
            "branches": dict(branch_redirects.get("vetve") or {}),
            "persons": {
                k: gid_to_pid.get(v, _clean_gid(v))
                for k, v in (branch_redirects.get("osoby") or {}).items()
            },
        },
        "surname_variants": web_cfg.get("varianty_prijmeni") or [],
        "site": {
            "url": (web_cfg.get("prihlaseni") or {}).get("adresa", ""),
            "auth_mode": "netlify-invites",
            "contact": web_cfg.get("kontakt") or {},
            "intro": web_cfg.get("uvod") or {},
            "footer_note": web_cfg.get("zapati") or "",
            "story": story_config,
            "curiosities_cards": web_cfg.get("zajimavosti_na_uvodu") or [],
        },
    }
    store.save_project(project_cfg)

    # 2. volumes.json
    volumes_out: Dict[str, Dict[str, Any]] = {}
    for vid, v in sorted(volumes_raw.items()):
        entry = {
            "archive": v.get("archiv") or "",
            "portal": v.get("portal") or "",
            "title": v.get("svazek") or vid,
            "description": v.get("popis") or "",
            "url": v.get("url") or "",
            "iiif_manifest": None,
        }
        for extra_k in ("snimku", "mapa_matrik", "matriky_index"):
            if extra_k in v:
                entry[extra_k] = v[extra_k]
        volumes_out[vid] = entry
    write_json_atomic(store.volumes_path(), volumes_out)

    # 3. places.json (mista.json + fary.json + domy.py MAPY_OBCI/OSADY)
    places_out: Dict[str, Dict[str, Any]] = {}
    place_name_to_id: Dict[str, str] = {}
    town_maps = houses_module.get("MAPY_OBCI", {})
    town_histories = houses_module.get("HISTORIE_OBCI", {})
    hamlets = houses_module.get("OSADY", {})

    town_parishes = parishes_raw.get("obce", parishes_raw) if isinstance(parishes_raw, dict) else {}

    for pname, m in sorted(places_raw.items()):
        pl_slug = _slugify(pname)
        pl_id = f"pl_{pl_slug}"
        if pl_id in places_out:
            pl_id = f"{pl_id}_{hashlib.sha1(pname.encode('utf-8')).hexdigest()[:4]}"
        place_name_to_id[pname] = pl_id
        place_name_to_id[fold_ascii(pname)] = pl_id

        jurs = []
        f_entry = town_parishes.get(pname) if isinstance(town_parishes, dict) else None
        if isinstance(f_entry, dict):
            parish_list = f_entry.get("fary") or f_entry.get("knihy") or []
            if isinstance(parish_list, list):
                by_parish: Dict[str, Dict[str, Any]] = {}
                for item in parish_list:
                    if not isinstance(item, dict):
                        continue
                    fname = item.get("fara") or item.get("nazev") or ""
                    if not fname:
                        continue
                    grp = by_parish.setdefault(fname, {"kind": "parish", "name": fname,
                                                       "from_year": None, "to_year": None, "volume_ids": []})
                    if item.get("od"):
                        grp["from_year"] = min(grp["from_year"], int(item["od"])) if grp["from_year"] else int(item["od"])
                    if item.get("do"):
                        grp["to_year"] = max(grp["to_year"], int(item["do"])) if grp["to_year"] else int(item["do"])
                    if item.get("id"):
                        grp["volume_ids"].append(str(item["id"]))
                for g in by_parish.values():
                    g["volume_ids"] = sorted(set(g["volume_ids"]))
                    jurs.append(g)

        maps = [town_maps[pname]] if pname in town_maps else []
        hist_raw = town_histories.get(pname)
        hist_obj = None
        if isinstance(hist_raw, dict):
            hist_obj = {
                "sources": hist_raw.get("prameny") or "",
                "rows": [
                    {"year": str(row[0]), "text": str(row[1]), "family": len(row) > 2 and row[2] == "rod"}
                    for row in (hist_raw.get("osa") or [])
                    if isinstance(row, (list, tuple)) and len(row) >= 2
                ],
            }
        osm_parts = [x.strip() for x in str(m.get("osm") or "").split(",") if x.strip()]
        osm_region = next((x for x in osm_parts if x.startswith(("okres ", "Bezirk "))), "")
        places_out[pl_id] = {
            "slug": pl_slug,
            "name": pname,
            "region": m.get("kraj") or m.get("okres") or osm_region,
            "country": _detect_country(pname, m),
            "admin_code": m.get("ruian"),
            "parent_place_id": None,
            "lat": m.get("lat"),
            "lon": m.get("lon"),
            "aliases": [m["druhy_pad"]] if m.get("druhy_pad") else [],
            "historical_names": m.get("historicke") or [],
            "declension_re": m.get("re"),
            "jurisdictions": jurs,
            "maps": maps,
            "history": hist_obj,
            "note": m.get("note") or "",
        }

    # Register hamlets (OSADY) as child places if not already present
    for hamlet_name, (parent_name, rx) in sorted(hamlets.items()):
        if hamlet_name not in place_name_to_id:
            pl_id = f"pl_{_slugify(hamlet_name)}"
            place_name_to_id[hamlet_name] = pl_id
            place_name_to_id[fold_ascii(hamlet_name)] = pl_id
            places_out[pl_id] = {
                "name": hamlet_name,
                "country": "CZ",
                "admin_code": None,
                "parent_place_id": place_name_to_id.get(parent_name),
                "lat": None,
                "lon": None,
                "aliases": [],
                "historical_names": [],
                "declension_re": rx,
                "jurisdictions": [],
                "maps": [],
                "note": f"Osada obce {parent_name}",
            }

    write_json_atomic(store.places_path(), places_out)

    def resolve_place_id(name: Optional[str]) -> Optional[str]:
        if not name:
            return None
        s = name.strip()
        if s in place_name_to_id:
            return place_name_to_id[s]
        fs = fold_ascii(s)
        if fs in place_name_to_id:
            return place_name_to_id[fs]
        return None

    # 4. addresses.json from domy.py (DOMY) + any (obec, cp) in events
    addresses_out: Dict[str, Dict[str, Any]] = {}
    houses = houses_module.get("DOMY", {})
    for key, d in sorted(houses.items()):
        parts = key.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        town, cp = parts[0].strip(), parts[1].strip()
        pl_id = resolve_place_id(town)
        if not pl_id:
            pl_id = f"pl_{_slugify(town)}"
            places_out[pl_id] = {
                "name": town, "country": "CZ", "admin_code": None, "parent_place_id": None,
                "lat": d.get("lat"), "lon": d.get("lon"), "aliases": [], "historical_names": [],
                "jurisdictions": [], "maps": [], "note": "",
            }
            place_name_to_id[town] = pl_id
            place_name_to_id[fold_ascii(town)] = pl_id
        aid = f"addr_{_slugify(town)}_{_slugify(cp)}"
        aslug = f"{_slugify(town)}-{_slugify(cp)}"
        hist = []
        for item in d.get("cisla") or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                hist.append({"period": str(item[0]), "label": str(item[1])})
        addresses_out[aid] = {
            "slug": aslug,
            "place_id": pl_id,
            "kind": "house_number",
            "label": f"čp. {cp}",
            "house_number": cp,
            "lat": d.get("lat"),
            "lon": d.get("lon"),
            "precision": d.get("presnost") or "",
            "source": d.get("zdroj") or "",
            "history": hist,
            "images": d.get("obrazky") or [],
            "note": d.get("note") or "",
            "kind_label": d.get("druh") or "",
            "house_name": d.get("nazev") or "",
            "settlement": d.get("osada") or "",
            "description": d.get("popis") or "",
            "record_ids": [],
        }

    # Merge ALL houses discovered by legacy web export (site.json['houses'], e.g. from records & SIDE)
    for h_slug, hd in sorted(site_houses.items()):
        if not isinstance(hd, dict):
            continue
        town = (hd.get("obec") or "").strip()
        cp = str(hd.get("cp") or "").strip()
        if not town or not cp:
            continue
        pl_id = resolve_place_id(town)
        if not pl_id:
            pl_id = f"pl_{_slugify(town)}"
            places_out[pl_id] = {
                "slug": _slugify(town),
                "name": town, "region": "", "country": "CZ", "admin_code": None, "parent_place_id": None,
                "lat": hd.get("lat"), "lon": hd.get("lon"), "aliases": [], "historical_names": [],
                "jurisdictions": [], "maps": [], "history": None, "note": "",
            }
            place_name_to_id[town] = pl_id
            place_name_to_id[fold_ascii(town)] = pl_id
        aid = f"addr_{_slugify(places_out[pl_id]['name'])}_{_slugify(cp)}"
        hist = []
        for item in hd.get("numbers") or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                hist.append({"period": str(item[0]), "label": str(item[1])})
        if aid not in addresses_out:
            addresses_out[aid] = {
                "slug": h_slug,
                "place_id": pl_id,
                "kind": "house_number",
                "label": f"čp. {cp}",
                "house_number": cp,
                "lat": hd.get("lat"),
                "lon": hd.get("lon"),
                "precision": hd.get("precision") or "",
                "source": hd.get("source") or "",
                "history": hist,
                "images": hd.get("pictures") or [],
                "note": hd.get("note") or "",
                "kind_label": hd.get("druh") or "",
                "house_name": hd.get("nazev") or "",
                "settlement": hd.get("osada") or "",
                "description": hd.get("popis") or "",
                "record_ids": list(hd.get("records") or []),
            }
        else:
            existing = addresses_out[aid]
            existing["slug"] = h_slug
            if existing.get("lat") is None and hd.get("lat") is not None:
                existing["lat"] = hd.get("lat")
                existing["lon"] = hd.get("lon")
            if not existing.get("precision") and hd.get("precision"):
                existing["precision"] = hd["precision"]
            if not existing.get("source") and hd.get("source"):
                existing["source"] = hd["source"]
            if hd.get("records"):
                existing["record_ids"] = sorted(set(existing.get("record_ids") or []) | set(hd["records"]))

    def ensure_address(town: Optional[str], cp: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
        pl_id = resolve_place_id(town)
        if not pl_id or not cp:
            return pl_id, None
        pl_slug = _slugify(places_out[pl_id]["name"])
        cp_slug = _slugify(str(cp))
        aid = f"addr_{pl_slug}_{cp_slug}"
        if aid not in addresses_out:
            addresses_out[aid] = {
                "slug": f"{pl_slug}-{cp_slug}",
                "place_id": pl_id,
                "kind": "house_number",
                "label": f"čp. {cp}",
                "house_number": str(cp),
                "lat": None, "lon": None, "precision": "", "source": "",
                "history": [], "images": [], "note": "",
                "kind_label": "", "house_name": "", "settlement": "", "description": "",
            }
        return pl_id, aid

    # 5. records/<volume_id>.json (zaznamy + prepisy + zvyrazneni)
    rec_to_vol: Dict[str, str] = {}
    records_by_vol: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    structured_rec_ids: Set[str] = {r["pramen"] for r in old_source_events if r.get("pramen")}

    for z in records_raw:
        record_key = z["klic"]
        vid = z.get("svazek") or "unassigned"
        rec_to_vol[record_key] = vid
        pr = transcriptions_raw.get(record_key) or {}
        zv = highlights_raw.get(record_key) or {}
        records_by_vol[vid][record_key] = {
            "id": record_key,
            "volume_id": vid,
            "scan": str(z.get("snimek") or ""),
            "kind": RECORD_KIND_MAP.get(z.get("druh", "J"), "other"),
            "date": parse_date(z.get("datum") or ""),
            "title": z.get("nazev") or record_key,
            "summary": z.get("shrnuti") or "",
            "url": z.get("odkaz") or "",
            "transcription": {
                "orig_lang": "",
                "orig": pr.get("orig") or "",
                "translation": pr.get("cs") or "",
            },
            "boxes": zv.get("boxes") or [],
            "crop_status": zv.get("status") or "",
            "extraction_state": "complete" if record_key in structured_rec_ids else "legacy_backfill",
            "diffs": z.get("rozdily") or [],
        }

    for vid, rec_map in sorted(records_by_vol.items()):
        write_json_atomic(store.record_shard_path(vid), rec_map)

    # 6. persons/<bucket>.json
    verified_names = fs_raw.get("overena_jmena") or {}
    birth_year_by_gid: Dict[str, int] = {}
    for _u in old_events:
        _ugid = _u.get("gid")
        _source_year = _u.get("rok")
        _udruh = _u.get("druh")
        if not _ugid or not _source_year:
            continue
        if _udruh == "narozeni" and _ugid not in birth_year_by_gid:
            birth_year_by_gid[_ugid] = int(_source_year)
    for _u in old_events:
        _ugid = _u.get("gid")
        _source_year = _u.get("rok")
        if _ugid and _source_year and _u.get("druh") == "krest" and _ugid not in birth_year_by_gid:
            birth_year_by_gid[_ugid] = int(_source_year)

    persons_by_bucket: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    used_slugs: Set[str] = set()
    # Reserve exact legacy slugs first — only for entries that actually match a current person,
    # so stale pids from an older site.json cannot steal clean slugs from newly added relatives.
    for sl in site_k_to_slug.values():
        used_slugs.add(sl)
    for _row in old_persons:
        _gid = _row["gid"]
        if _gid in vr_gid_to_slug:
            used_slugs.add(vr_gid_to_slug[_gid])
        _k = _row.get("k")
        _p_anc = P_dict.get(int(_k), {}) if _k is not None else {}
        _fn = _row.get("jmeno") or _p_anc.get("n") or ""
        _matched_sl = _legacy_pid_slug(_row.get("pid"), _fn, site_pid_to_slug)
        if _matched_sl:
            used_slugs.add(_matched_sl)

    def _alloc_fallback_slug(name: str, birth_yr: Any) -> str:
        base = _slugify(name or "osoba")
        if birth_yr:
            base = f"{base}-{int(birth_yr)}"
        cand = base
        idx = 2
        while cand in used_slugs:
            cand = f"{base}-{idx}"
            idx += 1
        used_slugs.add(cand)
        return cand

    for row in old_persons:
        gid = row["gid"]
        pid = gid_to_pid[gid]
        k = row.get("k")
        p_anc = P_dict.get(int(k), {}) if k is not None else {}
        full_name = row.get("jmeno") or p_anc.get("n") or ""
        surname = row.get("prijmeni") or (full_name.split()[-1] if full_name.split() else "")
        given = full_name[:-len(surname)].strip() if (surname and full_name.endswith(surname)) else full_name

        legacy_ids = [gid] + aliases_by_kept.get(pid, [])
        if k is not None:
            legacy_ids.append(f"k:{int(k)}")
        if row.get("pid"):
            legacy_ids.append(f"vr:{row['pid']}")

        ext_ids: Dict[str, str] = {}
        if row.get("fs"):
            ext_ids["familysearch"] = row["fs"]

        variants = []
        for lk in (str(k) if k is not None else "", gid, f"g:{gid}"):
            if lk and lk in verified_names:
                for v in verified_names[lk]:
                    if isinstance(v, dict):
                        variants.append({"name": v.get("name", ""), "record_id": v.get("record")})
                    else:
                        variants.append({"name": str(v)})

        sex = row.get("pohlavi") or p_anc.get("sex") or ("M" if (k and int(k) > 1 and int(k) % 2 == 0) else ("F" if (k and int(k) > 1) else "U"))
        note = p_anc.get("note") or ""
        lov = True if ("Žijící" in note or row.get("zije")) else None
        if not row.get("zije") and "Žijící" not in note:
            lov = False

        # Prefer exact legacy slug from site.json / velka-rodina.json (by stable k or @I...@ gid), then pid/branch/DB slug, then deterministic fallback
        resolved_slug = None
        if k is not None and int(k) in site_k_to_slug:
            resolved_slug = site_k_to_slug[int(k)]
        elif gid in vr_gid_to_slug:
            resolved_slug = vr_gid_to_slug[gid]
        elif _legacy_pid_slug(row.get("pid"), full_name, site_pid_to_slug):
            resolved_slug = _legacy_pid_slug(row.get("pid"), full_name, site_pid_to_slug)
        elif gid in site_gid_to_slug and site_gid_to_slug[gid] not in used_slugs:
            resolved_slug = site_gid_to_slug[gid]
            used_slugs.add(resolved_slug)
        elif row.get("slug"):
            resolved_slug = str(row["slug"])
            used_slugs.add(resolved_slug)
        else:
            resolved_slug = _alloc_fallback_slug(full_name, birth_year_by_gid.get(gid) or row.get("nar_rok"))

        # Preserve old DB slug as legacy alias if it differed from canonical legacy site.json slug
        if row.get("slug") and str(row["slug"]) != resolved_slug:
            legacy_ids.append(str(row["slug"]))

        person_obj = {
            "id": pid,
            "legacy_ids": sorted(set(legacy_ids)),
            "slug": resolved_slug,
            "given_name": given,
            "surname": surname,
            "full_name": full_name,
            "sex": sex if sex in ("M", "F", "U") else "U",
            "living_override": lov,
            "external_ids": ext_ids,
            "name_variants": variants,
            "notes": note,
            "privacy": "default",
        }
        if k is not None and side_by_k.get(int(k)):
            person_obj["side_notes"] = side_by_k[int(k)]
        if k is not None and p_anc.get("y"):
            person_obj["years_text"] = p_anc["y"]
        persons_by_bucket[bucket_for_id(pid)][pid] = person_obj

    # 6B. Add any direct ancestors present in osoby.py P[k] that had no row in legacy databaze.sqlite!
    synthetic_anc_pids: Set[str] = set()
    for k_num, p_anc in sorted(P_dict.items()):
        ki = int(k_num)
        if ki in k_to_pid:
            continue
        full_name = (p_anc.get("n") or "").strip()
        if not full_name or (p_anc.get("st") == "unk" and "neuveden" in full_name.lower()):
            continue
        pid = f"K{ki}"
        k_to_pid[ki] = pid
        synthetic_anc_pids.add(pid)
        surname = full_name.split()[-1] if full_name.split() else ""
        given = full_name[:-len(surname)].strip() if (surname and full_name.endswith(surname)) else full_name
        sex = p_anc.get("sex") or ("M" if (ki > 1 and ki % 2 == 0) else ("F" if ki > 1 else "U"))
        note = p_anc.get("note") or ""
        lov = True if "Žijící" in note else False
        y_txt = str(p_anc.get("y") or "")
        m_y = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", y_txt)
        resolved_slug = site_k_to_slug.get(ki) or _alloc_fallback_slug(full_name, m_y.group(1) if m_y else None)
        ext_ids = {}
        m_fs = re.search(r"\b([A-Z0-9]{4}-[A-Z0-9]{3})\b", note)
        if m_fs:
            ext_ids["familysearch"] = m_fs.group(1)
        person_obj = {
            "id": pid,
            "legacy_ids": [f"k:{ki}"],
            "legacy_synthetic": True,
            "slug": resolved_slug,
            "given_name": given,
            "surname": surname,
            "full_name": full_name,
            "sex": sex if sex in ("M", "F", "U") else "U",
            "living_override": lov,
            "external_ids": ext_ids,
            "name_variants": [],
            "notes": note,
            "privacy": "default",
        }
        if side_by_k.get(ki):
            person_obj["side_notes"] = side_by_k[ki]
        if y_txt:
            person_obj["years_text"] = y_txt
        persons_by_bucket[bucket_for_id(pid)][pid] = person_obj

    for b, pmap in sorted(persons_by_bucket.items()):
        write_json_atomic(os.path.join(store.data_dir, "persons", f"{b}.json"), pmap)

    # 7. relationships/<bucket>.json (parent_child + couple)
    rels_by_bucket: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    seen_pc: Set[Tuple[str, str, str]] = set()
    for row in old_parents:
        child_pid = gid_to_pid.get(row["dite"])
        parent_pid = gid_to_pid.get(row["rodic"])
        if not child_pid or not parent_pid:
            continue
        role = "mother" if row["matka"] else "father"
        if (parent_pid, child_pid, role) in seen_pc:
            continue
        seen_pc.add((parent_pid, child_pid, role))
        rid = f"rel_{parent_pid}_{child_pid}_{role}"

        # Attach napojeni proof if child is a direct ancestor with napojeni
        proof = None
        evidence = []
        child_row = next((x for x in old_persons if x["gid"] == row["dite"]), None)
        if child_row and child_row.get("k") is not None:
            nap = P_dict.get(int(child_row["k"]), {}).get("napojeni")
            if isinstance(nap, dict):
                proof = {
                    "matching_facts": nap.get("fakta") or [],
                    "summary": nap.get("text") or "",
                }
                for rk in nap.get("r") or []:
                    evidence.append({"record_id": rk, "confidence": "doc", "note": ""})
        if not evidence:
            st = (child_row or {}).get("st") or "mh"
            evidence.append({"record_id": None, "confidence": CONF_MAP.get(st, "mh"), "note": "migrated"})

        rel_obj = {
            "id": rid,
            "kind": "parent_child",
            "from_person_id": parent_pid,
            "to_person_id": child_pid,
            "role": role,
            "status": "accepted",
            "evidence": evidence,
            "proof": proof,
            "notes": "",
        }
        rels_by_bucket[bucket_for_id(rid)][rid] = rel_obj

    dropped_marriages = vr_cfg.get("vyradit_snatky") or []
    excluded_spouses: List[Tuple[Optional[str], str]] = [
        (k_to_pid.get(int(k_val)), fold_ascii(str(name_part)))
        for k_val, name_part in dropped_marriages
    ]
    pid_name_fold = {gid_to_pid[r["gid"]]: fold_ascii(r.get("jmeno") or "") for r in old_persons}

    seen_couples: Set[Tuple[str, str]] = set()
    for row in old_spouses:
        a = gid_to_pid.get(row["a"])
        b = gid_to_pid.get(row["b"])
        if not a or not b or a == b:
            continue
        pair = (min(a, b), max(a, b))
        if pair in seen_couples:
            continue
        seen_couples.add(pair)
        is_excluded = any(
            (ex_pid == a and ex_nm in pid_name_fold.get(b, ""))
            or (ex_pid == b and ex_nm in pid_name_fold.get(a, ""))
            for ex_pid, ex_nm in excluded_spouses
        )
        rid = f"rel_c_{pair[0]}_{pair[1]}"
        rels_by_bucket[bucket_for_id(rid)][rid] = {
            "id": rid,
            "kind": "couple",
            "from_person_id": pair[0],
            "to_person_id": pair[1],
            "role": "marriage",
            "status": "superseded" if is_excluded else "accepted",
            "evidence": [{"record_id": None, "confidence": "mh", "note": "migrated"}],
            "proof": None,
            "notes": "Excluded by legacy web.json vyradit_snatky" if is_excluded else "",
        }

    # 7B. Ensure parent_child relationships exist for all osoby.py P[k] direct ancestors (including K{n} synthetic ones)
    for k_num, child_pid in sorted(k_to_pid.items()):
        p_anc = P_dict.get(int(k_num), {})
        nap = p_anc.get("napojeni") if isinstance(p_anc.get("napojeni"), dict) else None
        child_st = CONF_MAP.get(p_anc.get("st") or "prob", "prob")
        for parent_k_raw, role in ((2 * int(k_num), "father"), (2 * int(k_num) + 1, "mother")):
            parent_k = SAME_dict.get(parent_k_raw, parent_k_raw)
            parent_pid = k_to_pid.get(parent_k)
            if not parent_pid or (parent_pid, child_pid, role) in seen_pc:
                continue
            seen_pc.add((parent_pid, child_pid, role))
            rid = f"rel_{parent_pid}_{child_pid}_{role}"
            proof = None
            evidence = []
            if nap:
                proof = {"matching_facts": nap.get("fakta") or [], "summary": nap.get("text") or ""}
                for rk in nap.get("r") or []:
                    evidence.append({"record_id": rk, "confidence": "doc", "note": ""})
            if not evidence:
                evidence.append({"record_id": None, "confidence": child_st, "note": "migrated:osoby_k"})
            rels_by_bucket[bucket_for_id(rid)][rid] = {
                "id": rid,
                "kind": "parent_child",
                "from_person_id": parent_pid,
                "to_person_id": child_pid,
                "role": role,
                "status": "accepted",
                "evidence": evidence,
                "proof": proof,
                "notes": "",
            }

    for b, rmap in sorted(rels_by_bucket.items()):
        write_json_atomic(os.path.join(store.data_dir, "relationships", f"{b}.json"), rmap)

    # 8. events (udalosti_pramenu + udalosti + direct zaznamy_osob preservation)
    events_by_vol: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    events_unlinked: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    write_json_atomic(os.path.join(store.research_dir(), "coverage-marriages.json"),
                      legacy_marriage_dates(legacy_people, gid_to_pid))
    coverage_vitals = {}
    for p in legacy_people.values():
        pid = gid_to_pid.get(p.get("gid"))
        if pid:
            facts = {kind: p[kind] for kind in ("birth", "death")
                     if p.get(kind) and len(p[kind]) > 1 and p[kind][1]}
            if facts:
                coverage_vitals[pid] = facts
    write_json_atomic(os.path.join(store.research_dir(), "coverage-legacy-vitals.json"), coverage_vitals)
    person_st_map = {gid_to_pid[r["gid"]]: CONF_MAP.get(r.get("st") or "mh", "mh") for r in old_persons}

    # Track whether a person already has a high-confidence (osoby_f) vital event so mh duplicates become superseded
    has_strong_vital: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    seen_fact_texts: Dict[str, Set[str]] = defaultdict(set)
    has_birth_event: Set[str] = set()
    for u in old_events:
        pid = gid_to_pid.get(u["gid"])
        ek = EVENT_KIND_MAP.get(u.get("druh", ""), "other")
        if pid and u.get("text"):
            seen_fact_texts[pid].add(u["text"].strip())
        if pid and ek in ("birth", "baptism"):
            has_birth_event.add(pid)
        if pid and ek in ("birth", "baptism", "marriage", "death", "burial") and u.get("zdroj") in ("osoby_f", "SIDE"):
            has_strong_vital[(pid, ek)].add(f"{u.get('rok') or 0}-{u.get('mesic') or 0}-{u.get('den') or 0}")

    place_matchers = [
        (pl_id, pl["name"], re.compile(rf"(?:{re.escape(pl['name'])}{'|' + pl['declension_re'] if pl.get('declension_re') else ''})", re.I))
        for pl_id, pl in sorted(places_out.items(), key=lambda kv: -len(kv[1]["name"]))
    ]

    ev_seq = 0
    linked_person_records: Set[Tuple[str, str]] = set()

    # 8A. Structured source-backed events (udalosti_osob.json)
    for u in old_source_events:
        pid = gid_to_pid.get(u["gid"])
        rec_id = u.get("pramen")
        if not pid or not rec_id:
            continue
        ev_seq += 1
        ek = EVENT_KIND_MAP.get(u.get("druh", ""), "other")
        pl_id = resolve_place_id(u.get("misto"))
        eid = f"ev_src_{ev_seq:05d}"
        ev_obj = {
            "id": eid,
            "kind": ek,
            "status": "accepted",
            "date": parse_date(u.get("datum") or ""),
            "place_id": pl_id,
            "address_id": None,
            "occupation": None,
            "detail": u.get("detail") or "",
            "participants": [{"person_id": pid, "role": "principal"}],
            "evidence": [{"record_id": rec_id, "confidence": "doc", "note": ""}],
        }
        vid = rec_to_vol.get(rec_id, "unassigned")
        events_by_vol[vid][eid] = ev_obj
        linked_person_records.add((pid, rec_id))

    # 8B. Legacy events from osoby_f / gedcom / SIDE
    for u in old_events:
        pid = gid_to_pid.get(u["gid"])
        if not pid:
            continue
        ev_seq += 1
        ek = EVENT_KIND_MAP.get(u.get("druh", ""), "other")
        source_row = u.get("zdroj") or "gedcom"
        conf = "mh" if source_row == "gedcom" else person_st_map.get(pid, "doc")
        d_obj = parse_date(u.get("datum") or "")
        if not d_obj.get("year") and u.get("rok"):
            d_obj["year"] = int(u["rok"])
            d_obj["month"] = int(u["mesic"]) if u.get("mesic") else None
            d_obj["day"] = int(u["den"]) if u.get("den") else None
            d_obj["iso"] = (
                f"{d_obj['year']:04d}-{d_obj['month']:02d}-{d_obj['day']:02d}"
                if (d_obj["month"] and d_obj["day"])
                else f"{d_obj['year']:04d}"
            )
            d_obj["precision"] = "exact" if d_obj["day"] else "year"

        pl_id, addr_id = ensure_address(u.get("obec") or u.get("misto"), u.get("cp"))
        if not pl_id and u.get("text"):
            u_txt = u.get("text") or ""
            matched_pl_name = None
            for _, pl_nm, rx in place_matchers:
                if rx.search(u_txt):
                    matched_pl_name = pl_nm
                    break
            m_cp = re.search(r"(?:čp\.|č\.)\s*(\d+[a-z]?)", u_txt, re.I)
            pl_id, addr_id = ensure_address(matched_pl_name, m_cp.group(1) if m_cp else None)
        eid = f"ev_leg_{ev_seq:06d}"
        ev_obj = {
            "id": eid,
            "kind": ek,
            "status": "accepted",
            "date": d_obj,
            "place_id": pl_id,
            "address_id": addr_id,
            "occupation": None,
            "detail": u.get("text") or u.get("misto") or "",
            "participants": [{"person_id": pid, "role": "principal"}],
            "evidence": [{"record_id": None, "confidence": conf, "note": f"migrated:{source_row}"}],
        }
        ev_obj = preserve_legacy_vital(ev_obj, source_row, pid, has_strong_vital)
        events_unlinked[bucket_for_id(eid)][eid] = ev_obj

    # 8B2. Migrate ALL remaining rich biographical facts from osoby.py P[k]['f'] not already in udalosti!
    for k_num, p_anc in sorted(P_dict.items()):
        pid = k_to_pid.get(int(k_num))
        if not pid:
            continue
        p_conf = CONF_MAP.get(p_anc.get("st") or "fam", "fam")
        # If living/basic ancestor has y='* 1987' with no birth event yet, preserve birth year
        if pid not in has_birth_event and p_anc.get("y"):
            m_by = re.match(r"^\*\s*(?:asi\s+)?(\d{4})\b", str(p_anc["y"]).strip())
            if m_by:
                ev_seq += 1
                eid = f"ev_bio_{ev_seq:06d}"
                by = int(m_by.group(1))
                events_unlinked[bucket_for_id(eid)][eid] = {
                    "id": eid,
                    "kind": "birth",
                    "status": "accepted",
                    "date": {"iso": f"{by:04d}", "year": by, "month": None, "day": None, "precision": "year", "orig_calendar": "gregorian", "orig_text": str(p_anc["y"]).strip()},
                    "place_id": None,
                    "address_id": None,
                    "occupation": None,
                    "detail": "",
                    "participants": [{"person_id": pid, "role": "principal"}],
                    "evidence": [{"record_id": None, "confidence": p_conf, "note": "migrated:osoby_y"}],
                }
                has_birth_event.add(pid)
        is_synthetic = pid in synthetic_anc_pids
        for fact_text in p_anc.get("f") or []:
            ft = (fact_text or "").strip()
            if not ft or ft in seen_fact_texts.get(pid, ()):
                continue
            if not is_synthetic and ft.startswith(("*", "×", "†", "pokřtěn", "pohřben")):
                continue  # already handled by udalosti
            seen_fact_texts[pid].add(ft)
            ev_seq += 1
            f_low = fold_ascii(ft)
            if ft.startswith("*"):
                ek = "birth"
                has_birth_event.add(pid)
            elif ft.startswith("pokřtěn") or ft.startswith("pokrten"):
                ek = "baptism"
                has_birth_event.add(pid)
            elif ft.startswith("×"):
                ek = "marriage"
            elif ft.startswith("†"):
                ek = "death"
            elif ft.startswith("pohřben") or ft.startswith("pohrben"):
                ek = "burial"
            elif any(w in f_low for w in ("vojn", "vojak", "pluk", "mobiliz", "odveden", "partyzan", "legionar", "zajeti", "valc")):
                ek = "military"
            elif any(w in f_low for w in ("koupil", "prodal", "grunt", "statek", "parcel", "majitel domu", "restituce")):
                ek = "property"
            elif any(w in f_low for w in ("legitimov", "osvojil")):
                ek = "legitimation"
            elif any(w in f_low for w in ("vystehov", "prestehov", "odstehov", "emigrov", "odplul")):
                ek = "migration"
            elif any(w in f_low for w in ("bydlel", "bydlist", "domovske pravo", "v obci", "scitani", "vymenk", "cp.", "c.")):
                ek = "residence"
            else:
                ek = "occupation"
            # Extract first full date or year
            m_full = re.search(r"\b(\d{1,2}\.\s*\d{1,2}\.\s*\d{4})\b", ft)
            m_yr = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", ft)
            d_obj = parse_date(m_full.group(1) if m_full else (m_yr.group(1) if m_yr else ""))
            # Extract place & optional house number
            matched_pl_name = None
            for _, pl_nm, rx in place_matchers:
                if rx.search(ft):
                    matched_pl_name = pl_nm
                    break
            m_cp = re.search(r"(?:čp\.|č\.)\s*(\d+[a-z]?)", ft, re.I)
            pl_id, addr_id = ensure_address(matched_pl_name, m_cp.group(1) if m_cp else None)
            eid = f"ev_bio_{ev_seq:06d}"
            events_unlinked[bucket_for_id(eid)][eid] = {
                "id": eid,
                "kind": ek,
                "status": "accepted",
                "date": d_obj,
                "place_id": pl_id,
                "address_id": addr_id,
                "occupation": None,
                "detail": ft,
                "participants": [{"person_id": pid, "role": _bio_fact_role(ft) if ek in (
                    "occupation", "residence", "property", "military") else "principal"}],
                "evidence": [{"record_id": None, "confidence": p_conf, "note": "migrated:osoby_bio"}],
            }

    # 8C. Preserve direct zaznamy_osob links in clean legacy_record_links.json (NEVER as fake events!)
    legacy_links_out: List[Dict[str, str]] = []
    for row in old_person_records:
        pid = gid_to_pid.get(row["gid"])
        rec_id = row["klic"]
        if not pid or not rec_id or (pid, rec_id) in linked_person_records:
            continue
        linked_person_records.add((pid, rec_id))
        legacy_links_out.append({"person_id": pid, "record_id": rec_id, "origin": row.get("odkud") or ""})
    coverage_links = {gid_to_pid[gid]: [rec for rec in records if rec in rec_to_vol]
                      for gid, records in old_coverage_records.items() if gid in gid_to_pid}
    write_json_atomic(os.path.join(store.research_dir(), "coverage-legacy-links.json"), coverage_links)
    # Also include direct record links for osoby.py P[k] direct ancestors not in old_zaz_osob
    for k_num, p_anc in sorted(P_dict.items()):
        pid = k_to_pid.get(int(k_num))
        if not pid:
            continue
        for rec_id in p_anc.get("r") or []:
            if rec_id and (pid, rec_id) not in linked_person_records:
                linked_person_records.add((pid, rec_id))
                legacy_links_out.append({"person_id": pid, "record_id": rec_id, "origin": "osoby_p"})
    write_json_atomic(store.legacy_record_links_path(), legacy_links_out)

    # 8D. Migrate family documents (data/dokumenty.json -> data/documents.json)
    documents_raw = read_json(os.path.join(src_data, "dokumenty.json"), [])
    docs_out: List[Dict[str, Any]] = []
    for doc in documents_raw:
        pids = []
        for o in doc.get("osoby") or []:
            if isinstance(o, int) and o in k_to_pid:
                pids.append(k_to_pid[o])
            elif isinstance(o, str) and o.isdigit() and int(o) in k_to_pid:
                pids.append(k_to_pid[int(o)])
            elif isinstance(o, str) and o in gid_to_pid:
                pids.append(gid_to_pid[o])
        docs_out.append({
            "id": doc["img"],
            "caption": doc.get("popis") or "",
            "person_ids": sorted(set(pids)),
        })
    write_json_atomic(store.documents_path(), docs_out)

    # Re-write places/addresses in case ensure_address added any new auto-discovered house
    write_json_atomic(store.places_path(), places_out)
    write_json_atomic(store.addresses_path(), addresses_out)

    for vid, emap in sorted(events_by_vol.items()):
        write_json_atomic(os.path.join(store.data_dir, "events", "by-volume", f"{safe_filename(vid)}.json"), emap)
    for b, emap in sorted(events_unlinked.items()):
        write_json_atomic(os.path.join(store.data_dir, "events", "unlinked", f"{b}.json"), emap)

    # 8E. Link SIDE cards to persons already in the graph (one person, one entry on the profile)
    side_years: Dict[str, int] = {}
    for row in old_persons:
        if row.get("nar_rok"):
            side_years[gid_to_pid[row["gid"]]] = int(row["nar_rok"])
    for emap in list(events_by_vol.values()) + list(events_unlinked.values()):
        for ev in emap.values():
            yr = (ev.get("date") or {}).get("year")
            if ev.get("kind") not in ("birth", "baptism") or ev.get("status") != "accepted" or not yr:
                continue
            for part in ev.get("participants") or []:
                if part.get("role") == "principal" and part.get("person_id"):
                    side_years.setdefault(part["person_id"], int(yr))
    all_persons: Dict[str, Dict[str, Any]] = {pid: po for pmap in persons_by_bucket.values() for pid, po in pmap.items()}
    accepted_rels = [r for rmap in rels_by_bucket.values() for r in rmap.values() if r["status"] == "accepted"]
    known_side_links: Dict[int, List[Tuple[str, str]]] = defaultdict(list)
    for row in old_side_persons:
        pid = gid_to_pid.get(row["gid"])
        if pid:
            known_side_links[int(row["poradi"])].append((pid, row["jak"]))
    # A card that names its tree person ("Anna jako @I946011@") is linked to it even when side_osoby is not.
    for card_index, s_item in enumerate(SIDE_list):
        if card_index in known_side_links:
            continue
        for gid in explicit_person_gids(s_item.get("t") or ""):
            if gid_to_pid.get(gid):
                known_side_links[card_index].append((gid_to_pid[gid], "text"))
    side_stats = link_side_notes(
        all_persons,
        known_side_links,
        side_years,
        [(r["from_person_id"], r["to_person_id"]) for r in accepted_rels if r["kind"] == "parent_child"],
        [(r["from_person_id"], r["to_person_id"]) for r in accepted_rels if r["kind"] == "couple"],
    )
    for b, pmap in sorted(persons_by_bucket.items()):
        write_json_atomic(os.path.join(store.data_dir, "persons", f"{b}.json"), pmap)

    # 9. branches.json (vetve.json + all 42 legacy branchPages from site.json)
    branches_out: Dict[str, Dict[str, Any]] = {}
    for line_slug, blist in sorted(branches_raw.items()):
        for b in blist:
            slug = b["slug"]
            bid = f"{line_slug}/{slug}"
            extra_record = b.get("zakladatel")
            founders = extra_record if isinstance(extra_record, list) else ([extra_record] if extra_record else [])
            branches_out[bid] = {
                "line_slug": line_slug,
                "slug": slug,
                "name": b.get("nazev") or slug,
                "founder_ids": [gid_to_pid.get(x, _clean_gid(x)) for x in founders],
                "relation_type": b.get("vztah") or "",
                "description": b.get("popis") or "",
                "extra": {k: v for k, v in b.items() if k not in ("slug", "nazev", "zakladatel", "vztah", "popis")},
            }
    # Index site_lines branches metadata (attach, kraj, misto, people, from, to, rel, relText)
    site_line_branches: Dict[str, Dict[str, Any]] = {}
    for _lslug, _lmeta in site_lines.items():
        if not isinstance(_lmeta, dict):
            continue
        for _lb in _lmeta.get("branches") or []:
            if isinstance(_lb, dict) and _lb.get("slug"):
                site_line_branches[f"{_lslug}/{_lb['slug']}"] = _lb

    for bid, bp in sorted(site_branches.items()):
        if not isinstance(bp, dict) or "/" not in bid:
            continue
        line_slug, bslug = bid.split("/", 1)
        lb_meta = site_line_branches.get(bid) or {}
        tree_nodes = bp.get("tree") or {}
        member_slugs: List[str] = []
        person_map: Dict[str, str] = {}
        rec_ids: Set[str] = set()
        def _walk_tree(nd: Any) -> None:
            if not isinstance(nd, dict):
                return
            if nd.get("slug"):
                member_slugs.append(str(nd["slug"]))
            if nd.get("href") and nd.get("id"):
                seg = str(nd["href"]).strip("/").split("/")[-1]
                raw_id = str(nd["id"])
                mapped_pid = gid_to_pid.get(raw_id) or (f"vr:{raw_id}" if raw_id.startswith("p") else _clean_gid(raw_id))
                if seg:
                    person_map[seg] = mapped_pid
            for rk in nd.get("records") or []:
                rec_ids.add(str(rk))
            for ch in nd.get("children") or []:
                _walk_tree(ch)
        if isinstance(tree_nodes, dict):
            _walk_tree(tree_nodes)
        if isinstance(bp.get("persons"), dict):
            for p_slug_key, pn in bp["persons"].items():
                if isinstance(pn, dict):
                    member_slugs.append(str(p_slug_key))
                    if pn.get("id"):
                        raw_id = str(pn["id"])
                        person_map[str(p_slug_key)] = gid_to_pid.get(raw_id, _clean_gid(raw_id))
                    for rk in pn.get("records") or []:
                        rec_ids.add(str(rk))
        stories_list = list(bp.get("stories") or ([bp["story"]] if bp.get("story") else []))
        extra_meta = {
            "rel": bp.get("rel") or lb_meta.get("rel") or "",
            "rel_text": bp.get("relText") or lb_meta.get("relText") or "",
            "souvislost": bp.get("souvislost") or "",
            "attach": lb_meta.get("attach") or bp.get("attach"),
            "kraj": lb_meta.get("kraj") or bp.get("kraj"),
            "misto": lb_meta.get("misto") or bp.get("misto"),
            "from_year": bp.get("from") if bp.get("from") is not None else lb_meta.get("from"),
            "to_year": bp.get("to") if bp.get("to") is not None else lb_meta.get("to"),
            "people_count": bp.get("people") or lb_meta.get("people") or 0,
            "gens_count": bp.get("gens") or lb_meta.get("gens") or 0,
            "records_count": bp.get("records") or len(rec_ids),
            "stories": stories_list,
            "sub": bp.get("sub") or [],
            "tree": bp.get("tree") if isinstance(bp.get("tree"), dict) else None,
            "map": bp.get("map") if isinstance(bp.get("map"), dict) else None,
            "member_slugs": sorted(set(member_slugs)),
            "person_map": person_map,
            "record_ids": sorted(rec_ids),
        }
        if bid in branches_out:
            branches_out[bid]["extra"].update(extra_meta)
        else:
            branches_out[bid] = {
                "line_slug": line_slug,
                "slug": bslug,
                "name": bp.get("name") or bslug,
                "founder_ids": [],
                "relation_type": bp.get("rel") or "",
                "description": bp.get("desc") or "",
                "extra": extra_meta,
            }
    write_json_atomic(store.branches_path(), branches_out)

    # 10. research/ (directly from data/badani/ via tools/badani.py for 100% status/source parity)
    res_dir = store.research_dir()
    os.makedirs(res_dir, exist_ok=True)
    def _parse_interni(val: Any) -> Dict[str, Any]:
        if not val:
            return {}
        if isinstance(val, dict):
            return val
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except (ValueError, TypeError):
            return {"note": str(val)}

    sources_out = {
        s["id"]: {"id": s["id"], "name": s["nazev"], "kind": s["druh"], "url": s["odkaz"] or "",
                  "internal": _parse_interni(s.get("interni"))}
        for s in old_research_sources
    }
    item_persons: Dict[str, List[str]] = defaultdict(list)
    for po in old_research_item_persons:
        p = gid_to_pid.get(po["gid"])
        if p:
            item_persons[po["polozka"]].append(p)

    # Load exact badani.py computed states (per-source statuses, public remaining, public steps)
    research_dir = os.path.join(src_data, "badani")
    research_raw: Optional[Dict[str, Any]] = None
    research_status: Optional[Dict[str, Any]] = None
    research_kind_labels: Dict[str, str] = {}
    if os.path.isdir(research_dir):
        try:
            import badani as legacy_research_module
            research_raw = legacy_research_module.nacti(research_dir)
            research_status = legacy_research_module.stavy(research_raw)
            research_kind_labels = dict(getattr(legacy_research_module, "POPIS_DRUHU", {}))
            for zid, zobj in (research_raw.get("zdroje") or {}).items():
                _merge_research_source(sources_out, zid, dict(zobj, interni=_parse_interni(zobj.get("interni"))))
        except Exception:
            research_raw = None
            research_status = None

    if research_raw and research_status:
        alias_gid_map = {al["gid"]: al["gid_ponechany"] for al in old_aliases}
        items_out = {}
        for pid_b, pobj in sorted((research_raw.get("polozky") or {}).items()):
            ver = pobj.get("verejne") if isinstance(pobj.get("verejne"), dict) else None
            st_p = research_status["polozky"][pid_b]
            links = [
                z["zdroj"] for z in (pobj.get("zdroje") or [])
                if isinstance(z, dict) and isinstance(z.get("zdroj"), str) and z["zdroj"] in research_raw["zdroje"]
            ]
            item_sources = [
                {"id": z["zdroj"], "status": research_status["postupy"].get((pid_b, z["zdroj"]), "k_provereni"),
                 "next_step": z.get("dalsi_krok")}
                for z in (pobj.get("zdroje") or []) if isinstance(z, dict) and z.get("zdroj") in links
            ]
            public_steps = []
            for u in st_p.get("kroky") or []:
                vt = u.get("verejny_text")
                txt = vt.strip() if isinstance(vt, str) and vt.strip() else research_kind_labels.get(u.get("druh"), "")
                public_steps.append({
                    "datum": u.get("datum") or "",
                    "druh": u.get("druh") or "",
                    "text": txt,
                })
            # Map osoby (int Kekule or @I...@ gid)
            p_ids = list(item_persons.get(pid_b, []))
            for o in pobj.get("osoby") or []:
                if isinstance(o, bool):
                    continue
                if isinstance(o, int) and o in k_to_pid:
                    p_ids.append(k_to_pid[o])
                elif isinstance(o, str):
                    kept = alias_gid_map.get(o, o)
                    if kept in gid_to_pid:
                        p_ids.append(gid_to_pid[kept])
            items_out[pid_b] = {
                "id": pid_b,
                "title": pobj.get("nazev") or pid_b,
                "public_title": ver.get("nazev") if ver else None,
                "status": st_p.get("stav") or "k_provereni",
                "reason": st_p.get("duvod"),
                "next_step": pobj.get("dalsi_krok"),
                "public": ver is not None,
                "person_ids": sorted(set(p_ids)),
                "extra": {
                    "public_remaining": ver.get("zbyva") if ver else None,
                    "sources": item_sources,
                    "public_steps": public_steps,
                    # SIDE cards this item turned into a question (puvod "osoby.py SIDE: <card name>")
                    "side_cards": [
                        u.split(":", 1)[1].strip() for u in (pobj.get("puvod") or [])
                        if isinstance(u, str) and u.startswith("osoby.py SIDE:")
                    ],
                },
            }
    else:
        items_out = {
            it["id"]: {
                "id": it["id"], "title": it["nazev"], "public_title": it.get("verejny_nazev"),
                "status": it["stav"], "reason": it.get("duvod"), "next_step": it.get("dalsi_krok"),
                "public": bool(it.get("verejne")), "person_ids": sorted(set(item_persons.get(it["id"], []))),
                "extra": {},
            }
            for it in old_research_items
        }
    reqs_out = {
        rq["id"]: {"id": rq["id"], "source_id": rq.get("zdroj"), "status": rq.get("stav") or ""}
        for rq in old_research_requests
    }
    if research_raw:
        for rid, request in research_raw.get("zadosti", {}).items():
            if rid in reqs_out:
                reqs_out[rid]["item_ids"] = request.get("polozky", [])
    write_json_atomic(os.path.join(res_dir, "sources.json"), sources_out)
    write_json_atomic(os.path.join(res_dir, "items.json"), items_out)
    write_json_atomic(os.path.join(res_dir, "requests.json"), reqs_out)

    ud_pol_map: Dict[str, List[str]] = defaultdict(list)
    for up in old_research_event_items:
        ud_pol_map[up["udalost"]].append(up["polozka"])
    ev_jsonl_path = os.path.join(res_dir, "events.jsonl")
    if os.path.exists(ev_jsonl_path):
        os.unlink(ev_jsonl_path)
    raw_events = {ev["id"]: ev for ev in legacy_research_module.serazene(research_raw["udalosti"])} if research_raw else {}
    for ev in old_research_events:
        raw = raw_events.get(ev["id"], {})
        append_jsonl(ev_jsonl_path, {
            "id": ev["id"], "date": ev.get("datum"), "recorded_at": ev.get("zapsano"),
            "kind": ev.get("druh") or "", "source_id": ev.get("zdroj"), "request_id": ev.get("zadost"),
            "text": ev.get("text") or "", "public_text": ev.get("verejny_text"),
            "item_ids": sorted(set(ud_pol_map.get(ev["id"], []))),
            "reason": raw.get("duvod"), "result": raw.get("vysledek"), "next_step": raw.get("dalsi_krok"),
        })

    # 11. log/YYYY-MM.jsonl (from research_log.md sections + hledani.json)
    log_dir = os.path.join(store.data_dir, "log")
    if os.path.isdir(log_dir):
        for fn in os.listdir(log_dir):
            if fn.endswith(".jsonl"):
                os.unlink(os.path.join(log_dir, fn))
    history_path = os.path.join(res_dir, "coverage-history.jsonl")
    if os.path.exists(history_path):
        os.unlink(history_path)
    history_entries = migrate_history_rows(old_history, old_history_links, gid_to_pid)
    history_by_source = {entry['source']: entry for entry in history_entries}
    used_history = set()
    if os.path.isfile(os.path.join(src_data, "fary.json")):
        shutil.copy2(os.path.join(src_data, "fary.json"), os.path.join(store.data_dir, "fary.json"))
    log_count = 0
    rlog_path = os.path.join(src_data, "research_log.md")
    if os.path.isfile(rlog_path):
        with open(rlog_path, encoding="utf-8-sig", errors="replace") as f:
            raw_md = f.read()
        sections = re.split(r"(?=^## )", raw_md, flags=re.M)
        for idx, sec in enumerate(sections, 1):
            sec = sec.strip()
            if not sec:
                continue
            head = sec.splitlines()[0]
            m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", head)
            m_cz = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", head)
            if m_iso:
                ym, ldate = f"{m_iso.group(1)}-{m_iso.group(2)}", m_iso.group(0)
            elif m_cz:
                ym = f"{m_cz.group(3)}-{int(m_cz.group(2)):02d}"
                ldate = f"{m_cz.group(3)}-{int(m_cz.group(2)):02d}-{int(m_cz.group(1)):02d}"
            else:
                ym, ldate = "legacy", ""
            log_count += 1
            section_entry = {
                "id": f"rlog_{idx:05d}", "date": ldate, "volume_id": None,
                "scans": "", "result": "", "person_ids": [], "record_ids": [], "text": sec,
                "persons": [], "outcome": "unspecified", "matches_complete": True,
            }
            append_jsonl(store.log_month_path(ym), section_entry)
    for idx, h in enumerate(searches_raw, 1):
        log_count += 1
        log_entry = {
            "id": f"hledani_{idx:04d}",
            "date": (h.get("denik") or {}).get("datum", ""),
            "volume_id": h.get("svazek"),
            "scans": str(h.get("snimky") or ""),
            "result": (h.get("nalezeno") or {}).get("text", ""),
            "person_ids": [k_to_pid[int(h["k"])]] if h.get("k") and int(h["k"]) in k_to_pid else [],
            "record_ids": [],
            "text": f"{h.get('kniha', '')} – {h.get('co', '')}", "persons": [], "outcome": "unspecified", "matches_complete": True,
        }
        match = history_by_source.get(f'hledani.json#{idx}')
        if match:
            log_entry.update({k: v for k, v in match.items() if k not in ('text', 'date')})
            used_history.add(match['id'])
        append_jsonl(store.log_month_path("legacy"), log_entry)
    for entry in history_entries:
        if entry['id'] in used_history:
            continue
        log_count += 1
        append_jsonl(store.log_month_path("legacy"), entry)

    # 12. copy narrative markdown (pribeh.md, novinky.md, zajimavosti.md, pribehy/)
    import shutil
    for md_name in ("pribeh.md", "novinky.md", "zajimavosti.md"):
        src_md = os.path.join(src_data, md_name)
        if os.path.isfile(src_md):
            shutil.copy2(src_md, os.path.join(store.data_dir, md_name))
    src_stories = os.path.join(src_data, "pribehy")
    dst_stories = os.path.join(store.data_dir, "pribehy")
    if os.path.isdir(src_stories):
        if os.path.exists(dst_stories):
            shutil.rmtree(dst_stories)
        shutil.copytree(src_stories, dst_stories)

    # 13. empty exceptions.json
    write_json_atomic(store.exceptions_path(), [])

    # Sync new SQLite + run reasoner
    db_path = default_db_path(dst_root)
    sync_res = sync_db(dst_root, db_path=db_path, force=True)
    con_new = connect_db(db_path, read_only=False)
    try:
        reasoner_res = run_reasoner(con_new, write_results=True, only_main_component=True)
        legacy_record_sets = {gid_to_pid[gid]: set(records) for gid, records in old_coverage_records.items()
                              if gid in gid_to_pid}
        migrated_record_sets = defaultdict(set)
        for pid, rec_id in con_new.execute("SELECT DISTINCT person_id, record_id FROM person_records"):
            migrated_record_sets[pid].add(rec_id)
        extra_links = {pid: sorted(records - legacy_record_sets.get(pid, set()))
                       for pid, records in migrated_record_sets.items()
                       if records - legacy_record_sets.get(pid, set())}
        write_json_atomic(os.path.join(res_dir, "coverage-legacy-extra.json"), extra_links)
        counts = {
            "persons": con_new.execute("SELECT COUNT(*) FROM persons").fetchone()[0],
            "main_component": con_new.execute("SELECT COUNT(*) FROM person_computed WHERE in_main_component=1").fetchone()[0],
            "direct_ancestors": con_new.execute("SELECT COUNT(*) FROM person_computed WHERE is_direct_ancestor=1").fetchone()[0],
            "relationships": con_new.execute("SELECT COUNT(*) FROM relationships").fetchone()[0],
            "events": con_new.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "records": con_new.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            "volumes": con_new.execute("SELECT COUNT(*) FROM volumes").fetchone()[0],
            "places": con_new.execute("SELECT COUNT(*) FROM places").fetchone()[0],
            "addresses": con_new.execute("SELECT COUNT(*) FROM addresses").fetchone()[0],
            "research_items": con_new.execute("SELECT COUNT(*) FROM research_items").fetchone()[0],
            "search_log": log_count,
            "inferred_birth_windows": con_new.execute(
                "SELECT COUNT(*) FROM person_computed WHERE birth_year IS NULL AND est_birth_min IS NOT NULL AND est_birth_max IS NOT NULL"
            ).fetchone()[0],
        }
    finally:
        con_new.close()
    # The sidecar above lands in data/research/ after the sync; record it so the next sync has nothing to do.
    sync_db(dst_root, db_path=db_path)

    return {
        "dst_root": dst_root,
        "db_path": db_path,
        "sync": sync_res,
        "counts": counts,
        "side_links": side_stats,
        "reasoner_summary": {
            "hard_count": reasoner_res["hard_count"],
            "soft_count": reasoner_res["soft_count"],
            "info_count": reasoner_res["info_count"],
            "sample_hard": reasoner_res["hard"][:10],
            "sample_soft": reasoner_res["soft"][:10],
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Deterministic v1 migration to canonical genealogy-engine format")
    ap.add_argument("--src", default=".", help="Legacy project root")
    ap.add_argument("--dst", required=True, help="Target clean output directory (must differ from --src)")
    args = ap.parse_args(argv)
    res = migrate_workspace(args.src, args.dst)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
