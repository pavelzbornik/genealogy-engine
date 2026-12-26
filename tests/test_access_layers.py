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


# --- engine page layers -----------------------------------------------------------------------------------------------

PAGE = {"robots": "allowed", "final_url": URL, "status": 200, "title": "Recherche", "text": "Durand, 1902",
        "html": "<html><title>Recherche</title></html>"}


def _runner(result=None):
    page = dict(PAGE if result is None else result)

    def run(config, turn):
        if not turn("robots"):
            return {"stopped": True}
        if config.get("ignore_robots"):
            page["robots"] = "allowed"
        if page.get("robots") != "allowed":
            return dict(page)
        if not turn("page"):
            return {"stopped": True}
        return dict(page)
    return run


@pytest.fixture
def ws(state, tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    _settings(root, layer_consent="ask")
    return root


def _settings(root, **keys):
    (root / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"], **keys}), encoding="utf-8")


def _read(root, result=None, url=URL):
    from engine.adapters.common import page_reader

    return page_reader.read(str(root), url, runner=_runner(result))


def _layers(root, site=SITE, **kw):
    from engine.adapters.common import page_reader

    return page_reader.layers(str(root), site, **kw)


def _rung(out, name):
    return next(r for r in out["layers"] if r["layer"] == name)


@pytest.mark.parametrize("layer", ["script", "reader", "trawl", "browser"])
def test_matricula_requires_a_separate_live_yes_per_layer(ws, layer, monkeypatch):
    from engine.adapters.common import brake

    host = "data.matricula-online.eu"
    image = "hosted-images.matricula-online.eu"
    assert _layers(ws, host)[2]["next"]["ask"]
    assert _layers(ws, host, check=layer)[0] == 2
    assert _layers(ws, host, allow=layer, reason="yes", hours=1, source="chat")[0] == 0
    assert _layers(ws, image, check=layer)[0] == 0
    assert _layers(ws, image, check="script" if layer != "script" else "browser")[0] == 2
    _settings(ws)
    assert _layers(ws, host, check=layer)[0] == 2
    _settings(ws, layer_consent="ask")
    later = brake.time.time() + 3601
    monkeypatch.setattr(brake.time, "time", lambda: later)
    assert _layers(ws, host, check=layer)[0] == 2


def test_matricula_reader_checks_before_navigation(ws):
    url = "https://data.matricula-online.eu/en/"
    assert _read(ws, dict(PAGE, final_url=url), url).code == 2
    assert _layers(ws, url, allow="reader", reason="yes")[0] == 0
    assert _read(ws, dict(PAGE, final_url=url), url).code == 0
    assert _layers(ws, SITE, allow="reader", reason="yes")[0] == 2
    assert _layers(ws, SITE, allow="script", reason="yes")[0] == 2
    assert _layers(ws, SITE, check="script")[0] == 2


def test_matricula_reader_rechecks_consent_after_waiting_for_the_page(ws, monkeypatch):
    from engine.adapters.common import brake, page_reader

    url = "https://data.matricula-online.eu/en/"
    assert _layers(ws, url, allow="reader", reason="yes")[0] == 0

    def run(config, turn):
        assert turn("robots.txt")
        monkeypatch.setattr(brake, "wait_turn", lambda key: _layers(ws, url, clear="reader"))
        assert not turn(url)
        return {"stopped": True}

    result = page_reader.read(str(ws), url, runner=run)
    assert result.code == 2 and not result.accepted


@pytest.mark.parametrize("client", ["http", "url"])
def test_matricula_script_rechecks_consent_after_waiting(ws, monkeypatch, client):
    import http.client
    from engine.adapters.common import brake

    host = "data.matricula-online.eu"
    monkeypatch.chdir(ws)
    assert _layers(ws, host, allow="script", reason="yes")[0] == 0
    brake.wait_turn(host)
    monkeypatch.setattr(brake.time, "sleep", lambda seconds: _layers(ws, host, clear="script"))
    if client == "http":
        # The HTTP hook may have been installed by the standalone import of brake.
        hook = sys.modules[http.client.HTTPConnection.putrequest.__module__]
        monkeypatch.setattr(hook, "_state_dir", brake._state_dir)
        monkeypatch.setattr(hook, "_other_state_dirs", brake._other_state_dirs)
        monkeypatch.setattr(hook, "_legacy_counterpart", brake._legacy_counterpart)
        with pytest.raises(hook.Stopped):
            http.client.HTTPSConnection(host).putrequest("GET", "/en/")
    else:
        with pytest.raises(brake.Stopped):
            brake.wait_turn(f"https://{host}/en/")
    assert _layers(ws, host, check="script")[0] == 2


def test_matricula_script_cannot_reuse_another_workspace_or_expired_yes(ws, tmp_path, monkeypatch):
    from engine.adapters.common import brake

    host = "data.matricula-online.eu"
    other = tmp_path / "other"
    other.mkdir()
    _settings(other, layer_consent="ask")
    assert _layers(ws, host, allow="script", hours=1, reason="yes")[0] == 0
    monkeypatch.chdir(other)
    with pytest.raises(brake.Stopped):
        brake.check_banned(host, "/book/")
    monkeypatch.chdir(ws)
    brake.check_banned(host, "/book/")
    later = brake.time.time() + 3601
    monkeypatch.setattr(brake.time, "time", lambda: later)
    with pytest.raises(brake.Stopped):
        brake.check_banned(host, "/book/")


def test_matricula_script_checks_permission_and_stops_before_fetch(ws, monkeypatch):
    from engine.adapters.common import brake

    host = "img.data.matricula-online.eu"
    monkeypatch.chdir(ws)
    with pytest.raises(brake.Stopped):
        brake.check_banned(host, "/scan.jpg")
    assert _layers(ws, host, allow="script", reason="yes")[0] == 0
    brake.check_banned(host, "/scan.jpg")
    _stop(host)
    assert _layers(ws, host, check="script")[0] == 3
    with pytest.raises(brake.Stopped):
        brake.wait_turn("https://" + host + "/scan.jpg")
    _layers(ws, host, clear="script")
    with pytest.raises(brake.Stopped):
        brake.check_banned(host, "/scan.jpg")


def test_after_a_refusal_the_ladder_suggests_trawl_and_asks(ws):
    assert _read(ws, dict(PAGE, status=403)).code == 3
    code, _, out = _layers(ws)
    assert code == 0
    assert _rung(out, "reader")["result"]["result"] == "refused" and _rung(out, "reader")["stopped"]
    assert _rung(out, "robots")["stopped"]
    assert out["next"] == {"layer": "trawl", "ask": True}


def test_a_trawl_allowance_opens_trawl_but_never_the_reader(ws):
    _read(ws, dict(PAGE, status=403))
    assert _layers(ws, check="trawl")[0] == 2
    assert _layers(ws, allow="trawl", hours=2, reason="user answered: use trawl now")[0] == 0
    assert _layers(ws, check="trawl")[0] == 0
    code, _, out = _layers(ws, check="reader")
    assert code == 3 and out["stopped_until"]
    assert _read(ws).code == 3


def test_without_a_stop_or_robots_failure_trawl_needs_no_consent(ws):
    assert _layers(ws, check="trawl")[0] == 0
    _settings(ws)                                   # no layer_consent either
    assert _layers(ws, check="trawl")[0] == 0


def test_a_failed_trawl_moves_next_to_the_browser_for_24_hours(ws, monkeypatch):
    from engine.adapters.common import brake

    _read(ws, dict(PAGE, status=403))
    assert _layers(ws, note="trawl", result="failed", why="Cloudflare wall at tier 3")[0] == 0
    out = _layers(ws)[2]
    assert _rung(out, "trawl")["dead"] and out["next"]["layer"] == "browser"
    real = brake.time.time
    monkeypatch.setattr(brake.time, "time", lambda: real() + 24 * 3600 + 5)
    assert not _rung(_layers(ws)[2], "trawl")["dead"]


def test_a_trawl_refusal_stops_trawl_but_not_the_browser(ws):
    from engine.adapters.common import brake

    _read(ws, dict(PAGE, status=403))
    _layers(ws, allow="trawl", hours=2, reason="user answered: use trawl")
    _layers(ws, allow="browser", hours=2, reason="user answered: click the check")
    assert _layers(ws, note="trawl", result="refused", why="HTTP 403 at tier 2")[0] == 0
    assert brake._load(brake._state_path(SITE))["poradi"] == 2
    assert _layers(ws, check="trawl")[0] == 3
    assert _layers(ws, check="browser")[0] == 0


def test_the_browser_check_needs_an_allowance(ws):
    assert _layers(ws, check="browser")[0] == 2
    _layers(ws, allow="browser", hours=1, reason="user answered: click it")
    assert _layers(ws, check="browser")[0] == 0


def test_a_ticket_does_not_replace_the_yes_where_the_source_needs_both(ws):
    from engine.adapters.common import access, brake

    site = "digi.ceskearchivy.cz"
    grant = access.take("soa-trebon", count=15, owner="lane-a")
    assert isinstance(grant, access.Grant)
    code, msg, out = _layers(ws, site, check="browser")
    assert code == 2 and "no live browser allowance" in msg and "own_route" not in out
    assert _layers(ws, site, allow="browser", hours=1, reason="user answered: yes")[0] == 0
    assert _layers(ws, site, check="browser")[0] == 0
    with pytest.raises(brake.Stopped):   # scripts stay banned, ticket and yes or not
        brake.wait_turn(f"https://{site}/1")
    access.done(grant.ticket, used=15)
    assert _layers(ws, site, check="browser")[0] == 0   # the yes outlives the ticket


def test_access_block_holds_the_browser_layer_where_the_source_needs_a_yes(ws):
    from engine.adapters.common import access, brake

    site = "digi.ceskearchivy.cz"
    _layers(ws, site, allow="browser", hours=1, reason="user answered: yes")
    grant = access.take("soa-trebon", count=15, owner="lane-a")
    with pytest.raises(brake.Stopped):
        access.block(grant.ticket, "too many requests")
    assert brake.stop_layer(site) == "browser" and _layers(ws, site, check="browser")[0] == 3
    with pytest.raises(brake.Stopped):
        access.take("soa-trebon", count=1, owner="lane-b")
    with pytest.raises(brake.Stopped):   # a source with its own route keeps the default layer
        access.block("ad38", "Attack detected")
    assert brake.stop_layer("archivesenligne1.archives-isere.fr") == "reader"


def test_without_layer_consent_trawl_and_browser_stay_closed(ws):
    _settings(ws)
    _read(ws, dict(PAGE, status=403))
    for rung in ("trawl", "browser"):
        code, msg, _ = _layers(ws, allow=rung, hours=2, reason="user answered: yes")
        assert code == 2 and "layer_consent" in msg
    out = _layers(ws)[2]
    assert not out["next"].get("ask") and _layers(ws, check="trawl")[0] == 2


def test_trawl_against_robots_txt_also_needs_robots_override(ws):
    res = _read(ws, dict(PAGE, robots="disallowed"))
    assert res.code == 2
    out = _layers(ws)[2]
    assert _rung(out, "reader")["result"]["robots"] is True
    code, msg, _ = _layers(ws, allow="trawl", hours=2, reason="user answered: yes")
    assert code == 2 and "robots_override" in msg
    _settings(ws, layer_consent="ask", robots_override="ask")
    assert _layers(ws)[2]["next"] == {"layer": "robots", "ask": True}
    assert _layers(ws, allow="trawl", hours=2, reason="user answered: yes")[0] == 0


@pytest.mark.parametrize("site,kw", [
    ("https://www.familysearch.org/ark:/x", {"allow": "trawl"}), ("findagrave.com", {"allow": "browser"}),
    ("localhost", {"allow": "trawl"}), (SITE, {"allow": "trawl", "hours": 0}), (SITE, {"allow": "trawl", "hours": 25}),
    (SITE, {"allow": "trawl", "reason": ""}), (SITE, {"allow": "trawl", "reason": "  "}), (SITE, {"allow": "reader"}),
    (SITE, {"allow": "ladder"}),
])
def test_allow_refusals(ws, site, kw):
    args = dict({"hours": 2, "reason": "user answered: yes"}, **kw)
    assert _layers(ws, site, **args)[0] == 2


def test_own_route_sources_are_outside_the_ladder(ws):
    code, msg, out = _layers(ws, "https://www.familysearch.org/ark:/61903/x")
    assert code == 0 and out["own_route"] is True and "archive skill" in msg
    assert _layers(ws, "findagrave.com", check="trawl")[0] == 2


def test_another_workspace_allowance_does_not_pass(ws, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    _settings(other, layer_consent="ask")
    _read(ws, dict(PAGE, status=403))
    _layers(other, allow="trawl", hours=2, reason="user answered: yes")
    assert _layers(ws, check="trawl")[0] == 2


def test_page_robots_and_allow_robots_share_one_record(ws):
    from engine.adapters.common import page_reader

    _settings(ws, layer_consent="ask", robots_override="ask")
    assert _layers(ws, allow="robots", hours=2, reason="user answered: read it")[0] == 0
    assert page_reader.robots_override(str(ws), SITE)[0] == 0
    page_reader.robots_override(str(ws), SITE, clear=True)
    assert _layers(ws, check="robots")[0] == 2


def test_allow_robots_needs_robots_override(ws):
    code, msg, _ = _layers(ws, allow="robots", hours=2, reason="user answered: read it")
    assert code == 2 and "robots_override" in msg


def test_page_read_records_its_rung_on_every_exit(ws):
    from engine.adapters.common import brake

    assert _read(ws).code == 0
    assert brake.layer_results(SITE)["reader"]["result"] == "worked"
    assert _read(ws, dict(PAGE, title="Just a moment...", text="Checking your browser")).code == 1
    assert brake.layer_results(SITE)["reader"]["result"] == "failed"
    assert _read(ws, dict(PAGE, robots="disallowed")).code == 2
    assert brake.layer_results(SITE)["reader"]["robots"] is True
    assert _read(ws, dict(PAGE, status=429)).code == 3
    first = brake.layer_results(SITE)["reader"]
    assert first["result"] == "refused"
    assert _read(ws).code == 3                       # already stopped: writes nothing
    assert brake.layer_results(SITE)["reader"] == first


def test_page_read_under_the_robots_override_records_the_robots_rung(ws):
    from engine.adapters.common import brake

    _settings(ws, robots_override="ask")
    _read(ws, dict(PAGE, robots="disallowed"))
    _layers(ws, allow="robots", hours=2, reason="user answered: read it")
    assert _read(ws, dict(PAGE, robots="disallowed")).code == 0
    assert brake.layer_results(SITE)["robots"]["result"] == "worked"


def test_page_read_writes_nothing_for_other_exit_2_cases(ws):
    from engine.adapters.common import brake

    assert _read(ws, dict(PAGE, final_url="https://elsewhere.example.org/x")).code == 2
    assert _read(ws, url="https://www.familysearch.org/ark:/x").code == 2
    assert brake.layer_results(SITE) == {}


def test_note_refusal_on_the_reader_records_a_reader_stop(ws):
    from engine.adapters.common import brake

    assert _layers(ws, note="reader", result="refused", why="403 in the browser")[0] == 0
    assert brake.stop_layer(SITE) == "reader"


@pytest.mark.parametrize("kw", [{"note": "ladder", "result": "failed"}, {"note": "trawl", "result": "maybe"},
                                {"check": "ladder"}, {"clear": "ladder"}])
def test_unknown_rungs_and_results_exit_2(ws, kw):
    assert _layers(ws, **kw)[0] == 2


def test_clear_and_list(ws):
    _read(ws, dict(PAGE, status=403))
    _layers(ws, allow="trawl", hours=2, reason="user answered: yes")
    _layers(ws, note="trawl", result="failed", why="wall")
    out = _layers(ws, None, list_only=True)[2]
    assert [(a["site"], a["layer"]) for a in out["allowances"]] == [(SITE, "trawl")]
    assert [(d["site"], d["layer"]) for d in out["dead"]] == [(SITE, "reader"), (SITE, "trawl")]
    code, _, out = _layers(ws, clear="trawl")
    assert code == 0 and out["cleared_allowance"] and out["cleared_result"]
    assert _layers(ws, check="trawl")[0] == 2


def test_malformed_state_crashes_nothing(ws):
    from engine.adapters.common import brake

    brake._save(brake._state_path(SITE), {"stop": brake.time.time() + 600, "layer": 7, "layers": {"trawl": "x"},
                                          "layer_allow": {"trawl": []}})
    assert _layers(ws)[0] == 0 and _layers(ws, check="trawl")[0] == 2 and _layers(ws, None, list_only=True)[0] == 0


def test_cli_page_layers(ws):
    import subprocess

    env = dict(os.environ, GENEALOGY_BRAKE_STATE=str(ws.parent / "cli-brake"))
    run = lambda *a: subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws), "page", "layers",
                                     *a], capture_output=True, text=True, cwd=ROOT, env=env)
    done = run(SITE)
    assert done.returncode == 0 and json.loads(done.stdout)["next"]["layer"] == "reader"
    done = run(SITE, "--note", "trawl", "failed", "--why", "wall at tier 3")
    assert done.returncode == 0
    assert run(SITE, "--check", "browser").returncode == 2
    assert run(SITE, "--allow", "browser", "--hours", "1", "--reason", "user answered: yes").returncode == 0
    assert run(SITE, "--check", "browser").returncode == 0


