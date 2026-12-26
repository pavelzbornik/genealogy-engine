"""The Python that Git starts for the merge drivers and the hooks.

Git keeps the command for months. So it must not name a Python that disappears, such as one in uv's cache or in a
temporary folder. Without its driver, Git leaves a file unmerged with only one side in it.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import List, Optional

# Parts of a path, in lower case and with forward slashes, that only caches and temporary folders have.
_TEMPORARY_PARTS = ("/.cache/", "/library/caches/", "/uv/cache/", "/appdata/local/temp/")
DRIVER_KINDS = ("json", "jsonl", "news")
HOOK_MARKER = "# genealogy-engine-pre-commit"
GUARD_HOOKS = ("prepare-commit-msg", "pre-rebase")


def _temporary_roots() -> List[str]:
    roots = [tempfile.gettempdir(), "/tmp", "/var/tmp", os.environ.get("UV_CACHE_DIR"), os.environ.get("XDG_CACHE_HOME")]
    return [place for root in roots if root for place in dict.fromkeys((root, os.path.realpath(root)))]


def _plain(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").lower()


def is_temporary(path: str) -> bool:
    """Whether the file lies in a cache or a temporary folder, which may be emptied at any time."""
    plain = _plain(path)
    return any(part in plain for part in _TEMPORARY_PARTS) or any(
        plain.startswith(_plain(root) + "/") for root in _temporary_roots())


def _in_environment(path: str) -> bool:
    """Whether the Python belongs to a virtual environment. Those come and go with a project folder or a worktree."""
    folder = os.path.dirname(os.path.abspath(path))
    return any(os.path.isfile(os.path.join(place, "pyvenv.cfg")) for place in (folder, os.path.dirname(folder)))


def is_lasting(path: str) -> bool:
    return not is_temporary(path) and not _in_environment(path)


def _runs(path: str, needs_engine: bool = False) -> bool:
    code = "import sys; sys.exit(sys.version_info < (3, 9))"
    try:
        return subprocess.run([path, "-I", "-c", f"import engine; {code}" if needs_engine else code],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _candidates() -> List[str]:
    """The Pythons to choose from: those below this environment, then all on the PATH."""
    base = sys.base_prefix
    found = [getattr(sys, "_base_executable", None), sys.executable, os.path.join(base, "bin", "python3"),
             os.path.join(base, "python.exe")]
    # An active environment or a stub of the Windows Store may come first on the PATH and hide the system's Python.
    found += [shutil.which(name, path=folder) for folder in os.environ.get("PATH", "").split(os.pathsep) if folder
              for name in ("python3", "python")]
    return list(dict.fromkeys(p for p in found if p and os.path.isfile(p)))


def lasting_python(needs_engine: bool = False) -> str:
    """The Python below this environment, or the system's: the first that starts and stays.

    A Python that uv manages (in its data folder, not its cache) is the last choice. uv keeps it until it is uninstalled
    or replaced by a newer patch release, so it lasts, but not as surely as the system's. With `needs_engine`, only a
    Python that has the engine installed counts.
    """
    for path in sorted(_candidates(), key=lambda p: "/uv/python/" in _plain(p)):
        if is_lasting(path) and _runs(path, needs_engine):
            return path
    if needs_engine:
        raise RuntimeError(
            "Found no lasting Python that has the engine installed. Nothing was registered. Install the engine for the "
            "system's Python, or run this command from a checkout of the engine.")
    raise RuntimeError(
        f"Found no lasting Python for Git. {sys.executable} is in a temporary place, a cache or a virtual environment, and "
        "Git could not start it once that is gone. Nothing was registered. Install Python on the system, or run the command "
        "with one that stays, for example /usr/bin/python3.")


def require_repository_top(root: str, command: str, subfolder: bool = False) -> None:
    """Refuse to change the settings of a repository that only surrounds the workspace."""
    top = _git(root, "rev-parse", "--show-toplevel")
    if top and not subfolder and os.path.realpath(top) != os.path.realpath(root):
        raise RuntimeError(
            f"{root} is not the top of its Git repository, {top} is. Registering here would change that repository for "
            f"all its worktrees. If the workspace is meant to live in this folder of it, run `{command} --subfolder`.")


def launch_command(root: str, registered: str = "") -> str:
    """Shell command that starts this engine checkout for Git. The Python of a working `registered` command is kept."""
    current = _first_word(registered) if registered else ""
    cli = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "cli.py")
    installed = not os.path.isfile(cli)
    keep = current and os.path.isfile(current) and is_lasting(current) and _runs(current, installed)
    chosen = current if keep else lasting_python(needs_engine=True) if installed else lasting_python()
    py = shlex.quote(chosen.replace("\\", "/"))
    if installed:
        return f"{py} -I -X utf8 -m engine"
    top = _git(root, "rev-parse", "--show-toplevel") or root
    try:
        rel = os.path.relpath(cli, top)
        target = cli if rel.startswith("..") else rel
    except ValueError:
        target = cli
    return f'{py} -I -X utf8 {shlex.quote(target.replace(os.sep, "/"))}'


def _git(root: str, *args: str) -> str:
    try:
        proc = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def hook_file(root: str, name: str) -> str:
    """Path of a Git hook of the repository, or an empty text outside one."""
    path = _git(root, "rev-parse", "--git-path", f"hooks/{name}")
    return path if not path or os.path.isabs(path) else os.path.join(root, path)


def _read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def registered_hook_command(path: str) -> Optional[str]:
    """The command a managed hook starts."""
    text = _read_text(path)
    if HOOK_MARKER not in text:
        return None
    return next((line[len("exec "):] for line in text.splitlines() if line.startswith("exec ")), None)


def git_launch_findings(root: str) -> List[str]:
    """What is wrong with the Python registered for the merge drivers and the pre-commit hook, one text for each."""
    out = []
    hook = hook_file(root, "pre-commit")
    if not hook:
        return []
    drivers = [_git(root, "config", "--get", f"merge.genealogy-{kind}.driver") for kind in DRIVER_KINDS]
    hook_command = registered_hook_command(hook)
    for what, repair, commands in (("merge drivers", "merge-driver install", drivers),
                                   ("pre-commit hook", "hook install", [hook_command])):
        for path in dict.fromkeys(_first_word(command) for command in commands if command):
            place = path if os.path.isfile(path) else shutil.which(path)
            if not place or not is_lasting(place) or not _runs(place):
                state = ("does not exist" if not place else "is in a temporary place, a cache or a virtual environment"
                         if not is_lasting(place) else "does not start")
                out.append(f"Git's {what} start {path}, which {state}. Until this is repaired, don't merge or rebase. "
                           f"Repair it with the system's Python: python3 -I -X utf8 -m engine {repair}")
    if any(driver and "git merge-file" not in driver for driver in drivers) and not any("merge drivers" in m for m in out):
        out.append("Git's merge drivers were registered by an older engine. If one can't start, Git leaves only one side in "
                   "the file. Register them again: python3 -I -X utf8 -m engine merge-driver install")
    if not any(drivers) and "merge=genealogy-" in _read_text(os.path.join(root, ".gitattributes")):
        out.append("Git's merge drivers are not registered in this clone, so Git merges data files line by line and leaves "
                   "conflict markers even in the logs. Register them: python3 -I -X utf8 -m engine merge-driver install")
    absent = [name for name in GUARD_HOOKS if not os.path.exists(hook_file(root, name))]
    if hook_command and any(drivers) and absent:
        out.append(f"Git's {' and '.join(absent)} hook is not installed. It stops a rebase whose merge driver can't "
                   "start. Install it: python3 -I -X utf8 -m engine hook install")
    return out


def _first_word(command: str) -> str:
    try:
        return shlex.split(command)[0]
    except (ValueError, IndexError):
        return command.split(" ")[0]


# Runs in the hooks. It must work without any Python, because a missing one is what it looks for. The registered
# command begins with the quoted Python and " -I -X utf8 ". A driver without that is not the engine's.
GUARD_SCRIPT = """\
for kind in json jsonl news; do
  driver=$(git config --get "merge.genealogy-$kind.driver") || continue
  case "$driver" in *" -I -X utf8 "*) ;; *) continue ;; esac
  eval "set -- ${driver%% -I -X utf8 *}"
  if ! "$1" -I -c "" >/dev/null 2>&1; then
    echo "genealogy-engine: Git's merge driver can't start: $1" >&2
    echo "  A merge or rebase now would leave data files with only one side in them, so this stops here." >&2
    echo "  Repair it with the system's Python: python3 -I -X utf8 <engine>/cli.py merge-driver install" >&2
    echo "  In the middle of a rebase or merge: git rebase --abort or git merge --abort, repair, and start again." >&2
    exit 1
  fi
done
"""
