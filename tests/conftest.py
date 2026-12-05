from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _ignore_exported_db_env(monkeypatch):
    """Keep tests off the live database a shell may export for the web app."""
    monkeypatch.delenv("GENEALOGY_ENGINE_DB", raising=False)


@pytest.fixture(autouse=True)
def _private_brake_state(tmp_path_factory, monkeypatch):
    """Keep the brake and the image cache off this machine's real folders (~/.cache/genealogy_brake,
    ~/.cache/rodokmen_slusne, ~/.cache/genealogy_images ...). The suite loads both module copies
    (`slusne` and `engine.adapters.common.slusne`), so patch each one."""
    import importlib

    import engine.adapters.common  # noqa: F401  (puts common/ on sys.path)
    base = tmp_path_factory.mktemp("brake")   # its own folder, so a test's tmp_path holds only the test's files
    brake_dir, image_dir = base / "_brake_state", base / "_image_cache"
    import tempfile
    (base / "_tmp").mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(base / "_tmp"))   # the brake's sandbox fallbacks
    for name in ("slusne", "engine.adapters.common.slusne"):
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
