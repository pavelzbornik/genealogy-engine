"""Decode the surname index of the 1897 Kotík DjVu transcription."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

# The OCR includes margin specks and strings such as "^H" around columns.
_MARGIN = re.compile(r"^(?:(?:\^+[A-Za-z]|[■!.,;'1]) )+")
_LETTERS = r"[^\W\d_]"
_ENTRY = re.compile(rf"({_LETTERS}{{2,}})(?:[.,]?\s+|(?=\d))(.+)")
_SPLIT = re.compile(rf"({_LETTERS}+) ({_LETTERS}+) (.+)")
# In the second transcription two or three columns can share a line.
_COLUMNS = re.compile(rf"(?<=[0-9])[.;, *]+(?={_LETTERS}{{2,}} [0-9])")
_DIGITS = str.maketrans("IlioO", "11100")


def _references(text: str, evidence: set[int]) -> Iterator[int]:
    """Accept separately printed references. Only repair digits with evidence."""
    seen = set()
    for part in re.split(r"[,.;]\s+", text):
        number = part.rstrip(".,;*-’'\"")
        if not re.fullmatch(r"[1-9][0-9]{0,2}", number):
            number = number.translate(_DIGITS).replace(" ", "").replace(".", "")
            if not re.fullmatch(r"[1-9][0-9]{0,2}", number) or int(number) not in evidence:
                continue
        page = int(number)
        if 3 <= page <= 184 and page not in seen:
            seen.add(page)
            yield page


def parse_index(pages: list[list[str]]) -> Iterator[tuple[str, int, int, str]]:
    """Yield surname, printed page, zero-based scan and original OCR line.

    The surname index covers printed pages 185–273. The following index
    lists places, which must not become surname candidates.
    """
    from .kotik import fold, printed_page

    occurrences: dict[str, set[int]] = defaultdict(set)
    for scan, lines in enumerate(pages):
        page = printed_page(scan)
        if page is not None and 3 <= page <= 184:
            for word in re.findall(rf"{_LETTERS}+", " ".join(lines)):
                if word[0].isupper():
                    occurrences[fold(word)].add(page)

    for scan, lines in enumerate(pages):
        page_number = printed_page(scan)
        if page_number is None or not 185 <= page_number <= 273:
            continue
        for raw, column in ((source, col) for source in lines for col in _COLUMNS.split(source)):
            line = _MARGIN.sub("", column)
            split = _SPLIT.fullmatch(line)
            if split:
                joined = split[1] + split[2]
                matches = occurrences.get(fold(joined), set())
                repaired = [p for p in _references(split[3], matches) if p in matches]
                for page in repaired:
                    yield joined, page, scan, raw
                continue
            entry = _ENTRY.fullmatch(line)
            if not entry:
                continue
            name, refs = entry.groups()
            for page in _references(refs, occurrences.get(fold(name), set())):
                # The OCR often reads the final ý of -ský as an uppercase J.
                candidate = name[:-1] + "ý" if name.endswith("skJ") else name
                if candidate != name and page in occurrences.get(fold(candidate), set()):
                    yield candidate, page, scan, raw
                else:
                    yield name, page, scan, raw
