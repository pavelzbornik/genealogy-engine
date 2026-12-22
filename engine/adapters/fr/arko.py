"""Arkothèque viewers used by several Archives départementales (e.g. AD38 Isère).

These portals answer scripted HTTP clients with a JavaScript cookie check, so the engine
does not fetch from them directly. Instead it generates a small script to run inside an
already open browser tab on the viewer page (a person's own browser; the T3 preview
browser is refused by these portals since December 2026). `fetch_views` instead drives the
optional workspace browser (see `common/workspace_browser.py`) and writes views directly. The script reads the volume's image list and downloads full-size views one at a
time, at least 3 s apart, as `<prefix>-vue-N.jpg`. `collect_arko_downloads` then takes the
browser's download list (file name and saved path of each download) and copies the
matching files into a scan folder as `vue-N.jpg`.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union
from urllib.parse import urlsplit

MIN_DELAY_SEC = 3.0
# The T3 preview browser keeps only its 20 most recent downloads; collect after each batch.
MAX_BATCH = 20
# AD38 blocked sessions after about 150 views in 20 minutes. Batches are paced by volume as well as
# by gap through the shared brake budget (brake.BROWSER_LIMITS); list a new Arkothèque portal in both
# LIMITS and BROWSER_LIMITS, in the "arkotheque" source group, before downloading from it (reserve_batch refuses it
# otherwise).

_VIEWER_RE = re.compile(
    r"/_recherche-api/visionneuse-infos/(?P<moteur>[\w-]+)/(?P<fiche>[\w-]+)/(?P<field>[\w-]+)/image/(?P<image>\d+)"
)


def parse_arko_viewer_url(url: str) -> Dict[str, Union[str, int]]:
    """Split an Arkothèque viewer URL (as stored in volumes.json) into its parts."""
    match = _VIEWER_RE.search(url)
    if not match:
        raise ValueError(f"Not an Arkothèque viewer URL: {url}")
    parts = urlsplit(url)
    return {
        "origin": f"{parts.scheme}://{parts.netloc}",
        "moteur": match["moteur"],
        "fiche": match["fiche"],
        "field": match["field"],
        "image_id": int(match["image"]),
        "infos_path": match.group(0),
    }


def parse_view_ranges(spec: str) -> List[int]:
    """Parse "97-99,110" into a sorted list of unique 1-based view numbers."""
    views = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, hi = (int(x) for x in chunk.split("-", 1))
        else:
            lo = hi = int(chunk)
        if lo < 1 or hi < lo:
            raise ValueError(f"Invalid view range: {chunk}")
        views.update(range(lo, hi + 1))
    if not views:
        raise ValueError("No views given")
    return sorted(views)


def arko_downloader_js(url: str, views: Iterable[int], prefix: str, delay_sec: float = MIN_DELAY_SEC) -> str:
    """Return a script that downloads the given views from the viewer page it runs on.

    It returns at once; progress is kept in `window.__arkoDl` (see `arko_status_js`).
    """
    parsed = parse_arko_viewer_url(url)
    views = list(views)
    if not views or len(views) > MAX_BATCH:
        raise ValueError(f"Give 1 to {MAX_BATCH} views per batch, then collect them before the next batch")
    delay_ms = int(max(delay_sec, MIN_DELAY_SEC) * 1000)
    cfg = json.dumps({
        "infos": parsed["infos_path"],
        "views": views,
        "prefix": prefix,
        "delay": delay_ms,
    })
    return (
        "(()=>{const c=" + cfg + ";const o=window.__arkoDl;"
        "if(o&&!o.done)return 'already running: wait for done and collect before the next batch';"
        "const s=window.__arkoDl={done:false,results:[],error:null};"
        "(async()=>{try{const r=await fetch(c.infos);"
        "if(!r.ok)throw new Error('BLOCKED? infos HTTP '+r.status+' - stop all access to this portal, run fr arko stop, do not retry, tell the user');"
        "const medias=(await r.json()).medias[0].sources;"
        "for(const v of c.views){const m=medias[v-1];if(!m){s.results.push(v+':none');continue}"
        "const i=await fetch(m.src+'/full/full/0/default.jpg');"
        "if(!i.ok||!(i.headers.get('content-type')||'').includes('image')){const x=await i.text();"
        "const blk=i.status===403||x.length===654||x.includes('Attack detected')||x.includes('request has been blocked');"
        "s.error=(blk?'BLOCKED':'ERROR')+' at view '+v+': HTTP '+i.status+"
        "' - stop all access to this portal, run fr arko stop, do not retry, tell the user';break}"
        "const b=await i.blob();if(b.size===654){s.error='BLOCKED at view '+v+' (654-byte block page) - '+"
        "'stop all access to this portal, run fr arko stop, do not retry, tell the user';break}const u=URL.createObjectURL(b);const a=document.createElement('a');a.href=u;"
        "a.download=c.prefix+'-vue-'+v+'.jpg';a.click();s.results.push(v+':'+b.size);"
        "await new Promise(t=>setTimeout(t,c.delay));URL.revokeObjectURL(u)}}"
        "catch(e){const m=String(e);s.error=m.startsWith('Error: BLOCKED')?m.slice(7):'ERROR '+m}s.done=true})();"
        "return 'started '+c.views.length+' views'})()"
    )


def arko_status_js() -> str:
    """Script that reports downloader progress as text: 'done|running <pairs> [error]'."""
    return (
        "(()=>{const s=window.__arkoDl;if(!s)return 'none';"
        "return (s.done?'done':'running')+' '+s.results.join(' ')+(s.error?' '+s.error:'')})()"
    )


def reserve_batch(host: str, count: int, now: Optional[float] = None) -> None:
    """Deprecated compatibility wrapper over `access.take` for older scripts.

    Raises brake.Stopped (exit 3) while the portal is stopped, and ValueError within the
    portal's pause after the previous batch or when the batch would pass its hourly budget.
    """
    import warnings
    from ..common import access, brake, sources

    warnings.warn("arko.reserve_batch is deprecated; use engine.adapters.common.access.take/done", DeprecationWarning, stacklevel=2)
    group, _ = brake._site_group(host)
    if not group:
        return
    src = sources.source_for(host)
    if src is None or src.browser is None:
        per_hour, pause = brake.BROWSER_LIMITS["arkotheque"]
        raise ValueError(f"{group}: add this Arkothèque portal to sources.py / BROWSER_LIMITS ({per_hour} views "
                         f"per hour, {pause} s between batches, like AD38) before downloading from it")
    res = access.take(src.name, count=count, owner="arko", wait=0, now=now)
    if isinstance(res, access.Grant):
        access.done(res.ticket, used=count, now=now)
        return
    access.done(res.ticket, now=now)
    st = access.status(src.name, now=now)[0]
    t_now = time.time() if now is None else now
    if st["last_batch_end"] and t_now < st["last_batch_end"] + src.browser.batch_pause:
        raise ValueError(f"{group}: pause between batches; next batch about {brake._fmt_time(res.estimated_at)}")
    if st["items_last_hour"] + count > src.browser.per_hour:
        raise ValueError(f"{group}: at most {src.browser.per_hour} views per hour; next batch about {brake._fmt_time(res.estimated_at)}")
    raise ValueError(f"{group}: pause between batches; next batch about {brake._fmt_time(res.estimated_at)}")


def stop_portal(host: str, reason: str) -> None:
    """Record a brake stop for the portal, so every process on the machine halts (raises SystemExit 3)."""
    from ..common import access

    access.block(host, reason)


def parse_status_sizes(status: str) -> Dict[int, int]:
    """Read the "view:size" pairs from a status line ("done 97:1079897 98:none …")."""
    sizes = {}
    for token in status.split():
        view, sep, size = token.partition(":")
        if sep and view.isdigit() and size.isdigit():
            sizes[int(view)] = int(size)
    return sizes


def collect_arko_downloads(
    downloads: Sequence[Dict[str, Any]], dest: Union[str, Path], prefix: str, views: Iterable[int],
    expected_sizes: Optional[Dict[int, int]] = None,
) -> Dict[str, List[int]]:
    """Copy `<prefix>-vue-N.jpg` downloads into `dest/vue-N.jpg` for the wanted views.

    `downloads` is the browser's download list: dicts with `fileName`, `path` and
    optionally `completedAt`. When a name appears more than once, the latest download
    wins. Nothing is deleted. Views without a matching, existing file are `missing`.
    With `expected_sizes` (from the status line, i.e. the bytes the server sent), a file
    of another size is not copied and its view is listed under `size_mismatch`.
    """
    name_re = re.compile(re.escape(prefix) + r"-vue-(\d+)\.jpg")
    candidates: Dict[int, List[Dict[str, Any]]] = {}
    for item in downloads:
        match = name_re.fullmatch(str(item.get("fileName", "")))
        if match:
            candidates.setdefault(int(match.group(1)), []).append(item)
    latest: Dict[int, Dict[str, Any]] = {}
    for view, items in candidates.items():
        # Latest download wins: by completedAt when every duplicate has one, else by list order.
        if all(i.get("completedAt") for i in items):
            latest[view] = max(enumerate(items), key=lambda e: (str(e[1]["completedAt"]), e[0]))[1]
        else:
            latest[view] = items[-1]
    out = Path(dest)
    copied, missing, mismatch = [], [], []
    for view in views:
        item = latest.get(view)
        src = Path(str(item["path"])) if item else None
        if src is None or not src.is_file():
            missing.append(view)
            continue
        if expected_sizes is not None and src.stat().st_size != expected_sizes.get(view):
            mismatch.append(view)
            continue
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out / f"vue-{view}.jpg")
        copied.append(view)
    res: Dict[str, List[int]] = {"copied": copied, "missing": missing}
    if expected_sizes is not None:
        res["size_mismatch"] = mismatch
    return res


BLOCK_PAGE_SIZE = 654   # AD38's "Attack detected" page


def _is_block(res: Dict[str, Any]) -> bool:
    body = res.get("body") or b""
    head = body[:4000].decode("utf-8", "replace")
    return (res.get("status") in (401, 403, 429, 503)
            or bool(re.search(r"attack detected|request has been blocked", head, re.I))
            or (len(body) == BLOCK_PAGE_SIZE and not body.startswith(b"\xff\xd8") and not _is_js_check(res)))


def _is_js_check(res: Dict[str, Any]) -> bool:
    """The firewall's JavaScript check: a page that sends the browser on to /redirect_<token>/... instead of the data."""
    from ..common import page_reader

    return page_reader.bot_check(res.get("body") or b"")


