#!/usr/bin/env python3
"""Shared cache of archive images. Each image (scan, tile) is downloaded from the archive only once.

The brake in tools/slusne.py fills it: every image downloaded through the brake (tools, custom scripts, helpers) is
saved by its address and next time comes from disk without a request to the archive. Before saving, the code strips
only the parts of the address that do not change the content (;jsessionid=, PHPSESSID, cache busters such as
_=1793... or &1793..., utm_...). Unknown parameters stay, since downloading again is better than returning the wrong
scan. Only a successful response that is really a whole image is saved: the length matches the server's and the file
has an end marker (an interrupted download is not saved, and a truncated saved scan is deleted and downloaded
again). Porta fontium and eBadatelna make crops and previews from the saved whole scan without the network.

The cache is shared by all projects on the computer: ~/.cache/rodokmen_snimky/ (on Windows
%LOCALAPPDATA%\\rodokmen_snimky). The RODOKMEN_SNIMKY variable sets a different folder. At most 5 GB
(RODOKMEN_SNIMKY_GB); the least recently used files are deleted automatically. You can delete the whole folder at
any time, and the tools will download the images again.

Usage (from the project root):
  cache.py stav                       -> how much space it takes and how many archive downloads it saved (details: slusne.py status)
  cache.py uloz <file.json> [output.jpg] [--nahled preview.jpg]
                                      -> saves a scan from the eBadatelna, FamilySearch or ZA Opava viewer (the result
                                         of the snippet in reference/portaly.md), then deletes the .json file
  cache.py najdi <scan address> [--nahled preview.jpg]
                                      -> path to the saved scan from eBadatelna (/d/... or /a/...), FamilySearch
                                         (a $dist address or /ark:/61903/3:1:...) or ZA Opava (a
                                         showZoomifySeparate...myImageUuid=... address), otherwise exit code 1; also
                                         prints the size (a found scan counts as a saved opening in the viewer)
  cache.py z-chromu "<showZoomifySeparate... address>" <Z.imagePath> <width>x<height> [output.jpg] [--plne]
                                      -> ZA Opava, AHMP: assembles the scan from tiles that the image viewer loaded into
                                         the Chrome (Edge, Brave) cache and saves it; the archive gets no request.
                                         Without --plne at half resolution (enough for reading), with --plne at full
  --nahled preview.jpg                -> also makes a preview 1600 px wide (for reading the page, without the network)

Only what would otherwise really go to the archive again is counted: for tools behind the brake, every image
returned from disk; for eBadatelna, each hit through "najdi" (not crops and previews from ebadatelna.py, which would
come from disk even without the cache).
"""
import base64, glob, hashlib, json, os, re, shutil, subprocess, sys
from urllib.parse import parse_qsl, urlencode, urlsplit

KOREN = os.environ.get("RODOKMEN_SNIMKY") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache"), "rodokmen_snimky")
LIMIT = float(os.environ.get("RODOKMEN_SNIMKY_GB") or 5) * 1024 ** 3
PRIPONY = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"GIF8", ".gif"), (b"II*\x00", ".tif"),
           (b"MM\x00*", ".tif"), (b"\x00\x00\x00\x0cjP  ", ".jp2"), (b"\xffO\xffQ", ".j2k"))


def cesta(klic):
    """File in the cache; the key is a relative path with "/"."""
    return os.path.join(KOREN, *klic.split("/"))


def pripona(data):
    """Extension from the first bytes; None = not an image (an error page, "blocked" ...)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return next((p for z, p in PRIPONY if data.startswith(z)), None)


def _cely(hlava, konec, velikost):
    """Does the image have an end? An interrupted download has the header too, it only lacks the bottom of the scan."""
    p = pripona(hlava)
    if p in (".jpg", ".jp2", ".j2k"):   # end marker FF D9 (padding often follows); it cannot appear inside the data
        return b"\xff\xd9" in konec
    if p == ".png":
        return b"IEND" in konec[-64:]
    if p == ".gif":
        return konec.rstrip(b"\x00")[-1:] == b";"
    if p == ".webp":
        return int.from_bytes(hlava[4:8], "little") + 8 <= velikost
    return p is not None   # TIFF has no end marker, only the server's length checks it


def cely(data, delka=None):
    """A complete image: the length matches the server's (Content-Length), if given, and it has an end marker."""
    if delka is not None and len(data) != delka:
        return False
    return _cely(data[:16], data[-1024:], len(data))


