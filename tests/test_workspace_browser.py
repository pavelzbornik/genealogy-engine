"""Optional workspace browser (a real browser the owner runs, driven over CDP or Ardia's CLI) and `fr arko fetch`."""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VIEWER = ("https://archivesenligne1.archives-isere.fr/etat-civil-et-registres-paroissiaux-5#/_recherche-api/"
          "visionneuse-infos/arko_default_1/arko_fiche_2/arko_default_3/image/82646")
INFOS = "/_recherche-api/visionneuse-infos/arko_default_1/arko_fiche_2/arko_default_3/image/82646"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 2000
PORTAL = {"title": "Registres paroissiaux", "text": "Registres paroissiaux et d'état civil"}
GATE = {"title": "Checking your browser",
        "text": "Anti-scraping protection. Move the mouse, touch the screen, press a key or click to continue. Continue"}
BLOCK = {"title": "Attack detected", "text": "Your request has been blocked"}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    from engine.adapters.common import brake

    state = tmp_path / "brake"
    state.mkdir()
    monkeypatch.setattr(brake, "_state_dir", lambda: str(state))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(brake, "_announced", set())
    monkeypatch.setattr(brake.time, "sleep", lambda s: None)
    root = tmp_path / "ws"
    root.mkdir()
    _project(root, {"optional_tools": ["workspace-browser"],
                    "workspace_browser": {"backend": "cdp", "endpoint": "http://127.0.0.1:9222"}})
    return root


def _project(root, data):
    (root / "project.json").write_text(json.dumps(data), encoding="utf-8")


# --- settings ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("data,needle", [
    ({}, "optional_tools"),
    ({"optional_tools": ["workspace-browser"]}, "workspace_browser"),
    ({"optional_tools": ["workspace-browser"], "workspace_browser": {"backend": "selenium"}}, "backend"),
    ({"optional_tools": ["workspace-browser"], "workspace_browser": {"backend": "cdp"}}, "endpoint"),
    ({"optional_tools": ["workspace-browser"],
      "workspace_browser": {"backend": "cdp", "endpoint": "http://192.168.1.5:9222"}}, "loopback"),
    ({"optional_tools": ["workspace-browser"],
      "workspace_browser": {"backend": "cdp", "endpoint": "http://ser8.example:9222"}}, "loopback"),
    ({"optional_tools": ["workspace-browser"], "workspace_browser": "cdp"}, "workspace_browser"),
])
def test_settings_refuse_with_the_next_step(tmp_path, data, needle):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, data)
    cfg, message = wb.settings(str(tmp_path))
    assert cfg is None and needle in message


@pytest.mark.parametrize("endpoint,canonical", [("http://127.0.0.1:9222", "http://127.0.0.1:9222"),
                                                ("http://localhost:9222/", "http://127.0.0.1:9222"),
                                                ("http://[::1]:9222", "http://[::1]:9222")])
def test_settings_accept_a_loopback_cdp_endpoint_and_rebuild_it(tmp_path, endpoint, canonical):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"],
                        "workspace_browser": {"backend": "cdp", "endpoint": endpoint}})
    cfg, _ = wb.settings(str(tmp_path))
    assert cfg == {"backend": "cdp", "endpoint": canonical}


@pytest.mark.parametrize("endpoint", ["http://127.0.0.1@evil.example:9222", "http://evil.example\\@127.0.0.1:9222",
                                      "http://user:pw@127.0.0.1:9222", "http://127.0.0.1:9222/json?x=1",
                                      "ws://127.0.0.1:9222", "http://127.0.0.1:99999", "http://127.0.0.1",
                                      "http://127.0.0.1:9222#frag", "http://127.0.0.1:9222 ", "http://127.0.0.2:9222"])
def test_settings_refuse_endpoints_that_could_leave_loopback(tmp_path, endpoint):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"],
                        "workspace_browser": {"backend": "cdp", "endpoint": endpoint}})
    assert wb.settings(str(tmp_path))[0] is None


