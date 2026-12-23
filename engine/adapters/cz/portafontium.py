#!/usr/bin/env python3
"""Parish registers and official books (land books, urbariums) of SOA Plzeň on Porta fontium (portafontium.eu) without a browser.

Usage (from the project root `python3 -I tools/portafontium.py ...`, on Windows `python -I -X utf8 tools/portafontium.py ...`):
  portafontium.py parish <parish>            -> books of a parish: book | places | years and types (* N, oo O, + Z, i index) | description
                                                <parish> = the part of the Roman Catholic parish's URL, e.g. "dolni-bela"
                                                (https://www.portafontium.eu/contents/register/soap-pn/cirkev-rimskokatolicka/dolni-bela);
  portafontium.py place <place>              -> books with the place in their description, grouped by parish (historical
                                                place names too; drop same-named places of other parishes by the places column)
  portafontium.py info <book>                -> book description (shelf mark, type, cover text...) and scan count
                                                <book> = the part of the book's URL, e.g. "dolni-bela-17"; official
                                                (land) book = archive/fond/book from .../amtsbuch/...,
                                                e.g. "soap-kt/am-kolinec/k05" (or full URL) — works in all commands below
  portafontium.py scan <book> <scan> <output.jpg> [preview] [x0,y0,x1,y1]
                                             -> the scan at full resolution (IIIF, one request); "preview" = 1/4;
                                                x0,y0,x1,y1 = only a crop (fractions 0..1)
  portafontium.py link <book> <scan>         -> permanent link to the scan (the "odkaz" field in zaznamy.json)
  portafontium.py volume <book> [print]      -> writes the volume to data/svazky.json (key pf_<book>);
                                                "print" only prints the entry
Official books (gruntovní knihy, urbáře) are found in the browser via portafontium.eu -> Vyhledávání -> Úřední knihy
(Místo = village, Typ knihy = pozemková kniha); pass the book URL to the commands above.
Scan = the position of the thumbnail in the portal's viewer (1, 2, 3...). Book pages are cached in
work/.cache_pf/ (pracovni/ in an unmigrated workspace) of the workspace, the --engine-root folder when given.
Go easy on the server: download only the scans you read.
The Czech aliases fara, obec, snimek, svazek, nahled and vypis still work until every known workspace uses the English names.
"""
import functools, html, http.client, json, os, re, ssl, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):   # show help instead of crashing
    sys.exit(__doc__.strip())
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
import cache  # noqa: E402 - shared image cache (tools/cache.py): crop and preview from the saved scan


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"portafontium.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows even without -X utf8 (cp1250 cannot print e.g. "→")
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://www.portafontium.eu"
ARCHIVE = "soap-pn"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE_ROOT = None


def _workspace_folder(root, new, old):
    """The workspace's folder: engine/core/layout.py decides (the Czech name while the workspace is unmigrated,
    tracked markers included); this copy of its rule is for running without the engine package on the path."""
    try:
        from engine.core.layout import FOLDERS, folder
        kind = next((k for k, names in FOLDERS.items() if names == (new, old)), None)
        if kind is not None:
            return folder(root, kind)
    except ImportError:
        pass
    import json as _json
    try:
        with open(os.path.join(root, "project.json"), encoding="utf-8-sig") as f:
            project = _json.load(f)
        return os.path.join(root, new if isinstance(project, dict) and project.get("layout") == "english" else old)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):   # an unreadable or broken project.json: an existing workspace
        return os.path.join(root, old)
    markers = ("zdroje", "vyrezy", "dokumenty", os.path.join("data", "novinky.md"), os.path.join("data", "fary.json"), "pracovni")
    return os.path.join(root, old if any(os.path.exists(os.path.join(root, m)) for m in markers) else new)


UA = {"User-Agent": "Mozilla/5.0 (rodokmen)"}   # a browser-like agent (or the portal returns 403); the rodokmen name stays, see brake.UA
PAUSE_S = 0.5   # s before each request, to go easy on the server even when called in a loop

