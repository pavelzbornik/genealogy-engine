#!/usr/bin/env python3
"""Brake against archive blocking: one shared request limit for all processes on a machine.

Archives block an IP address after a burst of fast requests (MZA, ZA Opava...). The tools in tools/ load the brake
themselves (`import slusne`). Run your own scripts, curl and shell scripts through the wrapper:

  python3 -I tools/slusne.py pracovni/my_script.py [arguments]    -> Python script (urllib, requests...)
  python3 -I tools/slusne.py - <<'EOF' ... EOF                      -> Python code from stdin (heredoc), also -c "code"
  python3 -I tools/slusne.py curl [curl arguments]                  -> curl under the same limit (without -A it sends "rodokmen")
  python3 -I tools/slusne.py bash pracovni/script.sh [arguments]    -> shell script; curl inside it goes through the brake
  python3 -I tools/slusne.py stav                                   -> limits and stopped sites
  python3 -I tools/slusne.py odblokuj [site]                        -> lift a stop (only when you know why it happened)
  python3 -I tools/slusne.py zastav <site|url> [reason]             -> record a stop by hand (the archive refused the
                                                                       browser: 403/429/503); it stops scripts and tools too

Rules (per site, shared by all processes and projects on the machine, since they have one IP address):
  - requests (pages, searches, API) at most 1 per 2 s (ZA Opava and digi.nacr.cz 1 per 4 s, Porta fontium 1 per 10 s,
    images included), images and tiles at most 10 per s;
    the brake limits the rate, not concurrency (parallel tile download threads are fine),
  - after a 429/503 response (or a 403 on a request, not on an image), after a "blocked" page, or after 3 failed
    connections in a row, the site is stopped for all processes and the tool exits at once (code 3). Nothing is retried, nothing is worked
    around. A stop lasts 30 minutes, 2 hours on the second refusal from a site within 24 h, 8 hours on the third and later.
  - curl, python and bash started from Python (subprocess) also go through the brake.
  - MZA Brno (mza.cz) does not allow scripts. A script may only search for books (.../actapublica/matrika/hledani...,
    1 request per 4 s); book details and scans only in the browser. Any other MZA address ends the tool at once (code 3).
    The actapublica.eu domain does not belong to MZA, so scripts may not use it either.
  - SOA Třeboň (digi.ceskearchivy.cz) has refused the tool since 2 Nov 2026: nothing by script, browser only.
  - SOA Praha (soapraha.cz, eBadatelna) has banned the tool since 2 Nov 2026 (robots.txt): nothing by script, browser only.
  - ZA Opava (archives.cz) has refused scripts since 11/2026 (robots.txt, images 403/404): nothing by script, browser only.
  - Italy (12/2026): the Antenati portal, BeWeb and FamilySearch return 403 to scripts even for robots.txt, so browser only;
    AS Torino is browser only for the /fondi inventories, the rest of its site works by script. The archivinazionali
    catalogue and the Antenati IIIF manifests and scans (dam-/iiif-antenati) work by script: 1 request per 3 s,
    scans 1 per s.
localhost, your own site (Netlify, Cloudflare), GitHub and npm are not braked. The brake does not apply in a browser
(Playwright, Claude in Chrome); there, wait at least 5-10 s between pages, send no concurrent requests and do not loop
over whole volumes (SKILL.md, the section on being gentle with archives).
State lives in ~/.cache/rodokmen_slusne/ (Windows %LOCALAPPDATA%\\rodokmen_slusne), small JSON files only.
"""
import http.client, io, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time
from urllib.parse import urlsplit

