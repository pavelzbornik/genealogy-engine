"""Local cached SQLite catalog of GeneaBank coverage (`listdatabase.pl?listbyregion=1`).

GeneaBank publishes a single regional coverage table listing every indexed place (communes and notaries),
record type, year span, act count, and contributing association. Downloading and indexing it once into a
local SQLite cache under `<root>/work/geneabank_catalog.sqlite` (or `pracovni/` in unmigrated workspaces)
makes coverage lookups instant and offline.

Live refreshes go through the shared brake (`common/brake.py`), send a polite User-Agent, and check
`robots.txt` before requesting the catalog page. Offline imports use `--file <path>`.
"""
from __future__ import annotations

import datetime as dt
import http.client
import re
import sqlite3
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from ...core.calendars import fold_ascii
from ...core.layout import folder
from ...core.storage import workspace_lock

HOST = "www.geneabank.org"
CATALOG_URL = f"https://{HOST}/cgi-bin/listdatabase.pl?listbyregion=1"
ROBOTS_URL = f"https://{HOST}/robots.txt"
USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
DB_FILENAME = "geneabank_catalog.sqlite"
APPLICATION_ID = 0x47424B43  # "GBKC"

SCHEMA = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE entries (
    id INTEGER PRIMARY KEY,
    country TEXT NOT NULL,
    country_norm TEXT NOT NULL,
    dept TEXT NOT NULL,
    dept_norm TEXT NOT NULL,
    place TEXT NOT NULL,
    place_norm TEXT NOT NULL,
    record_type TEXT NOT NULL,
    record_type_norm TEXT NOT NULL,
    year_start INTEGER,
    year_end INTEGER,
    act_count INTEGER,
    association TEXT NOT NULL,
    association_norm TEXT NOT NULL,
    association_url TEXT NOT NULL
);
CREATE INDEX idx_entries_country_dept ON entries (country_norm, dept_norm);
CREATE INDEX idx_entries_dept ON entries (dept_norm);
CREATE INDEX idx_entries_place ON entries (place_norm);
CREATE INDEX idx_entries_type ON entries (record_type_norm);
CREATE INDEX idx_entries_years ON entries (year_start, year_end);
CREATE INDEX idx_entries_association ON entries (association_norm);
"""


class GeneaBankRefused(Exception):
    """robots.txt disallows the catalog fetch, or robots.txt could not be read."""


def normalize_text(text: str) -> str:
    """Accent-folded, ligature-expanded, lowercase text with punctuation collapsed to single spaces."""
    expanded = (text or "").replace("œ", "oe").replace("Œ", "OE").replace("æ", "ae").replace("Æ", "AE")
    folded = fold_ascii(expanded)
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def _clean_text(text: str) -> str:
    return " ".join((text or "").replace("\xa0", " ").replace("\u202f", " ").split())


def _parse_year(text: str) -> Optional[int]:
    m = re.search(r"\b(\d{4})\b", text or "")
    return int(m.group(1)) if m else None


def _parse_int(text: str) -> Optional[int]:
    digits = re.sub(r"[\s\xa0\u202f]+", "", text or "")
    return int(digits) if digits.isdigit() else None


def _split_heading(heading: str) -> Tuple[str, str]:
    clean = _clean_text(heading)
    parts = re.split(r"\s+-\s+", clean, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return clean, ""


def _decode(data: bytes, header_charset: Optional[str] = None) -> str:
    declared = re.search(rb"charset\s*=\s*['\"]?([\w-]+)", data[:4096], re.I)
    candidates = [
        declared.group(1).decode("ascii") if declared else None,
        header_charset,
        "utf-8",
        "iso-8859-1",
    ]
    for charset in candidates:
        if charset:
            try:
                return data.decode(charset)
            except (LookupError, UnicodeDecodeError):
                continue
    return data.decode("iso-8859-1", errors="replace")


class _CatalogHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: List[Dict[str, Any]] = []
        self._country = ""
        self._dept = ""
        self._in_h3 = False
        self._h3_parts: List[str] = []
        self._table_depth = 0
        self._in_tr = False
        self._row_has_th = False
        self._in_td = False
        self._cell_parts: List[str] = []
        self._cell_href = ""
        self._cells: List[Tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "h3":
            self._in_h3 = True
            self._h3_parts = []
            return
        if t == "table":
            if self._table_depth > 0:
                self._table_depth += 1
            else:
                attr_map = {k.lower(): (v or "") for k, v in attrs}
                classes = attr_map.get("class", "").lower().split()
                if "gbk-data-table" in classes:
                    self._table_depth = 1
            return
        if self._table_depth != 1:
            return
        if t == "tr":
            self._in_tr = True
            self._row_has_th = False
            self._cells = []
        elif t == "th" and self._in_tr:
            self._row_has_th = True
        elif t == "td" and self._in_tr:
            self._in_td = True
            self._cell_parts = []
            self._cell_href = ""
        elif t == "a" and self._in_td and not self._cell_href:
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self._cell_href = v.strip()
                    break

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "h3" and self._in_h3:
            self._in_h3 = False
            self._country, self._dept = _split_heading("".join(self._h3_parts))
            return
        if t == "table" and self._table_depth > 0:
            self._table_depth -= 1
            return
        if self._table_depth != 1:
            return
        if t == "td" and self._in_td:
            self._in_td = False
            self._cells.append(("".join(self._cell_parts), self._cell_href))
        elif t == "tr" and self._in_tr:
            self._in_tr = False
            self._emit_row()

    def handle_data(self, data: str) -> None:
        if self._in_h3:
            self._h3_parts.append(data)
        elif self._in_td:
            self._cell_parts.append(data)

    def _emit_row(self) -> None:
        if self._row_has_th or len(self._cells) < 6:
            return
        raw_place, _ = self._cells[0]
        raw_type, _ = self._cells[1]
        if normalize_text(raw_place) == "lieu" and normalize_text(raw_type) == "type":
            return
        place = _clean_text(raw_place)
        record_type = _clean_text(raw_type)
        if not place and not record_type:
            return
        year_start = _parse_year(self._cells[2][0])
        year_end = _parse_year(self._cells[3][0])
        act_count = _parse_int(self._cells[4][0])
        association = _clean_text(self._cells[5][0])
        association_url = self._cells[5][1].strip()
        self.rows.append({
            "country": self._country,
            "dept": self._dept,
            "place": place,
            "record_type": record_type,
            "year_start": year_start,
            "year_end": year_end,
            "act_count": act_count,
            "association": association,
            "association_url": association_url,
        })


def parse_catalog_html(content: Union[bytes, str], *, charset: Optional[str] = None) -> List[Dict[str, Any]]:
    """Parse the GeneaBank `listdatabase.pl?listbyregion=1` HTML into structured row dicts."""
    text = _decode(content, charset) if isinstance(content, bytes) else content
    parser = _CatalogHTMLParser()
    parser.feed(text)
    parser.close()
    return parser.rows


def default_db_path(root: Union[str, Path]) -> Path:
    return Path(folder(root, "work")) / DB_FILENAME


def _validate_db_path(path: Path) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Refusing a symlinked GeneaBank catalog cache")
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise ValueError("Not an engine GeneaBank catalog cache")


def _robots_policy(robots_text: str, url: str) -> None:
    if re.search(r"<\s*(html|body|!doctype)", robots_text, re.I):
        raise GeneaBankRefused(f"{ROBOTS_URL} returned an HTML page, not robots rules; not fetching.")
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(robots_text.splitlines())
    if not parser.can_fetch(USER_AGENT, url):
        raise GeneaBankRefused(f"robots.txt of {HOST} disallows {urllib.parse.urlsplit(url).path}; not fetching.")


def _fetch_bytes(url: str) -> bytes:
    from ..common import brake  # noqa: F401 - patches http.client with the shared brake
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    timeout = 30 if url == ROBOTS_URL else 120
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        if url == ROBOTS_URL and exc.code == 404:
            return b""
        raise


def _utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def refresh_catalog(
    root: Union[str, Path],
    *,
    file_path: Optional[Union[str, Path]] = None,
    fetch_bytes: Optional[Callable[[str], Union[bytes, str]]] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Fetch (or read from `--file`) and atomically rebuild the local GeneaBank SQLite catalog."""
    target_path = Path(db_path) if db_path is not None else default_db_path(root)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    _validate_db_path(target_path)

    if file_path is not None:
        src = Path(file_path)
        if not src.is_file():
            raise ValueError(f"Catalog HTML file not found: {src}")
        raw: Union[bytes, str] = src.read_bytes()
        source_url = src.resolve().as_uri()
    else:
        fetch = fetch_bytes or _fetch_bytes
        try:
            robots_raw = fetch(ROBOTS_URL)
        except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
            raise GeneaBankRefused(f"Could not read {ROBOTS_URL} ({exc}); not fetching without it.") from None
        robots_text = _decode(robots_raw) if isinstance(robots_raw, bytes) else robots_raw
        _robots_policy(robots_text, CATALOG_URL)
        raw = fetch(CATALOG_URL)
        source_url = CATALOG_URL

    rows = parse_catalog_html(raw)
    if not rows:
        raise ValueError("No GeneaBank catalog rows found in HTML")

    fetched_at = _utcnow_iso()
    dept_keys = {(r["country"], r["dept"]) for r in rows if r["dept"]}
    assoc_keys = {r["association"] for r in rows if r["association"]}

    with tempfile.TemporaryDirectory(dir=target_path.parent) as tmp:
        staged = Path(tmp) / target_path.name
        with closing(sqlite3.connect(staged)) as db:
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA application_id={APPLICATION_ID}")
            db.executemany(
                """INSERT INTO entries (
                    country, country_norm, dept, dept_norm, place, place_norm,
                    record_type, record_type_norm, year_start, year_end, act_count,
                    association, association_norm, association_url
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    (
                        r["country"],
                        normalize_text(r["country"]),
                        r["dept"],
                        normalize_text(r["dept"]),
                        r["place"],
                        normalize_text(r["place"]),
                        r["record_type"],
                        normalize_text(r["record_type"]),
                        r["year_start"],
                        r["year_end"],
                        r["act_count"],
                        r["association"],
                        normalize_text(r["association"]),
                        r["association_url"],
                    )
                    for r in rows
                ],
            )
            db.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                [
                    ("fetched_at", fetched_at),
                    ("source_url", source_url),
                    ("row_count", str(len(rows))),
                    ("departments", str(len(dept_keys))),
                    ("associations", str(len(assoc_keys))),
                ],
            )
            db.commit()
        staged.chmod(0o600)
        with workspace_lock(str(root)):
            _validate_db_path(target_path)
            staged.replace(target_path)

    return {
        "row_count": len(rows),
        "departments": len(dept_keys),
        "associations": len(assoc_keys),
        "fetched_at": fetched_at,
        "source_url": source_url,
        "db_path": str(target_path),
    }


def catalog_status(root: Union[str, Path], *, db_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Report whether the local GeneaBank catalog exists and its metadata."""
    path = Path(db_path) if db_path is not None else default_db_path(root)
    if not path.exists():
        return {
            "exists": False,
            "fetched_at": None,
            "row_count": 0,
            "db_path": str(path),
        }
    _validate_db_path(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        row_count = int(meta["row_count"]) if "row_count" in meta else db.execute("SELECT count(*) FROM entries").fetchone()[0]
        return {
            "exists": True,
            "fetched_at": meta.get("fetched_at"),
            "source_url": meta.get("source_url"),
            "row_count": row_count,
            "db_path": str(path),
        }


def _build_where(
    *,
    dept: Optional[str] = None,
    country: Optional[str] = None,
    place: Optional[str] = None,
    record_type: Optional[str] = None,
    year: Optional[int] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    association: Optional[str] = None,
) -> Tuple[str, List[Any]]:
    if year is not None and (year_from is not None or year_to is not None):
        raise ValueError("Use either --year or --from/--to, not both")
    if year_from is not None and year_to is not None and year_to < year_from:
        raise ValueError("--to precedes --from")

    clauses: List[str] = []
    params: List[Any] = []

    if country:
        clauses.append("country_norm = ?")
        params.append(normalize_text(country))
    if dept:
        clauses.append("dept_norm = ?")
        params.append(normalize_text(dept))
    if place:
        norm_place = normalize_text(place)
        if norm_place:
            clauses.append("place_norm LIKE ? ESCAPE '\\'")
            params.append(_like_pattern(norm_place))
    if record_type:
        norm_type = normalize_text(record_type)
        if norm_type:
            clauses.append("record_type_norm LIKE ? ESCAPE '\\'")
            params.append(_like_pattern(norm_type))
    if association:
        norm_assoc = normalize_text(association)
        if norm_assoc:
            clauses.append("association_norm LIKE ? ESCAPE '\\'")
            params.append(_like_pattern(norm_assoc))

    if year is not None:
        clauses.append("(year_start IS NOT NULL OR year_end IS NOT NULL)")
        clauses.append("(year_start IS NULL OR year_start <= ?)")
        clauses.append("(year_end IS NULL OR year_end >= ?)")
        params.extend([year, year])
    elif year_from is not None or year_to is not None:
        clauses.append("(year_start IS NOT NULL OR year_end IS NOT NULL)")
        if year_from is not None:
            clauses.append("(year_end IS NULL OR year_end >= ?)")
            params.append(year_from)
        if year_to is not None:
            clauses.append("(year_start IS NULL OR year_start <= ?)")
            params.append(year_to)

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def search_catalog(
    root: Union[str, Path],
    *,
    dept: Optional[str] = None,
    country: Optional[str] = None,
    place: Optional[str] = None,
    record_type: Optional[str] = None,
    year: Optional[int] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    association: Optional[str] = None,
    limit: int = 50,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Search the local GeneaBank SQLite catalog."""
    if limit < 1:
        raise ValueError("--limit must be at least 1")
    path = Path(db_path) if db_path is not None else default_db_path(root)
    if not path.exists():
        raise ValueError("GeneaBank catalog not cached; run `fr geneabank refresh` first")
    _validate_db_path(path)

    where_sql, params = _build_where(
        dept=dept,
        country=country,
        place=place,
        record_type=record_type,
        year=year,
        year_from=year_from,
        year_to=year_to,
        association=association,
    )

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        total = db.execute(f"SELECT count(*) FROM entries{where_sql}", params).fetchone()[0]
        rows = [
            dict(r)
            for r in db.execute(
                f"""SELECT country, dept, place, record_type, year_start, year_end,
                           act_count, association, association_url
                    FROM entries{where_sql}
                    ORDER BY country_norm, dept_norm, place_norm, record_type_norm, year_start
                    LIMIT ?""",
                [*params, limit],
            )
        ]
    return {
        "total": total,
        "truncated": total > limit,
        "limit": limit,
        "results": rows,
    }


def lookup_coverage(
    root: Union[str, Path],
    *,
    place: Optional[str] = None,
    dept: Optional[str] = None,
    country: Optional[str] = None,
    record_type: Optional[str] = None,
    year: Optional[int] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    association: Optional[str] = None,
    limit: int = 50,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Return GeneaBank coverage info if the local catalog is present, or None when not cached."""
    path = Path(db_path) if db_path is not None else default_db_path(root)
    if not path.exists():
        return None
    _validate_db_path(path)

    where_sql, params = _build_where(
        dept=dept,
        country=country,
        place=place,
        record_type=record_type,
        year=year,
        year_from=year_from,
        year_to=year_to,
        association=association,
    )

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        agg = db.execute(
            f"""SELECT count(*) AS total,
                       min(year_start) AS year_min,
                       max(year_end) AS year_max,
                       coalesce(sum(act_count), 0) AS act_count
                FROM entries{where_sql}""",
            params,
        ).fetchone()
        rows = [
            dict(r)
            for r in db.execute(
                f"""SELECT country, dept, place, record_type, year_start, year_end,
                           act_count, association, association_url
                    FROM entries{where_sql}
                    ORDER BY country_norm, dept_norm, place_norm, record_type_norm, year_start
                    LIMIT ?""",
                [*params, limit],
            )
        ]
        meta_row = db.execute("SELECT value FROM meta WHERE key='fetched_at'").fetchone()
    total = agg["total"]
    return {
        "has_coverage": total > 0,
        "total": total,
        "year_min": agg["year_min"],
        "year_max": agg["year_max"],
        "act_count": agg["act_count"],
        "results": rows,
        "fetched_at": meta_row["value"] if meta_row else None,
    }


def has_coverage(
    root: Union[str, Path],
    *,
    place: Optional[str] = None,
    dept: Optional[str] = None,
    country: Optional[str] = None,
    record_type: Optional[str] = None,
    year: Optional[int] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    association: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[bool]:
    """Return True/False when the local GeneaBank catalog is cached, or None when absent."""
    cov = lookup_coverage(
        root,
        place=place,
        dept=dept,
        country=country,
        record_type=record_type,
        year=year,
        year_from=year_from,
        year_to=year_to,
        association=association,
        limit=1,
        db_path=db_path,
    )
    return None if cov is None else cov["has_coverage"]


def handle(args: Any, root: str, _db_path: str) -> Dict[str, Any]:
    """CLI handler for `fr geneabank` subcommands."""
    action = args.geneabank_cmd
    if action == "refresh":
        return refresh_catalog(root, file_path=args.file)
    if action == "status":
        return catalog_status(root)
    if action == "search":
        return search_catalog(
            root,
            dept=args.dept,
            country=args.country,
            place=args.place,
            record_type=args.record_type,
            year=args.year,
            year_from=args.start,
            year_to=args.end,
            association=args.association,
            limit=args.limit,
        )
    raise ValueError(f"Unknown geneabank subcommand: {action!r}")
