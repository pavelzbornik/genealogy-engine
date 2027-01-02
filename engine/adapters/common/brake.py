#!/usr/bin/env python3
"""Brake against archive blocking: one shared request limit for all processes on a machine.

Archives block an IP address after a burst of fast requests (MZA, ZA Opava...). The tools in tools/ load the brake
themselves (`import brake`). Run your own scripts, curl and shell scripts through the wrapper:

  python3 -I tools/brake.py pracovni/my_script.py [arguments]    -> Python script (urllib, requests...)
  python3 -I tools/brake.py - <<'EOF' ... EOF                      -> Python code from stdin (heredoc), also -c "code"
  python3 -I tools/brake.py curl [curl arguments]                  -> curl under the same limit (without -A it sends "rodokmen")
  python3 -I tools/brake.py bash pracovni/script.sh [arguments]    -> shell script; curl inside it goes through the brake
  python3 -I tools/brake.py status                                 -> limits and stopped sites
  python3 -I tools/brake.py unblock [site]                         -> lift a stop (only when you know why it happened)
                                       unblock -- <name>            -> also a mistaken entry whose name is an option
  python3 -I tools/brake.py stop <site|url> [reason]               -> record a stop by hand (the archive refused the
                                                                       browser: 403/429/503); it stops scripts and tools too
                                       [--layer trawl|browser]     -> the access layer that was refused (default reader):
                                                                       the stop holds that layer and every layer below it
  python3 -I tools/brake.py book <site|url> <views>                -> book a batch of browser downloads in the shared
                                                                       budget (exit 2: not yet, exit 3: site stopped)
  Each subcommand prints its usage with --help. stop and book take only a host name, an address or a brake group.
  The Czech aliases stav, odblokuj and zastav still work until every known workspace uses the English names.

Rules (per site, shared by all processes and projects on the machine, since they have one IP address):
  - requests (pages, searches, API) at most 1 per 2 s (ZA Opava and digi.nacr.cz 1 per 4 s, Porta fontium 1 per 10 s,
    images included, SOA Litoměřice 8 s between Zoomify scans), images and tiles at most 10 per s;
    the brake limits the rate, not concurrency (parallel tile download threads are fine),
  - after a 429/503 response (or a 403 on a request, not on an image), after a "blocked" page, or after 3 failed
    connections in a row (counted across processes within 30 minutes; any response resets the count), the site is stopped for
    all processes and the tool exits at once (code 3). Nothing is retried (brake.py curl turns --retry off), nothing is worked
    around. A stop lasts 30 minutes, 2 hours on the second refusal from a site within 24 h, 8 hours on the third and later.
  - curl, python and bash started from Python (subprocess) also go through the brake.
  - MZA Brno (mza.cz) does not allow scripts. A script may only search for books (.../actapublica/matrika/hledani...,
    1 request per 4 s); book details and scans only in the browser. Any other MZA address ends the tool at once (code 3).
    The actapublica.eu domain does not belong to MZA, so scripts may not use it either.
  - SOA Třeboň (digi.ceskearchivy.cz) has refused the tool since 2 Nov 2026: nothing by script, browser only,
    with a ticket (access.py) and the user's yes.
  - SOA Praha (soapraha.cz, eBadatelna) has banned the tool since 2 Nov 2026 (robots.txt): nothing by script, browser only.
  - ZA Opava (archives.cz) has refused scripts since 11/2026 (robots.txt, images 403/404): nothing by script, browser only.
  - Matricula (matricula-online.eu): its terms prohibit automated retrieval. Each tool needs the user's yes.
  - Czech National Library: public search on kramerius5.nkp.cz takes 1 request per 10 s. Signed-in reading on ndk.cz and
    digitalniknihovna.cz is manual only (the terms forbid machine extraction); no scripts and no automated browser.
  - NÖ Landesarchiv (noela.findbuch.net): robots.txt disallows the catalogue and scans; nothing by script, browser only.
  - Italy (12/2026): the Antenati portal, BeWeb and FamilySearch return 403 to scripts even for robots.txt, so browser only;
    AS Torino is browser only for the /fondi inventories, the rest of its site works by script. The archivinazionali
    catalogue and the Antenati IIIF manifests and scans (dam-/iiif-antenati) work by script: 1 request per 3 s,
    scans 1 per s.
  - France (12/2026): AD69 Rhône and AD73 Savoie take 1 request per 3 s, images included, and since 22 Dec 2026 can
    answer a script with a JavaScript bot check; fr ligeo then exits 4 and records no stop. AD01 Ain and
    AD31 Haute-Garonne allow no scripts; the page reader leaves 5 s between their pages (robots.txt Crawl-delay).
    AD42 Loire allows no scripts either; the page reader leaves 6 s.
localhost, your own site (Netlify, Cloudflare), GitHub and npm are not braked. The brake cannot see a browser
(Playwright, Claude in Chrome, an agent's preview tab); there, wait at least 5-10 s between pages, send no concurrent
requests and do not loop over whole volumes (archives-cz SKILL.md, "Polite traffic limits"). Browser sources with a
declared policy in sources.py coordinate through the FIFO ticket queue in access.py (`python -I -X utf8 -m engine access take/done/status`),
which shares its hourly budget with "brake.py book" (BROWSER_LIMITS, default 120 views per hour) so parallel sessions
cannot add up to a block. Sources on one platform form a source group in sources.py (the Arkotheque portals AD38,
AD04 and AD83 are "arkotheque"): one record, so a stop on one stops them all, and they share spacing, queue and hourly
budget. A stop recorded under a single host name (<host>.json, from before the site had a LIMITS entry or joined a
group) stops the whole site group too, and the views booked there count towards the group's budget. A host of a source
listed in sources.py without its own spacing (such as Geneanet) also shares that source's record, so a stop recorded
on www. or gw. holds for every host of the source.
State lives in ~/.cache/genealogy_brake/ (Windows %LOCALAPPDATA%\\genealogy_brake), small JSON files only; GENEALOGY_BRAKE_STATE
sets another folder. A machine that still has the older ~/.cache/rodokmen_slusne/ keeps using it (and SLUSNE_STAV still
works), and a stop recorded in either folder stops every process.
"""
import functools, http.client, io, ipaddress, json, math, os, re, shutil, socket, subprocess, sys, tempfile, threading, time
from urllib.parse import unquote, urlsplit


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"brake.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

try:
    from . import sources as _sources
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import sources as _sources
    finally:
        sys.path.pop(0)

REQUEST_GAP, IMAGE_GAP = 2.0, 0.1            # default spacing in seconds
LIMITS = _sources.brake_limits()             # end of the host name: (request, image)
# Downloads in a browser tab (agent preview browser, Playwright) do not pass through this module, so every session books
# them first with book_views() / "brake.py book" (or `engine access take`): one budget per portal for all sessions.
BROWSER_PER_HOUR, BROWSER_BATCH_PAUSE = 120, 0   # default: views per rolling hour, seconds between batches
BROWSER_LIMITS = _sources.brake_browser_limits()  # end of the host name, also in LIMITS: (views/hour, pause s)
GROUPS = _sources.brake_groups()             # end of the host name: brake group shared by several sources
BANNED = _sources.brake_banned()             # end of the host name: (paths allowed to scripts, message for the rest)
SCAN_START = _sources.brake_scan_start()     # brake record: path that starts a new tiled scan (spaced as a request)
UNBRAKED = ("localhost", "127.0.0.1", "::1", "0.0.0.0", "netlify.app", "netlify.com", "workers.dev", "cloudflare.com", "github.com",
         "githubusercontent.com", "npmjs.org", "pypi.org", "pythonhosted.org")
# How brake.py curl and the tools identify themselves. It stays "rodokmen" on purpose: SOA Praha's robots.txt bans
# this tool by that name ("User-agent: rodokmen / Disallow: /"), and a new name would slip past the ban (issue #17).
UA = "Mozilla/5.0 (rodokmen)"
STOP_DURATIONS = (30 * 60, 2 * 3600, 8 * 3600)   # stop after the 1st, 2nd and 3rd (and every later) refusal from a site within REFUSAL_WINDOW
REFUSAL_WINDOW = 24 * 3600
CONNECTION_FAILURES, CONNECTION_FAILURE_WINDOW = 3, 30 * 60   # failed connections in a row that stop a site, and how
                                                               # long one counts (shared by all processes on the machine)
BAN_TEXT = _sources.brake_ban_text()
IMAGE_RE = re.compile(r"\.(jpe?g|png|gif|webp|tiff?|jp2|bmp)(\?|$)|_files/|/tilegroup|/ximage/|zoomify|iipsrv|"
                        r"isrv8\.cgi|/iiif/|/tile|/image/|/thumb|//img\.|/referencedfiles/", re.I)   # ARON: whole scan


def _env(*names):
    """The first of these environment variables that is set: the English name first, then the old one."""
    return next((os.environ[n] for n in names if os.environ.get(n)), None)


def _choose_dir(new, legacy):
    """The English folder if it exists, else the old one if only it exists, else the English one (to be created)."""
    return legacy if not os.path.isdir(new) and os.path.isdir(legacy) else new


_CACHE_BASE = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
DEFAULT_STATE_DIR = os.path.join(_CACHE_BASE, "genealogy_brake")
LEGACY_STATE_DIR = os.path.join(_CACHE_BASE, "rodokmen_slusne")
STATE_DIR = _env("GENEALOGY_BRAKE_STATE", "SLUSNE_STAV") or _choose_dir(DEFAULT_STATE_DIR, LEGACY_STATE_DIR)
EXIT_CODE = 3
_state_dir_found = []
_state_dir_lock = threading.Lock()


def _state_dir():
    """State folder. When it is not writable (Claude Code sandbox), try the system temp folder; when that fails too,
    the brake applies only inside this process (None)."""
    with _state_dir_lock:   # first request from several threads at once: test only once (on Windows the files would clash)
        return _find_state_dir()


def _find_state_dir():
    if not _state_dir_found:
        for d in dict.fromkeys([STATE_DIR, _temp_state_dirs()[0]]):
            try:
                os.makedirs(d, exist_ok=True)
                t = os.path.join(d, f".zkouska_{os.getpid()}_{threading.get_ident()}")
                open(t, "w").close()
                os.remove(t)
                _state_dir_found.append(d)
                break
            except OSError:
                continue
        else:
            _state_dir_found.append(None)
            print(f"brake: cannot write to {STATE_DIR} or to the temp folder, so the brake applies to this process only, "
                  "not to the others. Run downloads one at a time.", file=sys.stderr)
    return _state_dir_found[0]