def test_a_browser_allowance_stops_counting_when_the_owner_removes_layer_consent(ws):
    _layers(ws, allow="browser", hours=2, reason="user answered: click it")
    _settings(ws)
    assert _layers(ws, check="browser")[0] == 2


def test_clearing_or_overwriting_the_reader_result_keeps_the_robots_denial(ws):
    from engine.adapters.common import brake

    _settings(ws, layer_consent="ask")                 # no robots_override
    _read(ws, dict(PAGE, robots="disallowed"))
    _layers(ws, clear="reader")
    assert _layers(ws, check="trawl")[0] == 2
    _layers(ws, note="reader", result="worked", why="another page")
    assert _layers(ws, check="trawl")[0] == 2
    assert _read(ws).code == 0                         # an allowed page on the same site
    assert _layers(ws, check="trawl")[0] == 2
    assert brake.robots_denied(SITE)


def test_the_mirror_never_lowers_a_live_stop_layer(state, tmp_path):
    from engine.adapters.common import brake

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    now = brake.time.time()
    path = legacy / brake._state_file(SITE)
    path.write_text(json.dumps({"stop": now + 600, "layer": "trawl", "duvod": "x", "odmitnuti": [now]}), encoding="utf-8")
    _stop(SITE, layer="reader")                       # a later-ending reader stop from this folder
    assert json.loads(path.read_text(encoding="utf-8"))["layer"] == "trawl"


