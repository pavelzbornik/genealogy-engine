"""Optional Camoufox page reader: opt-in, brake, robots.txt, refusals, proxy route (fake runner, no browser)."""
from __future__ import annotations

import json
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
    monkeypatch.delenv("GENEALOGY_PAGE_PROXY", raising=False)
    root = tmp_path / "ws"
    root.mkdir()
    (root / "project.json").write_text(json.dumps({"optional_tools": ["camoufox"]}), encoding="utf-8")
    return root


class FakeRunner:
    """Asks for the robots.txt turn, then (when robots allows) the page turn, like the real runner."""

    def __init__(self, result=None, between=None):
        self.result = dict(PAGE if result is None else result)
        self.calls, self.turns, self.between = [], [], between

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
