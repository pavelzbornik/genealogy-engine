"""Normalize author Markdown into the blank-line blocks the book's story parser reads.

CommonMark lets a heading sit directly against the text before and after it, and allows Setext headings
(a line underlined with `===` or `---`). The story parser splits on blank lines, so it would take a heading
and its paragraph as one heading. This module rewrites those headings as ATX lines in blocks of their own.
Text inside fenced code blocks is left alone.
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
    # "## Kept ##" closes with hashes; a lone "#" run in the text is kept.
    text = re.sub(r"[ \t]+#+$", "", text) if text else text
    return len(m.group(1)), text


def normalize_story_markdown(body: str) -> str:
    """Give every heading its own block and turn Setext headings into ATX ones."""
    lines = (body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[str] = []
    fence: Optional[str] = None

    def blank_before() -> None:
        if out and out[-1].strip():
            out.append("")

    for line in lines:
        if fence is not None:
            out.append(line)
            m = _FENCE_RE.match(line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        m = _FENCE_RE.match(line)
        if m:
            fence = m.group(1)
            out.append(line)
            continue
        heading = atx_heading(line)
        if heading and not heading[1]:
            continue  # an empty heading has nothing to print
        if heading:
            blank_before()
            out.append("#" * heading[0] + (" " + heading[1] if heading[1] else ""))
            out.append("")
            continue
        setext = _SETEXT_RE.match(line)
        # A Setext underline needs a paragraph line directly above it. After a blank line,
        # `---` is a thematic break and `===` is plain text.
        if (setext and out and out[-1].strip() and not atx_heading(out[-1])
                and not _FENCE_RE.match(out[-1]) and not _LIST_RE.match(out[-1])):
            level = 1 if setext.group(1)[0] == "=" else 2
            # The underline turns the whole paragraph above it into the heading.
            start = len(out)
            while start > 0 and out[start - 1].strip():
                start -= 1
            text = " ".join(part.strip() for part in out[start:])
            del out[start:]
            blank_before()
            out.append("#" * level + " " + text)
            out.append("")
            continue
        if not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    text = "\n".join(out).strip("\n")
    return text + "\n" if (body or "").endswith(("\n", "\r")) else text
