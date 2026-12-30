"""Read a person's source restrictions before an output applies its own event rules."""
from __future__ import annotations

import json
from typing import Any, FrozenSet, Optional


def event_kinds(extra: Optional[str], *, canonical: Any = None) -> Optional[FrozenSet[str]]:
    """Return the marked kinds, an empty set for no mark, or None to withhold the person.

    An explicit canonical list takes precedence over the synchronized JSON, even when empty.
    """
    kinds = canonical
    if kinds is None:
        try:
            kinds = json.loads(extra or "{}").get("restricted_events")
        except (ValueError, AttributeError, TypeError):
            return None
    if kinds is None:
        return frozenset()
    if not isinstance(kinds, list) or not all(isinstance(k, str) and k.strip() for k in kinds):
        return None
    return frozenset(kinds)
