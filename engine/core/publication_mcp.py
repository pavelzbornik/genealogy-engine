"""The local connector: an MCP server over stdio (`python -m engine publish mcp --host <url>`).

Tools: choose_input, describe_input and select_and_send. The person fixes the destination host in the client's
configuration, so the model never picks it. Everything the agent sees (tool arguments, results and the connector's
log lines on stderr) is counts, reason codes, opaque handles and statuses: never a name, file name, path, file
content, upload URL or token. Names and files appear only on pages served on this computer. Only the person's click
on the selection screen confirms a transfer; no tool argument can. The connector never shares, invites, orders or
pays. Standard library only.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Dict, Optional, TextIO

from .publication_selection import SelectionScreen, counts, new_workdir, open_source
from .publication_server import PAGE_CSS
from .publication_upload import HostClient, QuietServer, UploadError, send_selection

PROTOCOL = "2025-06-18"
DRAFT_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
TOOLS = [
    {"name": "choose_input",
     "description": "Let the person choose the family tree to send: an engine workspace (used as it is) or a GEDCOM or "
                    "ZIP they pick on their own screen. Returns an opaque input_handle; no file name or path.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "describe_input",
     "description": "Counts for a chosen input: people, families, chapters, pictures by rights, and whether a focus "
                    "can be chosen. No names.",
     "inputSchema": {"type": "object", "properties": {"input_handle": {"type": "string"}},
                     "required": ["input_handle"], "additionalProperties": False}},
    {"name": "select_and_send",
     "description": "Show the person the selection screen for a host draft. They choose what to send and press Send "
                    "themselves; you cannot confirm. Returns sent, declined or failed with a reason code and the "
                    "draft status.",
     "inputSchema": {"type": "object", "properties": {"draft_id": {"type": "string"},
                                                      "input_handle": {"type": "string"}},
                     "required": ["draft_id", "input_handle"], "additionalProperties": False}},
]


class _Picker:
    """A page on 127.0.0.1 where the person picks a GEDCOM or ZIP; the browser posts the file's bytes here."""

    def __init__(self, work: Path):
        self.work, self.token, self.path = work, secrets.token_urlsafe(16), None
        self.done = threading.Event()
        picker = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _ok(self) -> bool:
                if urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("t", [""])[0] != picker.token:
                    self.send_error(403)
                    return False
                return True

            def _send(self, code: int, body: bytes, kind: str = "text/html; charset=utf-8") -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self._ok():
                    self._send(200, (
                        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
                        "content='width=device-width,initial-scale=1'><title>Choose the family tree</title>"
                        f"<style>{PAGE_CSS}</style></head><body><main><h1>Choose the family tree</h1>"
                        "<div class='card'><p>Pick the GEDCOM file or the ZIP your genealogy program exported. It "
                        "stays on this computer until you choose what to send.</p>"
                        "<input type='file' id='f' accept='.ged,.zip'><p><button class='primary' id='go'>Use this "
                        "file</button></p><p class='facts' id='s'></p></div></main><script>"
                        "document.getElementById('go').onclick=async()=>{const f=document.getElementById('f').files[0];"
                        "if(!f)return;const r=await fetch('upload'+location.search,{method:'POST',body:f,headers:"
                        "{'X-File-Name':encodeURIComponent(f.name)}});document.getElementById('s').textContent="
                        "r.ok?'Done. You can close this tab.':'This file cannot be used.';};</script></body></html>"
                    ).encode())

            def do_POST(self) -> None:  # noqa: N802
                if not self._ok() or picker.done.is_set():
                    return
                data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                suffix = ".zip" if data[:4] == b"PK\x03\x04" else ".ged"
                target = picker.work / f"input{suffix}"
                target.write_bytes(data)
                picker.path = target
                picker.done.set()
                self._send(200, b"ok", "text/plain")

        self.httpd = QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/?t={self.token}"

    def wait(self, timeout: float, cancelled: Any) -> None:
        deadline = time.monotonic() + timeout
        while not self.done.wait(0.2):
            if time.monotonic() >= deadline or cancelled.is_set():
                return

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class _Stop:
    """Set when any of its events is: the request's own cancellation, or the client disconnecting."""

    def __init__(self, *events: threading.Event):
        self.events = events

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


