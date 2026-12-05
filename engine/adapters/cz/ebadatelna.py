#!/usr/bin/env python3
"""Parish registers and archival records of SOA Praha (eBadatelna, ebadatelna.soapraha.cz) without a browser or login.

DISABLED FOR NOW: since 2 Nov 2026 the archive bans this tool (robots.txt "User-agent: rodokmen / Disallow: /", HTTP 403),
so the brake in tools/slusne.py stops it. Only link and a-link (no network) work, plus snimek / a-snimek with scans
that the browser saved to the cache (crop and preview with no network). Read the registers in the browser
(reference/portaly.md, SOA Praha). The tool stays in case the archive allows access again.

Usage (from the project root):
  ebadatelna.py hledat "Place"             -> localities from the portal's autocomplete (full name "Place - obec X - okres Y");
                                            the portal has no numeric locality ids, so pass the full name to "matriky"
  ebadatelna.py matriky <"Place"|"full name">
                                         -> registers of a locality: matrikaId | book | type | years | parish | scans
                                            (if several places share the name, it lists them; give the full name with the district)
  ebadatelna.py info <matrikaId>          -> book, parish (creator), district, types and years, contents, localities, scan count
  ebadatelna.py snimek <matrikaId> <scan> <output.jpg> [nahled] [x0,y0,x1,y1]
                                         -> downloads the scan at full resolution (the portal serves the whole scan in one
                                            request, without tiles); "nahled" = 1/4 resolution; x0,y0,x1,y1 = crop
                                            as fractions of width/height (0-1), e.g. 0.5,0,1,0.5 = top right quarter
  ebadatelna.py link <matrikaId> <scan>   -> permanent link to the scan (the "odkaz" field in data/zaznamy.json)
  ebadatelna.py svazek <matrikaId>        -> writes the volume to data/svazky.json (key ebad_<matrikaId>)
  ebadatelna.py a-info <archivalieId>     -> the same for archival records (urbaria, land books ...)
  ebadatelna.py a-snimek <archivalieId> <scan> <output.jpg> [nahled] [x0,y0,x1,y1]
  ebadatelna.py a-link <archivalieId> <scan>
  ebadatelna.py a-svazek <archivalieId>   -> key ebad_a_<archivalieId>
Permanent links: register https://ebadatelna.soapraha.cz/d/<matrikaId>/<scan>,
                 archival record https://ebadatelna.soapraha.cz/a/<archivalieId>/<scan>
Scans are numbered from 1 (as in the portal's viewer). Crop and preview need ImageMagick (magick).
The portal has daily maintenance around 4:44 (about 2 minutes). Go easy on the server: download only the scans you read.
"""
import glob, html, http.client, http.cookiejar, json, os, re, shutil, subprocess, sys, tempfile, time, unicodedata
import urllib.error, urllib.parse, urllib.request
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__))); import slusne  # noqa: E402 - brake against archive blocking (shared request limit, tools/slusne.py)
import cache  # noqa: E402 - shared scan cache (tools/cache.py)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows even without -X utf8 (cp1250 cannot print e.g. "→")
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://ebadatelna.soapraha.cz"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_cj = http.cookiejar.CookieJar()
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cj))
_op.addheaders = [("User-Agent", "Mozilla/5.0 (rodokmen)"), ("Accept-Language", "cs")]
NEEXISTUJE = "neexistující stránku"
PAUZA = 0.5   # s before each request, to go easy on the server even when called in a loop


class Chyba(Exception):
    pass


def udrzba():
    t = time.localtime()
    return " The portal is probably in daily maintenance now (around 4:44, ~2 min). Try again in a few minutes." \
        if (t.tm_hour, t.tm_min) >= (4, 40) and (t.tm_hour, t.tm_min) <= (4, 52) else ""


def get(path, referer=None, binary=False, data=None, ajax_base=None):
    """GET/POST with retries (2, 4, 8 s; longer on HTTP 429). Returns (content, final URL)."""
    url = path if path.startswith("http") else BASE + path
    wait = 0
    for attempt in range(4):
        time.sleep(wait or PAUZA)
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
            elif e.code < 500 or attempt == 3:
                raise Chyba(f"the portal returned HTTP error {e.code} ({url}).{udrzba()}")
        except (OSError, http.client.HTTPException) as e:   # also a cut-off transfer (IncompleteRead)
            if attempt == 3:
                raise Chyba(f"the portal does not respond ({e}).{udrzba() or ' Try again in a while.'}")


