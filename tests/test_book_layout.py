"""The library lays a book out in parts and shares them. Its PDFs must equal the ones WeasyPrint makes in one go."""
import re
import sqlite3
import sys
from pathlib import Path

import pytest

pytest.importorskip("weasyprint")
pymupdf = pytest.importorskip("pymupdf")

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from engine.core import book_layout  # noqa: E402
from engine.core.book_pdf import write_book_pdf  # noqa: E402
from engine.core.export_book import export_book  # noqa: E402
from test_export_book import _seed_book_workspace  # noqa: E402

CSS = """
@page { size: 100mm 120mm; margin: 12mm;
  @top-left { content: string(book-title) } @top-right { content: string(chapter-title) }
  @bottom-center { content: counter(page) } }
@page opener { margin: 0; @top-left { content: none } @top-right { content: none } @bottom-center { content: none } }
.cover-title { string-set: book-title content() }
.cover-page { page: opener; page-break-after: always }
.front-matter { page-break-after: always }
.chap-opener { page: opener; page-break-before: always; page-break-after: always }
.sec-h2 { string-set: chapter-title content(); bookmark-level: 1 }
.archive-sec { page-break-before: always }
.tree-sheet { break-before: page }
.toc-list a { display: block }
.toc-list a::after { content: " " leader(dotted) " " target-counter(attr(href url), page) }
.ft-page:after { content: target-counter(attr(href url),page) }
.idx-pg::after { content: target-counter(attr(href url), page) }
.br-page::after { content: target-counter(attr(href url), page) }
.br-table { width: 100% }
.br-table td:last-child { text-align: right }
.idx-cols { column-count: 2 }
#sec-index-persons .idx-cols { column-count: 3; column-fill: auto }
.read-terms { column-count: 2; column-gap: 6mm }
.read-term { break-inside: avoid }
"""


def book(edition="general", people=60):
    """A made-up book: a cover, contents, a chapter, trees that point forwards, a register and two indexes."""
    text = "The mill stood by the river and its wheel turned for a hundred years. "
    trees = "".join(
        f'<section class="tree-sheet" id="tree-{i}"><h2 class="sec-h2">Tree {i}</h2><p id="p-{i}">Person {i}, page '
        f'<a class="ft-page" href="#tree-{(i + 1) % 4}"></a> and <a class="ft-page" href="#p-{people - 1 - i}"></a></p>'
        "</section>" for i in range(4))
    register = "".join(f'<p id="p-{i}">Person {i}. {text}</p>' for i in range(4, people))
    terms = "".join(f'<div class="read-term"><b>Term {i}</b><p>{text * (1 + i * 7 % 4)}</p></div>' for i in range(7))
    index = "".join(f'<div class="idx-row">Person {i} <a class="idx-pg" href="#p-{i}"></a></div>' for i in range(people))
    pages = ", ".join(f'<a class="idx-pg" href="#p-{i}"></a>' for i in range(people))
    toc = "".join(f'<li><a href="#{key}">{key}</a></li>'
                  for key in ("chap-1", "tree-0", "sec-register", "sec-glossary", "sec-index-persons", "sec-index-places"))
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8"/>\n<title>The "Mill" book</title>\n'
            f"<style>{CSS}</style>\n</head>\n<body>\n"
            '<section class="cover-page"><h1 class="cover-title">The "Mill" \\ book</h1></section>\n'
            f'<section class="front-matter"><ul class="toc-list">{toc}</ul></section>\n'
            '<section class="overview-sec" id="sec-branches"><table class="br-table">'
            '<tr><td>The mill</td><td>1700 to 1800</td><td><a class="br-page" href="#tree-0">Page </a></td></tr>'
            '<tr><td>The upper farm</td><td>1750</td><td><a class="br-page" href="#p-59">Page </a></td></tr></table></section>'
            '<section class="chap-opener" id="chap-1"><h2 class="sec-h2">Chapter one</h2></section>'
            f'<p>A bare introduction. {text}</p><div class="map">A map of the mill</div>'
            f'<div class="story-wrap"><p>The {edition} edition. {text * 40}</p></div>\n{trees}'
            f'<section class="archive-sec" id="sec-register"><h2 class="sec-h2">Register</h2>{register}</section>'
            f'<section class="archive-sec" id="sec-glossary"><h2 class="sec-h2">Terms</h2>'
            f'<div class="read-terms">{terms}</div></section>'
            '<section class="archive-sec" id="sec-index-persons"><h2 class="sec-h2">People</h2>'
            f'<div class="idx-cols">{index}</div></section>'
            '<section class="archive-sec" id="sec-index-places"><h2 class="sec-h2">Places</h2><div class="idx-cols">'
            f'<div class="idx-row">Millbrook <span class="place-pages">{pages}</span></div></div></section>\n</body>\n</html>\n')


