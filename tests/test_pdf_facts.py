"""Page count and trim size of a rendered PDF, read with the standard library (spec: Layout facts)."""
from __future__ import annotations

import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.core.pdf_facts import pdf_facts  # noqa: E402


def _plain_pdf(pages: int, box=(0, 0, 595.28, 841.89)) -> bytes:
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = [b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
            f"2 0 obj << /Type /Pages /Kids [{kids}] /Count {pages} >> endobj".encode()]
    objs += [f"{3 + i} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [{' '.join(map(str, box))}] >> endobj".encode()
             for i in range(pages)]
    return b"%PDF-1.7\n" + b"\n".join(objs) + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def _object_stream_pdf(pages: int) -> bytes:
    """Page tree inside a Flate-compressed object stream, as WeasyPrint writes it."""
    body = (f"<< /Type /Pages /Kids [5 0 R] /Count {pages} >> "
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1984.25 1417.32] >>").encode()
    stream = zlib.compress(body)
    return (b"%PDF-1.7\n1 0 obj << /Type /ObjStm /N 2 /First 8 /Filter /FlateDecode /Length "
            + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream\nendobj\n%%EOF\n")


def test_plain_page_tree():
    assert pdf_facts(_plain_pdf(3)) == {"pages": 3, "media_mm": [210.0, 297.0], "trim_mm": [210.0, 297.0]}


def test_compressed_object_stream():
    assert pdf_facts(_object_stream_pdf(48)) == {"pages": 48, "media_mm": [700.0, 500.0], "trim_mm": [700.0, 500.0]}


def test_nested_page_trees_report_the_root_count():
    data = _plain_pdf(2).replace(b"/Count 2 >> endobj", b"/Count 2 >> endobj\n9 0 obj << /Type /Pages /Count 7 >> endobj")
    assert pdf_facts(data)["pages"] == 7


def test_not_a_pdf():
    assert pdf_facts(b"hello") is None


def test_a_corrupt_stream_is_skipped():
    data = _plain_pdf(1) + b"\nstream\n\x00\x01garbage\nendstream\n"
    assert pdf_facts(data)["pages"] == 1


def test_trim_box_is_reported_apart_from_the_sheet():
    data = _plain_pdf(1, box=(0, 0, 2001.26, 1434.33)).replace(
        b"/MediaBox", b"/TrimBox [8.5 8.5 1992.76 1425.83] /MediaBox")
    assert pdf_facts(data) == {"pages": 1, "media_mm": [706.0, 506.0], "trim_mm": [700.0, 500.0]}


def test_a_pdf_without_a_page_tree():
    assert pdf_facts(b"%PDF-1.7\n%%EOF\n") is None