def cely_soubor(path):
    """The same for a saved file (reads only the start and the end)."""
    try:
        n = os.path.getsize(path)
        with open(path, "rb") as f:
            hlava = f.read(16)
            f.seek(max(0, n - 1024))
            return _cely(hlava, f.read(), n)
    except OSError:
        return False


# --- images by address (saved by the brake in slusne.py) ---------------------------------------------------------
def klic_url(url):
    """Key from the address without the parts that do not change the content. Unknown parameters stay."""
    u = urlsplit(url)
    path = re.sub(r";jsessionid=[^/?#;]*", "", u.path, flags=re.I)
    q = []
    for k, v in parse_qsl(u.query, keep_blank_values=True):
        kl = k.lower()
        if kl in ("jsessionid", "phpsessid") or kl.startswith("utm_"):
            continue
        if (kl == "_" and v.isdigit()) or (not v and re.fullmatch(r"\d{10,}", k)):   # cache buster
            continue
        q.append((k, v))
    host = (u.hostname or "").lower()
    port = f":{u.port}" if u.port and u.port not in (80, 443) else ""   # http and https = the same image
    norm = f"{host}{port}{path}?{urlencode(sorted(q))}"
    h = hashlib.sha1(norm.encode()).hexdigest()
    return f"web/{host}/{h[:2]}/{h}"


def najdi_url(url):
    """The saved image for an address, or None."""
    k = cesta(klic_url(url))
    for _, p in PRIPONY + ((None, ".webp"),):
        if os.path.exists(k + p):
            if not cely_soubor(k + p):   # truncated (saved by an older version), delete it and download again
                try:
                    os.remove(k + p)
                except OSError:
                    pass
                return None
            _pouzito(k + p)
            return k + p
    return None


_ulozeno = [0]


def uloz_url(url, data, delka=None):
    """Saves an image downloaded from an address (only a real, complete image). Returns the path or None."""
    p = pripona(data)
    return uloz(klic_url(url) + p, data) if p and cely(data, delka) else None


# --- shared -----------------------------------------------------------------------------------------------------
def _pouzito(p):
    try:
        os.utime(p)   # last used; the cleanup deletes the least recently used
    except OSError:
        pass


def uklid():
    """Over the limit, deletes the least recently used files (down to 90% of the limit)."""
    soubory = []
    for d, _, fs in os.walk(KOREN):
        for f in fs:
            if ".tmp" not in f:
                p = os.path.join(d, f)
                try:
                    st = os.stat(p)
                    soubory.append((st.st_mtime, st.st_size, p))
                except OSError:
                    pass
    celkem = sum(s for _, s, _ in soubory)
    if celkem <= LIMIT:
        return
    for _, s, p in sorted(soubory):
        try:
            os.remove(p)
            celkem -= s
        except OSError:
            continue
        if celkem <= LIMIT * 0.9:
            break


def uloz(klic, data):
    """Writes bytes to the cache atomically (parallel downloads of the same image do not collide)."""
    p = cesta(klic)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = f"{p}.{os.getpid()}.{id(data)}.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    except OSError:   # full disk, read-only sandbox; the cache only saves work, it must not stop it
        return None
    _ulozeno[0] += 1
    if _ulozeno[0] % 200 == 1:   # clean up only now and then (it walks the whole folder)
        uklid()
    return p


def _magick():
    return (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
            or (os.name != "nt" and shutil.which("convert")))


def odvod(src, out, crop=None, zmenseni=1):
    """Crop (fractions 0-1) and downscale (1, 2, 4 ...) from a saved scan without the network. True = it worked."""
    M = _magick()
    if not M:
        return False
    args = [M, src + "[0]"]
    if crop:
        r = subprocess.run([M, src + "[0]", "-format", "%w %h", "info:"], capture_output=True, text=True)
        try:
            W, H = map(int, r.stdout.split())
        except ValueError:
            return False
        x0, y0, x1, y1 = crop
        args += ["-crop", f"{round((x1 - x0) * W)}x{round((y1 - y0) * H)}+{round(x0 * W)}+{round(y0 * H)}", "+repage"]
    if zmenseni > 1:
        args += ["-resize", f"{100 / zmenseni:g}%"]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    return subprocess.run(args + ["-quality", "90", out], capture_output=True).returncode == 0


