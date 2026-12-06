"""Live HTTP broken-URL checker and optional two-site parity comparator for genealogy-engine web."""
from __future__ import annotations

import concurrent.futures
import html.parser
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


class _LinkExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Tuple[str, str]] = []  # (kind, raw_url)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map = dict(attrs)
        if tag == "a" and attr_map.get("href"):
            self.links.append(("page", attr_map["href"] or ""))
        elif tag == "img" and attr_map.get("src"):
            self.links.append(("asset", attr_map["src"] or ""))
        elif tag == "script" and attr_map.get("src"):
            self.links.append(("asset", attr_map["src"] or ""))
        elif tag == "link" and attr_map.get("href"):
            rel = (attr_map.get("rel") or "").lower()
            if "stylesheet" in rel or "icon" in rel:
                self.links.append(("asset", attr_map["href"] or ""))


def _make_ssl_context(insecure: bool = False) -> ssl.SSLContext:
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def _normalize_url(base_url: str, current_url: str, raw: str) -> Optional[str]:
    raw = (raw or "").strip()
    if not raw or raw.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    joined = urllib.parse.urljoin(current_url, raw)
    parsed = urllib.parse.urlsplit(joined)
    base_parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.netloc != base_parsed.netloc:
        return None
    # Browsers percent-encode non-ASCII paths; urllib sends them raw and the request fails.
    # Existing %XX escapes stay as they are, so a quoted link is not quoted twice.
    path = urllib.parse.quote(parsed.path or "/", safe="/%:@!$&'()*+,;=~")
    # Drop fragments; preserve query string only for /hledat/
    query = parsed.query if path.startswith("/hledat") else ""
    return urllib.parse.urlunsplit((base_parsed.scheme, base_parsed.netloc, path, query, ""))


