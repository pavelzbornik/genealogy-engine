"""Shared country-agnostic open-data search, classification, clustering, and batch emission.

Connects the Czech (`engine/adapters/cz/open_data.py`) and French
(`engine/adapters/fr/open_data.py`) adapters through one pipeline:
  1. Load workspace surnames, places, and existing persons (read-only).
  2. Classify surnames as ``small_local`` vs ``common`` using configurable national
     counts, geographic radius (via ``PlaceIndexProvider``), and big-city guard.
  3. Search local official extracts read-only (no large network downloads).
  4. Cluster cross-dataset appearances with stated certainty and enforce the undated
     same-municipality ``< 18`` merge guard.
  5. Run the mandatory privacy, opt-out, allowlist, and age/date validator.
  6. Match candidates against existing workspace persons (avoiding duplicates of
     existing tree, ``Iod_cz_*``, and ``od_*`` entries) and surface shared-organisation
     research hints.
  7. Emit a dry-run report by default, or write ``report.json``, ``org_refs.json``,
     and ``batch.json`` into an explicit output directory (guarded by ``--confirm-bulk``).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..adapters.common.open_data_validator import (
    BulkImportBlockedError,
    DEFAULT_BULK_THRESHOLD,
    can_merge_undated_candidate,
    check_bulk_threshold,
    compute_default_living,
    is_adult_role_entry,
    parse_iso_date,
    validate_open_data_person,
)
from ..adapters.cz.open_data import (
    CZ_BIG_CITIES,
    CZ_VOLUMES,
    cz_cache_status,
    expand_cz_surname_variants,
    search_cz_open_data,
    surname_stem_cz,
)
from ..adapters.fr.cog import FrCogProvider
from ..adapters.fr.open_data import (
    FR_BIG_CITIES,
    FR_VOLUMES,
    fr_cache_status,
    load_fr_surname_counts,
    norm_fr_surname,
    search_fr_open_data,
)
from .place_index import get_place_index_provider
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json
from .writer import ascii_id


def _fold(text: Any) -> str:
    s = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip()


def _fold_place(text: Any) -> str:
    s = _fold(text).replace("-", " ")
    s = re.sub(r"\bst\b\.?", "saint", s)
    s = re.sub(r"\bste\b\.?", "sainte", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_token(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(text))


_TITLE_TOKEN_RE = re.compile(
    r"^(?:ing|mgr|bc|bca|mudr|mddr|mvdr|judr|phdr|rndr|pharmdr|thdr|paeddr|doc|prof|dr|dis|phd|csc|drsc|mba|msc|bba|llm)$"
)


def _first_given(given: str) -> str:
    toks = [t for t in re.split(r"[\s,.-]+", _fold(given)) if t]
    for t in toks:
        if not _TITLE_TOKEN_RE.match(t):
            return t
    return toks[0] if toks else ""


def _surname_key(surname: str, country: str) -> str:
    if country.upper() == "CZ":
        return surname_stem_cz(surname)
    return norm_fr_surname(surname).lower()


def _load_workspace_surnames(workspace_root: str) -> Tuple[List[str], Dict[str, int]]:
    """Read target surnames and any stored national counts from data/surnames.json and project.json."""
    root = Path(workspace_root)
    names: List[str] = []
    seen: Set[str] = set()
    stored_counts: Dict[str, int] = {}

    def _add(raw: Any) -> None:
        s = str(raw or "").strip()
        k = _norm_token(s)
        if s and k and k not in seen:
            seen.add(k)
            names.append(s)

    surnames_doc = read_json(str(root / "data" / "surnames.json"), {}) or {}
    if isinstance(surnames_doc, dict):
        for entry in surnames_doc.values():
            if not isinstance(entry, dict):
                continue
            stats = entry.get("stats") if isinstance(entry.get("stats"), dict) else {}
            total = stats.get("total")
            for nm in entry.get("names") or []:
                _add(nm)
                if isinstance(total, int) and not isinstance(total, bool) and total > 0:
                    stored_counts[str(nm).strip()] = total

    proj = read_json(str(root / "project.json"), {}) or {}
    for line in proj.get("lineages") or []:
        if not isinstance(line, dict):
            continue
        forms = [f for f in (line.get("forms") or []) if isinstance(f, str) and f.strip()]
        if forms:
            for form in forms:
                _add(form)
        else:
            _add(line.get("name"))

    if not names:
        store = CanonicalStore(str(root))
        for _rel, path, kind in store.iter_canonical_files():
            if kind != "persons":
                continue
            shard = read_json(path, {}) or {}
            if isinstance(shard, dict):
                for p in shard.values():
                    if isinstance(p, dict):
                        _add(p.get("surname"))
                        _add(p.get("maiden_surname"))

    return names, stored_counts


def _load_workspace_places(workspace_root: str) -> Tuple[List[Tuple[float, float]], Dict[str, Tuple[float, float]], Dict[str, str]]:
    """Return ``(all_coords, folded_name -> (lat, lon), folded_name -> place_id)``."""
    store = CanonicalStore(workspace_root)
    places = read_json(store.places_path(), {}) or {}
    all_coords: List[Tuple[float, float]] = []
    coords_by_name: Dict[str, Tuple[float, float]] = {}
    id_by_name: Dict[str, str] = {}
    if not isinstance(places, dict):
        return all_coords, coords_by_name, id_by_name
    for pid, pl in places.items():
        if not isinstance(pl, dict):
            continue
        has_ll = pl.get("lat") is not None and pl.get("lon") is not None
        ll = (float(pl["lat"]), float(pl["lon"])) if has_ll else None
        if ll:
            all_coords.append(ll)
        for nm in [pl.get("name")] + list(pl.get("aliases") or []):
            for fn in (_fold(nm), _fold_place(nm)):
                if fn:
                    id_by_name.setdefault(fn, pid)
                    if ll:
                        coords_by_name.setdefault(fn, ll)
    return all_coords, coords_by_name, id_by_name


def _place_tokens(raw: Any) -> Set[str]:
    """Return folded place tokens including commune part of 'Dept, Commune' strings."""
    s = str(raw or "").strip()
    if not s:
        return set()
    out: Set[str] = set()
    for part in [s] + [p.strip() for p in s.split(",") if p.strip()]:
        fp = _fold_place(part)
        if fp:
            out.add(fp)
    return out


def _entry_years(entries: Sequence[Dict[str, Any]]) -> List[int]:
    years: List[int] = []
    for e in entries:
        for k in ("date_from", "record_date"):
            p = parse_iso_date(e.get(k))
            if p:
                years.append(p[0])
                break
    return years


def _lifespan_allows_undated(
    birth_dates: Iterable[str],
    birth_years: Iterable[int],
    death_years: Iterable[int],
    entries: Sequence[Dict[str, Any]],
) -> Tuple[bool, Optional[str]]:
    """Verify an undated candidate's dates are compatible with a dated person's birth/death."""
    b_dates = [b for b in birth_dates if b]
    b_years = [y for y in birth_years if isinstance(y, int) and not isinstance(y, bool)]
    d_years = [y for y in death_years if isinstance(y, int) and not isinstance(y, bool)]

    for bd in b_dates:
        ok, reason = can_merge_undated_candidate(bd, None, entries)
        if not ok:
            return False, reason
    if not b_dates:
        for by in b_years:
            ok, reason = can_merge_undated_candidate(None, by, entries)
            if not ok:
                return False, reason

    ev_years = _entry_years(entries)
    if ev_years and b_years:
        min_by = min(b_years)
        if any(ey - min_by > 110 for ey in ev_years):
            return False, "lifespan_exceeded"
    if ev_years and d_years:
        max_dy = max(d_years)
        for e in entries:
            if not is_adult_role_entry(e):
                continue
            for k in ("date_from", "record_date"):
                p = parse_iso_date(e.get(k))
                if p and p[0] > max_dy:
                    return False, "record_after_death"
    return True, None


_REC_ICO_RE = re.compile(r"[?&]ico=(\d{8})\b")
_REC_SIREN_RE = re.compile(r"/entreprise/(\d{9})\b")
_REC_LEONORE_RE = re.compile(r"/notice/(\d+)\b")


def _extract_url_keys(url: str) -> Set[str]:
    u = str(url or "").strip()
    if not u:
        return set()
    keys: Set[str] = set()
    m = _REC_ICO_RE.search(u)
    if m:
        keys.add(f"ico:{m.group(1)}")
    m = _REC_SIREN_RE.search(u)
    if m:
        keys.add(f"siren:{m.group(1)}")
    m = _REC_LEONORE_RE.search(u)
    if m:
        keys.add(f"leonore:{m.group(1)}")
    return keys


def _load_existing_persons(workspace_root: str, country: str) -> List[Dict[str, Any]]:
    """Load existing workspace persons with birth/death years, dates, places, and source keys for deduplication."""
    store = CanonicalStore(workspace_root)
    persons: Dict[str, Dict[str, Any]] = {}
    places = read_json(store.places_path(), {}) or {}
    place_name_by_id = {
        pid: _fold_place(pl.get("name"))
        for pid, pl in (places.items() if isinstance(places, dict) else [])
        if isinstance(pl, dict) and pl.get("name")
    }

    rec_keys_by_id: Dict[str, Set[str]] = {}
    for _rel, path, kind in store.iter_canonical_files():
        if kind != "records":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for rid, rec in shard.items():
            if not isinstance(rec, dict):
                continue
            rkeys = _extract_url_keys(str(rec.get("url") or ""))
            if rkeys:
                rec_keys_by_id[rid] = rkeys

    for _rel, path, kind in store.iter_canonical_files():
        if kind != "persons":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for pid, p in shard.items():
            if not isinstance(p, dict):
                continue
            surnames = [s for s in (p.get("surname"), p.get("maiden_surname")) if s]
            persons[pid] = {
                "id": pid,
                "given_name": str(p.get("given_name") or ""),
                "first_given": _first_given(str(p.get("given_name") or "")),
                "surname": str(p.get("surname") or ""),
                "surname_keys": {_surname_key(s, country) for s in surnames if _surname_key(s, country)},
                "birth_dates": set(),
                "birth_years": set(),
                "death_dates": set(),
                "death_years": set(),
                "places": set(),
                "source_keys": set(),
            }

    for _rel, path, kind in store.iter_canonical_files():
        if kind != "events":
            continue
        shard = read_json(path, {}) or {}
        if not isinstance(shard, dict):
            continue
        for ev in shard.values():
            if not isinstance(ev, dict) or ev.get("status") == "superseded":
                continue
            ek = str(ev.get("kind") or "")
            d = ev.get("date") or {}
            iso = str(d.get("iso") or "").strip() if isinstance(d, dict) else ""
            yr = d.get("year") if isinstance(d, dict) and isinstance(d.get("year"), int) and not isinstance(d.get("year"), bool) else None
            pl_id = ev.get("place_id")
            pl_fn = place_name_by_id.get(pl_id, "") if isinstance(pl_id, str) else ""
            ev_skeys: Set[str] = set()
            for evi in ev.get("evidence") or []:
                if isinstance(evi, dict) and evi.get("record_id") in rec_keys_by_id:
                    ev_skeys.update(rec_keys_by_id[evi["record_id"]])
            for part in ev.get("participants") or []:
                if not isinstance(part, dict) or part.get("role") != "principal":
                    continue
                pid = part.get("person_id")
                rec = persons.get(pid)
                if not rec:
                    continue
                if pl_fn:
                    rec["places"].add(pl_fn)
                if ev_skeys:
                    rec["source_keys"].update(ev_skeys)
                if ek in ("birth", "baptism"):
                    if iso and len(iso) == 10:
                        rec["birth_dates"].add(iso)
                    if yr is not None:
                        rec["birth_years"].add(yr)
                elif ek in ("death", "burial"):
                    if iso and len(iso) == 10:
                        rec["death_dates"].add(iso)
                    if yr is not None:
                        rec["death_years"].add(yr)

    return list(persons.values())


def classify_surnames(
    surnames: Sequence[str],
    entries: Sequence[Dict[str, Any]],
    *,
    country: str,
    national_counts: Optional[Dict[str, int]] = None,
    workspace_coords: Sequence[Tuple[float, float]] = (),
    workspace_place_coords: Optional[Dict[str, Tuple[float, float]]] = None,
    place_provider: Any = None,
    place_index_path: Optional[str] = None,
    max_national_count: int = 2500,
    max_radius_km: float = 80.0,
    big_city_share_threshold: float = 0.5,
) -> Dict[str, Dict[str, Any]]:
    """Classify each surname as ``small_local`` vs ``common`` with transparent metrics."""
    cc = country.upper()
    big_cities = CZ_BIG_CITIES if cc == "CZ" else FR_BIG_CITIES
    nat = national_counts or {}
    ws_map = workspace_place_coords or {}

    by_key: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in entries:
        sk = _surname_key(str(e.get("surname") or ""), cc)
        if sk:
            by_key[sk].append(e)

    # Resolve place coordinates via workspace map or PlaceIndexProvider
    coord_cache: Dict[str, Optional[Tuple[float, float]]] = {}

    def _resolve_coord(muni: str, muni_code: Optional[str]) -> Optional[Tuple[float, float]]:
        cache_k = f"{muni_code or ''}|{_fold(muni)}"
        if cache_k in coord_cache:
            return coord_cache[cache_k]
        ll = ws_map.get(_fold(muni))
        if ll is None and place_provider is not None:
            cands = []
            if muni_code:
                cands = place_provider.lookup_by_code(muni_code, index_path=place_index_path)
            if not cands and muni:
                cands = place_provider.lookup_by_name(muni, index_path=place_index_path)
            if len(cands) == 1 and (cands[0].lat != 0.0 or cands[0].lon != 0.0):
                ll = (cands[0].lat, cands[0].lon)
        coord_cache[cache_k] = ll
        return ll

    results: Dict[str, Dict[str, Any]] = {}
    for sn in surnames:
        sk = _surname_key(sn, cc)
        sn_entries = by_key.get(sk, [])
        nat_cnt = nat.get(sn)
        if nat_cnt is None:
            for k, v in nat.items():
                if _surname_key(k, cc) == sk:
                    nat_cnt = v
                    break

        muni_list = [_fold(e.get("municipality")) for e in sn_entries if _fold(e.get("municipality"))]
        big_city_hits = sum(1 for m in muni_list if m in big_cities)
        big_city_share = (big_city_hits / len(muni_list)) if muni_list else 0.0

        # Compute median / max distance from hit municipalities to nearest workspace place
        dists: List[float] = []
        if workspace_coords:
            for e in sn_entries:
                ll = _resolve_coord(str(e.get("municipality") or ""), e.get("municipality_code"))
                if ll:
                    d_min = min(_haversine_km(ll[0], ll[1], wl[0], wl[1]) for wl in workspace_coords)
                    dists.append(d_min)
        median_km = round(sorted(dists)[len(dists) // 2], 1) if dists else None

        reasons: List[str] = []
        is_common = False
        if nat_cnt is not None and nat_cnt > max_national_count:
            is_common = True
            reasons.append(f"national_count={nat_cnt} > {max_national_count}")
        if median_km is not None and median_km > max_radius_km:
            is_common = True
            reasons.append(f"median_distance_km={median_km} > {max_radius_km}")
        if len(muni_list) >= 4 and big_city_share >= big_city_share_threshold:
            is_common = True
            reasons.append(f"big_city_share={big_city_share:.2f} >= {big_city_share_threshold}")

        results[sn] = {
            "classification": "common" if is_common else "small_local",
            "entry_count": len(sn_entries),
            "national_count": nat_cnt,
            "median_distance_km": median_km,
            "big_city_share": round(big_city_share, 3),
            "reasons": reasons,
        }
    return results


def _cluster_entries(entries: Sequence[Dict[str, Any]], country: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Cluster open-data entries into candidate persons, enforcing the undated <18 merge guard."""
    clusters: List[Dict[str, Any]] = []
    blocked_merges: List[Dict[str, Any]] = []

    # Process dated entries before undated ones so dated clusters are established first
    def _sort_key(e: Dict[str, Any]) -> Tuple[int, int, str, str]:
        has_bd = 0 if e.get("birth_date") else 1
        has_by = 0 if e.get("birth_year") is not None else 1
        return (has_bd, has_by, _surname_key(str(e.get("surname") or ""), country), _first_given(str(e.get("given_name") or "")))

    for entry in sorted(entries, key=_sort_key):
        sk = _surname_key(str(entry.get("surname") or ""), country)
        fg = _first_given(str(entry.get("given_name") or ""))
        b_date = entry.get("birth_date")
        b_year = entry.get("birth_year")
        d_date = entry.get("death_date")
        muni = _fold(entry.get("municipality"))
        if not sk or not fg:
            continue

        matched_cluster: Optional[Dict[str, Any]] = None
        match_certainty = "possible"

        for cl in clusters:
            if cl["surname_key"] != sk or cl["first_given"] != fg:
                continue
            # Never merge conflicting exact YYYY-MM-DD birth or death dates
            if (
                b_date and len(b_date) == 10
                and cl["birth_date"] and len(cl["birth_date"]) == 10
                and b_date != cl["birth_date"]
            ):
                continue
            if (
                d_date and len(d_date) == 10
                and cl["death_date"] and len(cl["death_date"]) == 10
                and d_date != cl["death_date"]
            ):
                continue
            e_dy = entry.get("death_year")
            if e_dy is not None and cl["death_year"] is not None and abs(e_dy - cl["death_year"]) > 1:
                continue
            # 1. Exact birth date match -> strong
            if b_date and cl["birth_date"] and b_date == cl["birth_date"]:
                matched_cluster = cl
                match_certainty = "strong"
                break
            # 2. Exact death date match (and compatible birth year if both present) -> strong
            if d_date and cl["death_date"] and d_date == cl["death_date"]:
                if b_year is None or cl["birth_year"] is None or abs(b_year - cl["birth_year"]) <= 1:
                    matched_cluster = cl
                    match_certainty = "strong"
                    break
            # 3. Same birth year (±1 when approx) + same municipality -> probable
            if b_year is not None and cl["birth_year"] is not None:
                tol = 1 if (entry.get("birth_approx") or cl["birth_approx"]) else 0
                if abs(b_year - cl["birth_year"]) <= tol and (not muni or not cl["municipality_fold"] or muni == cl["municipality_fold"]):
                    matched_cluster = cl
                    match_certainty = "probable"
                    break
            # 4. Undated entry + dated cluster in same municipality -> check <18 & lifespan merge guard!
            if b_date is None and b_year is None and (cl["birth_date"] or cl["birth_year"] is not None or cl["death_year"] is not None):
                if muni and cl["municipality_fold"] and muni == cl["municipality_fold"]:
                    ok, reason = _lifespan_allows_undated(
                        [cl["birth_date"]] if cl["birth_date"] else [],
                        [cl["birth_year"]] if cl["birth_year"] is not None else [],
                        [cl["death_year"]] if cl["death_year"] is not None else [],
                        [entry],
                    )
                    if not ok:
                        blocked_merges.append({
                            "source_id": entry.get("source_id"),
                            "candidate_key": cl["person_key"],
                            "reason": reason,
                        })
                        continue
                    matched_cluster = cl
                    match_certainty = "possible"
                    break
            # 5. Both undated, same municipality -> possible
            if b_date is None and b_year is None and cl["birth_date"] is None and cl["birth_year"] is None:
                if muni and cl["municipality_fold"] and muni == cl["municipality_fold"]:
                    matched_cluster = cl
                    match_certainty = "possible"
                    break

        if matched_cluster is not None:
            matched_cluster["sources"].append(entry)
            if not matched_cluster["birth_date"] and b_date:
                matched_cluster["birth_date"] = b_date
            if matched_cluster["birth_year"] is None and b_year is not None:
                matched_cluster["birth_year"] = b_year
            if not matched_cluster["death_date"] and d_date:
                matched_cluster["death_date"] = d_date
            if matched_cluster["death_year"] is None and entry.get("death_year") is not None:
                matched_cluster["death_year"] = entry.get("death_year")
            if not matched_cluster["municipality"] and entry.get("municipality"):
                matched_cluster["municipality"] = entry.get("municipality")
                matched_cluster["municipality_fold"] = muni
            if not matched_cluster["municipality_code"] and entry.get("municipality_code"):
                matched_cluster["municipality_code"] = entry.get("municipality_code")
            if match_certainty == "strong" or (match_certainty == "probable" and matched_cluster["certainty"] == "possible"):
                matched_cluster["certainty"] = match_certainty
        else:
            key_parts = [
                sk, fg, str(b_date or b_year or ""), str(d_date or ""), muni,
            ]
            if b_date is None and b_year is None and not d_date and not muni:
                key_parts.append(str(entry.get("source_id") or ""))
            key_raw = "|".join(key_parts)
            pkey = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:10]
            clusters.append({
                "person_key": pkey,
                "surname_key": sk,
                "first_given": fg,
                "given_name": str(entry.get("given_name") or "").strip(),
                "surname": str(entry.get("surname") or "").strip(),
                "sex": str(entry.get("sex") or "U"),
                "birth_date": b_date,
                "birth_year": b_year,
                "birth_approx": bool(entry.get("birth_approx")),
                "death_date": d_date,
                "death_year": entry.get("death_year"),
                "municipality": str(entry.get("municipality") or "").strip(),
                "municipality_fold": muni,
                "municipality_code": entry.get("municipality_code"),
                "birth_place": str(entry.get("birth_place") or "").strip(),
                "birth_place_code": entry.get("birth_place_code"),
                "death_place": str(entry.get("death_place") or "").strip(),
                "death_place_code": entry.get("death_place_code"),
                "certainty": "strong" if b_date else ("probable" if b_year is not None else "possible"),
                "sources": [entry],
            })

    return clusters, blocked_merges


