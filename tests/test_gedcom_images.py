"""Offline image checks for GEDCOM packages. All images are tiny synthetic ones made for the test."""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.core.gedcom_package as gp
from engine.core.gedcom_package import check_image

# 3x2 pixels, saved by an imaging library once and pasted here.
JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300100b0c0e0c0a100e0d0e1211101318281a181616183123251d283a33"
    "3d3c3933383740485c4e404457453738506d51575f626768673e4d71797064785c656763ffdb0043011112121815182f1a1a2f6342"
    "38426363636363636363636363636363636363636363636363636363636363636363636363636363636363636363636363636363ff"
    "c00011080002000303012200021101031101ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc4"
    "00b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433"
    "627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778"
    "797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8"
    "d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f0100030101010101010101010000000000000102030405060708090a"
    "0bffc400b51100020102040403040705040400010277000102031104052131061241510761711322328108144291a1b1c109233352"
    "f0156272d10a162434e125f11718191a262728292a35363738393a434445464748494a535455565758595a636465666768696a7374"
    "75767778797a82838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3"
    "d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8f9faffda000c03010002110311003f00928a28af18f58fffd9"
)
WEBP_LOSSY = bytes.fromhex(
    "524946463600000057454250565038202a000000b001009d012a0300020002c04c25a00274ba0005d40000fdc71ff856b987e61ed6"
    "ffdc199f575fe00000"
)
WEBP_LOSSLESS = bytes.fromhex("524946461a000000574542505650384c0e0000002f02400000071011fd0f4444ff03")


