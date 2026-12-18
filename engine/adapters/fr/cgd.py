"""Centre Généalogique du Dauphiné (CGD) index search on GeneaBank (caids.geneabank.org).

The CGD indexes baptisms, marriages, deaths and burials for Isère and the Dauphiné. A free search returns the year and
names of each matching act plus a GeneaBank link; the full transcription costs points and is not fetched here.

Every request goes through the shared brake (`common/brake.py`), which holds this host to its robots.txt
`Crawl-delay: 10` for all processes. Each run reads robots.txt first and stops if the search path is disallowed. The
site asks robots to visit only between 01:00 and 06:45 UT (`Visit-time`); outside that window a run makes at most
three searches and says which communes it skipped.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import http.client
import os
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

HOST = "caids.geneabank.org"
SEARCH_URL = f"https://{HOST}/cgi-bin/cgdauphine/gbk-search.pl"
ROBOTS_URL = f"https://{HOST}/robots.txt"
USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
OFF_HOURS_LIMIT = 3
BRAKE_DELAY = 10.0   # brake.LIMITS for this host

TABLES = {"bap": "bapcgd", "mar": "marcgd", "dec": "deccgd", "sep": "sepcgd"}
KIND_NAMES = {"bap": "baptisms", "mar": "marriages", "dec": "deaths", "sep": "burials"}
_CATALOG_TYPES = {"bap": "baptemes", "mar": "mariages", "dec": "deces", "sep": "deces"}
_CATALOG_ASSOCIATION = "CGDauphiné"
PERSON_FIELDS = {"surname": "qNom", "given": "qPrénoms", "mother": "qNom_mére"}
COUPLE_FIELDS = {"husband": "qNom_époux", "husband_given": "qPrénoms_époux",
                 "wife": "qNom_épouse", "wife_given": "qPrénoms_épouse"}


class CgdRefused(Exception):
    """robots.txt disallows the search, or robots.txt could not be read."""


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def build_search_url(kind: str, *, year_from: int, year_to: int, commune: str = "", **names: str) -> str:
    """Search URL for one commune (empty commune = whole index). Names take CGD wildcards such as `GRISOL*`."""
    if kind not in TABLES:
        raise ValueError(f"Unknown CGD index {kind!r}; use one of {', '.join(TABLES)}")
    if year_from > year_to:
        raise ValueError(f"First year {year_from} is after last year {year_to}")
    fields = COUPLE_FIELDS if kind == "mar" else PERSON_FIELDS
    wrong = [k for k, v in names.items() if v and k not in fields]
    if wrong:
        allowed = ", ".join(_flag(k) for k in fields)
        raise ValueError(f"{', '.join(_flag(k) for k in wrong)} does not apply to CGD {KIND_NAMES[kind]}; use {allowed}")
    query = {"language": "fr", "table": TABLES[kind], "indexdata": "index" + TABLES[kind], "title": "1",
             "gAnnée": str(year_from), "lAnnée": str(year_to)}
    for key, param in fields.items():
        if names.get(key):
            query[param] = names[key].strip().upper()
    if commune:
        query["qCommune"] = commune.strip().upper()
    return SEARCH_URL + "?" + urllib.parse.urlencode(query)


def _cell_text(cell: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell)).split())


def parse_results(page: str) -> Dict[str, Any]:
    """Count, column names and rows of a CGD result page. `count` is None when the page is not a result page."""
    count: Optional[int] = None
    m = re.search(r"Il y a\s+(\d+)\s+r", page)
    if m:
        count = int(m.group(1))
    elif "Pas de r&eacute;ponse" in page or "Pas de réponse" in page:
        count = 0
    header = re.search(r"<tr[^>]*class=['\"]?rowheader[^>]*>(.*?)</tr>", page, re.S | re.I)
    columns = [_cell_text(c) for c in re.findall(r"<th[^>]*>(.*?)</th>", header.group(1), re.S | re.I)] if header else []
    columns = [c for c in columns if "abank" not in c]   # "accès Généabank" link column
    rows = []
    for body in re.findall(r"<tr(?![^>]*rowheader)[^>]*>\s*(<td.*?)</tr>", page, re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", body, re.S | re.I)
        row: Dict[str, str] = {}
        for i, cell in enumerate(cells):
            link = re.search(r"href\s*=\s*['\"]?([^'\"\s>]+)", cell, re.I)
            if link:
                row["direct_url"] = html.unescape(link.group(1))
            elif i < len(columns):
                row[columns[i]] = _cell_text(cell)
        if any(k != "direct_url" for k in row):
            rows.append(row)
    warnings = []
    if count and not rows:
        warnings.append(f"the page reports {count} answers but no rows were parsed; the page layout may have changed")
    return {"count": count, "too_many": count is not None and count > 100, "columns": columns, "rows": rows,
            "warnings": warnings}


def robots_policy(robots_text: str, url: str) -> Dict[str, Any]:
    """Refuse when robots.txt disallows `url`; return the crawl delay and the Visit-time window in UT minutes."""
    if re.search(r"<\s*(html|body|!doctype)", robots_text, re.I):
        raise CgdRefused(f"{ROBOTS_URL} returned an HTML page, not robots rules; not searching.")
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(robots_text.splitlines())
    if not parser.can_fetch(USER_AGENT, url):
        raise CgdRefused(f"robots.txt of {HOST} disallows {urllib.parse.urlsplit(url).path}; not searching.")
    window = None
    m = re.search(r"(?im)^\s*Visit-time\s*:\s*(\d{2})(\d{2})\s*-\s*(\d{2})(\d{2})", robots_text)
    if m:
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        window = (h1 * 60 + m1, h2 * 60 + m2)
    return {"crawl_delay": parser.crawl_delay(USER_AGENT), "visit_time": window}


def _in_window(now: dt.datetime, window: Tuple[int, int]) -> bool:
    minute = now.astimezone(dt.timezone.utc).hour * 60 + now.astimezone(dt.timezone.utc).minute
    start, end = window
    return start <= minute <= end if start <= end else (minute >= start or minute <= end)


def _slug(*parts: str) -> str:
    text = "-".join(p for p in parts if p)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _decode(data: bytes, header_charset: Optional[str] = None) -> str:
    declared = re.search(rb"charset\s*=\s*['\"]?([\w-]+)", data[:2000], re.I)
    for charset in (declared.group(1).decode("ascii") if declared else None, header_charset, "iso-8859-1"):
        if charset:
            try:
                return data.decode(charset)
            except (LookupError, UnicodeDecodeError):
                continue
    return data.decode("iso-8859-1")


def _fetch_text(url: str) -> Union[str, bytes]:
    """robots.txt as text; search pages as the raw bytes the site sent."""
    from ..common import brake  # noqa: F401 – import patches http.client with the shared brake
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
            return _decode(data, r.headers.get_content_charset()) if url == ROBOTS_URL else data
    except urllib.error.HTTPError as exc:
        if url == ROBOTS_URL and exc.code == 404:
            return ""
        raise


def search(
    root: str,
    kind: str,
    *,
    communes: Optional[List[str]] = None,
    year_from: int,
    year_to: int,
    fetch_text: Optional[Callable[[str], Union[str, bytes]]] = None,
    now: Optional[dt.datetime] = None,
    **names: str,
) -> Dict[str, Any]:
    """Search one CGD index for each commune, saving each raw page and its URL under `<root>/work/` (pracovni/ in an unmigrated workspace)."""
    fetch = fetch_text or _fetch_text
    targets = list(dict.fromkeys(c.strip().upper() for c in communes)) if communes else [""]
    urls = [build_search_url(kind, year_from=year_from, year_to=year_to, commune=c, **names) for c in targets]
    try:
        robots_text = fetch(ROBOTS_URL)
    except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
        raise CgdRefused(f"Could not read {ROBOTS_URL} ({exc}); not searching without it.") from None
    if isinstance(robots_text, bytes):
        robots_text = _decode(robots_text)
    policies = [robots_policy(robots_text, url) for url in urls]
    warnings: List[str] = []
    delay = policies[0]["crawl_delay"]
    if delay and float(delay) > BRAKE_DELAY:
        warnings.append(f"{HOST} robots.txt now asks for Crawl-delay: {delay}, more than the brake's {BRAKE_DELAY:g} s; "
                        "this run waits the difference. Raise caids.geneabank.org in brake.LIMITS.")
    extra_wait = max(0.0, float(delay or 0) - BRAKE_DELAY)
    window = policies[0]["visit_time"]
    skipped: List[str] = []
    if window and not _in_window(now or _utcnow(), window) and len(targets) > OFF_HOURS_LIMIT:
        skipped = targets[OFF_HOURS_LIMIT:]
        targets, urls = targets[:OFF_HOURS_LIMIT], urls[:OFF_HOURS_LIMIT]
    if window and not _in_window(now or _utcnow(), window):
        start, end = window
        warnings.append(f"{HOST} robots.txt Visit-time asks for {start // 60:02d}:{start % 60:02d}-"
                        f"{end // 60:02d}:{end % 60:02d} UT. Outside it this tool runs at most {OFF_HOURS_LIMIT} searches"
                        + (f"; skipped: {', '.join(skipped)}. Run those after 01:00 UT." if skipped else "."))

    _append_catalog_hints(root, kind, targets, year_from, year_to, warnings)

    from ...core.layout import folder
    work = folder(os.path.abspath(root), "work")
    work_name = os.path.basename(work)
    results = []
    error = None
    exit_code = 0
    for n, (commune, url) in enumerate(zip(targets, urls)):
        if n and extra_wait:
            _sleep(extra_wait)
        try:
            fetched = fetch(url)
        except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
            error = f"{commune or 'all communes'}: request failed ({exc}); stopped here"
            exit_code = 1
            skipped = targets[n + 1:] + skipped
            break
        except SystemExit as exc:   # the shared brake stopped this host (brake.Stopped)
            error = f"{commune or 'all communes'}: the shared brake stopped {HOST}; do not retry before it lifts"
            exit_code = exc.code if isinstance(exc.code, int) else 3
            skipped = targets[n:] + skipped
            break
        readable = _slug(kind, *(v.replace("*", "") for v in names.values() if v), commune, str(year_from), str(year_to))
        stem = f"cgd-{readable}-{hashlib.sha1(url.encode('utf-8')).hexdigest()[:8]}"
        os.makedirs(work, exist_ok=True)
        if isinstance(fetched, bytes):
            raw, page = fetched, _decode(fetched)
        else:
            page = fetched
            declared = re.search(r"charset\s*=\s*['\"]?([\w-]+)", page[:2000], re.I)
            try:
                raw = page.encode(declared.group(1) if declared else "utf-8", errors="xmlcharrefreplace")
            except LookupError:
                raw = page.encode("utf-8")
        with open(os.path.join(work, stem + ".html"), "wb") as f:
            f.write(raw)
        with open(os.path.join(work, stem + ".url"), "w", encoding="utf-8", newline="\n") as f:
            f.write(url + "\n")
        parsed = parse_results(page)
        label = commune or "all communes"
        if parsed["count"] is None:
            warnings.append(f"{label}: the page is not a CGD result page; see {work_name}/{stem}.html")
        if parsed["too_many"]:
            warnings.append(f"{label}: more than 100 answers; narrow the names or years")
        warnings.extend(f"{label}: {w}" for w in parsed.pop("warnings"))
        results.append({"commune": commune, "url": url, "saved_html": f"{work_name}/{stem}.html",
                        "saved_url": f"{work_name}/{stem}.url", **parsed})
    return {"ok": error is None, "error": error, "exit_code": exit_code, "index": KIND_NAMES[kind], "years": [year_from, year_to],
            "results": results, "skipped_communes": skipped, "warnings": warnings}


def _append_catalog_hints(
    root: str,
    kind: str,
    targets: List[str],
    year_from: int,
    year_to: int,
    warnings: List[str],
) -> None:
    """Add non-blocking GeneaBank catalog hints when the local catalog is cached."""
    from . import geneabank_catalog

    rec_type = _CATALOG_TYPES.get(kind)
    for commune in targets:
        clean = commune.replace("*", "").strip()
        if not clean:
            continue
        try:
            cov = geneabank_catalog.lookup_coverage(
                root,
                place=clean,
                record_type=rec_type,
                association=_CATALOG_ASSOCIATION,
                year_from=year_from,
                year_to=year_to,
                limit=1,
            )
            if cov is None:
                return
            if not cov["has_coverage"]:
                other = geneabank_catalog.lookup_coverage(
                    root, place=clean, record_type=rec_type, association=_CATALOG_ASSOCIATION, limit=1,
                )
                if other and other["has_coverage"]:
                    span = f"{other['year_min'] or '?'}-{other['year_max'] or '?'}"
                    warnings.append(
                        f"{commune}: GeneaBank catalog shows no {KIND_NAMES[kind]} coverage for "
                        f"{year_from}-{year_to} (catalog covers {span})."
                    )
                else:
                    warnings.append(
                        f"{commune}: GeneaBank catalog shows no {KIND_NAMES[kind]} coverage for this commune."
                    )
        except (OSError, sqlite3.Error, ValueError):
            return


def format_search(res: Dict[str, Any]) -> str:
    lines = []
    for r in res["results"]:
        count = "?" if r["count"] is None else r["count"]
        lines.append(f"{r['commune'] or 'all communes'}: {count}  ({r['saved_html']})")
        for row in r["rows"]:
            lines.append("  " + " | ".join(row.get(c, "") for c in r["columns"]))
    lines.extend("warning: " + w for w in res["warnings"])
    if res.get("skipped_communes"):
        lines.append("skipped: " + ", ".join(res["skipped_communes"]))
    if res.get("error"):
        lines.append("error: " + res["error"])
    return "\n".join(lines) + "\n"
