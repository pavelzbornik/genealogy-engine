"""The private local proof page.

start_proof_server(out_dir) serves one publishing folder on 127.0.0.1, on a random port, behind a random token
that is part of every URL. The page shows the book the way others would receive it, the decisions still open with
the answers each allows, a free PDF download and Approve edition. It runs only while the command runs, serves only
the PDFs under proof/, and never sends anything anywhere. Standard library only.
"""
from __future__ import annotations

import html
import json
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

from .publication import CHOICES
from .publication_approval import answer, approval_status, approve, shared_files

ANSWER_LABELS = {"keep_hidden": "Keep hidden", "reviewed": "I have checked it", "acknowledged": "Noted",
                 "permit": "I may reproduce it", "leave_out": "Leave it out", "confirm": "Confirm"}

PAGE_CSS = """
:root { --bg:#F6F3EE; --surface:#FFFFFF; --ink:#1F1B18; --muted:#5E5650; --line:#DDD6CC; --act:#6E2A33; --ok:#3F5E3B; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }
main { max-width:1100px; margin:0 auto; padding:20px 16px 40px; }
header { display:flex; flex-wrap:wrap; align-items:flex-end; gap:12px; margin-bottom:14px; }
h1 { margin:0; font:600 26px/1.2 Georgia,"P052",serif; }
.sub { color:var(--muted); font-size:14px; }
.grow { flex:1; }
.card { background:var(--surface); border:1px solid var(--line); border-radius:10px; padding:16px; margin-bottom:16px; }
.book { width:100%; height:78vh; border:1px solid var(--line); border-radius:6px; background:#E9E4DC; }
.proof { display:grid; gap:16px; }
@media (min-width: 960px) { .proof { grid-template-columns: minmax(0, 1fr) 340px; align-items:start; }
  .side { position:sticky; top:16px; } }
.decision { border-top:1px solid var(--line); padding:12px 0; }
.decision:first-of-type { border-top:0; }
.decision p { margin:0 0 8px; }
button { font:600 15px/1 system-ui,sans-serif; padding:12px 16px; min-height:44px; border-radius:6px; cursor:pointer;
         border:1px solid var(--line); background:#fff; color:var(--ink); margin:0 8px 8px 0; }
button:focus-visible, a:focus-visible { outline:3px solid #2B5FA8; outline-offset:2px; }
button.primary { background:var(--act); border-color:var(--act); color:#fff; }
button[disabled] { background:#CFC7BB; border-color:#CFC7BB; color:#4A433D; cursor:not-allowed; }
a.pdf { color:var(--act); font-weight:600; }
.done { color:var(--ok); font-weight:600; }
.facts { color:var(--muted); font-size:14px; }
"""


