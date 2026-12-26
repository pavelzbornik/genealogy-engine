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
_TEMPORARY_PARTS = ("/.cache/", "/uv/cache/", "/appdata/local/temp/")
DRIVER_KINDS = ("json", "jsonl", "news")
HOOK_MARKER = "# genealogy-engine-pre-commit"
GUARD_HOOKS = ("prepare-commit-msg", "pre-rebase")


def _temporary_roots() -> List[str]:
    roots = [tempfile.gettempdir(), "/tmp", "/var/tmp", os.environ.get("UV_CACHE_DIR") or ""]
    return [root for root in roots if root]


def _plain(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").lower()


def is_temporary(path: str) -> bool:
    """Whether the file lies in a cache or a temporary folder, which may be emptied at any time."""
    plain = _plain(path)
    return any(part in plain for part in _TEMPORARY_PARTS) or any(
        plain.startswith(_plain(root) + "/") for root in _temporary_roots())


def _runs(path: str) -> bool:
    try:
        return subprocess.run([path, "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 9))"],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def lasting_python() -> str:
    """This Python, or the one below its environment, or the system's: the first that is no temporary copy."""
    found = [getattr(sys, "_base_executable", None), sys.executable, *map(shutil.which, ("python3", "python"))]
    for path in dict.fromkeys(p for p in found if p):
        if not is_temporary(path) and _runs(path):
            return path
    raise RuntimeError(
        f"Found no lasting Python for Git. {sys.executable} is in a temporary place or a cache, and Git could not start "
        "it once that is emptied. Nothing was registered. Install Python on the system, or run the command with one that "
        "stays, for example /usr/bin/python3.")


def launch_command(root: str) -> str:
    """Shell command that starts this engine checkout for Git."""
    py = shlex.quote(lasting_python().replace("\\", "/"))
    cli = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "cli.py")
    if not os.path.isfile(cli):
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


def _hook_command(path: str) -> Optional[str]:
    """The command a managed hook starts."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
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
    hook_command = _hook_command(hook)
    for what, repair, commands in (("merge drivers", "merge-driver install", drivers),
                                   ("pre-commit hook", "hook install", [hook_command])):
        for path in dict.fromkeys(_first_word(command) for command in commands if command):
            missing = not (os.path.isfile(path) or shutil.which(path))
            if missing or is_temporary(path):
                state = "does not exist" if missing else "is in a temporary place or a cache that may be emptied"
                out.append(f"Git's {what} start {path}, which {state}. Until this is repaired, don't merge or rebase. "
                           f"Repair it with the system's Python: python3 -I -X utf8 -m engine {repair}")
    absent = [name for name in GUARD_HOOKS if not os.path.exists(hook_file(root, name))]
    if hook_command and any(drivers) and absent:
        out.append(f"Git's {' and '.join(absent)} hook is not installed. It stops a rebase whose merge driver can't "
                   "start. Install it: python3 -I -X utf8 -m engine hook install")
    return out


def _first_word(command: str) -> str:
    try:
        return shlex.split(command.split(" -I ")[0])[0]
    except (ValueError, IndexError):
        return command.split(" ")[0]


# Runs in the hooks. It must work without any Python, because a missing one is what it looks for. The registered
# command begins with the quoted Python and " -I ", and Git itself hands the same text to a shell.
GUARD_SCRIPT = """\
for kind in json jsonl news; do
  driver=$(git config --get "merge.genealogy-$kind.driver") || continue
  eval "set -- ${driver%% -I *}"
  if ! "$1" -I -c "" >/dev/null 2>&1; then
    echo "genealogy-engine: Git's merge driver can't start: $1" >&2
    echo "  A merge or rebase now would leave data files with only one side in them, so this stops here." >&2
    echo "  Repair it with the system's Python: python3 -I -X utf8 <engine>/cli.py merge-driver install" >&2
    echo "  In the middle of a rebase or merge: git rebase --abort or git merge --abort, repair, and start again." >&2
    exit 1
  fi
done
"""