def _match_existing_person(
    candidate: Dict[str, Any],
    existing_persons: Sequence[Dict[str, Any]],
    country: str,
) -> Optional[Tuple[str, str]]:
    """Match a candidate against existing workspace persons (including Iod_cz_* and od_*).

    Returns ``(existing_person_id, match_basis)`` or ``None``.
    """
    sk = _surname_key(candidate["surname"], country)
    fg = _first_given(candidate["given_name"])
    b_date = candidate.get("birth_date")
    b_year = candidate.get("birth_year")
    d_date = candidate.get("death_date")
    d_year = candidate.get("death_year")
    muni = _fold_place(candidate.get("municipality"))
    cand_places = {p for p in (muni, _fold_place(candidate.get("birth_place")), _fold_place(candidate.get("death_place"))) if p}
    cand_skeys: Set[str] = set()
    for src in candidate.get("sources") or []:
        if not isinstance(src, dict):
            continue
        if src.get("ico"):
            cand_skeys.add(f"ico:{src['ico']}")
        if src.get("siren"):
            cand_skeys.add(f"siren:{src['siren']}")
        cand_skeys.update(_extract_url_keys(str(src.get("url") or "")))

    for ex in existing_persons:
        if sk not in ex["surname_keys"] or fg != ex["first_given"]:
            continue
        if cand_skeys and ex.get("source_keys") and bool(cand_skeys & ex["source_keys"]):
            return ex["id"], "existing_source_id"
        # Track exact YYYY-MM-DD conflicts so conflicting exact dates never fall back to year-only matches
        birth_exact_conflict = bool(
            b_date and len(b_date) == 10 and ex["birth_dates"] and b_date not in ex["birth_dates"]
        )
        death_exact_conflict = bool(
            d_date and len(d_date) == 10 and ex["death_dates"] and d_date not in ex["death_dates"]
        )
        if b_date and len(b_date) == 10 and b_date in ex["birth_dates"]:
            return ex["id"], "exact_birth_date"
        if not birth_exact_conflict and d_date and len(d_date) == 10 and d_date in ex["death_dates"]:
            if b_year is None or not ex["birth_years"] or any(abs(b_year - y) <= 1 for y in ex["birth_years"]):
                return ex["id"], "exact_death_date"
        if not birth_exact_conflict and not death_exact_conflict and b_year is not None and ex["birth_years"]:
            tol = 1 if candidate.get("birth_approx") else 0
            if any(abs(b_year - y) <= tol for y in ex["birth_years"]):
                if not cand_places or not ex["places"] or bool(cand_places & ex["places"]):
                    return ex["id"], "birth_year_and_place"
        if not birth_exact_conflict and not death_exact_conflict and d_year is not None and d_year in ex["death_years"]:
            if not cand_places or not ex["places"] or bool(cand_places & ex["places"]):
                return ex["id"], "death_year_and_place"
        if b_date is None and b_year is None and d_date is None and d_year is None:
            if cand_places and ex["places"] and bool(cand_places & ex["places"]):
                ok, _reason = _lifespan_allows_undated(
                    ex["birth_dates"],
                    ex["birth_years"],
                    ex["death_years"],
                    candidate.get("sources") or [],
                )
                if ok:
                    return ex["id"], "name_and_municipality"
    return None