def described(path):
    """What a reader sees and can follow in a PDF."""
    with pymupdf.open(path) as doc:
        pages = [([(w[4], round(w[0], 1), round(w[1], 1)) for w in page.get_text("words")],
                  sorted((link["kind"], link.get("nameddest") or link.get("uri") or "", link.get("page"),
                          *(round(v, 1) for v in link["from"])) for link in page.get_links()),
                  page.get_pixmap(dpi=50).samples) for page in doc]
        names = {key: (v.get("page"), *(round(c, 1) for c in v.get("to", ()))) for key, v in doc.resolve_names().items()}
        outline = [row[:3] for row in doc.get_toc()]
        return pages, names, outline, {k: v for k, v in doc.metadata.items() if "Date" not in k}


def assert_same(one, other):
    """Compare piece by piece: a failed comparison of whole books can't be read."""
    (pages, names, outline, metadata), text = one
    (pages2, names2, outline2, metadata2), text2 = other
    assert len(pages) == len(pages2)
    for number, (page, page2) in enumerate(zip(pages, pages2), 1):
        assert (number, page[0]) == (number, page2[0])
        assert (number, page[1]) == (number, page2[1])
        assert page[2] == page2[2], f"page {number} looks different"
    assert names == names2
    assert outline == outline2
    assert metadata == metadata2
    assert text == text2, "the HTML differs"


def both_ways(tmp_path, markup, layout, name="book"):
    results = []
    for kind, used in (("whole", None), ("parts", layout)):
        html, pdf = tmp_path / f"{name}-{kind}.html", tmp_path / f"{name}-{kind}.pdf"
        html.write_text(markup, encoding="utf-8")
        (used.write if used else write_book_pdf)(str(html), str(pdf))
        results.append((described(pdf), html.read_text(encoding="utf-8")))
    return results


def test_a_book_in_parts_equals_the_book_in_one_go(tmp_path):
    layout = book_layout.BookLayout()
    whole, parts = both_ways(tmp_path, book(), layout)
    assert_same(parts, whole)
    assert layout.parts > 5 and layout.whole == 0


def test_the_second_edition_reuses_every_part_it_shares(tmp_path):
    layout = book_layout.BookLayout()
    both_ways(tmp_path, book(), layout)
    before = layout.parts
    whole, parts = both_ways(tmp_path, book("personal"), layout, "personal")
    assert_same(parts, whole)
    assert layout.parts - before == 1  # only the chapter differs
    assert "personal" in " ".join(word for page in parts[0][0] for word, *_ in page[0])
    # The first edition can still be written after the second, with its own text.
    again = both_ways(tmp_path, book(), layout, "again")
    assert_same(*again)
    assert "personal" not in " ".join(word for page in again[1][0][0] for word, *_ in page[0])


def test_the_same_book_again_needs_nearly_no_layout(tmp_path):
    layout = book_layout.BookLayout()
    html = tmp_path / "book.html"
    seen = []
    for name in ("one", "two"):
        html.write_text(book(), encoding="utf-8")
        before = layout.parts
        layout.write(str(html), str(tmp_path / f"{name}.pdf"))
        seen.append((described(tmp_path / f"{name}.pdf"), html.read_text(encoding="utf-8")))
    assert_same(*seen)
    assert layout.parts - before < 5 and layout.whole == 0  # at most the contents page, with provisional numbers


def test_books_with_another_style_share_nothing(tmp_path):
    layout = book_layout.BookLayout()
    both_ways(tmp_path, book(), layout)
    whole, parts = both_ways(tmp_path, book().replace("margin: 12mm", "margin: 14mm"), layout, "wide")
    assert_same(parts, whole)
    assert layout.whole == 0


def test_a_longer_chapter_moves_every_page_number(tmp_path):
    layout = book_layout.BookLayout()
    both_ways(tmp_path, book(), layout)
    longer = book().replace("The general edition.", "The general edition. " + "A longer tale of the mill. " * 200)
    whole, parts = both_ways(tmp_path, longer, layout, "longer")
    assert_same(parts, whole)


