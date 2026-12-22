"""Optional Camoufox page reader: opt-in, brake, robots.txt, refusals, proxy route (fake runner, no browser)."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

URL = "https://gw.geneanet.org/garric?lang=en&n=hugo&oc=0&p=victor"
PAGE = {
    "robots": "allowed",
    "final_url": URL,
    "status": 200,
    "title": "Victor Hugo - Family tree",
    "text": "Victor Hugo. Parents: Joseph Léopold Sigisbert Hugo and Sophie Trébuchet.",
    "html": "<html><title>Victor Hugo</title><body>Parents</body></html>",
}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    from engine.adapters.common import brake

    state = tmp_path / "brake"
    state.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(state))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(brake, "_announced", set())
    monkeypatch.setattr(brake.time, "sleep", lambda s: None)
    for var in ("GENEALOGY_PAGE_PROXY", "GENEALOGY_PAGE_SOLVER", "GENEALOGY_PAGE_PROXY_SOLVER"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "ws"
    root.mkdir()
    (root / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"]}), encoding="utf-8")
    return root


class FakeRunner:
    """Asks for the robots.txt turn, then (when robots allows) the page turn, like the real runner."""

    def __init__(self, result=None, between=None, after=None):
        self.result = dict(PAGE if result is None else result)
        self.calls, self.turns, self.between, self.after = [], [], between, after

    def __call__(self, config, turn):
        self.calls.append(config)
        self.turns.append("robots")
        if not turn("robots"):
            return {"stopped": True}
        if self.result.get("robots") != "allowed":
            return dict(self.result)
        if self.between:
            self.between()
        self.turns.append("page")
        if not turn(config["url"]):
            return {"stopped": True}
        if self.after:
            self.after()
        return dict(self.result)


def _read(root, url=URL, runner=None, **kw):
    from engine.adapters.common import page_reader

    return page_reader.read(str(root), url, runner=runner or FakeRunner(), **kw)


def test_not_enabled_exits_2(ws):
    (ws / "project.json").write_text("{}", encoding="utf-8")
    runner = FakeRunner()
    res = _read(ws, runner=runner)
    assert res.code == 2 and "not enabled" in res.message
    assert runner.calls == []


def test_setup_not_enabled_exits_2(ws):
    from engine.adapters.common import page_reader

    (ws / "project.json").write_text(json.dumps({"optional_tools": []}), encoding="utf-8")
    code, message = page_reader.setup(str(ws), run=lambda *a, **k: pytest.fail("must not install"))
    assert code == 2 and "not enabled" in message


def test_browser_policy_source_exits_2(ws):
    runner = FakeRunner()
    res = _read(ws, "https://www.familysearch.org/ark:/61903/1:1:XXXX", runner=runner)
    assert res.code == 2 and "familysearch" in res.message
    assert runner.calls == []


def test_stopped_host_exits_3(ws):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("geneanet.org", "view limit")
    runner = FakeRunner()
    assert _read(ws, runner=runner).code == 3
    assert runner.calls == []


def test_robots_disallowed_exits_2(ws):
    res = _read(ws, runner=FakeRunner({"robots": "disallowed"}))
    assert res.code == 2 and "robots.txt" in res.message


def test_robots_unreachable_exits_2(ws):
    res = _read(ws, runner=FakeRunner({"robots": "unreachable"}))
    assert res.code == 2 and "robots.txt" in res.message


def test_page_read_prints_text(ws):
    runner = FakeRunner()
    res = _read(ws, runner=runner)
    assert res.code == 0
    out = res.output
    assert out["challenge"] is False and "Trébuchet" in out["text"]
    assert out["via_proxy"] is False and out["brake_route"] == "direct"
    assert "html" not in out
    assert runner.calls[0]["url"] == URL and runner.calls[0]["proxy"] is None
    assert "rodokmen" in runner.calls[0]["robots_agents"]


def test_html_on_request(ws):
    assert "<title>" in _read(ws, want_html=True).output["html"]


def test_challenge_exits_1_without_a_stop(ws):
    from engine.adapters.common import brake

    res = _read(ws, runner=FakeRunner(dict(PAGE, title="Just a moment...", status=403)))
    assert res.code == 1 and res.output["challenge"] is True
    brake.wait_turn("geneanet.org")   # not stopped


@pytest.mark.parametrize("page", [
    dict(PAGE, title="Attack detected", text="Attack detected"),
    dict(PAGE, final_url="https://en.geneanet.org/connexion/?from=view_limit_redirect"),
    dict(PAGE, status=429),
])
def test_refusal_records_a_stop_and_exits_3(ws, page):
    from engine.adapters.common import brake

    assert _read(ws, runner=FakeRunner(page)).code == 3
    with pytest.raises(brake.Stopped):
        brake.wait_turn("geneanet.org")


def test_proxy_is_passed_and_shown(ws, monkeypatch):
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    runner = FakeRunner()
    res = _read(ws, runner=runner)
    assert res.code == 0 and res.output["via_proxy"] is True and res.output["brake_route"] == "direct"
    assert runner.calls[0]["proxy"] == "http://127.0.0.1:8888"
    assert "8888" not in json.dumps(res.output)


def test_proxy_from_env_file(ws):
    (ws / ".env").write_text("GENEALOGY_PAGE_PROXY=socks5://127.0.0.1:1080\n", encoding="utf-8")
    runner = FakeRunner()
    assert _read(ws, runner=runner).output["via_proxy"] is True
    assert runner.calls[0]["proxy"] == "socks5://127.0.0.1:1080"


def test_shared_brake_holds_through_the_proxy(ws, monkeypatch):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("geneanet.org", "HTTP 403")
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    assert _read(ws).code == 3


def test_separate_brake_route_when_the_owner_chose_it(ws, monkeypatch):
    from engine.adapters.common import brake

    (ws / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"], "page_proxy_brake": "separate"}),
                                     encoding="utf-8")
    with pytest.raises(brake.Stopped):
        brake.stop_site("geneanet.org", "HTTP 403")
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    res = _read(ws)
    assert res.code == 0 and res.output["brake_route"] == "proxy"
    # a refusal through the proxy stops the proxy route only
    brake._unblock("geneanet.org")
    assert _read(ws, runner=FakeRunner(dict(PAGE, status=429))).code == 3
    brake.wait_turn("geneanet.org")
    with pytest.raises(brake.Stopped):
        brake.wait_turn("geneanet.org@proxy")


def test_separate_setting_without_a_proxy_uses_the_direct_route(ws):
    (ws / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"], "page_proxy_brake": "separate"}),
                                     encoding="utf-8")
    assert _read(ws).output["brake_route"] == "direct"


def test_unknown_page_proxy_brake_value_exits_2(ws, monkeypatch):
    (ws / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"], "page_proxy_brake": "yes"}),
                                     encoding="utf-8")
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    res = _read(ws)
    assert res.code == 2 and "page_proxy_brake" in res.message


def test_check_env_accepts_a_plain_proxy(tmp_path):
    from engine.adapters.common import credentials

    env = tmp_path / ".env"
    env.write_text("GENEALOGY_PAGE_PROXY=http://user:pw@127.0.0.1:8888\n", encoding="utf-8")
    assert credentials.check_env(env) == []


def test_runner_protocol_turns_and_stdin(ws, monkeypatch, tmp_path):
    from engine.adapters.common import page_reader

    class FakeProc:
        def __init__(self, cmd, **kw):
            self.cmd, self.written = cmd, []
            self.stdin = self
            self.stdout = iter([json.dumps({"turn": "https://gw.geneanet.org/robots.txt"}) + "\n", "noise\n",
                                json.dumps({"turn": URL}) + "\n", json.dumps({"result": PAGE}) + "\n"])

        def write(self, text):
            self.written.append(text)

        def flush(self):
            pass

        def close(self):
            pass

        def poll(self):
            return 0

        def kill(self):
            pass

    procs, turns = [], []

    def popen(cmd, **kw):
        procs.append(FakeProc(cmd, **kw))
        return procs[-1]

    py = tmp_path / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setenv("GENEALOGY_CAMOUFOX_HOME", str(tmp_path / "venv"))
    out = page_reader.subprocess_runner({"url": URL, "proxy": "http://u:secret@127.0.0.1:8888"},
                                        lambda u: turns.append(u) or True, popen=popen)
    assert out["title"] == PAGE["title"]
    assert turns == ["https://gw.geneanet.org/robots.txt", URL]
    proc = procs[0]
    assert "secret" not in " ".join(map(str, proc.cmd))
    assert json.loads(proc.written[0])["proxy"].endswith("@127.0.0.1:8888")
    assert [json.loads(w) for w in proc.written[1:]] == [{"go": True}, {"go": True}]


def test_a_stop_between_robots_and_page_prevents_the_page(ws):
    from engine.adapters.common import brake

    def stop():
        with pytest.raises(brake.Stopped):
            brake.stop_site("geneanet.org", "another thread was refused")
    runner = FakeRunner(between=stop)
    assert _read(ws, runner=runner).code == 3
    assert runner.turns == ["robots", "page"]   # the page turn was refused, so the runner never loads the page


def test_source_without_automated_browsers_exits_2(ws):
    runner = FakeRunner()
    res = _read(ws, "https://www.findagrave.com/memorial/1/someone", runner=runner)
    assert res.code == 2 and "automated" in res.message
    assert runner.calls == []


def test_redirect_to_another_site_is_discarded(ws):
    page = dict(PAGE, hops=[URL, "https://elsewhere.example/landing"], final_url="https://elsewhere.example/landing")
    res = _read(ws, runner=FakeRunner(page))
    assert res.code == 2 and "elsewhere.example" in res.message and not res.output


def test_redirect_to_another_host_of_the_source_is_discarded(ws):
    page = dict(PAGE, hops=[URL, "https://en.geneanet.org/x"], final_url="https://en.geneanet.org/x")
    res = _read(ws, runner=FakeRunner(page))
    assert res.code == 2 and "en.geneanet.org" in res.message and not res.output


def test_redirect_within_the_host_is_kept(ws):
    page = dict(PAGE, hops=["http://gw.geneanet.org/garric", URL])
    assert _read(ws, runner=FakeRunner(page)).code == 0


def test_a_refusal_after_a_redirect_returns_no_page_content(ws):
    page = dict(PAGE, title="Attack detected", text="Attack detected secret",
                hops=[URL, "https://elsewhere.example/x"], final_url="https://elsewhere.example/x")
    res = _read(ws, runner=FakeRunner(page), want_html=True)
    assert res.code == 3
    assert "text" not in res.output and "html" not in res.output and "title" not in res.output


class ShotRunner(FakeRunner):
    def __call__(self, config, turn):
        out = super().__call__(config, turn)
        if config.get("screenshot"):
            Path(config["screenshot"]).write_bytes(b"png")
        return out


def test_screenshot_kept_only_for_a_page_that_is_returned(ws, tmp_path):
    good, bad = tmp_path / "good.png", tmp_path / "bad.png"
    res = _read(ws, runner=ShotRunner(), screenshot=str(good))
    assert res.code == 0 and good.read_bytes() == b"png" and res.output["screenshot"] == str(good)
    page = dict(PAGE, hops=[URL, "https://elsewhere.example/x"], final_url="https://elsewhere.example/x")
    assert _read(ws, runner=ShotRunner(page), screenshot=str(bad)).code == 2
    assert not bad.exists() and list(tmp_path.glob("*.partial.png")) == []


def test_redirect_to_a_robots_disallowed_path_is_discarded(ws):
    res = _read(ws, runner=FakeRunner(dict(PAGE, hops_robots_ok=False)))
    assert res.code == 2 and "robots.txt" in res.message and not res.output


GENEANET_ROBOTS = """User-Agent: *

