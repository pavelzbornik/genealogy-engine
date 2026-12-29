"""Take a committed SQLite snapshot in a caller-owned temporary directory."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

_BUSY_TIMEOUT = 5.0


def snapshot_db(source: str, target: str) -> None:
    """Include committed WAL frames without copying sidecars or checkpointing the source."""
    uri = Path(source).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as live:
        Path(target).touch(exist_ok=False)
        with closing(sqlite3.connect(target)) as scratch:
            deadline = time.monotonic() + _BUSY_TIMEOUT

            def progress(status, remaining, total):
                # backup() retries BUSY and LOCKED indefinitely, even with a connection timeout.
                # Python 3.9 lacks the named SQLite result codes.
                if status in (5, 6) and time.monotonic() >= deadline:
                    raise sqlite3.OperationalError("Database busy or locked during scratch backup")

            live.backup(scratch, progress=progress, sleep=0.05)
