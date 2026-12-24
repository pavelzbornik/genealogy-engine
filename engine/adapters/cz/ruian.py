"""Offline Czech place index built from official ČÚZK RÚIAN open data.

Data source:
  ČÚZK RÚIAN basic statewide dataset (``RUIAN-S-ZA-U``, ``YYYYMMDD_ST_UZSZ.xml.zip``,
  ~4.7 MB), published monthly via the official ČÚZK Atom download service:
  ``https://atom.cuzk.gov.cz/RUIAN-S-ZA-U/datasetFeeds/CZ-00025712-CUZK_RUIAN-S-ZA-U_1.xml``.

Licence and attribution (verified at ČÚZK Geoportal / Atom feed):
  Creative Commons Attribution 4.0 International (CC BY 4.0); Atom ``<rights>`` also
  states "žádné podmínky neplatí". Required attribution: ČÚZK — RÚIAN, CC BY 4.0.
  Clean-room Python stdlib implementation (no third-party packages, no MPL-2.0 code).
"""
from __future__ import annotations

import contextlib
import datetime
import io
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from ..common import brake
from ...core.place_index import (
    PlaceCandidate,
    PlaceIndexMeta,
    PlaceIndexProvider,
    fold_place_name,
)

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
RUIAN_DATASET_FEED_URL = (
    "https://atom.cuzk.gov.cz/RUIAN-S-ZA-U/datasetFeeds/"
    "CZ-00025712-CUZK_RUIAN-S-ZA-U_1.xml"
)
RUIAN_SERVICE_FEED_URL = "https://atom.cuzk.gov.cz/RUIAN-S-ZA-U/RUIAN-S-ZA-U.xml"
RUIAN_SOURCE_NAME = "ČÚZK RÚIAN (RUIAN-S-ZA-U)"
RUIAN_LICENCE = "CC BY 4.0"
RUIAN_ATTRIBUTION = "ČÚZK RÚIAN, CC BY 4.0 (https://geoportal.cuzk.gov.cz)"
INDEX_SCHEMA_VERSION = "1"
PRAGUE_OBEC_CODE = "554782"
PRAGUE_VUSC_CODE = "19"

_ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}


