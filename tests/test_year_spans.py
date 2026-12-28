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
