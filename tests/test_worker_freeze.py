"""A gate worker leaves the collected suite out of garbage collection. Everything a test makes is still collected."""
from __future__ import annotations

import gc
import sys
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import conftest  # noqa: E402


@pytest.fixture
def calls(monkeypatch):
    """What the hook does, without touching the garbage collector of this process."""
    done = []
    monkeypatch.setattr(conftest, "gc", SimpleNamespace(
        isenabled=lambda: True, get_freeze_count=lambda: 0,
        collect=lambda: done.append("collect"), freeze=lambda: done.append("freeze")))
    return done


WORKER = SimpleNamespace(config=SimpleNamespace(workerinput={"workerid": "gw0"}))
ALONE = SimpleNamespace(config=SimpleNamespace())


def test_a_worker_collects_and_then_freezes(calls):
    conftest.pytest_collection_finish(WORKER)
    assert calls == ["collect", "freeze"]


def test_a_single_process_is_left_alone(calls, monkeypatch):
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")        # as in a pytest that a test of a worker starts
    conftest.pytest_collection_finish(ALONE)
    assert calls == []


@pytest.mark.parametrize("state", [{"get_freeze_count": lambda: 5}, {"isenabled": lambda: False}])
def test_a_state_somebody_else_chose_is_kept(calls, monkeypatch, state):
    for name, value in state.items():
        monkeypatch.setattr(conftest.gc, name, value)
    conftest.pytest_collection_finish(WORKER)
    assert calls == []


def test_a_python_without_freeze_runs_as_before(calls, monkeypatch):
    monkeypatch.delattr(conftest.gc, "freeze")
    conftest.pytest_collection_finish(WORKER)
    assert calls == []


def test_a_cycle_that_a_test_leaves_is_still_collected():
    class Knot:
        pass

    knot = Knot()
    knot.itself = knot
    gone = weakref.ref(knot)
    del knot
    gc.collect()
    assert gone() is None
