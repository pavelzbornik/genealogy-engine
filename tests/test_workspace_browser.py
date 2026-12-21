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


@pytest.mark.parametrize("endpoint", ["http://127.0.0.1:9222", "http://localhost:9222", "http://[::1]:9222"])
def test_settings_accept_a_loopback_cdp_endpoint(tmp_path, endpoint):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"],
                        "workspace_browser": {"backend": "cdp", "endpoint": endpoint}})
    cfg, _ = wb.settings(str(tmp_path))
    assert cfg == {"backend": "cdp", "endpoint": endpoint}


def test_settings_accept_ardia(tmp_path):
    from engine.adapters.common import workspace_browser as wb

    _project(tmp_path, {"optional_tools": ["workspace-browser"], "workspace_browser": {"backend": "ardia"}})
    assert wb.settings(str(tmp_path))[0] == {"backend": "ardia"}


def test_classify_gate_and_block():
    from engine.adapters.common import workspace_browser as wb

    assert wb.classify(GATE["title"], GATE["text"]) == {"gate": True, "blocked": False}
    assert wb.classify(BLOCK["title"], BLOCK["text"]) == {"gate": False, "blocked": True}
    assert wb.classify(PORTAL["title"], PORTAL["text"]) == {"gate": False, "blocked": False}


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
    res = wb.ArdiaBackend(binary="/opt/ardia", run=run, tmpdir=str(tmp_path)).fetch("T1", "/img/full/full/0/default.jpg")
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
    assert backend.click_gate("ABC123")["gate"] is False
    assert calls[0] == ["/opt/ardia", "browse", "tab", "ABC123", "--show"] and "--out" in calls[1]
    with pytest.raises(wb.BrowserError):
        backend.click_gate("x; rm -rf ~")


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
    assert backend.fetch("1", "/x.jpg")["body"] == b"\xff\xd8\xff\xe0"
    lines = [json.loads(x) for x in proc.stdin.getvalue().splitlines()]
    assert lines[0] == {"endpoint": "http://127.0.0.1:9222"}
    assert lines[1] == {"id": 1, "op": "open", "url": "https://a.fr/"}
    assert lines[2] == {"id": 2, "op": "fetch", "tab": "1", "path": "/x.jpg"}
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

class FakeBackend:
    def __init__(self, opened=PORTAL, after_click=PORTAL, images=None, infos_status=200):
        from engine.adapters.common import workspace_browser as wb

        self.wb, self.opened, self.after_click = wb, opened, after_click
        self.images = images or {}
        self.infos_status = infos_status
        self.calls = []

    def _page(self, p):
        return dict(p, tab="T", url="u", **self.wb.classify(p["title"], p["text"]))

    def open(self, url):
        self.calls.append(("open", url))
        return self._page(self.opened)

    def click_gate(self, tab):
        self.calls.append(("click", tab))
        return self._page(self.after_click)

    def fetch(self, tab, path):
        self.calls.append(("fetch", path))
        if path == INFOS:
            body = json.dumps({"medias": [{"sources": [{"src": f"/img/{n}"} for n in range(1, 6)]}]}).encode()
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


def _fetch(ws, backend, views=(1, 2, 3), ticket=None, sleeps=None, turns=None, monkeypatch=None):
    from engine.adapters.fr import arko

    if monkeypatch is not None and turns is not None:
        from engine.adapters.common import brake
        real = brake.wait_turn
        monkeypatch.setattr(brake, "wait_turn", lambda h, image=None: (turns.append((h, image)), real(h, image))[1])
    return arko.fetch_views(str(ws), VIEWER, list(views), str(ws / "scans"), ticket or _ticket(len(views)),
                            delay=6.0, backend=backend, sleep=(sleeps.append if sleeps is not None else lambda s: None))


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
    code, out = _fetch(ws, backend)
    assert code == 0 and [c for c in backend.calls if c[0] == "click"] == [("click", "T")]


def test_gate_still_up_after_the_click_exits_4(ws):
    from engine.adapters.common import page_reader

    _project(ws, {**json.loads((ws / "project.json").read_text()), "gate_click": "ask"})
    page_reader.gate(str(ws), VIEWER, allow=True, hours=2, reason="user answered: yes")
    backend = FakeBackend(opened=GATE, after_click=GATE)
    code, out = _fetch(ws, backend)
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
    code, out = _fetch(ws, backend)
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
