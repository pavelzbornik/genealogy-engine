from __future__ import annotations

import gc
import os

import pytest


def _clear_exported_db_env():
    """Keep tests off the live database a shell may export for the web app."""
    os.environ.pop("GENEALOGY_ENGINE_DB", None)


# Clear on import so bare root invocations (without testpaths) and xdist workers
# drop GENEALOGY_ENGINE_DB before test collection or scoped fixtures run.
_clear_exported_db_env()


_MEMORY_ROOT = "/dev/shm"
_MEMINFO = "/proc/meminfo"
_MEMORY_NEEDED = 4 * 1024 ** 3


def _memory_room(root):
    """How many bytes the tests may put in a memory folder. 0 where they cannot start the programs they write there."""
    try:
        found = os.statvfs(root)
        with open(_MEMINFO, encoding="ascii") as f:
            free = next(int(line.split()[1]) * 1024 for line in f if line.startswith("MemAvailable:"))
    except (AttributeError, OSError, StopIteration):
        return 0
    if found.f_flag & getattr(os, "ST_NOEXEC", 0) or not os.access(root, os.W_OK | os.X_OK):
        return 0
    return min(free, found.f_bavail * found.f_frsize)


def _gate_temp_root(config):
    """Where a run with several workers keeps its temporary folders, or None for pytest's own choice.

    Nearly every test builds databases, and SQLite waits for the disk again and again. In memory that costs nothing.
    A folder chosen with --basetemp or in the environment wins."""
    if (hasattr(config, "workerinput") or not getattr(config.option, "numprocesses", None) or config.option.basetemp
            or any(os.environ.get(name) for name in ("TMPDIR", "TEMP", "TMP", "PYTEST_DEBUG_TEMPROOT"))):
        return None
    return _MEMORY_ROOT if _memory_room(_MEMORY_ROOT) >= _MEMORY_NEEDED else None


@pytest.hookimpl(trylast=True)   # after pytest made its folder factory
def pytest_configure(config):
    _clear_exported_db_env()
    root, factory = _gate_temp_root(config), getattr(config, "_tmp_path_factory", None)
    if root and factory is not None:
        # pytest reads the variable only for its first folder. Workers get theirs inside it from the controller, and a
        # pytest that a test starts must not see it.
        os.environ["PYTEST_DEBUG_TEMPROOT"] = root
        try:
            factory.getbasetemp()
        finally:
            del os.environ["PYTEST_DEBUG_TEMPROOT"]


def pytest_collection_finish(session):
    """Leave the collected suite out of garbage collection in the workers of the gate. It stays until the worker ends,
    and `book_library` looks through all of it after every book. What tests make afterwards is collected as usual."""
    if (hasattr(session.config, "workerinput") and hasattr(gc, "freeze") and gc.isenabled()
            and not gc.get_freeze_count()):
        gc.collect()
        gc.freeze()


@pytest.fixture(scope="session", autouse=True)
def _ignore_exported_db_env_session():
    """Clear any shell-exported GENEALOGY_ENGINE_DB before session- and module-scoped fixtures run."""
    _clear_exported_db_env()


@pytest.fixture(autouse=True)
def _ignore_exported_db_env():
    """Keep tests off the live database a shell may export for the web app."""
    _clear_exported_db_env()
    yield
    _clear_exported_db_env()


def _genealogy_git_settings(folder):
    """What the engine can register in a repository: its merge drivers and its hooks."""
    import subprocess
    from pathlib import Path

    try:
        found = subprocess.run(["git", "-C", str(folder), "rev-parse", "--git-common-dir"], capture_output=True, text=True)
    except OSError:
        return lambda: None
    if found.returncode:
        return lambda: None
    common = Path(folder, found.stdout.strip()).resolve()

    def read():
        # Only the engine's own part: other work may change the shared config while the suite runs.
        out, ours = [], False
        for line in (common / "config").read_text(encoding="utf-8", errors="replace").splitlines():
            ours = line.startswith('[merge "genealogy-') if line.startswith("[") else ours
            if ours:
                out.append(line)
        for name in ("pre-commit", "prepare-commit-msg", "pre-rebase"):
            hook = common / "hooks" / name
            out.append(hook.read_bytes() if hook.is_file() else None)
        return out
    return read


@pytest.fixture(scope="session")
def _surrounding_repositories(tmp_path_factory):
    from pathlib import Path

    return [_genealogy_git_settings(folder) for folder in (tmp_path_factory.getbasetemp(), Path(__file__).parent)]


@pytest.fixture(autouse=True)
def _leave_surrounding_repositories_alone(_surrounding_repositories):
    """Fail a test that registers merge drivers or hooks outside its own temporary repository. The settings are shared by
    all worktrees, and with `--basetemp` inside a checkout a test once left its own Python there for everybody."""
    before = [read() for read in _surrounding_repositories]
    yield
    if [read() for read in _surrounding_repositories] != before:
        pytest.fail("The test changed the merge drivers or hooks of a repository around it. Create the workspace without "
                    "merge_drivers, or in a Git repository of its own.")


@pytest.fixture(autouse=True)
def _private_brake_state(tmp_path_factory, monkeypatch):
    """Keep the brake and the image cache off this machine's real folders (~/.cache/genealogy_brake,
    ~/.cache/rodokmen_slusne, ~/.cache/genealogy_images ...). The suite loads both module copies
    (`brake` and `engine.adapters.common.brake`), so patch each one."""
    import importlib

    import engine.adapters.common  # noqa: F401  (puts common/ on sys.path)
    base = tmp_path_factory.mktemp("brake")   # its own folder, so a test's tmp_path holds only the test's files
    brake_dir, image_dir = base / "_brake_state", base / "_image_cache"
    import tempfile
    (base / "_tmp").mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(base / "_tmp"))   # the brake's sandbox fallbacks
    for name in ("brake", "engine.adapters.common.brake"):
        m = importlib.import_module(name)
        monkeypatch.setattr(m, "STATE_DIR", str(brake_dir))
        monkeypatch.setattr(m, "DEFAULT_STATE_DIR", str(brake_dir))
        monkeypatch.setattr(m, "LEGACY_STATE_DIR", str(base / "_brake_state_legacy"))
        monkeypatch.setattr(m, "_state_dir_found", [])
    for name in ("cache", "engine.adapters.common.cache"):
        monkeypatch.setattr(importlib.import_module(name), "ROOT_DIR", str(image_dir))
    # subprocesses (scripts run by the tests) read the env, not the patched module attributes
    for var in ("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV"):
        monkeypatch.setenv(var, str(brake_dir))
    for var in ("GENEALOGY_IMAGE_CACHE", "RODOKMEN_SNIMKY"):
        monkeypatch.setenv(var, str(image_dir))