# The portal's server sends only its own certificate without the intermediate (browsers and curl look it up, Python
# does not, hence CERTIFICATE_VERIFY_FAILED). We add the intermediate GEANT TLS RSA 1 (issued by HARICA TLS RSA Root CA
# 2021, valid until 2039, SHA-256 5B:67:8D:C4:...:A5:FB:8C:79, from http://crt.harica.gr/HARICA-GEANT-TLS-R1.cer) only as
# a link in the chain: without PARTIAL_CHAIN it does not become a trust anchor, so verification must still end at a system root.
GEANT_TLS_RSA_1 = """
-----BEGIN CERTIFICATE-----
MIIGBTCCA+2gAwIBAgIQFNV782kiKCGaVWf6kWUbIjANBgkqhkiG9w0BAQsFADBs
MQswCQYDVQQGEwJHUjE3MDUGA1UECgwuSGVsbGVuaWMgQWNhZGVtaWMgYW5kIFJl
c2VhcmNoIEluc3RpdHV0aW9ucyBDQTEkMCIGA1UEAwwbSEFSSUNBIFRMUyBSU0Eg
Um9vdCBDQSAyMDIxMB4XDTI1MDEwMzExMTUwMFoXDTM5MTIzMTExMTQ1OVowYDEL
MAkGA1UEBhMCR1IxNzA1BgNVBAoMLkhlbGxlbmljIEFjYWRlbWljIGFuZCBSZXNl
YXJjaCBJbnN0aXR1dGlvbnMgQ0ExGDAWBgNVBAMMD0dFQU5UIFRMUyBSU0EgMTCC
AaIwDQYJKoZIhvcNAQEBBQADggGPADCCAYoCggGBAKEEaZSzEzznAPk8IEa17GSG
yJzPTj4cwRY7/vcq2BPT5+IRGxQtaCdgLXIEl2cdPdIkj2eyakFmgMjAtyeju8V8
dRayQCD/bWjJ7thDlowgLljQaXirxnYbT8bzRHAhCZqBakYgi5KWw9dANLyDHGpX
UdY259ab0lWEaFE5Uu6IzQSMJOAy4l/Twym8GUiy0qMDEBFSlm31C9BXpdHKKAlh
vIjMiKoDeTWl5vZaLB2MMRGY1yW2ftPgIP0/MkX1uFITlvHmmMTngxplH1nybEIJ
FiwHg1KiLk1TprcZgeO2gxE5Lz3wTFWrsUlAzrh5xWmscWkjNi/4BpeuiT5+NExF
czboLnXOfjuci/7bsnPi1/aZN/iKNbJRnngFoLaKVMmqCS7Xo34f+BITatryQZFE
u2oDKExQGlxDBCfYMLgLucX/onpLzUSgeQITNLx6i5tGGbUYH+9Dy3GI66L/5tPj
qzlOsydki8ZYGE5SBJeWCZ2IrhUe0WzZ2b6Zhk6JAQIDAQABo4IBLTCCASkwEgYD
VR0TAQH/BAgwBgEB/wIBADAfBgNVHSMEGDAWgBQKSCOmYKSSCjPqk1vFV+olTb0S
7jBNBggrBgEFBQcBAQRBMD8wPQYIKwYBBQUHMAKGMWh0dHA6Ly9jcnQuaGFyaWNh
LmdyL0hBUklDQS1UTFMtUm9vdC0yMDIxLVJTQS5jZXIwEQYDVR0gBAowCDAGBgRV
HSAAMB0GA1UdJQQWMBQGCCsGAQUFBwMCBggrBgEFBQcDATBCBgNVHR8EOzA5MDeg
NaAzhjFodHRwOi8vY3JsLmhhcmljYS5nci9IQVJJQ0EtVExTLVJvb3QtMjAyMS1S
U0EuY3JsMB0GA1UdDgQWBBSGAXI/jKlw4jEGUxbOAV9becg8OzAOBgNVHQ8BAf8E
BAMCAYYwDQYJKoZIhvcNAQELBQADggIBABkssjQzYrOo4GMsKegaChP16yNe6Sck
cWBymM455R2rMeuQ3zlxUNOEt+KUfgueOA2urp4j6TlPbs/XxpwuN3I1f09Luk5b
+ZgRXM7obE6ZLTerVQWKoTShyl34R2XlK8pEy7+67Ht4lcJzt+K6K5gEuoPSGQDP
ef+fUfmXrFcgBMcMbtfDb9dubFKNZZxo5nAXiqhFMOIyByag3H+tOTuH8zuId9pH
RDsUpAIHJ9/W2WBfLcKav7IKRlNBRD/sPBy903J9WHPKwl8kQSDA+aa7XCYk7bJt
Eyf+7GM9F5cZ7+YyknXqnv/rtQEkTKZdQo5Us18VFe9qqj94tXbLdk7PejJYNB4O
Zlli44Ld7rtqfFlUych7gIxFOmiyxMQQYrYmUi+74lEZvfoNhuref0CupuKpz6O3
dLv6kO9T10uNdDBoBQTkge3UzHafTIe3R2o3ujXKUGPwyc9m7/FETyKLUCwSU/5O
AVOeBCU8QtkKKjM8AmbpKpe3pHWcyq3R7B3LmIALkMPTydyDfxen65IDqREbVq8N
xjhkJThUz40JqOlN6uqKqeDISj/IoucYwsqW24AlO7ZzNmohQmMi8ep23H4hBSh0
GBTe2XvkuzaNf92syK8l2HzO+13GLCjzYLTPvXTO9UpK8DGyfGZOuamuwbAnbNpE
3RfjV9IaUQGJ
-----END CERTIFICATE-----
"""
SSL_CTX = ssl.create_default_context()
SSL_CTX.verify_flags &= ~getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
SSL_CTX.load_verify_locations(cadata=GEANT_TLS_RSA_1)