def test_settings_accept_ardia(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"], "workspace_browser": {"backend": "ardia"}})
    assert wb.settings(str(tmp_path))[0] == {"backend": "ardia"}


def test_classify_gate_and_block():
    from engine.adapters.common import workspace_browser as wb

    assert wb.classify(GATE["title"], GATE["text"]) == {"gate": True, "blocked": False, "clickable": True}
    assert wb.classify(BLOCK["title"], BLOCK["text"]) == {"gate": False, "blocked": True, "clickable": False}
    assert wb.classify(PORTAL["title"], PORTAL["text"]) == {"gate": False, "blocked": False, "clickable": False}
    captcha = wb.classify("Just a moment...", "Verify you are human. cf-turnstile. Anti-scraping protection, click to continue")
    assert captcha["gate"] is True and captcha["clickable"] is False


# --- Ardia backend ----------------------------------------------------------------------------------------------------

class FakeRun:
    """Stands in for subprocess.run: records the call and writes `result` to the --out file."""

    def __init__(self, result, returncode=0):
        self.result, self.returncode, self.calls = result, returncode, []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        out = cmd[cmd.index("--out") + 1]
        Path(out).write_text(json.dumps(self.result), encoding="utf-8")
        return type("Done", (), {"returncode": self.returncode, "stdout": "", "stderr": ""})()


def test_ardia_backend_passes_the_url_as_a_json_literal_on_stdin_never_in_argv(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    url = "https://archives04.fr/x?a=1&b='\"$(rm -rf ~)`"
    run = FakeRun({"tab": "T1", "title": "t", "url": url, "text": ""})
    backend = wb.ArdiaBackend(binary="/opt/ardia", run=run, tmpdir=str(tmp_path))
    page = backend.open(url)
    cmd, kw = run.calls[0]
    assert cmd[:3] == ["/opt/ardia", "browse", "script"] and "--out" in cmd
    assert all(url not in part for part in cmd)
    assert json.dumps(url) in kw["input"] and kw.get("shell") in (None, False)
    assert page["tab"] == "T1" and page["gate"] is False and page["blocked"] is False


def test_ardia_backend_fetch_decodes_bytes(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    run = FakeRun({"status": 200, "type": "image/jpeg", "size": len(JPEG), "b64": base64.b64encode(JPEG).decode()})
    res = wb.ArdiaBackend(binary="/opt/ardia", run=run, tmpdir=str(tmp_path)).fetch("T1", "/img/full/full/0/default.jpg",
                                                                                 "https://a.fr")
    assert res["status"] == 200 and res["body"] == JPEG and "getTabByTargetId(\"T1\")" in run.calls[0][1]["input"]


def test_ardia_click_shows_the_tab_first_and_refuses_an_odd_tab_id(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if "--out" in cmd:
            Path(cmd[cmd.index("--out") + 1]).write_text(json.dumps({"tab": "ABC123", "title": "Portal", "url": "u",
                                                                     "text": "ok"}), encoding="utf-8")
        return type("Done", (), {"returncode": 0})()

    backend = wb.ArdiaBackend(binary="/opt/ardia", run=run, tmpdir=str(tmp_path))
    assert backend.click_gate("ABC123", "https://a.fr")["gate"] is False
    assert calls[0] == ["/opt/ardia", "browse", "tab", "ABC123", "--show"] and "--out" in calls[1]
    with pytest.raises(wb.BrowserError):
        backend.click_gate("x; rm -rf ~", "https://a.fr")


def test_ardia_backend_failure_raises_browser_error(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    with pytest.raises(wb.BrowserError):
        wb.ArdiaBackend(binary="/opt/ardia", run=FakeRun({}, returncode=2), tmpdir=str(tmp_path)).open("https://a.fr/")


# --- CDP backend: line protocol with its runner ----------------------------------------------------------------------

class FakeProc:
    def __init__(self, replies):
        self.stdin = io.StringIO()
        self.stdout = iter(json.dumps(r) + "\n" for r in replies)
        self.killed = False

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


def test_cdp_backend_speaks_one_json_line_per_message(tmp_path, monkeypatch):
    from engine.adapters.common import workspace_browser as wb

    py = tmp_path / "bin" / "python"
    py.parent.mkdir()
    py.write_text("")
    monkeypatch.setattr(wb, "_venv_python", lambda venv: py)
    proc = FakeProc([{"ready": True}, {"id": 1, "result": {"tab": "1", "title": "t", "url": "u", "text": "x"}},
                     {"id": 2, "result": {"status": 200, "type": "image/jpeg", "size": 4,
                                          "b64": base64.b64encode(b"\xff\xd8\xff\xe0").decode()}}])
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"] = cmd
        return proc

    backend = wb.CdpBackend("http://127.0.0.1:9222", popen=popen)
    assert backend.open("https://a.fr/")["tab"] == "1"
    assert backend.fetch("1", "/x.jpg", "https://a.fr")["body"] == b"\xff\xd8\xff\xe0"
    lines = [json.loads(x) for x in proc.stdin.getvalue().splitlines()]
    assert lines[0] == {"endpoint": "http://127.0.0.1:9222"}
    assert lines[1] == {"id": 1, "op": "open", "url": "https://a.fr/"}
    assert lines[2] == {"id": 2, "op": "fetch", "tab": "1", "path": "/x.jpg", "origin": "https://a.fr"}
    assert "https://a.fr/" not in " ".join(map(str, seen["cmd"]))


def test_cdp_backend_without_playwright_installed_points_to_setup(tmp_path, monkeypatch):
    from engine.adapters.common import workspace_browser as wb

    monkeypatch.setenv("GENEALOGY_BROWSER_HOME", str(tmp_path / "none"))
    with pytest.raises(wb.BrowserError, match="engine browser setup"):
        wb.CdpBackend("http://127.0.0.1:9222").open("https://a.fr/")


def test_status_and_fetch_refuse_without_the_tool(tmp_path):
    import subprocess

    _project(tmp_path, {})
    for args in (["browser", "status"], ["fr", "arko", "fetch", VIEWER, "--views", "1", "--dest", str(tmp_path / "d"),
                                          "--ticket", "ad38-x"]):
        done = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine", "--root", str(tmp_path), *args],
                              capture_output=True, text=True, cwd=ROOT)
        assert done.returncode == 2 and "optional_tools" in done.stderr, args


# --- fr arko fetch on a fake backend ----------------------------------------------------------------------------------

PORTAL_URL = "https://archivesenligne1.archives-isere.fr/etat-civil-et-registres-paroissiaux-5"


class FakeBackend:
    def __init__(self, opened=PORTAL, after_click=PORTAL, images=None, infos_status=200, srcs=None, url=PORTAL_URL,
                 url_after_click=PORTAL_URL):
        from engine.adapters.common import workspace_browser as wb

        self.wb, self.opened, self.after_click = wb, opened, after_click
        self.images = images or {}
        self.infos_status = infos_status
        self.srcs = srcs or [f"/img/{n}" for n in range(1, 6)]
        self.url, self.url_after_click = url, url_after_click
        self.calls = []

    def _page(self, p, url):
        return dict(p, tab="T", url=url, **self.wb.classify(p["title"], p["text"]))

    def open(self, url):
        self.calls.append(("open", url))
        return self._page(self.opened, self.url)

    def click_gate(self, tab, origin):
        self.calls.append(("click", tab))
        assert origin == "https://archivesenligne1.archives-isere.fr"
        return self._page(self.after_click, self.url_after_click)

    def fetch(self, tab, path, origin):
        assert origin == "https://archivesenligne1.archives-isere.fr"
        self.calls.append(("fetch", path))
        if path == INFOS:
            body = json.dumps({"medias": [{"sources": [{"src": x} for x in self.srcs]}]}).encode()
            return {"status": self.infos_status, "type": "application/json", "body": body}
        n = int(path.split("/")[2])
        status, body = self.images.get(n, (200, JPEG))
        return {"status": status, "type": "image/jpeg" if status == 200 else "text/html", "body": body}

    def close(self, tab):
        self.calls.append(("close", tab))


def _ticket(count=3):
    from engine.adapters.common import access

    g = access.take("ad38", count=count, owner="t", wait=0)
    assert isinstance(g, access.Grant)
    return g.ticket


def _fetch(ws, backend, views=(1, 2, 3), ticket=None, sleeps=None, turns=None, monkeypatch=None, click=False):
    from engine.adapters.fr import arko

    if monkeypatch is not None and turns is not None:
        from engine.adapters.common import brake
        real = brake.wait_turn
        monkeypatch.setattr(brake, "wait_turn", lambda h, image=None: (turns.append((h, image)), real(h, image))[1])
    return arko.fetch_views(str(ws), VIEWER, list(views), str(ws / "scans"), ticket or _ticket(len(views)),
                            delay=6.0, click_gate=click, backend=backend,
                            sleep=(sleeps.append if sleeps is not None else lambda s: None))


def _queue():
    from engine.adapters.common import access

    return access.status("ad38")[0]


def test_fetch_writes_jpegs_spaced_with_a_brake_turn_each_and_releases_the_ticket(ws, monkeypatch):
    sleeps, turns = [], []
    code, out = _fetch(ws, FakeBackend(), sleeps=sleeps, turns=turns, monkeypatch=monkeypatch)
    assert code == 0 and out["copied"] == [1, 2, 3] and out["missing"] == []
    assert sorted(p.name for p in (ws / "scans").iterdir()) == ["vue-1.jpg", "vue-2.jpg", "vue-3.jpg"]
    assert (ws / "scans" / "vue-2.jpg").read_bytes() == JPEG
    assert [t for t in turns if t[1] is True] == [("archivesenligne1.archives-isere.fr", True)] * 3
    assert sleeps == [6.0, 6.0]                                   # between views, not before the first
    assert _queue()["queue"] == []                                 # ticket released


def test_fetch_skips_a_non_jpeg_body_as_missing(ws):
    backend = FakeBackend(images={2: (200, b"<html>not an image</html>")})
    code, out = _fetch(ws, backend)
    assert code == 1 and out["copied"] == [1, 3] and out["missing"] == [2]
    assert not (ws / "scans" / "vue-2.jpg").exists()


def test_fetch_needs_a_granted_ticket(ws):
    code, out = _fetch(ws, FakeBackend(), ticket="ad38-nonexistent")
    assert code == 2 and "ticket" in out["error"].lower()


def test_gate_without_allowance_exits_4_without_clicking_and_returns_the_ticket(ws):
    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    backend = FakeBackend(opened=GATE)
    code, out = _fetch(ws, backend)
    assert code == 4 and ("click", "T") not in backend.calls and "--allow" in out["error"]
    assert _queue()["queue"] == [] and ("close", "T") in backend.calls


def test_gate_with_a_live_allowance_is_clicked_exactly_once(ws):
    from engine.adapters.common import page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    assert page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: yes")[0] == 0
    backend = FakeBackend(opened=GATE)
    code, out = _fetch(ws, backend, click=True)
    assert code == 0 and [c for c in backend.calls if c[0] == "click"] == [("click", "T")]


def test_gate_still_up_after_the_click_exits_4(ws):
    from engine.adapters.common import page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: yes")
    backend = FakeBackend(opened=GATE, after_click=GATE)
    code, out = _fetch(ws, backend, click=True)
    assert code == 4 and len([c for c in backend.calls if c[0] == "click"]) == 1 and "ask the user" in out["error"]


@pytest.mark.parametrize("case", ["open", "after_click", "image_403", "image_654", "image_text"])
def test_a_block_records_a_stop_and_exits_3(ws, case):
    from engine.adapters.common import brake, page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: yes")
    backend = {
        "open": FakeBackend(opened=BLOCK),
        "after_click": FakeBackend(opened=GATE, after_click=BLOCK),
        "image_403": FakeBackend(images={2: (403, b"<html>Forbidden</html>")}),
        "image_654": FakeBackend(images={2: (200, b"x" * 654)}),
        "image_text": FakeBackend(images={2: (200, b"<html><title>Attack detected</title>Your request has been blocked")}),
    }[case]
    code, out = _fetch(ws, backend, click=True)
    assert code == 3 and brake.stopped_until("archivesenligne1.archives-isere.fr")
    assert not (ws / "scans" / "vue-2.jpg").exists()


def test_fetch_on_a_stopped_portal_opens_nothing(ws):
    from engine.adapters.common import brake

    ticket = _ticket()
    with pytest.raises(brake.Stopped):
        brake.stop_site("archives04.fr", "Attack detected")
    backend = FakeBackend()
    code, _ = _fetch(ws, backend, ticket=ticket)
    assert code == 3 and backend.calls == []


def test_fetch_refuses_more_than_twenty_views(ws):
    code, out = _fetch(ws, FakeBackend(), views=range(1, 22), ticket="ad38-x")
    assert code == 2 and "20" in out["error"]


def _allow(ws):
    from engine.adapters.common import page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    assert page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: yes")[0] == 0


def test_an_allowance_alone_does_not_click_without_the_explicit_flag(ws):
    _allow(ws)                                            # e.g. left by another conversation
    backend = FakeBackend(opened=GATE)
    code, out = _fetch(ws, backend, click=False)
    assert code == 4 and "--click-gate" in out["error"] and not [c for c in backend.calls if c[0] == "click"]


def test_a_captcha_is_never_clicked_even_with_allowance_and_flag(ws):
    _allow(ws)
    captcha = {"title": "Just a moment...", "text": "Verify you are human. Anti-scraping protection, click to continue"}
    backend = FakeBackend(opened=captcha)
    code, out = _fetch(ws, backend, click=True)
    assert code == 4 and "CAPTCHA" in out["error"] and not [c for c in backend.calls if c[0] == "click"]


@pytest.mark.parametrize("where", ["open", "after_click"])
def test_a_tab_that_left_the_portal_is_neither_clicked_nor_fetched(ws, where):
    _allow(ws)
    backend = (FakeBackend(url="https://elsewhere.example/x") if where == "open"
               else FakeBackend(opened=GATE, url_after_click="https://elsewhere.example/x"))
    code, out = _fetch(ws, backend, click=True)
    assert code == 4 and not [c for c in backend.calls if c[0] == "fetch"]
    assert where == "after_click" or not [c for c in backend.calls if c[0] == "click"]


def test_image_sources_outside_the_portal_origin_are_never_fetched(ws):
    backend = FakeBackend(srcs=["/img/1", "https://evil.example/img/2", "//evil.example/img/3",
                                "https://archivesenligne1.archives-isere.fr/img/4"])
    code, out = _fetch(ws, backend, views=(1, 2, 3, 4))
    fetched = [c[1] for c in backend.calls if c[0] == "fetch" and c[1] != INFOS]
    assert code == 1 and out["copied"] == [1, 4] and out["missing"] == [2, 3]
    assert fetched == ["/img/1/full/full/0/default.jpg", "/img/4/full/full/0/default.jpg"]


def test_fetch_refuses_a_browser_source_that_is_not_an_arkotheque_download_portal(ws):
    from engine.adapters.fr import arko

    url = "https://www.familysearch.org/_recherche-api/visionneuse-infos/a/b/c/image/1"
    code, out = arko.fetch_views(str(ws), url, [1], str(ws / "scans"), "familysearch-x", backend=FakeBackend())
    assert code == 2 and "Arkothèque" in out["error"]


# --- cleanup on every path (review I1, I2) -----------------------------------------------------------------------------

class UnreadableInfos(FakeBackend):
    def fetch(self, tab, path, origin):
        if path == INFOS:
            self.calls.append(("fetch", path))
            return {"status": 200, "type": "text/html", "body": b"<html>maintenance</html>"}
        return super().fetch(tab, path, origin)


class OpenFails(FakeBackend):
    def __init__(self):
        super().__init__()
        self.shut = False

    def open(self, url):
        raise self.wb.BrowserError("no browser")

    def shutdown(self):
        self.shut = True


def test_an_unreadable_image_list_still_releases_the_ticket(ws):
    code, out = _fetch(ws, UnreadableInfos())
    assert code == 1 and _queue()["queue"] == []


def test_a_write_failure_still_releases_the_ticket(ws):
    (ws / "scans").write_text("a file where the folder should be")
    code, out = _fetch(ws, FakeBackend())
    assert code == 1 and "could not write" in out["error"] and _queue()["queue"] == []


def test_a_stop_mid_batch_still_releases_the_ticket(ws, monkeypatch):
    from engine.adapters.common import brake

    calls = []

    def turn(host, image=None):
        calls.append(host)
        if len(calls) == 2:
            raise brake.Stopped(3)

    monkeypatch.setattr(brake, "wait_turn", turn)
    code, out = _fetch(ws, FakeBackend())
    assert code == 3 and out["copied"] == [1] and _queue()["queue"] == []


def test_a_failed_open_shuts_the_backend_down_and_releases_the_ticket(ws):
    backend = OpenFails()
    code, _ = _fetch(ws, backend)
    assert code == 1 and backend.shut is True and _queue()["queue"] == []


def test_cdp_backend_rejects_an_out_of_order_answer_and_a_refused_attach(tmp_path, monkeypatch):
    from engine.adapters.common import workspace_browser as wb

    py = tmp_path / "bin" / "python"
    py.parent.mkdir()
    py.write_text("")
    monkeypatch.setattr(wb, "_venv_python", lambda venv: py)
    backend = wb.CdpBackend("http://127.0.0.1:9222", popen=lambda cmd, **kw: FakeProc([{"ready": True}, {"id": 7}]))
    with pytest.raises(wb.BrowserError, match="out of order"):
        backend.open("https://a.fr/")
    refused = FakeProc([{"ready": False, "error": "x"}])
    backend = wb.CdpBackend("http://127.0.0.1:9222", popen=lambda cmd, **kw: refused)
    with pytest.raises(wb.BrowserError, match="could not attach"):
        backend.open("https://a.fr/")
    assert backend.proc is None                              # shut down, not left running


# --- the runner itself, with a fake Playwright (review M2) --------------------------------------------------------------

class _FakePage:
    def __init__(self, origin="https://portal.example"):
        self.origin, self.clicked, self.closed, self.url = origin, 0, False, ""

    def goto(self, url, **kw):
        self.url = url

    def wait_for_timeout(self, ms):
        pass

    text = "Anti-scraping protection. Move the mouse, touch the screen, press a key or click to continue."

    def evaluate(self, js, arg=None):
        if js == "location.origin":
            return self.origin
        if arg is not None:
            self.fetched = arg
            return {"status": 200, "type": "image/jpeg", "size": 4, "b64": base64.b64encode(b"\xff\xd8\xff\xe0").decode()}
        return {"title": "Portal" if self.clicked else "Checking your browser", "url": self.url,
                "text": "ok" if self.clicked else self.text}

    def get_by_role(self, role, name=None):
        page = self

        class _Loc:
            @property
            def first(self):
                return self

            def click(self, timeout=None):
                page.clicked += 1
        return _Loc()

    def close(self):
        self.closed = True


def _run_runner(monkeypatch, lines, ws_url="ws://127.0.0.1:9222/devtools/browser/x"):
    import types
    import urllib.request
    from engine.adapters.common import workspace_browser_runner as runner

    pages = []

    class _Ctx:
        def new_page(self):
            pages.append(_FakePage())
            return pages[-1]

    class _Browser:
        contexts = [_Ctx()]

    connected = []

    class _Chromium:
        def connect_over_cdp(self, url, timeout=None):
            connected.append(url)
            return _Browser()

    class _PW:
        chromium = _Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = lambda: _PW()
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, url, timeout=None):
            assert url == "http://127.0.0.1:9222/json/version"
            return _Resp(json.dumps({"webSocketDebuggerUrl": ws_url}).encode())

    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: _Opener())
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(x) + "\n" for x in lines)))
    monkeypatch.setattr(sys, "stdout", out)
    runner.main()
    return [json.loads(x) for x in out.getvalue().splitlines()], pages, connected


