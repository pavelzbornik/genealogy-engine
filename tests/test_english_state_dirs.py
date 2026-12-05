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

from engine.adapters.common import cache, slusne  # noqa: E402

HOST = "archive.example.org"   # not on the banned list, default limits


# --- choosing a folder and an env var ------------------------------------------------------------------------------
def test_choose_dir_prefers_the_english_folder_when_it_exists(tmp_path):
    new, old = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    new.mkdir(), old.mkdir()
    assert slusne._choose_dir(str(new), str(old)) == str(new)


def test_choose_dir_falls_back_to_the_old_folder_when_only_it_exists(tmp_path):
    new, old = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    old.mkdir()
    assert slusne._choose_dir(str(new), str(old)) == str(old)


def test_choose_dir_creates_the_english_folder_on_a_fresh_machine(tmp_path):
    assert slusne._choose_dir(str(tmp_path / "genealogy_brake"), str(tmp_path / "rodokmen_slusne")) == \
        str(tmp_path / "genealogy_brake")


def test_env_reads_the_english_name_first(monkeypatch):
    monkeypatch.setenv("GENEALOGY_BRAKE_STATE", "/new")
    monkeypatch.setenv("SLUSNE_STAV", "/old")
    assert slusne._env("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV") == "/new"
    monkeypatch.delenv("GENEALOGY_BRAKE_STATE")
    assert slusne._env("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV") == "/old"


def test_default_folder_names_are_english():   # the autouse fixture replaces the constants, so read the source
    brake, images = (Path(m.__file__).read_text(encoding="utf-8") for m in (slusne, cache))
    assert 'DEFAULT_STATE_DIR = os.path.join(_CACHE_BASE, "genealogy_brake")' in brake
    assert 'LEGACY_STATE_DIR = os.path.join(_CACHE_BASE, "rodokmen_slusne")' in brake
    assert 'DEFAULT_ROOT_DIR = os.path.join(_CACHE_BASE, "genealogy_images")' in images
    assert 'LEGACY_ROOT_DIR = os.path.join(_CACHE_BASE, "rodokmen_snimky")' in images


# --- the stop state never splits between the two folders -----------------------------------------------------------
@pytest.fixture
def two_dirs(tmp_path, monkeypatch):
    primary, other = tmp_path / "genealogy_brake", tmp_path / "rodokmen_slusne"
    primary.mkdir(), other.mkdir()
    monkeypatch.setattr(slusne, "_state_dir", lambda: str(primary))
    monkeypatch.setattr(slusne, "_other_state_dirs", lambda: [str(other)])
    monkeypatch.setattr(slusne, "_announced", set())
    return primary, other


def write_stop(folder, until):
    (folder / f"{HOST}.json").write_text(json.dumps({"stop": until, "duvod": "HTTP 403", "poradi": 1}), encoding="utf-8")


def test_a_stop_recorded_in_the_old_folder_stops_new_code(two_dirs):
    _, other = two_dirs
    write_stop(other, time.time() + 600)
    with pytest.raises(slusne.Stopped):
        slusne.wait_turn(f"https://{HOST}/x")


def test_an_expired_stop_in_the_old_folder_does_not_stop(two_dirs):
    _, other = two_dirs
    write_stop(other, time.time() - 1)
    slusne.wait_turn(f"https://{HOST}/x")


def test_a_new_stop_is_mirrored_into_the_old_folder_for_older_copies(two_dirs):
    primary, other = two_dirs
    with pytest.raises(slusne.Stopped):
        slusne.stop_site(HOST, "HTTP 429")
    for folder in (primary, other):
        st = json.loads((folder / f"{HOST}.json").read_text(encoding="utf-8"))
        assert st["stop"] > time.time() and st["duvod"] == "HTTP 429"


def test_unblock_clears_the_stop_in_both_folders(two_dirs, capsys):
    primary, other = two_dirs
    write_stop(primary, time.time() + 600)
    write_stop(other, time.time() + 600)
    slusne.main(["unblock", HOST])
    for folder in (primary, other):
        assert "stop" not in json.loads((folder / f"{HOST}.json").read_text(encoding="utf-8"))


def test_status_lists_a_stop_from_the_old_folder(two_dirs, capsys):
    _, other = two_dirs
    write_stop(other, time.time() + 600)
    slusne.main(["status"])
    assert f"STOPPED {HOST}" in capsys.readouterr().out


def test_old_name_env_still_sets_the_curl_for_bash_children():
    src = Path(slusne.__file__).read_text(encoding="utf-8")
    assert '_env("GENEALOGY_BRAKE_CURL", "SLUSNE_CURL")' in src
    assert "GENEALOGY_BRAKE_CURL=real_curl" in src and "SLUSNE_CURL=real_curl" in src


def test_user_agent_stays_rodokmen_and_says_why():
    src = Path(slusne.__file__).read_text(encoding="utf-8")
    assert slusne.UA == "Mozilla/5.0 (rodokmen)"
    assert "robots.txt" in src[src.index("UA = ") - 400:src.index("UA = ")]


def test_arko_batches_refuse_while_the_old_folder_has_the_portal_stopped(two_dirs):
    from engine.adapters.fr import arko
    _, other = two_dirs
    (other / "archives-isere.fr.json").write_text(json.dumps({"stop": time.time() + 600, "duvod": "HTTP 403"}),
                                                  encoding="utf-8")
    with pytest.raises(ValueError, match="is stopped until"):
        arko.reserve_batch("archivesenligne1.archives-isere.fr", 5)
