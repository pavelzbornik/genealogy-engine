"""The gate keeps its temporary folders in memory where that is safe. Waiting for the disk took over half its time."""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

for path in (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import conftest  # noqa: E402

GB = 1024 ** 3


def config(workers=4, basetemp=None, **worker):
    return SimpleNamespace(option=SimpleNamespace(numprocesses=workers, basetemp=basetemp), **worker)


@pytest.fixture
def memory(monkeypatch, tmp_path):
    """A machine with room in memory, whatever this one has."""
    for name in ("TMPDIR", "TEMP", "TMP", "PYTEST_DEBUG_TEMPROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(conftest, "_MEMORY_ROOT", str(tmp_path))
    monkeypatch.setattr(conftest, "_memory_room", lambda root: 8 * GB)
    return str(tmp_path)


def test_the_gate_uses_memory(memory):
    assert conftest._gate_temp_root(config()) == memory


def test_a_run_without_workers_stays_on_the_disk(memory):
    assert conftest._gate_temp_root(config(workers=None)) is None
    assert conftest._gate_temp_root(SimpleNamespace(option=SimpleNamespace(basetemp=None))) is None   # no xdist


def test_a_worker_leaves_the_choice_to_the_controller(memory):
    assert conftest._gate_temp_root(config(workerinput={})) is None


def test_a_folder_somebody_chose_wins(memory, monkeypatch):
    assert conftest._gate_temp_root(config(basetemp="elsewhere")) is None
    for name in ("TMPDIR", "TEMP", "TMP", "PYTEST_DEBUG_TEMPROOT"):
        with monkeypatch.context() as m:
            m.setenv(name, "elsewhere")
            assert conftest._gate_temp_root(config()) is None, name


def test_too_little_memory_stays_on_the_disk(memory, monkeypatch):
    monkeypatch.setattr(conftest, "_memory_room", lambda root: conftest._MEMORY_NEEDED - 1)
    assert conftest._gate_temp_root(config()) is None


@pytest.mark.skipif(not hasattr(os, "statvfs"), reason="no statvfs here")
def test_room_is_the_smaller_of_the_folder_and_the_free_memory(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "statvfs", lambda root: SimpleNamespace(f_flag=0, f_bavail=3 * GB // 4096, f_frsize=4096))
    meminfo = tmp_path / "meminfo"
    monkeypatch.setattr(conftest, "_MEMINFO", str(meminfo))
    meminfo.write_text("MemTotal: 99 kB\nMemAvailable:    2097152 kB\n", encoding="utf-8")
    assert conftest._memory_room(str(tmp_path)) == 2 * GB
    meminfo.write_text("MemAvailable:    9999999 kB\n", encoding="utf-8")
    assert conftest._memory_room(str(tmp_path)) == 3 * GB


@pytest.mark.skipif(not hasattr(os, "ST_NOEXEC"), reason="no mount flags here")
def test_a_folder_that_cannot_run_programs_has_no_room(monkeypatch, tmp_path):
    """Tests write hooks and small programs and start them. Containers often mount /dev/shm without that right."""
    monkeypatch.setattr(os, "statvfs", lambda root: SimpleNamespace(f_flag=os.ST_NOEXEC, f_bavail=GB, f_frsize=4096))
    assert conftest._memory_room(str(tmp_path)) == 0


def test_a_missing_folder_has_no_room(tmp_path):
    assert conftest._memory_room(str(tmp_path / "missing")) == 0


def test_the_folder_of_a_passed_test_goes_at_once():
    """Three kept runs would fill the memory. `-o tmp_path_retention_policy=all` may still keep them."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pyproject.toml"),
              encoding="utf-8") as f:
        assert '\ntmp_path_retention_policy = "failed"\n' in f.read()


class Factory:
    def __init__(self):
        self.seen = []

    def getbasetemp(self):
        self.seen.append(os.environ.get("PYTEST_DEBUG_TEMPROOT"))


def test_only_the_first_folder_sees_the_memory_root(memory):
    """Workers get their folders from the controller. A pytest that a test starts keeps its own choice."""
    gate = config(_tmp_path_factory=Factory())
    conftest.pytest_configure(gate)
    assert gate._tmp_path_factory.seen == [memory] and "PYTEST_DEBUG_TEMPROOT" not in os.environ


def test_the_root_is_chosen_after_pytest_made_its_factory():
    assert conftest.pytest_configure.pytest_impl["trylast"]


def test_a_failing_first_folder_leaves_no_memory_root(memory):
    class Broken(Factory):
        def getbasetemp(self):
            raise OSError("full")
    with pytest.raises(OSError):
        conftest.pytest_configure(config(_tmp_path_factory=Broken()))
    assert "PYTEST_DEBUG_TEMPROOT" not in os.environ