# --- scans from the viewer (eBadatelna, FamilySearch, ZA Opava) -----------------------------------------------------------------------------
EBAD = re.compile(r"ebadatelna\.soapraha\.cz/(d|a)/(\d+)/(\d+)")


EBAD_WEB = "ebadatelna.soapraha.cz"


def _slusne():
    """The brake tools/slusne.py from the same folder (python -I does not add the script folder to the path)."""
    d = os.path.dirname(os.path.abspath(__file__))
    if d not in sys.path:
        sys.path.insert(0, d)
    import slusne
    return slusne


def _zapocti(host, velikost, z_disku=True):
    """Statistics for slusne.py status (downloaded from the archive / taken from disk). Without the brake nothing is counted."""
    try:
        slusne = _slusne()
        slusne.count_image(host, velikost, z_disku)
    except Exception:   # noqa: BLE001 - statistics must not stop the work
        pass


def klic_ebadatelna(druh, xid, n):
    return f"ebadatelna/{druh}/{xid}/sn{int(n):04d}.jpg"


# FamilySearch: the ARK "3:1:XXXX-XXXX-XXX" identifies the scan, the same in the $dist address and the permalink /ark:/61903/3:1:...
FS = re.compile(r"familysearch\.org/.*?\b3:1:([0-9A-Z]{4}-[0-9A-Z-]{4,})")
FS_WEB = "www.familysearch.org"

# ZA Opava: myImageUuid in the image viewer address (showZoomifySeparate) identifies the scan without opening it
ZAO = re.compile(r"archives\.cz/da/showZoomifySeparate\?.*?\bmyImageUuid=([0-9A-Fa-f-]{32,36})")
ZAO_WEB = "images.archives.cz"
# AHMP (the new Archive Catalogue digi.ahmp.cz since 30 Nov 2026): the same software as ZA Opava
AHMP = re.compile(r"digi\.ahmp\.cz/pragapublica/showZoomifySeparate\?.*?\bmyImageUuid=([0-9A-Fa-f-]{32,36})")
AHMP_WEB = "digi-images.ahmp.cz"


def z_prohlizece(adresa):
    """(cache key, site) for a scan address from the viewer (eBadatelna, FamilySearch, ZA Opava, AHMP), otherwise None."""
    m = EBAD.search(adresa or "")
    if m:
        return klic_ebadatelna(*m.groups()), EBAD_WEB
    m = FS.search(adresa or "")
    if m:
        return f"familysearch/3_1_{m.group(1)}.jpg", FS_WEB   # no colons, Windows does not allow them in file names
    m = ZAO.search(adresa or "")
    if m:
        return f"zaopava/{m.group(1).replace('-', '').lower()}.jpg", ZAO_WEB
    m = AHMP.search(adresa or "")
    if m:
        return f"ahmp/{m.group(1).replace('-', '').lower()}.jpg", AHMP_WEB
    return None


def _sirka(p):
    """Width and height of a saved scan (ImageMagick), otherwise None."""
    M = _magick()
    r = subprocess.run([M, p + "[0]", "-format", "%w %h", "info:"], capture_output=True, text=True) if M else None
    return tuple(map(int, r.stdout.split())) if r and re.fullmatch(r"\d+ \d+", r.stdout.strip()) else None


# --- ZA Opava and AHMP: tiles from the browser cache -----------------------------------------------------------------
# The archives send tiles with "Cache-Control: ... public" (ZA Opava 10 hours, AHMP 1 hour), and Chrome keeps them on disk.
# We read only files on disk, with no request to the archive. Chrome has two cache formats: "simple" (files <hash>_0;
# macOS, Linux) and "blockfile" (index, data_0-3, f_XXXXXX; Windows).
TILE = re.compile(r"(/ximage/\S+?\.jpg)/TileGroup\d+/(\d+)-(\d+)-(\d+)\.jpg$", re.I)


