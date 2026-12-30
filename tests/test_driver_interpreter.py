"""The Python that Git's merge drivers and the pre-commit hook start must outlive the command that registered it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from test_merge_drivers import dumps, git, make_repo, needs_git
from engine.__main__ import main
from engine.core import interpreter
from engine.core.hooks import install_hook, uninstall_hook
from engine.core.interpreter import git_launch_findings, lasting_python
from engine.core.merge_driver import install_merge_drivers
from engine.core.scaffold import init_workspace

BASE = getattr(sys, "_base_executable", None) or sys.executable


@pytest.fixture(autouse=True)
def _a_test_folder_is_no_cache(tmp_path, monkeypatch):
    """The suite's own folder may lie below ~/.cache. Only what a test puts below it counts."""
    plain = interpreter._plain
    monkeypatch.setattr(interpreter, "_plain", lambda path: plain(path).replace(plain(str(tmp_path)), "/box"))


def _python(path: Path) -> Path:
    """An executable that is this Python, at the given place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nexec "{BASE}" "$@"\n', encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def places(tmp_path, monkeypatch):
    """Tests run below the system's temporary folder, so another one stands for it here."""
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [str(tmp_path / "tmp"), str(tmp_path / ".cache" / "uv")])
    monkeypatch.setattr(interpreter.shutil, "which", lambda name, **kwargs: None)
    return tmp_path


def _running(monkeypatch, executable, base):
    monkeypatch.setattr(interpreter.sys, "executable", str(executable))
    monkeypatch.setattr(interpreter.sys, "_base_executable", str(base) if base else None, raising=False)


def test_a_uv_environment_gives_the_python_below_it(places, monkeypatch):
    lasting = _python(places / "opt" / "my python" / "python3")
    _running(monkeypatch, _python(places / ".cache" / "uv" / "builds-v0" / ".tmpX" / "bin" / "python"), lasting)
    assert lasting_python() == str(lasting)


def test_without_a_lasting_base_the_system_python_is_taken(places, monkeypatch):
    cached = _python(places / ".cache" / "uv" / "archive-v0" / "x" / "python")
    system = _python(places / "usr" / "bin" / "python3")
    _running(monkeypatch, cached, cached)
    monkeypatch.setattr(interpreter.sys, "base_prefix", str(cached.parent))
    monkeypatch.setattr(interpreter.shutil, "which", lambda name, **kwargs: str(system) if name == "python3" else None)
    assert lasting_python() == str(system)


@needs_git
def test_with_no_lasting_python_the_install_refuses_and_changes_nothing(places, monkeypatch):
    repo = make_repo(places)
    before = (repo / ".git" / "config").read_text(encoding="utf-8"), (repo / ".gitattributes").read_text(encoding="utf-8")
    monkeypatch.setattr(interpreter.sys, "base_prefix", str(places / "none"))
    cached = _python(places / "tmp" / "env" / "python")
    _running(monkeypatch, cached, None)
    with pytest.raises(RuntimeError, match="no lasting Python.*temporary"):
        install_merge_drivers(str(repo))
    with pytest.raises(RuntimeError, match="no lasting Python"):
        install_hook(str(repo))
    assert before == ((repo / ".git" / "config").read_text(encoding="utf-8"),
                      (repo / ".gitattributes").read_text(encoding="utf-8"))
    assert not (repo / ".git" / "hooks" / "pre-commit").exists()


def test_uv_and_temporary_places_are_known(tmp_path, monkeypatch):
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "elsewhere"))
    for path in ("/home/ada/.cache/uv/builds-v0/.tmpX/bin/python", str(tmp_path / "elsewhere" / "python"),
                 r"C:\Users\Ada Moss\AppData\Local\uv\cache\builds-v0\.tmpX\Scripts\python.exe",
                 r"C:\Users\Ada Moss\AppData\Local\Temp\env\python.exe"):
        assert interpreter.is_temporary(path), path
    for path in ("/usr/bin/python3", "/home/ada/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13",
                 r"C:\Users\Ada Moss\AppData\Local\Programs\Python\Python313\python.exe"):
        assert not interpreter.is_temporary(path), path


