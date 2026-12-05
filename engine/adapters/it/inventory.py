"""Search a published finding aid (PDF or text inventory) offline after a single polite download.

Diocesan and parish archives publish inventories as PDF files, e.g. the Bergamo diocesan archive's analytic inventory
of San Michele all'Arco. The file is downloaded once through the shared brake and kept in a local cache, so later
searches send no request to the archive.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import unicodedata
import urllib.request
from typing import Dict, List, Sequence

USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
CACHE_DIR = os.environ.get("GENEALOGY_DOC_CACHE") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache"), "genealogy_documents")


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def search_pages(pages: Sequence[str], terms: Sequence[str], context: int = 1) -> List[Dict[str, object]]:
    """Lines where every term occurs within `context` lines around the line. Accent- and case-insensitive.

    Returns [{page, line, text}] with 1-based page and line numbers; `text` holds the surrounding lines.
    """
    wanted = [_fold(t) for t in terms if t.strip()]
    hits: List[Dict[str, object]] = []
    for pno, page in enumerate(pages, 1):
        lines = page.splitlines()
        folded = [_fold(x) for x in lines]
        last = -1
        for i, line in enumerate(folded):
            if not wanted or wanted[0] not in line or i <= last:
                continue
            lo, hi = max(0, i - context), min(len(lines), i + context + 1)
            window = " ".join(folded[lo:hi])
            if all(w in window for w in wanted):
                hits.append({"page": pno, "line": i + 1, "text": "\n".join(lines[lo:hi])})
                last = hi - 1
    return hits


def load_pages(path: str) -> List[str]:
    """Text of each page. PDFs need `pypdf` (Python) or `pdftotext` (poppler); text files split on form feeds."""
    with open(path, "rb") as f:
        head = f.read(5)
    if head != b"%PDF-":
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().split("\f")
    try:
        from pypdf import PdfReader  # type: ignore
        return [p.extract_text() or "" for p in PdfReader(path).pages]
    except ImportError:
        pass
    exe = shutil.which("pdftotext")
    if not exe:
        raise SystemExit("Reading a PDF needs pypdf (`uv run --with pypdf …`) or pdftotext (poppler-utils).")
    out = subprocess.run([exe, "-layout", path, "-"], capture_output=True, check=True).stdout
    return out.decode("utf-8", errors="replace").split("\f")


def fetch_document(url: str, cache_dir: str = CACHE_DIR) -> str:
    """Local copy of `url`, downloaded at most once."""
    if not url.startswith(("http://", "https://")):
        return url
    ext = os.path.splitext(url.split("?")[0])[1][:6] or ".bin"
    path = os.path.join(cache_dir, hashlib.sha256(url.encode()).hexdigest()[:24] + ext)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return path
    from ..common import slusne  # noqa: F401 – import patches http.client with the shared brake
    os.makedirs(cache_dir, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = f"{path}.part.{os.getpid()}"
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(tmp, path)
    return path
