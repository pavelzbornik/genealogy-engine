"""Tests for the FamilySearch microfilm helper (engine/adapters/fr/fsfilm.py, `fr fsfilm`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _jpeg(comment: bytes, body: bytes = b"\x00" * 16) -> bytes:
    """A minimal JPEG-shaped byte string: SOI, an APP0 segment, a COM segment, SOS and EOI."""
    app0 = b"\xff\xe0" + (2 + 5).to_bytes(2, "big") + b"JFIF\x00"
    com = b"\xff\xfe" + (2 + len(comment)).to_bytes(2, "big") + comment
    sos = b"\xff\xda" + (2 + 2).to_bytes(2, "big") + b"\x00\x00"
    return b"\xff\xd8" + app0 + com + sos + body + b"\xff\xd9"


def test_dgs_numbers_are_padded_and_checked():
    from engine.adapters.fr.fsfilm import normalize_dgs

    assert normalize_dgs("8728734") == "008728734"
    assert normalize_dgs("008728734") == "008728734"
    assert normalize_dgs("DGS 008728734") == "008728734"
    for bad in ("", "abc", "1234567890"):
        with pytest.raises(ValueError):
            normalize_dgs(bad)


def test_image_url_is_built_from_an_ark_id_or_ark_url():
    from engine.adapters.fr.fsfilm import image_url, ark_id

    assert ark_id("https://familysearch.org/ark:/61903/3:1:3QS7-L9X1-ABCD/image.xml") == "3:1:3QS7-L9X1-ABCD"
    assert ark_id("3:1:3QS7-L9X1-ABCD") == "3:1:3QS7-L9X1-ABCD"
    with pytest.raises(ValueError):
        ark_id("https://example.org/nothing")
    assert image_url("3:1:3QS7-L9X1-ABCD") == (
        "https://sg30p0.familysearch.org/service/records/storage/deepzoomcloud/dz/v1/3:1:3QS7-L9X1-ABCD/dist.jpg"
    )


def test_list_js_posts_film_data_and_returns_the_wanted_frames():
    from engine.adapters.fr.fsfilm import film_list_js

    js = film_list_js("8728734", [1200, 1201])
    assert "/search/filmdatainfo/film-data" in js and "POST" in js
    assert '"dgsNum": "008728734"' in js and '"type": "film-data"' in js
    assert '"frames": [1200, 1201]' in js
    assert "www.familysearch.org" in js  # refuses to run on another origin
    assert "unresolved" in js  # frames it could not map are listed, not dropped


def test_bulk_downloader_is_removed():
    from engine.adapters.fr import fsfilm

    assert not hasattr(fsfilm, "downloader_js")
    assert not hasattr(fsfilm, "status_js")
    assert not hasattr(fsfilm, "reserve_batch")


def test_com_marker_names_film_and_frame():
    from engine.adapters.fr.fsfilm import read_film_frame

    assert read_film_frame(_jpeg(b"film 8728734, frame 01200")) == (8728734, 1200)
    assert read_film_frame(_jpeg(b"something else")) is None
    assert read_film_frame(b"<html>Access denied</html>") is None
    exif = b"\xff\xe1" + (65535).to_bytes(2, "big") + b"\x00" * 65533
    data = _jpeg(b"film 8728734, frame 01200")
    assert read_film_frame(data[:2] + exif + data[2:]) == (8728734, 1200)  # marker past the first 64 KB


def test_collect_files_downloads_by_their_com_marker(tmp_path: Path):
    from engine.adapters.fr.fsfilm import collect_frames

    dl = tmp_path / "dl"
    dl.mkdir()
    (dl / "uuid-1").write_bytes(_jpeg(b"film 8728734, frame 01200"))
    (dl / "uuid-2").write_bytes(_jpeg(b"film 8728734, frame 01201"))
    (dl / "uuid-3").write_bytes(_jpeg(b"film 1111111, frame 00007"))
    (dl / "uuid-4").write_bytes(b"<html>blocked</html>")
    (dl / "uuid-5").write_bytes(_jpeg(b"film 8728734, frame 01203")[:-10])  # cut off: no end marker
    (dl / "uuid-6").write_bytes(_jpeg(b"film 8728734, frame 01299"))  # not in this batch
    listing = [{"fileName": f"x-{i}.jpg", "path": str(dl / f"uuid-{i}")} for i in range(1, 7)]
    listing.append({"fileName": "gone.jpg", "path": str(dl / "gone")})
    dest = tmp_path / "work" / "fs"
    res = collect_frames(listing, dest, film="008728734", frames=[1200, 1201, 1202, 1203])
    assert res["copied"] == [1200, 1201] and res["missing"] == [1202, 1203]
    assert res["truncated"] == ["uuid-5"]
    assert not (dest / "film8728734-frame01299.jpg").exists()  # only the frames asked for
    assert res["other_film"] == ["uuid-3"] and res["not_a_frame"] == ["uuid-4"]
    assert (dest / "film8728734-frame01200.jpg").read_bytes() == (dl / "uuid-1").read_bytes()
    assert (dl / "uuid-1").exists()  # nothing is deleted

    # A folder works as well as a download list; without --film every film is filed.
    res = collect_frames(dl, tmp_path / "all")
    assert sorted(p.name for p in (tmp_path / "all").iterdir()) == [
        "film1111111-frame00007.jpg", "film8728734-frame01200.jpg", "film8728734-frame01201.jpg",
        "film8728734-frame01299.jpg"]
    assert res["missing"] == []


def test_book_views_honours_a_batch_booked_by_an_older_fsfilm_copy(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    (tmp_path / "familysearch.org.json").write_text(json.dumps({"fsfilm_frames": [now - 100] * 50,
                                                                "fsfilm_next_batch": now + 200}))
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("familysearch.org", 1, now=now)
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views("familysearch.org", 11, now=now + 200)
    brake.book_views("familysearch.org", 10, now=now + 200)
    st = json.loads((tmp_path / "familysearch.org.json").read_text())
    assert len(st["fsfilm_frames"]) == 60


def test_cli_list_js_collect_with_ticket_and_stop(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    from engine.adapters.common import access, brake

    clock = [1_000_000.0]
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path / "state"))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(access.time, "time", lambda: clock[0])
    monkeypatch.setattr(brake.time, "time", lambda: clock[0])

    assert main(["fr", "fsfilm", "list-js", "8728734", "--frames", "1200-1201"]) == 0
    assert "film-data" in capsys.readouterr().out

    # js subcommand is removed
    with pytest.raises(SystemExit) as exc:
        main(["fr", "fsfilm", "js", "x.json", "--frames", "1200", "--prefix", "p"])
    assert exc.value.code == 2
    capsys.readouterr()

    # Take a viewing lease ticket, collect manually saved frames with --ticket -> releases ticket
    assert main(["access", "take", "familysearch", "--count", "3", "--json"]) == 0
    ticket = json.loads(capsys.readouterr().out)["ticket"]

    dl = tmp_path / "dl"
    dl.mkdir()
    (dl / "u1").write_bytes(_jpeg(b"film 8728734, frame 01200"))
    downloads = tmp_path / "downloads.json"
    downloads.write_text(json.dumps({"downloads": [{"fileName": "a.jpg", "path": str(dl / "u1")}]}))
    dest = tmp_path / "out"
    assert main(["fr", "fsfilm", "collect", str(downloads), str(dest), "--film", "8728734", "--frames", "1200-1201", "--ticket", ticket]) == 1
    assert json.loads(capsys.readouterr().out)["missing"] == [1201]
    assert (dest / "film8728734-frame01200.jpg").is_file()
    st = access.status("familysearch", now=clock[0])[0]
    assert st["queue"] == []
    assert st["items_last_hour"] == 1

    # Truncated file exits 1
    (dl / "u2").write_bytes(_jpeg(b"film 8728734, frame 01201")[:-4])
    assert main(["fr", "fsfilm", "collect", str(dl), str(tmp_path / "out2"), "--film", "8728734"]) == 1
    assert json.loads(capsys.readouterr().out)["truncated"] == ["u2"]

    # Stop exits 3, and list-js exits 3 while stopped
    assert main(["fr", "fsfilm", "stop", "HTTP 429"]) == 3
    capsys.readouterr()
    assert main(["fr", "fsfilm", "list-js", "8728734", "--frames", "1200"]) == 3


def test_a_script_never_reaches_familysearch_so_it_cannot_stop_the_browser_budget(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit) as exc:   # banned before any request, so no 403 can record a stop
        brake.wait_turn("https://www.familysearch.org/robots.txt")
    assert exc.value.code == 3
    assert not list(tmp_path.glob("*.json"))
    brake.book_views("familysearch.org", 1)


def test_fsfilm_collect_clamps_used_when_copied_exceeds_ticket_count(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    from engine.adapters.common import access, brake

    clock = [1_000_000.0]
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path / "state"))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(access.time, "time", lambda: clock[0])
    monkeypatch.setattr(brake.time, "time", lambda: clock[0])

    assert main(["access", "take", "familysearch", "--count", "1", "--json"]) == 0
    ticket = json.loads(capsys.readouterr().out)["ticket"]

    dl = tmp_path / "dl"
    dl.mkdir()
    (dl / "u1").write_bytes(_jpeg(b"film 8728734, frame 01200"))
    (dl / "u2").write_bytes(_jpeg(b"film 8728734, frame 01201"))
    dest = tmp_path / "out"
    assert main(["fr", "fsfilm", "collect", str(dl), str(dest), "--film", "8728734", "--ticket", ticket]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["copied"] == [1200, 1201]
    st = access.status("familysearch", now=clock[0])[0]
    assert st["queue"] == []
    assert st["items_last_hour"] == 1
