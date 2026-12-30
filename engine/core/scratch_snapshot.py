"""Take a committed SQLite snapshot in a caller-owned temporary directory."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

_BUSY_TIMEOUT = 5.0
_RETRY_INTERVAL = 0.05


class SnapshotTimeout(sqlite3.OperationalError):
    """The source stayed busy during a scratch backup."""


class _RetryExtendedLock(Exception):
    pass


def snapshot_db(source: str, target: str) -> None:
    """Include committed WAL frames without copying sidecars or checkpointing the source."""
    uri = Path(source).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as live:
        Path(target).touch(exist_ok=False)
        with closing(sqlite3.connect(target)) as scratch:
            deadline = time.monotonic() + _BUSY_TIMEOUT

            def progress(status, remaining, total):
                # The low byte is the primary code. Python 3.9 lacks the named constants.
                if (status & 0xff) not in (5, 6):
                    return
                if time.monotonic() >= deadline:
                    raise SnapshotTimeout("Database busy or locked during scratch backup")
                # backup() retries ordinary BUSY and LOCKED indefinitely, but can
                # return an extended code such as BUSY_RECOVERY after one step.
                if status not in (5, 6):
                    raise _RetryExtendedLock

            while True:
                try:
                    live.backup(scratch, progress=progress, sleep=_RETRY_INTERVAL)
                    return
                except _RetryExtendedLock:
                    time.sleep(_RETRY_INTERVAL)