def sjtsk_to_wgs84(x_epsg5514: float, y_epsg5514: float) -> Tuple[float, float]:
    """Convert S-JTSK / Křovák East North (EPSG:5514) meters to WGS-84 (lat, lon) degrees.

    Uses the standard ČÚZK Bessel 1841 inverse Křovák projection and 7-parameter
    Bursa-Wolf Helmert transformation (sub-meter accuracy across Czechia).
    """
    y = -float(x_epsg5514)  # Křovák Westing (positive west)
    x = -float(y_epsg5514)  # Křovák Southing (positive south)

    # Bessel 1841 ellipsoid and Křovák projection constants
    a = 6377397.15508
    e = 0.081696831215303
    n = 0.97992470462083
    const_u_ro = 12310230.12797036
    sin_uq = 0.863499969506341
    cos_uq = 0.504348889819882
    sin_vq = 0.420215144586493
    cos_vq = 0.907424504992097
    alfa = 1.000597498371542
    k = 1.003419163966575

    ro = math.hypot(x, y)
    epsilon = 2.0 * math.atan2(y, ro + x)
    d = epsilon / n
    s = 2.0 * math.atan(math.exp(1.0 / n * math.log(const_u_ro / ro))) - math.pi / 2.0
    sin_s = math.sin(s)
    cos_s = math.cos(s)
    sin_u = sin_uq * sin_s - cos_uq * cos_s * math.cos(d)
    cos_u = math.sqrt(max(0.0, 1.0 - sin_u * sin_u))
    sin_dv = math.sin(d) * cos_s / cos_u
    cos_dv = math.sqrt(max(0.0, 1.0 - sin_dv * sin_dv))
    sin_v = sin_vq * cos_dv - cos_vq * sin_dv
    cos_v = cos_vq * cos_dv + sin_vq * sin_dv
    ljtsk = 2.0 * math.atan(sin_v / (1.0 + cos_v)) / alfa
    t = math.exp(2.0 / alfa * math.log((1.0 + sin_u) / cos_u / k))
    sin_b = (t - 1.0) / (t + 1.0)
    for _ in range(10):
        pom = t * math.exp(e * math.log((1.0 + e * sin_b) / (1.0 - e * sin_b)))
        new_sin_b = (pom - 1.0) / (pom + 1.0)
        if abs(new_sin_b - sin_b) < 1e-15:
            sin_b = new_sin_b
            break
        sin_b = new_sin_b
    bjtsk = math.atan(sin_b / math.sqrt(1.0 - sin_b * sin_b))

    # Bessel 1841 geodetic -> geocentric Cartesian (nominal height 200 m)
    h = 200.0
    e2_b = 1.0 - (6356078.9628181886 / a) ** 2
    rho = a / math.sqrt(1.0 - e2_b * math.sin(bjtsk) ** 2)
    xb = (rho + h) * math.cos(bjtsk) * math.cos(ljtsk)
    yb = (rho + h) * math.cos(bjtsk) * math.sin(ljtsk)
    zb = ((1.0 - e2_b) * rho + h) * math.sin(bjtsk)

    # 7-parameter Helmert shift to WGS-84 / ETRS89
    dx, dy, dz = 570.69, 85.69, 462.84
    wx = 4.99821 / 3600.0 * math.pi / 180.0
    wy = 1.58676 / 3600.0 * math.pi / 180.0
    wz = 5.2611 / 3600.0 * math.pi / 180.0
    m = -3.543e-6
    xw = dx + (1.0 + m) * (xb + wz * yb - wy * zb)
    yw = dy + (1.0 + m) * (-wz * xb + yb + wx * zb)
    zw = dz + (1.0 + m) * (wy * xb - wx * yb + zb)

    # Geocentric Cartesian -> WGS-84 geodetic
    a_w = 6378137.0
    f_w = 1.0 / 298.257223563
    e2_w = 2.0 * f_w - f_w * f_w
    p = math.hypot(xw, yw)
    lon = math.atan2(yw, xw)
    lat = math.atan2(zw, p * (1.0 - e2_w))
    for _ in range(10):
        nu = a_w / math.sqrt(1.0 - e2_w * math.sin(lat) ** 2)
        new_lat = math.atan2(zw + e2_w * nu * math.sin(lat), p)
        if abs(new_lat - lat) < 1e-14:
            lat = new_lat
            break
        lat = new_lat

    return round(math.degrees(lat), 6), round(math.degrees(lon), 6)


def _fetch_bytes(url: str, timeout: int = 120) -> bytes:
    """Download bytes from ČÚZK over HTTP, respecting brake.wait_turn."""
    brake.wait_turn(url)
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def discover_latest_ruian_zip_url(fetcher: Callable[[str], bytes] = _fetch_bytes) -> Tuple[str, Optional[str]]:
    """Discover the latest official ``ST_UZSZ.xml.zip`` URL from ČÚZK's Atom feed."""
    feed_bytes = fetcher(RUIAN_DATASET_FEED_URL)
    root = ET.fromstring(feed_bytes.decode("utf-8-sig"))
    updated = root.findtext("a:updated", default="", namespaces=_ATOM_NS).strip()[:10] or None
    for entry in root.findall("a:entry", _ATOM_NS):
        for link in entry.findall("a:link", _ATOM_NS):
            href = (link.attrib.get("href") or "").strip()
            if href.endswith(".zip"):
                return href, updated
    raise RuntimeError(f"No .zip download link found in ČÚZK Atom feed {RUIAN_DATASET_FEED_URL}")


