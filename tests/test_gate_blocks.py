"""With `-n`, xdist hands out at most 32 tests at a time, unless somebody chose another size or another scheduler."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import conftest  # noqa: E402


def configured(**option):
    config = SimpleNamespace(option=SimpleNamespace(**option))
    conftest.pytest_configure(config)
    return vars(config.option)


def test_the_default_scheduler_gets_small_blocks():
    assert configured(dist="load", maxschedchunk=None)["maxschedchunk"] == 32


@pytest.mark.parametrize("size", [1, 500])
def test_a_size_somebody_chose_is_kept(size):
    assert configured(dist="load", maxschedchunk=size)["maxschedchunk"] == size


@pytest.mark.parametrize("dist", ["no", "each", "loadscope", "loadfile", "loadgroup", "worksteal"])
def test_other_schedulers_and_a_single_process_are_left_alone(dist):
    assert configured(dist=dist, maxschedchunk=None)["maxschedchunk"] is None


@pytest.mark.parametrize("option", [{}, {"dist": "load"}])
def test_pytest_without_xdist_or_with_an_old_one_runs_as_before(option):
    assert configured(**option) == option
