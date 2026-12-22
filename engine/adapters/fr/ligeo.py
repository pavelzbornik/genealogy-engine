"""Generic Ligéo archive portal adapter for French Archives départementales (AD69, AD73, etc.).

Ligéo portals share three HTTP endpoints:
- Search:        https://<host>/search/results?q=<query>
- Record meta:   https://<host>/record/<naan>/<ark>/content
- Visualizer:    https://<host>/visualizer/api?arkName=<ark>&start=<a>&end=<b>&group=0

API quirk: `/visualizer/api` returns a JSON `list` when `start == 0`, but a
string-keyed JSON `dict` (`{"90": {...}, ...}`) when `start > 0`. Views past the
end of a volume carry no `uuid`, and a request that starts past the last view
gets HTTP 400 (treated as end of volume, except at index 0).

Each view item carries `url` (the HTML viewer page, not the scan) and
`location.original` (the full-resolution JPEG); downloads use the latter.

AD69 and AD73 are hosted by Naoned; the module and command keep their older name.
Since 22 December 2026 AD69 and AD73 can answer a script with a JavaScript bot check (HTTP 200). Every fetch here
raises `BotCheck` on it. It records no brake stop, because a check is not a refusal, and no access-layer result,
because the layers (`engine page layers`) start at the page reader, which has not been tried.

Every network request goes through `engine.adapters.common.brake` (which patches
`http.client` and enforces the per-host request spacing in `sources.py`).
"""
from __future__ import annotations

import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"

KNOWN_PORTALS: Dict[str, Dict[str, str]] = {
    "ad69": {
        "host": "archives.rhone.fr",
        "naan": "28729",
        "archive": "Archives départementales du Rhône",
    },
    "ad73": {
        "host": "archives.savoie.fr",
        "archive": "Archives départementales de la Savoie",
    },
}

_ARK_URL_RE = re.compile(r"/ark:/(?P<naan>[^/]+)/(?P<ark>[^/?#]+)")
_RECORD_URL_RE = re.compile(r"/record/(?P<naan>[^/]+)/(?P<ark>[^/?#]+)(?:/content)?")
_TAG_RE = re.compile(r"<[^>]+>")


class BotCheck(RuntimeError):
    """The portal answered with a bot-check page instead of the data."""

    def __init__(self, host: str):
        super().__init__(
            f"{host} answered with a JavaScript bot check instead of the data. Nothing was passed and no stop was "
            f"recorded. Don't send it more script requests (follow-up requests got HTTP 403): run "
            f"`engine page layers {host}` for the way to go on, and tell the user")
        self.host = host


@dataclass
class LigeoView:
    index: int
    uuid: str
    image_url: Optional[str] = None
    label: str = ""
    width: Optional[int] = None
    height: Optional[int] = None
    raw: Dict[str, Any] = field(default_factory=dict)


def resolve_host(host_or_portal: str) -> str:
    """Resolve a portal key (e.g. 'ad69', 'ad73'), host, or URL to a bare lowercase hostname."""
    raw = (host_or_portal or "").strip()
    if not raw:
        raise ValueError("Expected a Ligéo host, portal key (e.g. ad69, ad73), or URL")
    lower = raw.lower()
    if lower in KNOWN_PORTALS:
        return KNOWN_PORTALS[lower]["host"]
    if "://" in raw:
        host = (urllib.parse.urlsplit(raw).hostname or "").lower().rstrip(".")
    else:
        host = raw.split("/", 1)[0].split(":", 1)[0].lower().rstrip(".")
    if not host:
        raise ValueError(f"Could not extract host from {host_or_portal!r}")
    return host


def _portal_key_for_host(host: str) -> str:
    h = host.lower().rstrip(".")
    for key, info in KNOWN_PORTALS.items():
        if info["host"] == h:
            return key
    return h


