"""Arkothèque viewers used by several Archives départementales (e.g. AD38 Isère).

These portals answer scripted HTTP clients with a JavaScript cookie check, so the engine
does not fetch from them directly. Instead it generates a small script to run inside an
already open browser tab on the viewer page (for example through an agent's preview
browser). The script reads the volume's image list, downloads full-size views one at a
time with a delay of at least 3 s, and records "view:size" pairs. `collect_arko_downloads`
then copies the downloaded files, which browsers save under opaque names, into a scan
folder as `vue-N.jpg` by matching byte sizes.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Dict, Iterable, List, Union
from urllib.parse import urlsplit

MIN_DELAY_SEC = 3.0
# The T3 preview browser keeps only its 20 most recent downloads; collect after each batch.
MAX_BATCH = 20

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
        "(async()=>{try{const r=await fetch(c.infos);if(!r.ok)throw new Error('infos '+r.status);"
        "const medias=(await r.json()).medias[0].sources;"
        "for(const v of c.views){const m=medias[v-1];if(!m){s.results.push(v+':none');continue}"
        "const i=await fetch(m.src+'/full/full/0/default.jpg');"
        "if(!i.ok||!(i.headers.get('content-type')||'').includes('image')){s.error='view '+v+': HTTP '+i.status;break}"
        "const b=await i.blob();const u=URL.createObjectURL(b);const a=document.createElement('a');a.href=u;"
        "a.download=c.prefix+'-vue-'+v+'.jpg';a.click();s.results.push(v+':'+b.size);"
        "await new Promise(t=>setTimeout(t,c.delay));URL.revokeObjectURL(u)}}"
        "catch(e){s.error=String(e)}s.done=true})();"
        "return 'started '+c.views.length+' views'})()"
    )


def arko_status_js() -> str:
    """Script that reports downloader progress as text: 'done|running <pairs> [error]'."""
    return (
        "(()=>{const s=window.__arkoDl;if(!s)return 'none';"
        "return (s.done?'done':'running')+' '+s.results.join(' ')+(s.error?' ERROR '+s.error:'')})()"
    )


def collect_arko_downloads(download_dir: Union[str, Path], dest: Union[str, Path], pairs: str) -> Dict[str, List[int]]:
    """Copy downloaded views into `dest/vue-N.jpg`, matching "view:size" pairs by byte size.

    A size that matches several downloaded files, or that several views share, is
    ambiguous: nothing is copied for it, and the clashing files are listed in
    `ambiguous_files` so they can be deleted before the views are downloaded again. Views the downloader marked unavailable
    (`N:none`) or whose file is gone are reported as missing.
    """
    parsed = []
    for pair in pairs.replace(",", " ").split():
        view, _, size = pair.partition(":")
        if not view.isdigit() or not (size.isdigit() or size == "none"):
            raise ValueError(f"Malformed view:size pair: {pair}")
        parsed.append((int(view), int(size) if size.isdigit() else None))
    src, out = Path(download_dir), Path(dest)
    files_by_size: Dict[int, List[Path]] = {}
    for p in src.iterdir():
        if p.is_file():
            files_by_size.setdefault(p.stat().st_size, []).append(p)
    wanted_sizes = [size for _, size in parsed if size is not None]
    copied, missing, ambiguous = [], [], []
    stale: List[str] = []
    for view, size in parsed:
        matches = files_by_size.get(size, []) if size is not None else []
        if not matches:
            missing.append(view)
        elif len(matches) > 1 or wanted_sizes.count(size) > 1:
            ambiguous.append(view)
            stale.extend(str(m) for m in matches if str(m) not in stale)
        else:
            out.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(matches[0], out / f"vue-{view}.jpg")
            copied.append(view)
    res: Dict[str, List] = {"copied": copied, "missing": missing, "ambiguous": ambiguous}
    if stale:
        # Delete these, then download the ambiguous views again in a batch of their own.
        res["ambiguous_files"] = sorted(stale)
    return res
