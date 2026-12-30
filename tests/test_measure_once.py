"""Publication tests may reuse what the real renderer measured for the very same text, and nothing else."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

for path in (str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)):
    if path not in sys.path:
        sys.path.insert(0, path)

from measure_once import MeasureOnce  # noqa: E402

ROW = ["uvx", "--with", "weasyprint", "python", "-I", "/engine/core/book_measure.py"]


@pytest.fixture
def calls(monkeypatch):
    """The commands that really ran."""
    ran = []

    def run(cmd, **kw):
        ran.append((cmd, kw.get("input")))
        if kw.get("input") == b"broken":
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0, b"%d" % len(ran))
    monkeypatch.setattr(subprocess, "run", run)
    return ran


def measure(once, text, cmd=ROW):
    return once.run(cmd, input=text, stdout=subprocess.PIPE, check=True).stdout


def test_the_same_text_is_measured_once_and_another_one_anew(calls):
    once = MeasureOnce()
    assert [measure(once, t) for t in (b"a", b"b", b"a", b"b")] == [b"1", b"2", b"1", b"2"]
    assert len(calls) == 2


def test_another_command_or_search_path_is_measured_anew(calls, monkeypatch):
    once = MeasureOnce()
    measure(once, b"a")
    measure(once, b"a", [*ROW[:-1], "/other/book_measure.py"])
    monkeypatch.setenv("PATH", "/nowhere")
    measure(once, b"a")
    assert len(calls) == 3


def test_a_failure_is_not_remembered(calls):
    once = MeasureOnce()
    for _ in range(2):
        with pytest.raises(subprocess.CalledProcessError):
            measure(once, b"broken")
    assert len(calls) == 2


def test_other_programs_always_run(calls):
    once = MeasureOnce()
    for _ in range(2):
        once.run(["git", "status"], input=b"a")
    assert len(calls) == 2


def test_a_test_that_replaces_the_program_sees_every_call(calls, monkeypatch):
    once = MeasureOnce()
    measure(once, b"a")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, b"mine"))
    assert measure(once, b"a") == b"mine"


def test_the_rest_of_the_module_is_the_real_one():
    assert MeasureOnce().PIPE is subprocess.PIPE and MeasureOnce().CalledProcessError is subprocess.CalledProcessError
