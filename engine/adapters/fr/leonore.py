"""Clean-room offline reader for the French Base Léonore (Légion d'honneur) CSV export.

Source: Archives nationales / Base Léonore open data export (``base_leonore.csv``,
Licence Ouverte / Etalab 2.0). Columns:
``id_legionnaire,nom,autre_nom,prenoms,sexe,date_naissance,lieu_naissance,id_wikidata,cote,dossier,url_leonore``.
"""
from __future__ import annotations

import csv
import datetime
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


def normalize_surname(name: str) -> str:
    """Fold accents, case, punctuation, and spaces for surname lookup."""
    folded = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().upper()
    return "".join(ch for ch in folded if ch.isalnum())


def _clean_date(raw: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    s = str(raw or "").strip()
    if not s:
        return None, None
    m = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$", s)
    if m:
        y = int(m.group(1))
        if 1600 <= y <= 2100:
            mo = int(m.group(2)) if m.group(2) else 0
            dy = int(m.group(3)) if m.group(3) else 0
            if 1 <= mo <= 12 and 1 <= dy <= 31:
                try:
                    datetime.date(y, mo, dy)
                    return f"{y:04d}-{mo:02d}-{dy:02d}", y
                except ValueError:
                    return f"{y:04d}-{mo:02d}", y
            if 1 <= mo <= 12:
                return f"{y:04d}-{mo:02d}", y
            return f"{y:04d}", y
    m2 = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
    if m2:
        d, mo, y = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if 1600 <= y <= 2100 and 1 <= mo <= 12:
            if 1 <= d <= 31:
                try:
                    datetime.date(y, mo, d)
                    return f"{y:04d}-{mo:02d}-{d:02d}", y
                except ValueError:
                    return f"{y:04d}-{mo:02d}", y
            return f"{y:04d}-{mo:02d}", y
    return None, None


def _map_sex(raw: Optional[str]) -> str:
    s = str(raw or "").strip().lower()
    if s in ("homme", "m", "masculin", "1"):
        return "M"
    if s in ("femme", "f", "feminin", "féminin", "2"):
        return "F"
    return "U"


def _detect_delimiter(sample_line: str) -> str:
    return ";" if sample_line.count(";") > sample_line.count(",") else ","


def search_csv(
    csv_path: Path | str,
    surnames: Iterable[str],
    *,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Search ``base_leonore.csv`` for any surname in ``surnames`` (matching ``nom`` or ``autre_nom``)."""
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"Base Léonore CSV not found: {path}")

    wanted: Set[str] = {normalize_surname(s) for s in surnames if normalize_surname(s)}
    if not wanted:
        return []

    hits: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        first_line = fh.readline()
        if not first_line:
            return []
        delim = _detect_delimiter(first_line)
        fh.seek(0)
        reader = csv.DictReader(fh, delimiter=delim)
        for row in reader:
            nom = str(row.get("nom") or "").strip()
            autre = str(row.get("autre_nom") or "").strip()
            k_nom = normalize_surname(nom)
            k_autre = normalize_surname(autre)
            if k_nom not in wanted and k_autre not in wanted:
                continue
            lid = str(row.get("id_legionnaire") or "").strip()
            birth_iso, birth_year = _clean_date(row.get("date_naissance"))
            url = str(row.get("url_leonore") or "").strip()
            if not url and lid:
                url = f"https://www.leonore.archives-nationales.culture.gouv.fr/ui/notice/{lid}"
            hits.append({
                "id_legionnaire": lid,
                "surname": nom,
                "alt_surname": autre,
                "given_name": str(row.get("prenoms") or "").strip(),
                "sex": _map_sex(row.get("sexe")),
                "birth_date": birth_iso,
                "birth_year": birth_year,
                "birth_place": str(row.get("lieu_naissance") or "").strip(),
                "cote": str(row.get("cote") or "").strip(),
                "dossier": str(row.get("dossier") or "").strip(),
                "url": url,
            })
            if limit is not None and len(hits) >= limit:
                break
    return hits
