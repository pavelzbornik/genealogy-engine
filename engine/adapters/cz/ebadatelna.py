#!/usr/bin/env python3
"""Parish registers and archival records of SOA Praha (eBadatelna, ebadatelna.soapraha.cz) without a browser or login.

DISABLED FOR NOW: since 2 Nov 2026 the archive bans this tool (robots.txt "User-agent: rodokmen / Disallow: /", HTTP 403),
so the brake in tools/brake.py stops it. Only link and a-link (no network) work, plus scan / a-scan with scans
that the browser saved to the cache (crop and preview with no network). Read the registers in the browser
(reference/portaly.md, SOA Praha). The tool stays in case the archive allows access again.

Usage (from the project root):
  ebadatelna.py search "Place"             -> localities from the portal's autocomplete (full name "Place - obec X - okres Y");
                                            the portal has no numeric locality ids, so pass the full name to "registers"
  ebadatelna.py registers <"Place"|"full name">
                                         -> registers of a locality: matrikaId | book | type | years | parish | scans
                                            (if several places share the name, it lists them; give the full name with the district)
  ebadatelna.py info <matrikaId>          -> book, parish (creator), district, types and years, contents, localities, scan count
  ebadatelna.py scan <matrikaId> <scan> <output.jpg> [preview] [x0,y0,x1,y1]
                                         -> downloads the scan at full resolution (the portal serves the whole scan in one
                                            request, without tiles); "preview" = 1/4 resolution; x0,y0,x1,y1 = crop
                                            as fractions of width/height (0-1), e.g. 0.5,0,1,0.5 = top right quarter
  ebadatelna.py link <matrikaId> <scan>   -> permanent link to the scan (the "odkaz" field in data/zaznamy.json)
  ebadatelna.py volume <matrikaId>        -> writes the volume to data/svazky.json (key ebad_<matrikaId>)
  ebadatelna.py a-info <archivalieId>     -> the same for archival records (urbaria, land books ...)
  ebadatelna.py a-scan <archivalieId> <scan> <output.jpg> [preview] [x0,y0,x1,y1]
  ebadatelna.py a-link <archivalieId> <scan>
  ebadatelna.py a-volume <archivalieId>   -> key ebad_a_<archivalieId>
Permanent links: register https://ebadatelna.soapraha.cz/d/<matrikaId>/<scan>,
                 archival record https://ebadatelna.soapraha.cz/a/<archivalieId>/<scan>
Scans are numbered from 1 (as in the portal's viewer). Crop and preview need ImageMagick (magick).
The portal has daily maintenance around 4:44 (about 2 minutes). Go easy on the server: download only the scans you read.
The Czech aliases hledat, matriky, snimek, svazek, a-snimek, a-svazek and nahled still work until every known workspace uses the English names.
"""
import functools, glob, html, http.client, http.cookiejar, json, os, re, shutil, subprocess, sys, tempfile, time, unicodedata
import urllib.error, urllib.parse, urllib.request
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
import cache  # noqa: E402 - shared scan cache (tools/cache.py)


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"ebadatelna.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows even without -X utf8 (cp1250 cannot print e.g. "→")
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://ebadatelna.soapraha.cz"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_cj = http.cookiejar.CookieJar()
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cj))
_op.addheaders = [("User-Agent", "Mozilla/5.0 (rodokmen)"), ("Accept-Language", "cs")]   # the rodokmen name stays on purpose, see brake.UA
MISSING_PAGE_MARK = "neexistující stránku"
PAUSE_S = 0.5   # s before each request, to go easy on the server even when called in a loop


class ToolError(Exception):
    pass


def maintenance_hint():
    t = time.localtime()
    return " The portal is probably in daily maintenance now (around 4:44, ~2 min). Try again in a few minutes." \
        if (t.tm_hour, t.tm_min) >= (4, 40) and (t.tm_hour, t.tm_min) <= (4, 52) else ""


