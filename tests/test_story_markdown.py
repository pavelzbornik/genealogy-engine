"""Author Markdown keeps every section in the book without hand edits. All text is invented."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.book_model import _parse_story_markdown
from engine.core.story_markdown import normalize_story_markdown

TIGHT = """---
title: The Ashgrove mill
lead: How the Fenwicks came to the river.
---

# The Ashgrove mill

The family arrived in spring.

## Arrival
Tobias Fenwick leased the mill in 1781.
His wife Mirela kept the accounts.

## The flood
In 1802 the river rose.
### Rebuilding
The new wheel turned in 1804.

Later years
-----------
Their grandson sold the mill.
"""


def _parse(md, **kw):
    sb, _ = _parse_story_markdown(md, set(), set(), locale="en", **kw)
    return sb


def test_headings_without_blank_lines_keep_their_sections():
    sb = _parse(TIGHT)
    assert sb.paragraphs == [
        ("p", "The family arrived in spring."),
        ("h2", "Arrival"),
        ("p", "Tobias Fenwick leased the mill in 1781. His wife Mirela kept the accounts."),
        ("h2", "The flood"),
        ("p", "In 1802 the river rose."),
        ("h2", "Rebuilding"),
        ("p", "The new wheel turned in 1804."),
        ("h2", "Later years"),
        ("p", "Their grandson sold the mill."),
    ]
    assert sb.title == "The Ashgrove mill"


def test_tight_and_spaced_markdown_parse_the_same():
    spaced = TIGHT.replace("## Arrival\n", "## Arrival\n\n").replace("## The flood\n", "## The flood\n\n")
    spaced = spaced.replace("### Rebuilding\n", "\n### Rebuilding\n\n").replace("-----------\n", "-----------\n\n")
    assert _parse(spaced).paragraphs == _parse(TIGHT).paragraphs


def test_body_title_heading_supplies_a_missing_title_and_crlf_is_read():
    sb = _parse("# River people\r\nThey fished.\r\n## Boats\r\nTwo boats.\r\n")
    assert sb.title == "River people"
    assert sb.paragraphs == [("p", "They fished."), ("h2", "Boats"), ("p", "Two boats.")]


def test_a_second_top_level_heading_is_a_section():
    sb = _parse("---\ntitle: Kept\n---\n# Kept\nOne.\n# Elsewhere\nTwo.\n")
    assert sb.title == "Kept"
    assert sb.paragraphs == [("p", "One."), ("h2", "Elsewhere"), ("p", "Two.")]


def test_skip_sections_and_closing_hashes_still_apply():
    sb = _parse("## Kept ##\nYes.\n## Today\nHidden.\n## After\nShown.\n")
    assert sb.paragraphs == [("h2", "Kept"), ("p", "Yes."), ("h2", "After"), ("p", "Shown.")]


def test_fenced_blocks_and_hash_words_are_not_headings():
    md = "Intro.\n```\n## not a heading\n```\n#hashtag stays\nTail.\n"
    out = normalize_story_markdown(md)
    assert "## not a heading" in out
    assert "\n\n## not a heading" not in out
    sb = _parse(md)
    assert all(kind == "p" for kind, _ in sb.paragraphs)


def test_thematic_break_after_blank_line_is_not_a_heading():
    assert normalize_story_markdown("One.\n\n---\n\nTwo.\n") == "One.\n\n---\n\nTwo.\n"


def test_rendered_book_prints_every_section_of_a_tight_main_story(tmp_path):
    import sqlite3

    from engine.core.export_book import build_book_html
    from engine.core.book_model import build_book_model
    from test_export_book import _seed_book_workspace

    root, db = _seed_book_workspace(tmp_path, locale="en")
    tight = (
        "---\ntitle: Příběh rodu Kovářů\nlead: Od Horní Vsi po Dolní Lhotu.\n---\n"
        "# Příběh rodu Kovářů\n"
        "## First farm\nThe forge opened by the brook.\n"
        "## Second farm\nA barn went up on the hill.\n"
        "### The fire\nThe barn burned one dry summer.\n"
        "## Third farm\nThe sons moved to the valley.\n"
    )
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'", (tight,))
        html = build_book_html(build_book_model(con, root))
    for text in ("First farm", "The forge opened by the brook.", "Second farm", "A barn went up on the hill.",
                 "The fire", "The barn burned one dry summer.", "Third farm", "The sons moved to the valley."):
        assert text in html, text
    assert "# Příběh" not in html


def test_closing_hash_sequence_is_stripped_once():
    assert _parse("## Part # #\nText.\n").paragraphs == [("h2", "Part #"), ("p", "Text.")]
    assert _parse("## ###\nText.\n").paragraphs == [("p", "Text.")]


def test_fenced_block_with_blank_lines_holds_no_heading():
    sb = _parse("Intro.\n\n```\nfirst\n\n### Sample\n\nlast\n```\n\nTail.\n")
    assert all(kind == "p" for kind, _ in sb.paragraphs)
    assert any("### Sample" in text for _, text in sb.paragraphs)


def test_setext_heading_after_a_fence_takes_only_its_own_line():
    sb = _parse("```\ncode\n```\nCaption\n---\nBody.\n")
    assert ("h2", "Caption") in sb.paragraphs
    assert ("p", "Body.") in sb.paragraphs
    assert not any(kind == "h2" and "code" in text for kind, text in sb.paragraphs)


def test_map_marker_under_a_closed_heading_keeps_its_place():
    from engine.core.book_metadata import validate_stories

    body = "---\nid: s\n---\n\n## Town ##\n\n<!-- map: pl_town -->\n\nText.\n"
    meta = validate_stories([{"path": "s.md", "body": body}], {}, {}, {"pl_town": {}})
    assert meta["s.md"]["map_headings"] == {"pl_town": "Town"}
