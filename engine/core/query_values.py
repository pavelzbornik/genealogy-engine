"""SQLite rows, JSON fields and search dates shared by reports and ancestry queries."""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, List


def _rows(con: sqlite3.Connection, sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    cursor = con.execute(sql, args)
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _json(value: str, default: Any) -> Any:
    try:
        return json.loads(value or '')
    except (ValueError, TypeError):
        return default


def _log_date_key(value: Any) -> str:
    raw = str(value or '').strip()
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', raw)
    if m:
        return raw
    m = re.fullmatch(r'(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})', raw)
    if m:
        return f'{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}'
    return raw