class Stopped(SystemExit):
    """The site is stopped. Inherits from SystemExit so that `except Exception` / `except OSError` loops don't swallow it."""


PROXY_ROUTE = "@proxy"   # suffix of a site's separate record for the page reader's proxy (page_proxy_brake "separate")


def _site_group(host):
    host = (host or "").lower().strip("[]").rstrip(".")
    if host.endswith(PROXY_ROUTE):
        group_name, limits = _site_group(host[:-len(PROXY_ROUTE)])
        return (group_name + PROXY_ROUTE, limits) if group_name else (None, None)
    if not host or any(host == v or host.endswith("." + v) for v in UNBRAKED):
        return None, None
    if host in GROUPS.values():   # a group name itself (brake.py unblock arkotheque, a state file name)
        return host, next(LIMITS[s] for s, g in GROUPS.items() if g == host)
    for suffix, limits in LIMITS.items():
        if host == suffix or host.endswith("." + suffix):
            return GROUPS.get(suffix, suffix), limits
    src = _sources.source_for(host) if "." in host else None   # a host (not a registry name) of a known source
    if src is not None:   # without its own spacing: one record for all its hosts
        return _sources.brake_key(src), (REQUEST_GAP, IMAGE_GAP)
    return host, (REQUEST_GAP, IMAGE_GAP)


def is_image(url, host=None):
    """True for images and tiles (spaced at the image gap). The path that starts a new tiled scan on a source with
    scan_start is a request, so the pause falls between scans. http.client passes only the path, so `host` names the
    connection's site."""
    url = url or ""
    if SCAN_START:
        full = "://" in url
        group_name = _site_group(urlsplit(url).hostname if full else host)[0]
        pattern = SCAN_START.get(group_name)
        if pattern and pattern.search(urlsplit(url).path if full else url.split("?")[0]):
            return False
    return bool(IMAGE_RE.search(url))


class _FileLock:
    """File lock shared by all processes (flock, msvcrt on Windows)."""
    _thread_lock = threading.Lock()

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self._thread_lock.acquire()
        self.f = None
        if self.path.startswith("pamet:"):
            return self
        try:
            self.f = open(self.path, "a+b")
        except OSError:
            self._thread_lock.release()
            raise
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(self.f.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        try:
            if self.f and os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            if self.f:
                self.f.close()
        finally:
            self._thread_lock.release()


def _state_file(group_name):
    return re.sub(r"[^a-z0-9.@-]", "_", group_name) + ".json"


def _state_path(group_name):
    d = _state_dir()
    return os.path.join(d, _state_file(group_name)) if d else "pamet:" + group_name


def _temp_state_dirs():
    """The sandbox fallback folders: (the one to use, the other name). Older copies of the brake fall back to
    <tmp>/rodokmen_slusne, so it is used while it exists, like the home folder."""
    new, old = (os.path.join(tempfile.gettempdir(), n) for n in ("genealogy_brake", "rodokmen_slusne"))
    chosen = _choose_dir(new, old)
    return chosen, (old if chosen == new else new)


def _other_state_dirs():
    """State folders this process does not use but other copies of the brake may (the old rodokmen_slusne name,
    the new genealogy_brake name, and both sandbox fallbacks in the temp folder), if they exist."""
    used = _state_dir()
    candidates = [DEFAULT_STATE_DIR, LEGACY_STATE_DIR, *_temp_state_dirs()]
    return [d for d in dict.fromkeys(candidates) if d != used and os.path.isdir(d)]


def _legacy_counterpart():
    """Where older copies of the brake look on this machine: the old temp folder if this process uses one of the
    sandbox fallbacks, else the old home folder."""
    if _state_dir() in _temp_state_dirs():
        return os.path.join(tempfile.gettempdir(), "rodokmen_slusne")
    return LEGACY_STATE_DIR


def _stray_files(d, group_name):
    """Older state files in folder d for single hosts of the group (<host>.json), written before the site had a LIMITS
    entry or before it joined a source group."""
    own = _state_file(group_name)
    try:
        names = [f for f in os.listdir(d) if f.endswith(".json") and f != own]
    except OSError:
        return []
    return [os.path.join(d, f) for f in names if _site_group(f[:-5])[0] == group_name]


def _budget_paths(group_name):
    """State files besides this folder's own record whose bookings and queue count for the group: the group's record in
    the other folders, and in every folder the records its member sites kept before they joined a source group."""
    own = _state_dir()
    paths = [os.path.join(d, _state_file(group_name)) for d in _other_state_dirs()]
    members = [_state_file(m) for m, g in GROUPS.items() if g == group_name]
    paths += [os.path.join(d, f) for d in ([own] if own else []) + _other_state_dirs() for f in members]
    # older per-host records of the group (gw.geneanet.org.json before hosts shared their source's record)
    paths += [p for d in ([own] if own else []) + _other_state_dirs() for p in _stray_files(d, group_name)]
    return list(dict.fromkeys(paths))


def _other_states(group_name):
    """The group's state in the other folders, plus older per-host files in every folder."""
    own = _state_dir()
    paths = [os.path.join(d, _state_file(group_name)) for d in _other_state_dirs()]
    paths += [p for d in ([own] if own else []) + _other_state_dirs() for p in _stray_files(d, group_name)]
    return [_load(p) for p in paths]


def _stop_elsewhere(group_name, now):
    """The latest live stop for this site recorded in another state folder, or None."""
    live = [st for st in _other_states(group_name) if st.get("stop", 0) > now]
    return max(live, key=lambda st: st["stop"]) if live else None


def _recent_refusals(states, now):
    """Refusals within REFUSAL_WINDOW from several state files, merged without duplicates."""
    return sorted({t for st in states for t in st.get("odmitnuti", []) if t > now - REFUSAL_WINDOW})


_mirror_warned = []


def _mirror_stop(group_name, st):
    """Copy a stop into the other state folders, so older or newer copies of the brake see it too. Creates the old
    folder if needed (older copies create it on their first request and would not see the stop otherwise). Runs after
    the caller releases its own lock: holding two folder locks at once could deadlock with a process whose folders
    are the other way round (an env override). So an unblock in between can be undone until the stop expires, and two
    processes using different folders that are refused at the same moment both count a refusal."""
    now = time.time()
    own = _state_dir()
    targets = [os.path.join(d, _state_file(group_name))
               for d in dict.fromkeys(_other_state_dirs() + [_legacy_counterpart()]) if d != own]
    # older engine copies still read the per-site records of a group's members (<host>.json), so they get the stop too
    members = [_state_file(m) for m, g in GROUPS.items() if g == group_name]
    targets += [os.path.join(d, f) for d in dict.fromkeys(([own] if own else []) + _other_state_dirs()) for f in members]
    for path in targets:
        d = os.path.dirname(path)
        try:
            os.makedirs(d, exist_ok=True)
            with _FileLock(path + ".lock"):
                other = _load(path)
                refusals = _recent_refusals([other, st], now)
                # a live stop there keeps its layer when it holds more rungs: the mirror never lowers a stop
                kept = other.get("layer") if other.get("stop", 0) > now and _stop_rank(other) > _stop_rank(st) else None
                if other.get("stop", 0) <= st["stop"]:
                    other.update({k: st[k] for k in ("stop", "duvod", "kdy", "layer") if k in st})
                if kept:
                    other["layer"] = kept
                elif other.get("stop", 0) > now and _stop_rank(st) > _stop_rank(other):
                    other["layer"] = st.get("layer")
                other.update({"odmitnuti": refusals, "poradi": len(refusals)})   # a stale number from an old stop must not stick
                _save(path, other)
        except OSError as e:   # an unwritable old folder must not hide the stop from this process
            if not _mirror_warned:
                _mirror_warned.append(d)
                print(f"brake: could not copy the stop into {d} ({e}); older copies of the brake may not see it",
                      file=sys.stderr)


_memory = {}


def _load(path):
    if path.startswith("pamet:"):
        return dict(_memory.get(path, {}))
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(path, data):
    if path.startswith("pamet:"):
        _memory[path] = dict(data)
        return
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f)
    for attempt in range(40):   # atomic, so concurrent processes never read a half-written file
        try:
            os.replace(tmp, path)
            return
        except PermissionError:   # Windows: another process is reading the state file without a lock (post-sleep recheck)
            if attempt == 39:
                raise
            time.sleep(0.025)


def _fmt_time(t):
    lt = time.localtime(t)
    return time.strftime("%H:%M", lt) if lt[:3] == time.localtime()[:3] else f"{lt.tm_mday}. {lt.tm_mon}. {lt.tm_hour}:{lt.tm_min:02d}"


def _stop_message(group_name, st):
    until, n = _fmt_time(st["stop"]), st.get("poradi", 1)
    return (f"brake: {group_name} is stopped until {until} ({st.get('duvod', '')}"
            f"{f', refusal no. {n} within 24 h' if n > 1 else ''}). The archive is telling us we are overloading it.\n"
            f"Do not retry it and do not work around it on your own. Only the user can open another layer for this "
            f"site: run `engine page layers <site>`, tell the user, and follow genealogy-core/trawl.md. Do other work "
            f"until then.\n"
            f"Tell the user what happened. Status: python3 -I tools/brake.py status (tools/slusne.py in older workspaces)")


_announced = set()


def _announce(group_name, st):
    if group_name not in _announced:   # only once across download threads
        _announced.add(group_name)
        print(_stop_message(group_name, st), file=sys.stderr)


def check_banned(host, url):
    """Site that does not allow scripts (BANNED): a path other than the allowed one -> message and Stopped (no stop recorded)."""
    host = (host or "").lower().strip("[]").rstrip(".")
    for suffix, (allowed, message) in BANNED.items():
        if host == suffix or host.endswith("." + suffix):
            url_path = urlsplit(url).path if "://" in url else url.split("?")[0]
            if not allowed.match(url_path or "/"):
                src = _sources.source_for(suffix)
                if src and src.consent_per_tool and _script_allowed(suffix):
                    return
                print(f"brake: {message}", file=sys.stderr)
                raise Stopped(EXIT_CODE)


def _script_allowed(host):
    root = os.path.realpath(os.getcwd())
    if not layer_allow_for(host, "script", root) or stop_holds(host, "script"):
        return False
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as settings:
            project = json.load(settings)
    except (OSError, ValueError):
        return False
    return isinstance(project, dict) and project.get("layer_consent") == "ask"