def test_a_result_dated_in_the_future_counts_as_none(state):
    from engine.adapters.common import brake

    now = brake.time.time()
    brake._save(brake._state_path(SITE), {"layers": {"trawl": {"result": "failed", "at": now + 30}},
                                          "robots_denied": now + 30})
    assert brake.layer_results(SITE, now=now) == {} and not brake.robots_denied(SITE, now=now)


def test_the_ladder_shows_a_live_vpn_override_and_an_own_route_gate_allowance(ws):
    from engine.adapters.common import brake

    brake.set_override(SITE, "vpn", brake.time.time() + 3600, "user confirmed: vpn")
    assert _layers(ws)[2]["vpn_override"]["reason"] == "user confirmed: vpn"
    url = "https://archivesenligne1.archives-isere.fr/x"
    brake.set_gate_allow(url, "ad38", os.path.realpath(ws), brake.time.time() + 3600, "user answered: click")
    out = _layers(ws, url)[2]
    assert out["own_route"] and out["gate_allowance"]["reason"] == "user answered: click"


def test_cli_page_layers_prints_a_table_with_ages(ws):
    import subprocess

    env = dict(os.environ, GENEALOGY_BRAKE_STATE=str(ws.parent / "cli-brake2"))
    run = lambda *a: subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws), "page", "layers",
                                     *a], capture_output=True, text=True, cwd=ROOT, env=env)
    run(SITE, "--note", "trawl", "failed", "--why", "wall at tier 3")
    done = run(SITE)
    assert "trawl" in done.stderr and "failed" in done.stderr and "ago" in done.stderr and "next:" in done.stderr
    json.loads(done.stdout)


