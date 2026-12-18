"""Czech place geocoder adapter (OpenStreetMap Nominatim scoped to CZ, routed through brake.py)."""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

from ...core.geocoder import lookup_nominatim_coords, polite_fetch_json


def lookup_cz_place_coords(
    *,
    name: Optional[str] = None,
    qualifier: Optional[str] = None,
    near: Optional[Tuple[float, float]] = None,
    viewbox: Optional[Tuple[float, float, float, float]] = None,
    fetcher: Callable[[str], Any] = polite_fetch_json,
) -> Optional[Tuple[float, float, Dict[str, Any]]]:
    """Resolve `(lat, lon, meta)` for a Czech place via Nominatim (`countrycodes=cz`) with district/region disambiguation."""
    return lookup_nominatim_coords(
        name=name,
        country="CZ",
        qualifier=qualifier,
        near=near,
        viewbox=viewbox,
        fetcher=fetcher,
    )
