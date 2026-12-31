"""Book publication and sync fixtures must also work with Python 3.9's pathlib."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.core import book_library  # noqa: E402
from engine.core.storage import CanonicalStore  # noqa: E402
from engine.web.scripts.fixtures import living_family  # noqa: E402
from test_book_pending_sync import _library, published  # noqa: E402, F401
from test_incremental_sync import _drop_log  # noqa: E402


@pytest.fixture(autouse=True)
def python39_write_text(monkeypatch):
    """Keep the older signature under test on newer interpreters too."""
    write_text = Path.write_text

    def write(path, data, encoding=None, errors=None):
        return write_text(path, data, encoding=encoding, errors=errors)

    if sys.version_info >= (3, 10):
        monkeypatch.setattr(Path, "write_text", write)


def test_published_json_bytes_and_permissions(published):
    _, path, _ = published
    books = path.parent / "books"
    catalog = (books / "catalog.json").read_bytes()
    data = json.loads(catalog)
    assert catalog == json.dumps(data).encode("utf-8")
    reuse = books / data["id"] / "reuse.json"
    memory = reuse.read_bytes()
    assert memory == json.dumps(json.loads(memory)).encode("utf-8")
    if os.name == "posix":
        assert stat.S_IMODE(reuse.stat().st_mode) == 0o600


@pytest.mark.parametrize("filename", ["reuse.json", "catalog.json"])
def test_failed_write_preserves_published_set(published, filename, monkeypatch):
    root, path, _ = published
    before = _library(path)
    original = Path.open

    def fail_write(file, mode="r", *args, **kwargs):
        if file.name == filename and "w" in mode:
            raise OSError("write failed")
        return original(file, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_write)
    with pytest.raises(OSError, match="write failed"):
        book_library.publish(root, path, jobs=1, force=True)
    assert _library(path) == before


def test_drop_log_preserves_utf8_and_lf(tmp_path):
    path = Path(CanonicalStore(str(tmp_path)).log_month_path("2000-01"))
    path.parent.mkdir(parents=True)
    kept = '{"id":"keep","text":"Háj"}\n'.encode("utf-8")
    path.write_bytes(b'{"id":"drop"}\n' + kept)
    _drop_log(str(tmp_path), "drop")
    assert path.read_bytes() == kept


def test_vale_markdown_bytes(tmp_path):
    living_family.populate(CanonicalStore(str(tmp_path)), "en", False)
    data = tmp_path / "data"
    assert (data / "stories" / "vale.md").read_bytes() == (
        b"# The mill\n\n[Cuthbert](/person/cuthbert-vale/) left the mill to [his son](/person/barnaby-vale-1959/).\n")
    assert (data / "news.md").read_bytes() == (
        b"# News\n\n## 2026-01-02\n\n- Found [the baptism](/record/rec_cuthbert/) of [Cuthbert](/person/cuthbert-vale/), "
        b"grandfather of [the owner](/person/teodora-vale-1988/).\n")
