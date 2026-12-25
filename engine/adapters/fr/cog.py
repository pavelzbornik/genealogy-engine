"""Offline French place index built from official INSEE COG open data.

Data sources (official INSEE Code Officiel Géographique, Licence Ouverte / Etalab 2.0):
  - ``v_commune_*.csv`` (current communes, delegated/associated communes, arrondissements)
  - ``v_commune_depuis_1943.csv`` (historical communes since 1943, enabling resolution
    of historical 5-character INSEE codes in Fichier des décès)
  - ``v_mvt_commune_*.csv`` (commune mergers/renames mapping old codes to current communes)
  - ``communes_gps.json`` (optional WGS-84 centroids from geo.api.gouv.fr)

Clean-room Python stdlib implementation implementing :class:`PlaceIndexProvider`.
"""
from __future__ import annotations

import contextlib
import csv
import datetime
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from ...core.place_index import (
    PlaceCandidate,
    PlaceIndexMeta,
    PlaceIndexProvider,
    fold_place_name,
)

COG_SOURCE_NAME = "INSEE Code Officiel Géographique (COG)"
COG_SOURCE_URL = "https://www.insee.fr/fr/information/2560452"
COG_LICENCE = "Licence Ouverte 2.0 (Etalab)"
COG_ATTRIBUTION = "INSEE COG & geo.api.gouv.fr, Licence Ouverte 2.0"
INDEX_SCHEMA_VERSION = "1"