DOTAZ, OBRAZEK = 2.0, 0.1            # default spacing in seconds
LIMITY = {                           # end of the host name: (request, image)
    "archives.cz": (4.0, 0.3),       # ZA Opava (digi.archives.cz, images.archives.cz): blocks for 30 min, images 403 after ~6 scans
    "nominatim.openstreetmap.org": (1.1, 1.1),   # Nominatim policy: at most 1 request per s
    "mza.cz": (4.0, 4.0),            # MZA Brno: scripts may only search for books (ZAKAZ below); fast catalogue requests also get blocked
    "digi.nacr.cz": (4.0, 4.0),      # National Archives (police registrations): throttles by IP after a few fast cards
    "aron.vychodoceskearchivy.cz": (2.0, 2.0),   # ARON: a whole scan (2-4 MB) in one request; imgx.... tiles stay at 0.1 s
    "portafontium.eu": (10.0, 10.0), # SOA Plzeň: robots.txt "Crawl-delay: 10" (an IIIF scan is one request)
    "kramerius.cbvk.cz": (10.0, 10.0),   # regional Kramerius instances of JVK and SVK Plzeň
    "kramerius.svkpk.cz": (10.0, 10.0),
    "archivinazionali.cultura.gov.it": (3.0, 3.0),   # Portale Archivi Nazionali: SIAS catalogue (JSON), robots.txt allows everything
    "dam-antenati.cultura.gov.it": (3.0, 3.0),       # Antenati: IIIF manifests (robots.txt: use=reference)
    "iiif-antenati.cultura.gov.it": (3.0, 1.0),      # Antenati: IIIF scans, at most 1 per s
    "archives-isere.fr": (6.0, 6.0),   # AD38 Isère (Arkothèque): firewall "Attack detected" after ~150 scans in 20 min;
                                       # scans only through the browser (fr arko), at most 60 per hour, 10 min between batches
    "caids.geneabank.org": (10.0, 10.0),  # CGD Dauphiné indexes on GeneaBank: robots.txt Crawl-delay: 10
}
ZAKAZ = {                            # end of the host name: (paths allowed to scripts, message for the rest)
    suffix: (re.compile(r"/actapublica/matrika/hledani"),
             "Since 2 Nov 2026 MZA does not allow downloads by script. A script may only search for books "
             "(https://www.mza.cz/actapublica/matrika/hledani?typ=obec&search_by_obec=<obec>&page=<n>); book details "
             "and scans only in the Acta Publica viewer: zoom in on the record and save a screenshot (reference/portaly.md, "
             "MZA Brno). Do not work around this (another address, tool or headers).")
    for suffix in ("mza.cz",)
}
ZAKAZ["actapublica.eu"] = (         # third-party domain with MZA content (MZA on 3 Nov 2026: "not managed by us")
    re.compile(r"(?!)"),
    "actapublica.eu is not an MZA site (MZA does not manage the domain), so do not use it. The MZA registers are at "
    "https://www.mza.cz/actapublica (scripts may only search for books, scans in the browser; reference/portaly.md, MZA Brno).")
ZAKAZ["digi.ceskearchivy.cz"] = (   # SOA Třeboň: since 2 Nov 2026 returns 403 to the tool (User-Agent "rodokmen")
    re.compile(r"(?!)"),             # nothing for scripts
    "Since 2 Nov 2026 SOA Třeboň refuses the rodokmen tool (HTTP 403), so use neither trebon.py nor your own scripts. "
    "Read the registers in the digi.ceskearchivy.cz viewer: zoom in on the record and save a screenshot (reference/portaly.md, "
    "SOA Třeboň). Do not work around this (another User-Agent, tool or headers).")
ZAKAZ["soapraha.cz"] = (            # SOA Praha (eBadatelna): since 2 Nov 2026 robots.txt "User-agent: rodokmen / Disallow: /", 403
    re.compile(r"(?!)"),             # nothing for scripts
    "Since 2 Nov 2026 SOA Praha (eBadatelna) bans the rodokmen tool (robots.txt, HTTP 403), so use neither ebadatelna.py "
    "nor your own scripts. Read the registers in the eBadatelna viewer: crop the record from the scan the viewer loaded, "
    "and take a screenshot (reference/portaly.md, SOA Praha). Do not work around this (another User-Agent, tool or headers).")
ZAKAZ["archives.cz"] = (            # ZA Opava: robots.txt "Disallow: /", since 11/2026 images 403/404 to scripts, browser only
    re.compile(r"(?!)"),             # nothing for scripts
    "Since November 2026 ZA Opava (digi.archives.cz, images.archives.cz) refuses tools (robots.txt, images "
    "HTTP 403/404), so use neither soal_zoomify.py nor your own scripts. Read in Claude in Chrome: a screenshot of the "
    "zoomed record, the whole scan from the browser cache (cache.py z-chromu); see reference/portaly.md, ZA Opava. "
    "Do not work around this (another User-Agent, tool or headers).")
for _h in ("digi.ahmp.cz", "digi-images.ahmp.cz"):   # AHMP, new Archive Catalogue: robots.txt "Disallow: /", bot protection
    ZAKAZ[_h] = (
        re.compile(r"(?!)"),
        "The new AHMP Archive Catalogue (digi.ahmp.cz) refuses tools (robots.txt, bot protection, a ban on "
        "automation on the home page). Read in Claude in Chrome: a screenshot of the zoomed record, the whole scan "
        "from the browser cache (cache.py z-chromu); see reference/portaly.md, AHMP. Do not work around this (another "
        "User-Agent, tool or headers).")
ZAKAZ["antenati.cultura.gov.it"] = (   # Antenati portal: 403 to tools even for robots.txt (bot protection, 12/2026)
    re.compile(r"(?!)"),
    "The Antenati portal (antenati.cultura.gov.it) refuses tools (HTTP 403 even for robots.txt). Search and browse "
    "volumes in the browser only; `it iiif` then downloads the manifest address (dam-antenati.cultura.gov.it/.../manifest) "
    "taken from the browser (archives-it SKILL.md). Do not work around this (another User-Agent, tool or headers).")
ZAKAZ["beweb.chiesacattolica.it"] = (  # BeWeb (CEI): 403 to tools even for robots.txt
    re.compile(r"(?!)"),
    "BeWeb refuses tools (HTTP 403 even for robots.txt); search for church archives and parishes in the browser. "
    "Do not work around this (another User-Agent, tool or headers).")
