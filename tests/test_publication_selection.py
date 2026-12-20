"""The connector's selection screen: what it shows, what it builds, and that only the person can confirm."""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import publication_fixture as pf  # noqa: E402
from engine.core.publication import inspect_input  # noqa: E402
from engine.core.publication_selection import SelectionScreen, build_zip, counts, open_source  # noqa: E402


def _post(url: str, form: dict) -> int:
    data = urllib.parse.urlencode(form, doseq=True).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST"), timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code


@pytest.fixture(autouse=True)
def decoder(monkeypatch):
    """Stands in for Pillow, which the gate does not install: the size comes from the JPEG header."""
    from engine.core import gedcom_package as gp
    monkeypatch.setattr(gp, "_pillow_decoder", lambda: (lambda path: ("jpeg", *gp._jpeg_size_file(path))))


@pytest.fixture
def source(tmp_path):
    return open_source(pf.build(tmp_path, "publication_zip"), tmp_path / "work")


def test_the_source_lists_names_files_and_choices_for_the_screen(source):
    assert source["families"]["@F1@"] == "Tom Ashwell & Ada Corran"
    assert len(source["chapters"]) == 1
    assert {m["file"] for m in source["media"]} == {"media/brockmere.jpg", "media/tom-1950.jpg"}
    assert counts(source) == {"people": len(pf.PEOPLE), "families": 3, "chapters": 1,
                              "media": {"permitted": 1, "review_required": 1, "withheld": 0}, "focus_choosable": True}


def test_the_prepared_zip_holds_only_the_choices_and_passes_the_input_checks(source, tmp_path):
    built = build_zip(source, {"focus": "@F1@", "chapters": ["0"],
                               "rights": {"media/brockmere.jpg": "withheld", "media/tom-1950.jpg": "permitted"}},
                      tmp_path / "out")
    assert built["verdict"] == "accepted", built["refusals"]
    assert built["sha256"] == hashlib.sha256(built["path"].read_bytes()).hexdigest()
    with zipfile.ZipFile(built["path"]) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("publication.json"))
    assert "media/brockmere.jpg" not in names and "media/tom-1950.jpg" in names
    assert manifest["focus"] == {"family": "@F1@"} and manifest["audience"] == "private-draft"
    assert [m["file"] for m in manifest["media"]] == ["media/tom-1950.jpg"]
    assert manifest["chapters"][0]["illustrations"] == []
    assert inspect_input(built["path"])["verdict"] == "accepted"
    # The same choices give the same bytes, so the digest shown is the digest sent.
    assert build_zip(source, {"focus": "@F1@", "chapters": ["0"], "rights": {"media/brockmere.jpg": "withheld",
                     "media/tom-1950.jpg": "permitted"}}, tmp_path / "again")["sha256"] == built["sha256"]


def test_a_plain_gedcom_can_be_selected(tmp_path):
    source = open_source(pf.build(tmp_path, "gedcom"), tmp_path / "work")
    built = build_zip(source, {"focus": "@F1@"}, tmp_path / "out")
    assert built["verdict"] == "accepted", built["refusals"]
    assert counts(source)["media"] == {"permitted": 0, "review_required": 0, "withheld": 0}


def test_only_the_page_with_its_token_confirms_and_only_the_digest_shown(source, tmp_path):
    screen = SelectionScreen(source, "host.example", "d_123", tmp_path / "screen")
    try:
        assert _post(screen.endpoint("send").replace(screen.token, "wrong"), {}) == 403
        assert _post(screen.endpoint("prepare"), {"focus": "@F1@", "chapter": ["0"],
                                                  "right:media/brockmere.jpg": "withheld",
                                                  "right:media/tom-1950.jpg": "permitted"}) == 200
        page = urllib.request.urlopen(screen.url, timeout=30).read().decode()
        sha = screen.prepared["sha256"]
        assert sha in page and "host.example" in page and "d_123" in page and "Tom Ashwell" in page
        assert _post(screen.endpoint("send"), {"sha256": "0" * 64}) == 409
        assert screen.decision is None
        assert _post(screen.endpoint("send"), {"sha256": sha}) == 200
        result = screen.wait(1)
        assert result["decision"] == "send" and result["prepared"]["sha256"] == sha
        assert Path(result["prepared"]["path"]).is_file()
    finally:
        screen.stop()


def test_declining_deletes_the_prepared_zip(source, tmp_path):
    screen = SelectionScreen(source, "host.example", "d_123", tmp_path / "screen")
    try:
        _post(screen.endpoint("prepare"), {"focus": "@F1@"})
        path = Path(screen.prepared["path"])
        assert path.is_file()
        _post(screen.endpoint("decline"), {})
        assert screen.wait(1)["decision"] == "declined" and not path.exists()
    finally:
        screen.stop()


def test_no_answer_in_time_sends_nothing(source, tmp_path):
    screen = SelectionScreen(source, "host.example", "d_123", tmp_path / "screen")
    try:
        _post(screen.endpoint("prepare"), {"focus": "@F1@"})
        assert screen.wait(0.1)["decision"] == "timeout" and not Path(screen.prepared["path"]).exists()
    finally:
        screen.stop()