def _gate_rules():
    from engine.adapters.common import workspace_browser as wb

    return {"require": wb.CLICK_GATE.pattern, "refuse": wb.HUMAN_CHECK.pattern}


GATE_RULES = {}


@pytest.fixture(autouse=True)
def _rules():
    GATE_RULES.update(_gate_rules())


def test_runner_protocol_open_click_fetch_close(monkeypatch):
    replies, pages, connected = _run_runner(monkeypatch, [
        {"endpoint": "http://127.0.0.1:9222"},
        {"id": 1, "op": "open", "url": "https://portal.example/v"},
        {"id": 2, "op": "click_gate", "tab": "1", "origin": "https://elsewhere.example", **GATE_RULES},
        {"id": 3, "op": "click_gate", "tab": "1", "origin": "https://portal.example", **GATE_RULES},
        {"id": 4, "op": "fetch", "tab": "1", "path": "/img/full/full/0/default.jpg", "origin": "https://portal.example"},
        {"id": 5, "op": "close", "tab": "1"},
        {"id": 6, "op": "nope"},
    ])
    assert replies[0] == {"ready": True} and connected == ["ws://127.0.0.1:9222/devtools/browser/x"]
    assert replies[1]["result"]["title"] == "Checking your browser" and replies[1]["result"]["tab"] == "1"
    assert replies[2]["result"]["refused"] == "the tab left the portal"   # step 3 below makes the one click
    assert replies[3]["result"]["title"] == "Portal" and pages[0].clicked == 1
    assert replies[4]["result"]["status"] == 200
    assert pages[0].fetched == ["/img/full/full/0/default.jpg", "https://portal.example"]
    assert replies[5] == {"id": 5, "result": {}} and pages[0].closed
    assert "unknown op" in replies[6]["result"]["error"]