@_old_kwargs(url_nebo_host="url_or_host", obrazek="image")
def wait_turn(url_or_host, image=None):
    """Before a request: wait for a free slot (reserved under the lock, the wait happens outside it). Stopped site -> Stopped."""
    host = urlsplit(url_or_host).hostname if "://" in url_or_host else url_or_host
    if "://" in url_or_host:
        check_banned(host, url_or_host)
    group_name, limits = _site_group(host)
    if not group_name:
        return
    if image is None:
        image = is_image(url_or_host)
    slot_key = "dalsi_obrazek" if image else "dalsi_dotaz"
    path = _state_path(group_name)
    # A scan start does not reserve its slot ahead: tiles another process downloads while it waits push the slot back,
    # so it looks again after each wait.
    recheck = group_name in SCAN_START and not image
    while True:
        with _FileLock(path + ".lock"):
            st = _load(path)
            now = time.time()
            if st.get("stop", 0) > now:
                _announce(group_name, st)
                raise Stopped(EXIT_CODE)
            elsewhere = _stop_elsewhere(group_name, now)
            if elsewhere:
                _announce(group_name, elsewhere)
                raise Stopped(EXIT_CODE)
            slot = max(now, st.get(slot_key, 0))
            if slot == now or not recheck:
                st[slot_key] = slot + limits[1 if image else 0]
                if image and group_name in SCAN_START:   # the next scan waits the request gap after this tile
                    st["dalsi_dotaz"] = max(st.get("dalsi_dotaz", 0), slot + limits[0])   # never earlier than it was
                st.pop("stop", None)
                _save(path, st)
                recheck = False
        if slot > now:
            time.sleep(slot - now)
            if "://" in url_or_host:
                check_banned(host, url_or_host)
            # Another process or thread may have stopped the host while we slept. Read without a lock (writes are atomic)
            # so we don't stall on Windows and bunch up requests.
            after = time.time()
            st = _load(path)
            if st.get("stop", 0) > after:
                _announce(group_name, st)
                raise Stopped(EXIT_CODE)
            elsewhere = _stop_elsewhere(group_name, after)
            if elsewhere:
                _announce(group_name, elsewhere)
                raise Stopped(EXIT_CODE)
        if not recheck:
            return


def _override_site(host):
    """The brake record a page-reader override belongs to: the source's key (geneanet.org for gw. and en.), else the
    host's group."""
    host = (urlsplit(host).hostname if "://" in (host or "") else host or "").lower()
    src = _sources.source_for(host)
    return _site_group(_sources.brake_key(src) if src is not None else host)[0]


def set_override(host, route, until, reason):
    """Record a user-confirmed override for one site: page reads on `route` use the site's own <site>@proxy record
    until `until`. Replaces an earlier override. Returns the site's brake key."""
    site = _override_site(host)
    if not site:
        raise ValueError(f"{host} is not a braked site")
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _load(path)
        st["override"] = {"route": route, "until": float(until), "reason": reason, "set": time.time(),
                          "kdy": time.strftime("%Y-%m-%d %H:%M")}
        _save(path, st)
    return site


def clear_override(host):
    """End a site's override early. True when there was one."""
    site = _override_site(host)
    if not site:
        return False
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _load(path)
        had = st.pop("override", None)
        if had is not None:
            _save(path, st)
    return bool(had) and had.get("until", 0) > time.time()


def override_for(host, now=None):
    """The site's live override (route, until, reason, set), or None."""
    site = _override_site(host)
    if not site:
        return None
    ov = _load(_state_path(site)).get("override")
    t = time.time() if now is None else now
    return dict(ov) if isinstance(ov, dict) and ov.get("until", 0) > t else None


def list_overrides(now=None):
    """[(site, override)] for every live override in this process's state folder."""
    d = _state_dir()
    t = time.time() if now is None else now
    out = []
    for f in sorted(os.listdir(d)) if d else []:
        if f.endswith(".json"):
            ov = _load(os.path.join(d, f)).get("override")
            if isinstance(ov, dict) and ov.get("until", 0) > t:
                out.append((f[:-5], dict(ov)))
    return out


GATE_ALLOW_MAX = 24 * 3600
# What a user's yes to one step on a portal's page may cover: state key -> how the status names it. Kept apart, so a
# yes to the click never covers loading the JavaScript check, or the other way round.
ALLOW_KINDS = {"gate_allow": "gate click allowed", "check_allow": "JavaScript check may be loaded"}


def _dict(v):
    return v if isinstance(v, dict) else {}


def _valid_gate_allow(a, now):
    """A live, well-formed allowance: finite set/until, at most 24 h long, with a reason. Anything else counts as none."""
    if not isinstance(a, dict):
        return False
    until, made, reason = a.get("until"), a.get("set"), a.get("reason")
    try:
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) for t in (until, made)):
            return False
    except OverflowError:   # a JSON integer too large for a float
        return False
    if not (made <= now + 60 and now < until <= now + GATE_ALLOW_MAX + 60 and 0 < until - made <= GATE_ALLOW_MAX + 60):
        return False   # also rejects entries dated in the future, which would outlive the 24-hour limit
    return isinstance(reason, str) and bool(reason.strip())


def set_gate_allow(host, source, workspace, until, reason, kind="gate_allow"):
    """Record the user's yes to clicking a "click to continue" gate (or, with kind "check_allow", to loading the
    JavaScript check once) on one source (ad38) from one workspace until `until`, in the record of the source's brake key. Replaces that workspace's earlier allowance for the source.
    Returns the brake key."""
    site = _override_site(host)
    if not site:
        raise ValueError(f"{host} is not a braked site")
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        allows = _dict(st.get(kind))
        per_ws = _dict(allows.get(source))
        per_ws[workspace] = {"until": float(until), "reason": reason, "set": time.time(),
                             "kdy": time.strftime("%Y-%m-%d %H:%M")}
        allows[source] = per_ws
        st[kind] = allows
        _save(path, st)
    return site


def clear_gate_allow(host, source, workspace, kind="gate_allow"):
    """End a workspace's gate allowance for a source early. True when a live one was there."""
    site = _override_site(host)
    if not site:
        return False
    path = _state_path(site)
    now = time.time()
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        allows = _dict(st.get(kind))
        per_ws = _dict(allows.get(source))
        had = per_ws.pop(workspace, None)
        if had is not None:
            allows[source] = per_ws
            st[kind] = allows
            _save(path, st)
    return _valid_gate_allow(had, now)


def _live_gate_allows(st, now, kind="gate_allow"):
    """[(source, workspace, allowance)] for the live, well-formed allowances in one brake record."""
    out = []
    for source, per_ws in _dict(_dict(st).get(kind)).items():
        for workspace, a in _dict(per_ws).items():
            if _valid_gate_allow(a, now):
                out.append((source, workspace, dict(a)))
    return sorted(out, key=lambda x: (x[0], x[1]))


def gate_allow_for(host, source, workspace, now=None, kind="gate_allow"):
    """The workspace's live gate allowance for the source (until, reason, set), or None."""
    site = _override_site(host)
    if not site:
        return None
    t = time.time() if now is None else now
    return next((a for s, w, a in _live_gate_allows(_load(_state_path(site)), t, kind) if s == source and w == workspace),
                None)


def list_gate_allows(now=None, kind="gate_allow"):
    """[(source, workspace, allowance)] for every live gate allowance in this process's state folder."""
    d = _state_dir()
    t = time.time() if now is None else now
    out = []
    for f in sorted(os.listdir(d)) if d else []:
        if f.endswith(".json"):
            out.extend(_live_gate_allows(_load(os.path.join(d, f)), t, kind))
    return out


def set_robots_override(host, workspace, until, reason, source="dialog"):
    """Record the user's yes to reading one site despite its robots.txt, from one workspace, until `until`, in the
    site's brake record. Replaces that workspace's earlier override. Returns the brake key."""
    site = _override_site(host)
    if not site:
        raise ValueError(f"{host} is not a braked site")
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        per_ws = _dict(st.get("robots_override"))
        per_ws[workspace] = {"until": float(until), "reason": reason, "set": time.time(), "source": source,
                             "kdy": time.strftime("%Y-%m-%d %H:%M")}
        st["robots_override"] = per_ws
        _save(path, st)
    return site


def clear_robots_override(host, workspace):
    """End a workspace's robots.txt override for a site early. True when a live one was there."""
    site = _override_site(host)
    if not site:
        return False
    path = _state_path(site)
    now = time.time()
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        per_ws = _dict(st.get("robots_override"))
        had = per_ws.pop(workspace, None)
        if had is not None:
            st["robots_override"] = per_ws
            _save(path, st)
    return _valid_gate_allow(had, now)


def _live_robots_overrides(st, now):
    """[(workspace, override)] for the live, well-formed robots.txt overrides in one brake record."""
    return sorted((w, dict(o)) for w, o in _dict(_dict(st).get("robots_override")).items() if _valid_gate_allow(o, now))


def robots_override_for(host, workspace, now=None):
    """The workspace's live robots.txt override for the site (until, reason, set), or None."""
    site = _override_site(host)
    if not site:
        return None
    t = time.time() if now is None else now
    return next((o for w, o in _live_robots_overrides(_load(_state_path(site)), t) if w == workspace), None)


def list_robots_overrides(now=None):
    """[(site, workspace, override)] for every live robots.txt override in this process's state folder."""
    d = _state_dir()
    t = time.time() if now is None else now
    out = []
    for f in sorted(os.listdir(d)) if d else []:
        if f.endswith(".json"):
            out.extend((f[:-5], w, o) for w, o in _live_robots_overrides(_load(os.path.join(d, f)), t))
    return out


# --- access layers: the rungs an agent climbs on one site, each above the first opened only by the user ----------------
LAYERS = ("reader", "robots", "script", "trawl", "browser", "user")
# reader and robots are one tool (the page reader); the ranks say what a stop holds, not which layer to try first
LAYER_RANK = {"reader": 0, "robots": 0, "script": 0, "trawl": 1, "browser": 2, "user": 3}
LAYER_RESULTS = ("worked", "failed", "refused")
LAYER_MEMORY = 24 * 3600   # how long a failed or refused result counts
LAYER_WORKED_MEMORY = 30 * 86400   # how long a worked result counts when picking the layer to try
HOWS = ("url", "nav")   # how the agent's browser reached the site: the address directly, or the site's own navigation
CONSENT_SOURCES = ("dialog", "chat")   # the question dialog, or the user's own words in the chat


