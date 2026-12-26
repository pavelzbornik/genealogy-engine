"""Lay out the books of a library quickly, with the same result as one WeasyPrint run per book.

Three things make a plain run slow. WeasyPrint finds the height of balanced columns by laying them out again for each
pixel. It lays out every page that prints a page number several times, and the place index needs a second full run.
And the two editions of a book are laid out from scratch although they share nearly all pages.

So a book is cut where the style sheet always starts a page. Each part is laid out on its own, with page numbers written
into the markup, and parts that two books share are laid out once. A book that can't be cut this way is laid out whole.
"""
import contextlib
import html
import re
import sys
from functools import lru_cache
from pathlib import Path

from .book_pdf import resolve_places

SHORTCUTS_VERSION = "70.0"  # the WeasyPrint release that `_shortcuts` was written for
FREE_TRIES = 4
ROUNDS = 8
# A page always starts before these sections of the book's style sheet, and after the second group.
STARTS = {"chap-opener", "tree-sheet", "addenda-page"}
ENDS = {"cover-page", "front-matter", "overview-sec", "chap-opener"}
# Parts that are taken to fill one page until they are laid out: tree sheets, which always do, and the glossary. If one
# doesn't, the parts after it are laid out again.
ONE_PAGE = re.compile(r'<section class="tree-sheet"|<section [^>]*id="sec-glossary"')
NUMBERED = {"idx-pg", "br-page", "ft-page", "story-ref", "read-link"}  # links that print the page they lead to
STAND_IN = "page-stand-in"
TARGET = re.compile(r"target-counter\(attr\(href url\), ?page\)")


class _Whole(Exception):
    """This book can't be laid out in parts."""


# --- shortcuts inside WeasyPrint -----------------------------------------------------------------

@contextlib.contextmanager
def _shortcuts():
    """Spare WeasyPrint work that can't change its result: column heights that don't fit, and the widths of texts
    that it has measured before."""
    import weasyprint
    if weasyprint.__version__ != SHORTCUTS_VERSION:
        yield
        return
    import pyphen
    from weasyprint.layout import block, preferred
    original, split, fallback = block.columns_layout, preferred.split_first_line, pyphen.language_fallback
    known, widths = {}, {}

    def split_first_line(text, style, context, max_width, justification_spacing, is_line_start=True, minimum=False):
        # `preferred` only reads where the line ends and how wide it is. Keeping the style keeps its id unique.
        key = text, id(style), max_width, justification_spacing, is_line_start, minimum
        if key not in widths:
            _, _, resume, width, _, _ = split(text, style, context, max_width, justification_spacing,
                                              is_line_start=is_line_start, minimum=minimum)
            widths[key] = None, None, resume, width, None, None, style
        return widths[key][:6]

    def columns_layout(context, box, *args, **kwargs):
        style = box.style
        if (style["column_width"] != "auto" or style["column_count"] == "auto" or context.footnotes
                or context.reported_footnotes or context.current_page_footnotes):
            return original(context, box, *args, **kwargs)
        lay_out = block.block_box_layout
        block.block_box_layout = _Tries(box, lay_out, known)
        try:
            return original(context, box, *args, **kwargs)
        finally:
            block.block_box_layout = lay_out

    block.columns_layout, preferred.split_first_line = columns_layout, split_first_line
    pyphen.language_fallback = lru_cache(maxsize=None)(fallback)
    try:
        yield
    finally:
        block.columns_layout, preferred.split_first_line, pyphen.language_fallback = original, split, fallback


