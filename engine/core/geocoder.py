"""Country-agnostic place geocoder dispatching to country-specific adapters."""
from __future__ import annotations

import contextlib
import json
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .db import default_db_path, sync_db
from .place_index import (
    build_workspace_place_context,
    get_place_index_provider,
    resolve_place_from_index,
)
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"


def polite_fetch_json(url: str, timeout: int = 15) -> Any:
    """Fetch JSON over HTTP, enforcing per-host pacing and stop rules via `brake.wait_turn`."""
    from ..adapters.common import brake
    brake.wait_turn(url)
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fold_simple(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")


def lookup_nominatim_coords(
    *,
    name: Optional[str] = None,
    country: Optional[str] = None,
    qualifier: Optional[str] = None,
    near: Optional[Tuple[float, float]] = None,
    viewbox: Optional[Tuple[float, float, float, float]] = None,
    fetcher: Callable[[str], Any] = polite_fetch_json,
) -> Optional[Tuple[float, float, Dict[str, Any]]]:
    """OpenStreetMap Nominatim geocoder scoped to ISO-2 `country`, with optional district `qualifier` and region `near`/`viewbox` disambiguation."""
    base_name = str(name or "").strip()
    if not base_name:
        return None
    qual = str(qualifier or "").strip()

    def _query(q_text: str) -> List[Dict[str, Any]]:
        params_dict: Dict[str, str] = {"q": q_text, "format": "json", "limit": "5"}
        if country and len(country.strip()) == 2:
            params_dict["countrycodes"] = country.strip().lower()
        if viewbox is not None:
            min_lon, max_lat, max_lon, min_lat = viewbox
            params_dict["viewbox"] = f"{min_lon:.4f},{max_lat:.4f},{max_lon:.4f},{min_lat:.4f}"
        url = f"{NOMINATIM_SEARCH_URL}?{urllib.parse.urlencode(params_dict)}"
        data = fetcher(url)
        if not (isinstance(data, list) and data):
            return []
        return [c for c in data if isinstance(c, dict) and c.get("lat") is not None and c.get("lon") is not None]

    candidates = _query(f"{base_name}, {qual}") if qual else []
    if not candidates:
        candidates = _query(base_name)
    if not candidates:
        return None

    # When a qualifier was given, prefer candidates whose display_name mentions it before breaking ties by centroid
    pool = candidates
    if qual and len(candidates) > 1:
        qfold = _fold_simple(qual)
        qual_hits = [c for c in candidates if qfold in _fold_simple(str(c.get("display_name") or ""))]
        if qual_hits:
            pool = qual_hits
    if near is not None and len(pool) > 1:
        chosen = min(pool, key=lambda c: _haversine_km(near[0], near[1], float(c["lat"]), float(c["lon"])))
    else:
        chosen = pool[0]
    return float(chosen["lat"]), float(chosen["lon"]), {"display_name": chosen.get("display_name", "")}


def _place_qualifier(place: Dict[str, Any], places: Dict[str, Any]) -> Optional[str]:
    for key in ("district", "okres", "region", "county", "bezirk"):
        val = str(place.get(key) or "").strip()
        if val:
            return val
    parent_id = place.get("parent_place_id")
    if parent_id and isinstance(places.get(parent_id), dict):
        pname = str(places[parent_id].get("name") or "").strip()
        if pname:
            return pname
    return None


def _normalize_country(raw: Optional[str]) -> str:
    val = str(raw or "").strip().upper()
    if val in ("ČESKO", "CESKO", "CZECHIA", "CZECH REPUBLIC"):
        return "CZ"
    return val


def _country_region_hints(places: Dict[str, Any]) -> Dict[str, Tuple[Tuple[float, float], Tuple[float, float, float, float]]]:
    """Compute per-country `(centroid, padded_viewbox)` from already-geocoded places in `data/places.json`."""
    coords_by_ctry: Dict[str, List[Tuple[float, float]]] = {}
    for pl in places.values():
        if not isinstance(pl, dict):
            continue
        ctry = _normalize_country(pl.get("country"))
        lat, lon = pl.get("lat"), pl.get("lon")
        if ctry and lat is not None and lon is not None:
            coords_by_ctry.setdefault(ctry, []).append((float(lat), float(lon)))
    hints: Dict[str, Tuple[Tuple[float, float], Tuple[float, float, float, float]]] = {}
    for ctry, pts in coords_by_ctry.items():
        avg_lat = sum(p[0] for p in pts) / len(pts)
        avg_lon = sum(p[1] for p in pts) / len(pts)
        min_lat = min(p[0] for p in pts) - 0.3
        max_lat = max(p[0] for p in pts) + 0.3
        min_lon = min(p[1] for p in pts) - 0.4
        max_lon = max(p[1] for p in pts) + 0.4
        hints[ctry] = ((avg_lat, avg_lon), (min_lon, max_lat, max_lon, min_lat))
    return hints


def _lookup_for_place(
    place: Dict[str, Any],
    *,
    qualifier: Optional[str] = None,
    near: Optional[Tuple[float, float]] = None,
    viewbox: Optional[Tuple[float, float, float, float]] = None,
    fetcher: Optional[Callable[[str], Any]] = None,
) -> Tuple[str, Optional[Tuple[float, float, Dict[str, Any]]]]:
    """Dispatch a place record to the matching country adapter."""
    ctry = _normalize_country(place.get("country"))
    name = place.get("name")
    admin_code = place.get("admin_code")
    fetch_fn = fetcher or polite_fetch_json

    if ctry == "FR":
        from ..adapters.fr.geocoder import lookup_commune_coords
        return "fr-geo-api", lookup_commune_coords(insee_code=admin_code, name=name, fetcher=fetch_fn)
    if ctry == "CZ":
        from ..adapters.cz.geocoder import lookup_cz_place_coords
        return "cz-nominatim", lookup_cz_place_coords(name=name, qualifier=qualifier, near=near, viewbox=viewbox, fetcher=fetch_fn)
    return "nominatim", lookup_nominatim_coords(name=name, country=ctry or None, qualifier=qualifier, near=near, viewbox=viewbox, fetcher=fetch_fn)


def _apply_place_updates(
    workspace_root: str,
    patches: Dict[str, Dict[str, Any]],
) -> None:
    """Write geocode updates through the engine's canonical locked, validated route."""
    if not patches:
        return
    store = CanonicalStore(workspace_root)
    places_path = store.places_path()
    db_path = default_db_path(workspace_root)
    with workspace_lock(workspace_root):
        places = read_json(places_path, {}) or {}
        changed_ids: List[str] = []
        for pid, fields in patches.items():
            entry = places.get(pid)
            if not isinstance(entry, dict):
                continue
            modified = False
            if "lat" in fields and "lon" in fields and (entry.get("lat") is None or entry.get("lon") is None):
                lat_val = float(fields["lat"])
                lon_val = float(fields["lon"])
                if not (-90.0 <= lat_val <= 90.0 and -180.0 <= lon_val <= 180.0):
                    raise ValueError(f"Coordinates out of range for place {pid}: ({lat_val}, {lon_val})")
                entry["lat"] = lat_val
                entry["lon"] = lon_val
                modified = True
            if "admin_code" in fields and not str(entry.get("admin_code") or "").strip():
                code_val = str(fields["admin_code"]).strip()
                if code_val:
                    entry["admin_code"] = code_val
                    modified = True
            if modified:
                changed_ids.append(pid)
        if not changed_ids:
            return
        check_changes(workspace_root, {places_path: places}, db_path=db_path, allow_soft=True)
        write_json_atomic(places_path, places)
        sync_db(workspace_root, db_path=db_path)


def geocode_places(
    workspace_root: str,
    *,
    country: Optional[str] = None,
    dry_run: bool = False,
    delay_sec: Optional[float] = None,
    fetcher: Optional[Callable[[str], Any]] = None,
    offline_only: bool = False,
    index_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Populate missing ``lat``/``lon`` and official ``admin_code`` in ``data/places.json``.

    Uses a country's built offline place index (e.g. Czech ČÚZK RÚIAN) first without
    network requests, never guessing on homonymous villages and never overwriting
    hand-set coordinates or codes. Falls back to OpenStreetMap Nominatim (or the
    French geo API) only when no offline index is built or a place is not in the index,
    unless ``offline_only=True``.
    """
    context = build_workspace_place_context(workspace_root)
    places = context["places"]
    want_country = _normalize_country(country) if country else None

    updated: List[Dict[str, Any]] = []
    ambiguous: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []
    skipped: List[str] = []
    failed: List[str] = []
    patches: Dict[str, Dict[str, Any]] = {}
    coords_added = 0
    codes_added = 0

    region_hints = _country_region_hints(places)

    # Open built offline index sessions once for the countries present (or requested)
    countries_to_check = {want_country} if want_country else {
        _normalize_country(pl.get("country")) for pl in places.values() if isinstance(pl, dict) and pl.get("country")
    }
    index_meta: Dict[str, Dict[str, Any]] = {}
    active_providers: Dict[str, Tuple[Any, str, Dict[str, str]]] = {}

    with contextlib.ExitStack() as stack:
        for ctry_code in sorted(c for c in countries_to_check if c):
            prov = get_place_index_provider(ctry_code)
            if prov is None:
                continue
            idx_path = prov.default_index_path(index_dir)
            st = prov.status(idx_path)
            index_meta[ctry_code] = st
            if st.get("built"):
                stack.enter_context(prov.session(idx_path))
                active_providers[ctry_code] = (prov, idx_path, prov.known_districts(index_path=idx_path))

        net_idx = 0
        for pid, pl in sorted(places.items()):
            if not isinstance(pl, dict):
                continue
            ctry = _normalize_country(pl.get("country"))
            if want_country and ctry != want_country:
                continue

            has_coords = pl.get("lat") is not None and pl.get("lon") is not None
            has_code = bool(str(pl.get("admin_code") or "").strip())

            # Try built offline country place index first
            if ctry in active_providers:
                prov, idx_path, districts = active_providers[ctry]
                if has_coords and has_code:
                    skipped.append(pid)
                    continue
                res = resolve_place_from_index(
                    pid,
                    pl,
                    prov,
                    context=context,
                    index_path=idx_path,
                    known_districts=districts,
                )
                status = res["status"]
                if status == "skipped_existing":
                    skipped.append(pid)
                    continue
                if status == "matched":
                    cand = res["candidate"]
                    patch: Dict[str, Any] = {}
                    out_lat = float(pl["lat"]) if has_coords else round(cand.lat, 6)
                    out_lon = float(pl["lon"]) if has_coords else round(cand.lon, 6)
                    out_code = str(pl["admin_code"]) if has_code else cand.municipality_code
                    if not has_coords:
                        patch["lat"] = out_lat
                        patch["lon"] = out_lon
                        coords_added += 1
                    if not has_code and cand.municipality_code:
                        patch["admin_code"] = cand.municipality_code
                        codes_added += 1
                    if patch:
                        patches[pid] = patch
                        item: Dict[str, Any] = {
                            "place_id": pid,
                            "name": pl.get("name"),
                            "country": ctry,
                            "provider": cand.source,
                            "method": res.get("method"),
                            "matched_via": res.get("matched_via"),
                            "matched_name": cand.name,
                            "matched_kind": cand.kind,
                            "municipality": cand.municipality_name,
                            "district": cand.district,
                            "region": cand.region,
                            "admin_code": out_code,
                            "lat": out_lat,
                            "lon": out_lon,
                            "coords_added": not has_coords,
                            "code_added": not has_code and bool(cand.municipality_code),
                        }
                        if res.get("supporting_place_id"):
                            item["supporting_place_id"] = res["supporting_place_id"]
                            item["supporting_distance_km"] = res["supporting_distance_km"]
                        updated.append(item)
                    else:
                        skipped.append(pid)
                    continue

                if status == "ambiguous":
                    ambiguous.append({
                        "place_id": pid,
                        "name": pl.get("name"),
                        "country": ctry,
                        "reason": res.get("reason", "multiple_candidates"),
                        "candidates": res.get("candidates") or [],
                    })
                    continue

                # Unmatched in offline index
                reason = res.get("reason", "not_in_index")
                # Never fall back to Nominatim when offline index actively rejected a mismatch,
                # an uncertain reading, or a jurisdiction placeholder, or when coords already exist.
                if offline_only or has_coords or reason != "not_in_index":
                    unmatched.append({
                        "place_id": pid,
                        "name": pl.get("name"),
                        "country": ctry,
                        "reason": reason,
                        "candidates": res.get("candidates") or [],
                    })
                    continue
                # Else: reason == "not_in_index", missing coords, and network fallback is allowed -> fall through!

            # Online fallback path (Nominatim / FR geo API)
            if has_coords:
                skipped.append(pid)
                continue
            if offline_only:
                unmatched.append({
                    "place_id": pid,
                    "name": pl.get("name"),
                    "country": ctry,
                    "reason": "no_offline_index",
                    "candidates": [],
                })
                continue

            if net_idx > 0 and delay_sec is not None and delay_sec > 0:
                time.sleep(delay_sec)
            net_idx += 1
            near, viewbox = region_hints.get(ctry, (None, None))
            qualifier = _place_qualifier(pl, places)
            try:
                provider_label, hit = _lookup_for_place(
                    pl, qualifier=qualifier, near=near, viewbox=viewbox, fetcher=fetcher
                )
            except Exception:
                provider_label, hit = "error", None
            if not hit:
                failed.append(pid)
                unmatched.append({
                    "place_id": pid,
                    "name": pl.get("name"),
                    "country": ctry,
                    "reason": "fallback_not_found",
                    "candidates": [],
                })
                continue
            lat, lon, meta = hit
            patch = {"lat": round(lat, 6), "lon": round(lon, 6)}
            coords_added += 1
            added_code = False
            if ctry == "FR" and not has_code and meta.get("code"):
                patch["admin_code"] = str(meta["code"])
                codes_added += 1
                added_code = True
            patches[pid] = patch
            updated.append({
                "place_id": pid,
                "name": pl.get("name"),
                "country": ctry,
                "provider": provider_label,
                "method": "network_fallback",
                "admin_code": patch.get("admin_code") or pl.get("admin_code"),
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "coords_added": True,
                "code_added": added_code,
            })

    if patches and not dry_run:
        _apply_place_updates(workspace_root, patches)

    return {
        "dry_run": dry_run,
        "country": want_country,
        "offline_only": offline_only,
        "index_meta": index_meta,
        "updated_count": len(updated),
        "coords_added": coords_added,
        "codes_added": codes_added,
        "skipped_existing": len(skipped),
        "ambiguous_count": len(ambiguous),
        "unmatched_count": len(unmatched),
        "failed_count": len(failed),
        "updated": updated,
        "ambiguous": ambiguous,
        "unmatched": unmatched,
        "failed": failed,
    }