def get(path, referer=None, binary=False, data=None, ajax_base=None):
    """GET/POST with retries (2, 4, 8 s; longer on HTTP 429). Returns (content, final URL)."""
    url = path if path.startswith("http") else BASE + path
    wait = 0
    for attempt in range(4):
        time.sleep(wait or PAUSE_S)
        wait = 2 ** (attempt + 1)
        req = urllib.request.Request(url, data=data)
        if referer:
            req.add_header("Referer", referer)
        if data is not None:
            req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
        if ajax_base:
            req.add_header("Wicket-Ajax", "true")
            req.add_header("Wicket-Ajax-BaseURL", ajax_base)
            req.add_header("X-Requested-With", "XMLHttpRequest")
        try:
            with _op.open(req, timeout=90) as r:
                d = r.read()
                return (d if binary else d.decode("utf-8", "replace")), r.geturl()
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:   # too many requests: wait (per Retry-After) and try again
                ra = e.headers.get("Retry-After", "")
                wait = min(int(ra), 120) if ra.isdigit() else 30 * (attempt + 1)
                print(f"ebadatelna: HTTP 429, waiting {wait}s before retry {attempt + 2}/4 ({url})", file=sys.stderr)
            elif e.code >= 500 and attempt < 3:
                print(f"ebadatelna: HTTP {e.code}, waiting {wait}s before retry {attempt + 2}/4 ({url})", file=sys.stderr)
            else:
                raise ToolError(f"the portal returned HTTP error {e.code} ({url}).{maintenance_hint()}")
        except (OSError, http.client.HTTPException) as e:   # also a cut-off transfer (IncompleteRead)
            if attempt == 3:
                raise ToolError(f"the portal does not respond ({e}).{maintenance_hint() or ' Try again in a while.'}")
            print(f"ebadatelna: {e}, waiting {wait}s before retry {attempt + 2}/4 ({url})", file=sys.stderr)


