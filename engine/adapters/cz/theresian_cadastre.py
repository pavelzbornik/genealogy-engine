#!/usr/bin/env python3
"""Bohemian Theresian Cadastre (Tereziánský katastr český, 1713–1757) helper.

The National Archives Digital Reading Room (`digitalnibadatelna.nacr.cz`) disallows
automated scripts (`robots.txt Disallow: /`), so original scans are browsed in the
browser. This adapter handles offline URL normalization, canonical citations,
`data/volumes.json` entries, and printed-edition references in ČDK / Kramerius 7.

Usage:
  theresian_cadastre.py editions [--region <kraj>] [--dominikal] [--json]
  theresian_cadastre.py normalize-url <url-or-uuid>
  theresian_cadastre.py cite [--source original|printed|estate] [--region <kraj>]
                             [--estate <estate>] [--village <village>] [--year <years>]
                             [--series <series>] [--folio <fol>] [--scan <n>]
                             [--page <p>] [--archive <name>] [--url <url>]
  theresian_cadastre.py volume --region <kraj> [--estate <estate>] [--years <years>]
                               [--series <series>] [--url <url>] [--id <vol_id>]
                               [--engine-root <dir>] [--print]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

NACR_HOST = "digitalnibadatelna.nacr.cz"
CDK_BASE = "https://ceskadigitalniknihovna.cz"
FOND_NAME = "Tereziánský katastr český"
DEFAULT_ARCHIVE = "Národní archiv, Praha"
PORTAL_NAME = "nacr-badatelna"

# Transient UI/session parameters dropped when normalizing digitalnibadatelna.nacr.cz URLs.
_DROP_QUERY_KEYS = frozenset({
    "lang", "locale", "page", "pagesize", "sort", "tab", "sessionid", "jsessionid",
    "cid", "sid", "token", "timestamp", "_", "fbclid", "gclid",
})
_KEEP_QUERY_KEYS = frozenset({
    "xid", "id", "uuid", "permalink", "scan", "entity", "entityref", "view", "folio", "image",
})

_PRINTED_EDITIONS: Tuple[Dict[str, Any], ...] = (
    {
        "volume": 1,
        "title": "Tereziánský katastr český. Sv. 1. Rustikál (kraje A–CH)",
        "editors": "Aleš Chalupa, Marie Lišková, Josef Nuhlíček, František Rajtoral",
        "year": 1964,
        "publisher": "Archivní správa ministerstva vnitra, Praha",
        "scope": "rustikal",
        "regions": "A–CH (Bechyňsko, Boleslavsko, Čáslavsko, Chrudimsko)",
        "uuid": "uuid:3112a300-328d-11e4-8e0d-005056827e51",
        "url": f"{CDK_BASE}/uuid/uuid:3112a300-328d-11e4-8e0d-005056827e51",
        "access": "dnnto",
        "note": "Summary tables by estate and village; DNNT (requires Czech library login for page views).",
    },
    {
        "volume": 2,
        "title": "Tereziánský katastr český. Sv. 2. Rustikál (kraje K–Ž)",
        "editors": "Aleš Chalupa, Marie Lišková, Josef Nuhlíček, František Rajtoral",
        "year": 1966,
        "publisher": "Archivní správa ministerstva vnitra, Praha",
        "scope": "rustikal",
        "regions": "K–Ž (Hradecko, Kouřimsko, Litoměřicko, Loketsko, Plzeňsko, Podbrdsko, Prácheňsko, Rakovnicko, Slánsko, Vltavsko, Žatecko)",
        "uuid": "uuid:93a5fc70-29d1-11e4-8f64-005056827e52",
        "url": f"{CDK_BASE}/uuid/uuid:93a5fc70-29d1-11e4-8f64-005056827e52",
        "access": "dnnto",
        "note": "Summary tables by estate and village; DNNT (requires Czech library login for page views).",
    },
    {
        "volume": 3,
        "title": "Tereziánský katastr český. Svazek 3. Dominikál",
        "editors": "Pavla Burdová, Drahomíra Culková, Marie Černá, Marie Lišková, Josef Nuhlíček, František Rajtoral",
        "year": 1970,
        "publisher": "Archivní správa ministerstva vnitra ČSR, Praha",
        "scope": "dominikal",
        "regions": "All Bohemian regions (demesne / lordship land)",
        "uuid": "uuid:ad54db60-328b-11e4-8f64-005056827e52",
        "url": f"{CDK_BASE}/uuid/uuid:ad54db60-328b-11e4-8f64-005056827e52",
        "access": "dnnto",
        "note": "Demesne (dominikál) land tables; DNNT (requires Czech library login for page views).",
    },
)

# Regions covered in Sv. 1 (A–CH in Czech alphabetical order, where Ch follows H;
# Hradecko appears in Sv. 1/2 depending on historical circle, specifically A–CH is
# Bechyňsko, Boleslavsko, Čáslavsko, Hradecko, Chrudimsko in Sv. 1; K–Ž in Sv. 2).
_VOL1_PREFIXES = ("bechyn", "boleslav", "caslav", "hradec", "chrudim")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").strip().lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _fold(text)).strip("_")


def printed_editions() -> List[Dict[str, Any]]:
    """Return metadata for the three-volume printed edition in ČDK / Kramerius 7."""
    return [dict(item) for item in _PRINTED_EDITIONS]


def printed_edition_for_region(region: str = "", *, dominikal: bool = False) -> Dict[str, Any]:
    """Return the printed edition volume covering `region` (or Sv. 3 when `dominikal=True`)."""
    if dominikal or "dominik" in _fold(region):
        return dict(_PRINTED_EDITIONS[2])
    folded = _fold(region)
    if any(folded.startswith(prefix) for prefix in _VOL1_PREFIXES):
        return dict(_PRINTED_EDITIONS[0])
    # Fallback by Czech alphabetical split A–CH vs K–Ž
    if folded and (folded[0] < "k" or folded.startswith("ch")):
        return dict(_PRINTED_EDITIONS[0])
    return dict(_PRINTED_EDITIONS[1])


def normalize_url(raw: str) -> str:
    """Normalize a NA Digitální badatelna or ČDK Kramerius URL/UUID into a canonical https URL."""
    value = (raw or "").strip()
    if not value:
        raise ValueError("URL must not be empty.")
    if value.lower().startswith("uuid:"):
        pid = "uuid:" + value.split(":", 1)[1].strip()
        return f"{CDK_BASE}/uuid/{pid}"

    parsed = urlsplit(value)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported URL (expected http/https or uuid:...): {raw!r}")

    host = parsed.netloc.lower()
    path = re.sub(r";jsessionid=[^/?#]*", "", parsed.path, flags=re.I)

    if host.endswith("ceskadigitalniknihovna.cz") or "kramerius" in host:
        return urlunsplit(("https", host, path.rstrip("/") or "/", "", ""))

    if host == NACR_HOST or host.endswith("." + NACR_HOST):
        kept: List[Tuple[str, str]] = []
        for k, v in parse_qsl(parsed.query, keep_blank_values=False):
            kl = k.lower()
            if kl.startswith("utm_") or kl in _DROP_QUERY_KEYS:
                continue
            if kl in _KEEP_QUERY_KEYS or not kl.startswith("ui_"):
                kept.append((k, v))
        query = urlencode(kept)
        return urlunsplit(("https", host, path, query, ""))

    return urlunsplit(("https", host, path, parsed.query, ""))


def format_citation(
    *,
    source: str = "original",
    region: str = "",
    estate: str = "",
    village: str = "",
    year: str = "",
    series: str = "rustikální fase",
    folio: str = "",
    scan: str = "",
    page: str = "",
    archive: str = "",
    url: str = "",
    dominikal: bool = False,
) -> str:
    """Format a canonical archival or printed-edition citation for Tereziánský katastr český."""
    src = (source or "original").strip().lower()
    norm_url = normalize_url(url) if url else ""

    if src == "printed":
        ed = printed_edition_for_region(region, dominikal=dominikal)
        parts = [ed["title"], f"({ed['year']})"]
        if region:
            parts.append(f"kraj {region}")
        if estate:
            parts.append(f"panství {estate}")
        if village:
            parts.append(village)
        if page:
            parts.append(f"p. {page}")
        parts.append(f"[{ed['uuid']}]")
        if norm_url:
            parts.append(norm_url)
        return ", ".join(parts)

    if src == "estate":
        parts = [archive or "SOA/SOkA"]
        if estate:
            parts.append(f"Velkostatek {estate}")
        parts.append(f"opis {FOND_NAME}" + (f" ({series})" if series else ""))
        if village:
            parts.append(village)
        if year:
            parts.append(str(year))
        if folio:
            parts.append(folio)
        if scan:
            parts.append(f"scan {scan}")
        if norm_url:
            parts.append(norm_url)
        return ", ".join(parts)

    parts = [archive or DEFAULT_ARCHIVE, f"fond {FOND_NAME}"]
    if series:
        parts.append(series)
    if region:
        parts.append(f"kraj {region}")
    if estate:
        parts.append(f"panství {estate}")
    if village:
        parts.append(village)
    if year:
        parts.append(str(year))
    if folio:
        parts.append(folio)
    if scan:
        parts.append(f"scan {scan}")
    if norm_url:
        parts.append(norm_url)
    return ", ".join(parts)


def volume_entry(
    *,
    region: str,
    estate: str = "",
    years: str = "1713-1715",
    series: str = "rustikální fase",
    url: str = "",
    volume_id: Optional[str] = None,
    archive: str = DEFAULT_ARCHIVE,
    portal: str = PORTAL_NAME,
    description: str = "",
) -> Tuple[str, Dict[str, Any]]:
    """Build `(volume_id, entry)` for `data/volumes.json`."""
    if not region.strip():
        raise ValueError("region (kraj) is required.")
    if volume_id:
        vid = volume_id.strip()
    else:
        slug_parts = ["tk", _slug(region)]
        if estate.strip():
            slug_parts.append(_slug(estate))
        vid = "_".join(p for p in slug_parts if p)

    title_bits = [FOND_NAME, region.strip()]
    if estate.strip():
        title_bits.append(f"panství {estate.strip()}")
    title = " – ".join([title_bits[0], ", ".join(title_bits[1:])])
    if years.strip():
        title = f"{title} ({years.strip()})"

    desc = description.strip() or (
        f"{series}; kraj {region.strip()}"
        + (f", panství {estate.strip()}" if estate.strip() else "")
        + ". Covers landed householders (usedlí) only."
    )
    entry: Dict[str, Any] = {
        "id": vid,
        "archive": archive,
        "portal": portal,
        "kind": "cadastre",
        "title": title,
        "description": desc,
        "url": normalize_url(url) if url.strip() else f"https://{NACR_HOST}/",
        "years": years.strip(),
        "series": series.strip(),
        "region": region.strip(),
    }
    if estate.strip():
        entry["estate"] = estate.strip()
    return vid, entry


def _find_engine() -> None:
    import importlib.util
    if importlib.util.find_spec("engine") is None:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))


def write_volume(root: str, vid: str, entry: Dict[str, Any], *, print_only: bool = False) -> str:
    """Merge `entry` into `<root>/data/volumes.json` without overwriting unrelated keys."""
    if print_only:
        print(json.dumps({vid: entry}, ensure_ascii=False, indent=2))
        return vid
    _find_engine()
    from engine.core.storage import CanonicalStore, read_json, workspace_lock, write_json_atomic

    store = CanonicalStore(root)
    path = store.volumes_path()
    with workspace_lock(root):
        volumes = read_json(path, {})
        existing = dict(volumes.get(vid) or {})
        existing.update(entry)
        volumes[vid] = existing
        write_json_atomic(path, volumes)
    return vid


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="theresian_cadastre.py",
        description="Bohemian Theresian Cadastre (Tereziánský katastr český, 1713–1757) helper.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ed = sub.add_parser("editions", help="List printed-edition volumes in ČDK / Kramerius 7")
    p_ed.add_argument("--region", default="", help="Filter to the volume covering this Bohemian region (kraj)")
    p_ed.add_argument("--dominikal", action="store_true", help="Select Vol. 3 (Dominikál)")
    p_ed.add_argument("--json", dest="as_json", action="store_true")

    p_norm = sub.add_parser("normalize-url", help="Normalize a digitalnibadatelna.nacr.cz or ČDK URL/UUID")
    p_norm.add_argument("url")

    p_cite = sub.add_parser("cite", help="Format a canonical citation")
    p_cite.add_argument("--source", choices=("original", "printed", "estate"), default="original")
    p_cite.add_argument("--region", default="")
    p_cite.add_argument("--estate", default="")
    p_cite.add_argument("--village", default="")
    p_cite.add_argument("--year", default="")
    p_cite.add_argument("--series", default="rustikální fase")
    p_cite.add_argument("--folio", default="")
    p_cite.add_argument("--scan", default="")
    p_cite.add_argument("--page", default="")
    p_cite.add_argument("--archive", default="")
    p_cite.add_argument("--url", default="")
    p_cite.add_argument("--dominikal", action="store_true")

    p_vol = sub.add_parser("volume", help="Build or write a data/volumes.json entry")
    p_vol.add_argument("--region", required=True)
    p_vol.add_argument("--estate", default="")
    p_vol.add_argument("--years", default="1713-1715")
    p_vol.add_argument("--series", default="rustikální fase")
    p_vol.add_argument("--url", default="")
    p_vol.add_argument("--id", dest="volume_id", default=None)
    p_vol.add_argument("--engine-root", default=".")
    p_vol.add_argument("--print", dest="print_only", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "editions":
        items = [printed_edition_for_region(args.region, dominikal=args.dominikal)] if (args.region or args.dominikal) else printed_editions()
        if args.as_json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        else:
            for it in items:
                print(f"Sv. {it['volume']} ({it['year']}) | {it['title']} | {it['uuid']} | {it['access']}")
                print(f"  {it['url']}")
        return 0

    if args.cmd == "normalize-url":
        print(normalize_url(args.url))
        return 0

    if args.cmd == "cite":
        print(format_citation(
            source=args.source, region=args.region, estate=args.estate, village=args.village,
            year=args.year, series=args.series, folio=args.folio, scan=args.scan,
            page=args.page, archive=args.archive, url=args.url, dominikal=args.dominikal,
        ))
        return 0

    if args.cmd == "volume":
        vid, entry = volume_entry(
            region=args.region, estate=args.estate, years=args.years,
            series=args.series, url=args.url, volume_id=args.volume_id,
        )
        write_volume(args.engine_root, vid, entry, print_only=args.print_only)
        if not args.print_only:
            print(f"Saved volume {vid} to {os.path.join(args.engine_root, 'data', 'volumes.json')}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
