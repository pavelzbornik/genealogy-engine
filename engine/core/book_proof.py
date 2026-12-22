"""Editorial counts and final-page checks. Never return names, anchors or excerpts."""
from collections import Counter
import html
from pathlib import Path
import re

from .book_reading import JARGON


def check_numbers(markup, found, destinations):
    """Match the final HTML's contents and index entries, including repeated destinations."""
    toc = re.findall(r'<ul class="toc-list">(.*?)</ul>', markup, re.S)
    expected = re.findall(r'href="#([^"]+)"', "".join(toc))
    expected.extend(re.findall(r'<a class="idx-pg" href="#([^"]+)">', markup))
    pending = Counter(map(html.unescape, expected))
    checked = incorrect = 0
    for _, key, printed, linked in found:
        if pending[key] > 0:
            pending[key] -= 1
        checked += 1
        if printed != destinations.get(key) or printed != linked:
            incorrect += 1
    missing = sum(pending.values())
    return {"status": "failed" if incorrect or missing else "passed", "checked": checked,
            "missing": missing, "incorrect": incorrect}


def _printed_numbers(doc, destinations):
    # A dotted leader can generate several overlapping annotations for one printed number.
    guide = destinations.get("sec-guide", 1) - 1
    index = min((n-1 for k, n in destinations.items() if k.startswith("sec-index-")), default=len(doc))
    for n in [*range(guide), *range(index, len(doc))]:
        page = doc[n]
        words = [(x, y, (x+u)/2, (y+v)/2, int(w.strip(",")))
                 for x, y, u, v, w, *_ in page.get_text("words") if w.strip(",").isdecimal()]
        seen = set()
        for link in page.get_links():
            key = link.get("nameddest")
            if not key:
                continue
            rect = link["from"]
            candidates = [(x, y, number) for x, y, cx, cy, number in words
                          if rect.x0 <= cx <= rect.x1 and rect.y0 <= cy <= rect.y1
                          and (n >= index or cx > page.rect.width * .79)]
            if candidates:
                x, y, printed = max(candidates)
                mark = (round(x), round(y), key)
                if mark not in seen:
                    seen.add(mark)
                    yield n, key, printed, link.get("page", -1) + 1


def proof_checks(html_path, pdf_path):
    markup = Path(html_path).read_text(encoding="utf-8")
    paragraphs = re.findall(r'<p(?: class="(?:prose-p|story-lead)")?>(.*?)</p>', markup, re.S)
    count = sum(bool(JARGON.search(html.unescape(re.sub("<[^>]+>", "", p)))) for p in paragraphs)
    report = {"research_language": count, "references": {"status": "not_rendered"}}
    if pdf_path:
        report["references"] = {"status": "unavailable"}
        try:
            import pymupdf
            with pymupdf.open(pdf_path) as doc:
                destinations = {k: v["page"] + 1 for k, v in doc.resolve_names().items() if "page" in v}
                report["references"] = check_numbers(markup, _printed_numbers(doc, destinations), destinations)
        except (ImportError, AttributeError, OSError, RuntimeError, ValueError):
            # The PDF writer also works without MuPDF or with older inspection libraries.
            pass
    return report