def get(url, binary=False):
    url = url if url.startswith("http") else BASE + url
    err = None
    wait = 0
    for attempt in range(4):
        time.sleep(wait or PAUSE_S)
        wait = 2 * (attempt + 1)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120, context=SSL_CTX) as r:
                data = r.read()
            return data if binary else data.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                sys.exit(f"Porta fontium: page not found (404): {url}")
            if e.code == 429:   # too many requests: wait (per Retry-After) and try again
                ra = e.headers.get("Retry-After", "")
                wait = min(int(ra), 120) if ra.isdigit() else 30 * (attempt + 1)
                err = e
                continue
            if e.code < 500:   # retrying does not fix a 4xx
                sys.exit(f"Porta fontium refused the request ({e.code}): {url}")
            err = e
        except (OSError, http.client.HTTPException) as e:   # also a cut-off transfer (IncompleteRead)
            err = e
    sys.exit(f"Porta fontium does not respond ({err}): {url}")


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


@_old_kwargs(kniha="book")
def address(book):
    """(book, portal path): register "dolni-bela-17" -> /register/soap-pn/..., official book
    "soap-kt/am-kolinec/k05" (or full .../amtsbuch/... URL) -> /amtsbuch/soap-kt/am-kolinec/k05."""
    k = book.split("?")[0].split("#")[0].strip("/")
    if "amtsbuch/" in k:
        k = k.split("amtsbuch/", 1)[1].strip("/")
        if k.count("/") != 2:
            sys.exit(f"Official book URL \"{book}\" must end with .../amtsbuch/<archive>/<fond>/<book>.")
    elif k.count("/") == 2 and not k.startswith(("http", "www.", "register")):
        pass   # archive/fond/book
    else:
        slug = k.split("/")[-1]
        if slug.isdigit():
            return slug, f"/iipimage/{slug}"
        return slug, f"/register/{ARCHIVE}/{slug}"
    return k, f"/amtsbuch/{k}"


def _house_number(page):
    """House number on a census house page (highlighted in the house list; missing from title on the first house)."""
    m = re.search(r"<big>\s*Nr\.\s*([^<]+?)\s*</big>", page) or re.search(r"Nr\.\s*([^<|]+?)\s*(?:\||</title>)", page)
    return m.group(1).strip() if m else ""


