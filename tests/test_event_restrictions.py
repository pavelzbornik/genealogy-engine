"""Publications keep the source kinds. Visitor search expands kinds that disclose the same date."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core.event_restrictions import event_kinds
from engine.core.publication_privacy import is_restricted, restricted_events
from engine.core.restricted import event_marks


@pytest.mark.parametrize("extra", [
    '{"restricted_events": broken', '["restricted_events"]',
    *[json.dumps({"restricted_events": value}) for value in (0, "birth", {}, ["birth", None], [" "])],
])
def test_unreadable_marks_withhold_the_person(extra):
    assert event_kinds(extra) is None
    assert event_marks(extra) is None
    assert is_restricted({"extra_json": extra})


def test_only_the_visitor_policy_expands_the_source_marks():
    extra = '{"restricted_events":["birth","burial","birth","custom"]}'
    person = {"extra_json": extra}
    assert not is_restricted(person)
    assert restricted_events(person) == {"birth", "burial", "custom"}
    assert event_marks(extra) == {"birth", "baptism", "death", "burial", "succession", "custom"}


def test_canonical_publication_field_takes_precedence_even_when_empty():
    person = {"extra_json": '{"restricted_events": broken', "restricted_events": []}
    assert not is_restricted(person)
    assert not restricted_events(person)
    assert restricted_events(dict(person, restricted_events=["birth"])) == {"birth"}
    assert is_restricted(dict(person, restricted_events=None))
    assert is_restricted({"privacy": "unknown", "restricted_events": []})
    assert event_marks("{}") == event_marks(None) == frozenset()