def _diverged(folder: Path, python: Path, monkeypatch, ours, theirs):
    """A repository whose thread branch waits to be rebased, with drivers that start `python`."""
    repo = make_repo(folder)
    (repo / "data").mkdir()
    places_json = repo / "data" / "places.json"
    places_json.write_text(dumps({"pl_a": {"name": "A"}, "pl_m": {"name": "M"}, "pl_z": {"name": "Z"}}), encoding="utf-8")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(python))
    install_merge_drivers(str(repo))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-qb", "thread")
    places_json.write_text(dumps(theirs), encoding="utf-8")
    git(repo, "commit", "-qam", "thread")
    git(repo, "checkout", "-q", "main")
    places_json.write_text(dumps(ours), encoding="utf-8")
    git(repo, "commit", "-qam", "main")
    git(repo, "checkout", "-q", "thread")
    return repo, places_json


def _rebase(repo):
    return subprocess.run(["git", "-C", str(repo), "rebase", "main"], capture_output=True, text=True)


START = {"pl_a": {"name": "A"}, "pl_m": {"name": "M"}, "pl_z": {"name": "Z"}}


@needs_git
@pytest.mark.parametrize("ours,theirs", [
    (dict(START, pl_n={"name": "from main"}), dict(START, pl_o={"name": "from thread"})),       # lines clash
    (dict(START, pl_a={"name": "from main"}), dict(START, pl_z={"name": "from thread"})),       # lines merge cleanly
])
@pytest.mark.parametrize("folder", ["plain", "with space $HOME 'q'"])
def test_a_rebase_without_its_python_shows_both_sides_and_says_so(tmp_path, monkeypatch, folder, ours, theirs):
    work = tmp_path / folder
    work.mkdir()
    python = _python(work / "py" / "python3")
    repo, file = _diverged(work, python, monkeypatch, ours, theirs)
    python.unlink()
    result = _rebase(repo)
    text = file.read_text(encoding="utf-8")
    assert result.returncode != 0
    assert "from main" in text and "from thread" in text and "<<<<<<< " in text
    with pytest.raises(ValueError):
        json.loads(text)
    assert "data/places.json" in git(repo, "diff", "--name-only", "--diff-filter=U")
    message = result.stdout + result.stderr
    assert "merge driver did not run" in message and "merge-driver install" in message and "--abort" in message
    # The way out the message names: abort, install again, rebase again.
    git(repo, "rebase", "--abort")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: BASE)
    install_merge_drivers(str(repo))
    assert _rebase(repo).returncode == 0
    merged = json.loads(file.read_text(encoding="utf-8"))
    assert "from main" in str(merged) and "from thread" in str(merged)


@needs_git
@pytest.mark.parametrize("quoted", [False, True])
def test_a_driver_that_crashes_does_not_leave_one_side(tmp_path, monkeypatch, quoted):
    python = tmp_path / "python3"
    python.write_text("#!/bin/sh\necho Traceback >&2\nexit 1\n", encoding="utf-8")
    python.chmod(0o755)
    repo, file = _diverged(tmp_path, python, monkeypatch, dict(START, pl_n={"name": "from main"}),
                           dict(START, pl_o={"name": "from thread"}))
    if quoted:   # one line like a marker is no conflict that the driver reported
        git(repo, "checkout", "-q", "main")
        with open(file, "a", encoding="utf-8", newline="\n") as f:
            f.write("<<<<<<< quoted in a note\n")
        git(repo, "commit", "-qam", "odd line")
        git(repo, "checkout", "-q", "thread")
    result = _rebase(repo)
    text = file.read_text(encoding="utf-8")
    assert result.returncode != 0 and "merge driver did not run" in result.stdout + result.stderr
    assert "from main" in text and "from thread" in text


@needs_git
def test_a_real_conflict_keeps_the_drivers_own_message(tmp_path, monkeypatch):
    repo, file = _diverged(tmp_path, Path(BASE), monkeypatch, dict(START, pl_a={"name": "from main"}),
                           dict(START, pl_a={"name": "from thread"}))
    result = _rebase(repo)
    message = result.stdout + result.stderr
    assert result.returncode != 0 and "pl_a.name" in message and "did not run" not in message
    assert file.read_text(encoding="utf-8").count("<<<<<<< ") == 1