def text(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def years(s):
    s = s.replace(" - ", "–").strip()
    return "" if s in ("---", "") else s


def strip_diacritics(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


# ---------- book / archival record description ----------

def info_rows(page):
    """Label -> values pairs from the "tableMatrikaBasicInfoRow" tables."""
    out = {}
    for row in page.split('class="tableMatrikaBasicInfoRow"')[1:]:
        cols = [text(c) for c in re.findall(r'<div class="tableMatrikaBasicInfoColumn[^"]*">\s*<div[^>]*>(.*?)</div>',
                                            row, re.S)]
        if cols and cols[0] and cols[0] not in out:
            out[cols[0]] = cols[1:]
    return out


def localities(page):
    return [text(x).split(" / ")[0] for x in re.findall(r'<div class="obecCastLabel">(.*?)</div>', page, re.S)]


@_old_kwargs(co="what")
def fetch_page(path, what):
    page, url = get(path)
    if MISSING_PAGE_MARK in page:
        raise ToolError(f"{what} not found. Check the number.")
    if "obecCastLabel" not in page and "tableMatrikaBasicInfo" not in page:
        raise ToolError(f"page {url} does not have the expected content (portal maintenance?).{maintenance_hint()}")
    return page


def info(mid):
    page = fetch_page(f"/pages/MatrikaPage/matrikaId/{mid}", f"register {mid}")
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    r = info_rows(page)
    creator = re.search(r'class="puvodceLink"[^>]*>(.*?)</div>', page, re.S)
    record_types = []
    for k, v in r.items():
        for pref, abbr in (("Naroz", "N"), ("Odda", "O"), ("Zem", "Z"), ("Birth", "N"), ("Marr", "O"), ("Death", "Z")):
            if k.startswith(pref):
                if v and years(v[0]):
                    record_types.append(f"{abbr} {years(v[0])}")
                if len(v) > 1 and years(v[1]):
                    record_types.append(f"{abbr}i {years(v[1])}")
    contents = re.search(r'tableMatrikaDescriptionHeader1">\s*<span>(.*?)</span>.*?tableMatrikaDescriptionHeader1">\s*'
                      r'<span>(.*?)</span>', page, re.S)
    scan_count = next((v[0] for k, v in r.items() if k.startswith(("Počet snímků", "Number of scans")) and v), "")
    district = next((v[0] for k, v in r.items() if k.startswith(("Okres", "District")) and v), "")
    return {"kniha": text(h1.group(1)) if h1 else f"matrika {mid}", "puvodce": text(creator.group(1)) if creator else "",
            "okres": district, "druhy": record_types, "obsah": text(contents.group(2)) if contents else "",
            "lokality": localities(page), "snimku": int(scan_count) if scan_count.isdigit() else None,
            "url": f"{BASE}/pages/MatrikaPage/matrikaId/{mid}"}


def a_info(aid):
    page = fetch_page(f"/pages/ArchivaliePage/archivalieId/{aid}", f"archival record {aid}")
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    r = info_rows(page)
    fields = {k: v[0] for k, v in r.items() if v and v[0] and v[0] != "---"}
    description = re.search(r"<span>Popis archiválie</span>.*?<span>(.*?)</span>", page, re.S)
    scan_count = fields.get("Snímky", fields.get("Scans", ""))
    return {"nazev": text(h1.group(1)) if h1 else f"archiválie {aid}", "pole": fields,
            "popis": text(description.group(1)) if description and text(description.group(1)) != "---" else "",
            "lokality": localities(page), "snimku": int(scan_count) if scan_count.isdigit() else None,
            "url": f"{BASE}/pages/ArchivaliePage/archivalieId/{aid}"}


# ---------- locality and register search ----------

def _search_page():
    get("/pages/IndexPage")   # starts a session (cookie) with the Czech locale; without it the portal finds nothing
    page, url = get("/pages/SearchMatrikaPage")
    m = re.search(r"var availableTags1 = (\[.*?\]);", page, re.S)
    if not m:
        raise ToolError(f"locality list not found on the search page (portal maintenance?).{maintenance_hint()}")
    return json.loads(m.group(1)), page, url


def _matches(tag, token):
    t = strip_diacritics(tag)
    place_name, _, rest = t.partition(" - ")
    municipality = rest.split(" - ")[0].removeprefix("obec ")
    return any(re.search(r"(^|\s)" + re.escape(token), w) for w in (place_name, municipality))


@_old_kwargs(nazev="title", tagy="tags")
def find_localities(title, tags=None):
    tags = tags or _search_page()[0]
    token = strip_diacritics(title.strip())
    return list(dict.fromkeys(t for t in tags if _matches(t, token)))


def _pick_locality(arg, tags):
    s, a = arg.strip().lower(), strip_diacritics(arg.strip())
    # exact match with diacritics first: "Příbram" and "Přibram" are two different autocomplete entries
    exact = [t for t in tags if t.lower() == s] or [t for t in tags if strip_diacritics(t) == a] or \
             [t for t in tags if t.lower().partition(" - ")[0] == s] or \
             [t for t in tags if strip_diacritics(t).partition(" - ")[0] == a]
    candidates = list(dict.fromkeys(exact)) or find_localities(arg, tags)   # the autocomplete also has duplicate entries
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise ToolError(f"locality \"{arg}\" is not in eBadatelna (try another form of the name, e.g. without \"Dolní\", "
                    f"or `search`).")
    raise ToolError(f"\"{arg}\" matches several localities. Give the full name in quotes:\n  " + "\n  ".join(candidates[:40])
                + ("\n  ..." if len(candidates) > 40 else ""))


def _ajax(href, page_url, base, data=None):
    xml, _ = get(urllib.parse.urljoin(page_url, href), referer=page_url, ajax_base=base,
                 data=urllib.parse.urlencode(data).encode() if data is not None else None)
    if "<ajax-response>" not in xml:
        raise ToolError("the portal returned no search results (session expired or maintenance?)." + maintenance_hint())
    return "".join(re.findall(r"<!\[CDATA\[(.*?)\]\]>", xml, re.S)), xml


def _handler(xml, title):
    m = re.search(r'"u":"([^"]*-' + re.escape(title) + r')"', xml)
    return m.group(1) if m else None


def list_registers(arg):
    if arg.isdigit():
        raise ToolError("eBadatelna has no numeric locality ids. Give the place name (or the full name from `search`).")
    tags, page, url = _search_page()
    locality = _pick_locality(arg, tags)
    base = re.search(r'Wicket\.Ajax\.baseUrl="([^"]*)"', page)
    button = _handler(page, "searchForm-searchButton")
    if not base or not button:
        raise ToolError("the search form has changed. The tool needs updating.")
    contents, xml = _ajax(button, url, base.group(1), {"searchType": "1", "keywordBox:searchTokenIn": "radio0",
                                             "keywordBox:searchToken": locality, "dateYearFrom": "1000",
                                             "dateYearTo": "2100", "searchButton": "1"})
    total = re.search(r"nalezeno (\d+)", contents)
    total = int(total.group(1)) if total else 0
    out = {}

    def collect(contents):
        added = 0
        for m in re.finditer(r'<tr name="dataLink"[^>]*matrikaId/(\d+)"[^>]*>(.*?)</tr>', contents, re.S):
            if m.group(1) not in out:
                out[m.group(1)] = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)]
                added += 1
        return added

    collect(contents)
    if len(out) < total:   # more than 50 results: switch to 100 per page and page on
        h = _handler(xml, "resultsOnPagePanel-resultsOnPage")
        if h:
            contents, xml = _ajax(h, url, base.group(1), {"tableContainer:resultsOnPagePanel:resultsOnPage": "100"})
            collect(contents)
        while len(out) < total:
            h = _handler(xml, "pagination-results-nextPageUrl")
            if not h:
                break
            contents, xml = _ajax(h, url, base.group(1))
            if not collect(contents):
                break
    return locality, total, out