def test_runner_refuses_a_non_loopback_websocket(monkeypatch):
    replies, _, connected = _run_runner(monkeypatch, [{"endpoint": "http://127.0.0.1:9222"}],
                                        ws_url="ws://evil.example:9222/devtools/browser/x")
    assert replies[0]["ready"] is False and connected == []


def test_runner_does_not_click_a_page_that_stopped_being_the_gate(monkeypatch):
    _FakePage.text = "Please sign in. Verify you are human."
    try:
        replies, pages, _ = _run_runner(monkeypatch, [
            {"endpoint": "http://127.0.0.1:9222"},
            {"id": 1, "op": "open", "url": "https://portal.example/v"},
            {"id": 2, "op": "click_gate", "tab": "1", "origin": "https://portal.example", **GATE_RULES},
        ])
    finally:
        _FakePage.text = "Anti-scraping protection. Move the mouse, touch the screen, press a key or click to continue."
    assert replies[2]["result"]["refused"] == "the page is no longer the click-to-continue gate"
    assert replies[2]["result"]["title"] == "Checking your browser" and pages[0].clicked == 0


def test_settings_refuse_a_malformed_bracketed_endpoint(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"],
                        "workspace_browser": {"backend": "cdp", "endpoint": "http://[::1:9222"}})
    assert wb.settings(str(tmp_path))[0] is None