def _stop_rank(st):
    layer = _dict(st).get("layer")
    return LAYER_RANK.get(layer, 0) if isinstance(layer, str) else 0


def stop_layer(host, now=None):
    """The rung a live stop on the site holds up to ("reader" for stops recorded without one), or None."""
    group_name, _ = _site_group(host)
    if not group_name:
        return None
    t = time.time() if now is None else now
    live = [s for s in [_dict(_load(_state_path(group_name))), *map(_dict, _other_states(group_name))]
            if _finite(s.get("stop")) and s["stop"] > t]
    if not live:
        return None
    top = max(live, key=_stop_rank)
    return top["layer"] if isinstance(top.get("layer"), str) and top["layer"] in LAYER_RANK else "reader"


def stop_holds(host, rung, now=None):
    """True when a live stop on the site holds this rung (the refused rung and every rung below it)."""
    layer = stop_layer(host, now)
    return layer is not None and LAYER_RANK[rung] <= LAYER_RANK[layer]


def _finite(t):
    try:
        return isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)
    except OverflowError:
        return False


def _valid_result(e, now):
    """A well-formed rung result that still counts (failed and refused 24 hours, worked 30 days): a known result, a
    finite time not in the future."""
    if not isinstance(e, dict) or e.get("result") not in LAYER_RESULTS or not _finite(e.get("at")):
        return False
    memory = LAYER_WORKED_MEMORY if e["result"] == "worked" else LAYER_MEMORY
    return now - memory < e["at"] <= now and isinstance(e.get("why", ""), str)


def _result_key(rung, how=None):
    """Where a result is stored: browser results reached through the site's own navigation keep their own entry."""
    return f"{rung}:nav" if rung == "browser" and how == "nav" else rung


def _known_result_key(k):
    return k in LAYERS or k == "browser:nav"


def _layer_key(host):
    site = _override_site(host) if "." in (host or "") else None
    if not site:
        raise ValueError(f"{host} is not a braked site")
    return site


def note_layer(host, rung, result, why, by, robots=False, now=None, how=None):
    """Record the last result of one rung on a site (shared by every workspace, like stops). Returns the brake key.
    `robots` marks a reader failure caused by robots.txt, which makes the robots rung apply. `how` (browser only) says
    whether the agent's browser opened the address directly (url) or came through the site's own navigation (nav)."""
    if rung not in LAYERS:
        raise ValueError(f"unknown layer {rung!r}; one of {', '.join(LAYERS)}")
    if result not in LAYER_RESULTS:
        raise ValueError(f"unknown result {result!r}; one of {', '.join(LAYER_RESULTS)}")
    if how is not None and (rung != "browser" or how not in HOWS):
        raise ValueError(f"how ({', '.join(HOWS)}) is only for the browser layer")
    site = _layer_key(host)
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        layers = _dict(st.get("layers"))
        entry = {"result": result, "at": float(time.time() if now is None else now), "why": why or "", "by": by,
                 "kdy": time.strftime("%Y-%m-%d %H:%M")}
        if robots:
            entry["robots"] = True
            st["robots_denied"] = entry["at"]   # kept apart from the result, which later notes and --clear replace
        if rung == "browser":
            entry["how"] = how or "url"
        layers[_result_key(rung, how)] = entry
        st["layers"] = layers
        _save(path, st)
    return site


def layer_results(host, now=None):
    """{key: result} for the site's well-formed results that still count. Keys are layers, plus "browser:nav" for the
    browser reached through the site's own navigation."""
    try:
        site = _layer_key(host)
    except ValueError:
        return {}
    t = time.time() if now is None else now
    layers = _dict(_dict(_load(_state_path(site))).get("layers"))
    return {r: dict(e) for r, e in layers.items() if _known_result_key(r) and _valid_result(e, t)}


def robots_denied(host, now=None):
    """True when robots.txt refused the page reader on this site in the last 24 hours. A later result or --clear on the
    reader layer does not end it, so trawl keeps needing the owner's robots_override and the user's yes."""
    try:
        site = _layer_key(host)
    except ValueError:
        return False
    t = time.time() if now is None else now
    at = _dict(_load(_state_path(site))).get("robots_denied")
    return _finite(at) and t - LAYER_MEMORY < at <= t


def layer_dead(host, rung, now=None, how=None):
    """True when the rung (for browser: that way of reaching the site) failed or was refused here in the last 24 h."""
    e = layer_results(host, now).get(_result_key(rung, how))
    return bool(e) and e["result"] in ("failed", "refused")


def clear_layer_result(host, rung):
    """Forget the site's last result for a rung. True when there was one."""
    try:
        site = _layer_key(host)
    except ValueError:
        return False
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        layers = _dict(st.get("layers"))
        had = [layers.pop(k) for k in (rung, f"{rung}:nav") if k in layers]   # both ways of the browser layer
        if had:
            st["layers"] = layers
            _save(path, st)
    return bool(had)


def set_layer_allow(host, rung, workspace, until, reason, source="dialog"):
    """Record the user's yes to one rung on one site from one workspace until `until`. The robots rung is the robots.txt
    override. Returns the brake key."""
    if source not in CONSENT_SOURCES:
        raise ValueError(f"the source of a yes is one of {', '.join(CONSENT_SOURCES)}")
    if rung == "robots":
        return set_robots_override(host, workspace, until, reason, source=source)
    if rung not in ("reader", "script", "trawl", "browser"):
        raise ValueError(f"the {rung} layer takes no allowance")
    site = _layer_key(host)
    path = _state_path(site)
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        allows = _dict(st.get("layer_allow"))
        per_ws = _dict(allows.get(rung))
        per_ws[workspace] = {"until": float(until), "reason": reason, "set": time.time(), "source": source,
                             "kdy": time.strftime("%Y-%m-%d %H:%M")}
        allows[rung] = per_ws
        st["layer_allow"] = allows
        _save(path, st)
    return site


def clear_layer_allow(host, rung, workspace):
    """End a workspace's allowance for a rung early. True when a live one was there."""
    if rung == "robots":
        return clear_robots_override(host, workspace)
    try:
        site = _layer_key(host)
    except ValueError:
        return False
    path = _state_path(site)
    now = time.time()
    with _FileLock(path + ".lock"):
        st = _dict(_load(path))
        allows = _dict(st.get("layer_allow"))
        per_ws = _dict(allows.get(rung))
        had = per_ws.pop(workspace, None)
        if had is not None:
            allows[rung] = per_ws
            st["layer_allow"] = allows
            _save(path, st)
    return _valid_gate_allow(had, now)


def _live_layer_allows(st, now):
    """[(rung, workspace, allowance)] for the live, well-formed allowances in one brake record, robots included."""
    out = [("robots", w, o) for w, o in _live_robots_overrides(st, now)]
    for rung, per_ws in _dict(_dict(st).get("layer_allow")).items():
        if rung in ("reader", "script", "trawl", "browser"):
            out.extend((rung, w, dict(a)) for w, a in _dict(per_ws).items() if _valid_gate_allow(a, now))
    return sorted(out, key=lambda x: (LAYERS.index(x[0]), x[1]))


def layer_allow_for(host, rung, workspace, now=None):
    """The workspace's live allowance for the rung on the site (until, reason, set), or None."""
    try:
        site = _layer_key(host)
    except ValueError:
        return None
    t = time.time() if now is None else now
    return next((a for r, w, a in _live_layer_allows(_load(_state_path(site)), t) if r == rung and w == workspace),
                None)


def list_layer_allows(now=None):
    """[(site, rung, workspace, allowance)] for every live layer allowance in this process's state folder."""
    d = _state_dir()
    t = time.time() if now is None else now
    out = []
    for f in sorted(os.listdir(d)) if d else []:
        if f.endswith(".json"):
            out.extend((f[:-5], r, w, a) for r, w, a in _live_layer_allows(_load(os.path.join(d, f)), t))
    return out


def stopped_until(host):
    """When the site's stop ends (in any state folder or older per-host record), or None. Reserves no turn."""
    group_name, _ = _site_group(host)
    if not group_name:
        return None
    now = time.time()
    st = _load(_state_path(group_name))
    live = st if st.get("stop", 0) > now else _stop_elsewhere(group_name, now)
    return live["stop"] if live else None


@_old_kwargs(duvod="reason")
def stop_site(host, reason, layer="reader"):
    """Record a refusal and stop the site. `layer` is the access rung that was refused (LAYERS): the stop holds for that
    rung and every rung below it. Raises Stopped."""
    if layer not in LAYER_RANK:
        raise ValueError(f"unknown layer {layer!r}; one of {', '.join(LAYERS)}")
    group_name, _ = _site_group(host)
    if not group_name:
        return
    path = _state_path(group_name)
    elsewhere = None
    with _FileLock(path + ".lock"):
        st = _load(path)
        now = time.time()
        elsewhere = _stop_elsewhere(group_name, now)
        live = st if st.get("stop", 0) > now else elsewhere
        # an already stopped site (in any folder) = reply to a concurrent request, not a new refusal, unless the
        # refusal came from a rung above the one the stop holds
        if not live or _stop_rank(live) < LAYER_RANK[layer]:
            refusals = _recent_refusals([st, *_other_states(group_name)], now) + [now]   # every copy's refusals count
            until = now + STOP_DURATIONS[min(len(refusals), len(STOP_DURATIONS)) - 1]
            st.update({"stop": max(until, live["stop"]) if live else until, "duvod": reason,   # state keys: shared on disk
                       "kdy": time.strftime("%Y-%m-%d %H:%M"), "odmitnuti": refusals, "poradi": len(refusals),
                       "layer": layer})
            _save(path, st)
    if st.get("stop", 0) > now:
        _mirror_stop(group_name, st)
    _announce(group_name, st if st.get("stop", 0) > now else elsewhere)
    raise Stopped(EXIT_CODE)


class BookingRefused(Exception):
    """A browser batch does not fit the portal's budget yet (not a stop: wait and try later)."""


def _browser_entry(host):
    """The host's own (views per hour, seconds between batches) in BROWSER_LIMITS, or None."""
    group_name, _ = _site_group(host)
    for suffix, limits in BROWSER_LIMITS.items():
        if group_name and (group_name == suffix or group_name.endswith("." + suffix)):
            return limits
    return None


