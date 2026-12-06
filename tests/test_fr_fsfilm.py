"""Tests for the FamilySearch microfilm fallback (engine/adapters/fr/fsfilm.py, `fr fsfilm`)."""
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


def test_downloader_js_keeps_pace_and_batch_size():
    from engine.adapters.fr.fsfilm import MAX_BATCH, downloader_js

    frames = {"1200": "3:1:AAAA", "1201": "3:1:BBBB"}
    js = downloader_js(frames, [1200, 1201], "theys-b1", delay_sec=1.0)
    assert '"delay": 4000' in js  # never under 4 s between frames
    assert "SIGNED OUT" in js  # an expired sign-in is not a block
    assert "/dist.jpg" in js and "3:1:AAAA" in js and '"prefix": "theys-b1"' in js
    assert "already running" in js and "sg30p0.familysearch.org" in js
    with pytest.raises(ValueError, match="1203"):
        downloader_js(frames, [1200, 1203], "p")  # a frame missing from the list
    many = {str(n): f"3:1:X{n}" for n in range(1, 30)}
    with pytest.raises(ValueError):
        downloader_js(many, list(range(1, MAX_BATCH + 2)), "p")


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


def test_batches_are_booked_in_the_shared_brake(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake
    from engine.adapters.fr import fsfilm

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    per_hour = brake.BROWSER_LIMITS["familysearch.org"][0]
    pause = fsfilm.BATCH_PAUSE_SEC
    assert (per_hour, pause) == (120, 120)
    now = 1_000_000.0
    fsfilm.reserve_batch(20, now=now)
    with pytest.raises(ValueError, match="pause"):
        fsfilm.reserve_batch(5, now=now + 10)
    t = now
    for _ in range(per_hour // 20 - 1):
        t += pause
        fsfilm.reserve_batch(20, now=t)
    with pytest.raises(ValueError, match="hour"):
        fsfilm.reserve_batch(1, now=t + pause)
    # A slow batch keeps the next one out until it has finished, so only one worker runs.
    later = t + 3 * 3600
    fsfilm.reserve_batch(20, delay_sec=12.0, now=later)
    with pytest.raises(ValueError, match="pause"):
        fsfilm.reserve_batch(1, now=later + pause + 1)
    fsfilm.reserve_batch(1, now=later + 20 * 12.0 + 31)
    with pytest.raises(SystemExit):
        fsfilm.stop("HTTP 429 at frame 1200")
    with pytest.raises(SystemExit) as exc:   # a stopped site exits 3, like fr arko js and brake book
        fsfilm.reserve_batch(1)
    assert exc.value.code == 3


def test_brake_book_and_fsfilm_share_one_familysearch_budget(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake
    from engine.adapters.fr import fsfilm

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    # brake book first: what it books leaves less for fr fsfilm js.
    brake.book_views("familysearch.org", 110, now=now)
    with pytest.raises(ValueError, match="hour"):
        fsfilm.reserve_batch(11, now=now + 60)
    fsfilm.reserve_batch(10, now=now + 60)

    # fr fsfilm js first: a booking on any FamilySearch host draws on the same budget and waits for the batch to end.
    later = now + 3 * 3600
    for i in range(5):
        fsfilm.reserve_batch(20, delay_sec=12.0, now=later + i * 300)
    last = later + 4 * 300
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("www.familysearch.org", 1, now=last + 200)   # the 20 x 12 s batch is still running
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views("sg30p0.familysearch.org", 21, now=last + 271)
    brake.book_views("sg30p0.familysearch.org", 20, now=last + 271)


def test_book_views_honours_a_batch_booked_by_an_older_fsfilm_copy(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    (tmp_path / "familysearch.org.json").write_text(json.dumps({"fsfilm_frames": [now - 100] * 110,
                                                                "fsfilm_next_batch": now + 200}))
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("familysearch.org", 1, now=now)
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views("familysearch.org", 11, now=now + 200)
    brake.book_views("familysearch.org", 10, now=now + 200)
    st = json.loads((tmp_path / "familysearch.org.json").read_text())
    assert len(st["fsfilm_frames"]) == 120   # older fsfilm copies read only fsfilm_*, so they see this booking too


def test_cli_prints_scripts_and_collects(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    from engine.adapters.common import brake

    (tmp_path / "state").mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path / "state"))
    assert main(["fr", "fsfilm", "list-js", "8728734", "--frames", "1200-1201"]) == 0
    assert "film-data" in capsys.readouterr().out

    listing = tmp_path / "frames.json"
    listing.write_text(json.dumps({"dgs": "008728734", "frames": {"1200": "3:1:AAAA", "1201": "3:1:BBBB"}}))
    assert main(["fr", "fsfilm", "js", str(listing), "--frames", "1200-1201", "--prefix", "theys"]) == 0
    out = capsys.readouterr()
    assert "3:1:BBBB" in out.out and "3:1:AAAA/dist.jpg" in out.err  # the tab must sit on a dist.jpg first
    assert main(["fr", "fsfilm", "js", str(listing), "--frames", "1200", "--prefix", "theys"]) == 2  # pause
    assert "pause" in capsys.readouterr().err
    listing.write_text("[]")
    assert main(["fr", "fsfilm", "js", str(listing), "--frames", "1200", "--prefix", "theys"]) == 2
    assert "list-js" in capsys.readouterr().err
    listing.write_text(json.dumps({"dgs": "008728734", "frames": {"01205": "3:1:CCCC"}}))
    # A padded key still resolves (no traceback); the batch above still holds the slot.
    assert main(["fr", "fsfilm", "js", str(listing), "--frames", "1205", "--prefix", "theys"]) == 2
    assert "pause" in capsys.readouterr().err

    dl = tmp_path / "dl"
    dl.mkdir()
    (dl / "u1").write_bytes(_jpeg(b"film 8728734, frame 01200"))
    downloads = tmp_path / "downloads.json"
    downloads.write_text(json.dumps({"downloads": [{"fileName": "a.jpg", "path": str(dl / "u1")}]}))
    dest = tmp_path / "out"
    assert main(["fr", "fsfilm", "collect", str(downloads), str(dest), "--film", "8728734", "--frames", "1200-1201"]) == 1
    assert json.loads(capsys.readouterr().out)["missing"] == [1201]
    assert (dest / "film8728734-frame01200.jpg").is_file()
    (dl / "u2").write_bytes(_jpeg(b"film 8728734, frame 01201")[:-4])
    assert main(["fr", "fsfilm", "collect", str(dl), str(tmp_path / "out2"), "--film", "8728734"]) == 1  # cut off
    assert json.loads(capsys.readouterr().out)["truncated"] == ["u2"]


def test_a_script_never_reaches_familysearch_so_it_cannot_stop_the_browser_budget(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit) as exc:   # banned before any request, so no 403 can record a stop
        brake.wait_turn("https://www.familysearch.org/robots.txt")
    assert exc.value.code == 3
    assert not list(tmp_path.glob("*.json"))
    brake.book_views("familysearch.org", 1)


def test_fsfilm_js_exits_3_while_familysearch_is_stopped(tmp_path: Path, monkeypatch):
    from engine.__main__ import main
    from engine.adapters.common import brake

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit):
        brake.stop_site("www.familysearch.org", "test block")
    listing = tmp_path / "frames.json"
    listing.write_text(json.dumps({"dgs": "008728734", "frames": {"1200": "3:1:AAAA"}}))
    with pytest.raises(SystemExit) as exc:
        main(["fr", "fsfilm", "js", str(listing), "--frames", "1200", "--prefix", "theys"])
    assert exc.value.code == 3


def test_a_running_batch_in_another_state_folder_holds_the_next_one(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake
    from engine.adapters.fr import fsfilm

    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(other))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    now = 1_000_000.0
    fsfilm.reserve_batch(20, delay_sec=12.0, now=now)   # a sandboxed session on the fallback folder
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views("familysearch.org", 1, now=now + 200)
    brake.book_views("familysearch.org", 1, now=now + 271)