def _parse_vfr_stream(xml_stream: Any) -> Tuple[Optional[str], List[Tuple[Any, ...]], int]:
    """Stream-parse a ČÚZK VFR ``ST_UZSZ`` XML file into normalized SQLite rows.

    Returns ``(data_date, rows, municipality_count)``.
    """
    vusc: Dict[str, Tuple[str, str]] = {}
    okresy: Dict[str, Tuple[str, str, Optional[str]]] = {}
    obce: Dict[str, Tuple[str, str, Optional[str], Optional[str], Optional[float], Optional[float]]] = {}
    casti: List[Tuple[str, str, Optional[str], Optional[str], Optional[float], Optional[float]]] = []
    momc: List[Tuple[str, str, Optional[str], Optional[str], Optional[float], Optional[float]]] = []
    ku: Dict[str, Optional[str]] = {}
    zsj: List[Tuple[str, str, Optional[str], Optional[float], Optional[float]]] = []
    data_date: Optional[str] = None

    depth = 0
    section: Optional[str] = None
    wanted_sections = {"PlatnostDatK", "Vusc", "Okresy", "Obce", "CastiObci", "Momc", "KatastralniUzemi", "Zsj"}
    section_parent_tag = {
        "Okresy": "Vusc",
        "Obce": "Okres",
        "CastiObci": "Obec",
        "Momc": "Obec",
        "KatastralniUzemi": "Obec",
        "Zsj": "KatastralniUzemi",
    }

    for ev, el in ET.iterparse(xml_stream, events=("start", "end")):
        tag = el.tag.split("}")[-1]
        if ev == "start":
            depth += 1
            if depth == 3:
                section = tag
            continue

        # ev == "end"
        if depth == 4 and section in wanted_sections:
            if section == "PlatnostDatK" and tag == "ISUI" and el.text:
                data_date = el.text.strip()[:10]
            elif section != "PlatnostDatK":
                expected_parent = section_parent_tag.get(section)
                kod = nazev = parent = pad2 = pos = None
                for child in el:
                    ctag = child.tag.split("}")[-1]
                    if ctag == "Kod" and child.text:
                        kod = child.text.strip()
                    elif ctag == "Nazev" and child.text:
                        nazev = child.text.strip()
                    elif expected_parent and ctag == expected_parent:
                        for gchild in child:
                            if gchild.tag.split("}")[-1] == "Kod" and gchild.text:
                                parent = gchild.text.strip()
                                break
                    elif ctag == "MluvnickeCharakteristiky":
                        for gchild in child:
                            if gchild.tag.split("}")[-1] == "Pad2" and gchild.text:
                                pad2 = gchild.text.strip()
                                break
                    elif ctag == "Geometrie":
                        for gchild in child.iter():
                            if gchild.tag.split("}")[-1] == "pos" and gchild.text:
                                pos = gchild.text.strip()
                                break
                lat = lon = None
                if pos:
                    parts = pos.split()
                    if len(parts) >= 2:
                        try:
                            lat, lon = sjtsk_to_wgs84(float(parts[0]), float(parts[1]))
                        except (ValueError, ZeroDivisionError):
                            lat = lon = None

                if kod and nazev:
                    if section == "Vusc":
                        vusc[kod] = (kod, nazev)
                    elif section == "Okresy":
                        okresy[kod] = (kod, nazev, parent)
                    elif section == "Obce":
                        obce[kod] = (kod, nazev, parent, pad2, lat, lon)
                    elif section == "CastiObci":
                        casti.append((kod, nazev, parent, pad2, lat, lon))
                    elif section == "Momc":
                        momc.append((kod, nazev, parent, pad2, lat, lon))
                    elif section == "KatastralniUzemi":
                        ku[kod] = parent
                    elif section == "Zsj":
                        zsj.append((kod, nazev, parent, lat, lon))
            el.clear()
        elif depth == 3:
            el.clear()
        depth -= 1

    rows: List[Tuple[Any, ...]] = []
    seen: Set[Tuple[str, str]] = set()

    def _add(
        name: str,
        kind: str,
        mcode: str,
        mname: str,
        pcode: Optional[str],
        okres_kod: Optional[str],
        pad2: Optional[str],
        lat: Optional[float],
        lon: Optional[float],
    ) -> None:
        if lat is None or lon is None:
            return
        fn = fold_place_name(name)
        if not fn or (fn, mcode) in seen:
            return
        seen.add((fn, mcode))
        ok_rec = okresy.get(okres_kod) if okres_kod else None
        if ok_rec:
            district = ok_rec[1]
            v_kod = ok_rec[2]
        elif mcode == PRAGUE_OBEC_CODE:
            district = "Hlavní město Praha"
            v_kod = PRAGUE_VUSC_CODE
        else:
            district = None
            v_kod = None
        region = vusc[v_kod][1] if v_kod and v_kod in vusc else None
        gen_folded = fold_place_name(pad2) if pad2 else None
        rows.append((fn, gen_folded, name, kind, mcode, mname, pcode, district, region, lat, lon))

    # Insert in strict admin rank order so higher ranks win deduplication per (folded_name, municipality_code)
    for kod, nazev, ok_kod, pad2, lat, lon in obce.values():
        _add(nazev, "municipality", kod, nazev, None, ok_kod, pad2, lat, lon)
    for kod, nazev, ob_kod, pad2, lat, lon in casti:
        ob = obce.get(ob_kod or "")
        if ob:
            _add(nazev, "part", ob[0], ob[1], kod, ob[2], pad2, lat, lon)
    for kod, nazev, ob_kod, pad2, lat, lon in momc:
        ob = obce.get(ob_kod or "")
        if ob:
            _add(nazev, "district_part", ob[0], ob[1], kod, ob[2], pad2, lat, lon)
    for kod, nazev, ku_kod, lat, lon in zsj:
        ob_kod = ku.get(ku_kod or "")
        ob = obce.get(ob_kod or "")
        if ob:
            _add(nazev, "settlement", ob[0], ob[1], kod, ob[2], None, lat, lon)

    return data_date, rows, len(obce)


