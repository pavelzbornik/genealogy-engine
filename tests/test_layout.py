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
def test_a_new_workspace_uses_the_english_folder(tmp_path, kind, new, old):
    assert layout.folder(tmp_path, kind) == str(tmp_path / new)


@pytest.mark.parametrize("kind,new,old", PAIRS)
def test_an_unmigrated_workspace_keeps_its_czech_folder(tmp_path, kind, new, old):
    (tmp_path / old).mkdir()
    assert layout.folder(tmp_path, kind) == str(tmp_path / old)


@pytest.mark.parametrize("kind,new,old", PAIRS)
def test_the_czech_folder_wins_until_the_workspace_is_migrated(tmp_path, kind, new, old):
    # An English folder that appears by accident must not move the db or the lock away from pracovni/.
    (tmp_path / old).mkdir(), (tmp_path / new).mkdir()
    assert layout.folder(tmp_path, kind) == str(tmp_path / old)


def test_media_is_found_in_either_folder(tmp_path):
    (tmp_path / "crops").mkdir(), (tmp_path / "vyrezy").mkdir()
    (tmp_path / "vyrezy" / "r1.jpg").write_bytes(b"x")
    (tmp_path / "crops" / "r2.jpg").write_bytes(b"x")
    assert layout.find_media(tmp_path, "crops", "r1.jpg") == str(tmp_path / "vyrezy" / "r1.jpg")
    assert layout.find_media(tmp_path, "crops", "r2.jpg") == str(tmp_path / "crops" / "r2.jpg")
    assert layout.find_media(tmp_path, "crops", "r3.jpg") is None


def test_news_file_falls_back_to_novinky(tmp_path):
    (tmp_path / "data").mkdir()
    assert layout.news_file(tmp_path) == str(tmp_path / "data" / "news.md")
    (tmp_path / "data" / "novinky.md").write_text("x", encoding="utf-8")
    assert layout.news_file(tmp_path) == str(tmp_path / "data" / "novinky.md")
    (tmp_path / "data" / "news.md").write_text("x", encoding="utf-8")
    assert layout.news_file(tmp_path) == str(tmp_path / "data" / "novinky.md")   # until migrate renames it


def test_media_path_prefixes_name_both_spellings():
    assert layout.media_heads("sources") == ("sources", "zdroje")
    assert layout.media_heads("crops") == ("crops", "vyrezy")


def test_db_and_work_dir_follow_the_workspace_layout(tmp_path, monkeypatch):
    from engine.core.db import default_db_path
    from engine.core.storage import CanonicalStore
    monkeypatch.delenv("GENEALOGY_ENGINE_DB", raising=False)
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "pracovni").mkdir(parents=True), new.mkdir()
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
