"""Czech place geocoder adapter (OpenStreetMap Nominatim scoped to CZ, routed through brake.py)."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"


def _polite_fetch_json(url: str, timeout: int = 15) -> Any:
    try:
        from ..common import brake
        brake.wait_turn(url)
    except Exception:
        pass
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def lookup_cz_place_coords(
    *,
    name: Optional[str] = None,
    admin_code: Optional[str] = None,
    fetcher: Callable[[str], Any] = _polite_fetch_json,
) -> Optional[Tuple[float, float, Dict[str, Any]]]:
    """Resolve `(lat, lon, meta)` for a Czech place via Nominatim (`countrycodes=cz`)."""
    query = str(name or "").strip()
    if not query:
        return None
    params = urllib.parse.urlencode({
        "q": query,
        "countrycodes": "cz",
        "format": "json",
        "limit": "1",
    })
    data = fetcher(f"{NOMINATIM_SEARCH_URL}?{params}")
    if isinstance(data, list) and data:
        first = data[0] or {}
        if first.get("lat") is not None and first.get("lon") is not None:
            return float(first["lat"]), float(first["lon"]), {"display_name": first.get("display_name", "")}
    return None