def register_row(mid, c):
    # columns: book | creator type | district | locality count | localities | N | O | Z | index N | index O | index Z | scans
    c = c + [""] * (12 - len(c))
    kinds, year_ranges = [], []
    for abbr, v in zip(("N", "O", "Z", "Ni", "Oi", "Zi"), c[5:11]):
        if years(v):
            year_ranges.append(f"{abbr} {years(v)}")
            if abbr[0] not in kinds:
                kinds.append(abbr[0])
    if any(years(v) for v in c[8:11]):
        kinds.append("I")
    parish = re.sub(r"\s+\d+\w*$", "", c[0])
    if c[1] and not c[1].startswith("Římskokatol"):
        parish += f" ({c[1]})"
    return f"{mid} | {c[0]} | {'+'.join(kinds) or '?'} | {', '.join(year_ranges) or '?'} | {parish}, district {c[2]} | {c[11]} scans"


# ---------- scans ----------

def magick():
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 has no magick; on Windows convert.exe is another program
    if not m:
        raise ToolError("ImageMagick (magick) is missing. It is needed for preview, crop and reading the dimensions.")
    return m


def dimensions(path):
    try:
        m = magick()
    except ToolError:   # without ImageMagick the whole scan is still saved, we just skip printing its size
        return "?"
    r = subprocess.run([m, path + "[0]", "-format", "%wx%h", "info:"], capture_output=True, text=True)
    return r.stdout.strip() or "?"


@_old_kwargs(druh="kind")
def scan_link(kind, xid, n):
    return f"{BASE}/{kind}/{xid}/{n}"