def _write_sqlite_index(
    dest_path: str,
    rows: List[Tuple[Any, ...]],
    meta_dict: Dict[str, str],
) -> int:
    """Atomically write the RÚIAN SQLite index to ``dest_path`` and return its file size."""
    parent = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent, prefix=".tmp_ruian_", suffix=".sqlite")
    os.close(fd)
    try:
        con = sqlite3.connect(tmp_path)
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute(
                """CREATE TABLE meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )"""
            )
            con.execute(
                """CREATE TABLE places (
                    id INTEGER PRIMARY KEY,
                    folded_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    municipality_code TEXT NOT NULL,
                    municipality_name TEXT NOT NULL,
                    part_code TEXT,
                    district TEXT,
                    region TEXT,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL
                )"""
            )
            con.execute(
                """CREATE TABLE place_genitives (
                    genitive_folded TEXT NOT NULL,
                    place_id INTEGER NOT NULL
                )"""
            )
            con.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                sorted(meta_dict.items()),
            )
            gen_rows: List[Tuple[str, int]] = []
            for idx_num, row in enumerate(rows, start=1):
                fn, raw_gen = row[0], row[1]
                con.execute(
                    """INSERT INTO places (
                        id, folded_name, name, kind, municipality_code,
                        municipality_name, part_code, district, region, lat, lon
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (idx_num, fn) + row[2:],
                )
                if raw_gen:
                    for piece in str(raw_gen).replace(",", ";").split(";"):
                        fg = fold_place_name(piece)
                        if fg:
                            gen_rows.append((fg, idx_num))
            if gen_rows:
                con.executemany(
                    "INSERT INTO place_genitives (genitive_folded, place_id) VALUES (?, ?)",
                    gen_rows,
                )
            con.execute("CREATE INDEX idx_places_folded ON places(folded_name)")
            con.execute("CREATE INDEX idx_place_genitives_fg ON place_genitives(genitive_folded)")
            con.execute("CREATE INDEX idx_places_mcode ON places(municipality_code)")
            con.execute("CREATE INDEX idx_places_pcode ON places(part_code)")
            con.commit()
        finally:
            con.close()
        os.replace(tmp_path, dest_path)
        return os.path.getsize(dest_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _ro_uri(path: str) -> str:
    """Encode an OS path safely as a read-only SQLite URI (handles Windows paths and '#', '%', '?')."""
    return Path(path).resolve().as_uri() + "?mode=ro"


class CzRuianProvider(PlaceIndexProvider):
    """Offline Czech place index backed by official ČÚZK RÚIAN data."""

    country = "CZ"
    provider_name = "cz-ruian"
    default_filename = "cz-ruian.sqlite"
    licence = RUIAN_LICENCE
    attribution = RUIAN_ATTRIBUTION
    source_name = RUIAN_SOURCE_NAME
    source_url = RUIAN_DATASET_FEED_URL

    def __init__(self) -> None:
        self._conns: Dict[str, sqlite3.Connection] = {}

    @contextlib.contextmanager
    def session(self, index_path: Optional[str] = None) -> Iterator["CzRuianProvider"]:
        path = os.path.abspath(index_path or self.default_index_path())
        opened_here = False
        if path not in self._conns and os.path.isfile(path) and os.path.getsize(path) > 0:
            con = sqlite3.connect(_ro_uri(path), uri=True)
            con.row_factory = sqlite3.Row
            self._conns[path] = con
            opened_here = True
        try:
            yield self
        finally:
            if opened_here:
                con = self._conns.pop(path, None)
                if con is not None:
                    con.close()

    @contextlib.contextmanager
    def _connection(self, index_path: Optional[str]) -> Iterator[Optional[sqlite3.Connection]]:
        path = os.path.abspath(index_path or self.default_index_path())
        cached = self._conns.get(path)
        if cached is not None:
            yield cached
            return
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            yield None
            return
        con = sqlite3.connect(_ro_uri(path), uri=True)
        con.row_factory = sqlite3.Row
        try:
            yield con
        finally:
            con.close()

    def _unbuilt_status(self, path: str) -> Dict[str, Any]:
        return {
            "country": self.country,
            "provider": self.provider_name,
            "built": False,
            "path": path,
            "size_bytes": os.path.getsize(path) if os.path.isfile(path) else 0,
            "licence": self.licence,
            "attribution": self.attribution,
            "source_name": self.source_name,
            "source_url": self.source_url,
        }

    def status(self, index_path: Optional[str] = None) -> Dict[str, Any]:
        path = os.path.abspath(index_path or self.default_index_path())
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return self._unbuilt_status(path)
        meta: Dict[str, str] = {}
        try:
            with self._connection(path) as con:
                if con is None:
                    return self._unbuilt_status(path)
                for row in con.execute("SELECT key, value FROM meta").fetchall():
                    meta[str(row["key"])] = str(row["value"])
        except sqlite3.DatabaseError:
            return self._unbuilt_status(path)
        return {
            "country": self.country,
            "provider": meta.get("provider", self.provider_name),
            "built": True,
            "path": path,
            "size_bytes": os.path.getsize(path),
            "source_name": meta.get("source_name", self.source_name),
            "source_url": meta.get("source_url", self.source_url),
            "data_date": meta.get("data_date", ""),
            "built_at": meta.get("built_at", ""),
            "licence": meta.get("licence", self.licence),
            "attribution": meta.get("attribution", self.attribution),
            "entry_count": int(meta.get("entry_count", "0") or 0),
            "municipality_count": int(meta.get("municipality_count", "0") or 0),
            "schema_version": meta.get("schema_version", INDEX_SCHEMA_VERSION),
        }

    def build(
        self,
        *,
        index_path: Optional[str] = None,
        source: Optional[str] = None,
        fetcher: Optional[Callable[[str], bytes]] = None,
    ) -> PlaceIndexMeta:
        dest = os.path.abspath(index_path or self.default_index_path())
        fetch_fn = fetcher or _fetch_bytes
        feed_date: Optional[str] = None

        if source and not source.startswith(("http://", "https://")):
            if not os.path.isfile(source):
                raise FileNotFoundError(f"Source file not found: {source}")
            src_url = os.path.abspath(source)
            if zipfile.is_zipfile(source):
                with zipfile.ZipFile(source) as zf:
                    xml_names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
                    if not xml_names:
                        raise ValueError(f"No .xml file inside {source}")
                    with zf.open(xml_names[0]) as fh:
                        data_date, rows, muni_count = _parse_vfr_stream(fh)
            else:
                with open(source, "rb") as fh:
                    data_date, rows, muni_count = _parse_vfr_stream(fh)
        else:
            if source:
                src_url = source
            else:
                src_url, feed_date = discover_latest_ruian_zip_url(fetcher=fetch_fn)
            raw = fetch_fn(src_url)
            buf = io.BytesIO(raw)
            if zipfile.is_zipfile(buf):
                buf.seek(0)
                with zipfile.ZipFile(buf) as zf:
                    xml_names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
                    if not xml_names:
                        raise ValueError(f"No .xml file inside downloaded archive {src_url}")
                    with zf.open(xml_names[0]) as fh:
                        data_date, rows, muni_count = _parse_vfr_stream(fh)
            else:
                buf.seek(0)
                data_date, rows, muni_count = _parse_vfr_stream(buf)

        if not rows:
            raise ValueError(f"No place entries parsed from {src_url}; refusing to write an empty index")

        resolved_date = data_date or feed_date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        built_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta_dict = {
            "country": self.country,
            "provider": self.provider_name,
            "source_name": self.source_name,
            "source_url": src_url,
            "data_date": resolved_date,
            "built_at": built_at,
            "licence": self.licence,
            "attribution": self.attribution,
            "entry_count": str(len(rows)),
            "municipality_count": str(muni_count),
            "schema_version": INDEX_SCHEMA_VERSION,
        }
        size_bytes = _write_sqlite_index(dest, rows, meta_dict)
        return PlaceIndexMeta(
            country=self.country,
            provider=self.provider_name,
            source_name=self.source_name,
            source_url=src_url,
            data_date=resolved_date,
            built_at=built_at,
            licence=self.licence,
            attribution=self.attribution,
            entry_count=len(rows),
            municipality_count=muni_count,
            path=dest,
            size_bytes=size_bytes,
        )

    def _row_to_candidate(self, row: sqlite3.Row) -> PlaceCandidate:
        return PlaceCandidate(
            country=self.country,
            code=str(row["municipality_code"]),
            name=str(row["name"]),
            kind=str(row["kind"]),
            municipality_code=str(row["municipality_code"]),
            municipality_name=str(row["municipality_name"]),
            part_code=str(row["part_code"]) if row["part_code"] is not None else None,
            district=str(row["district"]) if row["district"] is not None else None,
            region=str(row["region"]) if row["region"] is not None else None,
            lat=float(row["lat"]),
            lon=float(row["lon"]),
            source=self.provider_name,
        )

    def lookup_by_name(self, name: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        fn = fold_place_name(name)
        if not fn:
            return []
        with self._connection(index_path) as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM places WHERE folded_name = ?",
                (fn,),
            ).fetchall()
            return [self._row_to_candidate(r) for r in rows]

    def lookup_by_genitive(self, name: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        fn = fold_place_name(name)
        if not fn:
            return []
        with self._connection(index_path) as con:
            if con is None:
                return []
            rows = con.execute(
                """SELECT p.* FROM places p
                   JOIN place_genitives g ON g.place_id = p.id
                   WHERE g.genitive_folded = ?""",
                (fn,),
            ).fetchall()
            return [self._row_to_candidate(r) for r in rows]

    def lookup_by_code(self, code: str, *, index_path: Optional[str] = None) -> List[PlaceCandidate]:
        cleaned = str(code or "").strip()
        if not cleaned:
            return []
        with self._connection(index_path) as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM places WHERE municipality_code = ? OR part_code = ?",
                (cleaned, cleaned),
            ).fetchall()
            return [self._row_to_candidate(r) for r in rows]

    def known_districts(self, *, index_path: Optional[str] = None) -> Dict[str, str]:
        out: Dict[str, str] = {}
        with self._connection(index_path) as con:
            if con is None:
                return out
            for col in ("district", "region"):
                for row in con.execute(f"SELECT DISTINCT {col} FROM places WHERE {col} IS NOT NULL").fetchall():
                    val = str(row[0]).strip()
                    if val:
                        out[fold_place_name(val)] = val
        # Also include short form "praha" for "Hlavní město Praha"
        if "hlavni mesto praha" in out:
            out["praha"] = out["hlavni mesto praha"]
        return out