def has_browser_limits(host):
    """True when the host's group has its own entry in BROWSER_LIMITS."""
    return _browser_entry(host) is not None


def browser_limits(host):
    """(views per hour, seconds between batches) for browser downloads from this host."""
    return _browser_entry(host) or (BROWSER_PER_HOUR, BROWSER_BATCH_PAUSE)


_VIEW_KEYS = ("browser_views", "arko_views", "fsfilm_frames")


def _booked(st, now):
    """(time of the last batch, views in the last hour, end of the running batch) from one state file. Older fr arko
    and fr fsfilm copies append to arko_views and fsfilm_frames, which this module keeps equal to browser_views, so the
    longest list of last-hour views holds every booking. fsfilm_next_batch is when an older fr fsfilm copy lets the
    next batch start."""
    views = max(([x for x in st.get(k, []) if x > now - 3600] for k in _VIEW_KEYS), key=len)
    last = max(st.get("browser_last_batch", 0), st.get("arko_last_batch", 0))
    return last, views, max(st.get("browser_busy_until", 0), st.get("fsfilm_next_batch", 0))


def book_views(host, count, per_hour=None, batch_pause=None, now=None, batch_seconds=0):
    """Book `count` browser views on the portal in the shared state, for every session on the machine.

    Raises Stopped while the portal is stopped (in any state folder or older per-host file), BookingRefused within
    `batch_pause` seconds of the previous batch, before a previous batch booked with `batch_seconds` (how long the batch
    will take to download) has had time to finish, or when the batch would pass `per_hour` views in the last hour
    (views booked in every state folder count), and ValueError for a count outside 1..per_hour. Other folders are read without
    their locks (see _mirror_stop), so two sessions on different folders booking at the same moment can both fit.
    Returns (views booked in the last hour including this batch, per_hour)."""
    group_name, _ = _site_group(host)
    if not group_name:
        return 0, 0
    default_hour, default_pause = browser_limits(host)
    per_hour = default_hour if per_hour is None else per_hour
    batch_pause = default_pause if batch_pause is None else batch_pause
    if not 1 <= count <= per_hour:   # waiting would never make it fit
        raise ValueError(f"{group_name}: book 1 to {per_hour} views at a time")
    path = _state_path(group_name)
    t = time.time() if now is None else now
    with _FileLock(path + ".lock"):
        st = _load(path)
        stopped = st if st.get("stop", 0) > t else _stop_elsewhere(group_name, t)
        if stopped:
            _announce(group_name, stopped)
            raise Stopped(EXIT_CODE)
        last, own, busy = _booked(st, t)
        recent = list(own)
        for other in (_load(p) for p in _budget_paths(group_name)):
            other_last, other_views, other_busy = _booked(other, t)   # a session using another state folder (sandbox fallback)
            last, recent, busy = max(last, other_last), recent + other_views, max(busy, other_busy)
        recent.sort()
        next_at = max(last + batch_pause, busy)
        if t < next_at:
            raise BookingRefused(f"{group_name}: pause between batches; next batch from {_fmt_time(next_at)}")
        if len(recent) + count > per_hour:
            free_at = recent[len(recent) + count - per_hour - 1] + 3600
            raise BookingRefused(f"{group_name}: at most {per_hour} views per hour for all sessions; "
                                 f"{count} more views from {_fmt_time(free_at)}")
        # arko_* and fsfilm_* mirror browser_* so older fr arko and fr fsfilm copies, which read only their own keys,
        # see this booking too
        st["browser_views"] = st["arko_views"] = st["fsfilm_frames"] = own + [t] * count
        st["browser_last_batch"] = st["arko_last_batch"] = t
        st["browser_busy_until"] = t + batch_seconds
        st["fsfilm_next_batch"] = st["browser_busy_until"]
        _save(path, st)
    return len(recent) + count, per_hour


_FAILURES_KEY = "connection_failures"   # times of the recent failed connections, in the group's state file


def _connection_failed(host, e):
    """Count a failed connection in the shared state: every `brake.py curl` is a new process, so a count kept in memory
    would always start from zero. Failures older than CONNECTION_FAILURE_WINDOW no longer count."""
    group_name, _ = _site_group(host)
    if not group_name:
        return
    path = _state_path(group_name)
    with _FileLock(path + ".lock"):
        st = _load(path)
        now = time.time()
        times = [t for t in st.get(_FAILURES_KEY, []) if t > now - CONNECTION_FAILURE_WINDOW] + [now]
        if len(times) >= CONNECTION_FAILURES:
            st.pop(_FAILURES_KEY, None)   # the stop takes over; after it the count starts again
        else:
            st[_FAILURES_KEY] = times
        _save(path, st)
    if len(times) >= CONNECTION_FAILURES:
        stop_site(host, f"{CONNECTION_FAILURES} failed connections in a row ({type(e).__name__}); "
                        "the archive is not responding or has blocked us")


def _forget_failures(group_name):
    """A real response: the failed connections no longer count as "in a row". The lock is taken only when there is a
    count, so ordinary responses (tiles at 10 per s) do not write the state file."""
    path = _state_path(group_name)
    if _FAILURES_KEY not in _load(path):
        return
    with _FileLock(path + ".lock"):
        st = _load(path)
        if st.pop(_FAILURES_KEY, None) is not None:
            _save(path, st)


# Kramerius: a 403 on pages, OCR and images of a non-public work (copyright, licence) is not a block; the work is just
# not freely available. Stopping the whole site for hours because of it would also stop the public works.
KRAMERIUS = re.compile(r"kramerius|(^|\.)(ndk|digitalniknihovna|ceskadigitalniknihovna)\.cz$", re.I)   # CDK: api.ceskadigitalniknihovna.cz
KRAMERIUS_WORK = re.compile(r"/(item|uuid)[/:].*/(ocr|streams|full|image|thumb|preview|foxml)|/iiif/|/ocr\b|/img\b", re.I)


@_old_kwargs(obrazek="image", telo="body", cesta="url_path")
def check_response(host, status, image, body=None, url_path=None):
    group_name, _ = _site_group(host)
    if not group_name:
        return
    if status:   # curl reports a connection that failed as code 0
        _forget_failures(group_name)
    if status == 403 and url_path and KRAMERIUS.search(host or "") and KRAMERIUS_WORK.search(url_path):
        print(f"brake: HTTP 403 from {host}: the work is not publicly available (licence), this is not a block; "
              "not stopping the site. Non-public works can only be read in the library's reading room.", file=sys.stderr)
        return
    src = _sources.source_for(host)
    if status in (429, 503) or (status == 403 and (not image or (src and src.consent_per_tool))):
        stop_site(host, f"HTTP {status}")
    pattern = BAN_TEXT.get(group_name)
    if pattern and body and pattern.search(body):
        stop_site(host, "the page reports a block")


# --- brake for http.client: covers urllib, requests and your own scripts without changes ------------------------
def _host(conn):
    return getattr(conn, "_tunnel_host", None) or getattr(conn, "_brake_host", None) or conn.host


def _proxy_target(url):
    """Match urllib's direct host decoding once, without decoding the path or changing the request target."""
    try:
        target = urlsplit(url)
        host = target.hostname
        if host and "%" not in target.netloc:
            return target, host
        # Only accept escapes in a DNS name. Reject delimiters, invalid escapes and further encoding.
        if host and "%" in host and target.username is None and (target.port is None or target.port > 0):
            decoded = unquote(host)
            if re.fullmatch(rf"{_LABEL}(?:\.{_LABEL})*\.?", decoded, re.ASCII):
                return target, decoded.lower()
    except ValueError:   # malformed authority or port
        pass
    print("brake: cannot determine the archive host for this HTTP request", file=sys.stderr)
    raise Stopped(EXIT_CODE)


try:   # shared image cache (tools/cache.py); without it the brake still works, just without the savings
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cache as _image_cache
except Exception:   # noqa: BLE001 - older project without cache.py
    _image_cache = None
finally:
    sys.path.pop(0)


def _full_url(conn, url):
    if "://" in url:
        return url
    https = isinstance(conn, getattr(http.client, "HTTPSConnection", ()))
    port = getattr(conn, "_tunnel_port", None) or conn.port
    default_port = 443 if https else 80
    return f"{'https' if https else 'http'}://{_host(conn)}{'' if not port or port == default_port else f':{port}'}{url}"


@_old_kwargs(velikost="size", z_disku="from_disk")
def count_image(host, size, from_disk=True):
    """Statistics for brake.py status: an image taken from the cache instead of the archive (from_disk=True), or downloaded
    from the archive and saved to the cache (from_disk=False). ebadatelna.py and cache.py (browser scans) call it too."""
    group_name, _ = _site_group(host)
    if not group_name:
        return
    count_key, mb = ("z_mezipameti", "usetreno_mb") if from_disk else ("stazeno", "stazeno_mb")
    path = _state_path(group_name)
    try:
        with _FileLock(path + ".lock"):
            st = _load(path)
            st[count_key] = st.get(count_key, 0) + 1
            st[mb] = round(st.get(mb, 0) + size / 1024 ** 2, 2)
            st.setdefault("pocitano_od", time.strftime("%Y-%m-%d"))
            _save(path, st)
    except OSError:
        pass


_count_image = count_image


class _FakeSocket:   # "socket" for a response from the cache
    def __init__(self, data):
        self.data = data

    def makefile(self, *a, **k):
        return io.BytesIO(self.data)


def _response_from_disk(path):
    data = open(path, "rb").read()
    ctype = {".jpg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".tif": "image/tiff",
           ".webp": "image/webp"}.get(os.path.splitext(path)[1], "application/octet-stream")
    head = (f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\nContent-Length: {len(data)}\r\n"
             "X-Rodokmen: mezipamet\r\n\r\n").encode()
    r = http.client.HTTPResponse(_FakeSocket(head + data), method="GET")
    r.begin()
    return r, len(data)


