"""Spatial parish & jurisdiction awareness with expanding-ring search and movement-pattern weighting.

Ranks neighboring parishes around a target place or person in expanding rings:
  - Ring 0: Home parish (0 km) + all sibling affiliated villages (přifařené obce)
  - Ring 1: Near neighborhood (<= 7 km) + kin/domain promotions
  - Ring 2: Wider region (7–15 km), index-prioritized
  - Ring 3: Extended / mobile range (15–30 km) for mobile occupations or explicit radius

Cross-checks book availability against `data/log/` coverage so agents skip already-exhausted
books for the queried person without hiding them for other family members.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import time
import unicodedata
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .coverage import PlaceCatalogue
from .db import default_db_path, sync_db
from .geocoder import polite_fetch_json
from .reasoner import _haversine_km
from .storage import CanonicalStore, read_json, write_json_atomic

MOBILITY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ontology", "mobility.json")
_MOBILITY_CACHE: Optional[Dict[str, Any]] = None

DOMAIN_KINDS = frozenset({"estate", "domain", "bezirk", "canton", "kreis", "panstvi"})
PARISH_KINDS = frozenset({"parish", "civil_registry", "commune"})
KIND_MAP = {
    "B": "B", "N": "B", "BIRTH": "B", "BAPTISM": "B",
    "M": "M", "O": "M", "MARRIAGE": "M", "BANNS": "M",
    "D": "D", "Z": "D", "DEATH": "D", "BURIAL": "D",
}
GOV_PARISH_TYPES = frozenset({"35", "42", "95", "150", "172", "173", "213", "214"})

MATRIKY_INDEX_OBCE_URL = "https://pe-pan.github.io/matriky-index/data/obce.json"
GOV_BBOX_URL = "https://gov.genealogy.net/api/searchByBoundingBox"

_COMPOUND_PREFIX = r"(?:Nov[ýáé]|Star[ýáé]|Horn[íi]|Doln[íi]|Velk[ýáé]|Mal[ýáé]|Česk[ýáé]|Vysok[ýáé]|Svat[ýáé])"
_CAP_WORD = r"[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][A-Za-zÁČĎÉĚÍŇÓŘŠŤÚŮÝŽáčďéěíňóřšťúůýž\-]+"
ESTATE_PATTERNS = (
    re.compile(rf"\b(?:k\s+)?panstv[ií]\s+((?:{_COMPOUND_PREFIX}\s+)?{_CAP_WORD})", re.U),
    re.compile(rf"\bvelkostatk[uů]?\s+((?:{_COMPOUND_PREFIX}\s+)?{_CAP_WORD})", re.U),
    re.compile(r"\b(?:Herrschaft|Dominium)\s+([A-ZÄÖÜÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][A-Za-zÄÖÜäöüßÁČĎÉĚÍŇÓŘŠŤÚŮÝŽáčďéěíňóřšťúůýž\-]+)", re.U),
)
ESTATE_STOPWORDS = frozenset({
    "patrici", "patricich", "poddany", "poddana", "poddani", "panstvi", "velkostatek",
    "herrschaft", "dominium", "obec", "obce", "farnost", "okres", "kraj", "byl", "byla",
})


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")


def _anachronistic_parish_min_year(name: str) -> Optional[int]:
    """Return earliest historically possible year for non-traditional/modern registry headings, or None."""
    folded = _fold(name)
    if "third reich" in folded or "treti rise" in folded or "reichsburger" in folded:
        return 1938
    if "hussite" in folded or "husitsk" in folded:
        return 1920
    if "churchless" in folded or "bez vyznani" in folded or "civil register" in folded or "civilni matrik" in folded or "standesamt" in folded:
        return 1870
    return None


def _is_anachronistic(name: str, eff_years: Optional[Tuple[int, int]]) -> bool:
    if not eff_years:
        return False
    min_y = _anachronistic_parish_min_year(name)
    return min_y is not None and eff_years[1] < min_y


def _normalize_kind(kind: Optional[str]) -> Optional[str]:
    if not kind:
        return None
    norm = KIND_MAP.get(str(kind).strip().upper())
    if not norm:
        raise ValueError(f"Unsupported event kind: {kind!r} (expected B, M, D, birth, marriage, or death)")
    return norm


def load_mobility_config() -> Dict[str, Any]:
    global _MOBILITY_CACHE
    if _MOBILITY_CACHE is None:
        with open(MOBILITY_PATH, encoding="utf-8") as f:
            _MOBILITY_CACHE = json.load(f)
    return _MOBILITY_CACHE


def infer_mobility_profile(
    occupations: Iterable[str],
    *,
    kind: Optional[str] = None,
    override: Optional[str] = None,
) -> Dict[str, Any]:
    """Classify movement profile (`settled`, `marriage_bride`, `mobile`, `default`) from occupation strings and event kind."""
    cfg = load_mobility_config()
    profiles = cfg["profiles"]
    norm_kind = _normalize_kind(kind) if kind else None

    if override and override != "auto":
        if override not in profiles:
            raise ValueError(f"Unknown mobility profile: {override!r} (choose from {', '.join(sorted(profiles))})")
        chosen = override
        matched_terms: List[str] = []
    else:
        tokens: List[str] = []
        for occ in occupations:
            for tok in re.findall(r"[^\W\d_]+", _fold(str(occ or ""))):
                if len(tok) >= 3:
                    tokens.append(tok)

        mobile_stems = profiles["mobile"]["occupation_stems"]
        settled_stems = profiles["settled"]["occupation_stems"]

        mobile_hits = sorted({t for t in tokens if any(t.startswith(s) for s in mobile_stems)})
        settled_hits = sorted({t for t in tokens if any(t.startswith(s) for s in settled_stems)})

        if mobile_hits:
            chosen = "mobile"
            matched_terms = mobile_hits
        elif settled_hits:
            chosen = "settled"
            matched_terms = settled_hits
        elif norm_kind == "M":
            chosen = "marriage_bride"
            matched_terms = []
        else:
            chosen = "default"
            matched_terms = []

    spec = dict(profiles[chosen])
    return {
        "profile": chosen,
        "label": spec["label"],
        "matched_occupations": matched_terms,
        "default_radius_km": float(spec["default_radius_km"]),
        "max_ring": int(spec["max_ring"]),
        "promote_same_domain": bool(spec["promote_same_domain"]),
        "promote_direct_kin": bool(spec["promote_direct_kin"]),
        "child_residence_death_boost": float(spec["child_residence_death_boost"]),
        "same_domain_boost": float(spec["same_domain_boost"]),
        "kin_boost": float(spec["kin_boost"]),
        "index_boost": float(spec["index_boost"]),
    }


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    d = base / "genealogy-engine" / "gazetteer"
    d.mkdir(parents=True, exist_ok=True)
    return d


class ParishProvider:
    """Pluggable external parish/gazetteer provider interface."""

    name: str = "base"

    def enrich_and_discover(
        self,
        *,
        anchor_lat: Optional[float],
        anchor_lon: Optional[float],
        radius_km: float,
        country: str,
        existing_parishes: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Optionally enrich `existing_parishes` in-place and return newly discovered parish dicts."""
        return []