@pytest.mark.parametrize("url", [
    VIEWER.replace("https://", "http://"),
    VIEWER.replace("archivesenligne1.archives-isere.fr", "user@archivesenligne1.archives-isere.fr"),
    VIEWER.replace("archivesenligne1.archives-isere.fr", "archivesenligne1.archives-isere.fr:8443"),
    VIEWER.replace("/etat", "\\etat"),
    VIEWER.replace("/etat", "/et at"),
])
def test_odd_viewer_urls_never_reach_the_browser(ws, url):
    from engine.adapters.fr import arko

    backend = FakeBackend()
    code, out = arko.fetch_views(str(ws), url, [1], str(ws / "scans"), _ticket(1), backend=backend)
    assert code == 2 and backend.calls == []


def test_the_browser_gets_the_rebuilt_viewer_url(ws):
    backend = FakeBackend()
    _fetch(ws, backend, views=(1,))
    assert backend.calls[0] == ("open", VIEWER)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes and unprivileged symlinks")
def test_an_existing_symlink_is_replaced_not_followed(ws, tmp_path):
    (ws / "scans").mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    (ws / "scans" / "vue-1.jpg").symlink_to(victim)
    code, _ = _fetch(ws, FakeBackend(), views=(1,))
    assert code == 0 and victim.read_text() == "keep me"
    assert not (ws / "scans" / "vue-1.jpg").is_symlink() and (ws / "scans" / "vue-1.jpg").read_bytes() == JPEG


