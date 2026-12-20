"""Arkothèque viewers used by several Archives départementales (e.g. AD38 Isère).

These portals answer scripted HTTP clients with a JavaScript cookie check, so the engine
does not fetch from them directly. Instead it generates a small script to run inside an
already open browser tab on the viewer page (for example through an agent's preview
browser). The script reads the volume's image list and downloads full-size views one at a
time, at least 3 s apart, as `<prefix>-vue-N.jpg`. `collect_arko_downloads` then takes the
browser's download list (file name and saved path of each download) and copies the
matching files into a scan folder as `vue-N.jpg`.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union
from urllib.parse import urlsplit

MIN_DELAY_SEC = 3.0
# The T3 preview browser keeps only its 20 most recent downloads; collect after each batch.
MAX_BATCH = 20
# AD38 blocked sessions after about 150 views in 20 minutes. Batches are paced by volume as well as
# by gap through the shared brake budget (brake.BROWSER_LIMITS); list a new Arkothèque portal in both
# LIMITS and BROWSER_LIMITS, in the "arkotheque" source group, before downloading from it (reserve_batch refuses it
# otherwise).

_VIEWER_RE = re.compile(
    r"/_recherche-api/visionneuse-infos/(?P<moteur>[\w-]+)/(?P<fiche>[\w-]+)/(?P<field>[\w-]+)/image/(?P<image>\d+)"
)


def parse_arko_viewer_url(url: str) -> Dict[str, Union[str, int]]:
    """Split an Arkothèque viewer URL (as stored in volumes.json) into its parts."""
    match = _VIEWER_RE.search(url)
    if not match:
        raise ValueError(f"Not an Arkothèque viewer URL: {url}")
    parts = urlsplit(url)
    return {
        "origin": f"{parts.scheme}://{parts.netloc}",
        "moteur": match["moteur"],
        "fiche": match["fiche"],
        "field": match["field"],
        "image_id": int(match["image"]),
        "infos_path": match.group(0),
    }


def parse_view_ranges(spec: str) -> List[int]:
    """Parse "97-99,110" into a sorted list of unique 1-based view numbers."""
    views = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, hi = (int(x) for x in chunk.split("-", 1))
        else:
            lo = hi = int(chunk)
        if lo < 1 or hi < lo:
            raise ValueError(f"Invalid view range: {chunk}")
        views.update(range(lo, hi + 1))
    if not views:
        raise ValueError("No views given")
    return sorted(views)


def arko_downloader_js(url: str, views: Iterable[int], prefix: str, delay_sec: float = MIN_DELAY_SEC) -> str:
    """Return a script that downloads the given views from the viewer page it runs on.

    It returns at once; progress is kept in `window.__arkoDl` (see `arko_status_js`).
    """
    parsed = parse_arko_viewer_url(url)
    views = list(views)
    if not views or len(views) > MAX_BATCH:
        raise ValueError(f"Give 1 to {MAX_BATCH} views per batch, then collect them before the next batch")
    delay_ms = int(max(delay_sec, MIN_DELAY_SEC) * 1000)
    cfg = json.dumps({
        "infos": parsed["infos_path"],
        "views": views,
        "prefix": prefix,
        "delay": delay_ms,
    })
    return (
        "(()=>{const c=" + cfg + ";const o=window.__arkoDl;"
        "if(o&&!o.done)return 'already running: wait for done and collect before the next batch';"
        "const s=window.__arkoDl={done:false,results:[],error:null};"
        "(async()=>{try{const r=await fetch(c.infos);"
        "if(!r.ok)throw new Error('BLOCKED? infos HTTP '+r.status+' - stop all access to this portal, run fr arko stop, do not retry, tell the user');"
        "const medias=(await r.json()).medias[0].sources;"
        "for(const v of c.views){const m=medias[v-1];if(!m){s.results.push(v+':none');continue}"
        "const i=await fetch(m.src+'/full/full/0/default.jpg');"
        "if(!i.ok||!(i.headers.get('content-type')||'').includes('image')){const x=await i.text();"
        "const blk=i.status===403||x.length===654||x.includes('Attack detected')||x.includes('request has been blocked');"
        "s.error=(blk?'BLOCKED':'ERROR')+' at view '+v+': HTTP '+i.status+"
        "' - stop all access to this portal, run fr arko stop, do not retry, tell the user';break}"
        "const b=await i.blob();if(b.size===654){s.error='BLOCKED at view '+v+' (654-byte block page) - '+"
        "'stop all access to this portal, run fr arko stop, do not retry, tell the user';break}const u=URL.createObjectURL(b);const a=document.createElement('a');a.href=u;"
        "a.download=c.prefix+'-vue-'+v+'.jpg';a.click();s.results.push(v+':'+b.size);"
        "await new Promise(t=>setTimeout(t,c.delay));URL.revokeObjectURL(u)}}"
        "catch(e){const m=String(e);s.error=m.startsWith('Error: BLOCKED')?m.slice(7):'ERROR '+m}s.done=true})();"
        "return 'started '+c.views.length+' views'})()"
    )


def arko_status_js() -> str:
    """Script that reports downloader progress as text: 'done|running <pairs> [error]'."""
    return (
        "(()=>{const s=window.__arkoDl;if(!s)return 'none';"
        "return (s.done?'done':'running')+' '+s.results.join(' ')+(s.error?' '+s.error:'')})()"
    )


def reserve_batch(host: str, count: int, now: Optional[float] = None) -> None:
    """Deprecated compatibility wrapper over `access.take` for older scripts.

    Raises brake.Stopped (exit 3) while the portal is stopped, and ValueError within the
    portal's pause after the previous batch or when the batch would pass its hourly budget.
    """
    import warnings
    from ..common import access, brake, sources

    warnings.warn("arko.reserve_batch is deprecated; use engine.adapters.common.access.take/done", DeprecationWarning, stacklevel=2)
    group, _ = brake._site_group(host)
    if not group:
        return
    src = sources.source_for(host)
    if src is None or src.browser is None:
        per_hour, pause = brake.BROWSER_LIMITS["arkotheque"]
        raise ValueError(f"{group}: add this Arkothèque portal to sources.py / BROWSER_LIMITS ({per_hour} views "
                         f"per hour, {pause} s between batches, like AD38) before downloading from it")
    res = access.take(src.name, count=count, owner="arko", wait=0, now=now)
    if isinstance(res, access.Grant):
        access.done(res.ticket, used=count, now=now)
        return
    access.done(res.ticket, now=now)
    st = access.status(src.name, now=now)[0]
    t_now = time.time() if now is None else now
    if st["last_batch_end"] and t_now < st["last_batch_end"] + src.browser.batch_pause:
        raise ValueError(f"{group}: pause between batches; next batch about {brake._fmt_time(res.estimated_at)}")
    if st["items_last_hour"] + count > src.browser.per_hour:
        raise ValueError(f"{group}: at most {src.browser.per_hour} views per hour; next batch about {brake._fmt_time(res.estimated_at)}")
    raise ValueError(f"{group}: pause between batches; next batch about {brake._fmt_time(res.estimated_at)}")


def stop_portal(host: str, reason: str) -> None:
    """Record a brake stop for the portal, so every process on the machine halts (raises SystemExit 3)."""
    from ..common import access

    access.block(host, reason)


def parse_status_sizes(status: str) -> Dict[int, int]:
    """Read the "view:size" pairs from a status line ("done 97:1079897 98:none …")."""
    sizes = {}
    for token in status.split():
        view, sep, size = token.partition(":")
        if sep and view.isdigit() and size.isdigit():
            sizes[int(view)] = int(size)
    return sizes


def collect_arko_downloads(
    downloads: Sequence[Dict[str, Any]], dest: Union[str, Path], prefix: str, views: Iterable[int],
    expected_sizes: Optional[Dict[int, int]] = None,
) -> Dict[str, List[int]]:
    """Copy `<prefix>-vue-N.jpg` downloads into `dest/vue-N.jpg` for the wanted views.

    `downloads` is the browser's download list: dicts with `fileName`, `path` and
    optionally `completedAt`. When a name appears more than once, the latest download
    wins. Nothing is deleted. Views without a matching, existing file are `missing`.
    With `expected_sizes` (from the status line, i.e. the bytes the server sent), a file
    of another size is not copied and its view is listed under `size_mismatch`.
    """
    name_re = re.compile(re.escape(prefix) + r"-vue-(\d+)\.jpg")
    candidates: Dict[int, List[Dict[str, Any]]] = {}
    for item in downloads:
        match = name_re.fullmatch(str(item.get("fileName", "")))
        if match:
            candidates.setdefault(int(match.group(1)), []).append(item)
    latest: Dict[int, Dict[str, Any]] = {}
    for view, items in candidates.items():
        # Latest download wins: by completedAt when every duplicate has one, else by list order.
        if all(i.get("completedAt") for i in items):
            latest[view] = max(enumerate(items), key=lambda e: (str(e[1]["completedAt"]), e[0]))[1]
        else:
            latest[view] = items[-1]
    out = Path(dest)
    copied, missing, mismatch = [], [], []
    for view in views:
        item = latest.get(view)
        src = Path(str(item["path"])) if item else None
        if src is None or not src.is_file():
            missing.append(view)
            continue
        if expected_sizes is not None and src.stat().st_size != expected_sizes.get(view):
            mismatch.append(view)
            continue
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out / f"vue-{view}.jpg")
        copied.append(view)
    res: Dict[str, List[int]] = {"copied": copied, "missing": missing}
    if expected_sizes is not None:
        res["size_mismatch"] = mismatch
    return res