def parse_ark_url(
    url_or_ark: str,
    *,
    host: Optional[str] = None,
    naan: Optional[str] = None,
) -> Dict[str, str]:
    """Extract {host, naan, ark} from a Ligéo ark/record/visualizer URL or bare ark + --host."""
    raw = (url_or_ark or "").strip()
    if not raw:
        raise ValueError("Expected a Ligéo URL or arkName")

    resolved_host = resolve_host(host) if host else ""
    resolved_naan = (naan or "").strip()
    resolved_ark = ""

    if "://" in raw:
        parts = urllib.parse.urlsplit(raw)
        if not resolved_host:
            resolved_host = (parts.hostname or "").lower().rstrip(".")
        m_ark = _ARK_URL_RE.search(parts.path)
        m_rec = _RECORD_URL_RE.search(parts.path)
        if m_ark:
            resolved_naan = resolved_naan or m_ark.group("naan")
            resolved_ark = m_ark.group("ark")
        elif m_rec:
            resolved_naan = resolved_naan or m_rec.group("naan")
            resolved_ark = m_rec.group("ark")
        else:
            qs = urllib.parse.parse_qs(parts.query)
            if qs.get("arkName"):
                resolved_ark = qs["arkName"][0]
    else:
        resolved_ark = raw

    if not resolved_host:
        raise ValueError(f"Host is required when passing a bare arkName ({raw!r}); pass --host (e.g. ad69, ad73)")
    if not resolved_ark:
        raise ValueError(f"Could not extract arkName from {url_or_ark!r}")

    if not resolved_naan:
        portal_key = _portal_key_for_host(resolved_host)
        resolved_naan = KNOWN_PORTALS.get(portal_key, {}).get("naan", "")

    return {"host": resolved_host, "naan": resolved_naan, "ark": resolved_ark}


def search_url(host_or_portal: str, query: str) -> str:
    """Build a Ligéo search URL (`https://<host>/search/results?q=<query>`)."""
    host = resolve_host(host_or_portal)
    return f"https://{host}/search/results?{urllib.parse.urlencode({'q': query})}"


def record_content_url(host_or_portal: str, naan: str, ark: str) -> str:
    """Build a Ligéo record metadata URL (`https://<host>/record/<naan>/<ark>/content`)."""
    host = resolve_host(host_or_portal)
    if not naan:
        raise ValueError(f"NAAN is required for {host} record content URL (pass --naan or a full /ark:/<naan>/<ark> URL)")
    return f"https://{host}/record/{urllib.parse.quote(naan, safe='')}/{urllib.parse.quote(ark, safe='')}/content"


def visualizer_api_url(
    host_or_portal: str,
    ark: str,
    *,
    start: int = 0,
    end: int = 0,
    group: int = 0,
) -> str:
    """Build a Ligéo visualizer API URL (`https://<host>/visualizer/api?arkName=...`)."""
    if start < 0 or end < start:
        raise ValueError(f"Invalid view range start={start}, end={end}")
    host = resolve_host(host_or_portal)
    qs = urllib.parse.urlencode({"arkName": ark, "start": start, "end": end, "group": group})
    return f"https://{host}/visualizer/api?{qs}"


def _resolve_media_url(raw_url: Optional[str], host: str) -> Optional[str]:
    if not raw_url or not isinstance(raw_url, str):
        return None
    u = raw_url.strip()
    if not u:
        return None
    if u.startswith(("http://", "https://")):
        return u
    if host:
        return f"https://{host}/{u.lstrip('/')}"
    return u