def _slozky_prohlizece():
    """Cache_Data folders of all Chrome, Edge, Brave and Chromium profiles."""
    home = os.path.expanduser("~")
    lad = os.environ.get("LOCALAPPDATA") or ""
    zaklady = [os.path.join(home, "Library", "Caches", *p) for p in
               (("Google", "Chrome"), ("Microsoft Edge",), ("BraveSoftware", "Brave-Browser"), ("Chromium",))]
    zaklady += [os.path.join(home, ".cache", p) for p in
                ("google-chrome", "microsoft-edge", "BraveSoftware/Brave-Browser", "chromium")]
    zaklady += [os.path.join(lad, *p, "User Data") for p in
                (("Google", "Chrome"), ("Microsoft", "Edge"), ("BraveSoftware", "Brave-Browser"), ("Chromium",))] if lad else []
    return [d for z in zaklady for d in glob.glob(os.path.join(z, "*", "Cache", "Cache_Data"))]


def _simple(slozka, hledej):
    eof = (0xf4fa6f45970d41d8).to_bytes(8, "little")
    for f in glob.glob(os.path.join(slozka, "*_0")):
        try:
            b = open(f, "rb").read()
        except OSError:
            continue
        if len(b) < 24 or b[:8] != (0xfcfb6d1ba7725c30).to_bytes(8, "little"):
            continue
        n = int.from_bytes(b[12:16], "little")
        klic = b[24:24 + n].decode("utf-8", "replace")
        if hledej in klic:
            konec = b.find(eof, 24 + n)
            yield klic, b[24 + n:konec if konec > 0 else None]


def _blockfile(slozka, hledej):
    """The blockfile format (net/disk_cache/blockfile/disk_format.h): 256 B entries in data_1, the key in the entry,
    the response body (stream 1) in data_N or in a separate f_XXXXXX."""
    soubory = {}

    def blok(adresa, velikost):
        if not adresa >> 31:
            return None
        typ = (adresa >> 28) & 7
        if typ == 0:   # separate file f_XXXXXX
            try:
                return open(os.path.join(slozka, f"f_{adresa & 0x0FFFFFFF:06x}"), "rb").read(velikost)
            except OSError:
                return None
        bs = {1: 36, 2: 256, 3: 1024, 4: 4096}.get(typ)
        if not bs:
            return None
        n = (adresa >> 16) & 0xFF
        if n not in soubory:
            try:
                soubory[n] = open(os.path.join(slozka, f"data_{n}"), "rb").read()
            except OSError:
                return None
        start = 8192 + (adresa & 0xFFFF) * bs
        return soubory[n][start:start + velikost]

    try:
        d1 = open(os.path.join(slozka, "data_1"), "rb").read()
    except OSError:
        return
    for o in range(8192, len(d1) - 256, 256):
        n = int.from_bytes(d1[o + 32:o + 36], "little")
        if not 0 < n <= 928:   # key stored in the entry itself (up to 4 blocks)
            continue
        klic = d1[o + 96:o + 96 + n].decode("utf-8", "replace")
        if hledej not in klic:
            continue
        velikost = int.from_bytes(d1[o + 44:o + 48], "little")
        adresa = int.from_bytes(d1[o + 60:o + 64], "little")
        data = blok(adresa, velikost) if 0 < velikost < 2 ** 24 else None
        if data:
            yield klic, data


def dlazdice_z_prohlizece(cesta_obrazku):
    """{(level, x, y): bytes} for the scan by Z.imagePath from all browser caches; returns (tiles, formats)."""
    hledej = urlsplit(cesta_obrazku).path if "://" in cesta_obrazku else cesta_obrazku
    t, formaty = {}, set()
    for slozka in _slozky_prohlizece():
        if os.path.exists(os.path.join(slozka, "data_1")):
            formaty.add("blockfile")
            zdroj = _blockfile(slozka, hledej)
        else:
            formaty.add("simple")
            zdroj = _simple(slozka, hledej)
        for klic, data in zdroj:
            m = TILE.search(klic)
            if m and data[:2] == b"\xff\xd8" and cely(data):
                t[tuple(map(int, m.group(2, 3, 4)))] = data
    return t, formaty