ZAKAZ["familysearch.org"] = (          # FamilySearch: catalogue and records 403 to scripts; sign-in only in the browser
    re.compile(r"/robots\.txt$"),
    "FamilySearch refuses scripts (HTTP 403) and records need a sign-in, so the catalogue and scans are browser only; "
    "save a scan with cache.py uloz (genealogy-fs, archives-it). Do not work around this (another User-Agent, tool or headers).")
ZAKAZ["archiviodistatotorino.cultura.gov.it"] = (   # AS Torino: /fondi fonds pages 403 to scripts, the rest of the site is open
    re.compile(r"(?!/fondi)"),
    "Archivio di Stato di Torino returns HTTP 403 to tools for the /fondi inventories, so open the inventory in the browser. "
    "Other pages (guides, the ruoli matricolari database) work by script. Do not work around this.")
VOLNE = ("localhost", "127.0.0.1", "::1", "0.0.0.0", "netlify.app", "netlify.com", "workers.dev", "cloudflare.com", "github.com",
         "githubusercontent.com", "npmjs.org", "pypi.org", "pythonhosted.org")
UA = "Mozilla/5.0 (rodokmen)"           # how slusne.py curl identifies itself (same as the tools)
STOPKY = (30 * 60, 2 * 3600, 8 * 3600)   # stop after the 1st, 2nd and 3rd (and every later) refusal from a site within OKNO
OKNO = 24 * 3600
BAN_TEXT = {"archives.cz": re.compile(rb"zablokov[a\xc3\xa1]n|byl[a ]+zablokov|blocked", re.I),
            "archives-isere.fr": re.compile(rb"Attack detected|Your request has been blocked", re.I)}
OBRAZEK_RE = re.compile(r"\.(jpe?g|png|gif|webp|tiff?|jp2|bmp)(\?|$)|_files/|/tilegroup|/ximage/|zoomify|iipsrv|"
                        r"isrv8\.cgi|/iiif/|/tile|/image/|/thumb|//img\.|/referencedfiles/", re.I)   # ARON: whole scan
STAV = os.environ.get("SLUSNE_STAV") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache"), "rodokmen_slusne")
KOD = 3
_slozka_ = []
_slozka_zamek = threading.Lock()


def _slozka():
    """State folder. When it is not writable (Claude Code sandbox), try the system temp folder; when that fails too,
    the brake applies only inside this process (None)."""
    with _slozka_zamek:   # first request from several threads at once: test only once (on Windows the files would clash)
        return _slozka_bez_zamku()


def _slozka_bez_zamku():
    if not _slozka_:
        for d in dict.fromkeys([STAV, os.path.join(tempfile.gettempdir(), "rodokmen_slusne")]):
            try:
                os.makedirs(d, exist_ok=True)
                t = os.path.join(d, f".zkouska_{os.getpid()}_{threading.get_ident()}")
                open(t, "w").close()
                os.remove(t)
                _slozka_.append(d)
                break
            except OSError:
                continue
        else:
            _slozka_.append(None)
            print(f"slusne: cannot write to {STAV} or to the temp folder, so the brake applies to this process only, "
                  "not to the others. Run downloads one at a time.", file=sys.stderr)
    return _slozka_[0]


class Zastaveno(SystemExit):
    """The site is stopped. Inherits from SystemExit so that `except Exception` / `except OSError` loops don't swallow it."""


def _skupina(host):
    host = (host or "").lower().strip("[]").rstrip(".")
    if not host or any(host == v or host.endswith("." + v) for v in VOLNE):
        return None, None
    for suffix, lim in LIMITY.items():
        if host == suffix or host.endswith("." + suffix):
            return suffix, lim
    return host, (DOTAZ, OBRAZEK)


def je_obrazek(url):
    return bool(OBRAZEK_RE.search(url or ""))


class _Zamek:
    """File lock shared by all processes (flock, msvcrt on Windows)."""
    _vlakna = threading.Lock()

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self._vlakna.acquire()
        self.f = None
        if self.path.startswith("pamet:"):
            return self
        try:
            self.f = open(self.path, "a+b")
        except OSError:
            self._vlakna.release()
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
            self._vlakna.release()


def _cesta(skupina):
    d = _slozka()
    return os.path.join(d, re.sub(r"[^a-z0-9.-]", "_", skupina) + ".json") if d else "pamet:" + skupina


_pamet = {}


def _nacti(path):
    if path.startswith("pamet:"):
        return dict(_pamet.get(path, {}))
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _uloz(path, data):
    if path.startswith("pamet:"):
        _pamet[path] = dict(data)
        return
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f)
    os.replace(tmp, path)   # atomic, so concurrent processes never read a half-written file


def _cas(t):
    lt = time.localtime(t)
    return time.strftime("%H:%M", lt) if lt[:3] == time.localtime()[:3] else f"{lt.tm_mday}. {lt.tm_mon}. {lt.tm_hour}:{lt.tm_min:02d}"


