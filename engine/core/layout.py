"""Workspace folder names: English, with the older Czech names kept until a workspace migrates (issue #17).

A workspace made before the rename has zdroje/, vyrezy/, dokumenty/, data/novinky.md (tracked) and the git-ignored
pracovni/. The whole workspace uses one spelling, decided once:

- English when project.json says {"layout": "english"} (`migrate` writes it);
- otherwise Czech while any Czech marker exists, tracked ones included, so a fresh clone or a new worktree without
  pracovni/ still puts the SQLite database and the write lock in pracovni/, where the other processes look;
- otherwise (a new workspace) English.

One decision for every folder means a stray English folder in an unmigrated workspace changes nothing, and the lock
never splits between pracovni/ and work/. Media lookups check both spellings, the workspace's own first.
"""
from __future__ import annotations

import json
import os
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


def is_unmigrated(root: PathLike) -> bool:
    """True while the workspace still uses the Czech names (see the module docstring for the rule)."""
    root = os.fspath(root)
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            if json.load(f).get("layout") == "english":
                return False
    except (OSError, ValueError, AttributeError):
        pass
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