class _Tries:
    """Stands in for `block_box_layout` while WeasyPrint lays out one multi-column box."""

    def __init__(self, box, lay_out, known):
        self.box, self.lay_out, self.known = box, lay_out, known
        self.count = box.style["column_count"]
        self.filled = (box.style["column_fill"] == "auto"
                       and all(child.style["column_span"] != "all" for child in box.children))
        self.column = self.next = None
        self.heights = []
        self.breaks = []  # where the columns broke at the last height that was really tried
        self.searching = False

    def __call__(self, context, box, bottom_space, skip_stack, containing_block, page_is_empty, *rest, **options):
        def real():
            return self.lay_out(context, box, bottom_space, skip_stack, containing_block, page_is_empty,
                                *rest, **options)

        # The last run, which makes the printed columns, passes no list of margins. An infinite bottom space measures
        # the next child.
        if (self.searching or not getattr(box, "is_column", False) or box.element is not self.box.element
                or len(rest) < 5 or rest[2] is None or bottom_space == float("inf")):
            return real()
        refused = None, None, {"break": "any", "page": None}, [], False, None
        if self.filled:
            return refused  # columns that are filled one after the other always end up at the full height
        if page_is_empty:
            return real()  # the first try, at the full height
        height = context.page_bottom - box.position_y - bottom_space
        if self.column is not box:
            self.column, self.heights, self.next = box, [], None
        if not self.heights or abs(height - self.heights[-1]) > 1e-6:
            self.heights.append(height)
            step = height - self.heights[-2] if len(self.heights) > FREE_TRIES else 0
            if self.next is None and abs(step - 1) < 1e-6:
                self.next = height + step * self._steps(context, box, height, step, skip_stack, containing_block, rest)
            if self.next is None or height >= self.next - 1e-6:
                self.next, self.breaks = None, []
        if self.next is not None:
            return refused
        result = real()
        self.breaks.append((result[0] is None, repr(result[1])))  # None: not even the next block fits
        return result

    def _steps(self, context, box, start, step, skip_stack, containing_block, rest):
        """How many steps of this size change nothing: the columns break in the same places as at the last height.

        A step of one pixel means that no column has yet missed a block by more than that. As long as the breaks stay
        the same, more height only brings the blocks nearer, so the steps stay the same too. Any other step can
        change on the way, so those heights are all tried."""
        from weasyprint.layout.block import remove_placeholders
        limit = context.page_bottom - box.position_y

        def changed(steps):
            height = start + steps * step
            if height > limit:
                return True
            shapes, resume, made, breaks = len(context.excluded_shapes), skip_stack, [], []
            for _ in range(self.count):
                column, resume, *_ = self.lay_out(
                    context, box, context.page_bottom - box.position_y - height, resume, containing_block, False,
                    [], [], [], rest[3], rest[4], discard=False, max_lines=None)
                breaks.append((column is None, repr(resume)))
                if column is None:
                    break
                made.append(column)
                if resume is None:
                    break
            remove_placeholders(context, made, [], [])
            del context.excluded_shapes[shapes:]
            return breaks != self.breaks

        key = (id(self.box.element), round(start, 3), round(step, 3), round(box.width, 3), repr(skip_stack),
               tuple(self.breaks))
        self.searching = True
        try:
            last = self.known.get(key)  # the same page is often laid out again
            if last is not None and changed(last) and (last == 0 or not changed(last - 1)):
                return last
            low, high = -1, 0
            while not changed(high):
                low, high = high, 2 * high + 1
            while high - low > 1:
                middle = (low + high) // 2
                low, high = (low, middle) if changed(middle) else (middle, high)
            self.known[key] = high
            return high
        finally:
            self.searching = False


def _constants(head, rest):
    """Write the style sheet's fixed variables out. WeasyPrint would resolve them again for each element."""
    root = re.search(r":root \{(.*?)\}", head, re.S)
    if not root:
        return head
    values = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;{}]+);", root[1]))
    others = set(re.findall(r"(--[\w-]+)\s*:", head[:root.start()] + head[root.end():] + "".join(
        style[1:-1] for style in re.findall(r"""\bstyle=("[^"]*"|'[^']*')""", rest))))

    def value(use):
        return values[use[1]] if use[1] in values and use[1] not in others else use[0]

    for _ in range(3):  # a variable may use another one
        head = head[:root.end()] + re.sub(r"var\((--[\w-]+)\)", value, head[root.end():])
    return head


# --- parts ---------------------------------------------------------------------------------------