def _install_http_brake():
    C = http.client.HTTPConnection
    if getattr(C, "_slusne", False):   # the marker keeps its old name: another copy of the brake checks it (issue #17)
        return
    put, get, connect = C.putrequest, C.getresponse, C.connect
    putheader, endheaders, send = C.putheader, C.endheaders, C.send
    DIRECT_CLASSES = (C, getattr(http.client, "HTTPSConnection", C))   # response from disk only for urllib (not urllib3 and the like)

    def putrequest(self, method, url, skip_host=False, *a, **k):
        # http.client has no forward-proxy flag. The engine's direct callers use origin-form paths.
        # An absolute HTTP target names the destination, even if a caller connects to a different host.
        self._brake_host = None
        host_header = None
        path = url
        if url[:7].lower() == "http://" and not getattr(self, "_tunnel_host", None):
            target, self._brake_host = _proxy_target(url)
            path = (target.path or "/") + ("?" + target.query if target.query else "")
            # http.client can mistake a percent escape for an IPv6 zone when generating Host.
            if "%" in target.netloc and not skip_host and self._http_vsn == 11:
                host_header = target.netloc
                skip_host = True
        host = _host(self)
        self._brake_image = is_image(path, host)
        self._brake_path = path
        self._brake_cached = self._brake_save_full = None
        check_banned(host, path)
        if _image_cache and method == "GET" and self._brake_image and _site_group(host)[0]:
            full = _full_url(self, url)
            cached = _image_cache.find_url(full) if type(self) in DIRECT_CLASSES else None
            if cached:   # from the cache: nothing goes to the archive, no brake wait either
                self._brake_cached = cached
                return None
            self._brake_save_full = full
        wait_turn(host, self._brake_image)
        # A workspace allowance can expire or be revoked while waiting for the slot.
        check_banned(host, path)
        result = put(self, method, url, skip_host, *a, **k)
        if host_header:
            self.putheader("Host", host_header)
        return result

    def putheader_(self, *a, **k):
        return None if getattr(self, "_brake_cached", None) else putheader(self, *a, **k)

    def endheaders_(self, *a, **k):
        return None if getattr(self, "_brake_cached", None) else endheaders(self, *a, **k)

    def send_(self, data, *a, **k):
        return None if getattr(self, "_brake_cached", None) else send(self, data, *a, **k)

    def connect_(self):
        if getattr(self, "_brake_cached", None):
            return None
        try:
            return connect(self)
        except (ConnectionRefusedError, ConnectionResetError, TimeoutError, socket.timeout) as e:
            _connection_failed(_host(self), e)
            raise

    def getresponse(self):
        cached = getattr(self, "_brake_cached", None)
        if cached:
            self._brake_cached = None
            r, size = _response_from_disk(cached)
            _count_image(_host(self), size)
            return r
        try:
            r = get(self)
        except (TimeoutError, socket.timeout) as e:   # connected, but no response came (the archive "hangs")
            _connection_failed(_host(self), e)
            raise
        host, img = _host(self), getattr(self, "_brake_image", False)
        body = None
        group_name, _ = _site_group(host)
        if group_name in BAN_TEXT and r.status == 200 and "html" in (r.getheader("Content-Type") or ""):
            body = r.read()             # read it and put it back so the caller gets the whole body
            r.fp, r.length, r.chunked, r.will_close = io.BytesIO(body), len(body), False, True
        check_response(host, r.status, img, body, getattr(self, "_brake_path", None))
        full = getattr(self, "_brake_save_full", None)
        if full and r.status == 200 and not r.getheader("Content-Encoding"):
            declared_len = r.getheader("Content-Length")
            data = r.read()             # save the image and return all of it to the caller
            r.fp, r.length, r.chunked, r.will_close = io.BytesIO(data), len(data), False, True
            declared_len = int(declared_len) if declared_len and declared_len.strip().isdigit() else None
            if _image_cache.save_url(full, data, declared_len):   # complete images only (length, end marker)
                count_image(host, len(data), from_disk=False)
        return r

    C.putrequest, C.getresponse, C.connect, C._slusne = putrequest, getresponse, connect_, True
    C.putheader, C.endheaders, C.send = putheader_, endheaders_, send_


# --- brake for subprocesses: curl, python and bash started from Python (they don't inherit the http.client patch) --
_direct = threading.local()   # calls to the real curl and bash from this brake are not rewritten


def _rewrite_argv(argv):
    prog = os.path.basename(str(argv[0])).lower()
    prog = prog[:-4] if prog.endswith(".exe") else prog
    me = [sys.executable, "-I", "-X", "utf8", os.path.abspath(__file__)]
    if prog == "curl":
        return me + ["curl", *argv[1:]]
    if prog in ("bash", "sh") and len(argv) > 1:
        return me + ["bash", *argv[1:]]
    if re.fullmatch(r"python[\d.]*|pythonw[\d.]*|py", prog):
        i = 1
        while i < len(argv):
            a = str(argv[i])
            if a in ("-X", "-W"):
                i += 2
                continue
            if a == "-m":
                return argv
            if a in ("-c", "-") or not a.startswith("-"):
                break
            i += 1
        if i < len(argv) and os.path.basename(str(argv[i])) not in ("brake.py", "slusne.py"):
            return argv[:i] + [os.path.abspath(__file__)] + argv[i:]
    return argv


def _install_subprocess_brake():
    P = subprocess.Popen
    if getattr(P, "_slusne", False):
        return
    init = P.__init__

    def init_(self, args, *a, **k):
        if isinstance(args, (list, tuple)) and args and not k.get("shell") and not getattr(_direct, "active", False):
            args = _rewrite_argv(list(args))
        init(self, args, *a, **k)

    P.__init__, P._slusne = init_, True


def _without_rewrite(func, *a, **k):
    _direct.active = True
    try:
        return func(*a, **k)
    finally:
        _direct.active = False


_install_http_brake()
_install_subprocess_brake()


# --- wrapper for scripts, curl and bash ----------------------------------------------------------------------------
def _find_curl():
    """A curl that runs, and whether it supports %{stderr} (since 7.63). On Windows, after Git's curl, also the system
    curl.exe, because Smart App Control blocks running curl from Git (WinError 4551)."""
    candidates = [_env("GENEALOGY_BRAKE_CURL", "SLUSNE_CURL"), shutil.which("curl")]
    if os.name == "nt":
        candidates.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe"))
    errs = []
    for c in dict.fromkeys(k for k in candidates if k):
        try:
            v = _without_rewrite(subprocess.run, [c, "--version"], capture_output=True, text=True).stdout
        except OSError as e:
            errs.append(f"{c}: {e}")
            continue
        m = re.match(r"curl (\d+)\.(\d+)", v)
        return c, bool(m) and (int(m.group(1)), int(m.group(2))) >= (7, 63)
    sys.exit("brake: cannot run curl" + (" (" + "; ".join(errs) + ")" if errs else ": it is not installed") +
             ". On Windows, set this in .claude/settings.json: \"env\": {\"GENEALOGY_BRAKE_CURL\": \"C:\\\\Windows\\\\System32\\\\curl.exe\"}.")


def _bash_path():
    """bash for running the script; on Windows not C:\\Windows\\System32\\bash.exe (that is WSL, another system) but Git Bash."""
    if os.name != "nt":
        return shutil.which("bash") or "bash"
    for d in os.environ.get("PATH", "").split(os.pathsep):
        b = os.path.join(d, "bash.exe")
        if os.path.isfile(b) and "system32" not in b.lower() and "windowsapps" not in b.lower():
            return b
    git = shutil.which("git")
    if git:
        for b in (os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe"),
                  os.path.join(os.path.dirname(git), "bash.exe")):
            if os.path.isfile(b):
                return b
    return "bash"


# curl options that take a value (which is then not an address); short ones can be combined ("-sSLo file")
_CURL_VALUE_OPTS = {"--output", "--header", "--user-agent", "--data", "--data-raw", "--data-binary", "--data-urlencode",
                 "--data-ascii", "--json", "--referer", "--user", "--proxy", "--write-out", "--cookie", "--cookie-jar",
                 "--request", "--upload-file", "--form", "--form-string", "--max-time", "--range", "--config",
                 "--connect-timeout", "--retry", "--retry-delay", "--retry-max-time", "--limit-rate", "--continue-at",
                 "--output-dir", "--resolve", "--connect-to", "--cacert", "--capath", "--cert", "--key", "--dump-header",
                 "--speed-limit", "--speed-time", "--max-filesize", "--max-redirs", "--time-cond", "--interface",
                 "--proto", "--proto-redir", "--stderr", "--trace", "--trace-ascii", "--etag-save", "--etag-compare"}
_CURL_SHORT_VALUE_OPTS = set("oHAdeuxwbcXTFmrKCDEYyz")
_BARE_HOST = re.compile(r"(?i)^[a-z0-9-]+(\.[a-z0-9-]+)+\.?(:\d+)?([/?#].*)?$")   # www.mza.cz/... without https://