def _build_date_dict(
    date_from: Any,
    date_to: Any = None,
    *,
    approx: bool = False,
) -> Optional[Dict[str, Any]]:
    """Build a canonical engine date object accepted by `validate_record_bundle`."""
    p = parse_iso_date(date_from)
    if p is None:
        return None
    y, mo, dy = p
    if mo is not None and dy is not None:
        d: Dict[str, Any] = {
            "iso": f"{y:04d}-{mo:02d}-{dy:02d}",
            "year": y,
            "month": mo,
            "day": dy,
            "precision": "exact",
        }
    elif mo is not None:
        d = {
            "iso": f"{y:04d}-{mo:02d}",
            "year": y,
            "month": mo,
            "precision": "month",
        }
    else:
        d = {
            "iso": f"{y:04d}",
            "year": y,
            "precision": "about" if approx else "year",
        }
    p_to = parse_iso_date(date_to)
    if p_to is not None and p_to[0] >= y:
        d["year_end"] = p_to[0]
    return d


def _safe_id(prefix: str, raw: str, seen: Set[str]) -> str:
    base = ascii_id(f"{prefix}{raw}")
    if not base:
        base = f"{prefix}{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]}"
    cand = base
    n = 2
    while cand in seen:
        cand = f"{base}_{n}"
        n += 1
    seen.add(cand)
    return cand


