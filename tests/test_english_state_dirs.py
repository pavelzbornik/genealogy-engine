"""English state, cache and env names, with the old rodokmen/SLUSNE names read as fallbacks (issue #17)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.common import cache, brake  # noqa: E402

HOST = "archive.example.org"   # not on the banned list, default limits


# --- choosing a folder and an env var ------------------------------------------------------------------------------
def test_choose_dir_prefers_the_english_folder_when_it_exists(tmp_path):
    new, old = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    new.mkdir(), old.mkdir()
    assert brake._choose_dir(str(new), str(old)) == str(new)


def test_choose_dir_falls_back_to_the_old_folder_when_only_it_exists(tmp_path):
    new, old = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    old.mkdir()
    assert brake._choose_dir(str(new), str(old)) == str(old)


def test_choose_dir_creates_the_english_folder_on_a_fresh_machine(tmp_path):
    assert brake._choose_dir(str(tmp_path / "genealogy_brake"), str(tmp_path / "rodokmen_slusne")) == \
        str(tmp_path / "genealogy_brake")


def test_env_reads_the_english_name_first(monkeypatch):
    monkeypatch.setenv("GENEALOGY_BRAKE_STATE", "/new")
    monkeypatch.setenv("SLUSNE_STAV", "/old")
    assert brake._env("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV") == "/new"
    monkeypatch.delenv("GENEALOGY_BRAKE_STATE")
    assert brake._env("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV") == "/old"


def test_default_folder_names_are_english():   # the autouse fixture replaces the constants, so read the source
    brake_src, cache_src = (Path(m.__file__).read_text(encoding="utf-8") for m in (brake, cache))
    assert 'DEFAULT_STATE_DIR = os.path.join(_CACHE_BASE, "genealogy_brake")' in brake_src
    assert 'LEGACY_STATE_DIR = os.path.join(_CACHE_BASE, "rodokmen_slusne")' in brake_src
    assert 'DEFAULT_ROOT_DIR = os.path.join(_CACHE_BASE, "genealogy_images")' in cache_src
    assert 'LEGACY_ROOT_DIR = os.path.join(_CACHE_BASE, "rodokmen_snimky")' in cache_src


# --- the stop state never splits between the two folders -----------------------------------------------------------
@pytest.fixture
def two_dirs(tmp_path, monkeypatch):
    primary, other = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    primary.mkdir(), other.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(primary))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [str(other)])
    monkeypatch.setattr(brake, "_announced", set())
    return primary, other


def write_stop(folder, until):
    (folder / f"{HOST}.json").write_text(json.dumps({"stop": until, "duvod": "HTTP 403", "poradi": 1}), encoding="utf-8")


def test_a_stop_recorded_in_the_old_folder_stops_new_code(two_dirs):
    _, other = two_dirs
    write_stop(other, time.time() + 600)
    with pytest.raises(brake.Stopped):
        brake.wait_turn(f"https://{HOST}/x")


def test_an_expired_stop_in_the_old_folder_does_not_stop(two_dirs):
    _, other = two_dirs
    write_stop(other, time.time() - 1)
    brake.wait_turn(f"https://{HOST}/x")


def test_a_new_stop_is_mirrored_into_the_old_folder_for_older_copies(two_dirs):
    primary, other = two_dirs
    with pytest.raises(brake.Stopped):
        brake.stop_site(HOST, "HTTP 429")
    for folder in (primary, other):
        st = json.loads((folder / f"{HOST}.json").read_text(encoding="utf-8"))
        assert st["stop"] > time.time() and st["duvod"] == "HTTP 429"


def test_unblock_clears_the_stop_in_both_folders(two_dirs, capsys):
    primary, other = two_dirs
    write_stop(primary, time.time() + 600)
    write_stop(other, time.time() + 600)
    brake.main(["unblock", HOST])
    for folder in (primary, other):
        assert "stop" not in json.loads((folder / f"{HOST}.json").read_text(encoding="utf-8"))


def test_status_lists_a_stop_from_the_old_folder(two_dirs, capsys):
    _, other = two_dirs
    write_stop(other, time.time() + 600)
    brake.main(["status"])
    assert f"STOPPED {HOST}" in capsys.readouterr().out


def test_old_name_env_still_sets_the_curl_for_bash_children():
    src = Path(brake.__file__).read_text(encoding="utf-8")
    assert '_env("GENEALOGY_BRAKE_CURL", "SLUSNE_CURL")' in src
    assert "GENEALOGY_BRAKE_CURL=real_curl" in src and "SLUSNE_CURL=real_curl" in src


def test_user_agent_stays_rodokmen_and_says_why():
    src = Path(brake.__file__).read_text(encoding="utf-8")
    assert brake.UA == "Mozilla/5.0 (rodokmen)"
    assert "robots.txt" in src[src.index("UA = ") - 400:src.index("UA = ")]


def test_arko_batches_refuse_while_the_old_folder_has_the_portal_stopped(two_dirs):
    from engine.adapters.fr import arko
    _, other = two_dirs
    (other / "archives-isere.fr.json").write_text(json.dumps({"stop": time.time() + 600, "duvod": "HTTP 403"}),
                                                  encoding="utf-8")
    with pytest.raises(SystemExit) as exc:   # Stopped: exit 3, like every other brake stop
        arko.reserve_batch("archivesenligne1.archives-isere.fr", 5)
    assert exc.value.code == 3


# --- review round 1 ----------------------------------------------------------------------------------------------
def state(folder):
    return json.loads((folder / f"{HOST}.json").read_text(encoding="utf-8"))


def test_status_shows_a_stop_in_the_old_folder_even_when_this_folder_has_the_site(two_dirs, capsys):
    primary, other = two_dirs
    (primary / f"{HOST}.json").write_text(json.dumps({"dalsi_dotaz": time.time()}), encoding="utf-8")
    write_stop(other, time.time() + 600)
    brake.main(["status"])
    out = capsys.readouterr().out
    assert f"STOPPED {HOST}" in out and "no site is stopped" not in out


def test_refusals_from_both_folders_count_towards_the_longer_stop(two_dirs):
    primary, other = two_dirs
    now = time.time()
    (primary / f"{HOST}.json").write_text(json.dumps({"odmitnuti": [now - 7200]}), encoding="utf-8")
    (other / f"{HOST}.json").write_text(json.dumps({"odmitnuti": [now - 3600], "stop": now - 1}), encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.stop_site(HOST, "HTTP 429")
    st = state(primary)
    assert st["poradi"] == 3 and st["stop"] - time.time() > brake.STOP_DURATIONS[2] - 60


def test_the_mirror_keeps_the_other_folders_refusals(two_dirs):
    primary, other = two_dirs
    t1 = time.time() - 3600
    (other / f"{HOST}.json").write_text(json.dumps({"odmitnuti": [t1], "stop": t1 + 1800}), encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.stop_site(HOST, "HTTP 429")
    assert t1 in state(other)["odmitnuti"] and len(state(other)["odmitnuti"]) == 2


def test_a_reply_during_a_stop_in_the_old_folder_is_not_a_new_refusal(two_dirs):
    primary, other = two_dirs
    write_stop(other, time.time() + 600)
    with pytest.raises(brake.Stopped):
        brake.stop_site(HOST, "HTTP 403")
    assert "odmitnuti" not in (state(primary) if (primary / f"{HOST}.json").exists() else {})


def test_the_stop_reaches_an_old_folder_that_does_not_exist_yet(tmp_path, monkeypatch):
    primary, legacy = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    primary.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(primary))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(brake, "_legacy_counterpart", lambda: str(legacy))
    monkeypatch.setattr(brake, "_announced", set())
    with pytest.raises(brake.Stopped):
        brake.stop_site(HOST, "HTTP 429")
    assert state(legacy)["stop"] > time.time()


def test_the_sandbox_fallback_shares_the_old_temp_folder(tmp_path, monkeypatch):
    blocked = tmp_path / "a_file"
    blocked.write_text("x")
    (tmp_path / "rodokmen_slusne").mkdir()
    monkeypatch.setattr(brake.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "STATE_DIR", str(blocked / "state"))   # not writable: a file is in the way
    monkeypatch.setattr(brake, "_state_dir_found", [])
    assert brake._state_dir() == str(tmp_path / "rodokmen_slusne")


def test_unblock_reports_a_stop_it_cleared_only_in_the_old_folder(two_dirs, capsys):
    _, other = two_dirs
    write_stop(other, time.time() + 600)
    brake.main(["unblock", HOST])
    assert f"unblocked: {HOST}" in capsys.readouterr().out


def test_bash_children_get_this_state_folder_under_both_names(two_dirs, monkeypatch):
    primary, _ = two_dirs
    seen = {}
    def fake_run(fn, argv, env=None, **k):
        if env is not None:
            seen.update(env)
        return type("R", (), {"returncode": 0, "stdout": "curl 8.5.0"})()
    monkeypatch.setattr(brake, "_without_rewrite", fake_run)
    brake._bash(["-c", "true"])
    assert seen["GENEALOGY_BRAKE_STATE"] == seen["SLUSNE_STAV"] == str(primary)


def test_unblock_does_not_report_a_stop_that_had_already_ended(two_dirs, capsys):
    _, other = two_dirs
    write_stop(other, time.time() - 60)
    brake.main(["unblock", HOST])
    assert "unblocked" not in capsys.readouterr().out


def test_an_override_folder_under_tmp_mirrors_into_the_home_old_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(brake.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path / "mybrake"))
    assert brake._legacy_counterpart() == brake.LEGACY_STATE_DIR
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path / "genealogy_brake"))
    assert brake._legacy_counterpart() == str(tmp_path / "rodokmen_slusne")