# --- how a layer reached the site, the user layer, consent source, worked memory --------------------------------------

def test_browser_results_keep_url_and_nav_apart(state):
    from engine.adapters.common import brake

    brake.note_layer(SITE, "browser", "failed", "Sorry, you have been blocked", "noted", how="url")
    brake.note_layer(SITE, "browser", "worked", "home page search box", "noted", how="nav")
    assert brake.layer_dead(SITE, "browser") and not brake.layer_dead(SITE, "browser", how="nav")
    res = brake.layer_results(SITE)
    assert res["browser"]["result"] == "failed" and res["browser:nav"]["result"] == "worked"
    assert brake.clear_layer_result(SITE, "browser") is True
    assert brake.layer_results(SITE) == {}


def test_how_is_only_for_the_browser_layer(state):
    from engine.adapters.common import brake

    with pytest.raises(ValueError):
        brake.note_layer(SITE, "trawl", "failed", "x", "noted", how="nav")
    with pytest.raises(ValueError):
        brake.note_layer(SITE, "browser", "failed", "x", "noted", how="teleport")


def test_worked_counts_for_30_days_and_failures_for_24_hours(state):
    from engine.adapters.common import brake

    now = brake.time.time()
    brake.note_layer(SITE, "browser", "worked", "nav", "noted", how="nav", now=now)
    brake.note_layer(SITE, "trawl", "failed", "wall", "noted", now=now)
    later = now + 25 * 3600
    res = brake.layer_results(SITE, now=later)
    assert "browser:nav" in res and "trawl" not in res
    assert "browser:nav" not in brake.layer_results(SITE, now=now + 31 * 86400)


