"""Workspace folder and file names: English, with the older Czech names read as fallbacks (issue #17).

A workspace made before the rename has pracovni/, zdroje/, vyrezy/, dokumenty/ and data/novinky.md, and keeps using
them until `migrate` renames them. So the Czech name wins while it exists: an English folder that appears by accident
in an unmigrated workspace (a scratch file written to work/) must not move the database or the write lock away from
pracovni/, where other processes still look. Media lookups check both folders.
"""
from __future__ import annotations

import os
from typing import Optional, Tuple, Union

PathLike = Union[str, "os.PathLike[str]"]

# kind: (English folder, older Czech folder)
FOLDERS = {
    "work": ("work", "pracovni"),           # scratch files, the SQLite projection, caches (git-ignored)
    "sources": ("sources", "zdroje"),       # full-resolution scans
    "crops": ("crops", "vyrezy"),           # web-size crops of records
    "documents": ("documents", "dokumenty"),
}
# kind: (English path, older Czech path), relative to the workspace root
FILES = {
    "news": ("data/news.md", "data/novinky.md"),
}


def folder(root: PathLike, kind: str) -> str:
    """The folder to use: the Czech one while it exists (unmigrated workspace), else the English one."""
    new, old = (os.path.join(os.fspath(root), name) for name in FOLDERS[kind])
    return old if os.path.isdir(old) else new


def folder_name(root: PathLike, kind: str) -> str:
    """The folder's name as it appears in record paths of this workspace (sources or zdroje ...)."""
    return os.path.basename(folder(root, kind))


def find_media(root: PathLike, kind: str, rel: str) -> Optional[str]:
    """The existing file `rel` under the English or the Czech folder, or None."""
    for name in FOLDERS[kind]:
        path = os.path.join(os.fspath(root), name, rel)
        if os.path.isfile(path):
            return path
    return None


def media_heads(kind: str) -> Tuple[str, ...]:
    """Both spellings of a folder, for record paths such as zdroje/<key>.jpg or sources/<key>.jpg."""
    return FOLDERS[kind]


def news_file(root: PathLike) -> str:
    """data/novinky.md while it exists (unmigrated workspace), else data/news.md."""
    new, old = (os.path.join(os.fspath(root), *rel.split("/")) for rel in FILES["news"])
    return old if os.path.exists(old) else new
