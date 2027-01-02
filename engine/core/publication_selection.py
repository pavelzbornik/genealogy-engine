"""The trusted selection screen of the local connector.

open_source(path) reads a GEDCOM, a ZIP or an engine workspace without changing it. SelectionScreen serves a page on
127.0.0.1, on a random port, behind a random token. There the person sees names and files, picks the focus, the
chapters and each picture's rights, and prepares the input ZIP: one GEDCOM, the chosen chapters and pictures, and a
publication.json holding those choices. The ZIP is checked with the same input checks as `publish` and its SHA-256
is shown with the destination host and draft. Only the person's "Send this selection" on that page confirms; a
tool call cannot. Declining deletes the ZIP. Standard library only.

A workspace sends its tree only, exported as GEDCOM; its stories and pictures are not sent yet. Use a publication
ZIP to send chapters and pictures.
"""
from __future__ import annotations

import hashlib
import html
import json
import secrets
import shutil
import tempfile
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, Optional

from .import_gedcom import parse_gedcom
from .publication_input import FORMAT, RIGHTS, VERSION
from .publication_server import PAGE_CSS
from .publication_upload import QuietServer

ZIP_DATE = (2000, 1, 1, 0, 0, 0)
RIGHT_LABELS = {"permitted": "I may reproduce it", "review_required": "Ask me again in the proof",
                "withheld": "Leave it out"}


def open_source(path: Any, work: Path) -> Dict[str, Any]:
    """The tree, its pictures and chapters, read into `work` (a temporary folder the caller owns)."""
    from .publication import inspect_input
    src = Path(path).resolve()
    summary = inspect_input(src)
    kind = summary["input"]["kind"]
    root = work / "source"
    root.mkdir(parents=True, exist_ok=True)
    manifest: Optional[Dict[str, Any]] = None
    if kind == "workspace":
        from .db import connect_db, default_db_path
        from .export_gedcom import export_gedcom
        from .gedcom_review import reviewed_codes
        from .publication_privacy import SharedEditionBlocked
        con = connect_db(default_db_path(str(src)), read_only=True)
        try:
            (root / "family.ged").write_text(export_gedcom(con, reviewed=lambda: reviewed_codes(src)), encoding="utf-8")
        except SharedEditionBlocked:  # the reason leaves out the ids: this answer goes to the host's agent
            return {"refused": ["withheld_name_in_text"], "kind": kind}
        finally:
            con.close()
        gedcom = "family.ged"
    elif kind == "gedcom":
        shutil.copyfile(src, root / "family.ged")
        gedcom = "family.ged"
    elif summary["verdict"] == "refused":
        return {"refused": [r.get("reason") for r in summary["refusals"]], "kind": kind}
    else:
        from .gedcom_package import open_package, resolve_path
        package = open_package(str(src), str(work / "unpacked"))
        root = Path(package.root)
        gedcom = Path(package.gedcom_path).relative_to(root).as_posix()
        if (root / "publication.json").is_file():
            manifest = _normalised(json.loads((root / "publication.json").read_text(encoding="utf-8")),
                                   lambda v: resolve_path(package, v, base="root").get("path") or v)
    parsed = parse_gedcom(str(root / gedcom))
    people = {f"@{pid}@": " ".join(f"{ind.get('given_name') or ''} {ind.get('surname') or ''}".split()) or f"@{pid}@"
              for pid, ind in parsed["individuals"].items()}
    families = {}
    for fid, fam in parsed["families"].items():
        names = [people.get(f"@{fam.get(k)}@", "") for k in ("husb", "wife") if fam.get(k)]
        families[f"@{fid}@"] = " & ".join(n for n in names if n) or f"@{fid}@"
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    media = [f for f in files if Path(f).suffix.lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".webp")]
    declared = {m["file"]: dict(m, rights=m.get("rights") if m.get("rights") in RIGHTS else "review_required")
                for m in (manifest or {}).get("media") or [] if isinstance(m, dict) and isinstance(m.get("file"), str)}
    return {"kind": kind, "root": root, "gedcom": gedcom, "people": people, "families": families,
            "chapters": [c for c in (manifest or {}).get("chapters") or [] if isinstance(c, dict)],
            "media": [declared.get(f) or {"file": f, "kind": "photo", "caption": "", "rights": "review_required"}
                      for f in media],
            "manifest": manifest or {}, "focus": (manifest or {}).get("focus")}