def _hlaska(skupina, st):
    do, n = _cas(st["stop"]), st.get("poradi", 1)
    return (f"slusne: {skupina} is stopped until {do} ({st.get('duvod', '')}"
            f"{f', refusal no. {n} within 24 h' if n > 1 else ''}). The archive is telling us we are overloading it.\n"
            f"Do not try again before then and do not work around it (another tool, the browser, another method). Do other work until then.\n"
            f"Tell the user what happened. Status: python3 -I tools/slusne.py stav")


_ohlaseno = set()


def _ohlas(skupina, st):
    if skupina not in _ohlaseno:   # only once across download threads
        _ohlaseno.add(skupina)
        print(_hlaska(skupina, st), file=sys.stderr)


def zakaz(host, url):
    """Site that does not allow scripts (ZAKAZ): a path other than the allowed one -> message and Zastaveno (no stop recorded)."""
    host = (host or "").lower().strip("[]").rstrip(".")
    for suffix, (povoleno, hlaska) in ZAKAZ.items():
        if host == suffix or host.endswith("." + suffix):
            cesta = urlsplit(url).path if "://" in url else url.split("?")[0]
            if not povoleno.match(cesta or "/"):
                print(f"slusne: {hlaska}", file=sys.stderr)
                raise Zastaveno(KOD)


def pockej(url_nebo_host, obrazek=None):
    """Before a request: wait for a free slot (reserved under the lock, the wait happens outside it). Stopped site -> Zastaveno."""
    host = urlsplit(url_nebo_host).hostname if "://" in url_nebo_host else url_nebo_host
    if "://" in url_nebo_host:
        zakaz(host, url_nebo_host)
    skupina, lim = _skupina(host)
    if not skupina:
        return
    if obrazek is None:
        obrazek = je_obrazek(url_nebo_host)
    klic = "dalsi_obrazek" if obrazek else "dalsi_dotaz"
    path = _cesta(skupina)
    with _Zamek(path + ".lock"):
        st = _nacti(path)
        ted = time.time()
        if st.get("stop", 0) > ted:
            _ohlas(skupina, st)
            raise Zastaveno(KOD)
        slot = max(ted, st.get(klic, 0))
        st[klic] = slot + lim[1 if obrazek else 0]
        st.pop("stop", None)
        _uloz(path, st)
    if slot > ted:
        time.sleep(slot - ted)


def zastav(host, duvod):
    skupina, _ = _skupina(host)
    if not skupina:
        return
    path = _cesta(skupina)
    with _Zamek(path + ".lock"):
        st = _nacti(path)
        ted = time.time()
        if st.get("stop", 0) <= ted:   # an already stopped site = reply to a concurrent request, not a new refusal
            odm = [t for t in st.get("odmitnuti", []) if t > ted - OKNO] + [ted]
            st.update(stop=ted + STOPKY[min(len(odm), len(STOPKY)) - 1], duvod=duvod,
                      kdy=time.strftime("%Y-%m-%d %H:%M"), odmitnuti=odm, poradi=len(odm))
            _uloz(path, st)
    _ohlas(skupina, st)
    raise Zastaveno(KOD)


_selhani = {}


def _spojeni_selhalo(host, e):
    skupina, _ = _skupina(host)
    if not skupina:
        return
    _selhani[skupina] = _selhani.get(skupina, 0) + 1
    if _selhani[skupina] >= 3:
        zastav(host, f"3 failed connections in a row ({type(e).__name__}); the archive is not responding or has blocked us")


# Kramerius: a 403 on pages, OCR and images of a non-public work (copyright, licence) is not a block; the work is just
# not freely available. Stopping the whole site for hours because of it would also stop the public works.
KRAMERIUS = re.compile(r"kramerius|(^|\.)(ndk|digitalniknihovna|ceskadigitalniknihovna)\.cz$", re.I)   # CDK: api.ceskadigitalniknihovna.cz
KRAMERIUS_DILO = re.compile(r"/(item|uuid)[/:].*/(ocr|streams|full|image|thumb|preview|foxml)|/iiif/|/ocr\b|/img\b", re.I)


def kontroluj_odpoved(host, status, obrazek, telo=None, cesta=None):
    skupina, _ = _skupina(host)
    if not skupina:
        return
    _selhani.pop(skupina, None)
    if status == 403 and cesta and KRAMERIUS.search(host or "") and KRAMERIUS_DILO.search(cesta):
        print(f"slusne: HTTP 403 from {host}: the work is not publicly available (licence), this is not a block; "
              "not stopping the site. Non-public works can only be read in the library's reading room.", file=sys.stderr)
        return
    if status in (429, 503) or (status == 403 and not obrazek):
        zastav(host, f"HTTP {status}")
    vzor = BAN_TEXT.get(skupina)
    if vzor and telo and vzor.search(telo):
        zastav(host, "the page reports a block")