@needs_git
def test_findings_name_a_missing_python_and_install_repairs_it(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    python = _python(tmp_path / "py" / "python3")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(python))
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [])
    install_merge_drivers(str(repo))
    install_hook(str(repo))
    assert git_launch_findings(str(repo)) == []
    python.unlink()
    messages = git_launch_findings(str(repo))
    assert len(messages) == 2 and all(str(python) in m and "does not exist" in m for m in messages)
    assert "merge-driver install" in messages[0] and "hook install" in messages[1]
    (repo / "data").mkdir(exist_ok=True)
    (repo / "project.json").write_text(json.dumps({"schema_version": 1, "id": "t"}), encoding="utf-8")
    capsys.readouterr()
    main(["--root", str(repo), "check", "--json"])
    found = [f for f in json.loads(capsys.readouterr().out)["soft"] if f["rule_id"] == "git_python_missing"]
    assert len(found) == 2
    main(["--root", str(repo), "sync"])
    assert "does not exist" in capsys.readouterr().err
    monkeypatch.setattr(interpreter, "lasting_python", lambda: BASE)
    main(["--root", str(repo), "merge-driver", "install"])
    assert "does not exist" in capsys.readouterr().err   # the hook is still broken
    install_hook(str(repo))
    assert git_launch_findings(str(repo)) == []


@needs_git
def test_findings_know_the_old_registration_in_a_cache(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [str(tmp_path / ".cache" / "uv")])
    cached = _python(tmp_path / ".cache" / "uv" / "x y" / "python")
    git(repo, "config", "merge.genealogy-json.driver", f"'{cached}' -I -X utf8 cli.py merge-driver json %O %A %B %P")
    message, = git_launch_findings(str(repo))
    assert "temporary place" in message and str(cached) in message


@needs_git
def test_a_commit_without_its_python_stops_with_a_clear_message(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    python = _python(tmp_path / "p y" / "python3")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(python))
    install_hook(str(repo))
    python.unlink()
    (repo / "a.txt").write_text("a", encoding="utf-8")
    git(repo, "add", "-A")
    result = subprocess.run(["git", "-C", str(repo), "commit", "-m", "x"], capture_output=True, text=True)
    assert result.returncode != 0 and str(python) in result.stderr and "hook install" in result.stderr


@pytest.mark.parametrize("platform,launcher", [("win32", "py -3"), ("linux", "python3")])
def test_repair_hints_use_the_platform_launcher(tmp_path, monkeypatch, platform, launcher):
    from engine.core import merge_driver
    from engine.core.hooks import _guard_script_content, _hook_script_content

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(merge_driver, "launch_command", lambda *args: "missing -I -X utf8 cli.py")
    hook = _hook_script_content("missing -I -X utf8 cli.py hook check")
    assert f"{launcher} -I -X utf8 <engine>/cli.py hook install" in hook
    for script in (hook, _guard_script_content("pre-rebase"), merge_driver.driver_command("json", str(tmp_path))):
        assert f"{launcher} -I -X utf8 <engine>/cli.py merge-driver install" in script
        assert "{repair}" not in script
    if platform == "win32":
        assert "python.exe" in hook
        assert "python3 -I" not in hook


def test_no_repository_gives_no_finding(tmp_path):
    assert git_launch_findings(str(tmp_path)) == []
    assert shutil.which("git") is None or os.path.isdir(tmp_path)


@needs_git
@pytest.mark.parametrize("step", ["continue", "start", "commit"])
def test_the_hooks_stop_when_a_merge_driver_cannot_start(tmp_path, monkeypatch, step):
    """`git rebase --continue` runs prepare-commit-msg only, not pre-commit."""
    python = _python(tmp_path / "p y" / "python3")
    repo, file = _diverged(tmp_path, python, monkeypatch, dict(START, pl_a={"name": "from main"}),
                           dict(START, pl_a={"name": "from thread"}))
    monkeypatch.setattr(interpreter, "lasting_python", lambda: BASE)
    result = install_hook(str(repo))   # the hooks' own Python is fine
    assert result["guards"] == {"prepare-commit-msg": "installed", "pre-rebase": "installed"}
    head = git(repo, "rev-parse", "thread")
    if step == "continue":
        assert _rebase(repo).returncode != 0
        file.write_text(dumps(START), encoding="utf-8")
        git(repo, "add", "-A")
    python.unlink()
    if step == "commit":
        (repo / "a.txt").write_text("a", encoding="utf-8")
        git(repo, "add", "-A")
    command = {"continue": ["rebase", "--continue"], "start": ["rebase", "main"], "commit": ["commit", "-m", "x"]}[step]
    stopped = subprocess.run(["git", "-C", str(repo), "-c", "core.editor=true", *command], capture_output=True, text=True)
    assert stopped.returncode != 0
    assert "merge driver can't start" in stopped.stderr and str(python) in stopped.stderr
    assert "merge-driver install" in stopped.stderr
    if step == "continue":
        git(repo, "rebase", "--abort")
    assert git(repo, "rev-parse", "thread") == head