def _cut(markup):
    """(everything up to <body>, the parts, the rest). Only sections and divs can be parts."""
    body = re.search(r"<body>\n?", markup)
    end = markup.rfind("</body>")
    if not body or end < 0:
        raise _Whole
    children, depth = [], 0
    for tag in re.finditer(r"<(/?)(?:section|div)\b([^>]*)>", markup[body.end():end]):
        if tag[1]:
            depth -= 1
            if depth < 0:
                raise _Whole
            if not depth:
                children[-1][3] = tag.end() + body.end()
            continue
        if not depth:
            attributes = dict(re.findall(r'(\w+)="([^"]*)"', tag[2]))
            children.append([tag.start() + body.end(), set(attributes.get("class", "").split()),
                             attributes.get("id", ""), 0])
        depth += 1
    if depth or not children:
        raise _Whole
    starts = [body.end()]
    _, before, before_id, finish = children[0]
    for start, classes, key, end_of_child in children[1:]:
        register = key.startswith("reg-") and before_id.startswith("reg-")  # these follow each other on a page
        if before & ENDS:
            starts.append(finish)  # a bare paragraph may come before the next section
        elif (classes & STARTS or key in ("sec-branches", "sec-who")
                or "archive-sec" in classes and not register):
            starts.append(start)
        before, before_id, finish = classes, key, end_of_child
    if len(starts) < 2:
        raise _Whole
    return markup[:body.end()], [markup[a:b] for a, b in zip(starts, starts[1:] + [end])], markup[end:]


class _Part:
    def __init__(self, markup):
        self.markup = markup
        self.one_page = ONE_PAGE.match(markup) is not None
        self.contents = 'class="toc-list"' in markup
        # WeasyPrint sizes these table columns before it knows the page numbers. To get the same columns, the part
        # keeps its real page references, to stand-ins on pages of their own.
        self.sized_first = 'class="br-table"' in markup
        # Until the part is laid out: its anchors, all on its first page.
        self.anchors = dict.fromkeys(map(html.unescape, re.findall(r'\bid="([^"]*)"', markup)), 0)
        self.count = 1
        self.pages = None

    def places(self, start):
        return {key: start - 1 + page for key, page in self.anchors.items()} if self.pages or self.one_page else {}

    def numbered(self, places):
        """(the markup to lay out, the markup of the finished book, whether all page numbers are known)."""
        complete, markup = True, self.markup
        if 'class="place-pages"' in markup:
            keys = re.findall(r'<a class="idx-pg" href="#([^"]+)"></a>', markup)
            if all(html.unescape(key) in places for key in keys):
                markup = resolve_places(markup, places)
        targets = {}

        def number(link):
            nonlocal complete
            classes = re.search(r'\bclass="([^"]*)"', link[0])
            if not self.contents and not (classes and NUMBERED & set(classes[1].split())):
                return link[0]
            page = places.get(html.unescape(link[1]))
            if page is None:
                complete = False
            else:
                targets.setdefault(page + 1, set()).add(link[1])
            return link[0] if self.sized_first else f'{link[0][:-1]} data-page="{"00" if page is None else page + 1}">'

        numbered = re.sub(r'<a\b[^>]*?\bhref="#([^"]+)"[^>]*>', number, markup)
        if self.sized_first:
            own = set(map(html.escape, self.anchors))
            numbered += "".join(
                f'<div class="{STAND_IN}" style="page:at{page}">' + "".join(f'<i id="{key}"></i>' for key in sorted(keys - own))
                + "</div>" for page, keys in sorted(targets.items()))
        return numbered, markup, complete


def _quoted(text):
    text = "".join(f"\\{ord(c):x} " if c in '"\\<&' or ord(c) < 32 else c for c in text)
    return html.escape(f'"{text}"')


def _blocks(page):
    """The top-level boxes of a page's text."""
    for root in page._page_box.children:
        for body in getattr(root, "children", ()):
            if body.element_tag == "body":
                yield from body.children


