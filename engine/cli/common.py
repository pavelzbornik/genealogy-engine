"""JSON arguments and I/O errors shared by command families."""
from __future__ import annotations

import json
import os
import socket
import sys
from urllib.error import HTTPError, URLError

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


def _io_failure(operation: str, exc: OSError) -> int:
    # urllib wraps connection timeouts. On Python 3.9 socket.timeout is a separate class.
    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, (TimeoutError, socket.timeout)):
        print(f"{operation} timed out.", file=sys.stderr)
        return 2
    # Exception messages can include the full request URL.
    detail = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
    print(f"{operation} failed ({detail}). Check the source and local file access.", file=sys.stderr)
    return 1
