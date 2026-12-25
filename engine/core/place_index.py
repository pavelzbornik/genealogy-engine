"""Country-agnostic offline place-index interface and safe homonym disambiguation.

Country adapters (starting with Czech ČÚZK RÚIAN in ``engine/adapters/cz/ruian.py``,
and designed for future country gazetteers such as French INSEE COG) subclass
:class:`PlaceIndexProvider` and register themselves for an ISO-2 country code.

Disambiguation never guesses: when multiple places share the same name, a match is
accepted only when backed by an existing official code, consistent existing coordinates,
a parent place, an explicit district/region/proximity qualifier, a parish jurisdiction,
or neighbouring already-geocoded places of the same people. Unclear cases stay untouched
and report all surviving candidates.
"""
from __future__ import annotations

import abc
import contextlib
import glob
import os
import re
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from .layout import parishes_file
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json

# Disambiguation distance thresholds (km)
EXISTING_COORD_MAX_KM = 15.0
EXISTING_COORD_TIE_MAX_KM = 3.0
EXISTING_COORD_TIE_RATIO = 2.5
EXISTING_COORD_TIE_MIN_OTHER_KM = 5.0

PARENT_PROXIMITY_MAX_KM = 15.0
QUALIFIER_PROXIMITY_MAX_KM = 20.0
QUALIFIER_PROXIMITY_OTHER_MIN_KM = 30.0
PARISH_PROXIMITY_MAX_KM = 15.0
PARISH_PROXIMITY_OTHER_MIN_KM = 25.0
PARISH_PROXIMITY_RATIO = 2.5

NEIGHBOR_MAX_KM = 20.0
NEIGHBOR_OTHER_CLEAR_KM = 40.0
NEIGHBOR_OTHER_MIN_KM = 30.0
NEIGHBOR_OTHER_RATIO = 3.0

_JURISDICTION_PREFIX_RE = re.compile(
    r"^(?:farnost|fara|panstvi|okres|kraj|vikariat|dekanat|canton|paroisse|departement)\s+",
    re.I,
)
_PAREN_RE = re.compile(r"\(([^()]+)\)")
_DISTRICT_PREFIX_RE = re.compile(r"^(?:okresy?|okr\.?|kraj|bezirk|departement|dept\.?)\s+", re.I)
_HIST_DISTRICT_RE = re.compile(r"^(?:historick[ye]\s+okres|hist\.?\s+okr\.?|ehem\.?\s+bezirk)\s+(.+)$", re.I)
_NEAR_PREFIX_RE = re.compile(r"^(?:u|bei|pres\s+de|near)\s+(.+)$", re.I)
_NAME_NEAR_RE = re.compile(r"^(.+?)\s+u\s+(.+)$", re.I)
_CITY_PART_DASH_RE = re.compile(r"^([^\d–-]+?)(?:\s+\d+)?\s*[-–]\s*(.+)$")
_CITY_NUMBERED_RE = re.compile(r"^(.+?)\s+\d+$")