def _normalised(manifest: Any, resolve: Any) -> Dict[str, Any]:
    """The manifest with every path as the package reader resolves it, as the input checks see it."""
    if not isinstance(manifest, dict):
        return {}
    out = json.loads(json.dumps(manifest))

    def fix(value: Any) -> Any:
        return resolve(value) if isinstance(value, str) else value
    for m in out.get("media") or []:
        if isinstance(m, dict):
            m["file"] = fix(m.get("file"))
    for c in out.get("chapters") or []:
        if isinstance(c, dict):
            c["file"] = fix(c.get("file"))
            c["illustrations"] = [dict(i, file=fix(i.get("file"))) if isinstance(i, dict) else fix(i)
                                  for i in c.get("illustrations") or []]
    return out


def counts(source: Dict[str, Any], choices: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Non-identifying counts for the agent: people, families, chapters, pictures by rights."""
    if source.get("refused"):
        return {"refused": source["refused"]}
    rights = (choices or {}).get("rights") or {}
    by: Dict[str, int] = {r: 0 for r in RIGHTS}
    for m in source["media"]:
        by[rights.get(m["file"], m.get("rights", "review_required"))] += 1
    chapters = (choices or {}).get("chapters")
    return {"people": len(source["people"]), "families": len(source["families"]),
            "chapters": len(source["chapters"]) if chapters is None else len(chapters), "media": by,
            "focus_choosable": bool(source["families"] or source["people"])}


def build_zip(source: Dict[str, Any], choices: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    """Write the input ZIP for these choices and check it. Returns {path, sha256, verdict, refusals}."""
    from .publication import inspect_input
    focus = choices.get("focus")
    keep_chapters = [c for i, c in enumerate(source["chapters"]) if str(i) in set(choices.get("chapters") or [])]
    rights = choices.get("rights") or {}
    media = []
    for m in source["media"]:
        right = rights.get(m["file"], m.get("rights", "review_required"))
        if right in RIGHTS and right != "withheld":
            media.append(dict(m, rights=right))
    kept_media = {m["file"] for m in media}
    chapters = []
    for c in keep_chapters:
        c = dict(c)
        c["illustrations"] = [i for i in c.get("illustrations") or []
                              if (i.get("file") if isinstance(i, dict) else i) in kept_media]
        chapters.append(c)
    manifest = {k: v for k, v in source["manifest"].items() if k in ("language", "title", "example")}
    manifest.update({"format": FORMAT, "version": VERSION, "tree": source["gedcom"], "audience": "private-draft",
                     "chapters": chapters, "media": media})
    if isinstance(focus, str) and focus in source["families"]:
        manifest["focus"] = {"family": focus}
    elif isinstance(focus, str) and focus in source["people"]:
        manifest["focus"] = {"person": focus}
    names = [source["gedcom"]] + sorted(kept_media) + sorted({c["file"] for c in chapters})
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "selection.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            info = zipfile.ZipInfo(name, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, (source["root"] / name).read_bytes())
        info = zipfile.ZipInfo("publication.json", ZIP_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True))
    summary = inspect_input(path)
    return {"path": path, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size,
            "verdict": summary["verdict"], "refusals": summary["refusals"]}


def _page(screen: "SelectionScreen") -> str:
    s, q = screen.source, f"?t={screen.token}"
    choices, prepared = screen.choices, screen.prepared
    if screen.decision:
        text = ("Sent to the host's draft." if screen.decision == "send" else
                "Nothing was sent. The prepared file is deleted.")
        body = f"<div class='card'><p class='done'>{html.escape(text)}</p><p class='facts'>You can close this tab.</p></div>"
    else:
        focus = choices.get("focus") or (s.get("focus") or {}).get("family") or (s.get("focus") or {}).get("person")
        opts = "".join(f"<option value='{html.escape(k)}'{' selected' if k == focus else ''}>{html.escape(v)}</option>"
                       for k, v in list(s["families"].items()) + list(s["people"].items()))
        chapter_rows = "".join(
            f"<label><input type='checkbox' name='chapter' value='{i}'"
            f"{' checked' if choices.get('chapters') is None or str(i) in choices['chapters'] else ''}> "
            f"{html.escape(str(c.get('title') or c.get('file')))}</label><br>" for i, c in enumerate(s["chapters"]))
        media_rows = "".join(
            f"<p><span>{html.escape(m['file'])}</span><br><select name='right:{html.escape(m['file'])}'>"
            + "".join(f"<option value='{r}'{' selected' if (choices.get('rights') or {}).get(m['file'], m.get('rights') or 'review_required') == r else ''}>"
                      f"{RIGHT_LABELS[r]}</option>" for r in RIGHTS) + "</select></p>" for m in s["media"])
        form = (f"<form method='post' action='prepare{q}'><div class='card'><h2>Who the book is about</h2>"
                f"<select name='focus'><option value=''>Choose in the proof</option>{opts}</select></div>"
                + (f"<div class='card'><h2>Chapters</h2>{chapter_rows}</div>" if chapter_rows else "")
                + (f"<div class='card'><h2>Pictures</h2>{media_rows}</div>" if media_rows else "")
                + ("<p class='facts'>From a workspace only the tree is sent. Stories and pictures are not sent yet.</p>"
                   if s["kind"] == "workspace" else "")
                + "<button>Prepare this selection</button></form>")
        sent = ""
        if prepared:
            ok = prepared["verdict"] != "refused"
            problems = "".join(f"<li>{html.escape(r.get('message', r.get('reason', '')))}</li>"
                               for r in prepared["refusals"])
            sent = (f"<div class='card'><h2>Ready to send</h2><p class='facts'>To {html.escape(screen.destination)}, "
                    f"draft {html.escape(screen.draft_id)}. {prepared['bytes']:,} bytes.</p>"
                    f"<p class='facts'>SHA-256 <code>{prepared['sha256']}</code></p>"
                    + (f"<ul>{problems}</ul>" if problems else "")
                    + f"<form method='post' action='send{q}'><input type='hidden' name='sha256' value='{prepared['sha256']}'>"
                    f"<button class='primary'{'' if ok else ' disabled'}>Send this selection</button></form>"
                    f"<form method='post' action='decline{q}'><button>Do not send</button></form></div>")
        body = form + sent
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>Choose what to send</title><style>{PAGE_CSS}"
            f"h2{{font:600 18px/1.3 Georgia,serif;margin:0 0 10px}}select{{font:15px system-ui;padding:8px;max-width:100%}}"
            f"</style></head><body><main><header><div><h1>Choose what to send</h1><div class='sub'>Only on this "
            f"computer until you press Send.</div></div></header>{body}</main></body></html>")


class SelectionScreen:
    """The page for one selection. wait() returns {"decision": "send"|"declined"|"timeout", ...}."""

    def __init__(self, source: Dict[str, Any], destination: str, draft_id: str, work: Path):
        self.source, self.destination, self.draft_id, self.work = source, destination, draft_id, work
        self.token = secrets.token_urlsafe(16)
        self.choices: Dict[str, Any] = {}
        self.prepared: Optional[Dict[str, Any]] = None
        self.decision: Optional[str] = None
        self.data: Optional[bytes] = None          # the confirmed bytes, frozen when the person presses Send
        self.lock = threading.Lock()
        self._versions = 0
        self._building = 0                         # preparations still running; stop() waits for them
        self._idle = threading.Condition(self.lock)
        self._done = threading.Event()
        screen = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _allowed(self) -> bool:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if query.get("t", [""])[0] != screen.token:
                    self.send_error(403)
                    return False
                return True

            def _send(self, code: int, body: bytes) -> None:
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _back(self) -> None:
                self.send_response(303)
                self.send_header("Location", f"/?t={screen.token}")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if self._allowed() and urllib.parse.urlsplit(self.path).path == "/":
                    return self._send(200, _page(screen).encode())
                if not self.wfile.closed:
                    self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                if not self._allowed():
                    return
                length = int(self.headers.get("Content-Length") or 0)
                form = urllib.parse.parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                path = urllib.parse.urlsplit(self.path).path
                if path == "/prepare":
                    choices = {"focus": (form.get("focus") or [""])[0] or None,
                               "chapters": form.get("chapter", []),
                               "rights": {k[6:]: v[0] for k, v in form.items() if k.startswith("right:")}}
                    with screen.lock:
                        if screen.decision:
                            return self._back()
                        screen._versions += 1
                        generation = screen._versions
                        screen._discard()              # the previous selection is off offer until this one is built
                        screen.prepared = None
                        screen._building += 1
                    prepared = None
                    try:                               # built outside the lock: a decision never waits for it
                        prepared = build_zip(screen.source, choices, screen.work / f"selection-{generation}")
                    except Exception:                  # the page says so; no detail reaches any log
                        pass
                    with screen.lock:                  # publish only if nothing was decided or prepared since
                        screen._building -= 1
                        screen._idle.notify_all()
                        if prepared is None:
                            return self._send(500, b"This selection could not be prepared.")
                        if screen.decision or generation != screen._versions:
                            Path(prepared["path"]).unlink(missing_ok=True)
                            return self._back()
                        screen.choices, screen.prepared = choices, prepared
                    return self._back()
                with screen.lock:                      # one decision, once; nothing changes after it
                    if screen.decision:
                        return self._back()
                    if path == "/send":
                        prepared = screen.prepared
                        if not prepared or prepared["verdict"] == "refused" or \
                                (form.get("sha256") or [""])[0] != prepared["sha256"]:
                            return self._send(409, b"Prepare the selection again before sending.")
                        data = Path(prepared["path"]).read_bytes()
                        if hashlib.sha256(data).hexdigest() != prepared["sha256"]:
                            return self._send(409, b"Prepare the selection again before sending.")
                        screen.data = data
                        screen._decide("send")
                        return self._back()
                    if path == "/decline":
                        screen._decide("declined")
                        return self._back()
                self.send_error(404)

        self.httpd = QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def _discard(self) -> None:
        if self.prepared:
            Path(self.prepared["path"]).unlink(missing_ok=True)

    def _decide(self, decision: str) -> None:
        """Record the decision once. The prepared file goes; sent bytes live on only in self.data."""
        if self.decision:
            return
        self.decision = decision
        self._discard()
        self._done.set()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/?t={self.token}"

    def endpoint(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{path}?t={self.token}"

    def wait(self, timeout: float, cancelled: Optional[threading.Event] = None) -> Dict[str, Any]:
        """Wait for the person, until `timeout` or until `cancelled` is set; then nothing more can change."""
        import time
        deadline = time.monotonic() + timeout
        while not self._done.wait(min(0.2, max(0.0, deadline - time.monotonic()))):
            if time.monotonic() >= deadline or (cancelled is not None and cancelled.is_set()):
                break
        with self.lock:
            self._decide("timeout")
        return {"decision": self.decision, "prepared": self.prepared, "choices": self.choices, "data": self.data}

    def stop(self) -> None:
        """Stop serving, then wait for any preparation still running, so nothing uses the input after this."""
        self.httpd.shutdown()
        self.httpd.server_close()
        with self.lock:
            while self._building:
                self._idle.wait()
            self._decide("timeout")


def new_workdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="genealogy-selection-"))