def _page(out: Path, token: str) -> str:
    report = json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))
    status = approval_status(out)
    q = f"?t={token}"
    shared = (out / "proof" / "shared" / "book-interior.pdf").is_file()
    book = "proof/shared/book-interior.pdf" if shared else "proof/book-interior.pdf"
    title = html.escape(((report.get("settings") or {}).get("title") or
                         json.loads((out / "publish.json").read_text(encoding="utf-8")).get("settings", {}).get("title")
                         or "Family book"))
    layout = next((l for l in report.get("layouts", []) if l["id"] == "book"), {})
    pages = (layout.get("volumes") or [{}])[0].get("interior_pages")
    open_decisions = [d for d in report.get("decisions", []) if d["blocking"]]
    parts = [f"<header><div><h1>{title}</h1><div class='sub'>Private proof, only on this computer"
             f"{' · ' + str(pages) + ' pages' if pages else ''}</div></div><div class='grow'></div>"
             f"<a class='pdf' href='file/{book}{q}' download>Free PDF</a></header>"]
    viewer = (f"<div class='card'><object class='book' data='file/{book}{q}' type='application/pdf'>"
              f"<a class='pdf' href='file/{book}{q}'>Open the book</a></object>"
              + (f"<p><a class='pdf' href='file/proof/poster.pdf{q}'>Poster, 70 × 50 cm</a></p>"
                 if (out / "proof" / "poster.pdf").is_file() else "")
              + "".join(f"<p class='facts'>{html.escape(d['message'])}</p>" for d in report.get("decisions", [])
                        if not d["blocking"] and not d.get("answer"))
              + "</div>")
    side: list = []
    if status.get("valid"):
        side.append(f"<div class='card'><p class='done'>Approved on this device. Nothing uploaded.</p>"
                     f"<p class='facts'>Edition {status['edition_version']}. Sharing with family and ordering prints "
                     "are separate choices. To write the files for a printer and a family reading site on this "
                     "computer, run <code>publish package</code>.</p></div>")
    else:
        decisions = []
        for d in open_decisions:
            buttons = "".join(f'<button name="choice" value="{c}">{ANSWER_LABELS.get(c, c)}</button>'
                              for c in CHOICES.get(d["kind"], ()))
            form = (f"<form method='post' action='answer{q}'><input type='hidden' name='decision' "
                    f"value='{html.escape(d['id'])}'>{buttons}</form>") if buttons else \
                "<p class='facts'>This needs a change to the family tree before the book can be approved.</p>"
            decisions.append(f"<div class='decision'><p>{html.escape(d['message'])}</p>{form}</div>")
        hashes = html.escape(json.dumps(shared_files(report)))
        disabled = " disabled" if open_decisions else ""
        note = (f"{len(open_decisions)} question{'s' if len(open_decisions) != 1 else ''} left before approval."
                if open_decisions else "Approving fixes these exact files. It uploads nothing.")
        side.append(f"<div class='card'>{''.join(decisions)}<form method='post' action='approve{q}'>"
                     f"<input type='hidden' name='hashes' value='{hashes}'><p class='facts'>{note}</p>"
                     f"<button class='primary'{disabled}>Approve edition</button></form></div>")
    parts.append(f"<div class='proof'>{viewer}<div class='side'>{''.join(side)}</div></div>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{title}: private proof</title>"
            f"<style>{PAGE_CSS}</style></head><body><main>{''.join(parts)}</main></body></html>")


class _ProofServer:
    def __init__(self, out: Path):
        self.out, self.token = out, secrets.token_urlsafe(16)
        server_self = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:     # keep the terminal quiet
                return

            def _allowed(self) -> bool:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if query.get("t", [""])[0] != server_self.token:
                    self.send_error(403)
                    return False
                return True

            def _send(self, code: int, body: bytes, kind: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _back(self) -> None:
                self.send_response(303)
                self.send_header("Location", f"/?t={server_self.token}")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if not self._allowed():
                    return
                path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                if path == "/":
                    return self._send(200, _page(server_self.out, server_self.token).encode(), "text/html; charset=utf-8")
                if path.startswith("/file/"):
                    target = (server_self.out / path[len("/file/"):]).resolve()
                    proof = (server_self.out / "proof").resolve()
                    if proof in target.parents and target.suffix == ".pdf" and target.is_file():
                        return self._send(200, target.read_bytes(), "application/pdf")
                self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                if not self._allowed():
                    return
                length = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
                path = urllib.parse.urlsplit(self.path).path
                if path == "/answer":
                    try:
                        report = answer(server_self.out, form.get("decision", ""), form.get("choice", ""))
                    except ValueError as exc:
                        return self._send(400, str(exc).encode(), "text/plain; charset=utf-8")
                    if report.get("verdict") == "refused":
                        return self._send(409, report["refusals"][0]["message"].encode(), "text/plain; charset=utf-8")
                    return self._back()
                if path == "/approve":
                    report = json.loads((server_self.out / "proof" / "report.json").read_text(encoding="utf-8"))
                    shown = json.loads(form["hashes"]) if form.get("hashes") else shared_files(report)
                    result = approve(server_self.out, shown)
                    if not result["approved"]:
                        return self._send(409, result["reason"].encode(), "text/plain; charset=utf-8")
                    return self._back()
                self.send_error(404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/?t={self.token}"

    def endpoint(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{path}?t={self.token}"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def start_proof_server(out_dir: Any) -> _ProofServer:
    """Serve the private proof page for one publishing folder until stop() is called."""
    return _ProofServer(Path(out_dir))
