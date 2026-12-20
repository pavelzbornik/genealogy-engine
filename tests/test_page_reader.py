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
    def __init__(self, result=None):
        self.result = dict(PAGE if result is None else result)
        self.calls = []

    def __call__(self, config):
        self.calls.append(config)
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


def test_runner_gets_config_on_stdin_not_argv(ws, monkeypatch, tmp_path):
    from engine.adapters.common import page_reader

    seen = {}

    def fake_run(cmd, input=None, **kw):
        seen["cmd"], seen["input"] = cmd, input

        class Done:
            returncode = 0
            stdout = json.dumps(PAGE)
            stderr = ""
        return Done()

    py = tmp_path / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setenv("GENEALOGY_CAMOUFOX_HOME", str(tmp_path / "venv"))
    out = page_reader.subprocess_runner({"url": URL, "proxy": "http://u:secret@127.0.0.1:8888"}, run=fake_run)
    assert out["title"] == PAGE["title"]
    assert "secret" not in " ".join(map(str, seen["cmd"]))
    assert json.loads(seen["input"])["proxy"].endswith("@127.0.0.1:8888")


def test_runner_missing_says_run_setup(ws, monkeypatch, tmp_path):
    from engine.adapters.common import page_reader

    monkeypatch.setenv("GENEALOGY_CAMOUFOX_HOME", str(tmp_path / "nothing"))
    out = page_reader.subprocess_runner({"url": URL}, run=lambda *a, **k: pytest.fail("must not run"))
    assert "engine page setup" in out["error"]


def test_cli_page_read_not_enabled_exits_2(tmp_path):
    import subprocess

    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), "page", "read", URL],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 2 and "not enabled" in done.stderr
