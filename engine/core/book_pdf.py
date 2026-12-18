"""Resolve place references after layout, before writing the final book."""

import html
import re
import sys
from pathlib import Path


def resolve_places(markup, anchors):
    """Keep one link per printed page, in page order, up to six per place."""
    def distinct(match):
        links = {}
        for link in re.finditer(r'<a class="idx-pg" href="#([^"]+)"></a>', match[1]):
            page = anchors.get(html.unescape(link[1]))
            if page is not None:
                links.setdefault(page, link[0])
        return '<span class="place-pages">' + ", ".join(links[k] for k in sorted(links)[:6]) + "</span>"

    return re.sub(r'<span class="place-pages">(.*?)</span>', distinct, markup, flags=re.S)


def write_book_pdf(html_path, pdf_path):
    import weasyprint

    path = Path(html_path)
    markup = path.read_text(encoding="utf-8")
    document = weasyprint.HTML(filename=html_path).render()
    if 'class="place-pages"' in markup:
        # All people are before the index. Shortening it cannot move their anchors.
        anchors = {key: i for i, page in enumerate(document.pages) for key in page.anchors}
        resolved = resolve_places(markup, anchors)
        if resolved != markup:
            path.write_text(resolved, encoding="utf-8")
            document = weasyprint.HTML(filename=html_path).render()
    document.write_pdf(pdf_path)


if __name__ == "__main__":
    write_book_pdf(*sys.argv[1:])