@pytest.mark.parametrize("change", [
    lambda markup: markup.replace("</style>", ".read-link::after { content: target-text(attr(href url)) }</style>"),
    lambda markup: markup.replace('href="#sec-glossary"', 'href="#nowhere"'),
    lambda markup: markup.replace("</style>", "@page :left { margin-left: 20mm }</style>"),
    lambda markup: markup.replace("page-break-before: always; page-break-after", "page-break-before: right; page-break-after"),
    lambda markup: re.sub(r"</?section", lambda m: m[0].replace("section", "article"), markup),
])
def test_a_book_that_parts_cannot_reproduce_is_laid_out_whole(tmp_path, change):
    layout = book_layout.BookLayout()
    whole, parts = both_ways(tmp_path, change(book()), layout)
    assert_same(parts, whole)
    assert layout.whole == 1


def _columns(path, quick):
    """(where every box of a page with balanced columns is, how many columns were laid out)"""
    import contextlib

    import weasyprint
    from weasyprint.layout import block
    tries, original = [0], block.block_box_layout

    def counted(context, box, *args, **kwargs):
        tries[0] += getattr(box, "is_column", False)
        return original(context, box, *args, **kwargs)
    block.block_box_layout = counted
    try:
        with book_layout._shortcuts() if quick else contextlib.nullcontext():
            pages = weasyprint.HTML(filename=str(path)).render().pages
    finally:
        block.block_box_layout = original
    return [[(box.element_tag, box.position_x, box.position_y, box.width, box.height) for box in page._page_box.descendants()
             if hasattr(box, "width")] for page in pages], tries[0]


def test_balanced_columns_need_few_tries_and_stay_the_same(tmp_path):
    """WeasyPrint tries heights in steps that change on the way. The shortcut must end at the same height."""
    import random
    chance, path = random.Random(7), tmp_path / "columns.html"

    def mixed():
        heights = [chance.choice((3, 7, 7.4, 11, 20, 45.3)) * chance.choice((1, 1, 1.1, 2)) for _ in range(chance.randint(3, 16))]
        return "".join(f'<div style="break-inside:avoid;height:{h}mm;{chance.choice(("", "", "break-after:avoid"))}">x</div>'
                       f'{chance.choice(("", "<p>Grain and flour and water, and again. </p>" * 2))}' for h in heights)

    def glossary():
        return "".join(f'<div style="break-inside:avoid;padding:2.5mm 0"><b>Term</b><p>{"grain and flour " * n}</p></div>'
                       for n in (chance.randint(4, 60) for _ in range(chance.randint(6, 16))))

    def total(content, cases):
        tries = [0, 0]
        for case in range(cases):
            path.write_text('<html><style>@page{size:210mm 297mm;margin:18mm} p{margin:0}</style><body>'
                            f'<div style="column-gap:10mm;column-count:{chance.choice((2, 2, 3, 4))}">{content()}</div>'
                            '<p>After.</p></body></html>')
            (stock, slow), (quick, fast) = (_columns(path, quick) for quick in (False, True))
            assert quick == stock, (content.__name__, case)
            tries = [tries[0] + slow, tries[1] + fast]
        return tries

    total(mixed, 40)
    slow, fast = total(glossary, 25)
    assert fast < slow / 3, (slow, fast)


def test_a_step_that_shrinks_between_the_same_breaks(tmp_path):
    """WeasyPrint shortens a step of more than one pixel although the columns still break in the same places."""
    path = tmp_path / "columns.html"
    heights = (71.4, 52.71, 54.21, 54.21, 52.71, 54.41, 107.12, 103.02, 57.11, 54.41, 71.47, 57.11, 81.53)
    path.write_text('<html><style>@page{size:500px 700px;margin:20px}</style><body style="margin:0">'
                    '<div style="column-gap:0;column-count:3">'
                    + "".join(f'<div style="break-inside:avoid;height:{h}px"></div>' for h in heights)
                    + "</div><p>After.</p></body></html>")
    assert _columns(path, True)[0] == _columns(path, False)[0]


def test_a_real_book_is_the_same_in_parts(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    layout = book_layout.BookLayout()
    with sqlite3.connect(db) as con:
        for scope, target, edition in (("family", None, "general"), ("lineage", "kovar", "general"),
                                       ("lineage", "kovar", "personal")):
            seen = []
            for used in (None, layout):
                out = tmp_path / f"{'parts' if used else 'whole'}.pdf"
                result = export_book(con, root, str(out), scope=scope, target=target, edition=edition, thumb_dir="",
                                     layout=used)
                assert result["proof_checks"]["references"]["status"] == "passed"
                seen.append((described(out), out.with_suffix(".html").read_text(encoding="utf-8")))
            assert_same(*seen)
    assert layout.whole == 0
