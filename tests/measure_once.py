"""Measure each text of a book once per test process.

Building a proof starts the real renderer to measure the rows of the family trees, and most publication tests build the
same small family. This keeps the renderer's answer for the exact command, search path and text. Each test still builds,
approves and changes its own files. Failures and every other program run as usual.

A test module opts in by importing the fixture `measured_once`.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest


class MeasureOnce:
    """Stands in for the `subprocess` module in `engine.core.book_register`."""

    def __init__(self) -> None:
        self.known: Dict[Tuple[Any, ...], subprocess.CompletedProcess] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(subprocess, name)

    def run(self, cmd: Any, **kw: Any) -> Any:
        if Path(str(cmd[-1])).name != "book_measure.py" or not isinstance(kw.get("input"), bytes):
            return subprocess.run(cmd, **kw)
        # The function itself is part of the key, so a test that replaces it gets its own answers.
        key = (subprocess.run, os.environ.get("PATH"), tuple(cmd), kw["input"])
        if key not in self.known:
            self.known[key] = subprocess.run(cmd, **kw)
        return self.known[key]


_ONCE = MeasureOnce()


@pytest.fixture(autouse=True)
def measured_once(monkeypatch):
    monkeypatch.setattr("engine.core.book_register.subprocess", _ONCE)
