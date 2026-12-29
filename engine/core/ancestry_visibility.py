"""Visibility of dates and unnamed parents on charts and in the website's pedigree.

Check the person first. An unreadable event restriction withholds the whole person.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional, Tuple

from .publication_privacy import restricted_events


_BIRTH_EVENTS = frozenset({"birth", "baptism", "christening"})
_DEATH_EVENTS = frozenset({"death", "burial"})


def hidden_events(p: Dict[str, Any]) -> Tuple[bool, bool]:
    """(birth hidden, death hidden) for events the source restricted. Such an event reads as unknown."""
    kinds = restricted_events(p)
    return bool(kinds & _BIRTH_EVENTS), bool(kinds & _DEATH_EVENTS)


def unnamed_visible(row: Dict[str, Any], role: str, today: int) -> Optional[bool]:
    """None when the person carries no unnamed-parent flag for `role`, else whether the flag may be shown."""
    try:
        flags = json.loads(row.get("extra_json") or "{}").get("unnamed_parents") or {}
    except ValueError:
        return None
    flag = flags.get(role)
    if not isinstance(flag, dict):
        return None
    if flag.get("public") is True:
        return True
    if row.get("is_living"):
        return False
    born = None if hidden_events(row)[0] else row.get("birth_year")   # a restricted birth reads as unknown
    if born:
        return int(born) <= today - 100
    return int(row.get("primary_kekule") or 0) >= 16
