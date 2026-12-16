"""Read the scanned rubriche (name indexes of the ruoli matricolari) that Archivio di Stato di Torino publishes as PDFs.

The Distretto militare di Ivrea covered the Valle d'Aosta. Resolve classes 1846-1926 through AS Torino's public
inventory links, without guessing PDF filenames. Some scans have no letter labels. Later editions have a text-layer
label such as `*16*00*(-T-)*`: folio 16, side 00, surnames in T. These labels are not OCR of the handwritten names.
`(-+-)` marks a cover, which starts an alphabetical run; a volume can hold several runs (main list, `bis` entries ...).
Some pages carry no letters; they take the letters between their labelled neighbours and are flagged `inferred`.

The PDF is downloaded once through the shared brake (`it.inventory.fetch_document`). Reading labels and rendering pages
needs pymupdf: from a family workspace, run `uv run --with pymupdf python3 -I -X utf8 vendor/engine/cli.py it rubrica ...`.
"""
from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urljoin, urlsplit

CATALOGUE_URL = "https://archiviodistatotorino.beniculturali.it/inventari/"
FIRST_CLASS, LAST_CLASS = 1846, 1926
COVER = "+"
_LABEL = re.compile(r"\(-([^()]*)-\)")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.href = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.parts = []

    def handle_data(self, data):
        if self.href is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href is not None:
            self.links.append((" ".join("".join(self.parts).split()), self.href))
            self.href = None


def _links(url: str):
    from . import inventory
    path = inventory.fetch_document(url)
    parser = _Links()
    with open(path, encoding="utf-8", errors="replace") as f:
        parser.feed(f.read())
    return [(text, urljoin(url, quote(href, safe="/:?=&%+#"))) for text, href in parser.links]


def source_url(source: str) -> str:
    """Follow cached public inventory links for a class year; a URL or path passes through."""
    if not source.isdigit():
        return source
    year = int(source)
    if not FIRST_CLASS <= year <= LAST_CLASS:
        raise ValueError(f"the Ivrea rubriche online cover classes {FIRST_CLASS}-{LAST_CLASS}, not {year}")
    title = f"Distretto militare di Ivrea - Rubrica classe {year}"
    details = {url for text, url in _links(CATALOGUE_URL)
               if text == title and urlsplit(url).netloc == urlsplit(CATALOGUE_URL).netloc
               and urlsplit(url).path == "/inventari/"}
    if len(details) != 1:
        raise ValueError(f"cannot resolve class {year} in {CATALOGUE_URL}; open the catalogue, select the Ivrea "
                         "rubrica for the class, and pass its explicit PDF URL or a downloaded local path")
    detail = details.pop()
    filenames = {f"Distretto_Ivrea_{year}_Rubrica.pdf", f"{title}.pdf"}
    pdfs = {url for _, url in _links(detail)
            if urlsplit(url).netloc == urlsplit(CATALOGUE_URL).netloc
            and urlsplit(url).path.startswith("/upload/")
            and unquote(os.path.basename(urlsplit(url).path)) in filenames}
    if len(pdfs) != 1:
        raise ValueError(f"cannot resolve a PDF for class {year} at {detail}; open that inventory page and pass "
                         "its explicit PDF URL or a downloaded local path. A catalogue entry does not prove "
                         "that a downloadable PDF exists")
    return pdfs.pop()


def parse_label(text: str) -> List[str]:
    """Letters in a page label: `*42*00*(-S-T-)*` -> ['S', 'T'], a cover -> ['+'], no label -> []."""
    m = _LABEL.search(text or "")
    if not m:
        return []
    tokens = [t.strip().upper() for t in m.group(1).split("-")]
    return [t for t in tokens if t == COVER or (len(t) == 1 and t.isalpha())]   # skip words such as "bis"


def _span(lo: str, hi: str) -> List[str]:
    return [chr(c) for c in range(ord(lo), ord(hi) + 1)] if lo <= hi else []


def _runs(parsed: List[List[str]]) -> List[int]:
    """Run number of each page. A cover starts a run, and so does a page whose last letter falls back in the alphabet."""
    runs: List[int] = []
    run, seen, last = 1, False, ""
    for letters in parsed:
        if letters == [COVER]:
            if seen:
                run, seen, last = run + 1, False, ""
        elif letters:
            if seen and letters[-1] < last:
                run += 1
            seen, last = True, letters[-1]
        runs.append(run)
    return runs


def count_runs(labels: List[str]) -> int:
    """Alphabetical runs that hold at least one labelled page."""
    parsed = [parse_label(t) for t in labels]
    return len({r for r, letters in zip(_runs(parsed), parsed) if letters and letters != [COVER]})