@needs_git
def test_the_hooks_are_harmless_while_the_drivers_work(tmp_path, monkeypatch):
    """Amending, merging, rebasing and committing without a terminal go on as before, and other hooks stay."""
    repo, _ = _diverged(tmp_path, Path(BASE), monkeypatch, dict(START, pl_n={"name": "from main"}),
                        dict(START, pl_o={"name": "from thread"}))
    others = {name: f"#!/bin/sh\n# {name}\nexit 0\n" for name in ("post-checkout", "post-commit", "post-merge", "pre-push")}
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name, text in others.items():
        (hooks / name).write_text(text, encoding="utf-8")
        (hooks / name).chmod(0o755)
    install_hook(str(repo))
    install_hook(str(repo))
    (hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")   # only the guards are tested here

    def run(*args):
        result = subprocess.run(["git", "-C", str(repo), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                start_new_session=True, env=dict(os.environ, GIT_EDITOR="false", GIT_TERMINAL_PROMPT="0"))
        assert result.returncode == 0 and "genealogy-engine:" not in result.stderr, result.stderr
        return git(repo, "log", "-1", "--format=%B").strip()

    (repo / "a.txt").write_text("a", encoding="utf-8")
    run("add", "-A")
    assert run("commit", "-m", "A subject\n\nA body.") == "A subject\n\nA body."
    assert run("commit", "--amend", "--no-edit") == "A subject\n\nA body."
    assert run("commit", "--amend", "-m", "Changed") == "Changed"
    assert run("merge", "--no-edit", "main").startswith("Merge branch 'main'")
    run("reset", "-q", "--hard", "HEAD^")
    assert run("rebase", "main") == "Changed"
    assert {name: (hooks / name).read_text(encoding="utf-8") for name in others} == others


@needs_git
def test_a_hook_of_someone_else_stays(tmp_path):
    repo = make_repo(tmp_path)
    own = repo / ".git" / "hooks" / "prepare-commit-msg"
    own.parent.mkdir(exist_ok=True)
    own.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    assert install_hook(str(repo))["guards"]["prepare-commit-msg"].startswith("skipped")
    uninstall_hook(str(repo))
    assert own.read_text(encoding="utf-8") == "#!/bin/sh\nexit 0\n"
    assert not (repo / ".git" / "hooks" / "pre-rebase").exists()


def test_a_python_of_a_virtual_environment_is_not_lasting(places, monkeypatch):
    system = _python(places / "usr" / "bin" / "python3")
    venv = _python(places / "worktree" / "venv" / "Scripts" / "python.exe")
    (venv.parent.parent / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    _running(monkeypatch, venv, venv)
    monkeypatch.setattr(interpreter.sys, "base_prefix", str(places / "usr"))
    assert lasting_python() == str(system)


def test_the_systems_python_goes_before_one_that_uv_manages(places, monkeypatch):
    managed = _python(places / "share" / "uv" / "python" / "cpython-3.13" / "bin" / "python3")
    _running(monkeypatch, managed, managed)
    monkeypatch.setattr(interpreter.sys, "base_prefix", str(places / "none"))
    assert lasting_python() == str(managed)
    system = _python(places / "usr" / "bin" / "python3")
    monkeypatch.setattr(interpreter.shutil, "which", lambda name, **kwargs: str(system))
    assert lasting_python() == str(system)


@needs_git
def test_an_install_leaves_a_working_python_alone_and_replaces_a_dead_one(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [])
    first, second = _python(tmp_path / "a" / "python3"), _python(tmp_path / "b" / "python3")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(first))
    install_merge_drivers(str(repo))
    install_hook(str(repo))
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(second))
    install_merge_drivers(str(repo))
    install_hook(str(repo))
    driver = lambda: git(repo, "config", "--get", "merge.genealogy-json.driver")
    hook = repo / ".git" / "hooks" / "pre-commit"
    assert str(first) in driver() and str(first) in hook.read_text(encoding="utf-8")
    first.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")   # it exists, but it does not start
    assert all("does not start" in m for m in git_launch_findings(str(repo))) and len(git_launch_findings(str(repo))) == 2
    install_merge_drivers(str(repo))
    install_hook(str(repo))
    assert str(second) in driver() and str(second) in hook.read_text(encoding="utf-8")


@needs_git
def test_a_workspace_inside_a_repository_leaves_that_repository_alone(tmp_path, capsys):
    repo = make_repo(tmp_path)
    before = (repo / ".git" / "config").read_text(encoding="utf-8")
    init_workspace(str(repo / "trial"), project_id="t", name="T", build_db=False)
    result = init_workspace(str(repo / "fam"), project_id="t", name="T", build_db=False, merge_drivers=True)
    assert "--subfolder" in result["merge_drivers"]["git_config"]
    for command in (["merge-driver", "install"], ["hook", "install"]):
        assert main(["--root", str(repo / "fam"), *command]) == 2
        message = capsys.readouterr().err
        assert "not the top of its Git repository" in message and "--subfolder" in message
    assert (repo / ".git" / "config").read_text(encoding="utf-8") == before
    assert not (repo / ".git" / "hooks" / "pre-commit").exists()
    assert main(["--root", str(repo / "fam"), "merge-driver", "install", "--subfolder"]) == 0
    assert "merge-driver json" in git(repo, "config", "--get", "merge.genealogy-json.driver")


@needs_git
def test_the_suite_notices_a_test_that_changes_a_surrounding_repository(tmp_path):
    from conftest import _genealogy_git_settings

    repo = make_repo(tmp_path)
    (repo / "basetemp").mkdir()
    read = _genealogy_git_settings(repo / "basetemp")
    before = read()
    git(repo, "config", "branch.x.remote", "origin")
    assert read() == before   # someone else's setting
    install_merge_drivers(str(repo))
    changed = read()
    assert changed != before
    install_hook(str(repo))
    assert read() != changed


@needs_git
def test_findings_say_when_no_driver_is_registered(tmp_path):
    repo = make_repo(tmp_path)
    assert git_launch_findings(str(repo)) == []
    (repo / ".gitattributes").write_text("data/log/*.jsonl merge=genealogy-jsonl\n", encoding="utf-8")
    message, = git_launch_findings(str(repo))
    assert "not registered in this clone" in message and "merge-driver install" in message


@needs_git
def test_the_hooks_take_a_python_from_any_path_literally(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    python = _python(tmp_path / "O'Neil $HOME -I 1 $(touch ran) `touch ran`" / "python3")
    monkeypatch.setattr(interpreter, "lasting_python", lambda: str(python))
    install_merge_drivers(str(repo))
    install_hook(str(repo))
    assert git_launch_findings(str(repo)) == []
    (repo / "a.txt").write_text("a", encoding="utf-8")
    git(repo, "add", "-A")
    result = subprocess.run(["git", "-C", str(repo), "commit", "-m", "x"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    python.unlink()
    again = subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "y"], capture_output=True, text=True)
    assert again.returncode != 0 and str(python) in again.stderr
    assert not list(tmp_path.rglob("ran"))


@needs_git
def test_the_hooks_run_no_driver_of_someone_else(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(interpreter, "lasting_python", lambda: BASE)
    install_hook(str(repo))
    git(repo, "config", "merge.genealogy-json.driver", "true %O %A %B; touch ran")
    result = subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "x"], capture_output=True, text=True)
    assert result.returncode == 0 and not (repo / "ran").exists(), result.stderr


def test_an_environment_first_on_the_path_does_not_hide_the_systems_python(places, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [str(places / "tmp")])
    plain = interpreter._plain
    monkeypatch.setattr(interpreter, "_plain", lambda path: plain(path).replace(plain(str(places)), "/box"))
    environment = _python(places / "repo" / ".venv" / "bin" / "python3")
    (places / "repo" / ".venv" / "pyvenv.cfg").write_text("", encoding="utf-8")
    dead = places / "stub" / "python3"
    dead.parent.mkdir()
    dead.write_text("#!/bin/sh\nexit 9\n", encoding="utf-8")
    dead.chmod(0o755)
    managed = _python(places / "share" / "uv" / "python" / "cpython-3.13" / "bin" / "python3")
    system = _python(places / "usr" / "bin" / "python3")
    monkeypatch.setattr(interpreter.sys, "base_prefix", str(managed.parent.parent))
    _running(monkeypatch, environment, managed)
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (environment.parent, dead.parent, system.parent))))
    assert lasting_python() == str(system)