def text(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def roky(s):
    s = s.replace(" - ", "–").strip()
    return "" if s in ("---", "") else s


def bez_diakritiky(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


# ---------- book / archival record description ----------

def radky(page):
    """Label -> values pairs from the "tableMatrikaBasicInfoRow" tables."""
    out = {}
    for row in page.split('class="tableMatrikaBasicInfoRow"')[1:]:
        cols = [text(c) for c in re.findall(r'<div class="tableMatrikaBasicInfoColumn[^"]*">\s*<div[^>]*>(.*?)</div>',
                                            row, re.S)]
        if cols and cols[0] and cols[0] not in out:
            out[cols[0]] = cols[1:]
    return out


def lokality(page):
    return [text(x).split(" / ")[0] for x in re.findall(r'<div class="obecCastLabel">(.*?)</div>', page, re.S)]


def stranka(path, co):
    page, url = get(path)
    if NEEXISTUJE in page:
        raise Chyba(f"{co} not found. Check the number.")
    if "obecCastLabel" not in page and "tableMatrikaBasicInfo" not in page:
        raise Chyba(f"page {url} does not have the expected content (portal maintenance?).{udrzba()}")
    return page


def info(mid):
    page = stranka(f"/pages/MatrikaPage/matrikaId/{mid}", f"register {mid}")
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    r = radky(page)
    puv = re.search(r'class="puvodceLink"[^>]*>(.*?)</div>', page, re.S)
    druhy = []
    for k, v in r.items():
        for pref, zk in (("Naroz", "N"), ("Odda", "O"), ("Zem", "Z"), ("Birth", "N"), ("Marr", "O"), ("Death", "Z")):
            if k.startswith(pref):
                if v and roky(v[0]):
                    druhy.append(f"{zk} {roky(v[0])}")
                if len(v) > 1 and roky(v[1]):
                    druhy.append(f"{zk}i {roky(v[1])}")
    obsah = re.search(r'tableMatrikaDescriptionHeader1">\s*<span>(.*?)</span>.*?tableMatrikaDescriptionHeader1">\s*'
                      r'<span>(.*?)</span>', page, re.S)
    sn = next((v[0] for k, v in r.items() if k.startswith(("Počet snímků", "Number of scans")) and v), "")
    okres = next((v[0] for k, v in r.items() if k.startswith(("Okres", "District")) and v), "")
    return {"kniha": text(h1.group(1)) if h1 else f"matrika {mid}", "puvodce": text(puv.group(1)) if puv else "",
            "okres": okres, "druhy": druhy, "obsah": text(obsah.group(2)) if obsah else "",
            "lokality": lokality(page), "snimku": int(sn) if sn.isdigit() else None,
            "url": f"{BASE}/pages/MatrikaPage/matrikaId/{mid}"}


def a_info(aid):
    page = stranka(f"/pages/ArchivaliePage/archivalieId/{aid}", f"archival record {aid}")
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    r = radky(page)
    pole = {k: v[0] for k, v in r.items() if v and v[0] and v[0] != "---"}
    popis = re.search(r"<span>Popis archiválie</span>.*?<span>(.*?)</span>", page, re.S)
    sn = pole.get("Snímky", pole.get("Scans", ""))
    return {"nazev": text(h1.group(1)) if h1 else f"archiválie {aid}", "pole": pole,
            "popis": text(popis.group(1)) if popis and text(popis.group(1)) != "---" else "",
            "lokality": lokality(page), "snimku": int(sn) if sn.isdigit() else None,
            "url": f"{BASE}/pages/ArchivaliePage/archivalieId/{aid}"}


# ---------- locality and register search ----------

def _hledaci_stranka():
    get("/pages/IndexPage")   # starts a session (cookie) with the Czech locale; without it the portal finds nothing
    page, url = get("/pages/SearchMatrikaPage")
    m = re.search(r"var availableTags1 = (\[.*?\]);", page, re.S)
    if not m:
        raise Chyba(f"locality list not found on the search page (portal maintenance?).{udrzba()}")
    return json.loads(m.group(1)), page, url


def _shoda(tag, token):
    t = bez_diakritiky(tag)
    jmeno, _, zbytek = t.partition(" - ")
    obec = zbytek.split(" - ")[0].removeprefix("obec ")
    return any(re.search(r"(^|\s)" + re.escape(token), w) for w in (jmeno, obec))


def hledat(nazev, tagy=None):
    tagy = tagy or _hledaci_stranka()[0]
    token = bez_diakritiky(nazev.strip())
    return list(dict.fromkeys(t for t in tagy if _shoda(t, token)))


def _vyber_lokalitu(arg, tagy):
    s, a = arg.strip().lower(), bez_diakritiky(arg.strip())
    # exact match with diacritics first: "Příbram" and "Přibram" are two different autocomplete entries
    presne = [t for t in tagy if t.lower() == s] or [t for t in tagy if bez_diakritiky(t) == a] or \
             [t for t in tagy if t.lower().partition(" - ")[0] == s] or \
             [t for t in tagy if bez_diakritiky(t).partition(" - ")[0] == a]
    kandidati = list(dict.fromkeys(presne)) or hledat(arg, tagy)   # the autocomplete also has duplicate entries
    if len(kandidati) == 1:
        return kandidati[0]
    if not kandidati:
        raise Chyba(f"locality \"{arg}\" is not in eBadatelna (try another form of the name, e.g. without \"Dolní\", "
                    f"or `hledat`).")
    raise Chyba(f"\"{arg}\" matches several localities. Give the full name in quotes:\n  " + "\n  ".join(kandidati[:40])
                + ("\n  ..." if len(kandidati) > 40 else ""))


def _ajax(odkaz, page_url, base, data=None):
    xml, _ = get(urllib.parse.urljoin(page_url, odkaz), referer=page_url, ajax_base=base,
                 data=urllib.parse.urlencode(data).encode() if data is not None else None)
    if "<ajax-response>" not in xml:
        raise Chyba("the portal returned no search results (session expired or maintenance?)." + udrzba())
    return "".join(re.findall(r"<!\[CDATA\[(.*?)\]\]>", xml, re.S)), xml


def _handler(xml, nazev):
    m = re.search(r'"u":"([^"]*-' + re.escape(nazev) + r')"', xml)
    return m.group(1) if m else None


def matriky(arg):
    if arg.isdigit():
        raise Chyba("eBadatelna has no numeric locality ids. Give the place name (or the full name from `hledat`).")
    tagy, page, url = _hledaci_stranka()
    lok = _vyber_lokalitu(arg, tagy)
    base = re.search(r'Wicket\.Ajax\.baseUrl="([^"]*)"', page)
    tlacitko = _handler(page, "searchForm-searchButton")
    if not base or not tlacitko:
        raise Chyba("the search form has changed. The tool needs updating.")
    obsah, xml = _ajax(tlacitko, url, base.group(1), {"searchType": "1", "keywordBox:searchTokenIn": "radio0",
                                             "keywordBox:searchToken": lok, "dateYearFrom": "1000",
                                             "dateYearTo": "2100", "searchButton": "1"})
    celkem = re.search(r"nalezeno (\d+)", obsah)
    celkem = int(celkem.group(1)) if celkem else 0
    out = {}

    def sber(obsah):
        nove = 0
        for m in re.finditer(r'<tr name="dataLink"[^>]*matrikaId/(\d+)"[^>]*>(.*?)</tr>', obsah, re.S):
            if m.group(1) not in out:
                out[m.group(1)] = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)]
                nove += 1
        return nove

    sber(obsah)
    if len(out) < celkem:   # more than 50 results: switch to 100 per page and page on
        h = _handler(xml, "resultsOnPagePanel-resultsOnPage")
        if h:
            obsah, xml = _ajax(h, url, base.group(1), {"tableContainer:resultsOnPagePanel:resultsOnPage": "100"})
            sber(obsah)
        while len(out) < celkem:
            h = _handler(xml, "pagination-results-nextPageUrl")
            if not h:
                break
            obsah, xml = _ajax(h, url, base.group(1))
            if not sber(obsah):
                break
    return lok, celkem, out


