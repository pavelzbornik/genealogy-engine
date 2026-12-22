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
        assert result["decision"] == "send" and hashlib.sha256(result["data"]).hexdigest() == sha
        assert not Path(result["prepared"]["path"]).exists()        # the confirmed bytes are held in memory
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


# review round 1 --------------------------------------------------------------------------------------------------

def _zip_with_manifest(tmp_path, change):
    package = pf.build(tmp_path, "publication_zip")
    with zipfile.ZipFile(package) as z:
        files = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(files["publication.json"])
    change(manifest)
    files["publication.json"] = json.dumps(manifest).encode()
    out = tmp_path / "changed.zip"
    with zipfile.ZipFile(out, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)
    return out


def test_declared_rights_survive_path_normalisation(tmp_path):
    def change(m):
        m["media"][1].update(file="MEDIA\\\\Tom-1950.JPG", rights="withheld")
    source = open_source(_zip_with_manifest(tmp_path, change), tmp_path / "work")
    rights = {m["file"]: m["rights"] for m in source["media"]}
    assert rights["media/tom-1950.jpg"] == "withheld"
    built = build_zip(source, {"focus": "@F1@", "chapters": ["0"]}, tmp_path / "out")
    with zipfile.ZipFile(built["path"]) as z:
        assert "media/tom-1950.jpg" not in z.namelist()


def test_a_picture_without_rights_is_shown_as_ask_me_again(tmp_path):
    def change(m):
        del m["media"][0]["rights"]
    source = open_source(_zip_with_manifest(tmp_path, change), tmp_path / "work")
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")
    try:
        page = urllib.request.urlopen(screen.url, timeout=30).read().decode()
        block = page.split("right:media/brockmere.jpg")[1].split("</select>")[0]
        assert "<option value='review_required' selected>" in block and "permitted' selected" not in block
    finally:
        screen.stop()


def test_the_bytes_sent_are_the_bytes_confirmed_even_if_preparing_runs_again(source, tmp_path):
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")
    try:
        _post(screen.endpoint("prepare"), {"focus": "@F1@", "chapter": ["0"]})
        sha = screen.prepared["sha256"]
        assert _post(screen.endpoint("send"), {"sha256": sha}) == 200
        _post(screen.endpoint("prepare"), {"focus": "@F2@", "chapter": ["0"]})   # too late: the decision is made
        result = screen.wait(1)
        assert result["decision"] == "send" and hashlib.sha256(result["data"]).hexdigest() == sha
        assert not list((tmp_path / "screen").rglob("*.zip"))           # nothing left on disk
    finally:
        screen.stop()


def test_a_failure_on_the_page_prints_no_path_or_traceback(source, tmp_path, capfd, monkeypatch):
    import engine.core.publication_selection as sel

    def broken(*args, **kwargs):
        raise RuntimeError(f"cannot read {tmp_path}/stories/wedding.md")
    monkeypatch.setattr(sel, "build_zip", broken)
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")
    try:
        status = _post(screen.endpoint("prepare"), {"focus": "@F1@"})
        assert status == 500
    finally:
        screen.stop()
    err = capfd.readouterr().err
    assert str(tmp_path) not in err and "wedding" not in err and "Traceback" not in err


def test_a_cancellation_is_not_held_up_by_a_slow_preparation(source, tmp_path, monkeypatch):
    import threading
    import time
    import engine.core.publication_selection as sel
    release, entered = threading.Event(), threading.Event()
    real = sel.build_zip

    def slow(*args, **kwargs):
        entered.set()
        release.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(sel, "build_zip", slow)
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")
    try:
        poster = threading.Thread(target=_post, args=(screen.endpoint("prepare"), {"focus": "@F1@"}), daemon=True)
        poster.start()
        assert entered.wait(5)
        cancelled = threading.Event()
        cancelled.set()
        started = time.time()
        result = screen.wait(30, cancelled)
        assert time.time() - started < 2 and result["decision"] == "timeout"
        release.set()
        poster.join(10)
        assert screen.prepared is None and not list((tmp_path / "screen").rglob("*.zip"))
    finally:
        release.set()
        screen.stop()


# review round 3 --------------------------------------------------------------------------------------------------

def _slow_build(monkeypatch):
    import threading
    import engine.core.publication_selection as sel
    release, entered = threading.Event(), threading.Event()
    real = sel.build_zip

    def slow(*args, **kwargs):
        entered.set()
        release.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(sel, "build_zip", slow)
    return release, entered


def test_a_selection_being_replaced_cannot_be_sent(source, tmp_path, monkeypatch):
    import threading
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")
    try:
        _post(screen.endpoint("prepare"), {"focus": "@F1@", "chapter": ["0"]})
        old = screen.prepared["sha256"]
        release, entered = _slow_build(monkeypatch)
        rebuild = threading.Thread(target=_post, args=(screen.endpoint("prepare"), {
            "focus": "@F1@", "chapter": ["0"], "right:media/tom-1950.jpg": "withheld"}), daemon=True)
        rebuild.start()
        assert entered.wait(5)
        assert _post(screen.endpoint("send"), {"sha256": old}) == 409      # the old selection is no longer on offer
        release.set()
        rebuild.join(10)
        assert screen.decision is None and screen.prepared["sha256"] != old
    finally:
        screen.stop()


def test_stopping_the_screen_waits_for_a_running_preparation_to_clean_up(source, tmp_path, monkeypatch):
    import threading
    import time
    release, entered = _slow_build(monkeypatch)
    screen = SelectionScreen(source, "host.example", "d_1", tmp_path / "screen")

    def prepare():
        try:
            _post(screen.endpoint("prepare"), {"focus": "@F1@"})
        except OSError:
            pass                                  # the page is gone by the time its redirect is followed
    poster = threading.Thread(target=prepare, daemon=True)
    poster.start()
    assert entered.wait(5)
    cancelled = threading.Event()
    cancelled.set()
    assert screen.wait(30, cancelled)["decision"] == "timeout"
    stopper = threading.Thread(target=screen.stop, daemon=True)
    stopper.start()
    time.sleep(0.5)
    assert stopper.is_alive()                     # still waiting for the build that is using the input
    release.set()
    stopper.join(10)
    assert not stopper.is_alive() and not list((tmp_path / "screen").rglob("*.zip"))
