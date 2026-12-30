"""Book pictures must be safe even when the optional converter cannot help."""
from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path
from urllib.request import url2pathname

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core import export_book


def segment(marker, data):
    return bytes((255, marker)) + (len(data) + 2).to_bytes(2, "big") + data


def picture(uri):
    if uri.startswith("data:image/jpeg;base64,"):
        return base64.b64decode(uri.split(",", 1)[1])
    assert uri.startswith("file://")
    return Path(url2pathname(uri[7:])).read_bytes()


@pytest.mark.parametrize("converter", ["missing", "failed", "no-output", "launch-error", "no-thumbnails"])
def test_fallback_keeps_the_picture_and_tracks_the_original(tmp_path, monkeypatch, converter):
    jpeg = (ROOT / "tests/fixtures/publication/ashwell/media/tom-1950.jpg").read_bytes()
    comment = segment(0xFE, b"private camera note")
    original = jpeg[:2] + comment + segment(0xED, b"private caption") + jpeg[2:-2] + comment + jpeg[-2:]
    source = tmp_path / "photo.JPEG"
    source.write_bytes(original)
    cache = tmp_path / "thumbs"
    calls = []

    def convert(command, **kwargs):
        calls.append(command)
        if converter == "launch-error":
            raise FileNotFoundError("converter disappeared")
        if converter == "failed":
            Path(command[-1]).write_bytes(b"partial")
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(export_book.shutil, "which", lambda name: None if converter == "missing" else name)
    monkeypatch.setattr(export_book.subprocess, "run", convert)
    used = set()
    token = export_book._USED_IMAGES.set(used)
    try:
        uri = export_book._prepare_image_uri(str(source), "" if converter == "no-thumbnails" else str(cache))
    finally:
        export_book._USED_IMAGES.reset(token)
    assert len(calls) == int(converter not in ("missing", "no-thumbnails"))
    assert used == {str(source)}
    assert source.read_bytes() == original
    assert picture(uri) == jpeg
    assert all(path.read_bytes() == jpeg for path in cache.glob("*"))


def test_fallback_keeps_only_display_information_from_camera_headers(tmp_path, monkeypatch):
    # Little-endian TIFF with orientation 6 (rotate clockwise) and an artist name.
    exif = (b"Exif\0\0II*\0\x08\0\0\0\x02\0"
            b"\x12\x01\x03\0\x01\0\0\0\x06\0\0\0"
            b"\x3b\x01\x02\0\x08\0\0\0\x26\0\0\0\0\0\0\0Private\0")
    adobe = segment(0xEE, b"Adobe\0d\0\0\0\0\x02")  # YCCK color transform
    scan = b"\xff\xda\x00\x02abc\xff\x00\xfe\xff\xd0def\xff\xd9"
    source = tmp_path / "scan.jpg"
    source.write_bytes(b"\xff\xd8" + segment(0xE1, exif) + adobe + scan)
    monkeypatch.setattr(export_book.shutil, "which", lambda name: None)
    data = picture(export_book._prepare_image_uri(str(source), str(tmp_path / "cache")))
    assert b"Private" not in data and adobe in data and data.endswith(scan)
    assert b"\x12\x01\x03\0\x01\0\0\0\x06\0\0\0" in data

    # The print box uses the stored dimensions, even when the displayed axes swap.
    photo = {"path": str(source), "width_px": 80, "height_px": 40}
    markup = export_book._render_story_photos([photo], None, "print")
    assert "object-fit:contain" in markup