@_old_kwargs(druh="kind", volby="options")
def save_scan(kind, xid, n, out, options):
    if not str(n).isdigit() or int(n) < 1:
        raise ToolError(f"the scan number must be a whole number from 1 (got \"{n}\").")
    preview = "preview" in options or "nahled" in options
    crop = next((v for v in options if v not in ("preview", "nahled")), None)
    if crop:
        try:
            x0, y0, x1, y1 = (float(v) for v in crop.split(","))
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
        except (ValueError, AssertionError):
            raise ToolError(f"crop \"{crop}\" must be x0,y0,x1,y1 as fractions 0-1 (x0<x1, y0<y1), e.g. 0,0,0.5,0.5.")
    ref = scan_link(kind, xid, n)
    # the archive bans the tool (robots.txt): take the scan only from the cache, where the browser saved it (reference/portaly.md)
    cached = cache.cache_path(cache.ebadatelna_key(kind, xid, n))
    if not os.path.exists(cached):
        raise ToolError(f"scan {ref} is not saved yet. Open it in the browser and save it with the snippet from reference/portaly.md "
                    "(SOA Praha), then run this command again. The archive bans downloads by the tool.")
    print("from the cache, no download:", cached)
    with open(cached, "rb") as f:
        data = f.read()
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        raise ToolError(f"the saved scan {cached} is damaged. Delete it and save it again from the browser.")
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    jpeg_out = os.path.splitext(out)[1].lower() in (".jpg", ".jpeg")
    if not preview and not crop and data[:3] == b"\xff\xd8\xff" and jpeg_out:
        with open(out, "wb") as f:   # the original file unchanged (no re-encoding)
            f.write(data)
    else:
        with tempfile.TemporaryDirectory(prefix="ebad_") as tmp:
            src_f = os.path.join(tmp, "scan.jpg" if data[:3] == b"\xff\xd8\xff" else "scan.png")
            with open(src_f, "wb") as f:
                f.write(data)
            cmd = [magick(), src_f]
            if crop:
                wh = dimensions(src_f)
                if not re.fullmatch(r"\d+x\d+", wh):
                    raise ToolError("ImageMagick could not read the downloaded scan (damaged transfer?). Try again.")
                w, h = (int(v) for v in wh.split("x"))
                cw, ch = round((x1 - x0) * w), round((y1 - y0) * h)
                cmd += ["-crop", f"{cw}x{ch}+{round(x0 * w)}+{round(y0 * h)}", "+repage"]
            if preview:
                cmd += ["-resize", "25%"]
            r = subprocess.run(cmd + ["-quality", "92", out], capture_output=True, text=True)
            if r.returncode:
                raise ToolError(f"ImageMagick failed: {r.stderr.strip()[:300]}")
    print(out, dimensions(out), "link:", ref)


# ---------- svazky.json ----------

def _find_engine():
    """Put the engine checkout on sys.path when this adapter runs in place from engine/adapters/cz/.

    Through a workspace's tools/ shim the engine is importable already, and __file__ points into the workspace."""
    import importlib.util
    if importlib.util.find_spec("engine") is None:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))


@_old_kwargs(klic="key", zaznam="record")
def write_volume(key, record):
    if ENGINE_ROOT or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                       not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
        _find_engine()
        from engine.core.ref_data import upsert_volume_engine
        upsert_volume_engine(ENGINE_ROOT or ROOT, key, record)
    else:
        import zapis
        zapis.zapis("svazky", key, record, sloucit=True)
    print(f"{key} -> {record['svazek']}")


def shorten(s, n=300):
    return s if len(s) <= n else s[:n - 1].rsplit(", ", 1)[0] + " …"


def volume(mid):
    i = info(mid)
    write_volume(f"ebad_{mid}", {
        "archiv": "SOA Praha – Sbírka matrik", "portal": "eBadatelna",
        "svazek": ", ".join([i["kniha"]] + i["druhy"]), "popis": shorten(", ".join(i["lokality"])),
        "snimku": i["snimku"], "url": i["url"]})


def a_volume(aid):
    i = a_info(aid)
    p = i["pole"]
    archive = "SOA Praha" if p.get("Místo uložení", "Státní oblastní archiv v Praze") == "Státní oblastní archiv v Praze" \
        else p["Místo uložení"]
    if p.get("Archivní fond"):
        archive += " – " + p["Archivní fond"]
    dating = years(p.get("Datace od do", "")) or p.get("Datace rok", "")
    title = i["nazev"] + (f", {dating}" if dating and dating not in i["nazev"] else "") + \
        (f", inv. č. {p['Inventární číslo']}" if p.get("Inventární číslo") else "") + \
        (f", sign. {p['Signatura']}" if p.get("Signatura") else "")
    description = " ".join(x for x in (i["popis"], "Lokality: " + ", ".join(i["lokality"]) if i["lokality"] else "") if x)
    write_volume(f"ebad_a_{aid}", {"archiv": archive, "portal": "eBadatelna", "svazek": title,
                                   "popis": shorten(description), "snimku": i["snimku"], "url": i["url"]})


