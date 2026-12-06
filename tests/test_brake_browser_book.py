"""Browser downloads booked in the shared brake state, so parallel sessions on one machine share one budget per portal."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common import brake

AD38 = "archivesenligne1.archives-isere.fr"


def test_book_views_shares_one_hourly_budget_and_batch_pause(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    brake.book_views(AD38, 20, per_hour=30, batch_pause=600, now=now)
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views(AD38, 1, per_hour=30, batch_pause=600, now=now + 60)
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views(AD38, 11, per_hour=30, batch_pause=600, now=now + 600)
    brake.book_views(AD38, 10, per_hour=30, batch_pause=600, now=now + 600)
    brake.book_views(AD38, 20, per_hour=30, batch_pause=600, now=now + 3601)


def test_book_views_counts_views_booked_by_older_arko_state(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    (tmp_path / "archives-isere.fr.json").write_text(json.dumps({"arko_views": [now - 100] * 25,
                                                                 "arko_last_batch": now - 1000}))
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views(AD38, 6, per_hour=30, batch_pause=600, now=now)


def test_book_views_refuses_while_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit):
        brake.stop_site(AD38, "test block")
    with pytest.raises(brake.Stopped):
        brake.book_views(AD38, 1, per_hour=30, batch_pause=600)


def test_a_stop_in_an_older_per_host_file_still_stops_the_group(tmp_path, monkeypatch):
    """A stop recorded before the site had a LIMITS entry sits in <host>.json, not in <group>.json."""
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = time.time()
    (tmp_path / f"{AD38}.json").write_text(json.dumps({"stop": now + 3600, "duvod": "old stop", "odmitnuti": [now - 10]}))
    with pytest.raises(brake.Stopped):
        brake.wait_turn("https://" + AD38 + "/x", image=False)
    with pytest.raises(brake.Stopped):
        brake.book_views(AD38, 1, per_hour=30, batch_pause=600)


def test_refusals_in_an_older_per_host_file_lengthen_the_next_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = time.time()
    (tmp_path / f"{AD38}.json").write_text(json.dumps({"stop": now - 3600, "odmitnuti": [now - 8 * 3600]}))
    with pytest.raises(SystemExit):
        brake.stop_site(AD38, "second block")
    st = json.loads((tmp_path / "archives-isere.fr.json").read_text())
    assert st["poradi"] == 2 and st["stop"] - now >= brake.STOP_DURATIONS[1] - 5


def test_browser_limits_for_ad38_are_slower_than_before():
    per_hour, pause = brake.browser_limits(AD38)
    assert per_hour <= 30 and pause >= 600
    assert brake.browser_limits("archive.example.org") == (brake.BROWSER_PER_HOUR, brake.BROWSER_BATCH_PAUSE)


def _env():
    """Keep subprocesses off this machine's real brake folders: they find the other folders through these."""
    import os
    base = Path(os.environ["GENEALOGY_BRAKE_STATE"])
    tmp = base.parent / "_tmp"   # created by conftest; gettempdir() ignores a TMPDIR that does not exist
    assert tmp.is_dir()
    return {**os.environ, "LOCALAPPDATA": str(base.parent / "_cache"), "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)}


def _cli(*args):
    return subprocess.run([sys.executable, "-I", str(ROOT / "engine/adapters/common/brake.py"), *args],
                          capture_output=True, text=True, check=False, env=_env())


def test_cli_book_and_status_show_the_shared_budget():
    ok = _cli("book", AD38, "5")
    assert ok.returncode == 0, ok.stderr
    assert "5 of 30" in ok.stdout
    again = _cli("book", AD38, "1")
    assert again.returncode == 2 and "pause" in again.stderr
    status = _cli("status")
    assert "archives-isere.fr: 5 browser views booked in the last hour (limit 30)" in status.stdout


def test_engine_cli_brake_book_works_without_a_tools_folder():
    """French workspaces have no tools/brake.py; the engine CLI reaches the same budget."""
    run = subprocess.run([sys.executable, "-I", str(ROOT / "cli.py"), "brake", "book", AD38, "3"],
                         capture_output=True, text=True, check=False, cwd=ROOT, env=_env())
    assert run.returncode == 0, run.stderr
    assert "3 of 30" in run.stdout
    status = subprocess.run([sys.executable, "-I", str(ROOT / "cli.py"), "brake", "status"],
                            capture_output=True, text=True, check=False, cwd=ROOT, env=_env())
    assert "3 browser views booked" in status.stdout


def test_book_keeps_the_keys_older_fr_arko_copies_read(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = 1_000_000.0
    brake.book_views(AD38, 5, now=now)
    st = json.loads((tmp_path / "archives-isere.fr.json").read_text())
    assert st["arko_views"] == st["browser_views"] == [now] * 5 and st["arko_last_batch"] == now
    # an older copy then appends to arko_views only; the next booking counts its views
    st["arko_views"] += [now + 700] * 20
    st["arko_last_batch"] = now + 700
    (tmp_path / "archives-isere.fr.json").write_text(json.dumps(st))
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views(AD38, 6, now=now + 1400)


def test_book_counts_views_booked_in_another_state_folder(tmp_path, monkeypatch):
    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])
    now = 1_000_000.0
    (other / "archives-isere.fr.json").write_text(json.dumps({"browser_views": [now - 100] * 25,
                                                              "browser_last_batch": now - 100}))
    with pytest.raises(brake.BookingRefused, match="pause"):
        brake.book_views(AD38, 1, now=now)
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views(AD38, 6, now=now + 600)


