"""Offline IIIF downloads, including the first request in a fresh CLI process."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import time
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


@pytest.mark.parametrize("country", ["fr", "it"])
@pytest.mark.parametrize("stop", [None, "books.invalid", "images.invalid"])
def test_iiif_brake_in_fresh_process(country, stop, tmp_path):
    # The pytest fixture imports the brake. Start the real CLI with only the
    # transport stubbed, so http.client must reserve its own slots before I/O.
    state = tmp_path / "state"
    state.mkdir()
    if stop:
        (state / f"{stop}.json").write_text(json.dumps({"stop": time.time() + 300}))
    (tmp_path / "sitecustomize.py").write_text(f"""
import io, socket
from pathlib import Path
class OfflineSocket:
    def __init__(self, address, *args, **kwargs):
        self.host = address[0]
        Path(self.host + '.sent').touch()
    def sendall(self, data): pass
    def close(self): pass
    def setsockopt(self, *args): pass
    def makefile(self, *args):
        body = {MANIFEST!r} if self.host == 'books.invalid' else {JPEG!r}
        return io.BytesIO(b'HTTP/1.0 200 OK\\r\\n\\r\\n' + body)
socket.create_connection = OfflineSocket
""")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), str(ROOT)]),
               no_proxy="*", GENEALOGY_BRAKE_STATE=str(state), LOCALAPPDATA=str(tmp_path), TMPDIR=str(tmp_path))
    result = subprocess.run([sys.executable, "-m", "engine", country, "iiif",
                             "http://books.invalid/manifest", "--out", "scans", "--delay", "0"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20)
    if stop:
        assert result.returncode == 3 and not result.stdout and "stopped" in result.stderr
        assert not (tmp_path / f"{stop}.sent").exists()
        assert not (tmp_path / "scans/scan_0001.jpg").exists()
    else:
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["downloaded"][0]["bytes"] == len(JPEG)
        assert json.loads((state / "books.invalid.json").read_text())["dalsi_dotaz"]
        assert json.loads((state / "images.invalid.json").read_text())["dalsi_obrazek"]