# Official French département names (metropolitan + overseas)
FR_DEPARTMENTS: Dict[str, str] = {
    "01": "Ain", "02": "Aisne", "03": "Allier", "04": "Alpes-de-Haute-Provence",
    "05": "Hautes-Alpes", "06": "Alpes-Maritimes", "07": "Ardèche", "08": "Ardennes",
    "09": "Ariège", "10": "Aube", "11": "Aude", "12": "Aveyron",
    "13": "Bouches-du-Rhône", "14": "Calvados", "15": "Cantal", "16": "Charente",
    "17": "Charente-Maritime", "18": "Cher", "19": "Corrèze", "2A": "Corse-du-Sud",
    "2B": "Haute-Corse", "20": "Corse", "21": "Côte-d'Or", "22": "Côtes-d'Armor",
    "23": "Creuse", "24": "Dordogne", "25": "Doubs", "26": "Drôme",
    "27": "Eure", "28": "Eure-et-Loir", "29": "Finistère", "30": "Gard",
    "31": "Haute-Garonne", "32": "Gers", "33": "Gironde", "34": "Hérault",
    "35": "Ille-et-Vilaine", "36": "Indre", "37": "Indre-et-Loire", "38": "Isère",
    "39": "Jura", "40": "Landes", "41": "Loir-et-Cher", "42": "Loire",
    "43": "Haute-Loire", "44": "Loire-Atlantique", "45": "Loiret", "46": "Lot",
    "47": "Lot-et-Garonne", "48": "Lozère", "49": "Maine-et-Loire", "50": "Manche",
    "51": "Marne", "52": "Haute-Marne", "53": "Mayenne", "54": "Meurthe-et-Moselle",
    "55": "Meuse", "56": "Morbihan", "57": "Moselle", "58": "Nièvre",
    "59": "Nord", "60": "Oise", "61": "Orne", "62": "Pas-de-Calais",
    "63": "Puy-de-Dôme", "64": "Pyrénées-Atlantiques", "65": "Hautes-Pyrénées",
    "66": "Pyrénées-Orientales", "67": "Bas-Rhin", "68": "Haut-Rhin", "69": "Rhône",
    "70": "Haute-Saône", "71": "Saône-et-Loire", "72": "Sarthe", "73": "Savoie",
    "74": "Haute-Savoie", "75": "Paris", "76": "Seine-Maritime", "77": "Seine-et-Marne",
    "78": "Yvelines", "79": "Deux-Sèvres", "80": "Somme", "81": "Tarn",
    "82": "Tarn-et-Garonne", "83": "Var", "84": "Vaucluse", "85": "Vendée",
    "86": "Vienne", "87": "Haute-Vienne", "88": "Vosges", "89": "Yonne",
    "90": "Territoire de Belfort", "91": "Essonne", "92": "Hauts-de-Seine",
    "93": "Seine-Saint-Denis", "94": "Val-de-Marne", "95": "Val-d'Oise",
    "971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion",
    "976": "Mayotte", "987": "Polynésie française", "988": "Nouvelle-Calédonie",
}

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE places (
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    folded_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    municipality_code TEXT NOT NULL,
    municipality_name TEXT NOT NULL,
    department_code TEXT NOT NULL,
    department_name TEXT NOT NULL,
    region_code TEXT NOT NULL DEFAULT '',
    lat REAL NOT NULL DEFAULT 0.0,
    lon REAL NOT NULL DEFAULT 0.0,
    has_coords INTEGER NOT NULL DEFAULT 0,
    is_current INTEGER NOT NULL DEFAULT 1,
    date_fin TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (code, is_current, name)
);
CREATE INDEX idx_places_code ON places(code);
CREATE INDEX idx_places_folded ON places(folded_name);
CREATE INDEX idx_places_muni ON places(municipality_code);
"""

_MERGER_MODS = frozenset({"31", "32", "33", "34"})


def _dept_from_code(code: str) -> str:
    c = str(code or "").strip().upper()
    if c.startswith(("97", "98")) and len(c) >= 3:
        return c[:3]
    return c[:2]


def _pick_latest(folder: Path, pattern: str) -> Optional[Path]:
    hits = sorted(folder.glob(pattern))
    return hits[-1] if hits else None


def _load_gps_map(folder: Path) -> Dict[str, Tuple[float, float]]:
    gps_path = folder / "communes_gps.json"
    if not gps_path.is_file():
        return {}
    raw = json.loads(gps_path.read_text(encoding="utf-8"))
    out: Dict[str, Tuple[float, float]] = {}
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip().upper()
            centre = item.get("centre") or {}
            coords = centre.get("coordinates") if isinstance(centre, dict) else None
            if code and isinstance(coords, list) and len(coords) >= 2:
                try:
                    lon, lat = float(coords[0]), float(coords[1])
                    out[code] = (round(lat, 6), round(lon, 6))
                except (TypeError, ValueError):
                    pass
    elif isinstance(raw, dict):
        for code, val in raw.items():
            if isinstance(val, dict) and val.get("lat") is not None and val.get("lon") is not None:
                out[str(code).strip().upper()] = (round(float(val["lat"]), 6), round(float(val["lon"]), 6))
    return out


def _read_csv_rows(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _resolve_movement_target(code: str, mvt_map: Dict[str, str]) -> str:
    cur = code
    seen = {cur}
    while cur in mvt_map:
        nxt = mvt_map[cur]
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


class FrCogProvider(PlaceIndexProvider):
    """Offline French place index built from official INSEE COG CSVs + optional GPS centroids."""

    country = "FR"
    provider_name = "insee-cog"
    default_filename = "fr_cog.sqlite"
    licence = COG_LICENCE
    attribution = COG_ATTRIBUTION
    source_name = COG_SOURCE_NAME
    source_url = COG_SOURCE_URL

    def __init__(self) -> None:
        self._active_con: Optional[sqlite3.Connection] = None
        self._active_path: Optional[str] = None

    @contextlib.contextmanager
    def session(self, index_path: Optional[str] = None) -> Iterator["FrCogProvider"]:
        path = os.path.abspath(index_path or self.default_index_path())
        if not os.path.isfile(path):
            yield self
            return
        con = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        prev_con, prev_path = self._active_con, self._active_path
        self._active_con, self._active_path = con, path
        try:
            yield self
        finally:
            self._active_con, self._active_path = prev_con, prev_path
            con.close()

    @contextlib.contextmanager
    def _open_ro(self, index_path: Optional[str] = None) -> Iterator[Optional[sqlite3.Connection]]:
        path = os.path.abspath(index_path or self.default_index_path())
        if self._active_con is not None and self._active_path == path:
            yield self._active_con
            return
        if not os.path.isfile(path):
            yield None
            return
        con = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            yield con
        finally:
            con.close()

    def status(self, index_path: Optional[str] = None) -> Dict[str, Any]:
        path = os.path.abspath(index_path or self.default_index_path())
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return {
                "built": False,
                "country": self.country,
                "provider": self.provider_name,
                "path": path,
                "size_bytes": 0,
            }
        try:
            with self._open_ro(path) as con:
                meta = dict(con.execute("SELECT key, value FROM meta").fetchall()) if con else {}
        except sqlite3.DatabaseError:
            return {
                "built": False,
                "country": self.country,
                "provider": self.provider_name,
                "path": path,
                "size_bytes": os.path.getsize(path),
                "error": "corrupt_index",
            }
        return {
            "built": True,
            "country": self.country,
            "provider": self.provider_name,
            "source_name": meta.get("source_name", self.source_name),
            "source_url": meta.get("source_url", self.source_url),
            "data_date": meta.get("data_date", ""),
            "built_at": meta.get("built_at", ""),
            "licence": meta.get("licence", self.licence),
            "attribution": meta.get("attribution", self.attribution),
            "entry_count": int(meta.get("entry_count", "0") or 0),
            "municipality_count": int(meta.get("municipality_count", "0") or 0),
            "path": path,
            "size_bytes": os.path.getsize(path),
        }

    def build(
        self,
        *,
        index_path: Optional[str] = None,
        source: Optional[str] = None,
        fetcher: Optional[Callable[[str], bytes]] = None,
    ) -> PlaceIndexMeta:
        if not source:
            raise ValueError(
                "FrCogProvider.build requires a local 'source' directory containing INSEE COG CSV files "
                "(v_commune_*.csv, optional v_commune_depuis_1943.csv, v_mvt_commune_*.csv, communes_gps.json)."
            )
        src_dir = Path(source).expanduser().resolve()
        if not src_dir.is_dir():
            raise FileNotFoundError(f"COG source directory not found: {src_dir}")

        commune_csv = _pick_latest(src_dir, "v_commune_2*.csv") or _pick_latest(src_dir, "v_commune_*.csv")
        if not commune_csv:
            raise FileNotFoundError(f"No v_commune_*.csv found in {src_dir}")
        hist_csv = _pick_latest(src_dir, "v_commune_depuis_*.csv")
        mvt_csv = _pick_latest(src_dir, "v_mvt_commune_*.csv")
        gps_map = _load_gps_map(src_dir)

        # Map defunct commune code -> successor commune code strictly for merger MODs (31-34),
        # ordered chronologically so later mergers supersede earlier ones without following splits (20/21).
        mvt_map: Dict[str, str] = {}
        if mvt_csv and mvt_csv.is_file():
            mvt_rows = _read_csv_rows(mvt_csv)
            mvt_rows.sort(key=lambda r: str(r.get("DATE_EFF") or ""))
            for row in mvt_rows:
                mod = str(row.get("MOD") or "").strip()
                if mod not in _MERGER_MODS:
                    continue
                av = str(row.get("COM_AV") or "").strip().upper()
                ap = str(row.get("COM_AP") or "").strip().upper()
                if av and ap and av != ap:
                    mvt_map[av] = ap

        # Current communes: keep COM ahead of COMD/COMA rows sharing the same code
        current_by_code: Dict[str, Dict[str, Any]] = {}
        rows_to_insert: List[Tuple[Any, ...]] = []
        muni_codes = set()
        for row in _read_csv_rows(commune_csv):
            tcom = str(row.get("TYPECOM") or "").strip().upper()
            code = str(row.get("COM") or "").strip().upper()
            name = str(row.get("LIBELLE") or row.get("NCCENR") or "").strip()
            if not code or not name:
                continue
            parent = str(row.get("COMPARENT") or "").strip().upper()
            muni_code = parent if parent else code
            dep = str(row.get("DEP") or "").strip().upper() or _dept_from_code(muni_code)
            reg = str(row.get("REG") or "").strip()
            kind = "municipality" if tcom == "COM" else ("district_part" if tcom == "ARM" else "part")
            if tcom == "COM":
                muni_codes.add(code)
            existing = current_by_code.get(code)
            if existing is not None and existing["kind"] == "municipality" and kind != "municipality":
                continue
            current_by_code[code] = {
                "code": code,
                "name": name,
                "kind": kind,
                "muni_code": muni_code,
                "dep": dep,
                "reg": reg,
            }

        for code, info in current_by_code.items():
            muni_code = info["muni_code"]
            muni_name = (current_by_code.get(muni_code) or {}).get("name") or info["name"]
            dep = info["dep"]
            dep_name = FR_DEPARTMENTS.get(dep, dep)
            coords = gps_map.get(code) or gps_map.get(muni_code)
            lat, lon = coords if coords else (0.0, 0.0)
            has_coords = 1 if coords else 0
            rows_to_insert.append((
                code, info["name"], fold_place_name(info["name"]), info["kind"],
                muni_code, muni_name, dep, dep_name, info["reg"], lat, lon, has_coords, 1, "9999-12-31",
            ))

        # Historical communes since 1943 (adds defunct codes and earlier spellings)
        if hist_csv and hist_csv.is_file():
            for row in _read_csv_rows(hist_csv):
                code = str(row.get("COM") or "").strip().upper()
                name = str(row.get("LIBELLE") or row.get("NCCENR") or "").strip()
                if not code or not name:
                    continue
                cur_info = current_by_code.get(code)
                if cur_info and cur_info["name"] == name:
                    continue
                # Only follow merger movements when the code is no longer a current commune
                if cur_info is not None:
                    target_info = cur_info
                    target_code = code
                else:
                    target_code = _resolve_movement_target(code, mvt_map)
                    target_info = current_by_code.get(target_code)
                muni_code = target_info["muni_code"] if target_info else target_code
                muni_name = (current_by_code.get(muni_code) or {}).get("name") or name
                dep = (target_info["dep"] if target_info else "") or _dept_from_code(muni_code)
                dep_name = FR_DEPARTMENTS.get(dep, dep)
                reg = target_info["reg"] if target_info else ""
                coords = gps_map.get(code) or gps_map.get(muni_code)
                lat, lon = coords if coords else (0.0, 0.0)
                has_coords = 1 if coords else 0
                date_fin = str(row.get("DATE_FIN") or "").strip()
                rows_to_insert.append((
                    code, name, fold_place_name(name), "part" if muni_code != code else "municipality",
                    muni_code, muni_name, dep, dep_name, reg, lat, lon, has_coords, 0, date_fin,
                ))

        out_path = os.path.abspath(index_path or self.default_index_path())
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        built_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data_date = commune_csv.stem.rsplit("_", 1)[-1]

        fd, tmp_name = tempfile.mkstemp(prefix=".fr_cog_", suffix=".sqlite", dir=os.path.dirname(out_path))
        os.close(fd)
        try:
            con = sqlite3.connect(tmp_name)
            try:
                con.executescript(_SCHEMA)
                con.executemany(
                    "INSERT OR IGNORE INTO places VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    rows_to_insert,
                )
                entry_count = con.execute("SELECT COUNT(*) FROM places").fetchone()[0]
                meta_rows = [
                    ("schema_version", INDEX_SCHEMA_VERSION),
                    ("country", self.country),
                    ("provider", self.provider_name),
                    ("source_name", self.source_name),
                    ("source_url", self.source_url),
                    ("data_date", data_date),
                    ("built_at", built_at),
                    ("licence", self.licence),
                    ("attribution", self.attribution),
                    ("entry_count", str(entry_count)),
                    ("municipality_count", str(len(muni_codes))),
                ]
                con.executemany("INSERT INTO meta VALUES (?,?)", meta_rows)
                con.commit()
            finally:
                con.close()
            os.replace(tmp_name, out_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

        return PlaceIndexMeta(
            country=self.country,
            provider=self.provider_name,
            source_name=self.source_name,
            source_url=self.source_url,
            data_date=data_date,
            built_at=built_at,
            licence=self.licence,
            attribution=self.attribution,
            entry_count=entry_count,
            municipality_count=len(muni_codes),
            path=out_path,
            size_bytes=os.path.getsize(out_path),
        )

    def _row_to_candidate(self, row: sqlite3.Row) -> PlaceCandidate:
        return PlaceCandidate(
            country="FR",
            code=str(row["code"]),
            name=str(row["name"]),
            kind=str(row["kind"]),
            municipality_code=str(row["municipality_code"]),
            municipality_name=str(row["municipality_name"]),
            part_code=str(row["code"]) if row["code"] != row["municipality_code"] else None,
            district=str(row["department_name"] or row["department_code"]),
            region=str(row["region_code"] or "") or None,
            lat=float(row["lat"]),
            lon=float(row["lon"]),
            source=self.provider_name,
        )

    def lookup_by_name(self, name: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        folded = fold_place_name(name)
        if not folded:
            return []
        with self._open_ro(index_path) as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM places WHERE folded_name = ? ORDER BY is_current DESC, has_coords DESC, code",
                (folded,),
            ).fetchall()
            # Deduplicate by (code, municipality_code), preferring current entry
            seen = set()
            out: List[PlaceCandidate] = []
            for r in rows:
                key = (r["code"], r["municipality_code"])
                if key in seen:
                    continue
                seen.add(key)
                out.append(self._row_to_candidate(r))
            return out

    def lookup_by_code(self, code: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        c = str(code or "").strip().upper()
        if not c:
            return []
        with self._open_ro(index_path) as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM places WHERE code = ? ORDER BY is_current DESC, date_fin DESC, has_coords DESC, name",
                (c,),
            ).fetchall()
            if not rows:
                return []
            # Return the most recent canonical name for this code first
            return [self._row_to_candidate(rows[0])]

    def known_districts(self, *, index_path: Optional[str] = None) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for code, name in FR_DEPARTMENTS.items():
            out[fold_place_name(name)] = name
            out[code.lower()] = name
        return out
