"""Cross-record consistency: what each record says about a participant, compared across one person's records."""
from __future__ import annotations

from typing import Any, Optional

RECORDED_KEYS = ("given", "surname", "birth_surname", "origin", "origin_place_id", "house")


def recorded_error(value: Any) -> Optional[str]:
    """Return why a participant's `recorded` object is invalid, or None when it is fine."""
    if not isinstance(value, dict):
        return "recorded must be an object with keys " + ", ".join(RECORDED_KEYS)
    extra = sorted(set(value) - set(RECORDED_KEYS))
    if extra:
        return f"recorded has unknown key {', '.join(extra)}; allowed: {', '.join(RECORDED_KEYS)}"
    bad = sorted(k for k, v in value.items() if not isinstance(v, str) or not v.strip())
    if bad:
        return f"recorded {', '.join(bad)} must be non-empty text"
    return None
