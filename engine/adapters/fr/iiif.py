"""Generic IIIF Presentation 2.0/3.0 & Image API adapter for French Archives departementales."""
from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..common import cache

DEFAULT_USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"


class InvalidCanvasError(OSError):
    """A safe diagnostic for a missing or incomplete image."""


@dataclass
class IiifCanvas:
    index: int
    label: str
    image_service_url: Optional[str] = None
    image_url: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    api_version: int = 2


@dataclass
class IiifManifest:
    manifest_url: str
    title: str
    attribution: str = ""
    api_version: int = 2
    canvases: List[IiifCanvas] = field(default_factory=list)


def _extract_label(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        parts = [_extract_label(v) for v in val]
        return " ".join(p for p in parts if p).strip()
    if isinstance(val, dict):
        if "@value" in val:
            return str(val["@value"]).strip()
        for lang in ("fr", "en", "none", "cs"):
            if lang in val:
                return _extract_label(val[lang])
        for v in val.values():
            txt = _extract_label(v)
            if txt:
                return txt
    return str(val).strip()


def _detect_service_version(svc: Dict[str, Any]) -> int:
    typ = str(svc.get("type") or svc.get("@type") or "")
    prof = str(svc.get("profile") or "")
    if "ImageService3" in typ or "level" in prof and "http://iiif.io/api/image/2" not in prof and "iiif.io/api/image/3" in prof:
        return 3
    if "ImageService3" in typ:
        return 3
    return 2


def _extract_service(obj: Any) -> Tuple[Optional[str], int]:
    if not obj:
        return None, 2
    if isinstance(obj, list):
        for item in obj:
            u, v = _extract_service(item)
            if u:
                return u, v
        return None, 2
    if isinstance(obj, dict):
        sid = obj.get("id") or obj.get("@id")
        if sid:
            return str(sid).rstrip("/"), _detect_service_version(obj)
    return None, 2


def parse_manifest(data: Dict[str, Any], manifest_url: str = "") -> IiifManifest:
    """Parse an IIIF Presentation 2.0 or 3.0 manifest JSON dict into IiifManifest."""
    url = manifest_url or str(data.get("id") or data.get("@id") or "")
    title = _extract_label(data.get("label")) or "Untitled IIIF Manifest"
    attribution = _extract_label(data.get("attribution") or data.get("requiredStatement", {}).get("value"))

    canvases: List[IiifCanvas] = []
    # IIIF Presentation 3.0 uses top-level "items"
    if isinstance(data.get("items"), list):
        for idx, cv in enumerate(data["items"], start=1):
            if not isinstance(cv, dict):
                continue
            label = _extract_label(cv.get("label")) or str(idx)
            width = cv.get("width")
            height = cv.get("height")
            svc_url: Optional[str] = None
            svc_ver = 3
            img_url: Optional[str] = None
            for anno_page in cv.get("items") or []:
                for anno in (anno_page.get("items") or []) if isinstance(anno_page, dict) else []:
                    body = anno.get("body") if isinstance(anno, dict) else None
                    if isinstance(body, list) and body:
                        body = body[0]
                    if isinstance(body, dict):
                        img_url = img_url or body.get("id") or body.get("@id")
                        s_u, s_v = _extract_service(body.get("service"))
                        if s_u:
                            svc_url, svc_ver = s_u, s_v
                        width = width or body.get("width")
                        height = height or body.get("height")
            canvases.append(
                IiifCanvas(
                    index=idx,
                    label=label,
                    image_service_url=svc_url,
                    image_url=str(img_url) if img_url else None,
                    width=int(width) if isinstance(width, int) else None,
                    height=int(height) if isinstance(height, int) else None,
                    api_version=svc_ver,
                )
            )
        return IiifManifest(manifest_url=url, title=title, attribution=attribution, api_version=3, canvases=canvases)

    # IIIF Presentation 2.0 uses sequences[0].canvases
    sequences = data.get("sequences") or []
    raw_canvases = sequences[0].get("canvases", []) if sequences and isinstance(sequences[0], dict) else []
    for idx, cv in enumerate(raw_canvases, start=1):
        if not isinstance(cv, dict):
            continue
        label = _extract_label(cv.get("label")) or str(idx)
        width = cv.get("width")
        height = cv.get("height")
        svc_url = None
        svc_ver = 2
        img_url = None
        for img in cv.get("images") or []:
            res = img.get("resource") if isinstance(img, dict) else None
            if isinstance(res, dict):
                img_url = img_url or res.get("@id") or res.get("id")
                s_u, s_v = _extract_service(res.get("service"))
                if s_u:
                    svc_url, svc_ver = s_u, s_v
                width = width or res.get("width")
                height = height or res.get("height")
        canvases.append(
            IiifCanvas(
                index=idx,
                label=label,
                image_service_url=svc_url,
                image_url=str(img_url) if img_url else None,
                width=int(width) if isinstance(width, int) else None,
                height=int(height) if isinstance(height, int) else None,
                api_version=svc_ver,
            )
        )
    return IiifManifest(manifest_url=url, title=title, attribution=attribution, api_version=2, canvases=canvases)


def build_image_url(
    service_url: str,
    *,
    region: str = "full",
    size: str = "full",
    rotation: str = "0",
    quality: str = "default",
    fmt: str = "jpg",
    api_version: int = 2,
) -> str:
    """Build a compliant IIIF Image API 2.0 or 3.0 URL."""
    base = service_url.rstrip("/")
    eff_size = "max" if (api_version >= 3 and size == "full") else size
    return f"{base}/{region}/{eff_size}/{rotation}/{quality}.{fmt}"


def fetch_manifest(url: str, *, timeout: int = 30, user_agent: str = DEFAULT_USER_AGENT) -> IiifManifest:
    """Fetch and parse a remote IIIF manifest JSON."""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_manifest(payload, manifest_url=url)


def download_canvases(
    manifest: IiifManifest,
    out_dir: str,
    *,
    start: int = 1,
    end: Optional[int] = None,
    size: str = "full",
    delay_sec: float = 3.0,
    timeout: int = 45,
    prefix: str = "scan",
    user_agent: str = DEFAULT_USER_AGENT,
) -> List[Dict[str, Any]]:
    """Politely download selected canvases from an IiifManifest with fixed delay between requests."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    last = end if end is not None else len(manifest.canvases)
    selected = [c for c in manifest.canvases if start <= c.index <= last]
    downloaded: List[Dict[str, Any]] = []
    for i, cv in enumerate(selected):
        if cv.image_service_url:
            img_url = build_image_url(cv.image_service_url, size=size, api_version=cv.api_version)
        elif cv.image_url:
            img_url = cv.image_url
        else:
            continue
        dest = out_path / f"{prefix}_{cv.index:04d}.jpg"
        if dest.exists() or dest.is_symlink():
            if not dest.is_file() or not cache.is_complete_file(dest):
                raise InvalidCanvasError(f"Invalid saved image for canvas {cv.index}. Move it aside before resuming.")
        else:
            if i > 0 and delay_sec > 0:
                time.sleep(delay_sec)
            req = urllib.request.Request(img_url, headers={"User-Agent": user_agent})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not cache.is_complete(data):
                raise InvalidCanvasError(f"Expected a complete image for canvas {cv.index}.")
            tmp = tempfile.NamedTemporaryFile(dir=out_path, suffix=".tmp", delete=False)
            try:
                with tmp:
                    tmp.write(data)
                os.replace(tmp.name, dest)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        downloaded.append({
            "index": cv.index,
            "label": cv.label,
            "url": img_url,
            "path": str(dest),
            "bytes": dest.stat().st_size,
        })
    return downloaded


def manifest_to_volume_entry(
    manifest: IiifManifest,
    volume_id: str,
    *,
    archive: str = "Archives departementales",
    place_id: Optional[str] = None,
    kind: str = "civil_registry",
) -> Dict[str, Any]:
    """Convert an IiifManifest into a canonical data/volumes.json entry."""
    entry: Dict[str, Any] = {
        "id": volume_id,
        "archive": archive,
        "title": manifest.title,
        "kind": kind,
        "iiif_manifest_url": manifest.manifest_url,
        "scan_count": len(manifest.canvases),
    }
    if manifest.attribution:
        entry["attribution"] = manifest.attribution
    if place_id:
        entry["place_id"] = place_id
    return entry
