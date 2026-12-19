"""Who shared publications withhold.

A privacy restriction from the source and the living rule are separate facts. Either one withholds a person.
"""
from __future__ import annotations

from typing import Any, Mapping


def is_restricted(person: Mapping[str, Any]) -> bool:
    """True when the person's `privacy` is anything but "default", so an unknown value never publishes anyone."""
    return (person.get("privacy") or "default") != "default"


def is_withheld(person: Mapping[str, Any]) -> bool:
    """True when the person is living (`is_living`) or restricted."""
    return bool(person.get("is_living")) or is_restricted(person)