class CloseExplodes(FakeBackend):
    def close(self, tab):
        raise OSError("no temp dir")


def test_a_failing_close_still_releases_the_ticket(ws):
    code, _ = _fetch(ws, CloseExplodes())
    assert code == 0 and _queue()["queue"] == []


class GateTurnsToBlock(FakeBackend):
    """open() shows the gate; by the live re-check at click time the page is a block page (not clicked)."""

    def click_gate(self, tab, origin):
        self.calls.append(("refused-click", tab))
        return dict(self._page(BLOCK, self.url), refused="the page is no longer the click-to-continue gate")


class GateRefused(FakeBackend):
    def click_gate(self, tab, origin):
        self.calls.append(("refused-click", tab))
        return dict(self._page(GATE, self.url), refused="the tab left the portal")


def test_a_block_seen_at_the_click_time_check_records_a_stop(ws):
    from engine.adapters.common import brake

    _allow(ws)
    code, out = _fetch(ws, GateTurnsToBlock(opened=GATE), click=True)
    assert code == 3 and brake.stopped_until("archivesenligne1.archives-isere.fr")


def test_any_other_click_time_refusal_is_exit_4_not_a_retryable_error(ws):
    _allow(ws)
    code, out = _fetch(ws, GateRefused(opened=GATE), click=True)
    assert code == 4 and "not clicked" in out["error"] and _queue()["queue"] == []


class ReleasesMidBatch(FakeBackend):
    def __init__(self, ticket_box, how):
        super().__init__()
        self.box, self.how, self.images_seen = ticket_box, how, 0

    def fetch(self, tab, path, origin):
        res = super().fetch(tab, path, origin)
        if path != INFOS:
            self.images_seen += 1
            if self.images_seen == 1:
                from engine.adapters.common import brake
                path_ = brake._state_path("arkotheque")
                st = json.loads(open(path_, encoding="utf-8").read())
                for e in st["queue"]:
                    if e["ticket"] == self.box[0]:
                        e["expires"] = 1.0 if self.how == "expire" else e["expires"]
                if self.how == "release":
                    st["queue"] = [e for e in st["queue"] if e["ticket"] != self.box[0]]
                with open(path_, "w", encoding="utf-8") as f:
                    json.dump(st, f)
        return res


@pytest.mark.parametrize("how", ["expire", "release"])
def test_no_view_is_fetched_after_the_lease_ends(ws, how):
    ticket = _ticket(3)
    backend = ReleasesMidBatch([ticket], how)
    code, out = _fetch(ws, backend, ticket=ticket)
    assert code == 1 and out["copied"] == [1] and "lease ended" in out["error"]
    assert backend.images_seen == 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes and unprivileged symlinks")
def test_written_views_get_the_usual_file_mode_not_owner_only(ws):
    import os
    import stat

    old = os.umask(0o022)
    try:
        code, _ = _fetch(ws, FakeBackend(), views=(1,))
    finally:
        os.umask(old)
    assert code == 0 and stat.S_IMODE((ws / "scans" / "vue-1.jpg").stat().st_mode) == 0o644


# --- the portal's JavaScript bot check, and answers that end the batch -------------------------------------------------

def _js_check(path):
    """The redirect page of AD38's check, as it came back for the image list (made-up token)."""
    return (f"<html lang=\"en\"><head></head><body><script>window.location.href='/redirect_0123abcd{path}';</script>"
            "<noscript>This website requires JS enabled and cookies</noscript></body></html>").encode()


class InfosAnswer(FakeBackend):
    def __init__(self, status, body, type_="text/html"):
        super().__init__()
        self.answer = {"status": status, "type": type_, "body": body}

    def fetch(self, tab, path, origin):
        if path == INFOS:
            self.calls.append(("fetch", path))
            return self.answer
        return super().fetch(tab, path, origin)


def _fetched(backend):
    return [c[1] for c in backend.calls if c[0] == "fetch"]


def test_a_js_check_on_the_image_list_exits_4_and_is_not_followed(ws):
    from engine.adapters.common import brake

    backend = InfosAnswer(200, _js_check(INFOS))
    code, out = _fetch(ws, backend)
    assert code == 4 and "JavaScript bot check" in out["error"] and "Nothing was passed" in out["error"]
    assert "image list" in out["error"]
    assert _fetched(backend) == [INFOS] and [c[0] for c in backend.calls] == ["open", "fetch", "close"]
    assert _queue()["queue"] == [] and not brake.stopped_until("archivesenligne1.archives-isere.fr")


