"""Years in free text, on the same examples as the website (engine/web/scripts/personSearches.test.mjs)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.core.year_spans import parse_year_spans

CASES = json.loads((Path(__file__).parent / "fixtures" / "year_spans.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("text, spans", CASES, ids=[c[0] or "empty" for c in CASES])
def test_years(text, spans):
    assert [list(s) for s in parse_year_spans(text)] == spans


def test_nothing_given():
    assert parse_year_spans(None) == []


def test_a_long_run_of_spaces_takes_no_time():
    """With a pattern that tries every way to divide the spaces, this would run for minutes."""
    assert parse_year_spans("1900-31" + " " * 200_000 + "X") == [(1900, 1931)]
