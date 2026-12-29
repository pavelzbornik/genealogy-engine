"""Tests for browser-downloaded archive scan inspection and ingest helper."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.adapters.common.downloads import (
    ingest_downloads,
    list_downloads,
    resolve_downloads_dir,
)


def _touch(path: Path, data: bytes, mtime: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return path


@pytest.mark.parametrize("name", ["scan.JPG", "page.pdf", "page.png", "scan.tiff", "page.jp2", "page.webp"])
def test_error_page_is_not_a_scan_even_with_a_suffix(tmp_path, name):
    root = tmp_path / "downloads"
    source = _touch(root / name, b"<html>blocked</html>", time.time())
    target = tmp_path / "out"
    assert list_downloads(root) == []
    with pytest.raises(ValueError):
        ingest_downloads(target, downloads_dir=root, move=True)
    assert source.exists() and not target.exists()


def test_all_files_allows_notes_but_cannot_turn_an_error_into_a_scan(tmp_path):
    root = tmp_path / "downloads"
    note = _touch(root / "notes.txt", b"notes", time.time())
    target = tmp_path / "scan.jpg"
    with pytest.raises(ValueError):
        ingest_downloads(target, downloads_dir=root, all_files=True, move=True)
    assert note.exists() and not target.exists()
    ingest_downloads(tmp_path / "notes.txt", downloads_dir=root, all_files=True)
    assert (tmp_path / "notes.txt").read_bytes() == b"notes"


def test_ingest_does_not_substitute_or_move_an_older_scan_on_error(tmp_path):
    root = tmp_path / "downloads"
    older = _touch(root / "old.jpg", b"\xff\xd8\xffold", 100)
    latest = _touch(root / "new.jpg", b'{"error":"unavailable"}', 200)
    for options in ({}, {"count": 2}, {"all_files": True}):
        with pytest.raises(ValueError):
            ingest_downloads(tmp_path / "out", downloads_dir=root, move=True, **options)
        assert latest.exists() and older.exists() and not (tmp_path / "out").exists()


@pytest.mark.parametrize("suffix,header", [
    ("jpg", b"\xff\xd8\xff"), ("png", b"\x89PNG\r\n\x1a\n"), ("tif", b"MM\x00*"),
    ("webp", b"RIFF1234WEBP"), ("jp2", b"\x00\x00\x00\x0cjP  "), ("pdf", b"%PDF-1.7"),
])
def test_prefix_uses_scan_format_despite_misleading_suffix(tmp_path, suffix, header):
    root = tmp_path / "downloads"
    _touch(root / "page.png" if suffix == "jpg" else root / "page.jpeg", header, time.time())
    ingest_downloads(tmp_path / "out", downloads_dir=root, prefix="page")
    assert (tmp_path / "out" / f"page-01.{suffix}").read_bytes() == header


def test_resolve_downloads_dir_prefers_explicit_then_env(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    env_dir = tmp_path / "from_env"
    explicit.mkdir()
    env_dir.mkdir()
    monkeypatch.setenv("GENEALOGY_DOWNLOADS_DIR", str(env_dir))

    assert resolve_downloads_dir(str(explicit)) == explicit.resolve()
    assert resolve_downloads_dir(None) == env_dir.resolve()


def test_list_downloads_walks_nested_dirs_and_filters_incomplete(tmp_path):
    now = time.time()
    _touch(tmp_path / "sess1" / "uuid-a" / "scan1.jpg", b"\xff\xd8\xff\xe0one", now - 30)
    _touch(tmp_path / "sess2" / "uuid-b" / "scan2.png", b"\x89PNG\r\n\x1a\ntwo", now - 10)
    _touch(tmp_path / "sess2" / "uuid-c" / "partial.jpg.crdownload", b"partial", now - 5)
    _touch(tmp_path / "sess2" / "uuid-d" / "empty.jpg", b"", now - 4)
    _touch(tmp_path / "sess2" / "uuid-e" / "notes.txt", b"hello", now - 3)
    _touch(tmp_path / "sess2" / ".hidden.jpg", b"hidden", now - 2)

    items = list_downloads(tmp_path)
    assert [item["name"] for item in items] == ["scan2.png", "scan1.jpg"]

    all_items = list_downloads(tmp_path, all_files=True)
    assert [item["name"] for item in all_items] == ["notes.txt", "scan2.png", "scan1.jpg"]

    recent = list_downloads(tmp_path, since_seconds=15, now=now)
    assert [item["name"] for item in recent] == ["scan2.png"]

    matched = list_downloads(tmp_path, pattern="*scan1*")
    assert [item["name"] for item in matched] == ["scan1.jpg"]


def test_ingest_single_latest_scan_to_target_file(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    older = _touch(dl_dir / "s1" / "a.jpg", b"\xff\xd8\xff\xe0older-bytes", now - 20)
    newer = _touch(dl_dir / "s2" / "b.jpg", b"\xff\xd8\xff\xe0newer-bytes", now - 5)

    target_file = tmp_path / "work" / "trebon_sn042.jpg"
    res = ingest_downloads(target_file, downloads_dir=dl_dir, move=True)
    assert res["count"] == 1
    assert target_file.read_bytes() == b"\xff\xd8\xff\xe0newer-bytes"
    assert not newer.exists()
    assert older.exists()


def test_ingest_batch_with_prefix_preserves_chronological_order(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    _touch(dl_dir / "a" / "first.jpg", b"\xff\xd8\xff\xe0111", now - 30)
    _touch(dl_dir / "b" / "second.jpg", b"\xff\xd8\xff\xe0222", now - 20)
    _touch(dl_dir / "c" / "third.png", b"\x89PNG\r\n\x1a\n333", now - 10)

    dest_dir = tmp_path / "work" / "scans"
    res = ingest_downloads(dest_dir, downloads_dir=dl_dir, count=2, prefix="praha")
    assert res["count"] == 2
    assert [Path(item["dest"]).name for item in res["ingested"]] == ["praha-01.jpg", "praha-02.png"]
    assert (dest_dir / "praha-01.jpg").read_bytes() == b"\xff\xd8\xff\xe0222"
    assert (dest_dir / "praha-02.png").read_bytes() == b"\x89PNG\r\n\x1a\n333"


def test_ingest_dry_run_writes_nothing(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    src = _touch(dl_dir / "a" / "scan.jpg", b"\xff\xd8\xff\xe0abc", now - 5)
    dest_dir = tmp_path / "work" / "out"

    res = ingest_downloads(dest_dir, downloads_dir=dl_dir, count=1, move=True, dry_run=True)
    assert res["dry_run"] is True
    assert res["count"] == 1
    assert src.exists()
    assert not dest_dir.exists()


def test_cli_downloads_list_and_ingest(tmp_path, capsys):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    _touch(dl_dir / "sub" / "page_10.jpg", b"\xff\xd8\xff\xe0scan-data", now - 5)

    rc = main(["downloads", "list", "--dir", str(dl_dir), "--json"])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1
    assert listed[0]["name"] == "page_10.jpg"

    dest = tmp_path / "work" / "renamed.jpg"
    rc = main(["downloads", "ingest", str(dest), "--dir", str(dl_dir)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert dest.read_bytes() == b"\xff\xd8\xff\xe0scan-data"


def test_ingest_overwrite_rejects_duplicate_basenames_in_same_batch(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    s1 = _touch(dl_dir / "session-a" / "scan.jpg", b"\xff\xd8\xff\xe0one", now - 20)
    s2 = _touch(dl_dir / "session-b" / "scan.jpg", b"\xff\xd8\xff\xe0two", now - 10)
    dest_dir = tmp_path / "work" / "out"

    with pytest.raises(ValueError, match="same destination"):
        ingest_downloads(dest_dir, downloads_dir=dl_dir, count=2, move=True, overwrite=True)
    assert s1.exists() and s2.exists()
    assert not dest_dir.exists()


def test_list_and_ingest_sniffs_extensionless_browser_scans(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    _touch(dl_dir / "tab1" / "9f2a7c8b-opaque-uuid", b"\xff\xd8\xff\xe0jpeg-scan", now - 10)
    _touch(dl_dir / "tab1" / "plain-text-uuid", b"not an image at all", now - 5)

    items = list_downloads(dl_dir)
    assert len(items) == 1
    assert items[0]["name"] == "9f2a7c8b-opaque-uuid"
    assert items[0]["ext"] == ".jpg"

    dest_dir = tmp_path / "work" / "trebon"
    res = ingest_downloads(dest_dir, downloads_dir=dl_dir, count=1, prefix="sn")
    assert [Path(x["dest"]).name for x in res["ingested"]] == ["sn-01.jpg"]
    assert (dest_dir / "sn-01.jpg").read_bytes() == b"\xff\xd8\xff\xe0jpeg-scan"


def test_ingest_rejects_destination_overlapping_selected_source(tmp_path):
    dl_dir = tmp_path / "downloads"
    now = time.time()
    older = _touch(dl_dir / "scan-02.jpg", b"\xff\xd8\xff\xe0older", now - 20)
    newer = _touch(dl_dir / "scan-01.jpg", b"\xff\xd8\xff\xe0newer", now - 10)

    with pytest.raises(ValueError, match="selected source"):
        ingest_downloads(dl_dir, downloads_dir=dl_dir, count=2, prefix="scan", move=True, overwrite=True)
    assert older.read_bytes() == b"\xff\xd8\xff\xe0older"
    assert newer.read_bytes() == b"\xff\xd8\xff\xe0newer"
