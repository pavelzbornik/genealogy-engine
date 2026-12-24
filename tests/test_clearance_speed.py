"""Clearance answers the same with a quick look first, and stays fast for a tree with thousands of living people."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import publication_privacy  # noqa: E402
from engine.core.publication_privacy import clearance_problems  # noqa: E402


def test_names_and_anchors_are_found_whole_and_not_inside_other_words():
    markup = '<p id="p-I7">Ann  STONE and Annabel Reedy</p>'
    people = [dict(id="I7", full_name="Zed Zulu"), dict(id="I8", full_name="ann stone"), dict(id="I9", full_name="Annabel Reed"),
              dict(id="I", full_name="Reed"), dict(id="I10", full_name="")]
    assert clearance_problems(markup, people, [], []) == [
        "I7: anchor present in the shared file", "I8: name appears in the shared file"]


def test_a_pattern_is_only_searched_for_what_the_file_holds(monkeypatch):
    searched = []
    search = re.search

    class Spy:
        def __getattr__(self, name):
            return getattr(re, name)

        def search(self, pattern, text, *flags):
            searched.append(pattern)
            return search(pattern, text, *flags)
    monkeypatch.setattr(publication_privacy, "re", Spy())
    people = [dict(id=f"I{n}", full_name=f"Living Person{n}") for n in range(5000)]
    assert clearance_problems("<p>Ann Stone</p>" * 50, people, [], []) == [] and searched == []
