"""Read-only SQLite access shared by the countries' offline place indexes."""
from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, TypeVar

from ...core.place_index import PlaceIndexProvider

Provider = TypeVar("Provider", bound="SqlitePlaceIndexProvider")


def _connect_read_only(path: str) -> sqlite3.Connection:
    # as_uri() escapes Windows paths and '#', '%' and '?'
    con = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


class _Sessions(threading.local):
    """Registered providers are shared, but each thread owns its SQLite connections."""

    def __init__(self) -> None:
        self.by_path: Dict[str, sqlite3.Connection] = {}


class SqlitePlaceIndexProvider(PlaceIndexProvider):
    """A place index in one SQLite file. A country adds its build, status and lookups."""

    def __init__(self) -> None:
        self._sessions = _Sessions()

    def _path(self, index_path: Optional[str]) -> str:
        return os.path.abspath(index_path or self.default_index_path())

    @contextlib.contextmanager
    def session(self: Provider, index_path: Optional[str] = None) -> Iterator[Provider]:
        """Keep one connection open for the lookups inside the block."""
        path = self._path(index_path)
        sessions = self._sessions.by_path
        if path in sessions or not self.is_built(path):
            yield self
            return
        con = sessions[path] = _connect_read_only(path)
        try:
            yield self
        finally:
            del sessions[path]
            con.close()

    @contextlib.contextmanager
    def _connection(self, index_path: Optional[str]) -> Iterator[Optional[sqlite3.Connection]]:
        """The session's connection or a new one, or None when the index is not built."""
        path = self._path(index_path)
        sessions = self._sessions.by_path
        if path in sessions:
            yield sessions[path]
            return
        if not self.is_built(path):
            yield None
            return
        con = _connect_read_only(path)
        try:
            yield con
        finally:
            con.close()

    def _rows(self, index_path: Optional[str], sql: str, values: Sequence[Any] = ()) -> List[sqlite3.Row]:
        """All rows, or none when the index is not built."""
        with self._connection(index_path) as con:
            return [] if con is None else con.execute(sql, values).fetchall()