class MatrikyIndexProvider(ParishProvider):
    """Community PERO OCR parish index provider (`pe-pan/matriky-index`, `data/obce.json`)."""

    name = "matriky-index"

    def __init__(
        self,
        *,
        url: str = MATRIKY_INDEX_OBCE_URL,
        cache_ttl_sec: int = 7 * 86400,
        fetcher: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.url = url
        self.cache_ttl_sec = cache_ttl_sec
        self._fetcher = fetcher

    def _load_data(self) -> Dict[str, Any]:
        if self._fetcher is not None:
            data = self._fetcher(self.url)
            return data if isinstance(data, dict) else {}
        cache_file = _cache_dir() / "matriky_index_obce.json"
        if cache_file.is_file() and (time.time() - cache_file.stat().st_mtime) < self.cache_ttl_sec:
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        data = polite_fetch_json(self.url)
        if isinstance(data, dict):
            try:
                cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return data
        return {}

    def enrich_and_discover(
        self,
        *,
        anchor_lat: Optional[float],
        anchor_lon: Optional[float],
        radius_km: float,
        country: str,
        existing_parishes: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if country and country.upper() != "CZ":
            return []
        data = self._load_data()
        if not data:
            return []

        # Index parishes by folded name for fast matching against obce.json occurrences
        parish_by_fold = {k: v for k, v in existing_parishes.items()}
        for slug, entry in data.items():
            if not isinstance(entry, dict):
                continue
            names = list(entry.get("nazvy") or [])
            for occ in entry.get("vyskyty") or []:
                if not isinstance(occ, dict):
                    continue
                farnost = str(occ.get("farnost") or "").strip()
                if not farnost:
                    continue
                fkey = _fold(farnost)
                # Also match leading word before book number ("Albrechtice 02, ...")
                lead_key = _fold(re.split(r"[\d,]", farnost, maxsplit=1)[0].strip())
                target = parish_by_fold.get(fkey) or parish_by_fold.get(lead_key)
                if target is None:
                    continue
                for n in names:
                    if n and n not in target["affiliated_villages"]:
                        target["affiliated_villages"].append(n)
                zapisu = _safe_int(occ.get("zapisu") or entry.get("zapisu"), 0)
                knihy = _safe_int(occ.get("knihy"), 1)
                archiv = str(occ.get("archiv") or "matriky-index")
                book_id = f"matriky-index:{slug}:{archiv}"
                if not any(b.get("id") == book_id for b in target["books"]):
                    target["books"].append({
                        "id": book_id,
                        "parish": target["name"],
                        "number": f"PERO OCR ({knihy} books, {zapisu} entries)",
                        "kinds": {},
                        "index": True,
                        "online": True,
                        "portal": "matriky-index",
                        "availability": "volunteer_index",
                        "status": "UNSEARCHED",
                        "matched_logs": [],
                        "other_person_logs": [],
                        "url": f"https://pe-pan.github.io/matriky-index/obec/{slug}.html",
                        "note": f"Community PERO OCR index ({archiv})",
                    })
        return []


class GovGazetteerProvider(ParishProvider):
    """CompGen GOV historical gazetteer provider (`gov.genealogy.net/api/searchByBoundingBox`)."""

    name = "gov"

    def __init__(
        self,
        *,
        url: str = GOV_BBOX_URL,
        cache_ttl_sec: int = 14 * 86400,
        fetcher: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.url = url
        self.cache_ttl_sec = cache_ttl_sec
        self._fetcher = fetcher

    def _query_bbox(self, lat0: float, lat1: float, lon0: float, lon1: float) -> List[Dict[str, Any]]:
        q = urllib.parse.urlencode({
            "latitude0": f"{lat0:.4f}",
            "latitude1": f"{lat1:.4f}",
            "longitude0": f"{lon0:.4f}",
            "longitude1": f"{lon1:.4f}",
        })
        full_url = f"{self.url}?{q}"
        if self._fetcher is not None:
            data = self._fetcher(full_url)
            return data if isinstance(data, list) else []
        cache_name = f"gov_{lat0:.4f}_{lat1:.4f}_{lon0:.4f}_{lon1:.4f}.json"
        cache_file = _cache_dir() / cache_name
        if cache_file.is_file() and (time.time() - cache_file.stat().st_mtime) < self.cache_ttl_sec:
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        data = polite_fetch_json(full_url)
        if isinstance(data, list):
            try:
                cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return data
        return []

    def enrich_and_discover(
        self,
        *,
        anchor_lat: Optional[float],
        anchor_lon: Optional[float],
        radius_km: float,
        country: str,
        existing_parishes: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if anchor_lat is None or anchor_lon is None:
            return []
        dlat = radius_km / 111.0
        dlon = radius_km / max(15.0, 111.0 * math.cos(math.radians(anchor_lat)))
        items = self._query_bbox(anchor_lat - dlat, anchor_lat + dlat, anchor_lon - dlon, anchor_lon + dlon)
        discovered: List[Dict[str, Any]] = []
        for obj in items:
            if not isinstance(obj, dict):
                continue
            types = {str(t.get("value") or "") for t in (obj.get("type") or []) if isinstance(t, dict)}
            if not (types & GOV_PARISH_TYPES):
                continue
            pos = obj.get("position") or {}
            lat, lon = pos.get("lat"), pos.get("lon")
            if lat is None or lon is None:
                continue
            names = [n for n in (obj.get("name") or []) if isinstance(n, dict) and n.get("value")]
            if not names:
                continue
            # Prefer language matching country, else first listed name
            pref_lang = {"CZ": "cze", "AT": "deu", "DE": "deu", "FR": "fra", "IT": "ita"}.get(country.upper(), "")
            chosen = next((n["value"] for n in names if n.get("lang") == pref_lang), names[0]["value"])
            fkey = _fold(chosen)
            if fkey in existing_parishes:
                continue
            denom = "evangelical" if "214" in types else ("catholic" if "213" in types else "unspecified")
            discovered.append({
                "key": fkey,
                "name": chosen,
                "seat_place_id": None,
                "lat": float(lat),
                "lon": float(lon),
                "denomination": denom,
                "affiliated_villages": [chosen],
                "estates": set(),
                "books": [],
                "source": "gov",
                "gov_id": obj.get("id"),
            })
        return discovered


def _parse_year_spans(text: str) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    for m in re.finditer(r"\b(\d{4})\s*[-–—..]+\s*(\d{4})\b", text or ""):
        a, b = int(m.group(1)), int(m.group(2))
        spans.append((min(a, b), max(a, b)))
    if not spans:
        for m in re.finditer(r"\b(\d{4})\b", text or ""):
            y = int(m.group(1))
            spans.append((y, y))
    return spans


def _spans_cover_range(spans: Sequence[Tuple[int, int]], target: Tuple[int, int]) -> Tuple[bool, bool]:
    """Return (fully_covers, partially_overlaps) for target `(y1, y2)`."""
    if not spans:
        return False, False
    t1, t2 = target
    overlaps = [(max(a, t1), min(b, t2)) for a, b in spans if a <= t2 and b >= t1]
    if not overlaps:
        return False, False
    overlaps.sort()
    merged: List[Tuple[int, int]] = []
    for a, b in overlaps:
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    full = len(merged) == 1 and merged[0][0] <= t1 and merged[0][1] >= t2
    return full, True


def _year_range_overlaps(a: Optional[int], b: Optional[int], target: Optional[Tuple[int, int]]) -> bool:
    if target is None:
        return True
    t1, t2 = target
    lo = a if a is not None else 0
    hi = b if b is not None else 9999
    return lo <= t2 and hi >= t1


def _load_search_logs(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    searched_by_log: Dict[str, Set[str]] = defaultdict(set)
    for r in con.execute("SELECT log_id, person_id FROM search_log_persons WHERE role='searched'"):
        searched_by_log[r["log_id"]].add(r["person_id"])
    logs: List[Dict[str, Any]] = []
    for r in con.execute(
        "SELECT id, log_date, volume_id, outcome, text, persons_json, coverage_json FROM search_log "
        "ORDER BY source_file, rowid"
    ):
        pids = set(searched_by_log.get(r["id"], set()))
        for p in json.loads(r["persons_json"] or "[]"):
            if isinstance(p, dict) and p.get("role") == "searched" and p.get("id"):
                pids.add(p["id"])
        logs.append({
            "id": r["id"],
            "date": r["log_date"] or "",
            "volume_id": r["volume_id"] or "",
            "outcome": r["outcome"] or "",
            "text": r["text"] or "",
            "searched_persons": pids,
            "coverage": json.loads(r["coverage_json"] or "[]"),
        })
    return logs


def _book_matches_log(book: Dict[str, Any], log: Dict[str, Any], cov_item: Optional[Dict[str, Any]]) -> bool:
    vol_ids = set(book.get("volume_ids") or [])
    if log["volume_id"] and log["volume_id"] in vol_ids:
        return True
    bid = str(book.get("id") or "").strip()
    parish_fold = _fold(book.get("parish") or "")
    number = str(book.get("number") or "").strip()
    if cov_item:
        ref = str(cov_item.get("ref") or "")
        coll = _fold(str(cov_item.get("collection") or ""))
        url = str(cov_item.get("url") or "")
        if bid and (re.search(rf"\b{re.escape(bid)}\b", ref) or re.search(rf"/{re.escape(bid)}(?:/|$)", url)):
            return True
        if parish_fold and parish_fold in coll and number and re.search(rf"\b0*{re.escape(number.lstrip('0') or number)}\b", ref):
            return True
    elif bid and re.search(rf"\b{re.escape(bid)}\b", log["text"]):
        return True
    return False


def _evaluate_book_log_status(
    book: Dict[str, Any],
    logs: Sequence[Dict[str, Any]],
    *,
    person_id: Optional[str],
    target_years: Optional[Tuple[int, int]],
) -> Tuple[str, List[str], List[str]]:
    """Return `(status, matched_log_ids, other_person_log_ids)` for one book."""
    own_full = False
    own_partial = False
    own_catalog = False
    matched_logs: List[str] = []
    other_logs: List[str] = []

    # Narrow target to the overlap of the book's own coverage and the query range
    book_years: Optional[Tuple[int, int]] = None
    for span in (book.get("kinds") or {}).values():
        if isinstance(span, (list, tuple)) and len(span) == 2:
            if book_years is None:
                book_years = (int(span[0]), int(span[1]))
            else:
                book_years = (min(book_years[0], int(span[0])), max(book_years[1], int(span[1])))
    effective_target = target_years
    if target_years and book_years:
        lo, hi = max(target_years[0], book_years[0]), min(target_years[1], book_years[1])
        effective_target = (lo, hi) if lo <= hi else target_years

    own_spans: List[Tuple[int, int]] = []
    for log in logs:
        # Other researchers' notes say nothing about whether anyone opened the book.
        cov_items = [ci for ci in log["coverage"] or [None] if (ci or {}).get("checked") != "compiled"]
        hit_items = [ci for ci in cov_items if _book_matches_log(book, log, ci)]
        if not hit_items:
            continue
        if person_id is None:
            is_for_person = not log["searched_persons"]
        else:
            is_for_person = person_id in log["searched_persons"]
        if not is_for_person:
            if log["id"] not in other_logs:
                other_logs.append(log["id"])
            continue
        if log["id"] not in matched_logs:
            matched_logs.append(log["id"])
        outcome = log["outcome"]
        for ci in hit_items:
            checked = (ci or {}).get("checked") or ("register" if outcome == "not_found" else "catalog")
            if checked == "catalog":
                own_catalog = True
                continue
            spans = _parse_year_spans((ci or {}).get("years") or "")
            if outcome in ("not_found", "found_elsewhere") and checked in ("index", "register"):
                if not effective_target:
                    own_full = True
                elif spans:
                    own_spans.extend(spans)
                    full, part = _spans_cover_range(own_spans, effective_target)
                    if full:
                        own_full = True
                    elif part:
                        own_partial = True
                else:
                    own_full = True
            else:
                own_partial = True

    if own_full:
        return "EXHAUSTED", matched_logs, other_logs
    if own_partial:
        return "PARTIAL", matched_logs, other_logs
    if own_catalog:
        return "CATALOG_ONLY", matched_logs, other_logs
    return "UNSEARCHED", matched_logs, other_logs


def _family_footprint(
    con: sqlite3.Connection,
    person_id: str,
    target_years: Optional[Tuple[int, int]],
    place_parish_map: Dict[str, Set[str]],
) -> Dict[str, List[Dict[str, Any]]]:
    """Return `{parish_key: [{person_id, name, relation, event_kind, year, label, is_direct_kin, is_married_child}]}`."""
    rel_map: Dict[str, str] = {}
    for r in con.execute(
        "SELECT kind, from_person_id, to_person_id, role FROM relationships WHERE status='accepted' AND (from_person_id=? OR to_person_id=?)",
        (person_id, person_id),
    ):
        if r["kind"] == "couple":
            other = r["to_person_id"] if r["from_person_id"] == person_id else r["from_person_id"]
            rel_map[other] = "spouse"
        elif r["kind"] == "parent_child":
            if r["from_person_id"] == person_id:
                rel_map[r["to_person_id"]] = "child"
            else:
                rel_map[r["from_person_id"]] = "parent"

    # Siblings (share at least one parent)
    parents = [pid for pid, rel in rel_map.items() if rel == "parent"]
    if parents:
        qmarks = ",".join("?" for _ in parents)
        for r in con.execute(
            f"SELECT to_person_id FROM relationships WHERE kind='parent_child' AND status='accepted' AND from_person_id IN ({qmarks})",
            parents,
        ):
            sib = r["to_person_id"]
            if sib != person_id and sib not in rel_map:
                rel_map[sib] = "sibling"

    # Godparents & witnesses from the person's own events
    for r in con.execute(
        """SELECT ep2.person_id, ep2.role
           FROM event_participants ep1
           JOIN event_participants ep2 ON ep2.event_id = ep1.event_id
           WHERE ep1.person_id = ? AND ep2.person_id <> ? AND ep2.role IN ('godparent', 'witness')""",
        (person_id, person_id),
    ):
        if r["person_id"] not in rel_map:
            rel_map[r["person_id"]] = r["role"]

    if not rel_map:
        return {}

    names = {
        r["id"]: r["full_name"] or r["id"]
        for r in con.execute(
            f"SELECT id, full_name FROM persons WHERE id IN ({','.join('?' for _ in rel_map)})",
            list(rel_map.keys()),
        )
    }

    window = (target_years[0] - 25, target_years[1] + 25) if target_years else None
    footprint: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    seen: Set[Tuple[str, str, str, Optional[int]]] = set()

    qmarks = ",".join("?" for _ in rel_map)
    for r in con.execute(
        f"""SELECT ep.person_id, e.kind, e.year, e.place_id
            FROM event_participants ep
            JOIN events e ON e.id = ep.event_id
            WHERE e.status = 'accepted' AND e.place_id IS NOT NULL AND ep.person_id IN ({qmarks})""",
        list(rel_map.keys()),
    ):
        yr = r["year"]
        if window and yr is not None and not (window[0] <= yr <= window[1]):
            continue
        pkeys = place_parish_map.get(r["place_id"], set())
        rel = rel_map[r["person_id"]]
        pname = names.get(r["person_id"], r["person_id"])
        is_direct = rel in ("child", "spouse", "parent", "sibling")
        is_married_child = rel == "child" and r["kind"] in ("marriage", "residence", "baptism", "birth")
        for pk in pkeys:
            sig = (pk, r["person_id"], r["kind"], yr)
            if sig in seen:
                continue
            seen.add(sig)
            yr_str = f" {yr}" if yr else ""
            footprint[pk].append({
                "person_id": r["person_id"],
                "name": pname,
                "relation": rel,
                "event_kind": r["kind"],
                "year": yr,
                "label": f"{rel} {pname} ({r['kind']}{yr_str})",
                "is_direct_kin": is_direct,
                "is_married_child": is_married_child,
            })
    return footprint


def _resolve_person_context(
    con: sqlite3.Connection,
    person_id: str,
    kind: Optional[str],
) -> Dict[str, Any]:
    prow = con.execute("SELECT id, full_name, sex FROM persons WHERE id=?", (person_id,)).fetchone()
    if prow is None:
        raise ValueError(f"Unknown person ID: {person_id}")
    pc = con.execute("SELECT * FROM person_computed WHERE person_id=?", (person_id,)).fetchone()

    ev_rows = [
        dict(r) for r in con.execute(
            """SELECT e.kind, e.year, e.place_id, ep.occupation, ep.role
               FROM event_participants ep
               JOIN events e ON e.id = ep.event_id
               WHERE ep.person_id = ? AND e.status = 'accepted'
               ORDER BY COALESCE(e.year, 9999)""",
            (person_id,),
        )
    ]

    occupations = [r["occupation"] for r in ev_rows if r.get("occupation")]
    # Fallback to spouse/father occupations if the person (e.g. wife/widow) has none recorded
    if not occupations:
        rel_ids = [
            r["other"] for r in con.execute(
                """SELECT CASE WHEN from_person_id=? THEN to_person_id ELSE from_person_id END AS other
                   FROM relationships
                   WHERE status='accepted'
                     AND ((kind='couple' AND (from_person_id=? OR to_person_id=?))
                          OR (kind='parent_child' AND to_person_id=? AND role='father'))""",
                (person_id, person_id, person_id, person_id),
            )
        ]
        if rel_ids:
            qmarks = ",".join("?" for _ in rel_ids)
            occupations = [
                r["occupation"] for r in con.execute(
                    f"SELECT DISTINCT occupation FROM event_participants WHERE person_id IN ({qmarks}) AND occupation IS NOT NULL AND occupation <> ''",
                    rel_ids,
                )
            ]

    # Choose anchor place: prefer primary roles (principal/groom/bride/spouse/parent) over witness/godparent
    placed_events = [r for r in ev_rows if r.get("place_id")]
    primary_placed = [r for r in placed_events if (r.get("role") or "") not in ("witness", "godparent", "officiant", "midwife", "mentioned")]
    candidate_events = primary_placed or placed_events
    anchor_place_id: Optional[str] = None
    if kind == "B" and pc and pc["birth_place_id"]:
        anchor_place_id = pc["birth_place_id"]
    elif kind == "D":
        if pc and pc["death_place_id"]:
            anchor_place_id = pc["death_place_id"]
        elif candidate_events:
            anchor_place_id = candidate_events[-1]["place_id"]
    if not anchor_place_id and candidate_events:
        anchor_place_id = candidate_events[-1]["place_id"]

    # Derive year range if caller didn't pass --years
    year_range: Optional[Tuple[int, int]] = None
    if pc:
        if kind == "B":
            if pc["birth_year"]:
                year_range = (pc["birth_year"] - 2, pc["birth_year"] + 2)
            elif pc["est_birth_min"] and pc["est_birth_max"]:
                year_range = (pc["est_birth_min"], pc["est_birth_max"])
        elif kind == "D":
            if pc["death_year"]:
                year_range = (pc["death_year"] - 2, pc["death_year"] + 2)
            elif pc["est_death_min"] and pc["est_death_max"]:
                year_range = (pc["est_death_min"], pc["est_death_max"])
            else:
                dated = [r["year"] for r in ev_rows if r.get("year")]
                if dated:
                    last_y = max(dated)
                    year_range = (last_y, min(last_y + 45, (pc["birth_year"] + 95) if pc["birth_year"] else last_y + 45))
        elif kind == "M":
            if pc["birth_year"]:
                year_range = (pc["birth_year"] + 16, pc["birth_year"] + 45)
            elif pc["est_birth_min"] and pc["est_birth_max"]:
                year_range = (pc["est_birth_min"] + 16, pc["est_birth_max"] + 45)

    return {
        "id": prow["id"],
        "full_name": prow["full_name"] or prow["id"],
        "sex": prow["sex"] or "U",
        "anchor_place_id": anchor_place_id,
        "year_range": year_range,
        "occupations": occupations,
    }


def nearby_parishes(
    con: sqlite3.Connection,
    root: str,
    *,
    person_id: Optional[str] = None,
    place: Optional[str] = None,
    kind: Optional[str] = None,
    year_range: Optional[Tuple[int, int]] = None,
    radius_km: Optional[float] = None,
    profile: str = "auto",
    denomination: str = "all",
    include_searched: bool = False,
    providers: Optional[Sequence[ParishProvider]] = None,
) -> Dict[str, Any]:
    """Rank neighboring parishes in expanding rings around a place or person."""
    norm_kind = _normalize_kind(kind) if kind else None
    catalogue = PlaceCatalogue.from_db(con)

    person_ctx: Optional[Dict[str, Any]] = None
    if person_id:
        person_ctx = _resolve_person_context(con, person_id, norm_kind)

    # Resolve anchor place_id
    anchor_place_id: Optional[str] = None
    if place:
        if catalogue.has(place):
            anchor_place_id = place
        else:
            anchor_place_id = catalogue.resolve(place)
        if not anchor_place_id:
            raise ValueError(f"Unknown place: {place!r}")
    elif person_ctx and person_ctx["anchor_place_id"]:
        anchor_place_id = person_ctx["anchor_place_id"]
    else:
        raise ValueError("Provide --place or a --person with at least one placed event")

    eff_years = year_range or (person_ctx["year_range"] if person_ctx else None)
    occupations = person_ctx["occupations"] if person_ctx else []
    mob = infer_mobility_profile(occupations, kind=norm_kind, override=profile)

    cfg = load_mobility_config()
    r1_km = float(cfg["ring_radii_km"]["ring1"])
    r2_km = float(cfg["ring_radii_km"]["ring2"])
    eff_radius = float(radius_km) if radius_km is not None else mob["default_radius_km"]
    max_ring = 3 if (eff_radius > r2_km or mob["max_ring"] >= 3) else mob["max_ring"]

    # Load all places
    places_by_id: Dict[str, Dict[str, Any]] = {}
    for r in con.execute("SELECT id, name, country, lat, lon FROM places"):
        places_by_id[r["id"]] = dict(r)
    anchor_row = places_by_id.get(anchor_place_id)
    if not anchor_row:
        raise ValueError(f"Place {anchor_place_id!r} not found in SQLite (run `engine sync` first)")

    anchor_lat, anchor_lon = anchor_row["lat"], anchor_row["lon"]
    anchor_country = (anchor_row["country"] or "").upper()

    # Load all jurisdictions & build parish entities + estate memberships
    estates_by_place: Dict[str, Set[str]] = defaultdict(set)
    parishes: Dict[str, Dict[str, Any]] = {}
    place_parish_map: Dict[str, Set[str]] = defaultdict(set)
    home_parish_keys: Set[str] = set()
    anchor_parish_meta: Dict[str, Dict[str, Any]] = {}
    active_parishes_per_place: Dict[str, List[Tuple[str, str]]] = defaultdict(list)

    for r in con.execute(
        "SELECT place_id, kind, name, from_year, to_year, volume_ids_json, seat_place_id, denomination, extra_json "
        "FROM place_jurisdictions"
    ):
        jkind = (r["kind"] or "").lower()
        if not _year_range_overlaps(r["from_year"], r["to_year"], eff_years):
            continue
        pid = r["place_id"]
        jname = (r["name"] or "").strip()
        if not jname:
            continue
        if jkind in DOMAIN_KINDS:
            estates_by_place[pid].add(jname)
            continue
        if jkind not in PARISH_KINDS:
            continue
        if _is_anachronistic(jname, eff_years):
            continue
        pkey = _fold(jname)
        place_parish_map[pid].add(pkey)
        active_parishes_per_place[pid].append((pkey, jname))
        if pid == anchor_place_id:
            home_parish_keys.add(pkey)
            meta = anchor_parish_meta.setdefault(pkey, {"from_year": None, "to_year": None, "denomination": "unspecified"})
            if r["from_year"] is not None:
                meta["from_year"] = min(meta["from_year"], r["from_year"]) if meta["from_year"] is not None else r["from_year"]
            if r["to_year"] is not None:
                meta["to_year"] = max(meta["to_year"], r["to_year"]) if meta["to_year"] is not None else r["to_year"]
            denom_here = (r["denomination"] or ("evangelical" if "(evang" in jname.lower() else "")).lower()
            if denom_here:
                meta["denomination"] = denom_here
        entry = parishes.get(pkey)
        if entry is None:
            seat_id = r["seat_place_id"] or catalogue.resolve(jname)
            seat = places_by_id.get(seat_id) if seat_id else None
            jextra = json.loads(r["extra_json"] or "{}")
            inferred_denom = (r["denomination"] or ("evangelical" if "(evang" in jname.lower() else "unspecified")).lower()
            entry = {
                "key": pkey,
                "name": jname,
                "seat_place_id": seat_id,
                "lat": seat["lat"] if seat else None,
                "lon": seat["lon"] if seat else None,
                "denomination": inferred_denom,
                "portal": jextra.get("portal") or "",
                "portal_id": jextra.get("portal_id"),
                "affiliated_villages": [],
                "affiliated_place_ids": set(),
                "estates": set(),
                "volume_ids": set(),
                "books": [],
                "source": "workspace",
            }
            parishes[pkey] = entry
        if r["denomination"] and entry["denomination"] == "unspecified":
            entry["denomination"] = r["denomination"].lower()
        vname = places_by_id.get(pid, {}).get("name") or pid
        if vname not in entry["affiliated_villages"]:
            entry["affiliated_villages"].append(vname)
        entry["affiliated_place_ids"].add(pid)
        for vid in json.loads(r["volume_ids_json"] or "[]"):
            entry["volume_ids"].add(vid)

    # For seatless workspace parishes, fall back to coordinates of a village where this parish is the SOLE active parish
    # (prevents stray foreign-parish entries on multi-parish hubs from inheriting the hub's coordinates).
    for pid, plist in active_parishes_per_place.items():
        unique_keys = {pk for pk, _ in plist}
        if len(unique_keys) == 1:
            only_key = next(iter(unique_keys))
            entry = parishes.get(only_key)
            pl = places_by_id.get(pid)
            if entry and entry["lat"] is None and pl and pl.get("lat") is not None:
                entry["lat"] = pl["lat"]
                entry["lon"] = pl["lon"]

    # Propagate estates from seat + affiliated villages onto each parish entity
    for entry in parishes.values():
        pids = set(entry["affiliated_place_ids"])
        if entry["seat_place_id"]:
            pids.add(entry["seat_place_id"])
        for pid in pids:
            entry["estates"].update(estates_by_place.get(pid, set()))

    # Load known SQLite volumes so we can match each parishes.json book ONLY to its own volume_id
    vol_rows = {r["id"]: dict(r) for r in con.execute("SELECT id, archive, portal, title, url FROM volumes")}

    def _matching_volume_ids(book_id: Any, parish_name: str, number: str, candidate_vids: Iterable[str]) -> List[str]:
        matched: List[str] = []
        bid_str = str(book_id or "").strip()
        pfold = _fold(parish_name)
        num_norm = str(number or "").strip().lstrip("0") or str(number or "").strip()
        for vid in candidate_vids:
            v = vol_rows.get(vid)
            if not v:
                continue
            vurl = v.get("url") or ""
            vtitle = _fold(v.get("title") or "")
            if bid_str and re.search(rf"/{re.escape(bid_str)}(?:/|$)", vurl):
                matched.append(vid)
            elif pfold and pfold in vtitle and num_norm and re.search(rf"\b0*{re.escape(num_norm)}\b", vtitle):
                matched.append(vid)
        return matched

    # Enrich books from CZ data/parishes.json (data/fary.json)
    from ..adapters.cz.parishes import load_normalized_parishes
    cz_parishes = load_normalized_parishes(root)
    seen_books_per_parish: Dict[str, Set[Tuple[Any, str]]] = defaultdict(set)
    anchor_own_parish_key: Optional[str] = None
    for village_name, rec in cz_parishes.items():
        v_pid = catalogue.resolve(village_name)
        own_parish = (rec.get("parish") or "").strip()
        if own_parish and not _is_anachronistic(own_parish, eff_years):
            own_key = _fold(own_parish)
            if v_pid:
                place_parish_map[v_pid].add(own_key)
            if v_pid == anchor_place_id:
                anchor_own_parish_key = own_key
                if not home_parish_keys:
                    home_parish_keys.add(own_key)
        for b in rec.get("books") or []:
            bp = (b.get("parish") or own_parish or "").strip()
            if not bp or _is_anachronistic(bp, eff_years):
                continue
            pkey = _fold(bp)
            is_own_book = bool(own_parish) and pkey == _fold(own_parish)
            kinds = b.get("kinds") or {}
            # Filter book by kind and year overlap
            if norm_kind and norm_kind not in kinds:
                continue
            if eff_years:
                spans_to_check = [kinds[norm_kind]] if (norm_kind and norm_kind in kinds) else list(kinds.values())
                if spans_to_check and not any(_year_range_overlaps(s[0], s[1], eff_years) for s in spans_to_check):
                    continue
            if pkey not in parishes:
                seat_id = catalogue.resolve(bp)
                seat = places_by_id.get(seat_id) if seat_id else None
                # Only use village_name as affiliated village/coords when bp is the village's OWN parish (not a foreign mention!)
                parishes[pkey] = {
                    "key": pkey,
                    "name": bp,
                    "seat_place_id": seat_id,
                    "lat": seat["lat"] if seat else (places_by_id[v_pid]["lat"] if (is_own_book and v_pid and v_pid in places_by_id) else None),
                    "lon": seat["lon"] if seat else (places_by_id[v_pid]["lon"] if (is_own_book and v_pid and v_pid in places_by_id) else None),
                    "denomination": "evangelical" if "(evang" in bp.lower() else "catholic",
                    "affiliated_villages": [village_name] if is_own_book else [],
                    "affiliated_place_ids": {v_pid} if (is_own_book and v_pid) else set(),
                    "estates": set(estates_by_place.get(seat_id, set())) if seat_id else set(),
                    "volume_ids": set(),
                    "books": [],
                    "source": "parishes.json",
                }
            elif is_own_book and village_name not in parishes[pkey]["affiliated_villages"]:
                parishes[pkey]["affiliated_villages"].append(village_name)
                if v_pid:
                    parishes[pkey]["affiliated_place_ids"].add(v_pid)
            bsig = (b.get("id"), str(b.get("number") or ""))
            if bsig in seen_books_per_parish[pkey]:
                continue
            seen_books_per_parish[pkey].add(bsig)
            avail = (
                "index_book" if (b.get("online") and b.get("index"))
                else ("online_register" if b.get("online") else "offline_only")
            )
            book_vids = _matching_volume_ids(b.get("id"), bp, str(b.get("number") or ""), parishes[pkey]["volume_ids"])
            parishes[pkey]["books"].append({
                "id": b.get("id"),
                "parish": bp,
                "number": str(b.get("number") or ""),
                "kinds": kinds,
                "index": bool(b.get("index")),
                "online": bool(b.get("online")),
                "portal": rec.get("portal") or "",
                "availability": avail,
                "volume_ids": book_vids,
                "note": b.get("note") or "",
            })

    # If places.json had multiple parishes on the anchor (e.g. legacy foreign-parish imports) and parishes.json
    # names a single active primary home parish, demote overlapping same-denomination extras out of Ring 0,
    # keeping distinct denominations (e.g. evangelical alongside Catholic) and non-overlapping split predecessors/successors.
    if len(home_parish_keys) > 1 and anchor_own_parish_key and anchor_own_parish_key in home_parish_keys:
        own_meta = anchor_parish_meta.get(anchor_own_parish_key, {})
        own_denom = (own_meta.get("denomination") or parishes.get(anchor_own_parish_key, {}).get("denomination") or "unspecified").lower()
        own_from = own_meta.get("from_year")
        own_to = own_meta.get("to_year")
        kept_home: Set[str] = {anchor_own_parish_key}
        for hk in home_parish_keys:
            if hk == anchor_own_parish_key:
                continue
            meta = anchor_parish_meta.get(hk, {})
            hk_denom = (meta.get("denomination") or parishes.get(hk, {}).get("denomination") or "unspecified").lower()
            is_predecessor = own_from is not None and meta.get("to_year") is not None and meta["to_year"] <= own_from + 1
            is_successor = own_to is not None and meta.get("from_year") is not None and meta["from_year"] >= own_to - 1
            is_distinct_denom = (
                own_denom != "unspecified" and hk_denom != "unspecified" and hk_denom != own_denom
            ) or (own_denom == "unspecified" and hk_denom not in ("catholic", "unspecified"))
            if is_predecessor or is_successor or is_distinct_denom:
                kept_home.add(hk)
        home_parish_keys = kept_home
        place_parish_map[anchor_place_id] = set(kept_home)

    # Attach known SQLite volumes for parishes that have volume_ids but no parishes.json books
    for entry in parishes.values():
        if not entry["books"] and entry["volume_ids"]:
            for vid in sorted(entry["volume_ids"]):
                v = vol_rows.get(vid)
                if not v:
                    continue
                entry["books"].append({
                    "id": vid,
                    "parish": entry["name"],
                    "number": v["title"] or vid,
                    "kinds": {},
                    "index": "index" in (v["title"] or "").lower() or "rejstrik" in _fold(v["title"] or ""),
                    "online": bool(v.get("url")),
                    "portal": v.get("portal") or "",
                    "availability": "online_register" if v.get("url") else "offline_only",
                    "volume_ids": [vid],
                    "url": v.get("url") or "",
                    "note": "",
                })

    # Run optional external gazetteer providers (degrade gracefully on network/parse failure)
    warnings: List[str] = []
    for prov in providers or ():
        try:
            discovered = prov.enrich_and_discover(
                anchor_lat=anchor_lat,
                anchor_lon=anchor_lon,
                radius_km=eff_radius,
                country=anchor_country,
                existing_parishes=parishes,
            )
        except (OSError, ValueError) as exc:
            warnings.append(f"Provider {getattr(prov, 'name', 'external')} failed: {exc}")
            discovered = []
        for item in discovered or ():
            if item["key"] not in parishes:
                item.setdefault("affiliated_place_ids", set())
                item.setdefault("volume_ids", set())
                parishes[item["key"]] = item

    # Compute family footprint & search-log exhaustion
    footprint = _family_footprint(con, person_id, eff_years, place_parish_map) if person_id else {}
    logs = _load_search_logs(con)
    anchor_estates = set(estates_by_place.get(anchor_place_id, set()))
    for hk in home_parish_keys:
        if hk in parishes:
            anchor_estates.update(parishes[hk]["estates"])

    # Assign rings and score each candidate parish
    rings_map: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    denom_filter = (denomination or "all").lower()

    for pkey, entry in parishes.items():
        if denom_filter != "all" and entry["denomination"] not in (denom_filter, "unspecified"):
            continue
        is_home = pkey in home_parish_keys
        if is_home:
            dist_km = 0.0
        elif anchor_lat is not None and anchor_lon is not None and entry["lat"] is not None and entry["lon"] is not None:
            dist_km = round(_haversine_km(anchor_lat, anchor_lon, entry["lat"], entry["lon"]), 2)
        else:
            dist_km = None

        shared_estates = sorted(anchor_estates & set(entry["estates"]))
        kin_hits = footprint.get(pkey, [])
        has_direct_kin = any(k["is_direct_kin"] for k in kin_hits)
        has_married_child = any(k["is_married_child"] for k in kin_hits)

        # Evaluate log status per book
        active_books: List[Dict[str, Any]] = []
        exhausted_books: List[Dict[str, Any]] = []
        for b in entry["books"]:
            bcopy = dict(b)
            if bcopy.get("availability") == "volunteer_index":
                status, mlogs, ologs = "UNSEARCHED", [], []
            else:
                status, mlogs, ologs = _evaluate_book_log_status(
                    bcopy, logs, person_id=person_id, target_years=eff_years,
                )
            bcopy["status"] = status
            bcopy["matched_logs"] = mlogs
            bcopy["other_person_logs"] = ologs
            bcopy.pop("volume_ids", None)
            if status == "EXHAUSTED":
                exhausted_books.append(bcopy)
                if include_searched:
                    active_books.append(bcopy)
            else:
                active_books.append(bcopy)

        # Ring placement (cap kin promotion at max(eff_radius, 35 km) to avoid 150+ km outliers in Ring 1)
        kin_cap_km = max(eff_radius, 35.0)
        promoted_reason: Optional[str] = None
        if is_home:
            ring = 0
        else:
            if dist_km is not None and dist_km <= r1_km:
                ring = 1
            elif mob["promote_direct_kin"] and has_direct_kin and (dist_km is None or dist_km <= kin_cap_km):
                ring = 1
                promoted_reason = "direct_kin"
            elif mob["promote_same_domain"] and shared_estates and (dist_km is None or dist_km <= eff_radius):
                ring = 1
                promoted_reason = f"same_domain:{shared_estates[0]}"
            elif dist_km is not None and dist_km <= r2_km:
                ring = 2
            elif dist_km is not None and dist_km <= eff_radius and max_ring >= 3:
                ring = 3
            else:
                continue

        # Transparent additive score within the ring
        score = 0.0
        reasons: List[str] = []
        if dist_km is not None:
            score += max(0.0, 20.0 - dist_km)
        if shared_estates:
            score += mob["same_domain_boost"]
            reasons.append(f"same panství: {', '.join(shared_estates)}")
        if kin_hits:
            score += mob["kin_boost"]
            if norm_kind == "D" and has_married_child:
                score += mob["child_residence_death_boost"]
                reasons.append("married child residence (D)")
            else:
                reasons.append(f"kin: {len(kin_hits)}")
        if any(b.get("availability") in ("volunteer_index", "index_book") for b in active_books):
            score += mob["index_boost"]
            reasons.append("has index")
        elif not active_books and exhausted_books:
            score -= 25.0
            reasons.append("all known books exhausted")

        rings_map[ring].append({
            "name": entry["name"],
            "seat_place_id": entry["seat_place_id"],
            "denomination": entry["denomination"],
            "distance_km": dist_km,
            "ring": ring,
            "promoted_reason": promoted_reason,
            "score": round(score, 2),
            "reasons": reasons,
            "shared_estates": shared_estates,
            "affiliated_villages": sorted(entry["affiliated_villages"]),
            "kin": kin_hits,
            "books": active_books,
            "exhausted_books": exhausted_books,
            "source": entry["source"],
        })

    ring_labels = {
        0: "Home parish (0 km)",
        1: f"Near neighborhood (≤{r1_km:g} km) + Kin / Domain",
        2: f"Wider region ({r1_km:g}–{r2_km:g} km)",
        3: f"Extended / mobile range ({r2_km:g}–{eff_radius:g} km)",
    }
    rings_out: List[Dict[str, Any]] = []
    for rnum in sorted(rings_map.keys()):
        plist = sorted(
            rings_map[rnum],
            key=lambda p: (-p["score"], p["distance_km"] if p["distance_km"] is not None else 9999.0, p["name"]),
        )
        rings_out.append({"ring": rnum, "label": ring_labels.get(rnum, f"Ring {rnum}"), "parishes": plist})

    return {
        "anchor": {
            "place_id": anchor_place_id,
            "name": anchor_row["name"],
            "country": anchor_country,
            "lat": anchor_lat,
            "lon": anchor_lon,
            "estates": sorted(anchor_estates),
        },
        "person": {
            "id": person_ctx["id"],
            "full_name": person_ctx["full_name"],
            "occupations": occupations,
        } if person_ctx else None,
        "kind": norm_kind,
        "years": list(eff_years) if eff_years else None,
        "radius_km": eff_radius,
        "profile": mob,
        "warnings": warnings,
        "rings": rings_out,
    }


def format_nearby_parishes(res: Dict[str, Any]) -> str:
    """Render `nearby_parishes()` output as concise, human-readable text grouped by ring."""
    lines: List[str] = []
    anc = res["anchor"]
    coord = f" ({anc['lat']:.3f}, {anc['lon']:.3f})" if anc["lat"] is not None and anc["lon"] is not None else " (no coords)"
    target = f"{res['person']['full_name']} ({res['person']['id']})" if res.get("person") else anc["name"]
    yrs = f"{res['years'][0]}–{res['years'][1]}" if res.get("years") else "any"
    lines.append(f"Target: {target} | kind: {res.get('kind') or 'any'} | years: {yrs} | anchor: {anc['name']}{coord}")
    prof = res["profile"]
    occ_note = f" ({', '.join(prof['matched_occupations'])})" if prof.get("matched_occupations") else ""
    lines.append(f"Profile: {prof['profile']}{occ_note} — {prof['label']} | radius: {res['radius_km']:g} km")
    if anc["estates"]:
        lines.append(f"Domain: {', '.join(anc['estates'])}")
    for w in res.get("warnings") or ():
        lines.append(f"Warning: {w}")
    lines.append("")

    for ring in res["rings"]:
        lines.append(f"=== Ring {ring['ring']} — {ring['label']} ===")
        for idx, p in enumerate(ring["parishes"], 1):
            dist = f"{p['distance_km']:.1f} km" if p["distance_km"] is not None else "? km"
            tags = []
            if p["shared_estates"]:
                tags.append(f"same domain: {', '.join(p['shared_estates'])}")
            if p["promoted_reason"]:
                tags.append(f"promoted: {p['promoted_reason']}")
            if p["kin"]:
                tags.append("kin: " + "; ".join(k["label"] for k in p["kin"][:2]))
            if p["source"] != "workspace":
                tags.append(f"source: {p['source']}")
            tag_str = (" | " + " | ".join(tags)) if tags else ""
            lines.append(f"  {idx}. {p['name']} ({p['denomination']}) — {dist}{tag_str}")
            if ring["ring"] == 0 and p["affiliated_villages"]:
                lines.append(f"     Affiliated villages: {', '.join(p['affiliated_villages'])}")
            if p["books"]:
                for b in p["books"]:
                    spans = ", ".join(f"{k} {v[0]}-{v[1]}" for k, v in (b.get("kinds") or {}).items())
                    extra_bits = [b.get("availability") or ""]
                    if b.get("portal"):
                        extra_bits.append(b["portal"])
                    if b.get("matched_logs"):
                        ml = b["matched_logs"]
                        extra_bits.append(f"logs: {','.join(ml)}" if len(ml) <= 3 else f"logs: {len(ml)} ({','.join(ml[:2])}, ...)")
                    if b.get("other_person_logs"):
                        ol = b["other_person_logs"]
                        extra_bits.append(f"other-person logs: {','.join(ol)}" if len(ol) <= 2 else f"other-person logs: {len(ol)}")
                    info = " | ".join(x for x in extra_bits if x)
                    lines.append(f"     - [{b['status']}] {b['number']} ({spans or b.get('note') or 'register'}) [{info}]")
            elif p["exhausted_books"]:
                ids = ", ".join(str(b.get("number") or b.get("id")) for b in p["exhausted_books"])
                lines.append(f"     - [ALL EXHAUSTED] {ids} (use --include-searched to inspect)")
            else:
                lines.append(f"     - [CATALOG_NOT_FETCHED] fetch parish books for {p['name']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def bootstrap_jurisdictions(
    con: sqlite3.Connection,
    root: str,
    *,
    from_parishes: bool = True,
    from_records: bool = True,
    apply: bool = False,
) -> Dict[str, Any]:
    """Propose (and optionally apply) missing `parish` and `estate` jurisdictions in `data/places.json`."""
    store = CanonicalStore(root)
    places = read_json(store.places_path(), {}) or {}
    catalogue = PlaceCatalogue.from_db(con)
    proposals: List[Dict[str, Any]] = []

    def _has_jur(pid: str, kind: str, name: str) -> bool:
        nf = _fold(name)
        for j in (places.get(pid) or {}).get("jurisdictions") or []:
            if (j.get("kind") or "").lower() == kind.lower() and _fold(j.get("name") or "") == nf:
                return True
        return False

    if from_parishes:
        from ..adapters.cz.parishes import load_normalized_parishes
        cz_parishes = load_normalized_parishes(root)
        for village_name, rec in sorted(cz_parishes.items()):
            pid = catalogue.resolve(village_name)
            if not pid or pid not in places:
                continue
            # Group book year ranges per parish to detect parish splits
            spans_by_parish: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
            for b in rec.get("books") or []:
                bp = (b.get("parish") or "").strip()
                if not bp:
                    continue
                for span in (b.get("kinds") or {}).values():
                    if isinstance(span, (list, tuple)) and len(span) == 2:
                        spans_by_parish[bp].append((int(span[0]), int(span[1])))
            own = (rec.get("parish") or "").strip()
            own_fold = _fold(own) if own else ""
            if own and not any(_fold(k) == own_fold for k in spans_by_parish):
                spans_by_parish[own] = []
            own_spans = [s for k, sl in spans_by_parish.items() if own_fold and _fold(k) == own_fold for s in sl]
            own_min_y = min(s[0] for s in own_spans) if own_spans else None
            for pname, spans in sorted(spans_by_parish.items()):
                if _anachronistic_parish_min_year(pname) is not None:
                    continue
                is_own = bool(own) and _fold(pname) == _fold(own)
                from_y = min(s[0] for s in spans) if spans else None
                to_y = max(s[1] for s in spans) if (spans and not is_own) else None
                # Skip stray foreign-parish mentions that overlap the home parish's period (keep only own parish or pre-split predecessors)
                if not is_own:
                    if own_min_y is None or to_y is None or to_y > own_min_y + 1:
                        continue
                if _has_jur(pid, "parish", pname):
                    continue
                seat_id = catalogue.resolve(pname)
                jur: Dict[str, Any] = {
                    "kind": "parish",
                    "name": pname,
                    "denomination": "evangelical" if "(evang" in pname.lower() else "catholic",
                    "from_year": from_y,
                    "to_year": to_y,
                }
                if seat_id:
                    jur["seat_place_id"] = seat_id
                if rec.get("portal"):
                    jur["portal"] = rec["portal"]
                if rec.get("place_id") is not None:
                    jur["portal_id"] = str(rec["place_id"])
                proposals.append({"place_id": pid, "place_name": places[pid].get("name", pid), "source": "parishes.json", "jurisdiction": jur})

    if from_records:
        # Scan records linked to events with a place_id for estate / Herrschaft mentions
        found: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for r in con.execute(
            """SELECT DISTINCT e.place_id, e.year, rec.id AS record_id, rec.summary, rec.orig_text, rec.translation_text
               FROM events e
               JOIN event_evidence ee ON ee.event_id = e.id
               JOIN records rec ON rec.id = ee.record_id
               WHERE e.place_id IS NOT NULL"""
        ):
            pid = r["place_id"]
            if pid not in places:
                continue
            blob = " ".join(x for x in (r["orig_text"], r["translation_text"], r["summary"]) if x)
            for pat in ESTATE_PATTERNS:
                for m in pat.finditer(blob):
                    cand = m.group(1).strip(" .,;:")
                    words = cand.split()
                    while words and _fold(words[-1]) in ESTATE_STOPWORDS:
                        words.pop()
                    cand = " ".join(words)
                    if len(cand) < 3 or _fold(cand) in ESTATE_STOPWORDS:
                        continue
                    key = (pid, _fold(cand))
                    bucket = found.setdefault(key, {"name": cand, "years": [], "records": set()})
                    if r["year"]:
                        bucket["years"].append(int(r["year"]))
                    bucket["records"].add(r["record_id"])
        for (pid, _), info in sorted(found.items()):
            if _has_jur(pid, "estate", info["name"]):
                continue
            jur = {
                "kind": "estate",
                "name": info["name"],
                "from_year": min(info["years"]) if info["years"] else None,
                "to_year": max(info["years"]) if info["years"] else None,
                "note": f"Extracted from {', '.join(sorted(info['records'])[:3])}",
            }
            proposals.append({"place_id": pid, "place_name": places[pid].get("name", pid), "source": "records", "jurisdiction": jur})

    applied_count = 0
    if apply and proposals:
        for prop in proposals:
            pid = prop["place_id"]
            jurs = places[pid].setdefault("jurisdictions", [])
            if not _has_jur(pid, prop["jurisdiction"]["kind"], prop["jurisdiction"]["name"]):
                jurs.append(prop["jurisdiction"])
                applied_count += 1
        if applied_count:
            write_json_atomic(store.places_path(), places)
            sync_db(root, db_path=default_db_path(root))

    return {
        "dry_run": not apply,
        "proposal_count": len(proposals),
        "applied_count": applied_count,
        "proposals": proposals,
    }