def test_the_user_layer_ranks_above_the_browser(state):
    from engine.adapters.common import brake

    _stop(SITE, layer="browser")
    assert brake.stop_holds(SITE, "browser") and not brake.stop_holds(SITE, "user")
    brake.note_layer(SITE, "user", "worked", "the user found it", "noted")
    assert brake.layer_results(SITE)["user"]["result"] == "worked"


def test_allowances_record_their_source(state, tmp_path):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    brake.set_layer_allow(SITE, "browser", ws, brake.time.time() + 3600, "if you use it via the browser it works",
                          source="chat")
    assert brake.layer_allow_for(SITE, "browser", ws)["source"] == "chat"
    brake.set_layer_allow(SITE, "trawl", ws, brake.time.time() + 3600, "user answered: yes")
    assert brake.layer_allow_for(SITE, "trawl", ws)["source"] == "dialog"
    with pytest.raises(ValueError):
        brake.set_layer_allow(SITE, "trawl", ws, brake.time.time() + 3600, "x", source="relay")


def test_the_stop_message_says_another_layer(state, capsys):
    _stop(SITE)
    err = capsys.readouterr().err
    assert "another layer" in err and "higher layer" not in err and "engine page layers" in err


def test_brake_status_shows_how_and_source(state, tmp_path, capsys):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    brake.note_layer(SITE, "browser", "worked", "home page search box", "noted", how="nav")
    brake.set_layer_allow(SITE, "browser", ws, brake.time.time() + 3600, "can you try?", source="chat")
    brake._status()
    out = capsys.readouterr().out
    assert "browser (nav) layer worked" in out and "from the chat" in out


