"""Access layers: per-rung stops, rung results and allowances in the brake, and `engine page layers` (no browser)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SITE = "presse.bibliotheque-exemple.fr"   # a made-up public site the brake watches under its own name
URL = f"https://{SITE}/recherche?q=Durand"


@pytest.fixture
def state(tmp_path, monkeypatch):
    from engine.adapters.common import brake

    d = tmp_path / "brake"
    d.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(d))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(brake, "_legacy_counterpart", lambda: str(tmp_path / "legacy"))
    monkeypatch.setattr(brake, "_announced", set())
    monkeypatch.setattr(brake.time, "sleep", lambda s: None)
    return d


def _stop(host, reason="HTTP 403", layer="reader"):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site(host, reason, layer=layer)


# --- per-rung stops ---------------------------------------------------------------------------------------------------

def test_a_stop_without_a_layer_holds_the_reader_rungs_only(state):
    from engine.adapters.common import brake

    _stop(SITE)
    assert brake.stop_layer(SITE) == "reader"
    assert brake.stop_holds(SITE, "reader") and brake.stop_holds(SITE, "robots")
    assert not brake.stop_holds(SITE, "trawl") and not brake.stop_holds(SITE, "browser")
    with pytest.raises(brake.Stopped):   # scripts and the page reader stay stopped
        brake.wait_turn(SITE)


def test_an_older_stop_record_without_a_layer_counts_as_reader(state):
    from engine.adapters.common import brake

    path = brake._state_path(SITE)
    brake._save(path, {"stop": brake.time.time() + 600, "duvod": "old", "kdy": "x", "odmitnuti": [brake.time.time()]})
    assert brake.stop_layer(SITE) == "reader" and not brake.stop_holds(SITE, "trawl")
    st = brake._load(path)
    st["layer"] = ["nonsense"]
    brake._save(path, st)
    assert brake.stop_layer(SITE) == "reader"


def test_a_refusal_on_a_higher_rung_escalates_and_holds_that_rung(state):
    from engine.adapters.common import brake

    _stop(SITE)
    first = brake.stopped_until(SITE)
    _stop(SITE, "Cloudflare 403", layer="trawl")
    st = brake._load(brake._state_path(SITE))
    assert st["layer"] == "trawl" and st["poradi"] == 2 and len(st["odmitnuti"]) == 2
    assert brake.stopped_until(SITE) >= brake.time.time() + brake.STOP_DURATIONS[1] - 5 > first
    assert brake.stop_holds(SITE, "trawl") and not brake.stop_holds(SITE, "browser")


def test_a_refusal_at_the_same_or_a_lower_rung_is_not_a_new_refusal(state):
    from engine.adapters.common import brake

    _stop(SITE, layer="trawl")
    _stop(SITE, layer="reader")
    _stop(SITE, layer="trawl")
    st = brake._load(brake._state_path(SITE))
    assert st["layer"] == "trawl" and st["poradi"] == 1


def test_the_mirror_copies_the_layer(state, tmp_path):
    from engine.adapters.common import brake

    _stop(SITE, layer="browser")
    legacy = json.loads((tmp_path / "legacy" / brake._state_file(SITE)).read_text(encoding="utf-8"))
    assert legacy["layer"] == "browser"


def test_the_stop_message_points_to_page_layers(state, capsys):
    _stop(SITE)
    err = capsys.readouterr().err
    assert "engine page layers" in err and "another tool, the browser" not in err


def test_cli_brake_stop_takes_a_layer(state):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.main(["stop", SITE, "--layer", "trawl", "Cloudflare", "wall"])
    st = brake._load(brake._state_path(SITE))
    assert st["layer"] == "trawl" and "Cloudflare wall" in st["duvod"]
    with pytest.raises(SystemExit) as e:
        brake.main(["stop", SITE, "--layer", "ladder"])
    assert e.value.code not in (0, None, 3)


# --- rung results -----------------------------------------------------------------------------------------------------

def test_results_count_for_24_hours_and_a_later_worked_replaces_them(state):
    from engine.adapters.common import brake

    now = brake.time.time()
    brake.note_layer(SITE, "trawl", "failed", "Cloudflare wall at tier 3", "noted", now=now)
    res = brake.layer_results(SITE, now=now + 60)
    assert res["trawl"]["result"] == "failed" and res["trawl"]["why"] == "Cloudflare wall at tier 3"
    assert brake.layer_dead(SITE, "trawl", now=now + 60)
    assert not brake.layer_dead(SITE, "trawl", now=now + 24 * 3600 + 1)
    brake.note_layer(SITE, "trawl", "worked", "tier 1", "noted", now=now + 120)
    assert not brake.layer_dead(SITE, "trawl", now=now + 180)


def test_a_robots_failure_is_marked(state):
    from engine.adapters.common import brake

    brake.note_layer(SITE, "reader", "failed", "robots.txt disallows /recherche", "page read", robots=True)
    assert brake.layer_results(SITE)["reader"]["robots"] is True


def test_note_layer_rejects_unknown_rungs_and_results(state):
    from engine.adapters.common import brake

    with pytest.raises(ValueError):
        brake.note_layer(SITE, "ladder", "failed", "x", "noted")
    with pytest.raises(ValueError):
        brake.note_layer(SITE, "trawl", "maybe", "x", "noted")
    with pytest.raises(ValueError):
        brake.note_layer("localhost", "trawl", "failed", "x", "noted")


@pytest.mark.parametrize("entry", [None, "failed", {"result": "failed"}, {"result": "failed", "at": "x"},
                                   {"result": "failed", "at": float("inf")}, {"result": "nope", "at": 1},
                                   {"result": "failed", "at": 9e99}, {"result": "failed", "at": True}])
def test_malformed_results_count_as_none(state, entry):
    from engine.adapters.common import brake

    path = brake._state_path(SITE)
    brake._save(path, {"layers": {"trawl": entry, "ladder": {"result": "failed", "at": brake.time.time()}}})
    assert brake.layer_results(SITE) == {}
    brake._save(path, {"layers": ["x"]})
    assert brake.layer_results(SITE) == {}


def test_clear_layer_result(state):
    from engine.adapters.common import brake

    brake.note_layer(SITE, "trawl", "failed", "wall", "noted")
    assert brake.clear_layer_result(SITE, "trawl") is True
    assert brake.layer_results(SITE) == {} and brake.clear_layer_result(SITE, "trawl") is False


# --- allowances -------------------------------------------------------------------------------------------------------

def test_allowances_are_per_rung_site_and_workspace(state, tmp_path):
    from engine.adapters.common import brake

    ws, other = str(tmp_path / "ws"), str(tmp_path / "other")
    now = brake.time.time()
    brake.set_layer_allow(SITE, "trawl", ws, now + 3600, "user answered: use trawl")
    assert brake.layer_allow_for(SITE, "trawl", ws)["reason"] == "user answered: use trawl"
    assert brake.layer_allow_for(SITE, "browser", ws) is None
    assert brake.layer_allow_for(SITE, "trawl", other) is None
    assert [(s, r, w) for s, r, w, _ in brake.list_layer_allows()] == [(SITE, "trawl", ws)]
    assert brake.clear_layer_allow(SITE, "trawl", ws) is True
    assert brake.layer_allow_for(SITE, "trawl", ws) is None


def test_the_robots_rung_shares_the_robots_override_record(state, tmp_path):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    brake.set_layer_allow(SITE, "robots", ws, brake.time.time() + 3600, "user answered: read it")
    assert brake.robots_override_for(SITE, ws)["reason"] == "user answered: read it"
    brake.clear_robots_override(SITE, ws)
    assert brake.layer_allow_for(SITE, "robots", ws) is None


def test_malformed_allowances_count_as_none(state, tmp_path):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    path = brake._state_path(SITE)
    brake._save(path, {"layer_allow": {"trawl": {ws: {"until": float("inf"), "set": 0, "reason": "x"}},
                                       "browser": "x", "ladder": {ws: {}}}})
    assert brake.layer_allow_for(SITE, "trawl", ws) is None and brake.list_layer_allows() == []
    brake._save(path, {"layer_allow": ["x"]})
    assert brake.layer_allow_for(SITE, "browser", ws) is None and brake.list_layer_allows() == []


def test_brake_status_shows_rung_results_allowances_and_the_stop_layer(state, tmp_path, capsys):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    brake.note_layer(SITE, "trawl", "failed", "Cloudflare wall at tier 3", "noted")
    brake.set_layer_allow(SITE, "browser", ws, brake.time.time() + 3600, "user answered: click it")
    _stop(SITE, layer="trawl")
    capsys.readouterr()
    brake._status()
    out = capsys.readouterr().out
    assert "Cloudflare wall at tier 3" in out and "user answered: click it" in out and "trawl" in out
    path = brake._state_path(SITE)
    st = brake._load(path)
    st.update({"layers": "x", "layer_allow": 5, "layer": {}})
    brake._save(path, st)
    brake._status()   # malformed entries crash nothing