def main(a):
    global ENGINE_ROOT
    a = list(a)
    if '--engine-root' in a:
        pos = a.index('--engine-root')
        ENGINE_ROOT = os.path.abspath(a[pos + 1])
        del a[pos:pos + 2]
    if a:
        a[0] = _CLI_ALIASES.get(a[0], a[0])
    if not a or a[0] not in COMMANDS or len(a) < COMMANDS[a[0]]:
        sys.exit(__doc__)
    cmd = a[0]
    if cmd in ("info", "volume", "scan", "link", "a-info", "a-volume", "a-scan", "a-link") and not a[1].isdigit():
        raise ToolError(f"the id must be a number (got \"{a[1]}\").")
    if cmd == "search":
        results = find_localities(a[1])
        if not results:
            raise ToolError(f"nothing found for \"{a[1]}\". Try a shorter form of the name or the name without a qualifier.")
        for t in results:
            print(t)
    elif cmd == "registers":
        locality, total, out = list_registers(a[1])
        print(f"# {locality}: {total} books")
        for mid, c in out.items():
            print(register_row(mid, c))
    elif cmd == "info":
        i = info(a[1])
        print(i["kniha"])
        print("parish (creator):", i["puvodce"], "| district:", i["okres"])
        print("types and years:", ", ".join(i["druhy"]) or "?")
        print("scans:", i["snimku"])
        if i["obsah"] and i["obsah"] != "---":
            print("contents:", i["obsah"])
        print("localities:", ", ".join(i["lokality"]))
        print("link:", i["url"])
    elif cmd in ("scan", "a-scan"):
        save_scan("d" if cmd == "scan" else "a", a[1], a[2], a[3], a[4:])
    elif cmd in ("link", "a-link"):
        if not a[2].isdigit() or int(a[2]) < 1:
            raise ToolError(f"the scan number must be a whole number from 1 (got \"{a[2]}\").")
        print(scan_link("d" if cmd == "link" else "a", a[1], a[2]))
    elif cmd == "volume":
        volume(a[1])
    elif cmd == "a-info":
        i = a_info(a[1])
        print(i["nazev"])
        for k, v in i["pole"].items():
            print(f"{k}: {v}")
        if i["popis"]:
            print("description:", i["popis"])
        print("localities:", ", ".join(i["lokality"]))
        print("link:", i["url"])
    elif cmd == "a-volume":
        a_volume(a[1])


COMMANDS = {"search": 2, "registers": 2, "info": 2, "scan": 4, "link": 3, "volume": 2,
            "a-info": 2, "a-scan": 4, "a-link": 3, "a-volume": 2}
_CLI_ALIASES = {"hledat": "search", "matriky": "registers", "snimek": "scan", "svazek": "volume",
                "a-snimek": "a-scan", "a-svazek": "a-volume"}
ENGINE_ROOT = None

_DEPRECATED = {
    "NEEXISTUJE": "MISSING_PAGE_MARK", "PAUZA": "PAUSE_S", "Chyba": "ToolError", "udrzba": "maintenance_hint",
    "roky": "years", "bez_diakritiky": "strip_diacritics", "radky": "info_rows", "lokality": "localities",
    "stranka": "fetch_page", "hledat": "find_localities", "matriky": "list_registers", "radek_matriky": "register_row",
    "rozmer": "dimensions", "odkaz": "scan_link", "snimek": "save_scan", "zapis_svazek": "write_volume",
    "zkrat": "shorten", "svazek": "volume", "a_svazek": "a_volume", "PRIKAZY": "COMMANDS",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"ebadatelna.{name} is deprecated, use ebadatelna.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"ebadatelna.{old} is deprecated, use ebadatelna.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ToolError as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        sys.exit("interrupted")