def test_a_failed_url_leaves_nav_open_and_next_follows_what_worked(ws, monkeypatch):
    from engine.adapters.common import brake

    _read(ws, dict(PAGE, status=403))
    _layers(ws, note="trawl", result="failed", why="Cloudflare wall at tier 3")
    assert _layers(ws, note="browser", result="failed", how="url", why="Sorry, you have been blocked")[0] == 0
    assert _layers(ws, note="browser", result="worked", how="nav", why="home page search box")[0] == 0
    out = _layers(ws)[2]
    b = _rung(out, "browser")
    assert not b["dead"] and b["ways"]["url"]["dead"] and not b["ways"]["nav"]["dead"]
    real = brake.time.time
    monkeypatch.setattr(brake.time, "time", lambda: real() + 25 * 3600)   # the stop and trawl's failure are over
    out = _layers(ws)[2]
    assert not _rung(out, "trawl")["dead"]
    assert out["next"]["layer"] == "browser" and out["next"]["how"] == "nav"
    assert out["next"]["because"].startswith("worked") and out["next"]["ask"] is True


def test_a_worked_result_older_than_30_days_no_longer_decides_next(ws, monkeypatch):
    from engine.adapters.common import brake

    _layers(ws, note="browser", result="worked", how="nav", why="search box")
    real = brake.time.time
    monkeypatch.setattr(brake.time, "time", lambda: real() + 31 * 86400)
    nxt = _layers(ws)[2]["next"]
    assert nxt["layer"] == "reader" and "because" not in nxt