@pytest.mark.parametrize("size", [None, 654])   # 654 bytes is also the size of the block page
def test_a_js_check_on_a_view_ends_the_batch_with_exit_4(ws, size):
    from engine.adapters.common import brake

    body = _js_check("/img/2/full/full/0/default.jpg")
    body = body if size is None else body.replace(b"0123abcd", b"0123abcd" + b"e" * (size - len(body)))
    assert size is None or len(body) == size
    backend = FakeBackend(images={2: (200, body)})
    code, out = _fetch(ws, backend)
    assert code == 4 and "JavaScript bot check" in out["error"] and "view 2" in out["error"]
    assert out["copied"] == [1] and out["missing"] == [2, 3]
    assert len(_fetched(backend)) == 3   # the list, view 1, view 2
    assert _queue()["queue"] == [] and not brake.stopped_until("archivesenligne1.archives-isere.fr")


@pytest.mark.parametrize("status", [401, 503])
@pytest.mark.parametrize("where", ["list", "view"])
def test_401_and_503_record_a_stop_and_end_the_batch(ws, status, where):
    from engine.adapters.common import brake

    backend = (InfosAnswer(status, b"<html>no</html>") if where == "list"
               else FakeBackend(images={2: (status, b"<html>no</html>")}))
    code, out = _fetch(ws, backend)
    assert code == 3 and f"HTTP {status}" in out["error"]
    assert brake.stopped_until("archivesenligne1.archives-isere.fr")
    assert len(_fetched(backend)) == (1 if where == "list" else 3)
    assert _queue()["queue"] == []


@pytest.mark.parametrize("status", [302, 400, 410, 500, 502, 504])
def test_another_non_2xx_answer_ends_the_batch_without_a_stop(ws, status):
    from engine.adapters.common import brake

    backend = FakeBackend(images={2: (status, b"<html>error</html>")})
    code, out = _fetch(ws, backend)
    assert code == 1 and f"HTTP {status}" in out["error"] and "view 2" in out["error"]
    assert out["copied"] == [1] and out["missing"] == [2, 3] and len(_fetched(backend)) == 3
    assert not brake.stopped_until("archivesenligne1.archives-isere.fr") and _queue()["queue"] == []


def test_a_404_view_is_missing_and_the_batch_goes_on(ws):
    code, out = _fetch(ws, FakeBackend(images={2: (404, b"<html>not found</html>")}))
    assert code == 1 and out == {"copied": [1, 3], "missing": [2]}


def test_a_non_2xx_image_list_is_not_used_even_when_it_parses(ws):
    body = json.dumps({"medias": [{"sources": [{"src": "/img/1"}]}]}).encode()
    backend = InfosAnswer(500, body, "application/json")
    code, out = _fetch(ws, backend, views=(1,))
    assert code == 1 and "HTTP 500" in out["error"] and _fetched(backend) == [INFOS]


# --- passing the JavaScript check with the user's yes (--load-check) ---------------------------------------------------

LISTED = {"title": "", "text": '{"id": 82646, "medias": [{"sources": [{"src": "/img/1"}, {"src": "/img/2"}]}]}'}
CHECKED = {"title": "", "text": ""}   # the check page shows nothing: a script, and a noscript line


class CheckBackend(FakeBackend):
    """Answers the image list with the check until its address is loaded as a page, then as `loaded` says."""

    def __init__(self, loaded=LISTED, loaded_url="https://archivesenligne1.archives-isere.fr" + INFOS, clears=True, **kw):
        super().__init__(**kw)
        self.loaded, self.loaded_url, self.clears, self.passed, self.tabs, self.closed = (
            loaded, loaded_url, clears, False, 0, [])

    def open(self, url):
        self.calls.append(("open", url))
        self.tabs += 1
        if url.endswith(INFOS) and "#" not in url:
            self.passed = self.clears
            page = self._page(self.loaded, self.loaded_url)
        else:
            page = self._page(self.opened, self.url)
        return dict(page, tab=f"T{self.tabs}")

    def fetch(self, tab, path, origin):
        assert tab == f"T{self.tabs}" and tab not in self.closed
        if path == INFOS and not self.passed:
            self.calls.append(("fetch", path))
            return {"status": 200, "type": "text/html", "body": _js_check(INFOS)}
        return super().fetch(tab, path, origin)

    def close(self, tab):
        super().close(tab)
        self.closed.append(tab)


def _opens(backend):
    return [c[1] for c in backend.calls if c[0] == "open"]


def _allow_check(ws, record=True):
    from engine.adapters.common import page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "load_check": "ask", "gate_click": "ask"})
    if record:
        assert page_reader.load_check(str(ws), VIEWER, allow=True, hours=2, reason="user answered: load it")[0] == 0


def _load(ws, backend, views=(1, 2, 3), flag=True, click=False, **kw):
    from engine.adapters.fr import arko

    return arko.fetch_views(str(ws), VIEWER, list(views), str(ws / "scans"), _ticket(len(views)), delay=6.0,
                            load_check=flag, click_gate=click, backend=backend, sleep=lambda s: None, **kw)


def _clean(backend):
    """Every tab is closed once and the ticket is back."""
    assert sorted(backend.closed) == [f"T{n + 1}" for n in range(backend.tabs)] and _queue()["queue"] == []