def png(width=3, height=2, rows=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = rows if rows is not None else b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


@pytest.fixture
def no_decoder(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)


def ok_decoder(path):
    return {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}[path.rsplit(".", 1)[1]], 3, 2


def bad_decoder(path):
    raise ValueError("broken pixels")


@pytest.mark.parametrize("name,data,fmt", [
    ("a.jpg", JPEG, "jpeg"), ("a.JPEG", JPEG, "jpeg"), ("a.png", png(), "png"),
    ("a.webp", WEBP_LOSSY, "webp"), ("b.webp", WEBP_LOSSLESS, "webp"),
])
def test_local_profile_reads_headers_without_a_decoder(tmp_path, no_decoder, name, data, fmt):
    res = check_image(_write(tmp_path, name, data), profile="local")
    assert res == {"status": "ok", "format": fmt, "width": 3, "height": 2, "decoded": False}


@pytest.mark.parametrize("name,data", [
    ("a.png", JPEG),                 # content disagrees with the name
    ("a.gif", b"GIF89a\x03\x00\x02\x00"),
    ("a.pdf", b"%PDF-1.4\n"),
    ("a.jpg", b"\xff\xd8\xff"),      # no frame header
    ("a.jpg", b""),
])
def test_wrong_or_unreadable_content_is_unsupported(tmp_path, no_decoder, name, data):
    for profile in ("local", "publication"):
        assert check_image(_write(tmp_path, name, data), profile=profile)["status"] == "unsupported_format"


def test_publication_needs_a_decoder(tmp_path, no_decoder):
    res = check_image(_write(tmp_path, "a.jpg", JPEG))
    assert res["status"] == "image_decoder_unavailable"
    assert "Pillow" in res["message"]


def test_publication_uses_the_injected_decoder(tmp_path, no_decoder):
    path = _write(tmp_path, "a.png", png())
    assert check_image(path, decoder=ok_decoder) == {"status": "ok", "format": "png", "width": 3, "height": 2,
                                                       "decoded": True}
    failed = check_image(path, decoder=bad_decoder)
    assert failed["status"] == "unsupported_format" and failed["decoded"] is False


def test_decoder_format_must_match_content(tmp_path, no_decoder):
    path = _write(tmp_path, "a.png", png())
    assert check_image(path, decoder=lambda p: ("jpeg", 3, 2))["status"] == "unsupported_format"


def test_pixel_caps_apply_from_the_header(tmp_path, no_decoder):
    tall = _write(tmp_path, "tall.png", png(width=1, height=12_001, rows=b""))
    wide_area = _write(tmp_path, "area.png", png(width=8000, height=7000, rows=b""))
    for path in (tall, wide_area):
        assert check_image(path, profile="local")["status"] == "unsupported_format"
        assert check_image(path, decoder=ok_decoder)["status"] == "unsupported_format"


def test_file_size_cap_and_non_regular_files(tmp_path, no_decoder, monkeypatch):
    monkeypatch.setattr(gp, "MAX_ENTRY_BYTES", 100)
    assert check_image(_write(tmp_path, "a.jpg", JPEG), profile="local")["status"] == "unsupported_format"
    monkeypatch.undo()
    target = _write(tmp_path, "real.png", png())
    (tmp_path / "link.png").symlink_to(target)
    assert check_image(str(tmp_path / "link.png"), profile="local")["status"] == "unsupported_format"
    assert check_image(str(tmp_path), profile="local")["status"] == "unsupported_format"
    assert check_image(str(tmp_path / "missing.png"), profile="local")["status"] == "unsupported_format"


@pytest.mark.parametrize("name,data", [("a.jpg", JPEG), ("a.png", png()), ("a.webp", WEBP_LOSSY),
                                       ("b.webp", WEBP_LOSSLESS)])
def test_real_decoder_accepts_valid_images(tmp_path, name, data):
    pytest.importorskip("PIL")
    res = check_image(_write(tmp_path, name, data))
    assert res["status"] == "ok" and res["decoded"] is True and (res["width"], res["height"]) == (3, 2)


CUT_PNG = png(width=40, height=30, rows=bytes(range(256)) * 15)[:-60]  # pixel data cut short
BAD_PNG = png(rows=b"\x09" * 20)  # pixel rows that do not match the header


@pytest.mark.parametrize("name,data", [
    ("cut.jpg", JPEG[:-60]),
    ("cut.png", CUT_PNG),
    ("bad.png", BAD_PNG),
])
def test_real_decoder_refuses_images_a_header_check_passes(tmp_path, name, data):
    pytest.importorskip("PIL")
    path = _write(tmp_path, name, data)
    assert check_image(path)["status"] == "unsupported_format"
    assert check_image(path, profile="local")["status"] == "unsupported_format"


@pytest.mark.parametrize("profile", ["local", "publication"])
@pytest.mark.parametrize("data,status", [
    (CUT_PNG, "unsupported_format"),
    (BAD_PNG, "unsupported_format"),
    (png(), "ok"),
], ids=["cut", "bad", "valid"])
def test_real_decoder_stays_strict_and_restores_pillow_settings(tmp_path, monkeypatch, profile, data, status):
    image = pytest.importorskip("PIL.Image")
    image_file = pytest.importorskip("PIL.ImageFile")
    # WeasyPrint enables truncated images for the whole process.
    monkeypatch.setattr(image_file, "LOAD_TRUNCATED_IMAGES", True)
    monkeypatch.setattr(image, "MAX_IMAGE_PIXELS", None)
    res = check_image(_write(tmp_path, "photo.png", data), profile=profile)
    assert res["status"] == status
    assert res["decoded"] is (status == "ok")
    assert image_file.LOAD_TRUNCATED_IMAGES is True
    assert image.MAX_IMAGE_PIXELS is None


def test_jpeg_frame_header_after_large_metadata_is_found(tmp_path, no_decoder):
    big_app = b"\xff\xe1" + (65_535).to_bytes(2, "big") + b"\0" * 65_533      # one full-size metadata segment
    data = JPEG[:2] + big_app * 2 + JPEG[2:]
    res = check_image(_write(tmp_path, "big.jpg", data), profile="local")
    assert res["status"] == "ok" and (res["width"], res["height"]) == (3, 2)