# --- brake for http.client: covers urllib, requests and your own scripts without changes ------------------------
def _host(conn):
    return getattr(conn, "_tunnel_host", None) or conn.host


try:   # shared image cache (tools/cache.py); without it the brake still works, just without the savings
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cache as _mezipamet
except Exception:   # noqa: BLE001 - older project without cache.py
    _mezipamet = None
finally:
    sys.path.pop(0)


def _plna_url(conn, url):
    if "://" in url:
        return url
    https = isinstance(conn, getattr(http.client, "HTTPSConnection", ()))
    port = getattr(conn, "_tunnel_port", None) or conn.port
    vychozi = 443 if https else 80
    return f"{'https' if https else 'http'}://{_host(conn)}{'' if not port or port == vychozi else f':{port}'}{url}"


def zapocti(host, velikost, z_disku=True):
    """Statistics for slusne.py stav: an image taken from the cache instead of the archive (z_disku=True), or downloaded
    from the archive and saved to the cache (z_disku=False). ebadatelna.py and cache.py (browser scans) call it too."""
    skupina, _ = _skupina(host)
    if not skupina:
        return
    pocet, mb = ("z_mezipameti", "usetreno_mb") if z_disku else ("stazeno", "stazeno_mb")
    path = _cesta(skupina)
    try:
        with _Zamek(path + ".lock"):
            st = _nacti(path)
            st[pocet] = st.get(pocet, 0) + 1
            st[mb] = round(st.get(mb, 0) + velikost / 1024 ** 2, 2)
            st.setdefault("pocitano_od", time.strftime("%Y-%m-%d"))
            _uloz(path, st)
    except OSError:
        pass


_zapocti = zapocti


class _Soubor:   # "socket" for a response from the cache
    def __init__(self, data):
        self.data = data

    def makefile(self, *a, **k):
        return io.BytesIO(self.data)


def _odpoved_z_disku(path):
    data = open(path, "rb").read()
    typ = {".jpg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".tif": "image/tiff",
           ".webp": "image/webp"}.get(os.path.splitext(path)[1], "application/octet-stream")
    hlava = (f"HTTP/1.1 200 OK\r\nContent-Type: {typ}\r\nContent-Length: {len(data)}\r\n"
             "X-Rodokmen: mezipamet\r\n\r\n").encode()
    r = http.client.HTTPResponse(_Soubor(hlava + data), method="GET")
    r.begin()
    return r, len(data)


def _zapni():
    C = http.client.HTTPConnection
    if getattr(C, "_slusne", False):
        return
    put, get, connect = C.putrequest, C.getresponse, C.connect
    putheader, endheaders, send = C.putheader, C.endheaders, C.send
    PRIMO = (C, getattr(http.client, "HTTPSConnection", C))   # response from disk only for urllib (not urllib3 and the like)

    def putrequest(self, method, url, *a, **k):
        self._slusne_obr = je_obrazek(url)
        self._slusne_cesta = url
        self._slusne_disk = self._slusne_ulozit = None
        zakaz(_host(self), url)
        if _mezipamet and method == "GET" and self._slusne_obr and _skupina(_host(self))[0]:
            plna = _plna_url(self, url)
            ulozeny = _mezipamet.najdi_url(plna) if type(self) in PRIMO else None
            if ulozeny:   # from the cache: nothing goes to the archive, no brake wait either
                self._slusne_disk = ulozeny
                return None
            self._slusne_ulozit = plna
        pockej(_host(self), self._slusne_obr)
        return put(self, method, url, *a, **k)

    def putheader_(self, *a, **k):
        return None if getattr(self, "_slusne_disk", None) else putheader(self, *a, **k)

    def endheaders_(self, *a, **k):
        return None if getattr(self, "_slusne_disk", None) else endheaders(self, *a, **k)

    def send_(self, data, *a, **k):
        return None if getattr(self, "_slusne_disk", None) else send(self, data, *a, **k)

    def connect_(self):
        if getattr(self, "_slusne_disk", None):
            return None
        try:
            return connect(self)
        except (ConnectionRefusedError, ConnectionResetError, TimeoutError, socket.timeout) as e:
            _spojeni_selhalo(_host(self), e)
            raise

    def getresponse(self):
        ulozeny = getattr(self, "_slusne_disk", None)
        if ulozeny:
            self._slusne_disk = None
            r, velikost = _odpoved_z_disku(ulozeny)
            _zapocti(_host(self), velikost)
            return r
        try:
            r = get(self)
        except (TimeoutError, socket.timeout) as e:   # connected, but no response came (the archive "hangs")
            _spojeni_selhalo(_host(self), e)
            raise
        host, obr = _host(self), getattr(self, "_slusne_obr", False)
        telo = None
        skupina, _ = _skupina(host)
        if skupina in BAN_TEXT and r.status == 200 and "html" in (r.getheader("Content-Type") or ""):
            telo = r.read()             # read it and put it back so the caller gets the whole body
            r.fp, r.length, r.chunked, r.will_close = io.BytesIO(telo), len(telo), False, True
        kontroluj_odpoved(host, r.status, obr, telo, getattr(self, "_slusne_cesta", None))
        plna = getattr(self, "_slusne_ulozit", None)
        if plna and r.status == 200 and not r.getheader("Content-Encoding"):
            delka = r.getheader("Content-Length")
            data = r.read()             # save the image and return all of it to the caller
            r.fp, r.length, r.chunked, r.will_close = io.BytesIO(data), len(data), False, True
            delka = int(delka) if delka and delka.strip().isdigit() else None
            if _mezipamet.uloz_url(plna, data, delka):   # complete images only (length, end marker)
                zapocti(host, len(data), z_disku=False)
        return r

    C.putrequest, C.getresponse, C.connect, C._slusne = putrequest, getresponse, connect_, True
    C.putheader, C.endheaders, C.send = putheader_, endheaders_, send_


