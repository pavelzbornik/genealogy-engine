"""FamilySearch microfilm images as a fallback for French departmental registers.

FamilySearch filmed many French parish and civil registers (for Isère, collection
"France, Isère, parish and civil registration, 1540-1900"). When an archive portal is blocked
or has no scans online, a signed-in FamilySearch account in a browser tab can read the same
registers. FamilySearch refuses scripts (brake bans the domain), so the engine never fetches
from it. Like `arko`, it prints scripts to run in an open browser tab:

1. `film_list_js` runs on a www.familysearch.org tab and returns the image ark id of each
   wanted frame of a film (DGS number), from the site's own film-data call.
2. `downloader_js` runs on a tab showing one full image (`dist.jpg` on the image host), so the
   other images are fetched same-origin, one at a time, at least 4 s apart.
3. `collect_frames` files the downloads by the COM marker FamilySearch writes into each JPEG
   ("film 8728734, frame 01200"), so the browser's opaque download names don't matter.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

HOST = "familysearch.org"            # brake group shared by every FamilySearch host
IMAGE_ORIGIN = "https://sg30p0.familysearch.org"
MIN_DELAY_SEC = 4.0
MAX_BATCH = 20                       # the T3 preview browser keeps only its 20 most recent downloads
MAX_FRAMES_PER_HOUR = 120            # no block seen yet; stay well below what a reader could page through
BATCH_PAUSE_SEC = 120                # least pause between batches; a slow batch keeps the next one out until it ends
BATCH_MARGIN_SEC = 30

_ARK_RE = re.compile(r"(3:1:[A-Z0-9-]+)")
_COM_RE = re.compile(rb"film\s+(\d+),\s*frame\s+(\d+)", re.I)


def normalize_dgs(value: str) -> str:
    """Return a DGS film number as the 9-digit string the film-data call expects."""
    digits = re.sub(r"^\s*DGS\s*", "", str(value), flags=re.I).strip()
    if not digits.isdigit() or len(digits) > 9:
        raise ValueError(f"Not a DGS number: {value!r}")
    return digits.zfill(9)


def ark_id(value: str) -> str:
    """Return the image id ("3:1:...") from an ark URL or the id itself."""
    match = _ARK_RE.search(str(value))
    if not match:
        raise ValueError(f"No FamilySearch image id (3:1:...) in {value!r}")
    return match.group(1)


def image_url(ark: str) -> str:
    """Full-size greyscale image of a frame (about 3200x2500 px)."""
    return f"{IMAGE_ORIGIN}/service/records/storage/deepzoomcloud/dz/v1/{ark_id(ark)}/dist.jpg"


def film_list_js(dgs: str, frames: Iterable[int]) -> str:
    """Script for a www.familysearch.org tab: returns JSON {dgs, total, frames: {frame: ark id}, unresolved}."""
    cfg = json.dumps({
        "body": {"type": "film-data", "args": {"dgsNum": normalize_dgs(dgs), "state": {"i": "0"}, "locale": "en"}},
        "frames": sorted(set(int(f) for f in frames)),
    })
    return (
        "(async()=>{const c=" + cfg + ";"
        "if(location.hostname!=='www.familysearch.org')return 'run this on a www.familysearch.org tab (signed in)';"
        "const r=await fetch('/search/filmdatainfo/film-data',{method:'POST',credentials:'include',"
        "headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify(c.body)});"
        "if(!r.ok)return 'ERROR film-data HTTP '+r.status+(r.status===401||r.status===403?' - sign in to FamilySearch first':'');"
        "const d=await r.json();const imgs=d.images||[];"
        "if(!imgs.length)return 'ERROR no images in film-data; keys: '+Object.keys(d).join(',');"
        "const out={dgs:c.body.args.dgsNum,total:imgs.length,frames:{},unresolved:[]};"
        "for(const f of c.frames){const u=imgs[f-1];const m=u&&(typeof u==='string'?u:JSON.stringify(u)).match(/3:1:[A-Z0-9-]+/);"
        "if(m)out.frames[f]=m[0];else out.unresolved.push(f)}"
        "return JSON.stringify(out)})()"
    )


def downloader_js(frames: Dict[str, str], wanted: Sequence[int], prefix: str, delay_sec: float = 5.0) -> str:
    """Script for a tab showing one dist.jpg: downloads the wanted frames as `<prefix>-f<N>.jpg`.

    `frames` maps frame numbers to ark ids (the `frames` object from `film_list_js`). The script
    returns at once; `status_js` reports progress.
    """
    wanted = list(wanted)
    if not wanted or len(wanted) > MAX_BATCH:
        raise ValueError(f"Give 1 to {MAX_BATCH} frames per batch, then collect them before the next batch")
    lookup = {int(k): ark_id(v) for k, v in frames.items()}
    absent = [f for f in wanted if f not in lookup]
    if absent:
        raise ValueError(f"Frames not in the frame list: {', '.join(map(str, absent))}; run list-js for frames you haven't "
                         "listed yet (a frame under `unresolved` has no image id in the film data)")
    cfg = json.dumps({
        "origin": IMAGE_ORIGIN,
        "items": [[f, lookup[f]] for f in wanted],
        "prefix": prefix,
        "delay": int(max(delay_sec, MIN_DELAY_SEC) * 1000),
    })
    stop = " - stop, run fr fsfilm stop, do not retry, tell the user"
    signin = " - sign in to FamilySearch in this browser, then start a new batch once brake allows it (no brake stop)"
    return (
        "(()=>{const c=" + cfg + ";"
        "if(location.origin!==c.origin)return 'open one dist.jpg on '+c.origin+' in this tab first (fr fsfilm js prints its URL)';"
        "const o=window.__fsDl;if(o&&!o.done)return 'already running: wait for done and collect before the next batch';"
        "const s=window.__fsDl={done:false,results:[],error:null};"
        "(async()=>{try{for(const [f,id] of c.items){"
        "const i=await fetch('/service/records/storage/deepzoomcloud/dz/v1/'+id+'/dist.jpg',{credentials:'include'});"
        "if(!i.ok||!(i.headers.get('content-type')||'').includes('image')){"
        "if(i.status===401){s.error='SIGNED OUT at frame '+f+': HTTP 401" + signin + "';break}"
        "s.error=((i.status===403||i.status===429)?'BLOCKED':'ERROR')+' at frame '+f+': HTTP '+i.status+'" + stop + "';break}"
        "const b=await i.blob();const u=URL.createObjectURL(b);const a=document.createElement('a');a.href=u;"
        "a.download=c.prefix+'-f'+f+'.jpg';a.click();s.results.push(f+':'+b.size);"
        "await new Promise(t=>setTimeout(t,c.delay));URL.revokeObjectURL(u)}}"
        "catch(e){s.error='ERROR '+String(e)}s.done=true})();"
        "return 'started '+c.items.length+' frames'})()"
    )


def status_js() -> str:
    """Script that reports downloader progress as text: 'done|running <frame:size ...> [error]'."""
    return (
        "(()=>{const s=window.__fsDl;if(!s)return 'none';"
        "return (s.done?'done':'running')+' '+s.results.join(' ')+(s.error?' '+s.error:'')})()"
    )


def _stopped(st: Dict[str, Any], group: str, t: float) -> Optional[Dict[str, Any]]:
    from ..common import brake

    return st if st.get("stop", 0) > t else brake._stop_elsewhere(group, t)


def check_not_stopped(now: Optional[float] = None) -> None:
    """Raise ValueError while brake has FamilySearch stopped."""
    from ..common import brake

    group, _ = brake._site_group(HOST)
    t = time.time() if now is None else now
    stopped = _stopped(brake._load(brake._state_path(group)), group, t)
    if stopped:
        raise ValueError(f"{group} is stopped until {brake._fmt_time(stopped['stop'])} ({stopped.get('duvod', '')}); "
                         "do other work and tell the user")


def reserve_batch(count: int, delay_sec: float = MIN_DELAY_SEC, now: Optional[float] = None) -> None:
    """Book `count` frames in the machine-wide brake state, or raise ValueError.

    Refuses while FamilySearch is stopped, before the previous batch has had time to finish
    (at least BATCH_PAUSE_SEC), and when the batch would pass MAX_FRAMES_PER_HOUR in the last
    hour, for all threads together.
    """
    from ..common import brake

    group, _ = brake._site_group(HOST)
    path = brake._state_path(group)
    t = time.time() if now is None else now
    with brake._FileLock(path + ".lock"):
        st = brake._load(path)
        stopped = _stopped(st, group, t)
        if stopped:
            raise ValueError(f"{group} is stopped until {brake._fmt_time(stopped['stop'])} ({stopped.get('duvod', '')}); "
                             "do other work and tell the user")
        next_at = st.get("fsfilm_next_batch", 0)
        if t < next_at:
            raise ValueError(f"{group}: pause between batches; next batch from {brake._fmt_time(next_at)}")
        recent = [x for x in st.get("fsfilm_frames", []) if x > t - 3600]
        if len(recent) + count > MAX_FRAMES_PER_HOUR:
            free_at = sorted(recent)[len(recent) + count - MAX_FRAMES_PER_HOUR - 1] + 3600
            raise ValueError(f"{group}: at most {MAX_FRAMES_PER_HOUR} frames per hour; "
                             f"{count} more frames from {brake._fmt_time(free_at)}")
        st["fsfilm_frames"] = recent + [t] * count
        duration = count * max(delay_sec, MIN_DELAY_SEC) + BATCH_MARGIN_SEC
        st["fsfilm_next_batch"] = t + max(BATCH_PAUSE_SEC, duration)
        brake._save(path, st)


def stop(reason: str) -> None:
    """Record a brake stop for FamilySearch, so every process on the machine halts (raises SystemExit 3)."""
    from ..common import brake

    brake.stop_site(HOST, reason)


def read_film_frame(data: bytes) -> Optional[Tuple[int, int]]:
    """Return (film, frame) from the JPEG COM marker FamilySearch writes, or None."""
    if not data.startswith(b"\xff\xd8"):
        return None
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker == 0xDA:          # start of scan: no more header segments
            break
        length = int.from_bytes(data[pos + 2:pos + 4], "big")
        if marker == 0xFE:
            match = _COM_RE.search(data[pos + 4:pos + 2 + length])
            if match:
                return int(match.group(1)), int(match.group(2))
        pos += 2 + length
    return None


def collect_frames(
    downloads: Union[Sequence[Dict[str, Any]], str, Path], dest: Union[str, Path],
    film: Optional[str] = None, frames: Optional[Iterable[int]] = None,
) -> Dict[str, List[Any]]:
    """Copy downloaded frames into `dest/film<F>-frame<NNNNN>.jpg`, named from their COM marker.

    `downloads` is the browser's download list (dicts with `path`) or a folder. Later entries
    win when a frame appears twice. Nothing is deleted. With `film`, other films are listed
    under `other_film` and `copied` holds frame numbers; without it, `copied` holds file names.
    With `frames`, only those frames are copied and `missing` lists the ones not found.
    Files without a marker (a block page, another image) are listed under `not_a_frame`, and
    files without the JPEG end marker (a download cut off) under `truncated`.
    """
    if isinstance(downloads, (str, Path)):
        paths = sorted((p for p in Path(downloads).iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime)
    else:
        paths = [Path(str(item.get("path", ""))) for item in downloads]
    want_film = int(normalize_dgs(film)) if film else None
    found: Dict[Tuple[int, int], Path] = {}
    wanted = set(frames) if frames is not None else None
    other, not_frame, truncated = [], [], []
    for src in paths:
        if not src.is_file():
            continue
        data = src.read_bytes()
        key = read_film_frame(data)
        if key is None:
            not_frame.append(src.name)
        elif want_film is not None and key[0] != want_film:
            other.append(src.name)
        elif wanted is not None and key[1] not in wanted:
            continue
        elif not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
            truncated.append(src.name)
        else:
            found[key] = src
    out = Path(dest)
    copied: List[Any] = []
    for (f_film, frame), src in sorted(found.items()):
        out.mkdir(parents=True, exist_ok=True)
        name = f"film{f_film}-frame{frame:05d}.jpg"
        shutil.copyfile(src, out / name)
        copied.append(frame if want_film is not None else name)
    got = {frame for (_, frame) in found}
    missing = [f for f in (frames or []) if f not in got]
    return {"copied": copied, "missing": missing, "other_film": other, "not_a_frame": not_frame, "truncated": truncated}
