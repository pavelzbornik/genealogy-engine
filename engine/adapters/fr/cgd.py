"""Centre Généalogique du Dauphiné (CGD) index search on GeneaBank (caids.geneabank.org).

The CGD indexes baptisms, marriages, deaths and burials for Isère and the Dauphiné. A free search returns the year and
names of each matching act plus a GeneaBank link; the full transcription costs points and is not fetched here.

Every request goes through the shared brake (`common/slusne.py`), which holds this host to its robots.txt
`Crawl-delay: 10` for all processes. Each run reads robots.txt first and stops if the search path is disallowed. The
site asks robots to visit only between 01:00 and 06:45 UT (`Visit-time`); outside that window a run makes at most
three searches and says which communes it skipped.
"""
from __future__ import annotations

import datetime as dt
import html
import os
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from typing import Any, Callable, Dict, List, Optional, Tuple

HOST = "caids.geneabank.org"
SEARCH_URL = f"https://{HOST}/cgi-bin/cgdauphine/gbk-search.pl"
ROBOTS_URL = f"https://{HOST}/robots.txt"
USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
OFF_HOURS_LIMIT = 3

TABLES = {"bap": "bapcgd", "mar": "marcgd", "dec": "deccgd", "sep": "sepcgd"}
KIND_NAMES = {"bap": "baptisms", "mar": "marriages", "dec": "deaths", "sep": "burials"}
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
    header = re.search(r"<tr class='rowheader'>(.*?)</tr>", page, re.S | re.I)
    columns = [_cell_text(c) for c in re.findall(r"<th>(.*?)</th>", header.group(1), re.S | re.I)] if header else []
    columns = [c for c in columns if "abank" not in c]   # "accès Généabank" link column
    rows = []
    for body in re.findall(r"<tr><td>(.*?)</tr>", page, re.S | re.I):
        cells = re.findall(r"<td>(.*?)</td>", "<td>" + body, re.S | re.I)
        row: Dict[str, str] = {}
        for i, cell in enumerate(cells):
            link = re.search(r"href='([^']+)'", cell)
            if link:
                row["direct_url"] = html.unescape(link.group(1))
            elif i < len(columns):
                row[columns[i]] = _cell_text(cell)
        rows.append(row)
    return {"count": count, "too_many": (count or 0) > 100, "columns": columns, "rows": rows}


def robots_policy(robots_text: str, url: str) -> Dict[str, Any]:
    """Refuse when robots.txt disallows `url`; return the crawl delay and the Visit-time window in UT minutes."""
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


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _fetch_text(url: str) -> str:
    from ..common import slusne  # noqa: F401 – import patches http.client with the shared brake
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            charset = r.headers.get_content_charset() or "iso-8859-1"
            return r.read().decode(charset, errors="replace")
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
    fetch_text: Optional[Callable[[str], str]] = None,
    now: Optional[dt.datetime] = None,
    **names: str,
) -> Dict[str, Any]:
    """Search one CGD index for each commune, saving each raw page and its URL under `<root>/pracovni/`."""
    fetch = fetch_text or _fetch_text
    targets = list(communes or [""])
    urls = [build_search_url(kind, year_from=year_from, year_to=year_to, commune=c, **names) for c in targets]
    try:
        robots_text = fetch(ROBOTS_URL)
    except (OSError, urllib.error.URLError) as exc:
        raise CgdRefused(f"Could not read {ROBOTS_URL} ({exc}); not searching without it.") from None
    policies = [robots_policy(robots_text, url) for url in urls]
    warnings: List[str] = []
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

    work = os.path.join(os.path.abspath(root), "pracovni")
    results = []
    for commune, url in zip(targets, urls):
        page = fetch(url)
        stem = "cgd-" + _slug(kind, *(v.replace("*", "") for v in names.values() if v), commune,
                              str(year_from), str(year_to))
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, stem + ".html"), "w", encoding="utf-8", newline="\n") as f:
            f.write(page)
        with open(os.path.join(work, stem + ".url"), "w", encoding="utf-8", newline="\n") as f:
            f.write(url + "\n")
        parsed = parse_results(page)
        if parsed["count"] is None:
            warnings.append(f"{commune or 'all communes'}: the page is not a CGD result page; see pracovni/{stem}.html")
        if parsed["too_many"]:
            warnings.append(f"{commune or 'all communes'}: more than 100 answers; narrow the names or years")
        results.append({"commune": commune, "url": url, "saved_html": f"pracovni/{stem}.html",
                        "saved_url": f"pracovni/{stem}.url", **parsed})
    return {"index": KIND_NAMES[kind], "years": [year_from, year_to], "results": results,
            "skipped_communes": skipped, "warnings": warnings}


def format_search(res: Dict[str, Any]) -> str:
    lines = []
    for r in res["results"]:
        count = "?" if r["count"] is None else r["count"]
        lines.append(f"{r['commune'] or 'all communes'}: {count}  ({r['saved_html']})")
        for row in r["rows"]:
            lines.append("  " + " | ".join(row.get(c, "") for c in r["columns"]))
    lines.extend("warning: " + w for w in res["warnings"])
    return "\n".join(lines) + "\n"