# --- brake for subprocesses: curl, python and bash started from Python (they don't inherit the http.client patch) --
_primo = threading.local()   # calls to the real curl and bash from this brake are not rewritten


def _prepis(argv):
    jm = os.path.basename(str(argv[0])).lower()
    jm = jm[:-4] if jm.endswith(".exe") else jm
    me = [sys.executable, "-I", "-X", "utf8", os.path.abspath(__file__)]
    if jm == "curl":
        return me + ["curl", *argv[1:]]
    if jm in ("bash", "sh") and len(argv) > 1:
        return me + ["bash", *argv[1:]]
    if re.fullmatch(r"python[\d.]*|pythonw[\d.]*|py", jm):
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
        if i < len(argv) and os.path.basename(str(argv[i])) != "slusne.py":
            return argv[:i] + [os.path.abspath(__file__)] + argv[i:]
    return argv


def _hlidej_podprocesy():
    P = subprocess.Popen
    if getattr(P, "_slusne", False):
        return
    init = P.__init__

    def init_(self, args, *a, **k):
        if isinstance(args, (list, tuple)) and args and not k.get("shell") and not getattr(_primo, "ano", False):
            args = _prepis(list(args))
        init(self, args, *a, **k)

    P.__init__, P._slusne = init_, True


def _bez_prepisu(fce, *a, **k):
    _primo.ano = True
    try:
        return fce(*a, **k)
    finally:
        _primo.ano = False


_zapni()
_hlidej_podprocesy()


# --- wrapper for scripts, curl and bash ----------------------------------------------------------------------------
def _najdi_curl():
    """A curl that runs, and whether it supports %{stderr} (since 7.63). On Windows, after Git's curl, also the system
    curl.exe, because Smart App Control blocks running curl from Git (WinError 4551)."""
    kandidati = [os.environ.get("SLUSNE_CURL"), shutil.which("curl")]
    if os.name == "nt":
        kandidati.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe"))
    chyby = []
    for c in dict.fromkeys(k for k in kandidati if k):
        try:
            v = _bez_prepisu(subprocess.run, [c, "--version"], capture_output=True, text=True).stdout
        except OSError as e:
            chyby.append(f"{c}: {e}")
            continue
        m = re.match(r"curl (\d+)\.(\d+)", v)
        return c, bool(m) and (int(m.group(1)), int(m.group(2))) >= (7, 63)
    sys.exit("slusne: cannot run curl" + (" (" + "; ".join(chyby) + ")" if chyby else ": it is not installed") +
             ". On Windows, set this in .claude/settings.json: \"env\": {\"SLUSNE_CURL\": \"C:\\\\Windows\\\\System32\\\\curl.exe\"}.")


def _bash_cesta():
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
_CURL_HODNOTA = {"--output", "--header", "--user-agent", "--data", "--data-raw", "--data-binary", "--data-urlencode",
                 "--data-ascii", "--json", "--referer", "--user", "--proxy", "--write-out", "--cookie", "--cookie-jar",
                 "--request", "--upload-file", "--form", "--form-string", "--max-time", "--range", "--config",
                 "--connect-timeout", "--retry", "--retry-delay", "--retry-max-time", "--limit-rate", "--continue-at",
                 "--output-dir", "--resolve", "--connect-to", "--cacert", "--capath", "--cert", "--key", "--dump-header",
                 "--speed-limit", "--speed-time", "--max-filesize", "--max-redirs", "--time-cond", "--interface",
                 "--proto", "--proto-redir", "--stderr", "--trace", "--trace-ascii", "--etag-save", "--etag-compare"}
_CURL_KRATKE = set("oHAdeuxwbcXTFmrKCDEYyz")
_HOLY_HOST = re.compile(r"(?i)^[a-z0-9-]+(\.[a-z0-9-]+)+\.?(:\d+)?([/?#].*)?$")   # www.mza.cz/... without https://


