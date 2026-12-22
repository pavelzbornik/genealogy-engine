"""The local connector end to end: MCP over stdio, the person's screens, and a local test host. Invented data."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import publication_fixture as pf  # noqa: E402
from engine.core.publication_mcp import Connector  # noqa: E402
from publication_test_host import LocalHost  # noqa: E402


@pytest.fixture(autouse=True)
def decoder(monkeypatch):
    """Stands in for Pillow, which the gate does not install: the size comes from the JPEG header."""
    from engine.core import gedcom_package as gp
    monkeypatch.setattr(gp, "_pillow_decoder", lambda: (lambda path: ("jpeg", *gp._jpeg_size_file(path))))


@pytest.fixture
def host():
    h = LocalHost()
    yield h
    h.stop()


class Person:
    """Plays the person at the browser: signs in, picks the file, and answers the selection screen."""

    def __init__(self, upload: bytes = b"", answer: str = "send"):
        self.upload, self.answer, self.seen_digest = upload, answer, None
        self.threads = []

    def __call__(self, url: str) -> None:
        if "/authorize" in url:
            urllib.request.urlopen(url, timeout=10).read()
            return
        thread = threading.Thread(target=self._act, args=(url,), daemon=True)
        thread.start()
        self.threads.append(thread)

    def _post(self, url: str, path: str, data: bytes, headers=None) -> None:
        parts = urllib.parse.urlsplit(url)
        target = f"{parts.scheme}://{parts.netloc}/{path}?{parts.query}"
        try:
            urllib.request.urlopen(urllib.request.Request(target, data=data, method="POST", headers=headers or {}),
                                   timeout=30).read()
        except OSError:
            if path == "prepare":
                raise          # after a decision the page closes, so following its redirect may find it gone

    def _act(self, url: str) -> None:
        page = urllib.request.urlopen(url, timeout=30).read().decode()
        if "Choose the family tree" in page:
            return self._post(url, "upload", self.upload, {"X-File-Name": "family.zip"})
        form = urllib.parse.urlencode({"focus": "@F1@", "chapter": "0", "right:media/brockmere.jpg": "withheld",
                                       "right:media/tom-1950.jpg": "permitted"}).encode()
        self._post(url, "prepare", form)
        page = urllib.request.urlopen(url, timeout=30).read().decode()
        self.seen_digest = page.split("SHA-256 <code>")[1].split("</code>")[0]
        if self.answer == "send":
            self._post(url, "send", urllib.parse.urlencode({"sha256": self.seen_digest}).encode())
        else:
            self._post(url, "decline", b"")


def _rpc(connector: Connector, calls):
    lines = [json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                         "params": {"protocolVersion": "2025-06-18"}}),
             json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})]
    lines += [json.dumps({"jsonrpc": "2.0", "id": i + 1, "method": "tools/call",
                          "params": {"name": name, "arguments": args}}) for i, (name, args) in enumerate(calls)]
    out = io.StringIO()
    connector.serve(io.StringIO("\n".join(lines) + "\n"), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _call(connector: Connector, name: str, args: dict) -> dict:
    return connector.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": name, "arguments": args}})


def _connector(host, tmp_path, person, **kw):
    log = io.StringIO()
    return Connector(host.url(), open_url=person, store_dir=tmp_path / "tokens", wait_seconds=20, log=log, **kw), log


def test_tools_are_listed_and_unknown_methods_refused(host, tmp_path):
    connector, _ = _connector(host, tmp_path, Person())
    out = io.StringIO()
    connector.serve(io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
                                + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "nope"}) + "\nnot json\n"), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [t["name"] for t in replies[0]["result"]["tools"]] == ["choose_input", "describe_input", "select_and_send"]
    assert replies[1]["error"]["code"] == -32601 and replies[2]["error"]["code"] == -32700


def test_a_stdio_session_initialises_and_answers_a_tool_call(host, tmp_path):
    connector, _ = _connector(host, tmp_path, Person())
    replies = _rpc(connector, [("describe_input", {"input_handle": "in_unknown"})])
    assert replies[0]["result"]["capabilities"] == {"tools": {}}
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert len(replies) == 2                              # the notification gets no reply
    assert replies[1]["result"]["structuredContent"] == {"result": "failed", "reason": "unknown_input"}
    assert replies[1]["result"]["isError"] is True


def test_a_confirmed_selection_reaches_the_draft_with_the_digest_shown(host, tmp_path):
    package = pf.build(tmp_path, "publication_zip")
    person = Person(upload=package.read_bytes())
    connector, log = _connector(host, tmp_path, person)
    draft = host.create_draft()
    handle = _call(connector, "choose_input", {})["result"]["structuredContent"]["input_handle"]
    described = _call(connector, "describe_input", {"input_handle": handle})["result"]["structuredContent"]
    assert described["media"] == {"permitted": 1, "review_required": 1, "withheld": 0}
    before = [r for r in host.requests if r["method"] in ("PUT",) or r["path"].endswith(("/confirm", "/slot"))]
    assert before == []                                   # nothing about the family reached the host yet
    result = connector.select_and_send(draft, handle)
    assert result == {"result": "sent", "status": "processing"}
    assert hashlib.sha256(host.received[draft]).hexdigest() == person.seen_digest
    assert host.drafts[draft]["summary"] == {"chapters": 1, "media": 1}     # counts only, for the host's review page
    assert len(host.drafts) == 1 and len([r for r in host.requests if r["method"] == "PUT"]) == 1


def test_declining_sends_no_family_data_and_asks_for_no_slot(host, tmp_path):
    person = Person(upload=pf.build(tmp_path, "publication_zip").read_bytes(), answer="decline")
    connector, _ = _connector(host, tmp_path, person)
    draft = host.create_draft()
    handle = connector.choose_input()["input_handle"]
    assert connector.select_and_send(draft, handle) == {"result": "declined", "status": "awaiting_confirmation"}
    assert not host.slots and not host.received
    assert not [r for r in host.requests if r["path"].endswith(("/confirm", "/slot")) or r["method"] == "PUT"]


def test_a_lost_upload_response_ends_with_one_draft_and_no_reused_slot(host, tmp_path):
    person = Person(upload=pf.build(tmp_path, "publication_zip").read_bytes())
    connector, _ = _connector(host, tmp_path, person)
    draft = host.create_draft()
    handle = connector.choose_input()["input_handle"]
    host.drop_put_responses = 1
    assert connector.select_and_send(draft, handle) == {"result": "sent", "status": "processing"}
    assert len(host.drafts) == 1 and len(host.slots) == 1


def test_a_workspace_is_used_as_it_is_without_a_picker(host, tmp_path):
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="t", name="Test", locale="en", build_db=False, merge_drivers=False)
    import_gedcom_to_workspace(str(pf.build(tmp_path, "gedcom")), str(ws))
    opened = []
    connector, _ = _connector(host, tmp_path, opened.append, workspace=ws)
    result = connector.choose_input()
    assert result["result"] == "chosen" and result["kind"] == "workspace" and opened == []


def test_a_bad_draft_id_or_handle_is_refused_by_code(host, tmp_path):
    connector, _ = _connector(host, tmp_path, Person())
    assert connector.select_and_send("../x", "in_0")["reason"] == "unknown_input"
    connector.handles["in_1"] = {"source": {}, "work": tmp_path}
    assert connector.select_and_send("../x", "in_1")["reason"] == "draft_id_invalid"


def test_nothing_the_agent_sees_names_a_person_file_path_url_or_token(host, tmp_path):
    package = pf.build(tmp_path, "publication_zip")
    person = Person(upload=package.read_bytes())
    connector, log = _connector(host, tmp_path, person)
    draft = host.create_draft()
    host.drop_put_responses = 1
    replies = [_call(connector, "choose_input", {})]
    handle = replies[0]["result"]["structuredContent"]["input_handle"]
    replies.append(_call(connector, "describe_input", {"input_handle": handle}))
    replies.append(_call(connector, "select_and_send", {"draft_id": draft, "input_handle": handle}))
    connector2_replies = replies
    seen = json.dumps(replies) + log.getvalue()
    names = [n for n in pf.PEOPLE.values()] + [n.split()[0] for n in pf.PEOPLE.values()]
    forbidden = ["brockmere", "tom-1950", "wedding", "family.ged", ".jpg", "publication.json", str(tmp_path),
                 "/upload/", "127.0.0.1", "http", "?t="] + list(host.tokens) + list(host.slots)
    assert connector2_replies[-1]["result"]["structuredContent"]["result"] == "sent"
    import re
    # Names as whole words: random hex ids can spell "ada" inside a longer run of digits and letters.
    leaks = [n for n in names if re.search(rf"(?<![0-9a-z]){re.escape(n.lower())}(?![0-9a-z])", seen.lower())]
    leaks += [f for f in forbidden if f and f.lower() in seen.lower()]
    assert leaks == []
    assert not re.search(r"(?<![0-9a-z])ada(?![0-9a-z])", "in_3ada9f d_00ada1")       # the false positive is gone


def test_the_cli_starts_the_connector_on_stdio_and_needs_a_host(monkeypatch, capsys, tmp_path):
    from engine.__main__ import main
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        main(["publish", "mcp"])
    assert "--host" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"))
    assert main(["publish", "mcp", "--host", "https://host.invalid"]) == 0
    reply = json.loads(capsys.readouterr().out.splitlines()[0])
    assert len(reply["result"]["tools"]) == 3


# review round 1 --------------------------------------------------------------------------------------------------

def test_malformed_requests_get_protocol_errors_and_the_server_keeps_going(host, tmp_path):
    connector, _ = _connector(host, tmp_path, Person())
    out = io.StringIO()
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": ["x"]}},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "describe_input", "arguments": 5}},
             {"jsonrpc": "2.0", "id": 4, "method": "ping"}]
    connector.serve(io.StringIO("".join(json.dumps(l) + "\n" for l in lines)), out)
    replies = {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}
    assert replies[1]["error"]["code"] == -32602 and replies[2]["error"]["code"] == -32602
    assert replies[3]["error"]["code"] == -32602 and replies[4]["result"] == {}


def test_a_ping_is_answered_while_the_person_is_still_choosing(host, tmp_path):
    import os
    import time
    connector, _ = _connector(host, tmp_path, lambda url: None)       # the person never answers
    connector.wait_seconds = 3
    r, w = os.pipe()
    out = io.StringIO()
    reader = os.fdopen(r, "r")
    thread = threading.Thread(target=connector.serve, args=(reader, out), daemon=True)
    thread.start()
    with os.fdopen(w, "w") as writer:
        writer.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "choose_input", "arguments": {}}}) + "\n")
        writer.flush()
        writer.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n")
        writer.flush()
        deadline = time.time() + 2
        while '"id": 2' not in out.getvalue() and time.time() < deadline:
            time.sleep(0.05)
        assert '"id": 2' in out.getvalue() and '"id": 1' not in out.getvalue()
    thread.join(10)
    reader.close()
    replies = {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}
    assert replies[1]["result"]["structuredContent"] == {"result": "no_input"}


def test_an_input_that_fails_to_open_leaves_no_temporary_folder(host, tmp_path, monkeypatch):
    import engine.core.publication_mcp as mcp
    made = []

    def workdir():
        d = tmp_path / f"w{len(made)}"
        d.mkdir()
        made.append(d)
        return d

    def broken(path, work):
        raise RuntimeError("boom")
    monkeypatch.setattr(mcp, "new_workdir", workdir)
    monkeypatch.setattr(mcp, "open_source", broken)
    connector, _ = _connector(host, tmp_path, Person(), workspace=tmp_path)
    reply = _call(connector, "choose_input", {})
    assert reply["result"]["structuredContent"] == {"result": "failed", "reason": "internal_error"}
    assert made and not any(d.exists() for d in made)


# review round 2 --------------------------------------------------------------------------------------------------

class _Pipe:
    """A stdin the test feeds line by line, and closes to disconnect."""

    def __init__(self):
        import queue
        self.q = queue.Queue()

    def send(self, message):
        self.q.put(json.dumps(message) + "\n")

    def close(self):
        self.q.put(None)

    def __iter__(self):
        while True:
            line = self.q.get()
            if line is None:
                return
            yield line


def _wait_for(out, needle, seconds=5):
    import time
    deadline = time.time() + seconds
    while needle not in out.getvalue() and time.time() < deadline:
        time.sleep(0.05)
    return needle in out.getvalue()


def test_a_cancellation_stops_only_the_request_it_names(host, tmp_path):
    connector, _ = _connector(host, tmp_path, lambda url: None)        # the person never answers
    connector.wait_seconds = 30
    pipe, out = _Pipe(), io.StringIO()
    thread = threading.Thread(target=connector.serve, args=(pipe, out), daemon=True)
    thread.start()
    pipe.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "choose_input", "arguments": {}}})
    pipe.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 99}})
    assert not _wait_for(out, '"id": 1', 1.0)                          # another request's cancel left it running
    pipe.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
               "params": {"name": "describe_input", "arguments": {"input_handle": "in_x"}}})
    assert _wait_for(out, '"id": 2')
    pipe.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
    assert _wait_for(out, '"id": 1')
    pipe.close()
    thread.join(10)


def test_a_closed_output_pipe_prints_no_traceback(host, tmp_path, capfd):
    class Closed(io.StringIO):
        def write(self, text):
            raise BrokenPipeError(32, "Broken pipe")
    connector, _ = _connector(host, tmp_path, Person())
    pipe = _Pipe()
    pipe.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "describe_input", "arguments": {"input_handle": "in_x"}}})
    pipe.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    pipe.close()
    connector.serve(pipe, Closed())
    err = capfd.readouterr().err
    assert "Traceback" not in err and "BrokenPipe" not in err


def test_a_disconnect_during_an_unanswered_sign_in_ends_promptly(host, tmp_path):
    import time
    from engine.core.publication_selection import open_source
    connector, _ = _connector(host, tmp_path, lambda url: None)        # the sign-in page is never answered
    work = tmp_path / "input-work"
    source = open_source(pf.build(tmp_path, "gedcom"), work)
    connector.handles["in_1"] = {"source": source, "work": work}
    pipe, out = _Pipe(), io.StringIO()
    pipe.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "select_and_send", "arguments": {"draft_id": host.create_draft(),
                                                                   "input_handle": "in_1"}}})
    started = time.time()
    threading.Timer(0.5, pipe.close).start()
    connector.serve(pipe, out)
    assert time.time() - started < 10
    reply = json.loads(out.getvalue().splitlines()[0])
    assert reply["result"]["structuredContent"]["reason"] == "sign_in_cancelled"
    assert not work.exists()                                             # removed after the worker finished


def test_after_the_host_drops_the_session_the_next_send_signs_in_again(host, tmp_path):
    person = Person(upload=pf.build(tmp_path, "publication_zip").read_bytes())
    connector, _ = _connector(host, tmp_path, person)
    connector.client().sign_in(open_url=person, timeout=10)
    host.tokens.clear()                                   # revoked before its recorded expiry
    handle = connector.choose_input()["input_handle"]
    first = connector.select_and_send(host.create_draft(), handle)
    assert first["result"] == "sent", first                # signed in again through the browser, then sent
    assert sum(1 for r in host.requests if r["path"].startswith("/authorize")) == 2