def _extract_view_image_url(item: Dict[str, Any], host: str) -> Optional[str]:
    location = item.get("location")
    if isinstance(location, dict):
        original = location.get("original")
        if isinstance(original, str) and original.strip():
            return _resolve_media_url(original, host)
    # `url` is last: on Ligéo portals it is usually the HTML viewer page, not the image.
    for key in ("image_url", "full_url", "mediaUrl", "src", "tileSource", "url"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return _resolve_media_url(val, host)
    return None


def parse_visualizer_response(
    payload: Any,
    *,
    host: str = "",
    start: int = 0,
) -> List[LigeoView]:
    """Parse Ligéo `/visualizer/api` JSON, normalizing list (`start == 0`) and dict (`start > 0`) shapes."""
    pairs: List[Tuple[int, Dict[str, Any]]] = []
    if isinstance(payload, list):
        for offset, item in enumerate(payload):
            if isinstance(item, dict):
                pairs.append((start + offset, item))
    elif isinstance(payload, dict):
        if "uuid" in payload and not any(k.isdigit() for k in payload):
            pairs.append((start, payload))
        else:
            numeric_keys: List[Tuple[int, str]] = []
            for k in payload:
                try:
                    numeric_keys.append((int(k), k))
                except (TypeError, ValueError):
                    continue
            for idx, k in sorted(numeric_keys):
                item = payload[k]
                if isinstance(item, dict):
                    pairs.append((idx, item))
    else:
        raise ValueError(f"Unexpected Ligéo visualizer payload type: {type(payload).__name__}")

    views: List[LigeoView] = []
    for idx, item in pairs:
        uid = str(item.get("uuid") or "").strip()
        if not uid:
            continue
        width = item.get("width")
        height = item.get("height")
        views.append(
            LigeoView(
                index=idx,
                uuid=uid,
                image_url=_extract_view_image_url(item, host),
                label=str(item.get("label") or item.get("title") or f"Vue {idx + 1}").strip(),
                width=int(width) if isinstance(width, int) else None,
                height=int(height) if isinstance(height, int) else None,
                raw=dict(item),
            )
        )
    return views


def _strip_html(snippet: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", snippet)).split())


def parse_record_content(payload: Union[str, bytes, Dict[str, Any]]) -> Dict[str, Any]:
    """Parse a `/record/<naan>/<ark>/content` response (JSON dict or HTML fragment)."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        stripped = payload.strip()
        if stripped.startswith("{"):
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                pass
    if isinstance(payload, dict):
        return {
            "title": str(payload.get("title") or payload.get("label") or "").strip(),
            "cote": str(payload.get("cote") or payload.get("reference") or payload.get("unitid") or "").strip(),
            "dates": str(payload.get("dates") or payload.get("unitdate") or "").strip(),
            "raw": payload,
        }
    text = _strip_html(str(payload))
    m_h1 = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", str(payload), re.I | re.S)
    title = _strip_html(m_h1.group(1)) if m_h1 else (text[:120] if text else "")
    m_cote = re.search(r"class=['\"][^'\"]*cote[^'\"]*['\"][^>]*>(.*?)</", str(payload), re.I | re.S)
    cote = _strip_html(m_cote.group(1)) if m_cote else ""
    return {"title": title, "cote": cote, "dates": "", "text": text}


def _fetch_bytes(
    url: str,
    *,
    accept: str = "*/*",
    timeout: int = 30,
    user_agent: str = DEFAULT_USER_AGENT,
) -> bytes:
    """Fetch raw bytes routed through the shared per-host brake."""
    from ..common import brake  # noqa: F401 - patches http.client with the shared brake

    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


FetchFn = Callable[..., bytes]


def _get(fetch_bytes: Optional[FetchFn], url: str, *, accept: str, timeout: int) -> bytes:
    """Fetch `url` and raise BotCheck when the answer is a bot-check page."""
    from ..common import page_reader

    raw = (fetch_bytes or _fetch_bytes)(url, accept=accept, timeout=timeout)
    if page_reader.bot_check(raw):
        raise BotCheck(urllib.parse.urlsplit(url).hostname or "")
    return raw


def fetch_search(
    host_or_portal: str,
    query: str,
    *,
    timeout: int = 30,
    fetch_bytes: Optional[FetchFn] = None,
) -> Dict[str, Any]:
    """Fetch a Ligéo search results page through the shared brake."""
    url = search_url(host_or_portal, query)
    raw = _get(fetch_bytes, url, accept="text/html,application/json", timeout=timeout)
    text = raw.decode("utf-8", errors="replace")
    return {"url": url, "host": resolve_host(host_or_portal), "bytes": len(raw), "text": _strip_html(text)[:4000]}


def fetch_record_content(
    host_or_portal: str,
    naan: str,
    ark: str,
    *,
    timeout: int = 30,
    fetch_bytes: Optional[FetchFn] = None,
) -> Dict[str, Any]:
    """Fetch and parse `/record/<naan>/<ark>/content` through the shared brake."""
    url = record_content_url(host_or_portal, naan, ark)
    raw = _get(fetch_bytes, url, accept="application/json,text/html", timeout=timeout)
    parsed = parse_record_content(raw)
    parsed["url"] = url
    parsed["host"] = resolve_host(host_or_portal)
    parsed["ark"] = ark
    parsed["naan"] = naan
    return parsed


def fetch_visualizer_views(
    host_or_portal: str,
    ark: str,
    *,
    start: int = 0,
    end: int = 0,
    group: int = 0,
    timeout: int = 30,
    fetch_bytes: Optional[FetchFn] = None,
) -> List[LigeoView]:
    """Fetch and parse Ligéo visualizer views (0-based inclusive `[start, end]`) through the shared brake."""
    host = resolve_host(host_or_portal)
    url = visualizer_api_url(host, ark, start=start, end=end, group=group)
    raw = _get(fetch_bytes, url, accept="application/json", timeout=timeout)
    payload = json.loads(raw.decode("utf-8"))
    return parse_visualizer_response(payload, host=host, start=start)


_JPEG_MAGIC = b"\xff\xd8\xff"


def _fetch_views_to_volume_end(
    host_or_portal: str,
    ark: str,
    *,
    start: int,
    end: int,
    group: int,
    timeout: int,
    fetch_bytes: FetchFn,
) -> List[LigeoView]:
    """Fetch views `[start, end]`, stopping at the volume's end when the portal answers HTTP 400.

    When the whole range gets a 400, single-index probes find the last view by binary search
    (about log2(n) requests), then one request fetches `[start, last]`. A 400 at index 0 means
    a bad ark rather than an empty volume, so it is raised.
    """
    def one(a: int, b: int) -> List[LigeoView]:
        return fetch_visualizer_views(
            host_or_portal, ark, start=a, end=b, group=group, timeout=timeout, fetch_bytes=fetch_bytes
        )

    def exists(idx: int) -> bool:
        try:
            one(idx, idx)
        except urllib.error.HTTPError as exc:
            if exc.code != 400 or idx == 0:
                raise
            return False
        return True

    try:
        return one(start, end)
    except urllib.error.HTTPError as exc:
        if exc.code != 400 or start == 0 and end == 0:
            raise
    if not exists(start):
        return []
    lo, hi = start, end  # view `lo` exists; the range up to `hi` failed
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if exists(mid):
            lo = mid
        else:
            hi = mid
    return one(start, lo)


def download_views(
    host_or_portal: str,
    ark: str,
    out_dir: str,
    *,
    start: int = 0,
    end: int = 0,
    group: int = 0,
    prefix: str = "vue",
    timeout: int = 45,
    fetch_bytes: Optional[FetchFn] = None,
) -> List[Dict[str, Any]]:
    """Fetch visualizer metadata and download each view image through the shared brake."""
    fn = fetch_bytes or _fetch_bytes
    views = _fetch_views_to_volume_end(
        host_or_portal, ark, start=start, end=end, group=group, timeout=timeout, fetch_bytes=fn
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    downloaded: List[Dict[str, Any]] = []
    for vw in views:
        if not vw.image_url:
            continue
        dest = out_path / f"{prefix}_{vw.index + 1:04d}.jpg"
        if not dest.exists():
            data = _get(fn, vw.image_url, accept="image/jpeg,image/*", timeout=timeout)
            if not data.startswith(_JPEG_MAGIC):
                raise ValueError(
                    f"View {vw.index + 1} at {vw.image_url} is not a JPEG "
                    f"(starts with {data[:16]!r}); nothing written"
                )
            tmp = dest.with_suffix(".jpg.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
        downloaded.append(
            {
                "index": vw.index,
                "view_number": vw.index + 1,
                "uuid": vw.uuid,
                "label": vw.label,
                "url": vw.image_url,
                "path": str(dest),
                "bytes": dest.stat().st_size,
            }
        )
    return downloaded


def volume_entry(
    host_or_portal: str,
    ark: str,
    volume_id: str,
    *,
    naan: str = "",
    title: str = "",
    cote: str = "",
    archive: str = "",
    place_id: Optional[str] = None,
    kind: str = "cadastre",
    scan_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a canonical `data/volumes.json` entry for a Ligéo volume."""
    host = resolve_host(host_or_portal)
    portal = _portal_key_for_host(host)
    info = KNOWN_PORTALS.get(portal, {})
    eff_naan = naan or info.get("naan", "")
    url = (
        f"https://{host}/ark:/{eff_naan}/{ark}"
        if eff_naan
        else visualizer_api_url(host, ark, start=0, end=0, group=0)
    )
    entry: Dict[str, Any] = {
        "id": volume_id,
        "archive": archive or info.get("archive", "Archives départementales"),
        "portal": portal,
        "title": title or volume_id,
        "kind": kind,
        "url": url,
        "ark": ark,
    }
    if cote:
        entry["cote"] = cote
    if place_id:
        entry["place_id"] = place_id
    if scan_count is not None:
        entry["scan_count"] = scan_count
    return entry