def test_a_separate_group_is_not_an_old_per_host_file(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    now = time.time()
    (tmp_path / "www.example.org.json").write_text(json.dumps({"stop": now + 3600, "odmitnuti": [now]}))
    brake.wait_turn("https://example.org/x", image=False)   # example.org is its own group, not stopped
    brake._unblock("example.org")
    assert json.loads((tmp_path / "www.example.org.json").read_text())["stop"] > now


def test_book_rejects_counts_that_waiting_cannot_fix(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    for n in (0, 31):
        with pytest.raises(ValueError):
            brake.book_views(AD38, n)
    assert _cli("book", AD38, "31").returncode == 1
    assert _cli("book", AD38, "²").returncode == 1


def test_fr_arko_js_exits_3_on_a_stopped_portal(tmp_path, monkeypatch):
    from engine.adapters.fr import arko
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit):
        brake.stop_site(AD38, "test block")
    with pytest.raises(SystemExit) as exc:
        arko.reserve_batch(AD38, 1)
    assert exc.value.code == 3


def test_an_older_copy_that_drops_old_views_is_still_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    brake.book_views(AD38, 25, now=0.0 + 10_000)
    path = tmp_path / "archives-isere.fr.json"
    st = json.loads(path.read_text())
    st["arko_views"], st["arko_last_batch"] = [13_700.0] * 20, 13_700.0   # older copy: keeps the last hour only
    path.write_text(json.dumps(st))
    with pytest.raises(brake.BookingRefused, match="per hour"):
        brake.book_views(AD38, 11, now=14_400.0)


def test_fr_arko_refuses_a_portal_without_browser_limits(tmp_path, monkeypatch):
    from engine.adapters.fr import arko
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    with pytest.raises(ValueError, match="BROWSER_LIMITS"):
        arko.reserve_batch("archives.example-dept.fr", 1)


def test_every_browser_limits_portal_is_one_brake_group():
    assert all(k in brake.LIMITS for k in brake.BROWSER_LIMITS)


def test_status_shows_bookings_kept_only_in_another_folder(tmp_path, monkeypatch, capsys):
    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(own))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])
    (other / "archives-isere.fr.json").write_text(json.dumps({"browser_views": [time.time() - 60] * 4}))
    brake._status()
    assert "archives-isere.fr: 4 browser views booked" in capsys.readouterr().out
