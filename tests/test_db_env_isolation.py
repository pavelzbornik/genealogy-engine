"""The test suite must never write to the database named by GENEALOGY_ENGINE_DB.

A shell that exports GENEALOGY_ENGINE_DB for the web app would otherwise have
every test that syncs a temp workspace overwrite that live database.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.db import default_db_path
from engine.core.scaffold import init_workspace

SENTINEL = b"live database, do not touch\n"
THIS_FILE = os.path.abspath(__file__)


def _assert_no_sqlite_sidecars(path):
    assert not path.with_name(path.name + "-wal").exists()
    assert not path.with_name(path.name + "-shm").exists()


def _init_fictional_workspace(ws):
    assert "GENEALOGY_ENGINE_DB" not in os.environ
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont")
    assert (ws / "work" / "engine.sqlite").is_file()
    return ws


@pytest.fixture(scope="session")
def _session_workspace(tmp_path_factory):
    return _init_fictional_workspace(tmp_path_factory.mktemp("session_ws") / "ws")


@pytest.fixture(scope="module")
def _module_workspace(tmp_path_factory):
    return _init_fictional_workspace(tmp_path_factory.mktemp("module_ws") / "ws")


@pytest.fixture(scope="class")
def _class_workspace(tmp_path_factory):
    return _init_fictional_workspace(tmp_path_factory.mktemp("class_ws") / "ws")


def test_sync_writes_to_workspace_db(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont")
    assert (ws / "work" / "engine.sqlite").is_file()


def test_session_fixture_writes_to_workspace_db(_session_workspace):
    assert (_session_workspace / "work" / "engine.sqlite").is_file()


def test_module_fixture_writes_to_workspace_db(_module_workspace):
    assert (_module_workspace / "work" / "engine.sqlite").is_file()


class TestClassFixtureIsolation:
    def test_class_fixture_writes_to_workspace_db(self, _class_workspace):
        assert (_class_workspace / "work" / "engine.sqlite").is_file()


def test_suite_ignores_exported_db_env(tmp_path):
    sentinel = tmp_path / "live" / "engine.sqlite"
    sentinel.parent.mkdir()
    sentinel.write_bytes(SENTINEL)

    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(sentinel))
    node = THIS_FILE + "::test_sync_writes_to_workspace_db"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", node],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert sentinel.read_bytes() == SENTINEL
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("existing", [False, True], ids=["nonexistent", "existing_sentinel"])
def test_scoped_fixtures_ignore_exported_db_env(tmp_path, existing):
    exported = tmp_path / "exported" / "engine.sqlite"
    if existing:
        exported.parent.mkdir()
        exported.write_bytes(SENTINEL)

    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(exported))
    nodes = [
        THIS_FILE + "::test_session_fixture_writes_to_workspace_db",
        THIS_FILE + "::test_module_fixture_writes_to_workspace_db",
        THIS_FILE + "::TestClassFixtureIsolation::test_class_fixture_writes_to_workspace_db",
    ]
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "bt"),
            *nodes,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    if existing:
        assert exported.read_bytes() == SENTINEL
    else:
        assert not exported.exists()
    _assert_no_sqlite_sidecars(exported)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_root_invocation_ignores_exported_db_env(tmp_path):
    """Invoking pytest from the repo root without a tests/ path must still clear GENEALOGY_ENGINE_DB."""
    exported = tmp_path / "exported" / "root_probe.sqlite"
    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(exported))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "bt"),
            "-o",
            "python_files=test_db_env_isolation.py",
            "-k",
            "fixture_writes_to_workspace_db",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert not exported.exists()
    _assert_no_sqlite_sidecars(exported)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "3 passed" in proc.stdout, proc.stdout + proc.stderr


def test_xdist_workers_ignore_exported_db_env(tmp_path):
    """xdist workers launched from the repo root must clear GENEALOGY_ENGINE_DB before scoped fixtures."""
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("pytest-xdist is not installed")

    exported = tmp_path / "exported" / "xdist_probe.sqlite"
    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(exported))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-n",
            "2",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "bt"),
            "-o",
            "python_files=test_db_env_isolation.py",
            "-k",
            "fixture_writes_to_workspace_db",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert not exported.exists()
    _assert_no_sqlite_sidecars(exported)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "3 passed" in proc.stdout, proc.stdout + proc.stderr


def test_link_strength_module_fixture_ignores_exported_db_env(tmp_path):
    exported = tmp_path / "exported" / "link_strength_probe.sqlite"
    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(exported))
    node = os.path.join(ROOT, "tests", "test_link_strength.py") + "::test_labels_and_reasons_never_cost_a_generation[poster]"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "bt"),
            node,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert not exported.exists()
    _assert_no_sqlite_sidecars(exported)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_explicit_monkeypatch_setenv_still_works(tmp_path, monkeypatch):
    custom = tmp_path / "custom" / "engine.sqlite"
    ws = tmp_path / "ws"
    monkeypatch.setenv("GENEALOGY_ENGINE_DB", str(custom))

    assert os.environ.get("GENEALOGY_ENGINE_DB") == str(custom)
    assert default_db_path(str(ws)) == str(custom)
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont")
    assert custom.is_file()
    assert not (ws / "work" / "engine.sqlite").exists()


def test_direct_env_mutation_probe():
    leak_target = os.environ.get("_TEST_DIRECT_DB_ENV_LEAK")
    if leak_target:
        os.environ["GENEALOGY_ENGINE_DB"] = leak_target
    else:
        assert "GENEALOGY_ENGINE_DB" not in os.environ


def test_direct_env_mutation_does_not_leak_to_following_test(tmp_path):
    """A test that sets os.environ['GENEALOGY_ENGINE_DB'] without monkeypatch must not leak to later fixtures."""
    leaked = tmp_path / "leaked" / "engine.sqlite"
    env = dict(os.environ, _TEST_DIRECT_DB_ENV_LEAK=str(leaked))
    env.pop("GENEALOGY_ENGINE_DB", None)
    nodes = [
        THIS_FILE + "::test_direct_env_mutation_probe",
        THIS_FILE + "::test_module_fixture_writes_to_workspace_db",
        THIS_FILE + "::test_sync_writes_to_workspace_db",
    ]
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "bt"),
            *nodes,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert not leaked.exists()
    _assert_no_sqlite_sidecars(leaked)
    assert proc.returncode == 0, proc.stdout + proc.stderr
