"""Offline unit tests for AHMP new catalogue URLs (ahmp_scan.py and ahmp_links.py)."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CZ_DIR = ROOT / "engine" / "adapters" / "cz"
COMMON_DIR = ROOT / "engine" / "adapters" / "common"
for _p in (str(ROOT), str(CZ_DIR), str(COMMON_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def test_ahmp_scan_uses_new_digi_book_permalink():
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(CZ_DIR / "ahmp_scan.py"), "--help"],
        capture_output=True, text=True, encoding="utf-8",
    )
    help_text = r.stdout + r.stderr
    assert "digi.ahmp.cz/pragapublica/permalink/" in help_text
    assert "https://katalog.ahmp.cz/pragapublica/permalink?xid=" not in help_text
    src = (CZ_DIR / "ahmp_scan.py").read_text(encoding="utf-8")
    assert "https://digi.ahmp.cz/pragapublica/permalink/{xid}" in src


def test_ahmp_links_convert_preserves_book_case_and_handles_missing():
    ahmp_links = importlib.import_module("ahmp_links")

    book = "ABCDEF0123456789ABCDEF0123456789"
    scan_uuid = "0123456789abcdef0123456789abcdef"
    mapping = {book.upper(): {"7": scan_uuid}}

    sample = (
        f"a https://katalog.ahmp.cz/pragapublica/permalink?xid={book}&scan=7 b "
        f"https://digi.ahmp.cz/pragapublica/permalink?xid={book.lower()}&amp;scan=7 c "
        f"https://digi.ahmp.cz/pragapublica/permalink?xid={book}&scan=8 d "
        f"https://katalog.ahmp.cz/pragapublica/permalink?xid={book} e "
        f"https://digi.ahmp.cz/pragapublica/permalink?xid=11111111111111111111111111111111&scan=1"
    )
    updated, count, unmapped = ahmp_links.convert_links(sample, mapping)
    expected = f"https://digi.ahmp.cz/pragapublica/permalink/{book}/{scan_uuid}"

    assert count == 3
    assert expected in updated
    assert f"https://digi.ahmp.cz/pragapublica/permalink/{book.lower()}/{scan_uuid}" in updated
    assert f"https://digi.ahmp.cz/pragapublica/permalink/{book} e" in updated
    assert len(unmapped) == 2
    assert "scan=8" in updated and "xid=11111111111111111111111111111111&scan=1" in updated
    # Already-new links are unchanged
    assert ahmp_links.convert_links(expected, mapping) == (expected, 0, [])

    # Links with extra unexpected query parameters are left untouched and reported as unmapped
    extra = (
        f"x https://digi.ahmp.cz/pragapublica/permalink?xid={book}&lang=cs "
        f"y https://digi.ahmp.cz/pragapublica/permalink?xid={book}&foo=1&scan=7"
    )
    extra_out, extra_count, extra_unmapped = ahmp_links.convert_links(extra, mapping)
    assert extra_out == extra
    assert extra_count == 0
    assert len(extra_unmapped) == 2

    # Valid links surrounded by markdown punctuation (period, backticks, angle brackets) still convert
    md = (
        f"See https://katalog.ahmp.cz/pragapublica/permalink?xid={book}&scan=7. "
        f"`https://digi.ahmp.cz/pragapublica/permalink?xid={book}&scan=7` "
        f"<https://katalog.ahmp.cz/pragapublica/permalink?xid={book}&scan=7>"
    )
    md_out, md_count, md_unmapped = ahmp_links.convert_links(md, mapping)
    assert md_count == 3 and md_unmapped == []
    assert md_out == f"See {expected}. `{expected}` <{expected}>"


def test_ahmp_links_cli_dry_run_and_write(tmp_path):
    book = "ABCDEF0123456789ABCDEF0123456789"
    scan_uuid = "0123456789abcdef0123456789abcdef"
    map_path = tmp_path / "map.json"
    doc_path = tmp_path / "notes.md"
    map_path.write_text(json.dumps({book: {"7": scan_uuid.upper()}}), encoding="utf-8")
    original = f"old https://katalog.ahmp.cz/pragapublica/permalink?xid={book}&scan=7\r\n"
    doc_path.write_bytes(original.encode("utf-8"))

    cmd = [sys.executable, "-X", "utf8", str(CZ_DIR / "ahmp_links.py")]
    r_dry = subprocess.run(cmd + [str(map_path), str(doc_path)], capture_output=True, text=True, encoding="utf-8")
    assert r_dry.returncode == 0, r_dry.stderr
    assert doc_path.read_bytes() == original.encode("utf-8")
    assert "converted 1" in r_dry.stdout

    r_write = subprocess.run(
        cmd + [str(map_path), str(doc_path), "--write"], capture_output=True, text=True, encoding="utf-8"
    )
    assert r_write.returncode == 0, r_write.stderr
    after = doc_path.read_bytes().decode("utf-8")
    assert f"https://digi.ahmp.cz/pragapublica/permalink/{book}/{scan_uuid}" in after
    assert after.endswith("\r\n")
    assert "Total converted: 1." in r_write.stdout
