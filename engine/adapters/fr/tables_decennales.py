"""French Tables decennales (10-year civil registry indexes) & 5-year census helpers."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from ...core.calendars import fold_ascii, parse_date

# Official French Tables decennales periods (first period An I-X = 1792/1793-1802, then 10-year intervals)
TD_PERIODS: List[Tuple[int, int, str]] = [
    (1792, 1802, "1792-1802 (An I-X)"),
    (1802, 1812, "1802-1812"),
    (1813, 1822, "1813-1822"),
    (1823, 1832, "1823-1832"),
    (1833, 1842, "1833-1842"),
    (1843, 1852, "1843-1852"),
    (1853, 1862, "1853-1862"),
    (1863, 1872, "1863-1872"),
    (1873, 1882, "1873-1882"),
    (1883, 1892, "1883-1892"),
    (1893, 1902, "1893-1902"),
    (1903, 1912, "1903-1912"),
    (1913, 1922, "1913-1922"),
    (1923, 1932, "1923-1932"),
    (1933, 1942, "1933-1942"),
    (1943, 1952, "1943-1952"),
]

# French national five-year nominative census years (recensements de la population)
# Note: 1871 shifted to 1872 (Franco-Prussian War); 1916 & 1941 skipped (WWI/WWII).
FR_CENSUS_YEARS: List[int] = [
    1836, 1841, 1846, 1851, 1856, 1861, 1866,
    1872, 1876, 1881, 1886, 1891, 1896, 1901,
    1906, 1911, 1921, 1926, 1931, 1936, 1946,
]

_PARTICLE_RE = re.compile(r"^(?:de\s+la\s+|de\s+l(?:\s+|['’])|des\s+|du\s+|de\s+|d(?:\s+|['’])|le\s+|la\s+|l(?:\s+|['’]))+", re.I)


def normalize_fr_surname(surname: str) -> str:
    """Fold diacritics, punctuation, and leading French nobiliary/article particles for TD lookup."""
    folded = fold_ascii(surname).strip()
    folded = re.sub(r"[-'’]+", " ", folded)
    folded = re.sub(r"\s+", " ", folded).strip()
    stripped = _PARTICLE_RE.sub("", folded).strip()
    return stripped or folded


def tables_decennales_windows(year_min: int, year_max: Optional[int] = None) -> List[Dict[str, Any]]:
    """Return all official French Tables decennales periods overlapping [year_min, year_max]."""
    y_hi = year_max if year_max is not None else year_min
    if y_hi < year_min:
        year_min, y_hi = y_hi, year_min
    out: List[Dict[str, Any]] = []
    for start, end, label in TD_PERIODS:
        if end >= year_min and start <= y_hi:
            out.append({"start": start, "end": end, "label": label})
    return out


def census_years(year_min: int, year_max: int) -> List[int]:
    """Return French nominative census years falling within [year_min, year_max]."""
    if year_max < year_min:
        year_min, year_max = year_max, year_min
    return [y for y in FR_CENSUS_YEARS if year_min <= y <= year_max]


def match_td_entries(
    entries: List[Dict[str, Any]],
    *,
    surname: str,
    given_name: Optional[str] = None,
    year_min: Optional[int] = None,
    year_max: Optional[int] = None,
    kind: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Match parsed Tables decennales rows by surname, optional given name, year window, and event kind.

    Automatically parses French Gregorian and Republican dates via engine.core.calendars.parse_date().
    """
    target_sur = normalize_fr_surname(surname)
    target_giv = fold_ascii(given_name or "").strip()
    kind_norm = fold_ascii(kind or "").strip()

    matched: List[Dict[str, Any]] = []
    for row in entries:
        row_sur = normalize_fr_surname(str(row.get("surname") or ""))
        if not row_sur:
            continue
        if row_sur != target_sur and target_sur not in row_sur and row_sur not in target_sur:
            continue

        row_kind = fold_ascii(str(row.get("kind") or "")).strip()
        if kind_norm and row_kind and row_kind != kind_norm:
            continue

        row_giv = fold_ascii(str(row.get("given_name") or "")).strip()
        if target_giv and row_giv:
            toks = [t for t in re.split(r"[\s-]+", target_giv) if t]
            if not any(t in row_giv for t in toks):
                continue

        parsed_date = parse_date(str(row.get("date") or row.get("year") or ""))
        yr = parsed_date.get("year")
        if yr is not None:
            if year_min is not None and yr < year_min:
                continue
            if year_max is not None and yr > year_max:
                continue

        enriched = dict(row)
        enriched["parsed_date"] = parsed_date
        matched.append(enriched)

    matched.sort(key=lambda r: (r["parsed_date"].get("iso") or "9999", str(r.get("surname") or "")))
    return matched
