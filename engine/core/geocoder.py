"""Country-agnostic place geocoder dispatching to country-specific adapters."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .db import default_db_path, sync_db
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json, write_json_atomic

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


def _country_region_hints(places: Dict[str, Any]) -> Dict[str, Tuple[Tuple[float, float], Tuple[float, float, float, float]]]:
    """Compute per-country `(centroid, padded_viewbox)` from already-geocoded places in `data/places.json`."""
    coords_by_ctry: Dict[str, List[Tuple[float, float]]] = {}
    for pl in places.values():
        if not isinstance(pl, dict):
            continue
        ctry = str(pl.get("country") or "").strip().upper()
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
    ctry = str(place.get("country") or "").strip().upper()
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


def geocode_places(
    workspace_root: str,
    *,
    country: Optional[str] = None,
    dry_run: bool = False,
    delay_sec: Optional[float] = None,
    fetcher: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Populate missing `lat`/`lon` in `data/places.json` using country-specific geocoder adapters."""
    store = CanonicalStore(workspace_root)
    places = read_json(store.places_path(), {}) or {}
    want_country = country.strip().upper() if country else None
    updated: List[Dict[str, Any]] = []
    skipped: List[str] = []
    failed: List[str] = []

    region_hints = _country_region_hints(places)
    idx = 0
    for pid, pl in sorted(places.items()):
        if not isinstance(pl, dict):
            continue
        ctry = str(pl.get("country") or "").strip().upper()
        if want_country and ctry != want_country:
            continue
        if pl.get("lat") is not None and pl.get("lon") is not None:
            skipped.append(pid)
            continue
        if idx > 0 and delay_sec is not None and delay_sec > 0:
            time.sleep(delay_sec)
        idx += 1
        near, viewbox = region_hints.get(ctry, (None, None))
        qualifier = _place_qualifier(pl, places)
        try:
            provider, hit = _lookup_for_place(pl, qualifier=qualifier, near=near, viewbox=viewbox, fetcher=fetcher)
        except Exception:
            provider, hit = "error", None
        if not hit:
            failed.append(pid)
            continue
        lat, lon, meta = hit
        if not dry_run:
            pl["lat"] = round(lat, 6)
            pl["lon"] = round(lon, 6)
            if ctry == "FR" and not pl.get("admin_code") and meta.get("code"):
                pl["admin_code"] = str(meta["code"])
        updated.append({
            "place_id": pid,
            "name": pl.get("name"),
            "country": ctry,
            "provider": provider,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
        })

    if updated and not dry_run:
        write_json_atomic(store.places_path(), places)
        sync_db(workspace_root, db_path=default_db_path(workspace_root))

    return {
        "dry_run": dry_run,
        "country": want_country,
        "updated_count": len(updated),
        "skipped_existing": len(skipped),
        "failed_count": len(failed),
        "updated": updated,
        "failed": failed,
    }