def _curl_urls(args):
    """Addresses in a curl command: [(index, address for the brake)]; an address without a scheme gets http:// (that is how curl reads it)."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--url" and i + 1 < len(args):
            u = args[i + 1]
            out.append((i + 1, u if "://" in u else "http://" + u))
            i += 2
            continue
        if a.startswith("--url="):
            u = a[6:]
            out.append((i, u if "://" in u else "http://" + u))
        elif a.startswith("--"):
            if a in _CURL_VALUE_OPTS:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            k = a[1:]
            for j, c in enumerate(k):
                if c in _CURL_SHORT_VALUE_OPTS:
                    if j == len(k) - 1:
                        i += 1   # the value is the next argument
                    break        # otherwise the value is attached ("-ofile")
        elif re.match(r"(?i)https?://", a):
            out.append((i, a))
        elif _BARE_HOST.match(a):
            out.append((i, "http://" + a))
        i += 1
    return out


def _curl(args):
    real, has_stderr = _find_curl()
    if not any(a in ("-A", "--user-agent") or a.startswith("--user-agent=") or re.match(r"(?i)\s*user-agent\s*:", a)
               for a in args):
        args = ["-A", UA, *args]   # identify as the tools do; some archives refuse the default "curl/..." (403)
    urls = [u for _, u in _curl_urls(args)]
    if len(urls) > 1:   # curl would send them back to back, the brake could neither wait nor stop
        print("brake: one curl = one address. Download several scans one after another (each through the brake).", file=sys.stderr)
        return 2
    globoff = any(a in ("-g", "--globoff") or (re.match(r"-[a-zA-Z]+$", a) and "g" in a) for a in args)
    if urls and not globoff and re.search(r"[\[\]{}]", urls[0]):   # a [1-200] / {a,b} range = many requests at once
        print("brake: [..] and {..} ranges in an address are not allowed (curl would download them all at once). Download "
              "scans one after another, or add -g if the bracket is literally part of the address.", file=sys.stderr)
        return 2
    for u in urls:
        wait_turn(u)
    # your own -w: the brake joins it with its marker (curl uses only the last -w); -w @file and old curl get no marker
    marker = "%{stderr}\n@@brake %{http_code} %{url_effective}\n"
    w_idx = [i for i, a in enumerate(args) if a in ("-w", "--write-out") or a.startswith("--write-out=")]
    own_w = None
    if w_idx:
        i = w_idx[-1]
        own_w = args[i][len("--write-out="):] if args[i].startswith("--write-out=") else (args[i + 1] if i + 1 < len(args) else "")
        if not own_w.startswith("@"):
            args = [a for j, a in enumerate(args) if j not in w_idx and not (j - 1 in w_idx and not args[j - 1].startswith("--write-out="))]
    if not has_stderr or (own_w or "").startswith("@"):
        extra = []
    else:
        extra = ["-w", (own_w or "") + marker]
    if any(a.startswith("--retry") for a in args):   # curl would repeat after a 429/503 or a failed connection by itself,
        extra += ["--retry", "0"]                    # past the brake; the last --retry wins
    end = args.index("--") if "--" in args else len(args)   # after "--" curl reads only addresses
    p = _without_rewrite(subprocess.run, [real, *args[:end], *extra, *args[end:]], stderr=subprocess.PIPE)
    err = p.stderr.decode("utf-8", "replace").replace("\r\n", "\n")   # curl on Windows writes \r\n to stderr
    codes = re.findall(r"^@@brake (\d+) (\S*)$", err, re.M)
    sys.stderr.write(re.sub(r"\n?@@brake \d+ \S*\n", "", err))
    for code, url in codes:
        check_response(urlsplit(url).hostname, int(code), is_image(url), url_path=urlsplit(url).path)
    if p.returncode in (7, 28, 35, 56) and urls:   # could not connect / timeout / connection broken
        _connection_failed(urlsplit(urls[0]).hostname, ConnectionError(f"curl code {p.returncode}"))
    elif p.returncode == 0 and urls and not codes and _site_group(urlsplit(urls[0]).hostname)[0]:
        _forget_failures(_site_group(urlsplit(urls[0]).hostname)[0])   # no marker (old curl, -w @file), but it answered
    return p.returncode


def _posix(p):
    """Path for Git Bash: C:\\Users\\x -> /c/Users/x (unchanged outside Windows)."""
    if os.name != "nt":
        return p
    p = p.replace("\\", "/")
    return "/" + p[0].lower() + p[2:] if re.match(r"[A-Za-z]:", p) else p


def _bash(args):
    shim = tempfile.mkdtemp(prefix="brake_")
    try:
        me = os.path.abspath(__file__)
        with open(os.path.join(shim, "curl"), "w", encoding="utf-8", newline="\n") as f:
            py, me_ = sys.executable.replace("\\", "/"), me.replace("\\", "/")   # Git Bash: forward slashes instead of backslashes
            f.write(f'#!/bin/sh\nexec "{py}" -I -X utf8 "{me_}" curl "$@"\n')
        os.chmod(os.path.join(shim, "curl"), 0o755)
        # Git\bin\bash.exe (the only bash available from PowerShell) rebuilds PATH and the real curl would come before
        # the substitute. Every non-interactive bash (nested `bash -c` too) reads BASH_ENV after that, so it puts the substitute back in front.
        with open(os.path.join(shim, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f'PATH="{_posix(shim)}:$PATH"; export PATH\n')
        try:
            real_curl = _find_curl()[0]   # the real curl that runs (the substitute comes first in PATH)
        except SystemExit:
            real_curl = ""                 # the script may not need curl; if it does, the substitute curl prints the message
        state = _state_dir() or STATE_DIR   # older copies run from the script read SLUSNE_STAV, newer ones the English name
        env = dict(os.environ, GENEALOGY_BRAKE_CURL=real_curl, SLUSNE_CURL=real_curl,
                   GENEALOGY_BRAKE_STATE=state, SLUSNE_STAV=state,
                   PATH=shim + os.pathsep + os.environ.get("PATH", ""), BASH_ENV=_posix(os.path.join(shim, "env.sh")))
        return _without_rewrite(subprocess.run, [_bash_path(), *args], env=env).returncode
    finally:
        shutil.rmtree(shim, ignore_errors=True)


def _run_script(args):
    import runpy
    if args[0] in ("-", "-c"):   # code from stdin (heredoc) or from an argument
        code = sys.stdin.read() if args[0] == "-" else (args[1] if len(args) > 1 else "")
        sys.argv = [args[0], *args[2 if args[0] == "-c" else 1:]]
        exec(compile(code, "<stdin>" if args[0] == "-" else "<string>", "exec"), {"__name__": "__main__"})
        return 0
    if args[0] == "-m":
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(args)
        sys.path.insert(0, os.path.dirname(os.path.abspath(args[0])))
        runpy.run_path(args[0], run_name="__main__")
    return 0


def _status():
    print(f"Limits: request 1 per {REQUEST_GAP:g} s, image 1 per {IMAGE_GAP:g} s; per site: " +
          ", ".join(f"{k} {v[0]:g}/{v[1]:g} s" for k, v in LIMITS.items()))
    print("No scripts allowed: " + ", ".join(BANNED) + " (browser only; MZA allows book search by script, see --help)")
    d = _state_dir()
    print("State:", d or "in process memory only (the folder is not writable)")
    none_stopped, now = True, time.time()
    others = _other_state_dirs()
    if others:
        print("Also checked for stops:", ", ".join(others))
    by_site = {}   # file name -> the state files for this site, this process's folder first
    for folder in ([d] if d else []) + others:
        for f in sorted(os.listdir(folder)):
            if f.endswith(".json"):
                by_site.setdefault(f, []).append(_load(os.path.join(folder, f)))
    for f, states in sorted(by_site.items()):
        live = [s for s in states if s.get("stop", 0) > now]
        st = max(live, key=lambda s: s["stop"]) if live else states[0]
        booked = [x for s in states for x in _booked(s, now)[1]]   # every folder, as book_views counts them
        if not live and not booked and d and not os.path.exists(os.path.join(d, f)):
            continue   # another folder only matters for its live stops and bookings
        refusals = _recent_refusals(states, now)
        if live:
            none_stopped = False
            layer = st.get("layer") if isinstance(st.get("layer"), str) and st.get("layer") in LAYER_RANK else "reader"
            print(f"  STOPPED {f[:-5]} until {_fmt_time(st['stop'])}: {st.get('duvod', '')} (since {st.get('kdy', '?')}, "
                  f"refusal no. {st.get('poradi', 1)} within 24 h; holds the {layer} layer and below)")
        elif refusals:
            next_stop = STOP_DURATIONS[min(len(refusals) + 1, len(STOP_DURATIONS)) - 1]
            next_stop_text = f"{next_stop // 60} min" if next_stop < 3600 else f"{next_stop // 3600} h"
            print(f"  {f[:-5]}: {len(refusals)} refusals within 24 h (last {_fmt_time(refusals[-1])}), "
                  f"the next stop would last {next_stop_text}")
        if booked:
            print(f"  {f[:-5]}: {len(booked)} browser views booked in the last hour (limit {browser_limits(f[:-5])[0]})")
        ov = next((s.get("override") for s in states if isinstance(s.get("override"), dict)
                   and s["override"].get("until", 0) > now), None)
        if ov:
            print(f"  {f[:-5]}: VPN override for the page reader until {_fmt_time(ov['until'])} "
                  f"(set {ov.get('kdy', '?')}): {ov.get('reason', '')}")
        live_robots = {w: o for st in states for w, o in _live_robots_overrides(st, now)}
        for workspace, ov in sorted(live_robots.items()):
            src = "from the chat" if ov.get("source") == "chat" else "in the question dialog"
            print(f"  {f[:-5]}: robots.txt override for the page reader, {workspace}, until {_fmt_time(ov['until'])} "
                  f"(set {ov.get('kdy', '?')}, {src}): {ov.get('reason', '')}")
        for rung, e in sorted({r: e for st in states for r, e in _dict(_dict(st).get("layers")).items()
                               if _known_result_key(r) and _valid_result(e, now)}.items()):
            name = f"browser ({e.get('how') if e.get('how') in HOWS else 'url'})" if rung.startswith("browser") else rung
            print(f"  {f[:-5]}: {name} layer {e['result']} at {_fmt_time(e['at'])}: {e.get('why', '')}")
        layer_allows = {(r, w): a for st in states for r, w, a in _live_layer_allows(st, now) if r != "robots"}
        for (rung, workspace), allow in sorted(layer_allows.items(), key=lambda x: x[0]):
            src = "from the chat" if allow.get("source") == "chat" else "in the question dialog"
            print(f"  {f[:-5]}: {rung} layer allowed for {workspace} until {_fmt_time(allow['until'])} "
                  f"(set {allow.get('kdy', '?')}, {src}): {allow.get('reason', '')}")
        live_allows = {(k, s, w): a for st in states for k in ALLOW_KINDS for s, w, a in _live_gate_allows(st, now, k)}
        for (kind, source, workspace), allow in sorted(live_allows.items(), key=lambda x: x[0]):
            print(f"  {f[:-5]}: {ALLOW_KINDS[kind]} on {source} for {workspace} until {_fmt_time(allow['until'])} "
                  f"(set {allow.get('kdy', '?')}): {allow.get('reason', '')}")
    if none_stopped:
        print("  no site is stopped")
    _cache_status(d)


def _cache_status(d):
    """How many images were downloaded from the archive and how often they came from disk instead (tools/cache.py)."""
    sites = [(f[:-5], _load(os.path.join(d, f))) for f in sorted(os.listdir(d)) if f.endswith(".json")] if d else []
    sites = [(w, st) for w, st in sites if st.get("z_mezipameti") or st.get("stazeno")]
    if not sites:
        return
    since = min(st.get("pocitano_od", "?") for _, st in sites)
    print(f"Image cache (tools/cache.py), counted since {since}:")
    total_dl = total_disk = total_dl_mb = total_disk_mb = 0
    for w, st in sites:
        dl, disk, dl_mb, disk_mb = st.get("stazeno", 0), st.get("z_mezipameti", 0), st.get("stazeno_mb", 0), st.get("usetreno_mb", 0)
        total_dl, total_disk = total_dl + dl, total_disk + disk
        total_dl_mb, total_disk_mb = total_dl_mb + dl_mb, total_disk_mb + disk_mb
        print(f"  {w}: from the archive {dl}x ({_mb(dl_mb)}), from disk {disk}x ({_mb(disk_mb)}){_saved_share(dl, disk)}")
    if len(sites) > 1:
        print(f"  total: from the archive {total_dl}x ({_mb(total_dl_mb)}), from disk {total_disk}x ({_mb(total_disk_mb)})"
              f"{_saved_share(total_dl, total_disk)}")


def _mb(m):
    return f"{m:.0f} MB" if m >= 10 else f"{m:.1f} MB"


def _saved_share(z, d):
    """Share of image requests the archive did not get thanks to the cache."""
    return f", {100 * d / (z + d):.0f} % of downloads saved" if z + d else ""


def _unblock(site=None):
    d = _state_dir()
    cleared = set()
    for folder in ([d] if d else []) + _other_state_dirs():
        cleared |= _unblock_in(folder, site)
    for name in sorted(cleared):
        print("unblocked:", name)


def _unblock_in(d, site):
    cleared = set()
    group_name = _site_group(site)[0] if site else None
    own_file = _state_file(group_name)[:-5] if group_name else None   # the name as it is on disk ("a b" -> "a_b")
    for f in os.listdir(d):
        if f.endswith(".json") and (not site or f[:-5] in (site, group_name, own_file) or
                                    (group_name and _site_group(f[:-5])[0] == group_name)):
            path = os.path.join(d, f)
            with _FileLock(path + ".lock"):
                st = _load(path)
                if st.pop("stop", 0) > time.time():   # an expired stop is just tidied away
                    cleared.add(f[:-5])
                    st["odmitnuti"] = st.get("odmitnuti", [])[:-1]   # it was our mistake, so it doesn't count towards longer stops
                if site and _is_mistake(f[:-5], st):
                    os.remove(path)   # an entry for something that is no site ("--help"): nothing to keep
                    cleared.add(f[:-5])
                else:
                    _save(path, st)
    return cleared


_LABEL = r"[^\W_](?:(?:[^\W_]|-)*[^\W_])?"
_HOST_NAME = re.compile(rf"(?:{_LABEL}\.)+(?=[^.]*[^\W\d_]){_LABEL}")   # at least one dot; the last label is no number


def _is_site(host):
    """A host name, an IP address or the name of a brake group."""
    if host in GROUPS.values() or any(host == v or host.endswith("." + v) for v in UNBRAKED):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return len(host) <= 253 and bool(_HOST_NAME.fullmatch(host))


def _is_mistake(name, st):
    """A record that no site can own and that holds nothing but a stop. The file name has "_" for every character a
    file name can't take, so an international host or an IPv6 address is recognised with those put back."""
    name = name.split(PROXY_ROUTE)[0]
    return not (_is_site(name.replace("_", "x")) or _is_site(name.replace("_", ":"))
                or set(st) - {"stop", "duvod", "kdy", "odmitnuti", "poradi", "layer"})


