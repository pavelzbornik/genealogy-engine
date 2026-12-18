"""Country-agnostic place geocoder dispatching to country-specific adapters."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .db import default_db_path, sync_db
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


def lookup_nominatim_coords(
    *,
    name: Optional[str] = None,
    country: Optional[str] = None,
    fetcher: Callable[[str], Any] = polite_fetch_json,
) -> Optional[Tuple[float, float, Dict[str, Any]]]:
    """Fallback OpenStreetMap Nominatim geocoder scoped to ISO-2 `country` when provided."""
    query = str(name or "").strip()
    if not query:
        return None
    params_dict: Dict[str, str] = {"q": query, "format": "json", "limit": "1"}
    if country and len(country.strip()) == 2:
        params_dict["countrycodes"] = country.strip().lower()
    url = f"{NOMINATIM_SEARCH_URL}?{urllib.parse.urlencode(params_dict)}"
    data = fetcher(url)
    if isinstance(data, list) and data:
        first = data[0] or {}
        if first.get("lat") is not None and first.get("lon") is not None:
            return float(first["lat"]), float(first["lon"]), {"display_name": first.get("display_name", "")}
    return None


def _lookup_for_place(
    place: Dict[str, Any],
    *,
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
        return "cz-nominatim", lookup_cz_place_coords(name=name, fetcher=fetch_fn)
    return "nominatim", lookup_nominatim_coords(name=name, country=ctry or None, fetcher=fetch_fn)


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
        try:
            provider, hit = _lookup_for_place(pl, fetcher=fetcher)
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