def _fetch(
    url: str,
    *,
    ctx: ssl.SSLContext,
    timeout: float = 15.0,
    read_body: bool = True,
) -> Tuple[int, str, str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "genealogy-engine-web-check/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = int(resp.getcode() or 200)
            ctype = str(resp.headers.get("Content-Type") or "")
            final_url = str(resp.geturl() or url)
            body = resp.read() if read_body else b""
            return status, ctype, final_url, body
    except urllib.error.HTTPError as exc:
        return int(exc.code), str(exc.headers.get("Content-Type") or ""), url, b""
    except Exception as exc:
        return 0, f"error:{exc}", url, b""


def crawl_site(
    base_url: str,
    *,
    seeds: Optional[Iterable[str]] = None,
    max_pages: int = 2000,
    concurrency: int = 8,
    timeout: float = 15.0,
    insecure: bool = False,
) -> Dict[str, Any]:
    """Crawl internal pages and assets of `base_url` and return all broken URLs with their source pages."""
    base_parsed = urllib.parse.urlsplit(base_url.rstrip("/") + "/")
    origin = urllib.parse.urlunsplit((base_parsed.scheme, base_parsed.netloc, "", "", ""))
    ctx = _make_ssl_context(insecure=insecure)

    seed_paths = list(seeds or ["/"])
    queue: deque = deque()
    queued: Set[str] = set()
    sources: Dict[str, Set[str]] = defaultdict(set)
    kinds: Dict[str, str] = {}

    for sp in seed_paths:
        u = _normalize_url(origin + "/", origin + "/", sp)
        if u and u not in queued:
            queued.add(u)
            kinds[u] = "page"
            sources[u].add("<seed>")
            queue.append(u)

    visited: Dict[str, Dict[str, Any]] = {}
    broken: List[Dict[str, Any]] = []
    pages_checked = 0
    assets_checked = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        while queue and (pages_checked + assets_checked) < max_pages:
            batch: List[str] = []
            while queue and len(batch) < max(1, concurrency) and (pages_checked + assets_checked + len(batch)) < max_pages:
                batch.append(queue.popleft())

            futures = {
                pool.submit(_fetch, u, ctx=ctx, timeout=timeout, read_body=(kinds.get(u) == "page")): u
                for u in batch
            }
            for fut in concurrent.futures.as_completed(futures):
                u = futures[fut]
                status, ctype, final_url, body = fut.result()
                kind = kinds.get(u, "page")
                if kind == "page":
                    pages_checked += 1
                else:
                    assets_checked += 1
                path = urllib.parse.urlsplit(u).path
                visited[path] = {
                    "url": u,
                    "path": path,
                    "kind": kind,
                    "status": status,
                    "content_type": ctype,
                    "final_path": urllib.parse.urlsplit(final_url).path,
                }
                if status < 200 or status >= 400:
                    broken.append(
                        {
                            "path": path,
                            "url": u,
                            "kind": kind,
                            "status": status,
                            "sources": sorted(sources[u])[:10],
                        }
                    )
                    continue
                if kind == "page" and "text/html" in ctype.lower() and body:
                    parser = _LinkExtractor()
                    try:
                        parser.feed(body.decode("utf-8", errors="replace"))
                    except Exception:
                        pass
                    for lkind, raw in parser.links:
                        nxt = _normalize_url(origin + "/", u, raw)
                        if not nxt:
                            continue
                        npath = urllib.parse.urlsplit(nxt).path
                        if npath.startswith("/hledat"):
                            continue
                        sources[nxt].add(path)
                        if nxt not in queued:
                            queued.add(nxt)
                            kinds[nxt] = "asset" if (lkind == "asset" or npath.startswith(("/img/", "/sources/", "/zdroje/", "/_astro/"))) else "page"
                            queue.append(nxt)

    broken.sort(key=lambda x: (x["status"], x["path"]))
    return {
        "base_url": origin,
        "checked_total": len(visited),
        "pages_checked": pages_checked,
        "assets_checked": assets_checked,
        "broken_count": len(broken),
        "broken": broken,
        "visited_paths": sorted(visited.keys()),
    }


def compare_sites(
    new_base_url: str,
    legacy_base_url: str,
    *,
    seeds: Optional[Iterable[str]] = None,
    max_pages: int = 2000,
    concurrency: int = 8,
    timeout: float = 15.0,
    insecure: bool = False,
) -> Dict[str, Any]:
    """Crawl `legacy_base_url` and check every 200 path against `new_base_url`, plus crawl `new_base_url` for broken internal links."""
    legacy_res = crawl_site(
        legacy_base_url,
        seeds=seeds,
        max_pages=max_pages,
        concurrency=concurrency,
        timeout=timeout,
        insecure=insecure,
    )
    new_res = crawl_site(
        new_base_url,
        seeds=seeds,
        max_pages=max_pages,
        concurrency=concurrency,
        timeout=timeout,
        insecure=insecure,
    )
    ctx = _make_ssl_context(insecure=insecure)
    new_origin = new_res["base_url"]
    legacy_broken_paths = {b["path"] for b in legacy_res["broken"]}
    legacy_ok_paths = [p for p in legacy_res["visited_paths"] if p not in legacy_broken_paths and not p.startswith("/_astro/")]

    missing_on_new: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = {
            pool.submit(_fetch, new_origin + p, ctx=ctx, timeout=timeout, read_body=False): p
            for p in legacy_ok_paths
        }
        for fut in concurrent.futures.as_completed(futs):
            p = futs[fut]
            status, _ctype, final_url, _body = fut.result()
            if status < 200 or status >= 400:
                missing_on_new.append({"path": p, "new_status": status, "url": new_origin + p})

    missing_on_new.sort(key=lambda x: (x["new_status"], x["path"]))
    return {
        "new_base_url": new_origin,
        "legacy_base_url": legacy_res["base_url"],
        "legacy_ok_checked": len(legacy_ok_paths),
        "missing_on_new_count": len(missing_on_new),
        "missing_on_new": missing_on_new,
        "new_broken_count": new_res["broken_count"],
        "new_broken": new_res["broken"],
    }


def format_web_check(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    if "missing_on_new" in result:
        lines.append(
            f"Compare {result['legacy_base_url']} -> {result['new_base_url']}: "
            f"{result['legacy_ok_checked']} legacy 200 URLs checked, "
            f"{result['missing_on_new_count']} broken on new; "
            f"{result['new_broken_count']} broken internal links on new."
        )
        for item in result["missing_on_new"][:40]:
            lines.append(f"  [LEGACY-200 -> NEW-{item['new_status']}] {item['path']}")
        for item in result["new_broken"][:40]:
            srcs = ", ".join(item["sources"][:3])
            lines.append(f"  [NEW-{item['status']}] {item['path']} (from {srcs})")
    else:
        lines.append(
            f"Web check {result['base_url']}: checked {result['checked_total']} URLs "
            f"({result['pages_checked']} pages, {result['assets_checked']} assets), "
            f"{result['broken_count']} broken."
        )
        for item in result["broken"][:60]:
            srcs = ", ".join(item["sources"][:3])
            lines.append(f"  [{item['status']}] {item['path']} ({item['kind']}, from {srcs})")
    return "\n".join(lines)
