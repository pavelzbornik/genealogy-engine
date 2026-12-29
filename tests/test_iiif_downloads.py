"""Offline IIIF downloads and resume checks."""
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main


JPEG = b"\xff\xd8\xff\xe0scan\xff\xd9"
MANIFEST = json.dumps({"items": [{"items": [{"items": [{"body": {
    "id": "http://images.invalid/page.jpg"
}}]}]}]}).encode()


@pytest.mark.parametrize("country", ["fr", "it"])
@pytest.mark.parametrize("saved", [False, True])
def test_invalid_canvas_is_never_reported_as_downloaded(country, saved, tmp_path, monkeypatch, capsys):
    dest = tmp_path / "scan_0001.jpg"
    page = b"<html>private error page</html>"
    if saved:
        dest.write_bytes(page)
    fetch = Mock(side_effect=[BytesIO(MANIFEST), BytesIO(page)])
    monkeypatch.setattr("urllib.request.urlopen", fetch)
    args = [country, "iiif", "http://books.invalid/private", "--out", str(tmp_path)]
    assert main(args) == 1
    result = capsys.readouterr()
    assert not result.out and "canvas 1" in result.err and "private" not in result.err
    if saved:
        assert dest.read_bytes() == page and fetch.call_count == 1
        dest.rename(tmp_path / "saved-error")
    else:
        assert not list(tmp_path.iterdir())

    fetch.side_effect = [BytesIO(MANIFEST), BytesIO(JPEG), BytesIO(MANIFEST)]
    assert main(args) == 0
    assert main(args) == 0  # Resume without requesting the image again.
    assert dest.read_bytes() == JPEG


def test_iiif_preserves_unrelated_temporary_file_on_download(tmp_path, monkeypatch):
    partial = tmp_path / "scan_0001.jpg.tmp"
    partial.write_bytes(b"other download")
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=[BytesIO(MANIFEST), BytesIO(JPEG)]))
    assert main(["fr", "iiif", "http://books.invalid/manifest", "--out", str(tmp_path)]) == 0
    assert partial.read_bytes() == b"other download"