@needs_git
def test_an_installed_engine_registers_only_a_python_that_has_it(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(interpreter, "__file__", str(tmp_path / "site" / "engine" / "core" / "interpreter.py"))
    bare = _python(tmp_path / "bare" / "python3")
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [])
    monkeypatch.setattr(interpreter, "_candidates", lambda: [str(bare)])
    with pytest.raises(RuntimeError, match="engine"):
        install_merge_drivers(str(repo))
    assert git(repo, "config", "--default", "", "--get", "merge.genealogy-json.driver").strip() == ""
    able = tmp_path / "able" / "python3"
    able.parent.mkdir()
    able.write_text(f'#!/bin/sh\nfor code; do :; done\nexec env PYTHONPATH="{ROOT}" "{BASE}" -c "$code"\n', encoding="utf-8")
    able.chmod(0o755)
    monkeypatch.setattr(interpreter, "_candidates", lambda: [str(bare), str(able)])
    assert interpreter.launch_command(str(repo)).endswith("-m engine") and "able" in interpreter.launch_command(str(repo))


@needs_git
def test_findings_know_a_driver_from_before_the_fallback_and_a_bare_name(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    python = _python(tmp_path / "py" / "python3")
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [])
    for kind in ("json", "jsonl", "news"):
        git(repo, "config", f"merge.genealogy-{kind}.driver", f"'{python}' -I -X utf8 cli.py merge-driver {kind} %O %A %B %P")
    message, = git_launch_findings(str(repo))
    assert "older" in message and "merge-driver install" in message
    monkeypatch.setattr(interpreter, "_temporary_roots", lambda: [str(tmp_path / "py")])
    monkeypatch.setenv("PATH", str(python.parent) + os.pathsep + os.environ["PATH"])
    for kind in ("json", "jsonl", "news"):
        git(repo, "config", f"merge.genealogy-{kind}.driver", f"python3 -I -X utf8 cli.py merge-driver {kind} %O %A %B %P")
    assert any("temporary place" in message for message in git_launch_findings(str(repo)))