@_old_kwargs(kniha="book")
def book_page(book):
    book, url = address(book)
    cache_dir = os.path.join(_workspace_folder(ENGINE_ROOT or ROOT, "work", "pracovni"), ".cache_pf")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, ("census_" if book.isdigit() else "") + book.replace("/", "_") + ".html")
    if os.path.exists(path):
        return book, open(path, encoding="utf-8").read()
    page = get(url)
    if "data-iip-path" in page:   # cache only a real book page with scans
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(page)
    return book, page


@_old_kwargs(kniha="book")
def info(book):
    book, page = book_page(book)
    fields = {}
    for m in re.finditer(r'<div class="field-label">(.*?)</div>\s*<div class="field-items">(.*?)</div>\s*</div>', page, re.S):
        lab, val = text(m.group(1)).rstrip(":"), text(m.group(2))
        if val and lab not in fields:
            fields[lab] = val
    if book.isdigit():
        m = re.search(r"<title>(.*?)(?:\s*\|[^|<]*)?</title>", page, re.S)
        if m:
            fields["Název"] = text(m.group(1))
            cp = _house_number(page)
            if cp and "Nr." not in fields["Název"]:
                fields["Název"] += f", Nr. {cp}"
        m = re.search(r"Politický okres:.*?</div>", page, re.S)
        if m:
            fields["Okres"] = text(m.group(0)).replace(" ,", ",")
    scans = re.findall(r'data-iip-path="([^"]+)"', page)
    # a link belongs to the scan whose thumbnail it wraps (<a href="/iipimage/..."><img data-iip-path="...">), not by order,
    # or another link on the page would shift the pairing and the citation would point to the neighbouring scan
    pairs = dict((s, a) for a, s in re.findall(
        r'<a\s[^>]*?href="(/iipimage/\d+/[^"]+)"[^>]*>\s*<img\s[^>]*?data-iip-path="([^"]+)"', page))
    links = [pairs.get(s, "") for s in scans]
    return book, fields, scans, links


@_old_kwargs(kniha="book")
def scan(book, n):
    book, fields, scans, links = info(book)
    if not str(n).isdigit():
        sys.exit(f"the scan number must be a whole number from 1 (got \"{n}\")")
    n = int(n)
    if not 1 <= n <= len(scans):
        sys.exit(f"{book}: scan {n} does not exist (the book has {len(scans)} scans)")
    path, link = scans[n - 1], links[n - 1]
    stem = os.path.splitext(os.path.basename(path))[0]
    if not link or link.rsplit("/", 1)[-1] != stem:   # the link must carry the same file name as the scan
        sys.exit(f"{book}: could not find the link for scan {n} ({stem}). The portal has probably changed the page. "
                 "Do not cite the link; report it (poznamky_pro_skill.md).")
    return book, fields, path, link


@_old_kwargs(kniha="book", nahled="preview")
def fetch_scan(book, n, out, preview=False, crop=None):
    book, _, path, link = scan(book, n)
    if crop:
        x0, y0, x1, y1 = crop
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            sys.exit("crop x0,y0,x1,y1 must be fractions 0-1 with x0 < x1, y0 < y1")
    iiif = f"/fcgi-bin/iipsrv.fcgi?IIIF={urllib.parse.quote(path)}"
    # after the first download the whole scan sits in the shared cache (the brake in brake.py, tools/cache.py); crop and preview come from it
    cached = cache.find_url(BASE + iiif + "/full/full/0/default.jpg") if (crop or preview) else None
    if cached and cache.derive(cached, out, crop, 4 if preview else 1):
        print("from the cache, no download:", cached)
    else:
        region = "full" if not crop else "pct:" + ",".join(
            f"{v * 100:.3f}" for v in (crop[0], crop[1], crop[2] - crop[0], crop[3] - crop[1]))
        data = get(f"{iiif}/{region}/{'pct:25' if preview else 'full'}/0/default.jpg", binary=True)
        if not data.startswith(b"\xff\xd8"):
            sys.exit("Porta fontium did not return a JPEG image (try again later)")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "wb") as f:
            f.write(data)
    print(out, f"{os.path.getsize(out) // 1024} kB", "link:", BASE + link)