def test_without_a_worked_layer_next_keeps_the_default_order(ws):
    nxt = _layers(ws)[2]["next"]
    assert nxt["layer"] == "reader" and "because" not in nxt


def test_allow_records_the_source_of_the_yes(ws):
    from engine.adapters.common import brake

    code, _, out = _layers(ws, allow="browser", hours=2, reason="if you use it via the browser it works, can you try?",
                           source="chat")
    assert code == 0 and out["source"] == "chat"
    assert brake.layer_allow_for(SITE, "browser", os.path.realpath(ws))["source"] == "chat"
    assert _layers(ws, allow="browser", hours=2, reason="x", source="relay")[0] == 2
    listed = _layers(ws, None, list_only=True)[2]["allowances"]
    assert listed[0]["source"] == "chat"


def test_how_only_with_the_browser_layer_and_known_values(ws):
    assert _layers(ws, note="trawl", result="failed", how="nav", why="x")[0] == 2
    assert _layers(ws, note="browser", result="failed", how="teleport", why="x")[0] == 2


def test_the_user_layer_needs_no_allowance_and_outlasts_a_browser_stop(ws):
    assert _layers(ws, allow="user", hours=2, reason="x")[0] == 2
    assert _layers(ws, note="browser", result="refused", how="nav", why="HTTP 403")[0] == 0
    assert _layers(ws, check="browser")[0] == 3
    assert _layers(ws, check="user")[0] == 0
    assert _layers(ws, note="user", result="worked", why="the user found the article")[0] == 0


def test_the_table_tells_how_to_navigate(ws):
    from engine.adapters.common import page_reader

    _layers(ws, note="browser", result="worked", how="nav", why="search box")
    text = page_reader.layers_table(_layers(ws)[2])
    assert "browser" in text and "nav" in text and "search box" in text and "don't type the search address" in text


def test_cli_page_layers_takes_how_and_source(ws):
    import subprocess

    env = dict(os.environ, GENEALOGY_BRAKE_STATE=str(ws.parent / "cli-brake3"))
    run = lambda *a: subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws), "page", "layers",
                                     *a], capture_output=True, text=True, cwd=ROOT, env=env)
    assert run(SITE, "--note", "browser", "worked", "--how", "nav", "--why", "search box").returncode == 0
    assert run(SITE, "--allow", "browser", "--source", "chat", "--reason", "can you try?").returncode == 0
    out = json.loads(run(SITE).stdout)
    assert out["next"]["layer"] == "browser" and out["next"]["how"] == "nav"


def test_without_layer_consent_next_skips_the_agent_browser_for_the_user(ws):
    _settings(ws)                                       # no layer_consent
    _read(ws, dict(PAGE, status=403))
    _layers(ws, note="browser", result="worked", how="nav", why="search box")   # shared from another workspace
    nxt = _layers(ws)[2]["next"]
    assert nxt["layer"] == "user" and not nxt["ask"]


def test_brake_status_shows_the_source_of_a_robots_override(state, tmp_path, capsys):
    from engine.adapters.common import brake

    ws = str(tmp_path / "ws")
    brake.set_layer_allow(SITE, "robots", ws, brake.time.time() + 3600, "read it anyway", source="chat")
    brake._status()
    assert "from the chat" in capsys.readouterr().out
