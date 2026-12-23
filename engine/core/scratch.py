"""Temporary folders for large copies, and the removal of those a killed process left behind.

A killed batch can't clean up, and one copy of a workspace takes up to 1.6 GB. Each folder therefore holds a marker file
that its process keeps locked. The kernel drops the lock when the process ends, however it ends, so a marker another
process can lock has no living owner. Unlike a stored process ID, the lock can't be confused by a reused ID.

The temp folder is assumed to be local, and private or sticky like /tmp, so no other user can swap a folder in it.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import stat
import tempfile
import time
from typing import Iterator, Optional

BATCH_PREFIX = "engine-batch-"
VALIDATION_PREFIX = "engine_val_"
CHECK_PREFIX = "engine_check_"
PREFIXES = (BATCH_PREFIX, VALIDATION_PREFIX, CHECK_PREFIX)
OWNER_FILE = ".engine-owner.lock"
MIN_AGE_S = 600   # covers the moment between creating the marker and locking it


def _lock(fd: int) -> None:
    """Lock the marker without waiting. OSError: another process holds it, or the file system has no locks."""
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _claim(path: str) -> Optional[int]:
    """Mark a new folder as in use. None when it can't be locked; without a marker no sweep touches it."""
    marker = os.path.join(path, OWNER_FILE)
    fd = None
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        _lock(fd)
        return fd
    except OSError:
        if fd is not None:
            os.close(fd)
            with contextlib.suppress(OSError):
                os.unlink(marker)
        return None


def _plain_folder(st: os.stat_result) -> bool:
    """From lstat: a folder, and neither a symlink nor a Windows junction, which lstat also calls a folder."""
    return stat.S_ISDIR(st.st_mode) and not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _remove(path: str, fd: Optional[int]) -> None:
    """Delete the folder, its marker last, so a later sweep can finish a deletion that is cut short."""
    with contextlib.suppress(OSError):
        for name in os.listdir(path):
            child = os.path.join(path, name)
            if name == OWNER_FILE:
                continue
            with contextlib.suppress(OSError):
                if _plain_folder(os.lstat(child)):
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    os.unlink(child)
    if fd is not None:
        os.close(fd)   # Windows can't delete an open file
    with contextlib.suppress(OSError):
        if os.listdir(path) == [OWNER_FILE]:
            os.unlink(os.path.join(path, OWNER_FILE))
        os.rmdir(path)


@contextlib.contextmanager
def scratch_dir(prefix: str) -> Iterator[str]:
    """A temporary folder that is deleted on exit, or by a later `sweep_stale` if this process is killed."""
    path = tempfile.mkdtemp(prefix=prefix)
    fd = _claim(path)
    try:
        yield path
    finally:
        _remove(path, fd)


def _mine(st: os.stat_result) -> bool:
    return not hasattr(os, "getuid") or st.st_uid == os.getuid()


def _take_abandoned(path: str, min_age_s: float) -> Optional[int]:
    """The locked marker of a folder whose process is gone, or None when the folder must stay."""
    marker = os.path.join(path, OWNER_FILE)
    fd = None
    try:
        folder, mark = os.lstat(path), os.lstat(marker)   # lstat: a link is neither a folder nor a file
        if not (_plain_folder(folder) and stat.S_ISREG(mark.st_mode) and _mine(folder) and _mine(mark)):
            return None
        if time.time() - mark.st_mtime < min_age_s:
            return None
        fd = os.open(marker, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        _lock(fd)
        return fd
    except OSError:
        if fd is not None:
            os.close(fd)
        return None


def sweep_stale(min_age_s: float = MIN_AGE_S) -> None:
    """Delete this user's engine scratch folders whose process is gone. Folders without a marker stay."""
    base = tempfile.gettempdir()
    try:
        names = os.listdir(base)
    except OSError:
        return
    for name in names:
        if name.startswith(PREFIXES):
            path = os.path.join(base, name)
            fd = _take_abandoned(path, min_age_s)
            if fd is not None:
                _remove(path, fd)