def _cli_site(arg):
    """The host named on the command line; anything else ends the command before it writes to the shared state."""
    try:
        host = (urlsplit(arg if "//" in arg else "//" + arg).hostname or "").rstrip(".")
    except ValueError:
        host = ""
    if not _is_site(host):
        sys.exit(f"brake: {arg!r} is not a host name or an address with one, so nothing was recorded. "
                 "Give for example archives.example.org or https://archives.example.org/page")
    return host


_USAGE = {
    "status": "status\n  Show the limits, the stopped sites and the live allowances.",
    "unblock": "unblock [site]\n  Lift the stop on one site, or every stop without a site. Only when you know why it "
               "happened.\n  For a mistaken entry whose name looks like an option: unblock -- --help",
    "stop": "stop <site or address> [reason] [--layer reader|robots|script|trawl|browser]\n  Record by hand that the archive "
            "refused us (HTTP 403, 429, 503). It stops every process on the machine,\n  for that access layer and the "
            "ones below it (default reader).",
    "book": "book <site or address> <number of views>\n  Book a batch of browser downloads in the shared budget. "
            "Exit 2: not yet, exit 3: the site is stopped.",
    "curl": "curl <curl arguments>\n  Run curl for one address under the shared brake.",
    "bash": "bash <script.sh> [arguments]\n  Run a shell script; curl inside it goes through the brake.",
}


def _wants_help(cmd, rest):
    """--help or -h for the subcommand itself. After curl and bash only as the sole argument (they have their own -h)."""
    flags = ("-h", "--help")
    if cmd in ("curl", "bash", "sh"):
        return len(rest) == 1 and rest[0] in flags
    return cmd in _USAGE and any(a in flags for a in (rest[:rest.index("--")] if "--" in rest else rest))


def main(argv):
    for s in (sys.stdout, sys.stderr):   # non-ASCII messages on Windows without -X utf8 too (e.g. from curl() in ahmp_search.sh)
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdin, "reconfigure"):   # code from stdin ("brake.py -") is UTF-8, not cp1250 on Windows
        sys.stdin.reconfigure(encoding="utf-8-sig")
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    cmd = _CLI_ALIASES.get(cmd, cmd)
    if _wants_help(cmd, rest):
        print("usage: brake.py " + _USAGE["bash" if cmd == "sh" else cmd])
        return 0
    if cmd == "status":
        return _status()
    if cmd == "unblock":
        if rest[:1] == ["--"]:
            rest = rest[1:]
            if not rest:   # without a name it would lift every stop
                sys.exit("brake: give the name of the entry after --")
        return _unblock(rest[0] if rest else None)
    if cmd == "stop":   # a refusal the brake cannot see itself (browser); same stop as for scripts
        layer = "reader"
        if "--layer" in rest[1:]:
            i = rest.index("--layer", 1)
            layer = rest[i + 1] if i + 1 < len(rest) else ""
            rest = rest[:i] + rest[i + 2:]
            if layer not in LAYER_RANK:
                sys.exit(f"brake: --layer is one of {', '.join(LAYERS)}")
        if not rest:
            sys.exit("brake.py stop <site or address> [reason] [--layer reader|robots|script|trawl|browser], "
                     "e.g. stop ebadatelna.soapraha.cz \"HTTP 403 in the browser\"")
        site = _cli_site(rest[0])
        if not _site_group(site)[0]:
            sys.exit(f"brake: the brake does not watch {rest[0]} (own site, localhost...), so there is nothing to stop")
        stop_site(site, "by hand: " + (" ".join(rest[1:]) or "the archive refused the browser"), layer=layer)
    if cmd == "book":   # before a batch of downloads in a browser tab
        if len(rest) != 2 or not (rest[1].isascii() and rest[1].isdigit()):
            sys.exit("brake.py book <site or address> <number of views>, e.g. book archivesenligne1.archives-isere.fr 20")
        site = _cli_site(rest[0])
        group_name = _site_group(site)[0]
        if not group_name:
            sys.exit(f"brake: the brake does not watch {rest[0]} (own site, localhost...), so there is nothing to book")
        try:
            used, limit = book_views(site, int(rest[1]))
        except BookingRefused as e:
            print(f"brake: {e}. Do other work until then; do not download without a booking.", file=sys.stderr)
            return 2
        except ValueError as e:
            sys.exit(f"brake: {e}")
        print(f"booked {rest[1]} views on {group_name}: {used} of {limit} in the last hour for all sessions")
        return 0
    if cmd == "curl":
        return _curl(rest)
    if cmd in ("bash", "sh"):
        return _bash(rest)
    if re.match(r"(python3?|py)(\.exe)?$", os.path.basename(cmd)):   # "brake.py python3 x.py" = "brake.py x.py"
        cmd, rest = rest[0], rest[1:]
        if cmd == "-I" and rest:
            cmd, rest = rest[0], rest[1:]
    return _run_script([cmd, *rest])


# --- Czech names kept until every known workspace uses the English names (issue #17) --
# "--stav" is the form used by the older brake scripts/slusne.py.
_CLI_ALIASES = {"stav": "status", "--stav": "status", "odblokuj": "unblock", "zastav": "stop"}

_DEPRECATED = {
    "DOTAZ": "REQUEST_GAP", "OBRAZEK": "IMAGE_GAP", "LIMITY": "LIMITS", "ZAKAZ": "BANNED", "VOLNE": "UNBRAKED",
    "STOPKY": "STOP_DURATIONS", "OKNO": "REFUSAL_WINDOW", "OBRAZEK_RE": "IMAGE_RE", "STAV": "STATE_DIR",
    "KOD": "EXIT_CODE", "KRAMERIUS_DILO": "KRAMERIUS_WORK", "Zastaveno": "Stopped", "je_obrazek": "is_image",
    "zakaz": "check_banned", "pockej": "wait_turn", "zastav": "stop_site", "kontroluj_odpoved": "check_response",
    "zapocti": "count_image", "_zapocti": "_count_image", "_slozka": "_state_dir", "_skupina": "_site_group",
    "_Zamek": "_FileLock", "_cesta": "_state_path", "_nacti": "_load", "_uloz": "_save", "_cas": "_fmt_time",
    "_hlaska": "_stop_message", "_ohlas": "_announce", "_stav": "_status", "_stav_mezipameti": "_cache_status",
    "_odblokuj": "_unblock", "_najdi_curl": "_find_curl", "_curl_adresy": "_curl_urls",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"brake.{name} is deprecated, use brake.{new}", DeprecationWarning, stacklevel=2)
    return globals()[new]


_module_getattr = __getattr__
_patched = {}   # English value saved when a test sets the old name, restored when it deletes it


class _CompatModule(type(sys.modules[__name__])):
    """Setting an old Czech name (e.g. monkeypatch.setattr in a test) sets the English one, which the code uses."""
    def __getattr__(self, name):   # a module subclass no longer falls back to the module-level __getattr__
        return _module_getattr(name)

    def __setattr__(self, name, value):
        new = _DEPRECATED.get(name)
        if new is not None:
            _warn_renamed(name, new)
            _patched.setdefault(new, vars(self)[new])
            name = new
        super().__setattr__(name, value)

    def __delattr__(self, name):
        new = _DEPRECATED.get(name)
        if new is not None and new in _patched:
            _warn_renamed(name, new)
            return super().__setattr__(new, _patched.pop(new))
        super().__delattr__(name)


def _warn_renamed(old, new):
    import warnings
    warnings.warn(f"brake.{old} is deprecated, use brake.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
