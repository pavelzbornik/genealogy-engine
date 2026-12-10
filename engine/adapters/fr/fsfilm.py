"""FamilySearch microfilm helpers for French departmental registers (view-only).

FamilySearch filmed many French parish and civil registers (for Isère, collection
"France, Isère, parish and civil registration, 1540-1900"). FamilySearch refuses
scripts (brake bans the domain) and its terms of use prohibit bulk downloading or
scraping, so frames are read one by one in the signed-in browser viewer under an
`engine access` viewing lease (`access take familysearch` / `access next` / `access done`).

This module provides only:
1. `film_list_js`: a single film-data lookup on a signed-in www.familysearch.org tab
   to map frame numbers of a DGS film to their image ark ids.
2. `collect_frames`: files manually saved frames by the COM marker FamilySearch writes
   into each JPEG ("film 8728734, frame 01200").
3. `stop`: records a FamilySearch refusal in `access` / `brake` (exit 3).
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, NoReturn, Optional, Sequence, Tuple, Union

HOST = "familysearch.org"            # brake group shared by every FamilySearch host
IMAGE_ORIGIN = "https://sg30p0.familysearch.org"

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


def _stopped(st: Dict[str, Any], group: str, t: float) -> Optional[Dict[str, Any]]:
    from ..common import brake

    return st if st.get("stop", 0) > t else brake._stop_elsewhere(group, t)


def check_not_stopped(now: Optional[float] = None) -> None:
    """Raise brake.Stopped (exit 3) while brake has FamilySearch stopped."""
    from ..common import brake

    group, _ = brake._site_group(HOST)
    t = time.time() if now is None else now
    stopped = _stopped(brake._load(brake._state_path(group)), group, t)
    if stopped:
        brake._announce(group, stopped)
        raise brake.Stopped(brake.EXIT_CODE)


def stop(reason: str) -> NoReturn:
    """Record a brake stop for FamilySearch, so every process on the machine halts (raises SystemExit 3)."""
    from ..common import access

    access.block(HOST, reason)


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
    """Copy manually saved frames into `dest/film<F>-frame<NNNNN>.jpg`, named from their COM marker.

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