def radek_matriky(mid, c):
    # columns: book | creator type | district | locality count | localities | N | O | Z | index N | index O | index Z | scans
    c = c + [""] * (12 - len(c))
    druh, rk = [], []
    for zk, v in zip(("N", "O", "Z", "Ni", "Oi", "Zi"), c[5:11]):
        if roky(v):
            rk.append(f"{zk} {roky(v)}")
            if zk[0] not in druh:
                druh.append(zk[0])
    if any(roky(v) for v in c[8:11]):
        druh.append("I")
    fara = re.sub(r"\s+\d+\w*$", "", c[0])
    if c[1] and not c[1].startswith("Římskokatol"):
        fara += f" ({c[1]})"
    return f"{mid} | {c[0]} | {'+'.join(druh) or '?'} | {', '.join(rk) or '?'} | {fara}, district {c[2]} | {c[11]} scans"


# ---------- scans ----------

def magick():
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 has no magick; on Windows convert.exe is another program
    if not m:
        raise Chyba("ImageMagick (magick) is missing. It is needed for preview, crop and reading the dimensions.")
    return m


def rozmer(path):
    try:
        m = magick()
    except Chyba:   # without ImageMagick the whole scan is still saved, we just skip printing its size
        return "?"
    r = subprocess.run([m, path + "[0]", "-format", "%wx%h", "info:"], capture_output=True, text=True)
    return r.stdout.strip() or "?"


