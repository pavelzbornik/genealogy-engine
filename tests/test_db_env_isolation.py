"""The test suite must never write to the database named by GENEALOGY_ENGINE_DB.

A shell that exports GENEALOGY_ENGINE_DB for the web app would otherwise have
every test that syncs a temp workspace overwrite that live database.
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.scaffold import init_workspace

SENTINEL = b"live database, do not touch\n"


def test_sync_writes_to_workspace_db(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont")
    assert (ws / "pracovni" / "engine.sqlite").is_file()


def test_suite_ignores_exported_db_env(tmp_path):
    sentinel = tmp_path / "live" / "engine.sqlite"
    sentinel.parent.mkdir()
    sentinel.write_bytes(SENTINEL)

    env = dict(os.environ, GENEALOGY_ENGINE_DB=str(sentinel))
    node = os.path.abspath(__file__) + "::test_sync_writes_to_workspace_db"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", node],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert sentinel.read_bytes() == SENTINEL
    assert proc.returncode == 0, proc.stdout + proc.stderr
