"""Split author Markdown into the blocks the book's story parser reads.

CommonMark lets a heading sit directly against the text before and after it, and allows Setext headings
(a paragraph underlined with `===` or `---`). Splitting on blank lines alone would take a heading and its
paragraph as one heading. Here every heading becomes a block of its own, written as an ATX line, and a fenced
code block stays one block even when it holds blank lines, so nothing inside it is read as a heading.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

_ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_LIST_RE = re.compile(r"^ {0,3}(?:[-*+]|\d+[.)])[ \t]")


def atx_heading(line: str) -> Optional[Tuple[int, str]]:
    """Return (level, text) for an ATX heading line, or None. `#word` with no space is not a heading."""
    m = _ATX_RE.match(line)
    if not m:
        return None
    text = (m.group(2) or "").strip()
    if re.fullmatch(r"#+", text):
        text = ""  # "## ###" is an empty heading: the hashes are its closing sequence
    return len(m.group(1)), text


def _atx_line(level: int, text: str) -> str:
    """An ATX line that `atx_heading` reads back as the same text, even when the text ends in `#`."""
    return "#" * level + " " + text + (" " + "#" * level if text.endswith("#") else "")


def story_blocks(body: str) -> List[str]:
    """Blocks of a story body: each heading as `#… text`, each paragraph and each fenced block whole."""
    blocks: List[str] = []
    para: List[str] = []
    fence: List[str] = []
    opener = ""

    def flush() -> None:
        if para:
            blocks.append("\n".join(para))
            del para[:]

    for line in (body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence:
            fence.append(line)
            m = _FENCE_RE.match(line)
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener):
                blocks.append("\n".join(fence))
                fence = []
            continue
        m = _FENCE_RE.match(line)
        if m:
            flush()
            opener, fence = m.group(1), [line]
            continue
        heading = atx_heading(line)
        if heading:
            flush()
            if heading[1]:
                blocks.append(_atx_line(*heading))
            continue
        # A Setext underline turns the paragraph directly above it into a heading. After a blank line,
        # `---` is a thematic break, and an underlined list item stays a list item.
        if _SETEXT_RE.match(line) and para and not _LIST_RE.match(para[-1]):
            text = " ".join(part.strip() for part in para)
            del para[:]
            blocks.append(_atx_line(1 if line.strip()[0] == "=" else 2, text))
            continue
        if line.strip():
            para.append(line)
        else:
            flush()
    flush()
    if fence:
        blocks.append("\n".join(fence))  # an unclosed fence runs to the end, as in CommonMark
    return blocks


def normalize_story_markdown(body: str) -> str:
    """The story body with every block separated by one blank line."""
    return "\n\n".join(story_blocks(body)) + "\n"
