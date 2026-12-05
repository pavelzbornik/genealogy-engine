"""English workspace folder and file names, with the older Czech names read as fallbacks (issue #17)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import layout  # noqa: E402

PAIRS = [("work", "work", "pracovni"), ("sources", "sources", "zdroje"), ("crops", "crops", "vyrezy"),
         ("documents", "documents", "dokumenty")]


@pytest.mark.parametrize("kind,new,old", PAIRS)
def test_a_new_workspace_uses_the_english_folders(tmp_path, kind, new, old):
    assert layout.folder(tmp_path, kind) == str(tmp_path / new)


@pytest.mark.parametrize("marker", ["zdroje", "vyrezy", "dokumenty", "pracovni", "data/novinky.md", "data/fary.json"])
@pytest.mark.parametrize("kind,new,old", PAIRS)
def test_any_czech_marker_keeps_every_folder_czech(tmp_path, marker, kind, new, old):
    # A fresh clone has the LFS media folders but not the git-ignored pracovni/: the lock and db must still go there.
    path = tmp_path / marker
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir() if "." not in marker else path.write_text("{}", encoding="utf-8")
    assert layout.is_unmigrated(tmp_path)
    assert layout.folder(tmp_path, kind) == str(tmp_path / old)


def test_a_stray_english_folder_does_not_flip_an_unmigrated_workspace(tmp_path):
    (tmp_path / "zdroje").mkdir(), (tmp_path / "work").mkdir()
    assert layout.folder(tmp_path, "work") == str(tmp_path / "pracovni")


def test_the_project_marker_written_by_migrate_means_english(tmp_path):
    (tmp_path / "zdroje").mkdir()
    (tmp_path / "project.json").write_text('{"layout": "english"}', encoding="utf-8")
    assert not layout.is_unmigrated(tmp_path)
    assert layout.folder(tmp_path, "sources") == str(tmp_path / "sources")


def test_media_is_found_in_either_folder_the_workspaces_own_first(tmp_path):
    (tmp_path / "crops").mkdir(), (tmp_path / "vyrezy").mkdir()
    for folder, name in (("vyrezy", "r1.jpg"), ("crops", "r2.jpg"), ("vyrezy", "both.jpg"), ("crops", "both.jpg")):
        (tmp_path / folder / name).write_bytes(folder.encode())
    assert layout.find_media(tmp_path, "crops", "r1.jpg") == str(tmp_path / "vyrezy" / "r1.jpg")
    assert layout.find_media(tmp_path, "crops", "r2.jpg") == str(tmp_path / "crops" / "r2.jpg")
    assert layout.find_media(tmp_path, "crops", "r3.jpg") is None
    # vyrezy/ makes this an unmigrated workspace, so its own (Czech) copy wins over a stray English one
    assert layout.find_media(tmp_path, "crops", "both.jpg") == str(tmp_path / "vyrezy" / "both.jpg")


def test_media_path_prefixes_name_both_spellings():
    assert layout.media_heads("sources") == ("sources", "zdroje")
    assert layout.media_heads("crops") == ("crops", "vyrezy")


def test_db_and_work_dir_follow_the_workspace_layout(tmp_path, monkeypatch):
    from engine.core.db import default_db_path
    from engine.core.storage import CanonicalStore
    monkeypatch.delenv("GENEALOGY_ENGINE_DB", raising=False)
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "zdroje").mkdir(parents=True), new.mkdir()   # a fresh clone: LFS media, no git-ignored pracovni/
    assert default_db_path(str(old)) == str(old / "pracovni" / "engine.sqlite")
    assert default_db_path(str(new)) == str(new / "work" / "engine.sqlite")
    assert CanonicalStore(str(old)).work_dir == str(old / "pracovni")
    assert CanonicalStore(str(new)).work_dir == str(new / "work")


def test_record_media_goes_to_the_workspace_folders(tmp_path):
    import shutil
    from engine.adapters.common.vyrez import save_record_media
    if not (shutil.which("magick") or shutil.which("convert")):
        pytest.skip("needs ImageMagick")
    src = tmp_path / "scan.png"
    import subprocess
    subprocess.run([shutil.which("magick") or shutil.which("convert"), "-size", "20x20", "xc:white", str(src)], check=True)
    new, old = tmp_path / "new", tmp_path / "old"
    new.mkdir(), (old / "zdroje").mkdir(parents=True), (old / "vyrezy").mkdir()
    a = save_record_media(str(new), str(src), "r1")
    b = save_record_media(str(old), str(src), "r1")
    assert a["full"] == str(new / "sources" / "r1.jpg") and a["preview"] == str(new / "crops" / "r1.jpg")
    assert b["full"] == str(old / "zdroje" / "r1.jpg") and b["preview"] == str(old / "vyrezy" / "r1.jpg")


# --- review round 2: the decision comes from project.json, so it never flips during a workspace's life --------------
def test_a_workspace_with_project_json_but_no_marker_is_czech(tmp_path):
    # init made the Czech layout until the English one; its empty folders aren't in a fresh clone, so only
    # project.json tells: no "layout": "english" means Czech, before and after the first media file arrives.
    (tmp_path / "project.json").write_text('{"id": "x"}', encoding="utf-8")
    assert layout.folder(tmp_path, "work") == str(tmp_path / "pracovni")
    (tmp_path / "sources").mkdir()
    assert layout.folder(tmp_path, "work") == str(tmp_path / "pracovni")


def test_without_project_json_the_folders_decide(tmp_path):
    assert layout.folder(tmp_path, "work") == str(tmp_path / "work")
    (tmp_path / "zdroje").mkdir()
    assert layout.folder(tmp_path, "work") == str(tmp_path / "pracovni")


INLINE_COPIES = [("engine.adapters.common.vyrez", "_folder"), ("engine.adapters.cz.aron_img", "_workspace_folder"),
                 ("engine.adapters.cz.portafontium", "_workspace_folder"), ("engine.adapters.cz.cuzk_mapy", "_workspace_folder")]


@pytest.mark.parametrize("module,func", INLINE_COPIES)
@pytest.mark.parametrize("setup", ["empty", "project", "project_english", "project_broken", "project_list", "project_dir",
                                   "zdroje", "pracovni", "fary"])
def test_the_inline_copies_of_the_rule_agree_with_layout(module, func, setup, tmp_path, monkeypatch):
    import importlib
    monkeypatch.setattr(sys, "argv", ["x.py", "info"])   # portafontium exits at import on a short argv
    fn = getattr(importlib.import_module(module), func)
    if setup == "project_dir":
        (tmp_path / "project.json").mkdir()   # exists but cannot be read: an existing workspace, Czech
    elif setup.startswith("project"):
        (tmp_path / "project.json").write_text({"project_english": '{"layout": "english"}', "project_broken": "{",
                                                "project_list": "[]"}.get(setup, "{}"))
    elif setup == "fary":
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "fary.json").write_text("{}")
    elif setup != "empty":
        (tmp_path / setup).mkdir()
    expected = layout.folder(tmp_path, "work")
    assert fn(str(tmp_path), "work", "pracovni") == expected
    monkeypatch.setitem(sys.modules, "engine.core.layout", None)   # the fallback, without the engine package
    assert fn(str(tmp_path), "work", "pracovni") == expected


@pytest.mark.parametrize("content", ["{", "[]", "null"])
def test_a_broken_or_odd_project_json_counts_as_an_existing_czech_workspace(tmp_path, content):
    (tmp_path / "project.json").write_text(content, encoding="utf-8")
    assert layout.is_unmigrated(tmp_path)