def urovne(W, H, T=256):
    """Sizes of the Zoomify levels from the smallest (0) to full resolution."""
    d = []
    while True:
        d.insert(0, (W, H))
        if W <= T and H <= T:
            return d
        W, H = (W + 1) // 2, (H + 1) // 2


def sloz_z_prohlizece(cesta_obrazku, W, H, out, plne=False):
    """Assembles the scan from tiles in the browser cache. Returns (w, h, missing [(x, y)], formats)."""
    t, formaty = dlazdice_z_prohlizece(cesta_obrazku)
    d = urovne(W, H)
    L = len(d) - 1 if plne else len(d) - 2
    w, h = d[L]
    nx, ny = -(-w // 256), -(-h // 256)
    chybi = [(x, y) for y in range(ny) for x in range(nx) if (L, x, y) not in t]
    if chybi:
        return w, h, chybi, formaty
    M = _magick()
    if not M:
        sys.exit("ImageMagick (magick) is missing, and the scan cannot be assembled without it")
    import tempfile
    tmp = tempfile.mkdtemp(prefix="rodokmen_dlazdice_")
    try:
        args = [M, "-size", f"{w}x{h}", "xc:white"]
        for (l, x, y), data in t.items():
            if l == L:
                f = os.path.join(tmp, f"{x}-{y}.jpg")
                open(f, "wb").write(data)
                args += [f, "-geometry", f"+{x * 256}+{y * 256}", "-composite"]
        if subprocess.run(args + ["-quality", "92", out], capture_output=True).returncode:
            sys.exit("ImageMagick failed to assemble the scan")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return w, h, [], formaty


def _ze_souboru(path):
    d = json.loads(open(path, encoding="utf-8").read())
    if isinstance(d, str):   # Playwright saves the result as a JSON string
        d = json.loads(d)
    return d


NAHLED_PX = 1600


def _nahled(src, out, sirka=None):
    """A preview NAHLED_PX wide (a smaller scan is just copied)."""
    if not out:
        return
    if not sirka:
        M = _magick()
        r = subprocess.run([M, src + "[0]", "-format", "%w", "info:"], capture_output=True, text=True) if M else None
        sirka = int(r.stdout) if r and r.stdout.strip().isdigit() else NAHLED_PX
    if odvod(src, out, zmenseni=max(1, int(sirka) / NAHLED_PX)):
        print("preview:", out)
    else:
        print("the preview failed (is ImageMagick missing?). The scan is saved; make the preview with ebadatelna.py snimek ... nahled")


def main(a):
    for s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too, without -X utf8
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    nahled = None
    if "--nahled" in a:
        i = a.index("--nahled")
        if i + 1 >= len(a):
            sys.exit("--nahled needs a file, for example --nahled pracovni/nahled.jpg")
        nahled = a[i + 1]
        a = a[:i] + a[i + 2:]
    if a[0] == "stav":
        n = s = 0
        for d, _, fs in os.walk(KOREN):
            for f in fs:
                n += 1
                s += os.path.getsize(os.path.join(d, f))
        print(f"{KOREN}: {n} files, {s / 1024 ** 2:.0f} MB of {LIMIT / 1024 ** 3:g} GB "
              "(over the limit, the least recently used are deleted automatically)")
        try:
            slusne = _slusne()
            slusne._cache_status(slusne._state_dir())
        except Exception:   # noqa: BLE001
            pass
    elif a[0] == "uloz" and len(a) > 1:
        d = _ze_souboru(a[1])
        zdroj = z_prohlizece(d.get("adresa", ""))
        if d.get("chybi"):
            sys.exit(f"missing tiles: {d['chybi']}. The viewer did not load them; run the tile snippet again "
                     "(it adds only the missing ones) and then the assembly")
        if not zdroj or not str(d.get("data", "")).startswith("data:image/"):
            sys.exit("the file is not a snippet result for eBadatelna, FamilySearch or ZA Opava (the scan address "
                     "or the image is missing)")
        klic, web = zdroj
        znovu = os.path.exists(cesta(klic))   # the scan was already saved, so the viewer loaded it from the archive for nothing
        data = base64.b64decode(d["data"].split(",", 1)[1])
        if not cely(data):
            sys.exit("the scan from the viewer is not complete (the end of the image is missing). Wait for it to load and save it again")
        stary = _sirka(cesta(klic)) if znovu and web in (ZAO_WEB, AHMP_WEB) else None
        if stary and d.get("w") and stary[0] > int(d["w"]):   # ZA Opava: a smaller resolution does not overwrite a larger one
            print(f"the cache already has a larger scan ({stary[0]} × {stary[1]}), keeping it:", cesta(klic))
            os.remove(a[1])
            _nahled(cesta(klic), nahled, stary[0])
            return
        p = uloz(klic, data)
        _zapocti(web, len(data), z_disku=False)
        if not p:
            sys.exit(f"cannot write to {KOREN}")
        os.remove(a[1])
        print("saved:", p, f"({d.get('w')} × {d.get('h')})")
        if znovu:
            print('note: this scan was already in the cache. Next time ask "cache.py najdi <address>" first')
        if len(a) > 2:
            os.makedirs(os.path.dirname(os.path.abspath(a[2])), exist_ok=True)
            shutil.copyfile(p, a[2])
            print(a[2])
        _nahled(p, nahled, d.get("w"))
    elif a[0] == "z-chromu" and len(a) > 3:
        plne = "--plne" in a
        a = [x for x in a if x != "--plne"]
        zdroj = z_prohlizece(a[1])
        rozmer = re.fullmatch(r"(\d+)[x×](\d+)", a[3])
        if not zdroj or zdroj[1] not in (ZAO_WEB, AHMP_WEB) or not rozmer:
            sys.exit('usage: cache.py z-chromu "<showZoomifySeparate...myImageUuid=... address>" <Z.imagePath> '
                     "<Z.imageW>x<Z.imageH> [output.jpg] [--plne] [--nahled preview.jpg]")
        if not _slozky_prohlizece():
            sys.exit("no Chrome, Edge or Brave cache was found. Read the scan from screenshots (portaly.md)")
        W, H = map(int, rozmer.groups())
        klic = zdroj[0]
        stary = _sirka(cesta(klic)) if os.path.exists(cesta(klic)) else None
        cil = cesta(klic) + f".{os.getpid()}.tmp.jpg"
        os.makedirs(os.path.dirname(cil), exist_ok=True)
        w, h, chybi, formaty = sloz_z_prohlizece(a[2], W, H, cil, plne)
        if chybi:
            z = 1 if plne else 0.5
            radky = sorted({y for _, y in chybi})
            sys.exit(f"the browser cache is missing {len(chybi)} tiles (rows {radky[0]}-{radky[-1]} of "
                     f"{-(-h // 256)}; format {', '.join(sorted(formaty))}). The image viewer did not load them: go "
                     f"through the page view by view (Z.Viewport.zoomAndPanToView(x, y, {z}), pause 2.5 s) and run again. "
                     "If they still do not appear, the browser cache cannot be read. Read from screenshots.")
        if stary and stary[0] > w:
            os.remove(cil)
            print(f"the cache already has a larger scan ({stary[0]} × {stary[1]}), keeping it:", cesta(klic))
            p = cesta(klic)
        else:
            os.replace(cil, cesta(klic))
            p = cesta(klic)
            print("saved:", p, f"({w} × {h})")
        _pouzito(p)
        if len(a) > 4:
            os.makedirs(os.path.dirname(os.path.abspath(a[4])), exist_ok=True)
            shutil.copyfile(p, a[4])
            print(a[4])
        _nahled(p, nahled, w)
    elif a[0] == "najdi" and len(a) > 1:
        zdroj = z_prohlizece(a[1])
        p = cesta(zdroj[0]) if zdroj else None
        if not p or not os.path.exists(p):
            sys.exit(1)
        if not cely_soubor(p):   # truncated, delete it; the scan will be saved again from the viewer
            os.remove(p)
            sys.exit(1)
        _pouzito(p)
        _zapocti(zdroj[1], os.path.getsize(p))   # the scan does not need to be opened in the viewer again
        r = _sirka(p)
        print(p, f"({r[0]} × {r[1]})" if r else "")
        _nahled(p, nahled)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
