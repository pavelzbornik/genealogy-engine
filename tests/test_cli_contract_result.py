"""`cli_result` answers like the command line in its own process, without starting one."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.join(ROOT, "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

import cli_contract  # noqa: E402


def in_process_of_its_own(root, *argv):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(ROOT, "cli.py"), "--root", str(root), *argv],
                          capture_output=True, text=True, encoding="utf-8")


@pytest.mark.parametrize("argv,code", [(("init", "{root}", "--id", "fern", "--name", "Rod Řezníčků"), 0),
                                       (("research", "item", "list"), 0), (("research", "item", "remove", "missing"), 2),
                                       (("research", "no-such-command"), 2)])
def test_the_answer_is_the_same(tmp_path, monkeypatch, argv, code):
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setattr(sys, "argv", [os.path.join(ROOT, "cli.py")])
    answers = []
    for name in ("one", "two"):
        root = tmp_path / name
        root.mkdir()
        args = [a.format(root=root) for a in argv]
        got = (in_process_of_its_own if name == "one" else cli_contract.cli_result)(root, *args)
        answers.append([got.returncode, *(text.replace(str(root), "ROOT") for text in (got.stdout, got.stderr))])
    assert answers[0] == answers[1] and answers[0][0] == code


def test_a_crash_is_exit_1_with_its_traceback(tmp_path, monkeypatch):
    def crash(argv):
        raise RuntimeError("broken")
    monkeypatch.setattr(cli_contract.cli, "main", crash)
    got = cli_contract.cli_result(tmp_path, "research", "list")
    assert got.returncode == 1 and got.stdout == "" and got.stderr.rstrip().endswith("RuntimeError: broken")
