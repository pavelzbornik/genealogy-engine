"""Workspace folder names: English, with the older Czech names kept until a workspace migrates (issue #17).

The whole workspace uses one spelling, decided from project.json, which is tracked and never appears by accident:

- English when project.json says {"layout": "english"} (`init` and `migrate` write it);
- Czech when project.json exists without it: every workspace made before the English names, including a fresh clone
  whose empty Czech folders Git did not keep, and one that has no media yet;
- with no project.json (a folder that is not an initialized workspace), Czech while any Czech folder or file exists,
  else English.

So the decision never flips during a workspace's life (a first committed scan, a stray work/ folder), and the SQLite
database and the write lock never split between pracovni/ and work/. Media lookups check both spellings, the
workspace's own first.
"""
from __future__ import annotations

import json
import os
import subprocess
from functools import lru_cache
from typing import Optional, Tuple, Union

PathLike = Union[str, "os.PathLike[str]"]

# kind: (English folder, older Czech folder)
FOLDERS = {
    "work": ("work", "pracovni"),           # scratch files, the SQLite projection, the write lock (git-ignored)
    "sources": ("sources", "zdroje"),       # full-resolution scans
    "crops": ("crops", "vyrezy"),           # web-size crops of records
    "documents": ("documents", "dokumenty"),
}
# Any of these means the workspace has not been migrated (tracked ones first; pracovni/ is git-ignored).
CZECH_MARKERS = ("zdroje", "vyrezy", "dokumenty", os.path.join("data", "novinky.md"), os.path.join("data", "fary.json"),
                 "pracovni")


@lru_cache(maxsize=32)
def _says_english(path: str, *_state: int) -> bool:
    """Whether this version of a project.json names the English layout. A book asks once for each record."""
    with open(path, encoding="utf-8-sig") as f:
        project = json.load(f)
    return isinstance(project, dict) and project.get("layout") == "english"


def is_unmigrated(root: PathLike) -> bool:
    """True while the workspace still uses the Czech names (see the module docstring for the rule)."""
    root = os.fspath(root)
    path = os.path.join(root, "project.json")
    try:
        state = os.stat(path)
        return not _says_english(path, state.st_mtime_ns, state.st_size, state.st_ino)
    except FileNotFoundError:
        pass   # no project.json: decide from the folders
    except (OSError, ValueError):
        return True   # an unreadable or broken project.json is an existing workspace, not an English one
    return any(os.path.exists(os.path.join(root, m)) for m in CZECH_MARKERS)


def folder(root: PathLike, kind: str) -> str:
    """The folder of this kind in this workspace."""
    new, old = FOLDERS[kind]
    return os.path.join(os.fspath(root), old if is_unmigrated(root) else new)


def folder_name(root: PathLike, kind: str) -> str:
    """The folder's name as it appears in record paths of this workspace (sources or zdroje ...)."""
    return os.path.basename(folder(root, kind))


def find_media(root: PathLike, kind: str, rel: str) -> Optional[str]:
    """The existing file `rel` under either spelling of the folder, the workspace's own first, or None."""
    names = FOLDERS[kind][::-1] if is_unmigrated(root) else FOLDERS[kind]
    for name in names:
        path = os.path.join(os.fspath(root), name, rel)
        if os.path.isfile(path):
            return path
    return None


def media_heads(kind: str) -> Tuple[str, ...]:
    """Both spellings of a folder, for record paths such as zdroje/<key>.jpg or sources/<key>.jpg."""
    return FOLDERS[kind]


def parishes_file(root: PathLike) -> str:
    """The workspace's parish file (cz/parishes.py writes it, coverage reads it): data/fary.json, with Czech keys,
    while the workspace uses the Czech names, data/parishes.json in an English one; but the other one if only it
    exists, so the two readers never look at different files."""
    data = os.path.join(os.fspath(root), "data")
    names = ("fary.json", "parishes.json") if is_unmigrated(root) else ("parishes.json", "fary.json")
    chosen, other = (os.path.join(data, n) for n in names)
    return other if not os.path.exists(chosen) and os.path.exists(other) else chosen


def main_checkout(root: PathLike) -> Optional[str]:
    """This workspace's folder in the repository's main checkout when `root` is in a linked Git worktree, else None
    (the main checkout itself, no repository, no git, a bare repository)."""
    root = os.fspath(root)
    # a hook's GIT_DIR and friends would answer for another repository
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_PREFIX")}

    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=20)
        return done.stdout.rstrip("\n") if done.returncode == 0 else ""

    try:
        found = git("rev-parse", "--git-dir", "--git-common-dir").split("\n")
        if len(found) != 2:
            return None
        git_dir, common = (os.path.realpath(os.path.join(root, p)) for p in found)
        if git_dir == common:
            return None
        if os.path.basename(common) == ".git":
            top = os.path.dirname(common)
        else:   # a submodule's repository lives in .git/modules/<name> and names its checkout in core.worktree
            top = git("--git-dir", common, "config", "--get", "core.worktree")
            if not top:
                return None
            top = os.path.join(common, top)
        folder = os.path.normpath(os.path.join(top, git("rev-parse", "--show-prefix")))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return folder if os.path.isdir(folder) else None