class Connector:
    def __init__(self, host: str, *, workspace: Optional[Path] = None, open_url: Callable[[str], Any] = webbrowser.open,
                 store_dir: Optional[Path] = None, wait_seconds: float = 900, log: Optional[TextIO] = None):
        self.host, self.workspace, self.open_url = host, workspace, open_url
        self.store_dir, self.wait_seconds, self.log = store_dir, wait_seconds, log or sys.stderr
        self.handles: Dict[str, Dict[str, Any]] = {}
        self._client: Optional[HostClient] = None
        self.disconnected = threading.Event()          # the client is gone: every wait ends
        self._cancels: Dict[Any, threading.Event] = {}  # one per running tool call, by request id
        self._out_lock = threading.Lock()
        self._writable = True

    def _note(self, event: str, **codes: Any) -> None:
        """One log line on stderr: an event name and codes or counts only."""
        self.log.write(json.dumps({"event": event, **codes}) + "\n")
        self.log.flush()

    def client(self) -> HostClient:
        if self._client is None:
            self._client = HostClient(self.host, store_dir=self.store_dir)
        return self._client

    # --- tools -------------------------------------------------------------------------------------------------

    def choose_input(self, stop: Optional[_Stop] = None) -> Dict[str, Any]:
        stop = stop or _Stop(self.disconnected)
        work = new_workdir()
        if self.workspace is not None:
            path: Optional[Path] = self.workspace
        else:
            picker = _Picker(work)
            try:
                self.open_url(picker.url)
                picker.wait(self.wait_seconds, stop)
                path = picker.path if picker.done.is_set() else None
            finally:
                picker.stop()
            if path is None:
                shutil.rmtree(work, ignore_errors=True)
                self._note("choose_input", result="no_input")
                return {"result": "no_input"}
        try:
            source = open_source(path, work)
        except Exception:
            shutil.rmtree(work, ignore_errors=True)
            raise
        if source.get("refused"):
            shutil.rmtree(work, ignore_errors=True)
            self._note("choose_input", result="refused", reasons=source["refused"])
            return {"result": "refused", "reasons": source["refused"]}
        handle = "in_" + secrets.token_hex(8)
        self.handles[handle] = {"source": source, "work": work}
        self._note("choose_input", result="chosen", kind=source["kind"])
        return {"result": "chosen", "input_handle": handle, "kind": source["kind"]}

    def describe_input(self, input_handle: str) -> Dict[str, Any]:
        entry = self.handles.get(input_handle)
        if entry is None:
            return {"result": "failed", "reason": "unknown_input"}
        return {"result": "described", **counts(entry["source"])}

    def select_and_send(self, draft_id: str, input_handle: str, stop: Optional[_Stop] = None) -> Dict[str, Any]:
        stop = stop or _Stop(self.disconnected)
        entry = self.handles.get(input_handle)
        if entry is None:
            return {"result": "failed", "reason": "unknown_input", "status": "unknown"}
        if not isinstance(draft_id, str) or not DRAFT_ID.match(draft_id):
            return {"result": "failed", "reason": "draft_id_invalid", "status": "unknown"}
        try:
            client = self.client()
            if not client.signed_in():
                client.sign_in(open_url=self.open_url, cancelled=stop)
            try:
                status = client.status(draft_id)
            except UploadError as exc:
                if exc.code != "sign_in_required":   # the host dropped the session early: sign in once more
                    raise
                client.sign_in(open_url=self.open_url, cancelled=stop)
                status = client.status(draft_id)
        except UploadError as exc:
            self._note("select_and_send", result="failed", reason=exc.code)
            return {"result": "failed", "reason": exc.code, "status": "unknown"}
        if status != "awaiting_confirmation":
            return {"result": "failed", "reason": "draft_not_awaiting_confirmation", "status": status}
        if stop.is_set():
            return {"result": "failed", "reason": "cancelled", "status": status}
        screen = SelectionScreen(entry["source"], urllib.parse.urlsplit(client.host).netloc, draft_id,
                                 entry["work"] / f"screen-{secrets.token_hex(4)}")
        try:
            self.open_url(screen.url)
            outcome = screen.wait(self.wait_seconds, stop)
        finally:
            screen.stop()
        if outcome["decision"] != "send":
            self._note("select_and_send", result="declined")
            return {"result": "declined", "status": client.status(draft_id) if client.signed_in() else "unknown"}
        chosen = counts(entry["source"], outcome["choices"])
        summary = {"chapters": chosen["chapters"], "media": chosen["media"]["permitted"]
                   + chosen["media"]["review_required"]}
        result = send_selection(client, draft_id, outcome["data"], outcome["prepared"]["sha256"], summary=summary)
        self._note("select_and_send", **{k: v for k, v in result.items() if k in ("result", "reason", "status")})
        return result

    def close(self) -> None:
        for entry in self.handles.values():
            shutil.rmtree(entry["work"], ignore_errors=True)
        self.handles.clear()

    # --- JSON-RPC ----------------------------------------------------------------------------------------------

    def handle(self, message: Dict[str, Any], stop: Optional[_Stop] = None) -> Optional[Dict[str, Any]]:
        method, mid = message.get("method"), message.get("id")
        if method == "notifications/cancelled":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            event = self._cancels.get(params.get("requestId")) if isinstance(params.get("requestId"), (str, int)) \
                else None
            if event is not None:
                event.set()
            return None
        if mid is None:                                       # a notification: nothing to answer
            return None

        def error(code: int, text: str) -> Dict[str, Any]:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}
        if method == "initialize":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            version = params.get("protocolVersion")
            result: Any = {"protocolVersion": version if isinstance(version, str) else PROTOCOL,
                           "capabilities": {"tools": {}},
                           "serverInfo": {"name": "genealogy-engine-publish", "version": "1"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = message.get("params")
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return error(-32602, "invalid_params")
            name, args = params["name"], params.get("arguments", {})
            if not isinstance(args, dict):
                return error(-32602, "invalid_params")
            tools = {"choose_input": lambda: self.choose_input(stop),
                     "describe_input": lambda: self.describe_input(str(args.get("input_handle", ""))),
                     "select_and_send": lambda: self.select_and_send(args.get("draft_id"),
                                                                     str(args.get("input_handle", "")), stop)}
            if name not in tools:
                return error(-32602, "unknown_tool")
            try:
                data = tools[name]()
            except Exception as exc:  # report a code, never a message that could hold a path
                self._note(name, result="failed", reason=type(exc).__name__)
                data = {"result": "failed", "reason": "internal_error"}
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data,
                      "isError": data.get("result") == "failed"}
        else:
            return error(-32601, "method_not_found")
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _reply(self, stdout: TextIO, reply: Optional[Dict[str, Any]]) -> None:
        """Write one reply. If the client has closed its end, stop writing and end every wait quietly."""
        if reply is None:
            return
        with self._out_lock:
            if not self._writable:
                return
            try:
                stdout.write(json.dumps(reply) + "\n")
                stdout.flush()
            except (OSError, ValueError):
                self._writable = False
                self.disconnected.set()

    def _work(self, stdout: TextIO, message: Dict[str, Any], event: threading.Event) -> None:
        try:
            self._reply(stdout, self.handle(message, _Stop(event, self.disconnected)))
        finally:
            self._cancels.pop(message.get("id"), None)

    def serve(self, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> None:
        """Read requests until the client disconnects. Tool calls run on their own threads, so pings and
        cancellations are answered while a person is still choosing on their screen."""
        stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
        workers = []
        try:
            for line in stdin:
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    self._reply(stdout, {"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32700, "message": "parse_error"}})
                    continue
                if not isinstance(message, dict):
                    self._reply(stdout, {"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32600, "message": "invalid_request"}})
                    continue
                if message.get("method") == "tools/call" and message.get("id") is not None:
                    event = threading.Event()
                    if isinstance(message["id"], (str, int)):
                        self._cancels[message["id"]] = event
                    worker = threading.Thread(target=self._work, args=(stdout, message, event), daemon=True)
                    worker.start()
                    workers.append(worker)
                else:
                    self._reply(stdout, self.handle(message))
        finally:
            self.disconnected.set()                           # the client is gone: every wait ends
            for worker in workers:                            # their inputs are deleted only after they stop
                worker.join()
            self.close()