def parish_books(slug):
    slug = slug.strip("/").split("/")[-1]
    # "Mýto" → "myto", "Dolní Bělá" → "dolni-bela" (the parish URL on the portal has no diacritics)
    slug = unicodedata.normalize("NFKD", slug).encode("ascii", "ignore").decode().lower().replace(" ", "-")
    url = f"/contents/register/{ARCHIVE}/cirkev-rimskokatolicka/{slug}"
    out, n = [], 0
    while True:   # the book list shows 40 per page
        page = get(url + (f"?page={n}" if n else ""))
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            m = re.search(r'href="/register/[^/]+/([^"]+)"[^>]*>([^<]+)</a>', row)
            if not m:
                continue
            cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            out.append((m.group(1), [c for c in cells if c and c != ">"]))
        n += 1
        if f'{slug}?page={n}"' not in page:
            return out


@_old_kwargs(nazev="name")
def place_books(name):
    """Books whose description names the place (historical and similar names too), via the portal's register search by place."""
    url = "/searching/register?search_api_views_fulltext_1=" + urllib.parse.quote(name.strip())
    out, n = [], 0
    while True:   # results come 40 per page
        page = get(url + (f"&page={n}" if n else ""))
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            m = re.search(r'href="/register/[^/]+/([^"]+)"', row)
            if not m:
                continue
            cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            out.append((m.group(1), [c for c in cells if c and c != ">"]))
        n += 1
        if not re.search(rf"[?&](?:amp;)?page={n}\b", page) or n > 50:
            return out


def _year(s):
    m = re.search(r"\d{4}", s)
    return int(m.group()) if m else 9999


@_old_kwargs(knihy="books")
def print_by_parish(books):
    """Books grouped by parish (or office), parishes and books sorted by first year, so a place moving between parishes shows."""
    groups = {}
    for k, c in books:   # c = archive | book title | places | years and types | description
        name = re.sub(r"\s+\S*\d+\w*$", "", c[1]) if len(c) > 1 else k
        groups.setdefault((name, re.sub(r"-\d+\w*$", "", k)), []).append((k, c[2:]))
    for (name, slug), group_books in sorted(groups.items(), key=lambda g: min(_year(" ".join(c)) for _, c in g[1])):
        print(f"{name} (parish {slug})")
        for k, c in sorted(group_books, key=lambda x: _year(x[1][1] if len(x[1]) > 1 else "")):
            print(" ", k, "|", " | ".join(shorten(x, 160) for x in c))
        print()
    print("Note: the portal also matches historical and similar names. Use the places column to drop same-named places of other parishes.\n"
          "A place could belong to different parishes in different years (see the years); district office books are civil registers.")


def shorten(s, n=300):
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"


def _find_engine():
    """Put the engine checkout on sys.path when this adapter runs in place from engine/adapters/cz/.

    Through a workspace's tools/ shim the engine is importable already, and __file__ points into the workspace."""
    import importlib.util
    if importlib.util.find_spec("engine") is None:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))


@_old_kwargs(kniha="book", jen_vypsat="print_only")
def write_volume(book, print_only=False):
    book, fields, scans, _ = info(book)
    if "/" in book:   # official book (/amtsbuch/): archive and fond come from the book description
        volume_key = "pf_" + book.replace("/", "_")
        archive = " – ".join(x for x in (fields.get("Archiv", ""), fields.get("Název fondu", "")) if x)
        sig = fields.get("Signatura – ev./ukl. j. č.", book)
        kind = fields.get("Typ knihy", "")
        description = "; ".join(x for x in (fields.get("Datace", ""), fields.get("Místo", ""),
                                            fields.get("Původní nadpis", "")) if x)
        url = f"{BASE}/amtsbuch/{book}"
    else:
        volume_key, archive = f"pf_{book}", "SOA Plzeň – Sbírka matrik západních Čech"
        sig, kind = fields.get("Signatura", book), fields.get("Typ", "")
        description = "; ".join(x for x in (fields.get("Místo", ""), fields.get("Text desky", "")) if x)
        url = f"{BASE}/register/{ARCHIVE}/{book}"
    record = {"archiv": archive, "portal": "Porta fontium",
              "svazek": f"{sig}, {kind}".strip(", "), "popis": description[:300],
              "snimku": len(scans), "url": url}
    if print_only:
        print(volume_key, json.dumps(record, ensure_ascii=False, indent=1))
        return
    if ENGINE_ROOT or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                       not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
        _find_engine()
        from engine.core.ref_data import upsert_volume_engine
        upsert_volume_engine(ENGINE_ROOT or ROOT, volume_key, record)
    else:
        import zapis
        zapis.zapis("svazky", volume_key, record, sloucit=True)
    print(volume_key, "->", record["svazek"])


