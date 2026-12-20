"""Page count and trim size of a PDF, read with the standard library.

Layout facts come from the files the engine actually rendered, never from an estimate. WeasyPrint keeps its page
tree in Flate-compressed object streams, so streams are inflated before searching. The largest /Count of a
/Type /Pages dictionary is the document's page count. The first /MediaBox and /TrimBox give the sheet and trim
sizes in millimetres, rounded to 0.1 mm. Without a /TrimBox the trim is the sheet.
"""
from __future__ import annotations

import re
import zlib
from typing import Dict, List, Optional, Union

_STREAM = re.compile(rb"stream\r?\n")
_DICT = re.compile(rb"<<(?:(?!<<|>>).)*?>>", re.S)
_PAGES = re.compile(rb"/Type\s*/Pages\b")
_COUNT = re.compile(rb"/Count\s+(\d+)")
_BOX = r"/{}\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]"
_MEDIA = re.compile(_BOX.format("MediaBox").encode())
_TRIM = re.compile(_BOX.format("TrimBox").encode())
_PT_TO_MM = 25.4 / 72


def _chunks(data: bytes) -> List[bytes]:
    out = [data]
    for match in _STREAM.finditer(data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        try:
            out.append(zlib.decompressobj().decompress(data[start:end]))
        except zlib.error:
            continue
    return out


def _size(match) -> List[float]:
    x0, y0, x1, y1 = (float(v) for v in match.groups())
    return [round(abs(x1 - x0) * _PT_TO_MM, 1), round(abs(y1 - y0) * _PT_TO_MM, 1)]


def pdf_facts(data: bytes) -> Optional[Dict[str, Union[int, List[float]]]]:
    """Return {"pages", "media_mm", "trim_mm"} for PDF bytes, or None when no page tree is found."""
    if not data.startswith(b"%PDF-"):
        return None
    counts: List[int] = []
    media: Optional[List[float]] = None
    trim: Optional[List[float]] = None
    for chunk in _chunks(data):
        for match in _DICT.finditer(chunk):
            text = match.group(0)
            if _PAGES.search(text):
                count = _COUNT.search(text)
                if count:
                    counts.append(int(count.group(1)))
            if media is None and _MEDIA.search(text):
                media = _size(_MEDIA.search(text))
            if trim is None and _TRIM.search(text):
                trim = _size(_TRIM.search(text))
    if not counts:
        return None
    return {"pages": max(counts), "media_mm": media or [], "trim_mm": trim or media or []}