def test_caches_of_other_systems_are_known(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    monkeypatch.setattr(interpreter.tempfile, "gettempdir", lambda: str(tmp_path / "link"))
    for path in ("/Users/ada/Library/Caches/uv/x/bin/python3", str(tmp_path / "xdg" / "uv" / "python3"),
                 str(tmp_path / "real" / "x" / "python3")):
        assert interpreter.is_temporary(path), path


@needs_git
@pytest.mark.parametrize("extra,said", [("<<<<<<< quoted in a note", "holds both sides"), ("\0", "only one side")])
def test_the_fallback_says_what_the_file_holds(tmp_path, monkeypatch, extra, said):
    python = _python(tmp_path / "py" / "python3")
    repo, file = _diverged(tmp_path, python, monkeypatch, dict(START, pl_a={"name": "from main"}),
                           dict(START, pl_a={"name": "from thread"}))
    git(repo, "checkout", "-q", "main")
    with open(file, "a", encoding="utf-8", newline="\n") as f:
        f.write(extra + "\n")
    git(repo, "commit", "-qam", "odd line")
    git(repo, "checkout", "-q", "thread")
    python.unlink()
    result = _rebase(repo)
    assert result.returncode != 0 and said in result.stderr
    assert said != "holds both sides" or {"from main", "from thread"} <= set(file.read_text(encoding="utf-8").split('"'))