class _Pages:
    """A laid out part."""

    def __init__(self, document, pages, strings):
        self.document, self.pages = document, pages
        self.anchors, self.strings, own = {}, {}, set()
        for number, page in enumerate(pages):
            for key in page.anchors:
                self.anchors.setdefault(key, number)
            for box in page._page_box.descendants():
                if box.string_set and box.string_set != "none":
                    for name, text in box.string_set:
                        self.strings[name] = text
                        if not number:
                            own.add(name)
        # The first page prints the titles that an earlier part left, unless it sets them itself.
        self.needs = {name: text for name, text in strings.items() if name not in own}


class BookLayout:
    """Lays out several books that share fonts, pictures and parts. For one process, and for one build only."""

    def __init__(self):
        from weasyprint.text.fonts import FontConfiguration
        self.fonts, self.images = FontConfiguration(), {}
        self.parts = self.whole = 0  # how many were laid out
        self._known, self._seen, self._heights = {}, set(), {}

    def measure(self, markup):
        """`book_measure.row_heights`, but a tree cell that an earlier book measured isn't laid out again."""
        import weasyprint

        from .book_measure import row_heights
        start, end = markup.find("<body>") + 6, markup.rfind("</body>")
        head, body, tail = markup[:start], markup[start:end], markup[end:]
        cells = {number: content for number, content in re.findall(
            r'<div data-tree-measure="(\d+)"(.*?)(?=<div data-tree-measure="|\Z)', body, re.S)}
        whole = body if not cells else ""  # register rows are measured together
        if not body.startswith('<div data-tree-measure="'):
            cells, whole = {}, body
        known = self._heights.setdefault(head, {})
        wanted = [whole] if whole else list(dict.fromkeys(c for c in cells.values() if c not in known))
        if any(content not in known for content in wanted):
            text = whole or "".join(f'<div data-tree-measure="{i}"{content}' for i, content in enumerate(wanted))
            with _shortcuts():
                heights = row_heights(weasyprint, _constants(head, body) + text + tail, font_config=self.fonts,
                                      cache=self.images)
            known.update({whole: heights} if whole else
                         {content: heights.get(str(i)) for i, content in enumerate(wanted)})
        if whole:
            return known[whole]
        return {number: known[content] for number, content in cells.items() if known[content] is not None}

    def _find(self, head, markup, start, strings):
        for laid_out in self._known.get((head, markup, start), ()):
            if all(strings.get(name) == text for name, text in laid_out.needs.items()):
                return laid_out
        return None

    def _lay_out(self, head, tail, markups, start, strings, base):
        """Lay out parts that follow each other in one go. The first page is number `start`; `strings` holds the
        running titles that the part before them left."""
        import weasyprint
        text = "".join(re.sub(r"<\w+", rf'\g<0> data-part="{i}"', markup, count=1) for i, markup in enumerate(markups))
        key, rules, before = head, "", ""
        if start > 1:
            # A page before the parts, dropped again, sets the page number and the running titles.
            titles = ", ".join(f"{name} {_quoted(title)}" for name, title in strings.items()) or "none"
            rules = f"@page :first {{ counter-reset: page {start - 1} }}"
            before = f'<div data-part="before" style="break-after:page;string-set:{titles}"></div>'
        if STAND_IN in text:
            head = head.replace("attr(data-page)", "target-counter(attr(href url), page)")
            rules += "".join(f"@page at{page} {{ counter-reset: page {page} }}"
                             for page in re.findall(rf'class="{STAND_IN}" style="page:at(\d+)"', text))
        document = weasyprint.HTML(string=head.replace("</style>", rules + "</style>", 1) + before + text + tail,
                                   base_url=base).render(font_config=self.fonts, cache=self.images)
        found = {}
        current = None
        for page in document.pages:
            for position, box in enumerate(_blocks(page)):
                if box.element is None:
                    continue
                if box.element.get("class") == STAND_IN:
                    current = STAND_IN
                part = box.element.get("data-part")
                if part is not None and part != current:
                    if part in found:
                        continue  # the rest of a part that began on an earlier page
                    if any(other.element is not None for other in list(_blocks(page))[:position]):
                        raise _Whole  # it does not start a page
                    current = part
            found.setdefault(current, []).append(page)
        if [key for key in found if key not in ("before", STAND_IN)] != [str(i) for i in range(len(markups))]:
            raise _Whole
        results = []
        for i, markup in enumerate(markups):
            result = _Pages(document, found[str(i)], strings)
            strings = {**strings, **result.strings}
            self._known.setdefault((key, markup, start), []).append(result)
            start += len(result.pages)
            results.append(result)
        self.parts += len(markups)
        return results

    def _in_parts(self, markup, base):
        """(the document, the markup between <body> and </body> with its place index filled in)"""
        head, texts, tail = _cut(markup)
        head = TARGET.sub("attr(data-page)", head)
        if (re.search(r"target-(counters?|text)\(|counter\(pages|counters\(|@page[^{]*:(first|left|right|blank)"
                      r"|break-(before|after)\s*:\s*(left|right|recto|verso)", head)
                or "</style>" not in head):
            raise _Whole
        head = _constants(head, "".join(texts))
        parts = [_Part(text) for text in texts]
        ids = [key for part in parts for key in part.anchors]
        if len(ids) != len(set(ids)):
            raise _Whole
        places = None
        for _ in range(ROUNDS):
            before, earlier, places = self.parts, places, {}
            start, strings, laid_out, final, settled = 1, {}, [], [], True
            waiting = []  # parts that go through WeasyPrint together

            def look_ahead(position):
                """Where the anchors of the parts from this one on will be, as far as that is known."""
                page = start
                for part in parts[position:]:
                    places.update(part.places(page))
                    page += part.count

            def take(part, result):
                nonlocal start, strings
                part.pages, part.anchors, part.count = result.pages, result.anchors, len(result.pages)
                places.update(part.places(start))
                strings = {**strings, **result.strings}
                start += part.count
                laid_out.append(result)

            def flush():
                if waiting:
                    results = self._lay_out(head, tail, [text for _, text in waiting], start, strings, base)
                    for (part, _), result in zip(waiting, results):
                        take(part, result)
                    waiting.clear()

            look_ahead(0)
            expected = dict(places)
            for position, part in enumerate(parts):
                numbered, text, complete = part.numbered(places)
                guessed = part.one_page and part.pages is None
                if waiting and (not complete or part.sized_first or numbered in self._seen
                                or guessed and not parts[position - 1].one_page):
                    flush()  # tells on which page this part starts, and where the parts before it put their anchors
                    look_ahead(position)
                    numbered, text, complete = part.numbered(places)
                final.append(text)
                settled = settled and complete
                if not complete and guessed:
                    start += part.count  # its page count is known, its page numbers are not: next round
                    continue
                result = None if waiting else self._find(head, numbered, start, strings)
                if result:
                    take(part, result)
                    continue
                self._seen.add(numbered)
                waiting.append((part, numbered))
                if part.sized_first or not complete:
                    flush()
            flush()
            if self.parts == before and not settled and places == earlier:
                raise _Whole  # a link leads nowhere
            if self.parts == before and settled and places == expected:
                pages = [page for result in laid_out for page in result.pages]
                return laid_out[0].document.copy(pages), "".join(final)
        raise _Whole

    def write(self, html_path, pdf_path):
        path = Path(html_path)
        markup = path.read_text(encoding="utf-8")
        with _shortcuts():
            try:
                document, body = self._in_parts(markup, str(path))
            except _Whole:
                self.whole += 1
                print(f"{path.stem}: laid out in one piece, which takes longer", file=sys.stderr)
                from .book_pdf import write_book_pdf
                write_book_pdf(html_path, pdf_path)
                return
            resolved = markup[:re.search(r"<body>\n?", markup).end()] + body + markup[markup.rfind("</body>"):]
            if resolved != markup:
                path.write_text(resolved, encoding="utf-8")
            document.write_pdf(pdf_path)