def fold_place_name(text: Optional[str]) -> str:
    """Fold diacritics, case, and whitespace for accent-insensitive place matching."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFD", str(text).strip().lower())
    stripped = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip(" ,;.")


def default_place_index_dir() -> str:
    """Shared per-user cache directory for offline country place indexes."""
    env_dir = os.environ.get("GENEALOGY_PLACE_INDEX_DIR")
    if env_dir:
        return os.path.abspath(os.path.expanduser(env_dir))
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "genealogy-engine", "places")


@dataclass(frozen=True)
class PlaceCandidate:
    """One official geographic unit from an offline country place index."""

    country: str
    code: str
    name: str
    kind: str  # "municipality", "part", "district_part", "settlement"
    municipality_code: str
    municipality_name: str
    lat: float
    lon: float
    source: str
    part_code: Optional[str] = None
    district: Optional[str] = None
    region: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "country": self.country,
            "code": self.code,
            "name": self.name,
            "kind": self.kind,
            "municipality_code": self.municipality_code,
            "municipality_name": self.municipality_name,
            "part_code": self.part_code,
            "district": self.district,
            "region": self.region,
            "lat": round(self.lat, 6),
            "lon": round(self.lon, 6),
            "source": self.source,
        }


@dataclass(frozen=True)
class PlaceIndexMeta:
    """Metadata stored inside a built offline place index."""

    country: str
    provider: str
    source_name: str
    source_url: str
    data_date: str
    built_at: str
    licence: str
    attribution: str
    entry_count: int
    municipality_count: int
    path: str
    size_bytes: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PlaceIndexProvider(abc.ABC):
    """Abstract interface for a country's offline place index (e.g. CZ RÚIAN, FR COG)."""

    country: str = ""
    provider_name: str = ""
    default_filename: str = ""
    licence: str = ""
    attribution: str = ""
    source_name: str = ""
    source_url: str = ""

    def default_index_path(self, index_dir: Optional[str] = None) -> str:
        folder = os.path.abspath(index_dir) if index_dir else default_place_index_dir()
        return os.path.join(folder, self.default_filename)

    def is_built(self, index_path: Optional[str] = None) -> bool:
        path = index_path or self.default_index_path()
        return os.path.isfile(path) and os.path.getsize(path) > 0

    @contextlib.contextmanager
    def session(self, index_path: Optional[str] = None) -> Iterator["PlaceIndexProvider"]:
        """Optional context manager to keep an underlying read-only DB handle open across lookups."""
        yield self

    @abc.abstractmethod
    def status(self, index_path: Optional[str] = None) -> Dict[str, Any]:
        """Return status dict (``built``, metadata fields, ``path``, ``size_bytes``)."""

    @abc.abstractmethod
    def build(
        self,
        *,
        index_path: Optional[str] = None,
        source: Optional[str] = None,
        fetcher: Optional[Callable[[str], bytes]] = None,
    ) -> PlaceIndexMeta:
        """Build or rebuild the local index from official data (or a local ``source`` file)."""

    @abc.abstractmethod
    def lookup_by_name(self, name: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        """Return all candidates whose normalized name matches ``name``."""

    @abc.abstractmethod
    def lookup_by_code(self, code: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        """Return candidates matching official municipality or part ``code``."""

    def lookup_by_genitive(self, name: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        """Optional inflection lookup (e.g. Czech genitive after 'u ...'). Defaults to name lookup."""
        return self.lookup_by_name(name, index_path=index_path)

    def known_districts(self, *, index_path: Optional[str] = None) -> Dict[str, str]:
        """Return ``{folded_name: canonical_name}`` for districts/regions recognized by this index."""
        return {}


_PROVIDERS: Dict[str, PlaceIndexProvider] = {}
_BUILTINS_LOADED = False


def register_place_index_provider(provider: PlaceIndexProvider) -> None:
    """Register a country place-index provider by ISO-2 country code."""
    _PROVIDERS[provider.country.upper()] = provider


def _ensure_builtin_providers() -> None:
    global _BUILTINS_LOADED
    if _BUILTINS_LOADED:
        return
    _BUILTINS_LOADED = True
    from ..adapters.cz.ruian import CzRuianProvider
    from ..adapters.fr.cog import FrCogProvider
    if "CZ" not in _PROVIDERS:
        register_place_index_provider(CzRuianProvider())
    if "FR" not in _PROVIDERS:
        register_place_index_provider(FrCogProvider())


def get_place_index_provider(country: Optional[str]) -> Optional[PlaceIndexProvider]:
    """Return the registered offline place-index provider for ISO-2 ``country``, or None."""
    _ensure_builtin_providers()
    if not country:
        return None
    return _PROVIDERS.get(country.strip().upper())


def list_place_index_providers() -> Dict[str, PlaceIndexProvider]:
    """Return a copy of all registered country place-index providers."""
    _ensure_builtin_providers()
    return dict(_PROVIDERS)


def build_workspace_place_context(workspace_root: str) -> Dict[str, Any]:
    """Collect read-only workspace context (parishes and same-person neighbour coordinates)."""
    store = CanonicalStore(workspace_root)
    places = read_json(store.places_path(), {}) or {}
    parishes_path = parishes_file(workspace_root)
    parishes_raw = read_json(parishes_path, {}) or {}
    if not isinstance(parishes_raw, dict):
        parishes_raw = {}

    # Build folded place name -> geocoded places list from workspace (deduped per place)
    ws_coords_by_name: Dict[str, List[Tuple[str, float, float]]] = defaultdict(list)
    for pid, pl in places.items():
        if not isinstance(pl, dict):
            continue
        if pl.get("lat") is not None and pl.get("lon") is not None:
            lat, lon = float(pl["lat"]), float(pl["lon"])
            seen_names: Set[str] = set()
            for raw_nm in [pl.get("name")] + list(pl.get("aliases") or []):
                fn = fold_place_name(raw_nm)
                if fn and fn not in seen_names:
                    seen_names.add(fn)
                    ws_coords_by_name[fn].append((pid, lat, lon))

    # Build person -> set of place_ids from accepted events
    person_places: Dict[str, Set[str]] = defaultdict(set)
    place_persons: Dict[str, Set[str]] = defaultdict(set)
    event_globs = [
        os.path.join(store.data_dir, "events", "by-volume", "*.json"),
        os.path.join(store.data_dir, "events", "unlinked", "*.json"),
    ]
    for pattern in event_globs:
        for epath in sorted(glob.glob(pattern)):
            data = read_json(epath, {}) or {}
            items = data.values() if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for ev in items:
                if not isinstance(ev, dict):
                    continue
                if ev.get("status", "accepted") != "accepted":
                    continue
                pl_id = ev.get("place_id")
                if not pl_id or pl_id not in places:
                    continue
                for part in ev.get("participants") or []:
                    if not isinstance(part, dict):
                        continue
                    person_id = part.get("person_id")
                    if person_id:
                        person_places[person_id].add(pl_id)
                        place_persons[pl_id].add(person_id)

    # For each place_id, gather other already-geocoded places visited by the SAME people
    person_neighbor_coords: Dict[str, List[Tuple[str, float, float]]] = {}
    for pid, pids_of_people in place_persons.items():
        neighbor_ids: Set[str] = set()
        for person_id in pids_of_people:
            neighbor_ids.update(person_places.get(person_id, set()))
        neighbor_ids.discard(pid)
        coords: List[Tuple[str, float, float]] = []
        for other_id in sorted(neighbor_ids):
            other = places.get(other_id)
            if isinstance(other, dict) and other.get("lat") is not None and other.get("lon") is not None:
                coords.append((other_id, float(other["lat"]), float(other["lon"])))
        if coords:
            person_neighbor_coords[pid] = coords

    # Index parishes file (parishes.json or legacy fary.json) by folded village name -> parish names
    parish_names_by_village: Dict[str, List[str]] = defaultdict(list)
    for vname, entry in parishes_raw.items():
        if not isinstance(entry, dict):
            continue
        p_name = str(entry.get("parish") or entry.get("farnost") or "").strip()
        if p_name:
            fv = fold_place_name(vname)
            if fv and p_name not in parish_names_by_village[fv]:
                parish_names_by_village[fv].append(p_name)

    return {
        "places": places,
        "ws_coords_by_name": ws_coords_by_name,
        "person_neighbor_coords": person_neighbor_coords,
        "parish_names_by_village": parish_names_by_village,
    }


def _dedupe_candidates(candidates: List[PlaceCandidate]) -> List[PlaceCandidate]:
    """Deduplicate identical (municipality_code, folded_name) entries keeping highest admin rank."""
    rank = {"municipality": 0, "part": 1, "district_part": 2, "settlement": 3}
    best: Dict[Tuple[str, str], PlaceCandidate] = {}
    for cand in candidates:
        key = (cand.municipality_code, fold_place_name(cand.name))
        prev = best.get(key)
        if prev is None or rank.get(cand.kind, 9) < rank.get(prev.kind, 9):
            best[key] = cand
    return sorted(
        best.values(),
        key=lambda c: (rank.get(c.kind, 9), c.district or "", c.municipality_name, c.name, c.municipality_code),
    )


def _extract_qualifiers(place: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Return ``(admin_qualifiers, proximity_anchors)`` from place metadata and parenthetical name text."""
    admin_quals: List[str] = []
    prox_anchors: List[str] = []

    def _ingest_text(raw: Optional[str]) -> None:
        if not raw:
            return
        text = str(raw).strip()
        if not text:
            return
        # Extract parenthetical pieces first, then inspect outer text
        parens = [m.group(1).strip() for m in _PAREN_RE.finditer(text)]
        outer = _PAREN_RE.sub("", text).strip(" ,;-")
        for chunk in ([outer] if outer else []) + parens:
            if not chunk:
                continue
            folded_chunk = fold_place_name(chunk)
            m_hist = _HIST_DISTRICT_RE.match(folded_chunk)
            if m_hist:
                prox_anchors.append(m_hist.group(1).strip())
                continue
            m_near = _NEAR_PREFIX_RE.match(folded_chunk)
            if m_near:
                prox_anchors.append(m_near.group(1).strip())
                continue
            cleaned = _DISTRICT_PREFIX_RE.sub("", folded_chunk).strip(" ,;-")
            if cleaned:
                admin_quals.append(cleaned)

    for key in ("district", "okres", "region", "county", "bezirk"):
        _ingest_text(place.get(key))

    extra = place.get("extra")
    if isinstance(extra, dict):
        for key in ("district", "okres", "region", "county", "bezirk"):
            _ingest_text(extra.get(key))

    raw_name = str(place.get("name") or "").strip()
    for m in _PAREN_RE.finditer(raw_name):
        inner = m.group(1).strip()
        if inner and inner != "?":
            _ingest_text(inner)

    return admin_quals, prox_anchors


def _prefer_exact_diacritics(query: str, candidates: List[PlaceCandidate]) -> List[PlaceCandidate]:
    """When multiple candidates share a folded name, prefer exact diacritic matches if any exist."""
    if len(candidates) <= 1:
        return candidates
    q_low = unicodedata.normalize("NFC", query.strip().lower())
    exact = [c for c in candidates if unicodedata.normalize("NFC", c.name.strip().lower()) == q_low]
    return exact if exact else candidates


def _lookup_name_variants(
    raw_text: str,
    provider: PlaceIndexProvider,
    index_path: Optional[str],
) -> Tuple[List[PlaceCandidate], Optional[str]]:
    """Look up a single name string, handling parentheticals, city-part notation, and 'X u Y'."""
    text = str(raw_text or "").strip()
    if not text:
        return [], None

    # 1. Exact text (stripped of parenthetical qualifier)
    base = _PAREN_RE.sub("", text).strip(" ,;-")
    if base:
        hits = provider.lookup_by_name(base, index_path=index_path)
        if hits:
            return _prefer_exact_diacritics(base, _dedupe_candidates(hits)), None

    # 2. City part with dash, e.g. "Praha 4 - Podolí" or "Velké Město - Podhradí"
    m_dash = _CITY_PART_DASH_RE.match(base)
    if m_dash:
        city = m_dash.group(1).strip()
        part = m_dash.group(2).strip()
        part_hits = provider.lookup_by_name(part, index_path=index_path)
        fcity = fold_place_name(city)
        scoped = [c for c in part_hits if fold_place_name(c.municipality_name) == fcity]
        if scoped:
            return _prefer_exact_diacritics(part, _dedupe_candidates(scoped)), None

    # 3. Numbered city suffix like "Velké Město 1" (only when the full name was not itself a part)
    m_num = _CITY_NUMBERED_RE.match(base)
    if m_num:
        city_only = m_num.group(1).strip()
        hits = [
            c for c in provider.lookup_by_name(city_only, index_path=index_path)
            if c.kind == "municipality"
        ]
        if hits:
            return _prefer_exact_diacritics(city_only, _dedupe_candidates(hits)), None

    # 4. "X u Y" proximity pattern (e.g. "Nová Ves u Městečka") when not an official index name
    m_near = _NAME_NEAR_RE.match(base)
    if m_near:
        village = m_near.group(1).strip()
        anchor = m_near.group(2).strip()
        hits = provider.lookup_by_name(village, index_path=index_path)
        if hits:
            return _prefer_exact_diacritics(village, _dedupe_candidates(hits)), anchor

    return [], None


def _resolve_anchor_point(
    anchor_text: str,
    provider: PlaceIndexProvider,
    index_path: Optional[str],
    ws_coords_by_name: Dict[str, List[Tuple[str, float, float]]],
    district_hint: Optional[str] = None,
) -> Optional[Tuple[float, float]]:
    """Resolve an anchor place name (e.g. parish seat or 'u Y') to coordinates if unique."""
    f_anc = fold_place_name(anchor_text)
    if not f_anc:
        return None
    # 1. Check workspace places if uniquely geocoded
    ws_hits = ws_coords_by_name.get(f_anc) or []
    if len(ws_hits) == 1:
        return ws_hits[0][1], ws_hits[0][2]

    # 2. Check offline index by name, then by genitive (for Czech "u Městečka" -> Městečko)
    idx_hits = provider.lookup_by_name(anchor_text, index_path=index_path)
    if not idx_hits:
        idx_hits = provider.lookup_by_genitive(anchor_text, index_path=index_path)
    idx_hits = _dedupe_candidates(idx_hits)
    if district_hint and len(idx_hits) > 1:
        fd = fold_place_name(district_hint)
        scoped = [c for c in idx_hits if fold_place_name(c.district) == fd or fold_place_name(c.region) == fd]
        if scoped:
            idx_hits = scoped
    # Prefer municipalities when resolving a reference town
    munis = [c for c in idx_hits if c.kind == "municipality"]
    if len(munis) == 1:
        return munis[0].lat, munis[0].lon
    if len(idx_hits) == 1:
        return idx_hits[0].lat, idx_hits[0].lon
    return None


def _filter_by_proximity(
    pool: List[PlaceCandidate],
    lat: float,
    lon: float,
    *,
    max_km: float,
    other_min_km: float,
    ratio: float = 0.0,
) -> Optional[PlaceCandidate]:
    """Return the unique candidate within ``max_km`` if every other candidate is clearly far away."""
    scored = sorted(
        ((_haversine_km(lat, lon, c.lat, c.lon), c) for c in pool),
        key=lambda item: item[0],
    )
    if not scored:
        return None
    best_d, best_c = scored[0]
    if best_d > max_km:
        return None
    if len(scored) == 1:
        return best_c
    second_d = scored[1][0]
    if second_d <= max_km:
        return None
    if second_d < other_min_km:
        return None
    if ratio > 0.0 and best_d > 0.5 and second_d < best_d * ratio:
        return None
    return best_c


def resolve_place_from_index(
    place_id: str,
    place: Dict[str, Any],
    provider: PlaceIndexProvider,
    *,
    context: Dict[str, Any],
    index_path: Optional[str] = None,
    known_districts: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Attempt an unambiguous offline resolution of ``place`` using ``provider``.

    Returns a dict with ``status`` in:
      - ``"skipped_existing"``: already has both coordinates and ``admin_code``.
      - ``"matched"``: resolved cleanly; ``candidate`` holds the winning :class:`PlaceCandidate`,
        ``method`` explains why, ``matched_via`` names the query string (e.g. primary or alias).
      - ``"ambiguous"``: multiple plausible candidates remain; ``candidates`` lists all of them.
      - ``"unmatched"``: no valid match; ``reason`` explains why (``not_in_index``,
        ``uncertain_name``, ``jurisdiction_name``, ``district_mismatch``, ``parent_mismatch``,
        ``coord_mismatch``, ``code_mismatch``).
    """
    has_coords = place.get("lat") is not None and place.get("lon") is not None
    existing_code = str(place.get("admin_code") or "").strip() or None
    if has_coords and existing_code:
        return {"status": "skipped_existing", "place_id": place_id}

    raw_name = str(place.get("name") or "").strip()
    if not raw_name:
        return {"status": "unmatched", "place_id": place_id, "reason": "empty_name", "candidates": []}

    # Guard uncertain readings ("Jediná (?)") and non-settlement jurisdiction entries ("Farnost ...")
    if "?" in raw_name:
        return {"status": "unmatched", "place_id": place_id, "reason": "uncertain_name", "candidates": []}
    if _JURISDICTION_PREFIX_RE.match(fold_place_name(raw_name)):
        return {"status": "unmatched", "place_id": place_id, "reason": "jurisdiction_name", "candidates": []}

    places_map: Dict[str, Any] = context.get("places") or {}
    ws_coords_by_name: Dict[str, List[Tuple[str, float, float]]] = context.get("ws_coords_by_name") or {}
    neighbor_coords: List[Tuple[str, float, float]] = (context.get("person_neighbor_coords") or {}).get(place_id) or []
    parish_by_village: Dict[str, List[str]] = context.get("parish_names_by_village") or {}
    districts = known_districts if known_districts is not None else provider.known_districts(index_path=index_path)

    # Signal 0: existing admin_code lookup (when coords are missing)
    if existing_code and not has_coords:
        code_hits = _dedupe_candidates(provider.lookup_by_code(existing_code, index_path=index_path))
        if code_hits:
            # Prefer a candidate matching the place's name/aliases inside that municipality
            wanted_names = {
                fold_place_name(_PAREN_RE.sub("", str(nm)))
                for nm in [raw_name] + list(place.get("aliases") or []) + list(place.get("historical_names") or [])
                if nm
            }
            name_hits = [c for c in code_hits if fold_place_name(c.name) in wanted_names]
            if len(name_hits) == 1:
                return {
                    "status": "matched", "place_id": place_id, "candidate": name_hits[0],
                    "method": "existing_code", "matched_via": "admin_code",
                }
            munis = [c for c in code_hits if c.kind == "municipality"]
            if len(munis) == 1:
                return {
                    "status": "matched", "place_id": place_id, "candidate": munis[0],
                    "method": "existing_code", "matched_via": "admin_code",
                }
            if len(code_hits) == 1:
                return {
                    "status": "matched", "place_id": place_id, "candidate": code_hits[0],
                    "method": "existing_code", "matched_via": "admin_code",
                }
        return {"status": "unmatched", "place_id": place_id, "reason": "code_mismatch", "candidates": []}

    # Gather candidates: primary name first, then aliases & historical_names only if primary has no hit
    pool, near_from_name = _lookup_name_variants(raw_name, provider, index_path)
    matched_via = "name"
    stripped_near_anchor = bool(near_from_name)
    extra_anchors: List[str] = [near_from_name] if near_from_name else []

    if not pool:
        for field_name in ("aliases", "historical_names"):
            for alt in place.get(field_name) or []:
                alt_str = str(alt or "").strip()
                if not alt_str or "?" in alt_str:
                    continue
                alt_hits, alt_near = _lookup_name_variants(alt_str, provider, index_path)
                if alt_hits:
                    pool = alt_hits
                    label = "alias" if field_name == "aliases" else "historical"
                    matched_via = f"{label}: {alt_str}"
                    if alt_near:
                        stripped_near_anchor = True
                        extra_anchors.append(alt_near)
                    break
            if pool:
                break

    if not pool:
        return {"status": "unmatched", "place_id": place_id, "reason": "not_in_index", "candidates": []}

    # Also harvest any "X u Y" proximity hint from aliases even when primary name matched
    for alt in list(place.get("aliases") or []) + list(place.get("historical_names") or []):
        m_alt = _NAME_NEAR_RE.match(_PAREN_RE.sub("", str(alt or "")).strip())
        if m_alt and fold_place_name(m_alt.group(1)) == fold_place_name(_PAREN_RE.sub("", raw_name)):
            extra_anchors.append(m_alt.group(2).strip())

    # Signal 1: existing hand-set coordinates (we will ONLY fill missing admin_code, never overwrite coords!)
    if has_coords:
        cur_lat, cur_lon = float(place["lat"]), float(place["lon"])
        near_pool = sorted(
            ((_haversine_km(cur_lat, cur_lon, c.lat, c.lon), c) for c in pool),
            key=lambda item: item[0],
        )
        within = [(d, c) for d, c in near_pool if d <= EXISTING_COORD_MAX_KM]
        if not within:
            return {
                "status": "unmatched", "place_id": place_id, "reason": "coord_mismatch",
                "candidates": [c.to_dict() for c in pool],
            }
        distinct_munis = {c.municipality_code for _, c in within}
        if len(distinct_munis) == 1:
            return {
                "status": "matched", "place_id": place_id, "candidate": within[0][1],
                "method": "existing_coords", "matched_via": matched_via,
            }
        # Multiple municipalities within 15 km: require clear winner very close to the coords
        best_d, best_c = within[0]
        other_muni_dists = [d for d, c in within[1:] if c.municipality_code != best_c.municipality_code]
        if (
            other_muni_dists
            and best_d <= EXISTING_COORD_TIE_MAX_KM
            and min(other_muni_dists) >= EXISTING_COORD_TIE_MIN_OTHER_KM
            and (best_d <= 0.5 or min(other_muni_dists) >= best_d * EXISTING_COORD_TIE_RATIO)
        ):
            return {
                "status": "matched", "place_id": place_id, "candidate": best_c,
                "method": "existing_coords", "matched_via": matched_via,
            }
        return {
            "status": "ambiguous", "place_id": place_id,
            "reason": "multiple_candidates_near_existing_coords",
            "candidates": [c.to_dict() for _, c in within],
        }

    # Signal 2: parent_place_id hierarchy & proximity consistency (checked even when len(pool) == 1!)
    had_parent_filter = False
    parent_id = place.get("parent_place_id")
    if parent_id and isinstance(places_map.get(parent_id), dict):
        parent = places_map[parent_id]
        p_code = str(parent.get("admin_code") or "").strip() or None
        p_name = fold_place_name(_PAREN_RE.sub("", str(parent.get("name") or "")))
        p_has_coords = parent.get("lat") is not None and parent.get("lon") is not None
        filtered: List[PlaceCandidate] = []
        if p_code:
            filtered = [c for c in pool if c.municipality_code == p_code]
        if not filtered and p_name:
            filtered = [
                c for c in pool
                if fold_place_name(c.municipality_name) == p_name or fold_place_name(c.district) == p_name
            ]
        if not filtered and p_has_coords:
            plat, plon = float(parent["lat"]), float(parent["lon"])
            filtered = [c for c in pool if _haversine_km(plat, plon, c.lat, c.lon) <= PARENT_PROXIMITY_MAX_KM]
        if not filtered:
            return {
                "status": "unmatched", "place_id": place_id, "reason": "parent_mismatch",
                "candidates": [c.to_dict() for c in pool],
            }
        pool = filtered
        had_parent_filter = True

    # Signal 3: explicit district / region / municipality / proximity qualifiers (validate ALL before accepting!)
    admin_quals, prox_anchors = _extract_qualifiers(place)
    prox_anchors.extend(extra_anchors)
    matched_district_hint: Optional[str] = None
    had_district_filter = False
    had_prox_filter = False

    for qual in admin_quals:
        fq = fold_place_name(qual)
        if not fq:
            continue
        # Handle numbered city districts like "Praha 9" -> also check base city name
        fq_base = re.sub(r"\s+\d+$", "", fq).strip()
        is_known_admin = fq in districts or fq_base in districts
        # Check direct match against candidate district, region, or municipality_name
        hits = [
            c for c in pool
            if fold_place_name(c.district) in (fq, fq_base)
            or fold_place_name(c.region) in (fq, fq_base)
            or fold_place_name(c.municipality_name) in (fq, fq_base)
        ]
        if hits:
            pool = hits
            matched_district_hint = qual
            had_district_filter = True
        elif is_known_admin:
            # Explicit modern district/region is recognized in the index, yet NO candidate is in it -> reject!
            return {
                "status": "unmatched", "place_id": place_id, "reason": "district_mismatch",
                "candidates": [c.to_dict() for c in pool],
            }
        else:
            # Unrecognized qualifier (e.g. historical district like "okres Stará Modrá") -> try as proximity anchor
            prox_anchors.append(qual)

    # Apply explicit proximity anchors ("u Velkého Města", "historický okres Háj", etc.)
    for anchor in prox_anchors:
        pt = _resolve_anchor_point(anchor, provider, index_path, ws_coords_by_name, district_hint=matched_district_hint)
        if pt is None:
            continue
        within_prox = [
            c for c in pool
            if _haversine_km(pt[0], pt[1], c.lat, c.lon) <= QUALIFIER_PROXIMITY_MAX_KM
        ]
        if not within_prox:
            return {
                "status": "unmatched", "place_id": place_id, "reason": "proximity_mismatch",
                "candidates": [c.to_dict() for c in pool],
            }
        winner = _filter_by_proximity(
            pool, pt[0], pt[1],
            max_km=QUALIFIER_PROXIMITY_MAX_KM,
            other_min_km=QUALIFIER_PROXIMITY_OTHER_MIN_KM,
        )
        if winner is not None:
            pool = [winner]
        elif len(within_prox) > 1:
            pool = within_prox
        else:
            # One candidate <= max_km and at least one competing candidate inside (max_km, other_min_km):
            # keep all competing near candidates so Signal 4 never accepts a narrow-margin guess.
            pool = [
                c for c in pool
                if _haversine_km(pt[0], pt[1], c.lat, c.lon) < QUALIFIER_PROXIMITY_OTHER_MIN_KM
            ]
        had_prox_filter = True

    # Signal 4: unique match in index (only after ALL explicit parent, district, and proximity constraints passed!)
    if len(pool) == 1:
        if stripped_near_anchor and not had_prox_filter:
            return {
                "status": "unmatched", "place_id": place_id, "reason": "proximity_unverified",
                "candidates": [c.to_dict() for c in pool],
            }
        if had_parent_filter:
            method = "parent_place"
        elif had_prox_filter:
            method = "qualifier_proximity"
        elif had_district_filter:
            method = "district"
        else:
            method = "unique_name"
        return {
            "status": "matched", "place_id": place_id, "candidate": pool[0],
            "method": method, "matched_via": matched_via,
        }

    # Signal 5: parish / jurisdictions disambiguation (from place.parish, place.jurisdictions, parishes/fary file)
    parish_targets: List[Tuple[str, Optional[Tuple[float, float]]]] = []
    if place.get("parish"):
        parish_targets.append((str(place["parish"]).strip(), None))
    extra_obj = place.get("extra")
    if isinstance(extra_obj, dict) and extra_obj.get("parish"):
        parish_targets.append((str(extra_obj["parish"]).strip(), None))
    for jur in place.get("jurisdictions") or []:
        if isinstance(jur, dict) and jur.get("kind") == "parish":
            jname = str(jur.get("name") or "").strip()
            seat_pt: Optional[Tuple[float, float]] = None
            seat_id = jur.get("seat_place_id")
            if seat_id and isinstance(places_map.get(seat_id), dict):
                seat = places_map[seat_id]
                if seat.get("lat") is not None and seat.get("lon") is not None:
                    seat_pt = (float(seat["lat"]), float(seat["lon"]))
            if jname or seat_pt:
                parish_targets.append((jname, seat_pt))
    base_folded = fold_place_name(_PAREN_RE.sub("", raw_name))
    for pname in parish_by_village.get(base_folded) or []:
        parish_targets.append((pname, None))

    for pname, seat_pt in parish_targets:
        fp = fold_place_name(pname)
        pt = seat_pt or (
            _resolve_anchor_point(pname, provider, index_path, ws_coords_by_name, district_hint=matched_district_hint)
            if pname else None
        )
        if pt is not None:
            winner = _filter_by_proximity(
                pool, pt[0], pt[1],
                max_km=PARISH_PROXIMITY_MAX_KM,
                other_min_km=PARISH_PROXIMITY_OTHER_MIN_KM,
                ratio=PARISH_PROXIMITY_RATIO,
            )
            if winner is not None:
                return {
                    "status": "matched", "place_id": place_id, "candidate": winner,
                    "method": "parish", "matched_via": matched_via,
                }
            # When seat coordinates are known, only accept municipality-name match if consistent with them
            if fp:
                muni_hits = [
                    c for c in pool
                    if fold_place_name(c.municipality_name) == fp
                    and _haversine_km(pt[0], pt[1], c.lat, c.lon) <= PARISH_PROXIMITY_MAX_KM
                ]
                if len(muni_hits) == 1:
                    return {
                        "status": "matched", "place_id": place_id, "candidate": muni_hits[0],
                        "method": "parish", "matched_via": matched_via,
                    }
        elif fp:
            muni_hits = [c for c in pool if fold_place_name(c.municipality_name) == fp]
            if len(muni_hits) == 1:
                idx_munis = [
                    c for c in provider.lookup_by_name(pname, index_path=index_path)
                    if c.kind == "municipality"
                ]
                if len({c.municipality_code for c in idx_munis}) == 1:
                    return {
                        "status": "matched", "place_id": place_id, "candidate": muni_hits[0],
                        "method": "parish", "matched_via": matched_via,
                    }

    # Signal 6: neighbouring already-geocoded places of the SAME people
    if neighbor_coords:
        scored_neighbors: List[Tuple[float, PlaceCandidate, str]] = []
        for cand in pool:
            best_d = float("inf")
            best_nid = ""
            for nid, nlat, nlon in neighbor_coords:
                d = _haversine_km(cand.lat, cand.lon, nlat, nlon)
                if d < best_d:
                    best_d = d
                    best_nid = nid
            scored_neighbors.append((best_d, cand, best_nid))
        scored_neighbors.sort(key=lambda item: item[0])
        near_cands = [item for item in scored_neighbors if item[0] <= NEIGHBOR_MAX_KM]
        if len(near_cands) == 1:
            win_d, win_c, win_nid = near_cands[0]
            others = [item[0] for item in scored_neighbors if item[1] is not win_c]
            min_other = min(others) if others else float("inf")
            clear_margin = (
                min_other > NEIGHBOR_OTHER_CLEAR_KM
                or (min_other >= NEIGHBOR_OTHER_MIN_KM and min_other >= max(win_d, 2.0) * NEIGHBOR_OTHER_RATIO)
            )
            if clear_margin:
                return {
                    "status": "matched", "place_id": place_id, "candidate": win_c,
                    "method": "same_person_neighbors", "matched_via": matched_via,
                    "supporting_place_id": win_nid, "supporting_distance_km": round(win_d, 1),
                }

    # Refuse to guess: return all surviving candidates
    return {
        "status": "ambiguous",
        "place_id": place_id,
        "reason": "multiple_candidates",
        "candidates": [c.to_dict() for c in pool],
    }


def format_geocode_report(result: Dict[str, Any]) -> str:
    """Format a geocode dry-run or apply result as a readable plain-text table."""
    lines: List[str] = []
    mode = "DRY RUN (no files written)" if result.get("dry_run") else "APPLIED"
    ctry = result.get("country") or "ALL"
    lines.append(f"Spatial geocode [{mode}] — country: {ctry}")

    index_meta = result.get("index_meta") or {}
    for code, meta in sorted(index_meta.items()):
        if meta.get("built"):
            lines.append(
                f"  Index {code}: {meta.get('provider')} ({meta.get('data_date')}, "
                f"{meta.get('entry_count')} entries, {meta.get('attribution')})"
            )
        else:
            lines.append(f"  Index {code}: not built (run: engine spatial index update --country {code})")

    lines.append(
        f"Summary: updated={result.get('updated_count', 0)} "
        f"(coords_added={result.get('coords_added', 0)}, codes_added={result.get('codes_added', 0)}), "
        f"ambiguous={result.get('ambiguous_count', 0)}, "
        f"unmatched={result.get('unmatched_count', 0)}, "
        f"skipped_existing={result.get('skipped_existing', 0)}, "
        f"failed={result.get('failed_count', 0)}"
    )

    updated = result.get("updated") or []
    if updated:
        lines.append("")
        lines.append(f"Matched ({len(updated)}):")
        header = f"  {'Place ID':30s} {'Name':28s} {'Code':8s} {'Coords':21s} {'Method':22s} {'Matched'}"
        lines.append(header)
        lines.append("  " + "-" * (len(header) - 2))
        for item in updated:
            coords = f"{item['lat']:.5f}, {item['lon']:.5f}" if item.get("lat") is not None else "-"
            m_label = item.get("matched_name") or item.get("name") or ""
            if item.get("district"):
                m_label = f"{m_label} ({item['district']})"
            code_str = str(item.get("admin_code") or "-")
            method = str(item.get("method") or item.get("provider") or "")
            lines.append(
                f"  {str(item['place_id'])[:30]:30s} {str(item.get('name') or '')[:28]:28s} "
                f"{code_str[:8]:8s} {coords:21s} {method[:22]:22s} {m_label}"
            )

    ambiguous = result.get("ambiguous") or []
    if ambiguous:
        lines.append("")
        lines.append(f"Ambiguous — left untouched ({len(ambiguous)}):")
        for item in ambiguous:
            cands = item.get("candidates") or []
            lines.append(f"  {item['place_id']} ({item.get('name')}) — {len(cands)} candidates:")
            for c in cands[:8]:
                dist = f", okres {c['district']}" if c.get("district") else ""
                muni = f" [obec {c['municipality_name']}]" if c.get("municipality_name") and c["municipality_name"] != c["name"] else ""
                lines.append(
                    f"    - {c['name']}{muni}{dist} (code {c['municipality_code']}, {c['kind']}, "
                    f"{c['lat']:.5f}, {c['lon']:.5f})"
                )
            if len(cands) > 8:
                lines.append(f"    ... and {len(cands) - 8} more")

    unmatched = result.get("unmatched") or []
    if unmatched:
        lines.append("")
        lines.append(f"Unmatched — left untouched ({len(unmatched)}):")
        for item in unmatched:
            lines.append(f"  {item['place_id']:30s} {str(item.get('name') or ''):28s} reason={item.get('reason')}")

    return "\n".join(lines) + "\n"
