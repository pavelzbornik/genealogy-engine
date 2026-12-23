"""`batch` removes the scratch folders killed batches left, and never one in use."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import scratch
from engine.core.batch import run_manifest
from engine.core.scaffold import init_workspace

OWNER = """
import sys, time
sys.path.insert(0, sys.argv[1])
import tempfile; tempfile.tempdir = sys.argv[2]
from engine.core.scratch import scratch_dir
with scratch_dir(sys.argv[3]) as path:
    open(path + "/big", "w").write("x")
    print(path, flush=True)
    time.sleep(120)
"""


@pytest.fixture
def tmp(tmp_path, monkeypatch):
    folder = tmp_path / "tmp"
    folder.mkdir()
    _use(monkeypatch, folder)
    return folder


def _use(monkeypatch, folder):
    monkeypatch.setattr("tempfile.tempdir", str(folder))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(folder))   # conftest.py points it elsewhere


@pytest.fixture
def owner(tmp):
    """Start processes that each hold a scratch folder, as batches running side by side do."""
    procs = []

    def start(prefix="engine-batch-", age=86400):
        proc = subprocess.Popen([sys.executable, "-c", OWNER, str(ROOT), str(tmp), prefix], stdout=subprocess.PIPE, text=True)
        procs.append(proc)
        path = Path(proc.stdout.readline().strip())
        _age(path, age)
        return proc, path

    yield start
    for proc in procs:
        proc.kill()
        proc.wait()
        proc.stdout.close()


def _age(path, seconds):
    then = time.time() - seconds
    for p in (path / scratch.OWNER_FILE, path):
        if p.exists():
            os.utime(p, (then, then))


def _kill(proc):
    proc.kill()
    proc.wait()


def _run_batch(tmp_path):
    root = tmp_path / "ws"
    init_workspace(str(root), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    res = run_manifest(str(root), {"steps": [{"op": "person note", "person_id": "I1", "text": "Miller."}]})
    assert res["ok"], res


def test_batch_removes_what_killed_batches_left_and_keeps_running_ones(tmp_path, tmp, owner):
    (dead, dead_batch), (dead2, dead_val), (dead3, _) = owner(), owner("engine_val_"), owner("engine_check_")
    _, live_batch = owner()
    _, live_val = owner("engine_val_")
    _kill(dead)
    _kill(dead2)
    _kill(dead3)
    assert dead_batch.is_dir() and dead_val.is_dir()
    _run_batch(tmp_path)
    assert sorted(tmp.iterdir()) == sorted([live_batch, live_val])
    assert (live_batch / "big").is_file() and (live_val / "big").is_file()


def test_a_recent_folder_stays(tmp, owner):
    proc, path = owner(age=0)
    _kill(proc)
    scratch.sweep_stale()
    assert path.is_dir()


def test_folders_the_engine_cannot_prove_abandoned_stay(tmp, owner):
    proc, other_prefix = owner("someone-else-")
    _kill(proc)
    unmarked = tmp / "engine-batch-unmarked"
    unmarked.mkdir()
    _age(unmarked, 86400)
    scratch.sweep_stale()
    assert other_prefix.is_dir() and unmarked.is_dir()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks and owners")
def test_symlinks_are_never_followed(tmp, tmp_path, owner):
    proc, dead = owner()
    _kill(proc)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    (outside / scratch.OWNER_FILE).write_text("")
    _age(outside, 86400)
    (tmp / "engine-batch-link").symlink_to(outside, target_is_directory=True)   # the folder itself is a link
    (dead / "data").symlink_to(outside, target_is_directory=True)               # a link inside a stale folder
    linked_marker = tmp / "engine-batch-marker"
    linked_marker.mkdir()
    (linked_marker / scratch.OWNER_FILE).symlink_to(outside / scratch.OWNER_FILE)
    scratch.sweep_stale()
    assert not dead.exists()
    assert (outside / "keep").is_file() and (tmp / "engine-batch-link").is_symlink() and linked_marker.is_dir()


def test_a_windows_junction_is_not_a_plain_folder():
    """lstat calls a junction a folder; only its attributes tell that it leads somewhere else."""
    mode = stat.S_IFDIR | 0o700
    assert scratch._plain_folder(SimpleNamespace(st_mode=mode, st_file_attributes=stat.FILE_ATTRIBUTE_DIRECTORY))
    assert not scratch._plain_folder(SimpleNamespace(
        st_mode=mode, st_file_attributes=stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT))


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks and owners")
def test_another_users_folder_stays(tmp, owner, monkeypatch):
    proc, dead = owner()
    _kill(proc)
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    scratch.sweep_stale()
    assert dead.is_dir()


def test_a_folder_is_gone_after_use_and_after_an_error(tmp):
    with pytest.raises(RuntimeError):
        with scratch.scratch_dir("engine-batch-") as path:
            os.makedirs(os.path.join(path, "data", "x"))
            raise RuntimeError
    assert list(tmp.iterdir()) == []


def test_without_file_locks_a_folder_is_unmarked_and_never_swept(tmp, monkeypatch):
    def refuse(fd):
        raise OSError("no locks here")
    monkeypatch.setattr(scratch, "_lock", refuse)
    with scratch.scratch_dir("engine-batch-") as path:
        _age(Path(path), 86400)
        monkeypatch.undo()
        _use(monkeypatch, tmp)
        scratch.sweep_stale()
        assert os.path.isdir(path)
    assert list(tmp.iterdir()) == []
