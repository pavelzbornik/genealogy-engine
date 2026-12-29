"""Input handling shared by command families."""
from __future__ import annotations

import json
import os

from ..core.storage import read_json


def _json_arg(value: str):
    """Read a JSON argument given inline (starts with { or [) or as a path to a JSON file."""
    if value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"The inline JSON argument is not valid JSON ({exc})") from exc
    if not os.path.isfile(value):
        raise ValueError(f"File not found: {value} (give a path to a JSON file, or the JSON object inline)")
    try:
        return read_json(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{value} is not valid JSON ({exc})") from exc