def _curl_adresy(args):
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
            if a in _CURL_HODNOTA:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            k = a[1:]
            for j, c in enumerate(k):
                if c in _CURL_KRATKE:
                    if j == len(k) - 1:
                        i += 1   # the value is the next argument
                    break        # otherwise the value is attached ("-ofile")
        elif re.match(r"(?i)https?://", a):
            out.append((i, a))
        elif _HOLY_HOST.match(a):
            out.append((i, "http://" + a))
        i += 1
    return out


def _curl(args):
    real, umi_stderr = _najdi_curl()
    if not any(a in ("-A", "--user-agent") or a.startswith("--user-agent=") or re.match(r"(?i)\s*user-agent\s*:", a)
               for a in args):
        args = ["-A", UA, *args]   # identify as the tools do; some archives refuse the default "curl/..." (403)
    urls = [u for _, u in _curl_adresy(args)]
    if len(urls) > 1:   # curl would send them back to back, the brake could neither wait nor stop
        print("slusne: one curl = one address. Download several scans one after another (each through the brake).", file=sys.stderr)
        return 2
    globoff = any(a in ("-g", "--globoff") or (re.match(r"-[a-zA-Z]+$", a) and "g" in a) for a in args)
    if urls and not globoff and re.search(r"[\[\]{}]", urls[0]):   # a [1-200] / {a,b} range = many requests at once
        print("slusne: [..] and {..} ranges in an address are not allowed (curl would download them all at once). Download "
              "scans one after another, or add -g if the bracket is literally part of the address.", file=sys.stderr)
        return 2
    for u in urls:
        pockej(u)
    # your own -w: the brake joins it with its marker (curl uses only the last -w); -w @file and old curl get no marker
    znacka = "%{stderr}\n@@slusne %{http_code} %{url_effective}\n"
    w_poz = [i for i, a in enumerate(args) if a in ("-w", "--write-out") or a.startswith("--write-out=")]
    vlastni = None
    if w_poz:
        i = w_poz[-1]
        vlastni = args[i][len("--write-out="):] if args[i].startswith("--write-out=") else (args[i + 1] if i + 1 < len(args) else "")
        if not vlastni.startswith("@"):
            args = [a for j, a in enumerate(args) if j not in w_poz and not (j - 1 in w_poz and not args[j - 1].startswith("--write-out="))]
    if not umi_stderr or (vlastni or "").startswith("@"):
        extra = []
    else:
        extra = ["-w", (vlastni or "") + znacka]
    p = _bez_prepisu(subprocess.run, [real, *args, *extra], stderr=subprocess.PIPE)
    err = p.stderr.decode("utf-8", "replace").replace("\r\n", "\n")   # curl on Windows writes \r\n to stderr
    kody = re.findall(r"^@@slusne (\d+) (\S*)$", err, re.M)
    sys.stderr.write(re.sub(r"\n?@@slusne \d+ \S*\n", "", err))
    for kod, url in kody:
        kontroluj_odpoved(urlsplit(url).hostname, int(kod), je_obrazek(url), cesta=urlsplit(url).path)
    if p.returncode in (7, 28, 35, 56) and urls:   # could not connect / timeout / connection broken
        _spojeni_selhalo(urlsplit(urls[0]).hostname, ConnectionError(f"curl code {p.returncode}"))
    return p.returncode


def _posix(p):
    """Path for Git Bash: C:\\Users\\x -> /c/Users/x (unchanged outside Windows)."""
    if os.name != "nt":
        return p
    p = p.replace("\\", "/")
    return "/" + p[0].lower() + p[2:] if re.match(r"[A-Za-z]:", p) else p


def _bash(args):
    shim = tempfile.mkdtemp(prefix="slusne_")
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
            skutecny = _najdi_curl()[0]   # the real curl that runs (the substitute comes first in PATH)
        except SystemExit:
            skutecny = ""                 # the script may not need curl; if it does, the substitute curl prints the message
        env = dict(os.environ, SLUSNE_CURL=skutecny,
                   PATH=shim + os.pathsep + os.environ.get("PATH", ""), BASH_ENV=_posix(os.path.join(shim, "env.sh")))
        return _bez_prepisu(subprocess.run, [_bash_cesta(), *args], env=env).returncode
    finally:
        shutil.rmtree(shim, ignore_errors=True)


def _skript(args):
    import runpy
    if args[0] in ("-", "-c"):   # code from stdin (heredoc) or from an argument
        kod = sys.stdin.read() if args[0] == "-" else (args[1] if len(args) > 1 else "")
        sys.argv = [args[0], *args[2 if args[0] == "-c" else 1:]]
        exec(compile(kod, "<stdin>" if args[0] == "-" else "<string>", "exec"), {"__name__": "__main__"})
        return 0
    if args[0] == "-m":
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(args)
        sys.path.insert(0, os.path.dirname(os.path.abspath(args[0])))
        runpy.run_path(args[0], run_name="__main__")
    return 0