_CLI_ALIASES = {"fara": "parish", "obec": "place", "snimek": "scan", "svazek": "volume"}
_DEPRECATED = {
    "ARCHIV": "ARCHIVE", "PAUZA": "PAUSE_S", "adresa": "address", "kniha_page": "book_page", "snimek": "fetch_scan",
    "fara": "parish_books", "obec": "place_books", "vypis_obec": "print_by_parish", "zkrat": "shorten",
    "svazek": "write_volume",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"portafontium.{name} is deprecated, use portafontium.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"portafontium.{old} is deprecated, use portafontium.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


CENSUS_ARCHIVES = {
    "amp": "Archiv města Plzně", "soap-ch": "SOkA Cheb", "soap-do": "SOkA Domažlice",
    "soap-kt": "SOkA Klatovy", "soap-pj": "SOkA Plzeň-jih", "soap-pn": "SOA Plzeň",
    "soap-ps": "SOkA Plzeň-sever", "soap-ro": "SOkA Rokycany", "soap-tc": "SOkA Tachov",
}


def _fold(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()


def _census_page(url, name):
    cache_dir = os.path.join(_workspace_folder(ENGINE_ROOT or ROOT, "work", "pracovni"), ".cache_pf")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, name + ".html")
    if os.path.exists(path):
        return open(path, encoding="utf-8").read()
    page = get(url)
    if "/census/" in page or "/iipimage/" in page:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(page)
    return page


def census_overview():
    """[(archive, district, [years])] from /contents/census."""
    page = _census_page("/contents/census", "census_overview")
    districts = {}
    for arch, year, dist in re.findall(r'href="/census/([^/"]+)/(\d{4})/([^"?/]+)', page):
        districts.setdefault((arch, dist), set()).add(int(year))
    if not districts:
        sys.exit("Porta fontium: census overview (/contents/census) did not match expected format.")
    return [(a, d, sorted(yrs)) for (a, d), yrs in sorted(districts.items())]


def census_district(arch, year, district):
    """Villages/hamlets in one judicial district and year: [(name, house_count, first_house_id, summary_id)]."""
    page = _census_page(f"/census/{arch}/{year}/{district}", f"census_{arch}_{year}_{district}")
    out, seen = [], set()
    for m in re.finditer(
        r'<a href="/iipimage/(\d+)[^"]*" title="([^"]*)">[^<]*</a>\s*\((\d+) (?:domů|domy|dům)'
        r'(?:,\s*<a href="/iipimage/(\d+)[^"]*">souhrn)?',
        page,
    ):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            out.append((text(m.group(2)), int(m.group(3)), m.group(1), m.group(4) or ""))
    for name, summary in re.findall(r'(?:<br\s*/?>|<td[^>]*>)\s*([^<>()]+?)\s*\(<a href="/iipimage/(\d+)[^"]*">souhrn<', page):
        if summary not in seen:
            seen.add(summary)
            out.append((text(name), 0, "", summary))
    return out


def _matches_village(name, query):
    parts = re.split(r"\s+-\s+|\s*[(),]\s*", name)
    return _fold(query) in [_fold(c) for c in parts if c.strip()]


def census_search(village, district=None):
    overview = census_overview()
    if district:
        dk = _fold(district).replace(" ", "-")
        districts = [x for x in overview if x[1] in (dk, "okres-" + dk) or x[1].endswith("-" + dk)]
        if not districts:
            sys.exit(f"Judicial district \"{district}\" not found in census overview.")
    else:
        districts = [
            (arch, dist, years) for arch, dist, years in overview
            if any(_matches_village(n, village) for n, *_ in census_district(arch, years[-1], dist))
        ]
    hits = []
    for arch, dist, years in districts:
        for yr in years:
            for name, houses, first_id, summary_id in census_district(arch, yr, dist):
                if _matches_village(name, village):
                    hits.append((yr, name, houses, first_id, summary_id, f"{arch}/{dist}"))
    if not hits:
        sys.exit(f"Village \"{village}\" not found in Porta fontium census.")
    for yr, name, houses, first_id, summary_id, where in sorted(hits):
        print(yr, "|", name, "|", f"{houses} houses" if houses else "summary only", "|",
              first_id or "-", "|", f"summary {summary_id}" if summary_id else "-", "|", where)
    return hits


def census_houses(house_id):
    _, page = book_page(str(house_id))
    cp = _house_number(page)
    items = [(cp, str(house_id))] if cp else []
    items += [(c.strip(), i) for i, c in re.findall(r'<a href="/iipimage/(\d+)[^"]*">\s*Nr\.\s*([^<]+)</a>', page)]
    if not items:
        sys.exit(f"Page {house_id} has no census house list.")
    sort_key = lambda c: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", c[0])]
    rows = sorted(dict(items).items(), key=sort_key)
    for num, hid in rows:
        print(f"čp. {num} | {hid}")
    other_years = re.findall(r'<a href="/iipimage/(\d+)[^"]*">\s*(\d{4})\s*</a>', page)
    if other_years:
        print(f"Same house (čp. {items[0][0]}) in other years:", ", ".join(f"{r} -> {i}" for i, r in other_years))
    return rows


if __name__ == "__main__":
    a = sys.argv[1:]
    if '--engine-root' in a:
        pos = a.index('--engine-root')
        ENGINE_ROOT = os.path.abspath(a[pos + 1])
        del a[pos:pos + 2]
    if not a:
        sys.exit(__doc__)
    a = [_CLI_ALIASES.get(a[0], a[0])] + a[1:]
    if a[0] == "parish" and len(a) > 1:
        books = parish_books(a[1])
        if not books:
            sys.exit(f"Parish \"{a[1]}\" not found or has no books. Check the URL part (e.g. dolni-bela). "
                     f"Same-named parishes carry a district suffix (plana-ps, radnice-ro); "
                     f"portafontium.py place \"{a[1]}\" shows the right one.")
        for k, c in books:
            print(k, "|", " | ".join(shorten(x) for x in c[1:]))
    elif a[0] == "place" and len(a) > 1:
        books = place_books(" ".join(a[1:]))
        if not books:
            sys.exit(f"Place \"{' '.join(a[1:])}\" not found in book descriptions. Try another form of the name (Stajanovice vs. "
                     "Stojanovice, the German name) or a neighbouring place.")
        print_by_parish(books)
    elif a[0] == "info" and len(a) > 1:
        k, f, s, _ = info(a[1])
        for lab, val in f.items():
            print(f"{lab}: {val}")
        print("scans:", len(s))
    elif a[0] == "scan" and len(a) > 3:
        rest = a[4:]
        crop = None
        for x in rest:
            if "," in x:
                try:
                    crop = tuple(float(v) for v in x.split(","))
                except ValueError:
                    crop = ()
                if len(crop) != 4:   # a bad crop must not silently download the whole page
                    sys.exit(f"give crop \"{x}\" as four numbers x0,y0,x1,y1 (fractions 0-1)")
        fetch_scan(a[1], a[2], a[3], "preview" in rest or "nahled" in rest, crop)
    elif a[0] == "link" and len(a) > 2:
        print(BASE + scan(a[1], a[2])[3])
    elif a[0] == "volume" and len(a) > 1:
        write_volume(a[1], print_only="print" in a[2:] or "vypis" in a[2:])
    elif a[0] in ("census", "scitani") and len(a) == 1:
        for arch, dist, years in census_overview():
            print(arch, "|", dist.replace("okres-", ""), "|", ", ".join(map(str, years)))
    elif a[0] in ("census", "scitani") and len(a) in (2, 3):
        census_search(a[1], a[2] if len(a) > 2 else None)
    elif a[0] in ("houses", "domy") and len(a) > 1 and a[1].isdigit():
        census_houses(a[1])
    else:
        sys.exit(__doc__)