def test_the_check_is_loaded_once_with_flag_and_allowance_and_the_views_follow(ws, monkeypatch):
    from engine.adapters.common import brake

    _allow_check(ws)
    turns, real = [], brake.wait_turn
    monkeypatch.setattr(brake, "wait_turn", lambda h, image=None: (turns.append(image), real(h, image))[1])
    backend = CheckBackend()
    code, out = _load(ws, backend)
    assert code == 0 and out == {"copied": [1, 2, 3], "missing": []}
    assert _opens(backend)[1:] == ["https://archivesenligne1.archives-isere.fr" + INFOS]
    assert _fetched(backend).count(INFOS) == 2 and not [c for c in backend.calls if c[0] == "click"]
    assert turns == [False, False, True, True, True]   # the load and the second list request take their own turns
    _clean(backend)


def test_no_check_means_no_load_even_with_flag_and_allowance(ws):
    _allow_check(ws)
    backend = CheckBackend()
    backend.passed = True
    assert _load(ws, backend)[0] == 0 and len(_opens(backend)) == 1


@pytest.mark.parametrize("case", ["no_flag", "no_allowance", "click_allowance_only", "no_setting"])
def test_the_check_is_not_loaded_without_both_flag_and_allowance(ws, case):
    from engine.adapters.common import page_reader

    _allow_check(ws, record=case in ("no_flag", "no_setting"))
    if case == "click_allowance_only":
        assert page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: click")[0] == 0
    if case == "no_setting":
        _project(ws, {k: v for k, v in json.loads((ws / "project.json").read_text()).items() if k != "load_check"})
    backend = CheckBackend()
    code, out = _load(ws, backend, flag=case != "no_flag", click=True)
    assert code == 4 and "Nothing was passed" in out["error"] and len(_opens(backend)) == 1
    assert "--load-check" in out["error"]
    assert "load_check" in out["error"] if case == "no_setting" else "engine page load-check" in out["error"]
    _clean(backend)


def test_a_load_check_allowance_does_not_open_the_click_gate(ws):
    _allow_check(ws)
    backend = CheckBackend(opened=GATE)
    code, _ = _load(ws, backend, click=True)
    assert code == 4 and not [c for c in backend.calls if c[0] == "click"] and len(_opens(backend)) == 1


CAPTCHA = {"title": "Just a moment...", "text": "Verify you are human"}


@pytest.mark.parametrize("case", ["still_checked", "gate", "captcha", "other_host", "other_page", "comes_back"])
def test_anything_but_the_image_list_after_the_load_exits_4(ws, case):
    from engine.adapters.common import brake

    _allow_check(ws)
    _allow(ws)   # a click allowance and --click-gate change nothing here
    _project(ws, {**json.loads((ws / "project.json").read_text()), "load_check": "ask"})
    backend = {
        "still_checked": CheckBackend(loaded=CHECKED, clears=False),
        "gate": CheckBackend(loaded=GATE),
        "captcha": CheckBackend(loaded=CAPTCHA),
        "other_host": CheckBackend(loaded_url="https://elsewhere.example/x"),
        "other_page": CheckBackend(loaded=PORTAL),
        "comes_back": CheckBackend(clears=False),
    }[case]
    code, out = _load(ws, backend, click=True)
    assert code == 4 and out["error"] and not (ws / "scans").exists()
    assert len(_opens(backend)) == 2 and not [c for c in backend.calls if c[0] == "click"]
    assert _fetched(backend) == [INFOS] * (2 if case == "comes_back" else 1)
    assert not brake.stopped_until("archivesenligne1.archives-isere.fr")
    _clean(backend)


def test_a_block_page_after_the_load_records_a_stop(ws):
    from engine.adapters.common import brake

    _allow_check(ws)
    backend = CheckBackend(loaded=BLOCK)
    code, _ = _load(ws, backend)
    assert code == 3 and brake.stopped_until("archivesenligne1.archives-isere.fr") and _fetched(backend) == [INFOS]
    _clean(backend)


def test_the_check_coming_back_during_the_views_is_not_loaded_again(ws):
    _allow_check(ws)
    backend = CheckBackend(images={2: (200, _js_check("/img/2/full/full/0/default.jpg"))})
    code, out = _load(ws, backend)
    assert code == 4 and out["copied"] == [1] and out["missing"] == [2, 3] and len(_opens(backend)) == 2
    assert "not loaded" in out["error"]
    _clean(backend)


@pytest.mark.parametrize("how", ["stopped", "lease", "allowance"])
def test_nothing_is_loaded_when_the_wait_for_the_turn_ends_the_right_to(ws, monkeypatch, how):
    from engine.adapters.common import brake, page_reader

    _allow_check(ws)

    def turn(host, image=None):
        if how == "stopped":
            raise brake.Stopped(3)
        if how == "allowance":
            page_reader.load_check(str(ws), VIEWER, clear=True)
            return
        path = brake._state_path("arkotheque")
        st = json.loads(Path(path).read_text(encoding="utf-8"))
        st["queue"] = []
        Path(path).write_text(json.dumps(st), encoding="utf-8")

    monkeypatch.setattr(brake, "wait_turn", turn)
    backend = CheckBackend()
    code, _ = _load(ws, backend)
    assert code == {"stopped": 3, "lease": 1, "allowance": 4}[how] and len(_opens(backend)) == 1
    _clean(backend)


def test_a_browser_failure_during_the_load_closes_everything(ws):
    _allow_check(ws)

    class LoadFails(CheckBackend):
        def open(self, url):
            if self.tabs:
                raise self.wb.BrowserError("gone")
            return super().open(url)

    backend = LoadFails()
    assert _load(ws, backend)[0] == 1
    _clean(backend)