def letter_pages(labels: List[str], letter: str) -> List[Dict[str, Any]]:
    """Pages (1-based) whose label holds `letter`, with the alphabetical run they belong to."""
    letter = letter.strip().upper()
    if len(letter) != 1 or not letter.isalpha():
        raise ValueError("give one letter, e.g. --letter T")
    parsed = [parse_label(t) for t in labels]
    runs = _runs(parsed)
    hits = []
    for i, letters in enumerate(parsed):
        if letters == [COVER]:
            continue
        inferred = not letters
        if inferred:
            before = [j for j in range(i - 1, -1, -1) if parsed[j] and runs[j] == runs[i]]
            after = [j for j in range(i + 1, len(parsed)) if parsed[j]][:1]
            prev = parsed[before[0]] if before and parsed[before[0]] != [COVER] else None
            # the next labelled page bounds this one only when it continues the same run
            nxt = parsed[after[0]] if after and parsed[after[0]] != [COVER] and runs[after[0]] == runs[i] else None
            if prev is None and nxt is None:
                continue
            lo = prev[-1] if prev else "A"
            hi = nxt[0] if nxt else lo
            letters = _span(min(lo, hi), max(lo, hi))
        if letter in letters:
            hits.append({"page": i + 1, "run": runs[i], "label": labels[i].strip(), "letters": letters,
                         "inferred": inferred})
    return hits


def _pymupdf():
    try:
        import pymupdf  # type: ignore
    except ImportError:
        raise SystemExit("Reading a rubrica needs pymupdf: rerun as "
                         "`uv run --with pymupdf python3 -I -X utf8 vendor/engine/cli.py it rubrica ...`")
    return pymupdf


def page_labels(path: str) -> List[str]:
    """Text layer of each page."""
    doc = _pymupdf().open(path)
    try:
        return [page.get_text().strip() for page in doc]
    finally:
        doc.close()


def render_pages(path: str, pages: List[int], out_dir: str, zoom: float = 2.0) -> List[str]:
    """Render 1-based `pages` to <out_dir>/pNNNN.png; a page already rendered is kept."""
    pymupdf = _pymupdf()
    os.makedirs(out_dir, exist_ok=True)
    out = []
    doc = pymupdf.open(path)
    try:
        for p in pages:
            dest = os.path.join(out_dir, f"p{p:04d}.png")
            if not os.path.isfile(dest):
                part = f"{dest}.{os.getpid()}.part.png"
                try:
                    doc[p - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(part)
                    os.replace(part, dest)
                finally:
                    if os.path.exists(part):
                        os.remove(part)
            out.append(dest)
    finally:
        doc.close()
    return out


def image_dir(base: str, source: str, zoom: float) -> str:
    """<base>/<volume>/z<zoom>: pages of different volumes or zoom levels never share a file name."""
    stem = os.path.splitext(os.path.basename(source.split("?")[0].rstrip("/")))[0] or "rubrica"
    return os.path.join(base, stem, f"z{zoom:g}")


def find(source: str, letter: str, *, out_dir: Optional[str] = None, zoom: float = 2.0,
         render: bool = True) -> Dict[str, Any]:
    from . import inventory
    letter_pages([], letter)   # check the letter before a 40-70 MB download
    url = source_url(source)
    path = inventory.fetch_document(url)
    with open(path, "rb") as f:
        is_pdf = f.read(5) == b"%PDF-"
    if not is_pdf:
        if url.startswith(("http://", "https://")):
            os.remove(path)   # an error page saved in the cache would fail every later run
        raise ValueError(f"{url} is not a PDF (an error page, or the link moved); nothing was kept")
    try:
        labels = page_labels(path)
    except SystemExit:
        raise
    except Exception as exc:   # pymupdf raises its own exception classes on a damaged document
        raise RuntimeError(f"cannot read {path}: {exc}") from exc
    hits = letter_pages(labels, letter)
    parsed = [parse_label(t) for t in labels]
    labelled = sum(bool(p) and p != [COVER] for p in parsed)
    unlabelled = sum(not p for p in parsed)
    label_status = "unavailable" if not labelled else "partial" if unlabelled else "available"
    status = "candidates" if hits else "no_label_match" if label_status == "available" else "manual_review"
    warnings = ["Letter labels select candidate pages only; they do not search handwritten names or prove absence."]
    if label_status != "available":
        warnings.append(f"Letter labels are {label_status}; empty pages/results cannot establish an empty name search.")
    guidance = (f"Open the cached PDF in a viewer, using 1-based PDF page numbers 1-{len(labels)}, not printed folios. "
                "If labels are unavailable, start at PDF page 1, locate the surname initial visually and check every "
                "alphabetical run, including supplements. Read candidate pages and the following PDF page for a "
                "possible continuation, even if its label differs; continue until the surname section ends. "
                "Unlabelled pages and inferred ranges need manual review. This tool does not read names or "
                "determine where a surname section ends.")
    res: Dict[str, Any] = {"source": url, "file": path, "page_count": len(labels), "letter": letter.strip().upper(),
                           "runs": count_runs(labels), "pages": hits, "images": [], "status": status,
                           "label_status": label_status, "labelled_pages": labelled,
                           "warnings": warnings, "manual_guidance": guidance}
    if render and hits:
        base = out_dir or os.path.join(os.path.dirname(path), "rubrica-pages")
        try:
            res["images"] = render_pages(path, [h["page"] for h in hits], image_dir(base, url, zoom), zoom=zoom)
        except (SystemExit, OSError):
            raise
        except Exception as exc:
            raise RuntimeError(f"cannot render {path}: {exc}") from exc
    return res