def _stav():
    print(f"Limits: request 1 per {DOTAZ:g} s, image 1 per {OBRAZEK:g} s; per site: " +
          ", ".join(f"{k} {v[0]:g}/{v[1]:g} s" for k, v in LIMITY.items()))
    print("No scripts allowed: " + ", ".join(ZAKAZ) + " (browser only; MZA allows book search by script, see --help)")
    d = _slozka()
    print("State:", d or "in process memory only (the folder is not writable)")
    nic, ted = True, time.time()
    for f in sorted(os.listdir(d)) if d else []:
        if f.endswith(".json"):
            st = _nacti(os.path.join(d, f))
            odm = [t for t in st.get("odmitnuti", []) if t > ted - OKNO]
            if st.get("stop", 0) > ted:
                nic = False
                print(f"  STOPPED {f[:-5]} until {_cas(st['stop'])}: {st.get('duvod', '')} (since {st.get('kdy', '?')}, "
                      f"refusal no. {st.get('poradi', 1)} within 24 h)")
            elif odm:
                dalsi = STOPKY[min(len(odm) + 1, len(STOPKY)) - 1]
                delka = f"{dalsi // 60} min" if dalsi < 3600 else f"{dalsi // 3600} h"
                print(f"  {f[:-5]}: {len(odm)} refusals within 24 h (last {_cas(odm[-1])}), the next stop would last {delka}")
    if nic:
        print("  no site is stopped")
    _stav_mezipameti(d)


def _stav_mezipameti(d):
    """How many images were downloaded from the archive and how often they came from disk instead (tools/cache.py)."""
    weby = [(f[:-5], _nacti(os.path.join(d, f))) for f in sorted(os.listdir(d)) if f.endswith(".json")] if d else []
    weby = [(w, st) for w, st in weby if st.get("z_mezipameti") or st.get("stazeno")]
    if not weby:
        return
    od = min(st.get("pocitano_od", "?") for _, st in weby)
    print(f"Image cache (tools/cache.py), counted since {od}:")
    sz = sd = mz = md = 0
    for w, st in weby:
        z, d_, m1, m2 = st.get("stazeno", 0), st.get("z_mezipameti", 0), st.get("stazeno_mb", 0), st.get("usetreno_mb", 0)
        sz, sd, mz, md = sz + z, sd + d_, mz + m1, md + m2
        print(f"  {w}: from the archive {z}x ({_mb(m1)}), from disk {d_}x ({_mb(m2)}){_podil(z, d_)}")
    if len(weby) > 1:
        print(f"  total: from the archive {sz}x ({_mb(mz)}), from disk {sd}x ({_mb(md)}){_podil(sz, sd)}")


def _mb(m):
    return f"{m:.0f} MB" if m >= 10 else f"{m:.1f} MB"


def _podil(z, d):
    """Share of image requests the archive did not get thanks to the cache."""
    return f", {100 * d / (z + d):.0f} % of downloads saved" if z + d else ""


def _odblokuj(web=None):
    d = _slozka()
    for f in os.listdir(d) if d else []:
        if f.endswith(".json") and (not web or f[:-5] in (web, _skupina(web)[0])):
            path = os.path.join(d, f)
            with _Zamek(path + ".lock"):
                st = _nacti(path)
                if st.pop("stop", None):
                    print("unblocked:", f[:-5])
                    st["odmitnuti"] = st.get("odmitnuti", [])[:-1]   # it was our mistake, so it doesn't count towards longer stops
                _uloz(path, st)


def main(argv):
    for s in (sys.stdout, sys.stderr):   # non-ASCII messages on Windows without -X utf8 too (e.g. from curl() in ahmp_search.sh)
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdin, "reconfigure"):   # code from stdin ("slusne.py -") is UTF-8, not cp1250 on Windows
        sys.stdin.reconfigure(encoding="utf-8-sig")
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "--stav":   # form used by the older brake scripts/slusne.py
        cmd = "stav"
    if cmd == "stav":
        return _stav()
    if cmd == "odblokuj":
        return _odblokuj(rest[0] if rest else None)
    if cmd == "zastav":   # a refusal the brake cannot see itself (browser); same stop as for scripts
        if not rest:
            sys.exit("slusne.py zastav <site or address> [reason], e.g. zastav ebadatelna.soapraha.cz \"HTTP 403 in the browser\"")
        web = urlsplit(rest[0] if "//" in rest[0] else "//" + rest[0]).hostname
        if not _skupina(web)[0]:
            sys.exit(f"slusne: the brake does not watch {rest[0]} (own site, localhost...), so there is nothing to stop")
        zastav(web, "by hand: " + (" ".join(rest[1:]) or "the archive refused the browser"))
    if cmd == "curl":
        return _curl(rest)
    if cmd in ("bash", "sh"):
        return _bash(rest)
    if re.match(r"(python3?|py)(\.exe)?$", os.path.basename(cmd)):   # "slusne.py python3 x.py" = "slusne.py x.py"
        cmd, rest = rest[0], rest[1:]
        if cmd == "-I" and rest:
            cmd, rest = rest[0], rest[1:]
    return _skript([cmd, *rest])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