def _is_2xx(res: Dict[str, Any]) -> bool:
    return 200 <= int(res.get("status") or 0) < 300


def _write_replacing(folder: Path, name: str, data: bytes) -> None:
    """Write a new regular file and move it over `folder/name`, so an existing symlink there is replaced, not
    followed."""
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=str(folder))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)   # mkstemp makes the file owner-only; scans get the usual mode
        os.replace(tmp, str(folder / name))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def fetch_views(root: str, viewer_url: str, views: Sequence[int], dest: Union[str, Path], ticket: str, *,
                delay: float = 6.0, click_gate: bool = False, load_check: bool = False,
                backend: Any = None, sleep: Any = time.sleep) -> "tuple[int, Dict[str, Any]]":
    """`fr arko fetch`: download full-size views through the workspace browser, under a granted ticket.

    Opens the viewer in a new tab of the owner's browser. It clicks a "click to continue" gate only when the caller
    passes `click_gate` (the agent recorded the user's yes in this conversation) and a live `page gate` allowance
    covers the portal, and only that kind of gate (never a CAPTCHA or sign-in), once, on the portal's own origin. It reads the image list and fetches each view inside the tab, at least `delay`
    seconds apart with a brake turn each, and writes `dest/vue-N.jpg` for JPEG bodies only. A block page or a refusal
    (HTTP 401, 403, 429, 503) records a stop. The firewall's JavaScript check in place of the image list or a view ends
    the batch. Only with `load_check` and a live `page load-check` allowance does it load the image-list address once as
    a page in its own tab, so that the check runs there, and it goes on only when that page then holds the image list:
    no click, no second load, and never for a check in place of a view. Any other answer outside 2xx ends the batch too, except a 404
    for a view, which is missing. Returns (exit code, output): 0 all copied, 1 some missing, 2 refused (settings,
    ticket, batch size), 3 stopped or blocked, 4 the gate or the check needs the user.
    """
    from ..common import access, brake, page_reader, sources, workspace_browser as wb

    views = list(views)
    if not views or len(views) > MAX_BATCH:
        return 2, {"error": f"give 1 to {MAX_BATCH} views per batch"}
    if backend is None:
        cfg, message = wb.settings(root)
        if cfg is None:
            return 2, {"error": message + "; until then the user downloads by hand (`fr arko js`) or uses FamilySearch"}
        backend = wb.backend_for(cfg)
    parsed = parse_arko_viewer_url(viewer_url)
    host = urlsplit(str(parsed["origin"])).hostname or ""
    src = sources.source_for(host)
    if src is None or src.browser is None or sources.brake_key(src) != "arkotheque" or src.browser.kind != "download":
        return 2, {"error": f"{host} is not a registered Arkothèque download portal in sources.py"}
    # Only a plain https address on the portal's own host goes to the browser, rebuilt from checked parts.
    raw = urlsplit(viewer_url)
    try:
        port = raw.port
    except ValueError:
        port = -1
    if (any(c in viewer_url for c in "\\@") or any(ord(c) < 33 or ord(c) == 127 for c in viewer_url)
            or raw.scheme != "https" or raw.username or raw.password or port not in (None, 443)
            or (raw.hostname or "") != host):
        return 2, {"error": "the viewer URL must be a plain https address on the portal's host"}
    authority = host
    origin = f"https://{authority}"
    nav_url = (f"{origin}{raw.path or '/'}" + (f"?{raw.query}" if raw.query else "")
               + (f"#{raw.fragment}" if raw.fragment else ""))
    if brake.stopped_until(host):
        return 3, {"error": f"{src.name} is stopped in brake; don't open it"}
    try:
        grant = access.require_granted(ticket, src.name, count=len(views))
    except (access.TicketError, ValueError) as exc:
        return 2, {"error": str(exc)}
    except brake.Stopped:
        return 3, {"error": f"{src.name} is stopped in brake"}

    released = [False]   # the ticket is released exactly once, on every path (see `finally`)

    def release(used: int) -> None:
        if released[0]:
            return
        released[0] = True
        try:
            access.done(grant.ticket, used=used, clamp=True)
        except (access.TicketError, ValueError):
            pass

    def blocked(reason: str):
        released[0] = True   # access.block releases it and records the stop
        try:
            access.block(grant.ticket, reason)
        except (SystemExit, brake.Stopped, ValueError):
            pass
        return 3, {"error": f"{src.name}: {reason}. Recorded a brake stop: don't retry by any route, tell the user"}

    def needs_user(message: str):
        release(0)
        return 4, {"error": message}

    def left() -> Dict[str, List[int]]:
        return {"copied": copied, "missing": [v for v in views if v not in copied]}

    def js_check(what: str, state: str = "Nothing was passed: the redirect was not followed or loaded", hint: str = ""):
        """The JavaScript check came instead of the data: release the ticket and leave the portal to the user."""
        release(len(copied))
        return 4, {"error": f"{src.name} answered {what} with its JavaScript bot check (a redirect page) instead of the "
                            f"data. {state}, and no stop was recorded. The ticket is released. Don't fetch again on "
                            f"your own; tell the user{hint}", **left()}

    def may_load() -> "tuple[int, str]":
        """(0, "") when the flag and a live allowance both cover loading the check, else (exit code, hint)."""
        code, message, _ = page_reader.load_check(root, viewer_url)
        if code == 0 and load_check:
            return 0, ""
        if code == 0:
            message = "an allowance exists, but the load needs --load-check"
        return code or 4, (f". To load the check once in the workspace browser: {message}. Pass --load-check only after "
                           "recording the user's yes in this conversation (`engine page load-check`)")

    def lease_live() -> bool:
        """Is the ticket still granted and unexpired? Read-only: it doesn't dispatch the ticket again."""
        try:
            entries = access.status(src.name)[0]["queue"]
        except (ValueError, IndexError, KeyError):
            return False
        now = time.time()
        return any(e["ticket"] == grant.ticket and e["state"] == "granted" and float(e.get("expires_at") or 0) > now
                   for e in entries)

    def same_origin_path(ref: str) -> Optional[str]:
        """The path of a same-origin reference from the page (relative or absolute), else None."""
        parts = urlsplit(ref)
        if parts.scheme or parts.netloc:
            if parts.scheme != "https" or parts.netloc.lower() != authority:
                return None
        path = parts.path or "/"
        if not path.startswith("/") or path.startswith("//"):
            return None
        return path + (f"?{parts.query}" if parts.query else "")

    def on_portal(page: Dict[str, Any]) -> bool:
        current = urlsplit(str(page.get("url") or ""))
        return current.scheme == "https" and current.netloc.lower() == authority

    copied: List[int] = []
    missing: List[int] = []
    tab = None
    out_dir = Path(dest)
    try:
        page = backend.open(nav_url)
        tab = page.get("tab")
        if page["blocked"]:
            return blocked("block page when opening the viewer")
        if not on_portal(page):
            return needs_user(f"the viewer left {host} (now {urlsplit(str(page.get('url') or '')).hostname}); nothing "
                              "was clicked or fetched: tell the user")
        if page["gate"]:
            if not page.get("clickable"):
                return needs_user("the portal shows a check that isn't its 'click to continue' gate (a CAPTCHA, a "
                                  "sign-in or something else): never clicked; ask the user")
            code, message, _ = page_reader.gate(root, viewer_url)
            if code == 3:
                return 3, {"error": message}
            if code != 0 or not click_gate:
                hint = message if code != 0 else ("an allowance exists, but the click needs --click-gate, which you "
                                                  "pass only after recording the user's yes in this conversation")
                return needs_user(f"the portal shows its 'click to continue' gate. {hint}")
            page = backend.click_gate(tab, origin)
            if page["blocked"]:
                return blocked("block page at the gate" if page.get("refused") else "block page after clicking the gate")
            if page.get("refused"):
                return needs_user(f"not clicked: {page['refused']}; ask the user")
            if page["gate"]:
                return needs_user("the gate is still up after one click: don't click again; ask the user to click it "
                                  "in the workspace browser")
            if not on_portal(page):
                return needs_user(f"after the click the tab left {host}; nothing fetched: tell the user")
        info = backend.fetch(tab, str(parsed["infos_path"]), origin)
        if _is_block(info):
            return blocked(f"image list refused (HTTP {info['status']})")
        if _is_js_check(info):
            what = "the request for the image list"
            code, hint = may_load()
            if code == 0:
                brake.wait_turn(host, image=False)
                code, hint = may_load()   # cleared or stopped during the wait
            if code == 3:
                return 3, {"error": f"{src.name} is stopped in brake"}
            if code != 0:
                return js_check(what, hint=hint)
            if not lease_live():
                return 1, {"error": "the ticket's lease ended before the check was loaded; nothing fetched. Take a new "
                                    "ticket", **left()}
            old, tab = tab, None
            backend.close(old)   # the command keeps one tab: this one is replaced by the image-list address
            page = backend.open(origin + str(parsed["infos_path"]))
            tab = page.get("tab")
            if page["blocked"]:
                return blocked("block page after loading the JavaScript check")
            if not on_portal(page):
                return needs_user(f"loading the JavaScript check led away from {host}; nothing fetched: tell the user")
            if page["gate"]:
                return needs_user("loading the JavaScript check led to another check (a gate, a CAPTCHA or a sign-in): "
                                  "nothing clicked or fetched; ask the user")
            if not re.search(r'\{.*"medias"\s*:', str(page.get("text") or ""), re.S):
                return needs_user("the JavaScript check was loaded once and the page did not turn into the image list; "
                                  "nothing fetched, and it was not loaded again: tell the user")
            brake.wait_turn(host, image=False)
            if not lease_live():
                return 1, {"error": "the ticket's lease ended after the check was loaded; nothing fetched. Take a new "
                                    "ticket", **left()}
            info = backend.fetch(tab, str(parsed["infos_path"]), origin)
            if _is_block(info):
                return blocked(f"image list refused (HTTP {info['status']})")
            if _is_js_check(info):
                return js_check(what, state="It came back after one load and was not loaded again")
        if not _is_2xx(info):
            return 1, {"error": f"the viewer's image list answered HTTP {info['status']}; nothing more fetched", **left()}
        try:
            media = json.loads(info["body"].decode("utf-8"))["medias"][0]["sources"]
        except (ValueError, KeyError, IndexError, TypeError):
            return 1, {"error": "the viewer's image list was not readable", "copied": [], "missing": list(views)}
        gap = max(float(delay), MIN_DELAY_SEC)
        for n, view in enumerate(views):
            if n:
                sleep(gap)
            entry = media[view - 1] if 0 < view <= len(media) else None
            path = same_origin_path(str(entry.get("src") or "")) if isinstance(entry, dict) else None
            if not path:
                missing.append(view)   # no source, or one outside the portal's origin: never fetched
                continue
            brake.wait_turn(host, image=True)
            if not lease_live():
                return 1, {"error": f"the ticket's lease ended before view {view}; nothing more fetched. Take a new "
                                    "ticket for the rest", "copied": copied,
                           "missing": [v for v in views if v not in copied]}
            res = backend.fetch(tab, path.rstrip("/") + "/full/full/0/default.jpg", origin)
            if _is_block(res):
                return blocked(f"view {view} refused (HTTP {res['status']})")
            if _is_js_check(res):
                return js_check(f"the request for view {view}", state="The check was not loaded")
            if not _is_2xx(res) and res["status"] != 404:
                return 1, {"error": f"view {view} answered HTTP {res['status']}; nothing more fetched", **left()}
            body = res["body"]
            if res["status"] != 200 or not body.startswith(b"\xff\xd8"):
                missing.append(view)
                continue
            out_dir.mkdir(parents=True, exist_ok=True)
            _write_replacing(out_dir, f"vue-{view}.jpg", body)
            copied.append(view)
    except brake.Stopped:
        return 3, {"error": f"{src.name} is stopped in brake", "copied": copied}
    except wb.BrowserError as exc:
        return 1, {"error": f"workspace browser: {exc}", "copied": copied, "missing": [v for v in views if v not in copied]}
    except OSError as exc:
        return 1, {"error": f"could not write into {out_dir} ({type(exc).__name__})", "copied": copied,
                   "missing": [v for v in views if v not in copied]}
    finally:
        try:
            try:
                if tab is not None:
                    backend.close(tab)
            except Exception:   # noqa: BLE001 - a failed close must not keep the ticket
                pass
            try:
                shutdown = getattr(backend, "shutdown", None)
                if callable(shutdown):
                    shutdown()
            except Exception:   # noqa: BLE001
                pass
        finally:
            release(len(copied))
    return (1 if missing else 0), {"copied": copied, "missing": missing}
