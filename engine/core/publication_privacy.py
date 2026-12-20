"""Who shared publications withhold.

A privacy restriction from the source and the living rule are separate facts. Either one withholds a person.
"""
from __future__ import annotations

import json
from typing import Any, FrozenSet, Mapping

PRIVACY_API_VERSION = 1


def is_restricted(person: Mapping[str, Any]) -> bool:
    """True when the person's `privacy` is anything but "default", so an unknown value never publishes anyone."""
    return (person.get("privacy") or "default") != "default"


def restricted_events(person: Mapping[str, Any]) -> FrozenSet[str]:
    """Kinds of events the source restricted for this person (e.g. "birth"), from the canonical field or the
    `extra_json` column that sync stores it in. The marker carries no date, place or text."""
    kinds = person.get("restricted_events")
    if kinds is None and person.get("extra_json"):
        try:
            kinds = json.loads(person["extra_json"]).get("restricted_events")
        except (ValueError, AttributeError):
            kinds = None
    return frozenset(str(k) for k in (kinds or ()))


def is_withheld(person: Mapping[str, Any]) -> bool:
    """True when the person is living (`is_living`) or restricted."""
    return bool(person.get("is_living")) or is_restricted(person)