def odkaz(druh, xid, n):
    return f"{BASE}/{druh}/{xid}/{n}"


def snimek(druh, xid, n, out, volby):
    if not str(n).isdigit() or int(n) < 1:
        raise Chyba(f"the scan number must be a whole number from 1 (got \"{n}\").")
    nahled = "nahled" in volby
    vyrez = next((v for v in volby if v != "nahled"), None)
    if vyrez:
        try:
            x0, y0, x1, y1 = (float(v) for v in vyrez.split(","))
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
        except (ValueError, AssertionError):
            raise Chyba(f"crop \"{vyrez}\" must be x0,y0,x1,y1 as fractions 0-1 (x0<x1, y0<y1), e.g. 0,0,0.5,0.5.")
    ref = odkaz(druh, xid, n)
    # the archive bans the tool (robots.txt): take the scan only from the cache, where the browser saved it (reference/portaly.md)
    ulozeny = cache.cache_path(cache.ebadatelna_key(druh, xid, n))
    if not os.path.exists(ulozeny):
        raise Chyba(f"scan {ref} is not saved yet. Open it in the browser and save it with the snippet from reference/portaly.md "
                    "(SOA Praha), then run this command again. The archive bans downloads by the tool.")
    print("from the cache, no download:", ulozeny)
    with open(ulozeny, "rb") as f:
        data = f.read()
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        raise Chyba(f"the saved scan {ulozeny} is damaged. Delete it and save it again from the browser.")
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    jpeg_ven = os.path.splitext(out)[1].lower() in (".jpg", ".jpeg")
    if not nahled and not vyrez and data[:3] == b"\xff\xd8\xff" and jpeg_ven:
        with open(out, "wb") as f:   # the original file unchanged (no re-encoding)
            f.write(data)
    else:
        with tempfile.TemporaryDirectory(prefix="ebad_") as tmp:
            src_f = os.path.join(tmp, "snimek.jpg" if data[:3] == b"\xff\xd8\xff" else "snimek.png")
            with open(src_f, "wb") as f:
                f.write(data)
            cmd = [magick(), src_f]
            if vyrez:
                wh = rozmer(src_f)
                if not re.fullmatch(r"\d+x\d+", wh):
                    raise Chyba("ImageMagick could not read the downloaded scan (damaged transfer?). Try again.")
                w, h = (int(v) for v in wh.split("x"))
                cw, ch = round((x1 - x0) * w), round((y1 - y0) * h)
                cmd += ["-crop", f"{cw}x{ch}+{round(x0 * w)}+{round(y0 * h)}", "+repage"]
            if nahled:
                cmd += ["-resize", "25%"]
            r = subprocess.run(cmd + ["-quality", "92", out], capture_output=True, text=True)
            if r.returncode:
                raise Chyba(f"ImageMagick failed: {r.stderr.strip()[:300]}")
    print(out, rozmer(out), "link:", ref)


# ---------- svazky.json ----------