Disallow: /pdf/
Disallow: /*m=
Disallow: /*m=NG
Allow: /*m=N
Allow: /*m=P
Disallow: /*type=graph

User-agent: bingbot
Crawl-delay: 5
"""


@pytest.mark.parametrize("path,allowed", [
    ("/garric?lang=en&n=hugo&oc=0&p=victor", True),
    ("/garric?lang=en&m=N&v=HUGO", True),
    ("/garric?lang=en&m=A&p=victor&n=hugo", False),
    ("/garric?lang=en&m=NG&n=hugo", False),
    ("/pdf/garric", False),
    ("/garric?type=graph", False),
])
def test_robots_wildcards_and_longest_match(path, allowed):
    from engine.adapters.common import page_reader_runner as r

    groups = r.parse_robots(GENEANET_ROBOTS)
    assert all(r.robots_allows(groups, a, "https://gw.geneanet.org" + path) for a in ("*", "rodokmen")) is allowed


def test_robots_agent_groups_end_anchor_and_ties():
    from engine.adapters.common import page_reader_runner as r

    body = """User-agent: *
Allow: /
Disallow: /private
Disallow: /*.pdf$

User-agent: Claude-User
User-agent: rodokmen
Disallow: /

User-agent: other
Allow: /tie
Disallow: /tie
"""
    groups = r.parse_robots(body)
    assert r.robots_allows(groups, "*", "https://x.org/page")
    assert not r.robots_allows(groups, "*", "https://x.org/private/a")      # longer Disallow beats an earlier Allow: /
    assert not r.robots_allows(groups, "*", "https://x.org/a/b.pdf")
    assert r.robots_allows(groups, "*", "https://x.org/a/b.pdf?x=1")       # $ anchors the end
    assert not r.robots_allows(groups, "claude-user", "https://x.org/page")  # its own group, case-insensitive
    assert not r.robots_allows(groups, "rodokmen", "https://x.org/page")
    assert r.robots_allows(groups, "other", "https://x.org/tie")            # Allow wins a tie


def test_robots_precedence_uses_the_normalized_rule_length():
    from engine.adapters.common import page_reader_runner as r

    groups = r.parse_robots("User-agent: *\nDisallow: /ab\nAllow: /%61\n")
    assert not r.robots_allows(groups, "*", "https://x.org/ab")   # /ab (2) is longer than /a (1), so Disallow wins
    assert r.robots_allows(groups, "*", "https://x.org/ac")


def test_robots_compares_normalized_paths():
    from engine.adapters.common import page_reader_runner as r

    groups = r.parse_robots("User-agent: *\nDisallow: /archive\nDisallow: /caf%C3%A9\nDisallow: /a%2Fb\nDisallow: /%7Euser\n")
    assert not r.robots_allows(groups, "*", "https://x.org/%61rchive/1")    # %61 is "a"
    assert not r.robots_allows(groups, "*", "https://x.org/café")           # non-ASCII matches its UTF-8 escape
    assert not r.robots_allows(groups, "*", "https://x.org/caf%c3%a9")      # escapes compare case-insensitively
    assert not r.robots_allows(groups, "*", "https://x.org/~user")
    assert r.robots_allows(groups, "*", "https://x.org/a/b")                # an encoded / stays distinct
    assert not r.robots_allows(groups, "*", "https://x.org/a%2fb")


def test_runner_missing_says_run_setup(ws, monkeypatch, tmp_path):
    from engine.adapters.common import page_reader

    monkeypatch.setenv("GENEALOGY_CAMOUFOX_HOME", str(tmp_path / "nothing"))
    out = page_reader.subprocess_runner({"url": URL}, lambda u: True, popen=lambda *a, **k: pytest.fail("must not run"))
    assert "engine page setup" in out["error"]


def test_cli_page_read_not_enabled_exits_2(tmp_path):
    import subprocess

    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), "page", "read", URL],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 2 and "not enabled" in done.stderr


def test_runner_error_does_not_publish_its_screenshot(ws, tmp_path):
    shot = tmp_path / "err.png"

    def runner(config, turn):
        turn("robots")
        Path(config["screenshot"]).write_bytes(b"png")
        return {"error": "browser crashed while closing"}
    assert _read(ws, runner=runner, screenshot=str(shot)).code == 1
    assert not shot.exists() and list(tmp_path.glob("*.partial.png")) == []


def test_partial_screenshots_are_private_to_each_read(ws, tmp_path):
    shot = tmp_path / "s.png"
    neighbour = tmp_path / "s.png.partial.png"
    neighbour.write_bytes(b"keep")
    seen = []

    class Recording(ShotRunner):
        def __call__(self, config, turn):
            seen.append(config["screenshot"])
            return super().__call__(config, turn)
    page = dict(PAGE, hops=[URL, "https://elsewhere.example/x"], final_url="https://elsewhere.example/x")
    assert _read(ws, runner=Recording(page), screenshot=str(shot)).code == 2
    assert _read(ws, runner=Recording(), screenshot=str(shot)).code == 0
    assert neighbour.read_bytes() == b"keep"            # a file this read did not create is never touched
    assert len(set(seen)) == 2 and str(neighbour) not in seen


# --- routes (direct / vpn), chosen per read ---------------------------------------------------------------------

def _project_json(ws, **extra):
    (ws / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"], **extra}), encoding="utf-8")


def test_route_vpn_by_default_when_a_proxy_is_set_and_no_page_routes(ws, monkeypatch):
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    runner = FakeRunner()
    out = _read(ws, runner=runner).output
    assert out["route"] == "vpn" and out["via_proxy"] is True and runner.calls[0]["proxy"] == "http://127.0.0.1:8888"


def test_route_flag_overrides_the_default(ws, monkeypatch):
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    runner = FakeRunner()
    out = _read(ws, runner=runner, route="direct").output
    assert out["route"] == "direct" and out["via_proxy"] is False and runner.calls[0]["proxy"] is None


def test_page_routes_default_and_longest_site_match(ws, monkeypatch):
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    _project_json(ws, page_routes={"default": "vpn", "sites": {"geneanet.org": "direct", "gw.geneanet.org": "vpn",
                                                                "example.org": "direct"}})
    assert _read(ws).output["route"] == "vpn"                                     # gw.geneanet.org beats geneanet.org
    for url, route in (("https://en.geneanet.org/x", "direct"), ("https://other.example/x", "vpn")):   # vpn: default
        assert _read(ws, url, runner=FakeRunner(dict(PAGE, final_url=url))).output["route"] == route


def test_route_vpn_without_a_proxy_exits_2(ws):
    runner = FakeRunner()
    res = _read(ws, runner=runner, route="vpn")
    assert res.code == 2 and "GENEALOGY_PAGE_PROXY" in res.message and runner.calls == []


@pytest.mark.parametrize("routes", [{"default": "tor"}, {"sites": {"x.org": "fast"}}, ["direct"]])
def test_bad_page_routes_exit_2(ws, routes):
    _project_json(ws, page_routes=routes)
    res = _read(ws)
    assert res.code == 2 and "page_routes" in res.message


def test_a_shared_stop_holds_on_both_routes(ws, monkeypatch):
    from engine.adapters.common import brake

    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
    with pytest.raises(brake.Stopped):
        brake.stop_site("geneanet.org", "HTTP 403")
    assert _read(ws, route="vpn").code == 3
    assert _read(ws, route="direct").code == 3


# --- challenge solver hand-off ------------------------------------------------------------------------------------

CHALLENGED = dict(PAGE, title="Un instant…", status=403, text="Vérification de sécurité en cours",
                  html="<html><title>Un instant…</title><body>challenges.cloudflare.com</body></html>")
SOLVED_HTML = ("<html><head><title>Victor HUGO : Family tree</title><style>.x{}</style><script>var a=1;</script></head>"
               "<body><h1>Victor HUGO</h1><p>Parents</p><ul><li>Léopold HUGO</li><li>Sophie TRÉBUCHET</li></ul></body></html>")


class FakeSolver:
    def __init__(self, status=200, url=URL, html=SOLVED_HTML, ok=True):
        self.reply = {"status": "ok" if ok else "error", "message": "" if ok else "Timeout",
                      "solution": {"url": url, "status": status, "response": html}}
        self.calls = []

    def __call__(self, base_url, payload):
        self.calls.append((base_url, payload))
        return self.reply


def _solver_env(monkeypatch, proxy=True):
    monkeypatch.setenv("GENEALOGY_PAGE_SOLVER", "http://127.0.0.1:8191")
    if proxy:
        monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")
        monkeypatch.setenv("GENEALOGY_PAGE_PROXY_SOLVER", "http://genealogy-vpn:8888")


def test_a_lingering_check_is_handed_to_the_solver_on_the_same_route(ws, monkeypatch):
    _solver_env(monkeypatch)
    solver = FakeSolver()
    res = _read(ws, runner=FakeRunner(CHALLENGED), route="vpn", solver_fetch=solver)
    assert res.code == 0 and res.output["solver"] is True and res.output["route"] == "vpn"
    assert "TRÉBUCHET" in res.output["text"] and "var a" not in res.output["text"]
    assert res.output["title"] == "Victor HUGO : Family tree" and res.output["challenge"] is False
    (base, payload), = solver.calls
    assert base == "http://127.0.0.1:8191"
    assert payload["cmd"] == "request.get" and payload["url"] == URL
    assert payload["proxy"] == {"url": "http://genealogy-vpn:8888"}


def test_direct_route_hands_off_without_a_proxy(ws, monkeypatch):
    _solver_env(monkeypatch)
    solver = FakeSolver()
    assert _read(ws, runner=FakeRunner(CHALLENGED), route="direct", solver_fetch=solver).code == 0
    assert "proxy" not in solver.calls[0][1]


def test_solver_proxy_falls_back_to_the_page_proxy(ws, monkeypatch):
    _solver_env(monkeypatch)
    monkeypatch.delenv("GENEALOGY_PAGE_PROXY_SOLVER")
    solver = FakeSolver()
    _read(ws, runner=FakeRunner(CHALLENGED), route="vpn", solver_fetch=solver)
    assert solver.calls[0][1]["proxy"] == {"url": "http://127.0.0.1:8888"}


def test_the_solver_takes_its_own_brake_turn(ws, monkeypatch):
    from engine.adapters.common import brake

    _solver_env(monkeypatch)
    taken = []
    real = brake.wait_turn
    monkeypatch.setattr(brake, "wait_turn", lambda key, image=None: taken.append(key) or real(key))
    _read(ws, runner=FakeRunner(CHALLENGED), route="direct", solver_fetch=FakeSolver())
    assert taken == ["geneanet.org"] * 3   # robots.txt, the page, the solver's request


def test_a_stop_before_the_solver_prevents_it(ws, monkeypatch):
    from engine.adapters.common import brake

    _solver_env(monkeypatch)

    def stop():
        with pytest.raises(brake.Stopped):
            brake.stop_site("geneanet.org", "another thread was refused")
    solver = FakeSolver()
    assert _read(ws, runner=FakeRunner(CHALLENGED, after=stop), route="direct", solver_fetch=solver).code == 3
    assert solver.calls == []


def test_a_refusal_from_the_solver_records_a_stop(ws, monkeypatch):
    from engine.adapters.common import brake

    _solver_env(monkeypatch)
    res = _read(ws, runner=FakeRunner(CHALLENGED), route="direct", solver_fetch=FakeSolver(status=429))
    assert res.code == 3 and "text" not in res.output
    with pytest.raises(brake.Stopped):
        brake.wait_turn("geneanet.org")


def test_a_solver_redirect_to_another_host_is_discarded(ws, monkeypatch):
    _solver_env(monkeypatch)
    res = _read(ws, runner=FakeRunner(CHALLENGED), route="direct",
                solver_fetch=FakeSolver(url="https://elsewhere.example/x"))
    assert res.code == 2 and not res.output


def test_a_solver_page_on_a_disallowed_path_is_discarded(ws, monkeypatch):
    _solver_env(monkeypatch)
    page = dict(CHALLENGED, robots_body="User-agent: *\nDisallow: /*m=A\n")
    res = _read(ws, runner=FakeRunner(page), route="direct",
                solver_fetch=FakeSolver(url="https://gw.geneanet.org/garric?m=A&p=victor"))
    assert res.code == 2 and "robots.txt" in res.message


def test_a_check_that_survives_the_solver_exits_1(ws, monkeypatch):
    _solver_env(monkeypatch)
    res = _read(ws, runner=FakeRunner(CHALLENGED), route="direct",
                solver_fetch=FakeSolver(status=403, html=CHALLENGED["html"]))
    assert res.code == 1 and res.output["challenge"] is True and res.output["solver"] is True


def test_solver_error_keeps_the_bot_check_result(ws, monkeypatch):
    _solver_env(monkeypatch)
    res = _read(ws, runner=FakeRunner(CHALLENGED), route="direct", solver_fetch=FakeSolver(ok=False))
    assert res.code == 1 and "solver" in res.message and res.output["challenge"] is True


def test_without_a_solver_or_with_no_solver_exit_1(ws, monkeypatch):
    solver = FakeSolver()
    assert _read(ws, runner=FakeRunner(CHALLENGED), solver_fetch=solver).code == 1   # GENEALOGY_PAGE_SOLVER not set
    _solver_env(monkeypatch, proxy=False)
    assert _read(ws, runner=FakeRunner(CHALLENGED), solver_fetch=solver, solver=False).code == 1
    assert solver.calls == []


def test_a_clean_page_never_calls_the_solver(ws, monkeypatch):
    _solver_env(monkeypatch)
    solver = FakeSolver()
    assert _read(ws, solver_fetch=solver, route="direct").code == 0 and solver.calls == []


def test_html_to_text_drops_scripts_and_keeps_blocks():
    from engine.adapters.common import page_reader

    text = page_reader.html_to_text(SOLVED_HTML)
    assert "var a" not in text and ".x{}" not in text
    assert "Léopold HUGO\nSophie TRÉBUCHET" in text


def test_check_env_accepts_plain_solver_settings(tmp_path):
    from engine.adapters.common import credentials

    env = tmp_path / ".env"
    env.write_text("GENEALOGY_PAGE_SOLVER=http://127.0.0.1:8191\nGENEALOGY_PAGE_PROXY_SOLVER=http://vpn:8888\n",
                   encoding="utf-8")
    assert credentials.check_env(env) == []


def test_an_unreadable_vpn_reference_does_not_block_a_direct_read(ws, monkeypatch):
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "op://Vault/missing/url")
    monkeypatch.setenv("GENEALOGY_PAGE_SOLVER", "op://Vault/missing/solver")
    monkeypatch.setenv("PATH", "")   # no op CLI: resolving either reference would fail
    assert _read(ws, route="direct").code == 0
    res = _read(ws, route="vpn")
    assert res.code == 2 and "GENEALOGY_PAGE_PROXY" in res.message


def test_a_solver_page_is_judged_with_the_whole_robots_file(ws, monkeypatch):
    _solver_env(monkeypatch)
    body = "User-agent: *\n" + "".join(f"Allow: /keep{i}\n" for i in range(20000)) + "Disallow: /*m=A\n"
    assert len(body) > 200000
    page = dict(CHALLENGED, robots_body=body)
    res = _read(ws, runner=FakeRunner(page), route="direct",
                solver_fetch=FakeSolver(url="https://gw.geneanet.org/garric?m=A&p=victor"))
    assert res.code == 2 and "robots.txt" in res.message


# --- user-confirmed VPN override for one site -----------------------------------------------------------------------

def _override_ws(ws, monkeypatch, allow=True):
    _project_json(ws, page_routes={"default": "direct"}, **({"vpn_override": "ask"} if allow else {}))
    monkeypatch.setenv("GENEALOGY_PAGE_PROXY", "http://127.0.0.1:8888")


def _stop_geneanet():
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("geneanet.org", "view limit")


def test_brake_override_record_set_read_list_clear(ws):
    from engine.adapters.common import brake

    now = brake.time.time()
    brake.set_override("gw.geneanet.org", "vpn", now + 3600, "user confirmed: yes")
    ov = brake.override_for("en.geneanet.org")
    assert ov["route"] == "vpn" and ov["reason"] == "user confirmed: yes" and ov["until"] == pytest.approx(now + 3600)
    assert [site for site, _ in brake.list_overrides()] == ["geneanet.org"]
    assert brake.clear_override("geneanet.org") is True
    assert brake.override_for("geneanet.org") is None and brake.clear_override("geneanet.org") is False


def test_an_expired_override_is_ignored(ws):
    from engine.adapters.common import brake

    brake.set_override("geneanet.org", "vpn", brake.time.time() - 1, "old")
    assert brake.override_for("geneanet.org") is None and brake.list_overrides() == []


def test_override_opens_the_vpn_route_for_a_stopped_site_only(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    _stop_geneanet()
    assert _read(ws, route="vpn").code == 3                       # no override yet: the shared stop holds
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed: go")
    res = _read(ws, route="vpn")
    assert res.code == 0 and res.output["brake_route"] == "proxy"
    assert res.output["override"]["reason"] == "user confirmed: go"
    assert _read(ws, route="direct").code == 3                    # the direct route stays stopped
    assert _read(ws, "https://example.org/x", route="vpn",
                 runner=FakeRunner(dict(PAGE, final_url="https://example.org/x"))).output.get("override") is None


def test_a_refusal_during_the_override_stops_the_vpn_route(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed")
    assert _read(ws, route="vpn", runner=FakeRunner(dict(PAGE, status=429))).code == 3
    assert brake.stopped_until("geneanet.org@proxy")
    assert _read(ws, route="vpn").code == 3                       # the override does not lift a VPN stop


def test_after_the_override_ends_the_shared_stop_holds_again(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    _stop_geneanet()
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed")
    assert _read(ws, route="vpn").code == 0
    brake.clear_override("geneanet.org")
    assert _read(ws, route="vpn").code == 3


def test_brake_status_shows_a_live_override(ws, capsys):
    from engine.adapters.common import brake

    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed: two hours")
    brake._status()
    out = capsys.readouterr().out
    assert "geneanet.org" in out and "VPN override" in out and "user confirmed: two hours" in out


def test_override_command_needs_the_owner_setting_and_a_proxy(ws, monkeypatch):
    from engine.adapters.common import page_reader

    _override_ws(ws, monkeypatch, allow=False)
    code, msg, _ = page_reader.override(str(ws), "geneanet.org", hours=2, reason="user confirmed")
    assert code == 2 and "vpn_override" in msg
    _override_ws(ws, monkeypatch)
    monkeypatch.delenv("GENEALOGY_PAGE_PROXY")
    code, msg, _ = page_reader.override(str(ws), "geneanet.org", hours=2, reason="user confirmed")
    assert code == 2 and "GENEALOGY_PAGE_PROXY" in msg


@pytest.mark.parametrize("site", ["https://www.familysearch.org/ark:/x", "findagrave.com", "localhost"])
def test_override_refuses_sources_the_reader_refuses(ws, monkeypatch, site):
    from engine.adapters.common import page_reader

    _override_ws(ws, monkeypatch)
    code, _, _ = page_reader.override(str(ws), site, hours=2, reason="user confirmed")
    assert code == 2


@pytest.mark.parametrize("hours,reason", [(0, "x"), (25, "x"), (2, ""), (2, "   ")])
def test_override_checks_hours_and_reason(ws, monkeypatch, hours, reason):
    from engine.adapters.common import page_reader

    _override_ws(ws, monkeypatch)
    assert page_reader.override(str(ws), "geneanet.org", hours=hours, reason=reason)[0] == 2


def test_override_set_replace_list_clear(ws, monkeypatch):
    from engine.adapters.common import brake, page_reader

    _override_ws(ws, monkeypatch)
    code, _, out = page_reader.override(str(ws), "https://gw.geneanet.org/garric", hours=2, reason="user confirmed: 2h")
    assert code == 0 and out["site"] == "geneanet.org" and out["reason"] == "user confirmed: 2h"
    first_until = out["until"]
    code, _, out = page_reader.override(str(ws), "geneanet.org", hours=5, reason="user confirmed: 5h")
    assert code == 0 and out["until"] > first_until
    code, _, out = page_reader.override(str(ws), None, list_only=True)
    assert code == 0 and [o["site"] for o in out["overrides"]] == ["geneanet.org"]
    assert out["overrides"][0]["reason"] == "user confirmed: 5h"
    code, _, out = page_reader.override(str(ws), "geneanet.org", clear=True)
    assert code == 0 and out["cleared"] is True and brake.override_for("geneanet.org") is None


def test_cli_page_override_without_the_setting_exits_2(tmp_path):
    import subprocess

    (tmp_path / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"]}), encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), "page", "override",
                           "geneanet.org", "--reason", "user confirmed"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 2 and "vpn_override" in done.stderr


def test_an_override_applies_only_where_the_workspace_allows_it(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch, allow=False)            # this workspace never allowed overrides
    _stop_geneanet()
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "set from another workspace")
    res = _read(ws, route="vpn")
    assert res.code == 3 and "override" not in res.output


def test_an_override_that_ends_between_turns_stops_the_read(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    _stop_geneanet()
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed")
    runner = FakeRunner(between=lambda: brake.clear_override("geneanet.org"))
    assert _read(ws, route="vpn", runner=runner).code == 3
    assert runner.turns == ["robots", "page"]             # the page turn was refused


def test_an_override_that_ends_before_the_solver_stops_the_hand_off(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    monkeypatch.setenv("GENEALOGY_PAGE_SOLVER", "http://127.0.0.1:8191")
    _stop_geneanet()
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed")
    solver = FakeSolver()
    runner = FakeRunner(CHALLENGED, after=lambda: brake.clear_override("geneanet.org"))
    assert _read(ws, route="vpn", runner=runner, solver_fetch=solver).code == 3
    assert solver.calls == []


def test_an_override_that_ends_during_the_brake_wait_stops_the_read(ws, monkeypatch):
    from engine.adapters.common import brake

    _override_ws(ws, monkeypatch)
    _stop_geneanet()
    brake.set_override("geneanet.org", "vpn", brake.time.time() + 3600, "user confirmed")
    real, calls = brake.wait_turn, []

    def waiting(key, image=None):   # another process clears the override while this read sleeps for its slot
        calls.append(key)
        real(key)
        if len(calls) == 2:
            brake.clear_override("geneanet.org")
    monkeypatch.setattr(brake, "wait_turn", waiting)
    runner = FakeRunner()
    assert _read(ws, route="vpn", runner=runner).code == 3
    assert len(calls) == 2 and runner.turns == ["robots", "page"]


def test_a_stop_recorded_on_another_host_of_the_source_stops_the_reader(ws):
    from engine.adapters.common import brake

    with pytest.raises(brake.Stopped):
        brake.stop_site("www.archives.ain.fr", "simulated block")
    url = "https://archives.ain.fr/x"
    runner = FakeRunner(dict(PAGE, final_url=url))
    assert _read(ws, url, runner=runner).code == 3 and runner.calls == []


# --- interactive anti-scraping gates (Arkothèque portals, Dec 2026) ---------------------------------------------------

GATE_TEXT = "indexarchivesitemap\n\nAnti-scraping protection. Move the mouse, touch the screen, press a key or click to continue.\n\nContinue"


def test_an_anti_scraping_gate_is_a_bot_check_not_a_page(ws):
    from engine.adapters.common import brake

    page = dict(PAGE, title="Checking your browser", text=GATE_TEXT, html=f"<title>Checking your browser</title>{GATE_TEXT}")
    res = _read(ws, runner=FakeRunner(page))
    assert res.code == 1 and res.output["challenge"] is True
    brake.wait_turn("geneanet.org")   # no stop recorded


class _GatePage:
    """A browser page stuck on the gate, for the runner's robots.txt check."""

    class _Resp:
        status = 200

        def text(self):
            return GATE_TEXT

    def goto(self, url, **kw):
        return self._Resp()

    def title(self):
        return "Checking your browser"

    def inner_text(self, selector):
        return GATE_TEXT

    def content(self):
        return f"<title>Checking your browser</title>{GATE_TEXT}"

    def wait_for_timeout(self, ms):
        pass


def test_a_gated_robots_txt_is_unreachable_not_allow_all(monkeypatch):
    from engine.adapters.common import page_reader_runner as r

    monkeypatch.setattr(r, "_turn", lambda url: True)
    verdict = r._robots(_GatePage(), "https://archivesenligne1.example.fr/x", 0)[0]
    assert verdict == "unreachable"


def test_one_bot_check_pattern_for_reader_and_runner():
    from engine.adapters.common import page_reader, page_reader_runner

    assert page_reader.CHALLENGE is page_reader_runner.CHALLENGE
    for text in ("Just a moment...", "cf-browser-verification", "Checking your browser",
                 "Anti-scraping protection. Move the mouse"):
        assert page_reader.CHALLENGE.search(text), text


# --- owner-allowed click on "click to continue" gates ---------------------------------------------------------------

AD38 = "https://archivesenligne1.archives-isere.fr/arkotheque/visionneuse/visionneuse.php?arko=x"
AD04 = "https://www.archives04.fr/arkotheque/visionneuse/visionneuse.php?arko=y"


def _gate_ws(ws, allow=True):
    _project_json(ws, **({"gate_click": "ask"} if allow else {}))


def _gate(ws, url, **kw):
    from engine.adapters.common import page_reader

    return page_reader.gate(str(ws), url, **kw)


def test_gate_needs_a_dialog_allowance_in_an_ask_workspace(ws):
    _gate_ws(ws)
    code, msg, out = _gate(ws, AD38)
    assert code == 2 and out["click"] is False and "--allow" in msg
    code, _, out = _gate(ws, AD38, allow=True, hours=2, reason="user answered: let the agent click it for 2 hours")
    assert code == 0 and out["source"] == "ad38"
    code, _, out = _gate(ws, AD38)
    assert code == 0 and out["click"] is True and out["source"] == "ad38" and out["until"] > 0
    assert out["reason"] == "user answered: let the agent click it for 2 hours"


def test_gate_without_the_owner_setting_refuses_even_a_shared_allowance(ws):
    _gate_ws(ws)
    assert _gate(ws, AD38, allow=True, hours=2, reason="user answered: yes")[0] == 0   # another workspace allowed it
    _gate_ws(ws, allow=False)
    code, msg, out = _gate(ws, AD38)
    assert code == 2 and out["click"] is False and "gate_click" in msg
    assert _gate(ws, AD38, allow=True, hours=2, reason="user answered: yes")[0] == 2


def test_a_gate_allowance_covers_one_source_only(ws):
    _gate_ws(ws)
    _gate(ws, AD38, allow=True, hours=2, reason="user answered: yes for AD38")
    code, _, out = _gate(ws, AD04)
    assert code == 2 and out["click"] is False and out["source"] == "ad04"


@pytest.mark.parametrize("url,hours,reason", [(AD38, 0, "x"), (AD38, 25, "x"), (AD38, 2, ""), (AD38, 2, "  "),
                                              ("https://example.org/x", 2, "x"), ("localhost", 2, "x")])
def test_gate_allow_checks_hours_reason_and_source(ws, url, hours, reason):
    _gate_ws(ws)
    assert _gate(ws, url, allow=True, hours=hours, reason=reason)[0] == 2


def test_gate_check_of_an_unknown_host_exits_2(ws):
    _gate_ws(ws)
    code, _, out = _gate(ws, "https://example.org/x")
    assert code == 2 and out["click"] is False


def test_gate_clear_and_list(ws):
    from engine.adapters.common import brake

    _gate_ws(ws)
    _gate(ws, AD38, allow=True, hours=2, reason="user answered: 2h")
    _gate(ws, AD04, allow=True, hours=3, reason="user answered: 3h")
    code, _, out = _gate(ws, None, list_only=True)
    assert code == 0 and sorted(a["source"] for a in out["allowances"]) == ["ad04", "ad38"]
    code, _, out = _gate(ws, AD38, clear=True)
    assert code == 0 and out["cleared"] is True
    assert _gate(ws, AD38)[0] == 2 and _gate(ws, AD04)[0] == 0
    assert [a["source"] for a in _gate(ws, None, list_only=True)[2]["allowances"]] == ["ad04"]
    brake.set_gate_allow(AD04, "ad04", os.path.realpath(ws), brake.time.time() - 1, "expired")
    assert _gate(ws, None, list_only=True)[2]["allowances"] == [] and _gate(ws, AD04)[0] == 2
    _gate(ws, AD38, allow=True, hours=2, reason="user answered: again")
    _gate_ws(ws, allow=False)                                         # the owner removed the key: clearing still works
    assert _gate(ws, AD38, clear=True)[2]["cleared"] is True


def test_allow_again_replaces_the_allowance(ws):
    _gate_ws(ws)
    first = _gate(ws, AD38, allow=True, hours=2, reason="user answered: 2h")[2]["until"]
    _gate(ws, AD38, allow=True, hours=5, reason="user answered: 5h")
    out = _gate(ws, None, list_only=True)[2]["allowances"]
    assert len(out) == 1 and out[0]["until"] > first and out[0]["reason"] == "user answered: 5h"


def test_a_stopped_portal_blocks_the_gate_without_taking_a_turn(ws, monkeypatch):
    from engine.adapters.common import brake

    _gate_ws(ws)
    _gate(ws, AD38, allow=True, hours=2, reason="user answered: yes")
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives04.fr", "Attack detected")          # one Arkotheque group: AD38 stops too
    monkeypatch.setattr(brake, "wait_turn", lambda *a, **k: pytest.fail("the check took a brake turn"))
    code, _, out = _gate(ws, AD38)
    assert code == 3 and out["click"] is False and out["stopped_until"]
    assert _gate(ws, AD38, allow=True, hours=2, reason="user answered: again")[0] == 3


def test_brake_status_shows_a_live_gate_allowance(ws, capsys):
    from engine.adapters.common import brake

    brake.set_gate_allow(AD38, "ad38", "/some/workspace", brake.time.time() + 3600, "user answered: click for an hour")
    brake._status()
    out = capsys.readouterr().out
    assert "ad38" in out and "gate click" in out and "user answered: click for an hour" in out


def test_cli_page_gate_without_the_setting_exits_2(tmp_path):
    import subprocess

    (tmp_path / "project.json").write_text(json.dumps({}), encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), "page", "gate", AD38],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 2 and json.loads(done.stdout)["click"] is False and "gate_click" in done.stderr


def test_an_allowance_holds_only_in_the_workspace_that_recorded_it(ws, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    _gate_ws(ws)
    _gate_ws(other)
    assert _gate(ws, AD38, allow=True, hours=2, reason="user answered: yes in ws")[0] == 0
    code, _, out = _gate(other, AD38)
    assert code == 2 and out["click"] is False
    assert _gate(other, None, list_only=True)[2]["allowances"] == []
    assert _gate(other, AD38, clear=True)[2]["cleared"] is False and _gate(ws, AD38)[0] == 0


@pytest.mark.parametrize("entry", [
    {"until": None, "set": 0, "reason": "x"},
    {"until": "tomorrow", "set": 0, "reason": "x"},
    {"until": math.inf, "set": 0, "reason": "x"},
    {"until": 10 ** 400, "set": "NOW", "reason": "x"},
    {"until": "NOW+315363600", "set": "NOW+315360000", "reason": "x"},   # dated ten years ahead
    {"until": "NOW+90000", "set": "NOW", "reason": "x"},     # longer than 24 h
    {"until": "NOW+3600", "set": "NOW", "reason": "  "},
    {"until": "NOW+3600", "set": "NOW"},
    "not a dict",
])
def test_malformed_allowances_count_as_none_and_crash_nothing(ws, capsys, entry):
    from engine.adapters.common import brake

    _gate_ws(ws)
    now = brake.time.time()
    if isinstance(entry, dict):
        entry = {k: (now + float(v[4:]) if isinstance(v, str) and v.startswith("NOW+") else now if v == "NOW" else v)
                 for k, v in entry.items()}
    ws_key = os.path.realpath(ws)
    _gate(ws, AD04, allow=True, hours=2, reason="user answered: AD04 yes")
    path = brake._state_path(brake._override_site(AD38))
    st = json.loads(open(path, encoding="utf-8").read())
    st["gate_allow"]["ad38"] = {ws_key: entry}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f)
    assert _gate(ws, AD38)[0] == 2
    assert _gate(ws, AD04)[0] == 0                             # one bad entry doesn't break another source
    assert [a["source"] for a in _gate(ws, None, list_only=True)[2]["allowances"]] == ["ad04"]
    assert _gate(ws, AD38, clear=True)[2]["cleared"] is False
    brake._status()
    assert "ad04" in capsys.readouterr().out


# --- owner-allowed load of the Arkothèque portals' JavaScript check (Dec 2026) -----------------------------------------

def _load_check(ws, url, **kw):
    from engine.adapters.common import page_reader

    return page_reader.load_check(str(ws), url, **kw)


def test_load_check_needs_the_setting_and_a_recorded_yes(ws):
    _project_json(ws)
    code, msg, out = _load_check(ws, AD38, allow=True, hours=2, reason="user answered: yes")
    assert code == 2 and "load_check" in msg and out["load"] is False
    _project_json(ws, load_check="ask")
    code, msg, out = _load_check(ws, AD38)
    assert code == 2 and "engine page load-check <url> --allow" in msg and out["load"] is False
    for hours, reason in ((0, "yes"), (25, "yes"), (2, " ")):
        assert _load_check(ws, AD38, allow=True, hours=hours, reason=reason)[0] == 2
    assert _load_check(ws, AD38, allow=True, hours=2, reason="user answered: yes, 2 h")[0] == 0
    code, _, out = _load_check(ws, AD38)
    assert code == 0 and out["load"] is True and out["reason"] == "user answered: yes, 2 h"
    assert _load_check(ws, AD04)[0] == 2                       # one portal only


def test_click_and_load_allowances_do_not_cover_each_other(ws):
    _project_json(ws, gate_click="ask", load_check="ask")
    assert _gate(ws, AD38, allow=True, hours=2, reason="user answered: click")[0] == 0
    assert _load_check(ws, AD38)[0] == 2
    assert _load_check(ws, AD04, allow=True, hours=2, reason="user answered: load")[0] == 0
    assert _gate(ws, AD04)[0] == 2
    assert [a["source"] for a in _load_check(ws, None, list_only=True)[2]["allowances"]] == ["ad04"]
    assert [a["source"] for a in _gate(ws, None, list_only=True)[2]["allowances"]] == ["ad38"]
    assert _load_check(ws, AD38, clear=True)[2]["cleared"] is False and _gate(ws, AD38)[0] == 0
    assert _load_check(ws, AD04, clear=True)[2]["cleared"] is True and _load_check(ws, AD04)[0] == 2


@pytest.mark.parametrize("url", ["https://archives.rhone.fr/x", "https://archives.savoie.fr/x", "https://www.archives.ain.fr/x",
                                 "https://www.familysearch.org/x", "https://example.org/x"])
def test_load_check_is_for_the_arkotheque_portals_only(ws, url):
    _project_json(ws, load_check="ask")
    assert _load_check(ws, url, allow=True, hours=2, reason="user answered: yes")[0] == 2
    assert _load_check(ws, None, list_only=True)[2]["allowances"] == []


def test_load_check_on_a_stopped_portal_exits_3_and_status_shows_the_yes(ws, capsys):
    from engine.adapters.common import brake

    _project_json(ws, load_check="ask")
    _load_check(ws, AD38, allow=True, hours=2, reason="user answered: load it")
    brake._status()
    assert "JavaScript check may be loaded on ad38" in capsys.readouterr().out
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives04.fr", "Attack detected")
    assert _load_check(ws, AD38)[0] == 3


def test_cli_page_load_check(tmp_path, capsys):
    from engine.__main__ import main

    (tmp_path / "project.json").write_text(json.dumps({"load_check": "ask"}), encoding="utf-8")
    base = ["--root", str(tmp_path), "page", "load-check"]
    assert main([*base, AD38]) == 2
    assert main([*base, AD38, "--allow", "--hours", "2", "--reason", "user answered: yes"]) == 0
    capsys.readouterr()
    assert main([*base, AD38]) == 0 and json.loads(capsys.readouterr().out)["load"] is True


# --- user-confirmed robots.txt override for one site ------------------------------------------------------------------

class RobotsAwareRunner(FakeRunner):
    """Disallowed by robots.txt unless the engine tells the runner to skip it (a live override)."""

    def __init__(self, result=None):
        super().__init__(result)
        self.configs = []

    def __call__(self, config, turn):
        self.configs.append(config)
        if not config.get("ignore_robots"):
            self.result = {"robots": "disallowed"}
        return super().__call__(config, turn)


def _robots_ws(ws, allow=True):
    _project_json(ws, page_routes={"default": "direct"}, **({"robots_override": "ask"} if allow else {}))


def _robots(ws, site="gw.geneanet.org", **kw):
    from engine.adapters.common import page_reader

    return page_reader.robots_override(str(ws), site, **kw)


def test_robots_override_needs_the_owner_setting(ws):
    from engine.adapters.common import brake

    _robots_ws(ws, allow=False)
    code, msg, _ = _robots(ws, allow=True, hours=2, reason="user answered: read it")
    assert code == 2 and "robots_override" in msg
    import os
    brake.set_robots_override("geneanet.org", os.path.realpath(ws), brake.time.time() + 3600, "from elsewhere")
    res = _read(ws, runner=RobotsAwareRunner())
    assert res.code == 2 and "robots.txt" in res.message          # the key is gone: no override applies


def test_a_live_override_skips_robots_txt_but_keeps_the_brake(ws, monkeypatch):
    from engine.adapters.common import brake

    _robots_ws(ws)
    assert _read(ws, runner=RobotsAwareRunner()).code == 2         # no override yet
    assert _robots(ws, allow=True, hours=2, reason="user answered: read Geneanet anyway")[0] == 0
    turns = []
    real = brake.wait_turn
    monkeypatch.setattr(brake, "wait_turn", lambda k, image=None: (turns.append(k), real(k, image))[1])
    runner = RobotsAwareRunner()
    res = _read(ws, runner=runner)
    assert res.code == 0 and runner.configs[-1]["ignore_robots"] is True
    assert res.output["robots"] == "overridden" and res.output["robots_override"]["reason"].startswith("user answered")
    assert turns                                                      # brake turns still taken


def test_a_refusal_under_the_override_still_stops_the_site(ws):
    from engine.adapters.common import brake

    _robots_ws(ws)
    _robots(ws, allow=True, hours=2, reason="user answered: yes")
    res = _read(ws, runner=RobotsAwareRunner(dict(PAGE, status=429)))
    assert res.code == 3 and brake.stopped_until("geneanet.org")


@pytest.mark.parametrize("site,hours,reason", [
    ("https://www.familysearch.org/ark:/x", 2, "x"), ("findagrave.com", 2, "x"), ("localhost", 2, "x"),
    ("gw.geneanet.org", 0, "x"), ("gw.geneanet.org", 25, "x"), ("gw.geneanet.org", 2, ""), ("gw.geneanet.org", 2, "  "),
])
def test_robots_override_refusals(ws, site, hours, reason):
    _robots_ws(ws)
    assert _robots(ws, site=site, allow=True, hours=hours, reason=reason)[0] == 2


def test_robots_override_list_clear_expiry_and_workspace_scope(ws, tmp_path):
    import os
    from engine.adapters.common import brake

    _robots_ws(ws)
    other = tmp_path / "other"
    other.mkdir()
    _robots_ws(other)
    _robots(ws, allow=True, hours=2, reason="user answered: 2h")
    assert [o["site"] for o in _robots(ws, None, list_only=True)[2]["overrides"]] == ["geneanet.org"]
    assert _robots(other, None, list_only=True)[2]["overrides"] == []
    assert _read(other, runner=RobotsAwareRunner()).code == 2      # another workspace's yes doesn't count here
    assert _robots(ws, clear=True)[2]["cleared"] is True
    assert _read(ws, runner=RobotsAwareRunner()).code == 2
    brake.set_robots_override("geneanet.org", os.path.realpath(ws), brake.time.time() - 1, "expired")
    assert _read(ws, runner=RobotsAwareRunner()).code == 2
    path = brake._state_path("geneanet.org")
    st = json.loads(open(path, encoding="utf-8").read())
    st["robots_override"] = {os.path.realpath(ws): {"until": float("inf"), "set": 0, "reason": "x"}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f)
    assert _read(ws, runner=RobotsAwareRunner()).code == 2           # malformed counts as none


def test_brake_status_shows_a_robots_override(ws, capsys):
    import os
    from engine.adapters.common import brake

    brake.set_robots_override("geneanet.org", os.path.realpath(ws), brake.time.time() + 3600, "user answered: an hour")
    brake._status()
    out = capsys.readouterr().out
    assert "robots.txt override" in out and "user answered: an hour" in out


def test_cli_page_robots_without_the_setting_exits_2(tmp_path):
    import subprocess

    (tmp_path / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"]}), encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), "page", "robots",
                           "gw.geneanet.org", "--allow", "--reason", "user answered: yes"],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 2 and "robots_override" in done.stderr


def _run_page_runner(monkeypatch, config):
    """page_reader_runner.main() against a fake Camoufox; returns (result, navigations, turn requests)."""
    import io
    import types
    from engine.adapters.common import page_reader_runner as runner

    gotos = []

    class _Resp:
        status = 200

        def text(self):
            return "User-agent: *\nDisallow: /\n"

    class _Page:
        url = config["url"]
        main_frame = object()

        def goto(self, url, **kw):
            gotos.append(url)
            return _Resp()

        def on(self, *a):
            pass

        def wait_for_timeout(self, ms):
            pass

        def title(self):
            return "A page"

        def inner_text(self, sel):
            return "x" * 600

        def content(self):
            return "<html>" + "x" * 600 + "</html>"

    class _Fox:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return types.SimpleNamespace(new_page=lambda: _Page())

        def __exit__(self, *a):
            return False

    mod = types.ModuleType("camoufox.sync_api")
    mod.Camoufox = _Fox
    monkeypatch.setitem(sys.modules, "camoufox", types.ModuleType("camoufox"))
    monkeypatch.setitem(sys.modules, "camoufox.sync_api", mod)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(config) + "\n" + '{"go": true}\n' * 3))
    monkeypatch.setattr(sys, "stdout", out)
    result = runner.main()
    turns = [json.loads(x)["turn"] for x in out.getvalue().splitlines() if x.startswith('{"turn"')]
    return result, gotos, turns


def test_the_real_runner_skips_robots_txt_only_under_an_override(monkeypatch):
    url = "https://gallica.example/SRU?q=1"
    result, gotos, turns = _run_page_runner(monkeypatch, {"url": url, "wait": 0, "ignore_robots": True})
    assert result["robots"] == "allowed" and result["hops_robots_ok"] is True
    assert gotos == [url] and turns == [url]                     # no robots.txt fetch, the page turn still asked
    result, gotos, turns = _run_page_runner(monkeypatch, {"url": url, "wait": 0})
    assert result == {"robots": "disallowed"} and gotos == ["https://gallica.example/robots.txt"]


def test_an_override_that_ends_during_the_brake_wait_stops_the_read(ws, monkeypatch):
    import os
    from engine.adapters.common import brake

    _robots_ws(ws)
    _robots(ws, allow=True, hours=2, reason="user answered: yes")
    real = brake.wait_turn

    def wait_and_clear(key, image=None):
        real(key, image)
        brake.clear_robots_override("geneanet.org", os.path.realpath(ws))   # cleared while waiting for the slot

    monkeypatch.setattr(brake, "wait_turn", wait_and_clear)
    res = _read(ws, runner=RobotsAwareRunner())
    assert res.code == 3