def _build_batch_and_org_refs(
    new_candidates: Sequence[Dict[str, Any]],
    matched_candidates: Sequence[Dict[str, Any]],
    *,
    country: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Build valid per-person `engine batch` steps and Phase 3 `org_refs.json`."""
    cc = country.upper()
    vol_defs = CZ_VOLUMES if cc == "CZ" else FR_VOLUMES
    steps: List[Dict[str, Any]] = []
    org_refs: Dict[str, Dict[str, Any]] = {}
    used_volumes: Set[str] = set()
    seen_rids: Set[str] = set()
    seen_eids: Set[str] = set()
    seen_pids: Set[str] = set()

    # Only upsert volumes actually referenced by emitted new_candidates steps
    for cand in new_candidates:
        for e in cand.get("sources") or []:
            ds = str(e.get("dataset") or "")
            if ds in vol_defs and ds not in used_volumes:
                used_volumes.add(ds)
                vd = vol_defs[ds]
                vol_entry: Dict[str, Any] = {
                    "id": vd["id"],
                    "archive": vd["archive"],
                    "portal": vd["portal"],
                    "title": vd["title"],
                    "url": vd["url"],
                    "kind": "database",
                }
                if vd.get("private"):
                    vol_entry["private"] = True
                steps.append({
                    "op": "registry upsert",
                    "kind": "volumes",
                    "id": vd["id"],
                    "entry": vol_entry,
                })

    for cand in new_candidates:
        prefix = "Iod_cz_" if cc == "CZ" else "od_fr_"
        pid = _safe_id(prefix, str(cand["person_key"]), seen_pids)
        note = (
            "Náhodný nález z českých otevřených dat (vztah k naší rodině nedoložen)."
            if cc == "CZ"
            else "Mention issue de données publiques (aucun lien de parenté établi)."
        )
        sex = cand.get("sex") if cand.get("sex") in ("M", "F", "U") else "U"
        full_name = " ".join(p for p in (cand["given_name"], cand["surname"]) if p).strip()

        for idx, e in enumerate(cand.get("sources") or [], 1):
            rid = _safe_id("rec_", str(e["source_id"]), seen_rids)
            eid = _safe_id("ev_", str(e["source_id"]), seen_eids)
            ev_kind = str(e.get("event_kind") or "other")
            rec_date = _build_date_dict(e.get("record_date"))
            ev_date = _build_date_dict(e.get("date_from") or e.get("record_date"), e.get("date_to"))
            conf = str(e.get("confidence") or "prob")

            rec_obj: Dict[str, Any] = {
                "id": rid,
                "volume_id": e["volume_id"],
                "kind": ev_kind,
                "title": e["title"],
                "summary": e["summary"],
                "url": e.get("url") or "",
                "private": bool(e.get("private")),
            }
            if rec_date:
                rec_obj["date"] = rec_date

            ev_obj: Dict[str, Any] = {
                "id": eid,
                "kind": ev_kind,
                "status": "accepted",
                "detail": e.get("summary") or "",
                "participants": [{"person_id": pid, "role": "principal"}],
                "evidence": [{"record_id": rid, "confidence": conf}],
            }
            if ev_date:
                ev_obj["date"] = ev_date

            events: List[Dict[str, Any]] = [ev_obj]
            if idx == 1 and ev_kind != "birth":
                b_raw = cand.get("birth_date") or (
                    str(cand["birth_year"]) if cand.get("birth_year") is not None else None
                )
                b_date_obj = _build_date_dict(b_raw, approx=bool(cand.get("birth_approx")))
                if b_date_obj:
                    birth_ev: Dict[str, Any] = {
                        "id": _safe_id("ev_birth_", pid, seen_eids),
                        "kind": "birth",
                        "status": "accepted",
                        "date": b_date_obj,
                        "participants": [{"person_id": pid, "role": "principal"}],
                        "evidence": [{"record_id": rid, "confidence": conf}],
                    }
                    if rec_date:
                        birth_ev["date_mismatch_note"] = (
                            "Birth date stated in a later public register record."
                        )
                    events.append(birth_ev)

            bundle: Dict[str, Any] = {
                "record": rec_obj,
                "events": events,
            }
            if idx == 1:
                bundle["new_persons"] = [{
                    "id": pid,
                    "given_name": cand["given_name"],
                    "surname": cand["surname"],
                    "full_name": full_name,
                    "sex": sex,
                    "living_override": bool(cand["is_living"]),
                    "notes": note,
                }]

            steps.append({
                "op": "record apply",
                "bundle": bundle,
            })

            has_org_ref = (
                bool(e.get("ico"))
                or bool(e.get("siren"))
                or e.get("organization_kind") == "military_unit"
                or (
                    e.get("organization_kind") == "municipality"
                    and bool(e.get("municipality_code"))
                    and bool(e.get("organization_name"))
                )
            )
            if not e.get("private") and has_org_ref:
                org_refs[rid] = {
                    "ico": e.get("ico"),
                    "siren": e.get("siren"),
                    "official_id": (
                        e.get("ico")
                        or e.get("siren")
                        or (
                            f"commune:{e['municipality_code']}"
                            if e.get("organization_kind") == "municipality" and e.get("municipality_code")
                            else e.get("organization_name")
                        )
                    ),
                    "official_name": e.get("organization_name"),
                    "kind": "sole_trader" if e.get("is_sole_trader") else (e.get("organization_kind") or "other"),
                    "seat_municipality": e.get("municipality") or "",
                    "municipality_code": e.get("municipality_code"),
                    "role": e.get("role") or "",
                    "from": e.get("date_from"),
                    "to": e.get("date_to"),
                    "source_dataset": e.get("dataset"),
                }

    return {"steps": steps}, org_refs


def open_data_status(country: str, *, data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Inspect local open-data cache and place-index availability without downloading."""
    cc = country.strip().upper()
    if cc == "CZ":
        default_dir = str(Path.home() / "data" / "czech-open-data")
        st = cz_cache_status(data_dir or default_dir)
    elif cc == "FR":
        default_dir = str(Path.home() / "data" / "french-open-data")
        st = fr_cache_status(data_dir or default_dir)
    else:
        raise ValueError(f"Unsupported open-data country '{country}' (supported: cz, fr)")
    prov = get_place_index_provider(cc)
    st["place_index"] = prov.status() if prov is not None else {"built": False}
    return st


def open_data_search(
    workspace_root: str,
    *,
    country: str,
    data_dir: str,
    surnames: Optional[Sequence[str]] = None,
    datasets: Optional[Sequence[str]] = None,
    include_sirene: bool = False,
    include_elus: bool = False,
    max_national_count: int = 2500,
    max_radius_km: float = 80.0,
    bulk_threshold: int = DEFAULT_BULK_THRESHOLD,
    confirm_bulk: bool = False,
    out_dir: Optional[str] = None,
    cog_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run read-only open-data search, validation, clustering, dedup, and optional batch export."""
    cc = country.strip().upper()
    if cc not in ("CZ", "FR"):
        raise ValueError(f"Unsupported open-data country '{country}' (supported: cz, fr)")

    ws_surnames, stored_counts = _load_workspace_surnames(workspace_root)
    target_surnames = list(surnames) if surnames else ws_surnames
    ws_coords, ws_place_coords, _ws_place_ids = _load_workspace_places(workspace_root)
    existing_persons = _load_existing_persons(workspace_root, cc)
    place_provider = get_place_index_provider(cc)

    proj = read_json(os.path.join(workspace_root, "project.json"), {}) or {}
    presumed_dead = int((proj.get("living_policy") or {}).get("presumed_dead_after_years", 100))

    national_counts: Dict[str, int] = dict(stored_counts)
    with contextlib.ExitStack() as stack:
        if cc == "CZ":
            raw_res = search_cz_open_data(
                data_dir,
                target_surnames,
                datasets=datasets or ("justice", "volby", "res", "psp", "udhpsh"),
            )
            excluded_opposition = 0
            excluded_non_diffusible = 0
            active_place_provider = place_provider if (place_provider and place_provider.is_built()) else None
            active_place_index = None
        else:
            for k, v in load_fr_surname_counts(data_dir, target_surnames).items():
                national_counts[k] = v
            cog_prov = FrCogProvider() if (cog_index_path or (place_provider and place_provider.is_built())) else None
            if cog_prov is not None and cog_prov.is_built(cog_index_path):
                stack.enter_context(cog_prov.session(cog_index_path))
            else:
                cog_prov = None
            raw_res = search_fr_open_data(
                data_dir,
                target_surnames,
                include_sirene=include_sirene,
                include_elus=include_elus,
                cog_provider=cog_prov,
                cog_index_path=cog_index_path,
            )
            excluded_opposition = raw_res.get("excluded_opposition", 0)
            excluded_non_diffusible = raw_res.get("excluded_non_diffusible", 0)
            active_place_provider = cog_prov
            active_place_index = cog_index_path

        raw_entries = raw_res["entries"]
        surname_classification = classify_surnames(
            target_surnames,
            raw_entries,
            country=cc,
            national_counts=national_counts,
            workspace_coords=ws_coords,
            workspace_place_coords=ws_place_coords,
            place_provider=active_place_provider,
            place_index_path=active_place_index,
            max_national_count=max_national_count,
            max_radius_km=max_radius_km,
        )

    # Filter entries for 'common' surnames to workspace places only (avoids national noise)
    common_keys = {
        _surname_key(sn, cc)
        for sn, info in surname_classification.items()
        if info.get("classification") == "common"
    }
    filtered_entries: List[Dict[str, Any]] = []
    common_filtered_out = 0
    if common_keys and _ws_place_ids:
        ws_place_keys = set(_ws_place_ids.keys())
        for e in raw_entries:
            sk = _surname_key(str(e.get("surname") or ""), cc)
            if sk in common_keys:
                places_e: Set[str] = set()
                for k in ("municipality", "birth_place", "death_place"):
                    places_e.update(_place_tokens(e.get(k)))
                if not (places_e & ws_place_keys):
                    common_filtered_out += 1
                    continue
            filtered_entries.append(e)
    else:
        filtered_entries = list(raw_entries)

    clusters, blocked_merges = _cluster_entries(filtered_entries, cc)

    new_candidates: List[Dict[str, Any]] = []
    matched_existing: List[Dict[str, Any]] = []
    rejected_candidates: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    org_to_persons: Dict[str, Set[str]] = defaultdict(set)
    org_names: Dict[str, str] = {}

    for cl in clusters:
        person_payload = {
            "person_key": cl["person_key"],
            "given_name": cl["given_name"],
            "surname": cl["surname"],
            "sex": cl["sex"],
            "birth_date": cl["birth_date"],
            "birth_year": cl["birth_year"],
            "birth_approx": cl["birth_approx"],
            "death_date": cl["death_date"],
            "death_year": cl["death_year"],
            "municipality": cl["municipality"],
            "municipality_code": cl["municipality_code"],
            "birth_place": cl["birth_place"],
            "birth_place_code": cl["birth_place_code"],
            "death_place": cl["death_place"],
            "death_place_code": cl["death_place_code"],
            "certainty": cl["certainty"],
            "confidence": "prob",
            "sources": cl["sources"],
        }
        person_payload["is_living"] = compute_default_living(
            person_payload, presumed_dead_after_years=presumed_dead,
        )
        vres = validate_open_data_person(
            person_payload, presumed_dead_after_years=presumed_dead,
        )
        for w in vres.warnings:
            warnings.append({"person_key": cl["person_key"], **w.to_dict()})

        if not vres.ok:
            rejected_candidates.append({
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "errors": [e.to_dict() for e in vres.errors],
                "rejected_entries": vres.rejected_entries,
            })
            continue

        person_payload["sources"] = vres.sanitized_entries
        if vres.rejected_entries:
            rejected_candidates.append({
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "partial": True,
                "rejected_entries": vres.rejected_entries,
            })

        ex_match = _match_existing_person(person_payload, existing_persons, cc)
        if ex_match is not None:
            ex_id, basis = ex_match
            person_payload["existing_person_id"] = ex_id
            matched_existing.append({
                "existing_person_id": ex_id,
                "match_basis": basis,
                "person_key": cl["person_key"],
                "name": f"{cl['given_name']} {cl['surname']}".strip(),
                "source_count": len(vres.sanitized_entries),
                "sources": vres.sanitized_entries,
            })
            person_ref = ex_id
        else:
            new_candidates.append(person_payload)
            person_ref = f"new:{cl['person_key']}"

        for e in vres.sanitized_entries:
            if e.get("is_sole_trader") or e.get("private"):
                continue
            oid_key = e.get("ico") or e.get("siren") or (
                _fold(e.get("organization_name")) if e.get("organization_kind") == "military_unit" else ""
            )
            if oid_key and e.get("organization_name"):
                org_to_persons[oid_key].add(person_ref)
                org_names[oid_key] = str(e["organization_name"])

    shared_org_hints = [
        {
            "org_key": ok,
            "organization_name": org_names[ok],
            "people_count": len(pids),
            "persons": sorted(pids),
            "note": "Research clue only; shared organisation does not prove family kinship.",
        }
        for ok, pids in sorted(org_to_persons.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(pids) >= 2
    ]

    report: Dict[str, Any] = {
        "dry_run": out_dir is None,
        "country": cc,
        "data_dir": str(Path(data_dir).expanduser().resolve()),
        "surnames_queried": target_surnames,
        "surname_classification": surname_classification,
        "datasets_searched": raw_res["datasets_searched"],
        "datasets_missing": raw_res["datasets_missing"],
        "counts_by_dataset": raw_res["counts_by_dataset"],
        "raw_entries_count": len(raw_entries),
        "common_surname_filtered_out": common_filtered_out,
        "clusters_count": len(clusters),
        "matched_existing_count": len(matched_existing),
        "new_candidates_count": len(new_candidates),
        "rejected_count": len(rejected_candidates),
        "blocked_undated_merges": blocked_merges,
        "excluded_opposition": excluded_opposition,
        "excluded_non_diffusible": excluded_non_diffusible,
        "warnings_count": len(warnings),
        "warnings": warnings[:100],
        "shared_organization_hints": shared_org_hints,
        "matched_existing": [
            {k: v for k, v in m.items() if k != "sources"} for m in matched_existing
        ],
        "new_candidates": new_candidates,
        "rejected": rejected_candidates,
    }

    if out_dir is not None:
        imported_existing = sum(
            1 for ex in existing_persons
            if str(ex.get("id") or "").startswith(("Iod_cz_", "od_"))
        )
        if imported_existing > 0:
            raise BulkImportBlockedError(
                f"Refusing to write batch.json for a workspace with {imported_existing} existing imported open-data "
                f"persons (Iod_cz_*/od_*): cross-matching against merged tree persons, official numbers, and existing "
                f"source records is pending acceptance verification to prevent duplicates."
            )
        check_bulk_threshold(
            len(new_candidates), confirm_bulk=confirm_bulk, threshold=bulk_threshold,
        )
        out_path = Path(out_dir).expanduser().resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        batch_doc, org_refs = _build_batch_and_org_refs(new_candidates, matched_existing, country=cc)
        (out_path / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_path / "batch.json").write_text(json.dumps(batch_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_path / "org_refs.json").write_text(json.dumps(org_refs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["emitted_files"] = {
            "report": str(out_path / "report.json"),
            "batch": str(out_path / "batch.json"),
            "org_refs": str(out_path / "org_refs.json"),
            "batch_steps": len(batch_doc["steps"]),
            "org_refs_count": len(org_refs),
        }

    return report
