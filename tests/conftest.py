from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _ignore_exported_db_env(monkeypatch):
    """Keep tests off the live database a shell may export for the web app."""
    monkeypatch.delenv("GENEALOGY_ENGINE_DB", raising=False)