def zapis_svazek(klic, zaznam):
    if ENGINE_ROOT or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                       not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from engine.core.ref_data import upsert_volume_engine
        upsert_volume_engine(ENGINE_ROOT or ROOT, klic, zaznam)
    else:
        import zapis
        zapis.zapis("svazky", klic, zaznam, sloucit=True)
    print(f"{klic} -> {zaznam['svazek']}")


def zkrat(s, n=300):
    return s if len(s) <= n else s[:n - 1].rsplit(", ", 1)[0] + " …"


def svazek(mid):
    i = info(mid)
    zapis_svazek(f"ebad_{mid}", {
        "archiv": "SOA Praha – Sbírka matrik", "portal": "eBadatelna",
        "svazek": ", ".join([i["kniha"]] + i["druhy"]), "popis": zkrat(", ".join(i["lokality"])),
        "snimku": i["snimku"], "url": i["url"]})


def a_svazek(aid):
    i = a_info(aid)
    p = i["pole"]
    archiv = "SOA Praha" if p.get("Místo uložení", "Státní oblastní archiv v Praze") == "Státní oblastní archiv v Praze" \
        else p["Místo uložení"]
    if p.get("Archivní fond"):
        archiv += " – " + p["Archivní fond"]
    datace = roky(p.get("Datace od do", "")) or p.get("Datace rok", "")
    nazev = i["nazev"] + (f", {datace}" if datace and datace not in i["nazev"] else "") + \
        (f", inv. č. {p['Inventární číslo']}" if p.get("Inventární číslo") else "") + \
        (f", sign. {p['Signatura']}" if p.get("Signatura") else "")
    popis = " ".join(x for x in (i["popis"], "Lokality: " + ", ".join(i["lokality"]) if i["lokality"] else "") if x)
    zapis_svazek(f"ebad_a_{aid}", {"archiv": archiv, "portal": "eBadatelna", "svazek": nazev,
                                   "popis": zkrat(popis), "snimku": i["snimku"], "url": i["url"]})


def main(a):
    global ENGINE_ROOT
    a = list(a)
    if '--engine-root' in a:
        pos = a.index('--engine-root')
        ENGINE_ROOT = os.path.abspath(a[pos + 1])
        del a[pos:pos + 2]
    if not a or a[0] not in PRIKAZY or len(a) < PRIKAZY[a[0]]:
        sys.exit(__doc__)
    cmd = a[0]
    if cmd in ("info", "svazek", "snimek", "link", "a-info", "a-svazek", "a-snimek", "a-link") and not a[1].isdigit():
        raise Chyba(f"the id must be a number (got \"{a[1]}\").")
    if cmd == "hledat":
        vysledky = hledat(a[1])
        if not vysledky:
            raise Chyba(f"nothing found for \"{a[1]}\". Try a shorter form of the name or the name without a qualifier.")
        for t in vysledky:
            print(t)
    elif cmd == "matriky":
        lok, celkem, out = matriky(a[1])
        print(f"# {lok}: {celkem} books")
        for mid, c in out.items():
            print(radek_matriky(mid, c))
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
    elif cmd in ("snimek", "a-snimek"):
        snimek("d" if cmd == "snimek" else "a", a[1], a[2], a[3], a[4:])
    elif cmd in ("link", "a-link"):
        if not a[2].isdigit() or int(a[2]) < 1:
            raise Chyba(f"the scan number must be a whole number from 1 (got \"{a[2]}\").")
        print(odkaz("d" if cmd == "link" else "a", a[1], a[2]))
    elif cmd == "svazek":
        svazek(a[1])
    elif cmd == "a-info":
        i = a_info(a[1])
        print(i["nazev"])
        for k, v in i["pole"].items():
            print(f"{k}: {v}")
        if i["popis"]:
            print("description:", i["popis"])
        print("localities:", ", ".join(i["lokality"]))
        print("link:", i["url"])
    elif cmd == "a-svazek":
        a_svazek(a[1])


PRIKAZY = {"hledat": 2, "matriky": 2, "info": 2, "snimek": 4, "link": 3, "svazek": 2,
           "a-info": 2, "a-snimek": 4, "a-link": 3, "a-svazek": 2}
ENGINE_ROOT = None

if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Chyba as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        sys.exit("interrupted")
