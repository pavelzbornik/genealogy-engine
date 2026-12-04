"""French INSEE commune geocoder using the official open geo.api.gouv.fr API."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...core.db import default_db_path, sync_db
from ...core.storage import CanonicalStore, read_json, write_json_atomic

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
GEO_API_BASE = "https://geo.api.gouv.fr/communes"


def _default_fetch_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def lookup_commune_coords(
    *,
    insee_code: Optional[str] = None,
    name: Optional[str] = None,
    fetcher: Callable[[str], Any] = _default_fetch_json,
) -> Optional[Tuple[float, float, Dict[str, Any]]]:
    """Resolve (lat, lon, meta) for a French commune via INSEE code or commune name."""
    if insee_code and str(insee_code).strip().isdigit() and len(str(insee_code).strip()) == 5:
        code = str(insee_code).strip()
        url = f"{GEO_API_BASE}/{code}?fields=nom,centre,codeDepartement,codeRegion"
        data = fetcher(url)
        coords = ((data or {}).get("centre") or {}).get("coordinates")
        if isinstance(coords, list) and len(coords) == 2:
            lon, lat = float(coords[0]), float(coords[1])
            return lat, lon, {"nom": data.get("nom"), "code": code, "dept": data.get("codeDepartement")}

    if name and str(name).strip():
        q = urllib.parse.urlencode({"nom": str(name).strip(), "fields": "nom,code,centre,codeDepartement", "boost": "population", "limit": "1"})
        data = fetcher(f"{GEO_API_BASE}?{q}")
        if isinstance(data, list) and data:
            first = data[0]
            coords = ((first or {}).get("centre") or {}).get("coordinates")
            if isinstance(coords, list) and len(coords) == 2:
                lon, lat = float(coords[0]), float(coords[1])
                return lat, lon, {"nom": first.get("nom"), "code": first.get("code"), "dept": first.get("codeDepartement")}
    return None


def geocode_french_places(
    workspace_root: str,
    *,
    dry_run: bool = False,
    delay_sec: float = 0.2,
    fetcher: Callable[[str], Any] = _default_fetch_json,
) -> Dict[str, Any]:
    """Populate missing lat/lon for French places in data/places.json using INSEE codes (or commune names)."""
    store = CanonicalStore(workspace_root)
    places = read_json(store.places_path(), {}) or {}
    updated: List[Dict[str, Any]] = []
    skipped: List[str] = []
    failed: List[str] = []

    idx = 0
    for pid, pl in sorted(places.items()):
        if not isinstance(pl, dict):
            continue
        if str(pl.get("country") or "").upper() != "FR":
            continue
        if pl.get("lat") is not None and pl.get("lon") is not None:
            skipped.append(pid)
            continue
        if idx > 0 and delay_sec > 0:
            time.sleep(delay_sec)
        idx += 1
        try:
            hit = lookup_commune_coords(
                insee_code=pl.get("admin_code"),
                name=pl.get("name"),
                fetcher=fetcher,
            )
        except Exception:
            hit = None
        if not hit:
            failed.append(pid)
            continue
        lat, lon, meta = hit
        if not dry_run:
            pl["lat"] = round(lat, 6)
            pl["lon"] = round(lon, 6)
            if not pl.get("admin_code") and meta.get("code"):
                pl["admin_code"] = str(meta["code"])
        updated.append({"place_id": pid, "name": pl.get("name"), "insee": pl.get("admin_code") or meta.get("code"), "lat": round(lat, 6), "lon": round(lon, 6)})

    if updated and not dry_run:
        write_json_atomic(store.places_path(), places)
        sync_db(workspace_root, db_path=default_db_path(workspace_root))

    return {
        "dry_run": dry_run,
        "updated_count": len(updated),
        "skipped_existing": len(skipped),
        "failed_count": len(failed),
        "updated": updated,
        "failed": failed,
    }
