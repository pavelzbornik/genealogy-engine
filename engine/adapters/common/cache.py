#!/usr/bin/env python3
"""Shared cache of archive images. Each image (scan, tile) is downloaded from the archive only once.

The brake in tools/brake.py fills it: every image downloaded through the brake (tools, custom scripts, helpers) is
saved by its address and next time comes from disk without a request to the archive. Before saving, the code strips
only the parts of the address that do not change the content (;jsessionid=, PHPSESSID, cache busters such as
_=1793... or &1793..., utm_...). Unknown parameters stay, since downloading again is better than returning the wrong
scan. Only a successful response that is really a whole image is saved: the length matches the server's and the file
has an end marker (an interrupted download is not saved, and a truncated saved scan is deleted and downloaded
again). Porta fontium and eBadatelna make crops and previews from the saved whole scan without the network.

The cache is shared by all projects on the computer: ~/.cache/genealogy_images/ (on Windows
%LOCALAPPDATA%\\genealogy_images), or the older ~/.cache/rodokmen_snimky/ while only that one exists. The
GENEALOGY_IMAGE_CACHE variable (or the older RODOKMEN_SNIMKY) sets a different folder. At most 5 GB
(GENEALOGY_IMAGE_CACHE_GB, or RODOKMEN_SNIMKY_GB); the least recently used files are deleted automatically. You can delete the whole folder at
any time, and the tools will download the images again.

Usage (from the project root):
  cache.py status                     -> how much space it takes and how many archive downloads it saved (details: brake.py status)
  cache.py save <file.json> [output.jpg] [--preview preview.jpg]
                                      -> saves a scan from the eBadatelna, FamilySearch or ZA Opava viewer (the result
                                         of the snippet in reference/portaly.md), then deletes the .json file
  cache.py find <scan address> [--preview preview.jpg]
                                      -> path to the saved scan from eBadatelna (/d/... or /a/...), FamilySearch
                                         (a $dist address or /ark:/61903/3:1:...) or ZA Opava (a
                                         showZoomifySeparate...myImageUuid=... address), otherwise exit code 1; also
                                         prints the size (a found scan counts as a saved opening in the viewer)
  cache.py from-chrome "<showZoomifySeparate... address>" <Z.imagePath> <width>x<height> [output.jpg] [--full]
                                      -> ZA Opava, AHMP: assembles the scan from tiles that the image viewer loaded into
                                         the Chrome (Edge, Brave) cache and saves it; the archive gets no request.
                                         Without --full at half resolution (enough for reading), with --full at full
  --preview preview.jpg               -> also makes a preview 1600 px wide (for reading the page, without the network)
The Czech aliases stav, uloz, najdi, z-chromu, --nahled and --plne still work until every known workspace uses the English names.

Only what would otherwise really go to the archive again is counted: for tools behind the brake, every image
returned from disk; for eBadatelna, each hit through "find" (not crops and previews from ebadatelna.py, which would
come from disk even without the cache).
"""
import base64, functools, glob, hashlib, json, os, re, shutil, subprocess, sys
from urllib.parse import parse_qsl, urlencode, urlsplit


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function until every known workspace has moved on, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"cache.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap



def _env(*names):
    """The first of these environment variables that is set: the English name first, then the old one."""
    return next((os.environ[n] for n in names if os.environ.get(n)), None)


def _choose_dir(new, legacy):
    """The English folder if it exists, else the old one if only it exists, else the English one (to be created)."""
    return legacy if not os.path.isdir(new) and os.path.isdir(legacy) else new


_CACHE_BASE = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
DEFAULT_ROOT_DIR = os.path.join(_CACHE_BASE, "genealogy_images")
LEGACY_ROOT_DIR = os.path.join(_CACHE_BASE, "rodokmen_snimky")
ROOT_DIR = _env("GENEALOGY_IMAGE_CACHE", "RODOKMEN_SNIMKY") or _choose_dir(DEFAULT_ROOT_DIR, LEGACY_ROOT_DIR)
LIMIT = float(_env("GENEALOGY_IMAGE_CACHE_GB", "RODOKMEN_SNIMKY_GB") or 5) * 1024 ** 3
EXTENSIONS = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"GIF8", ".gif"), (b"II*\x00", ".tif"),
           (b"MM\x00*", ".tif"), (b"\x00\x00\x00\x0cjP  ", ".jp2"), (b"\xffO\xffQ", ".j2k"))


@_old_kwargs(klic="key")
def cache_path(key):
    """File in the cache; the key is a relative path with "/"."""
    return os.path.join(ROOT_DIR, *key.split("/"))


def extension_of(data):
    """Extension from the first bytes; None = not an image (an error page, "blocked" ...)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return next((p for z, p in EXTENSIONS if data.startswith(z)), None)


def _is_complete(head, tail, size):
    """Does the image have an end? An interrupted download has the header too, it only lacks the bottom of the scan."""
    p = extension_of(head)
    if p in (".jpg", ".jp2", ".j2k"):   # end marker FF D9 (padding often follows); it cannot appear inside the data
        return b"\xff\xd9" in tail
    if p == ".png":
        return b"IEND" in tail[-64:]
    if p == ".gif":
        return tail.rstrip(b"\x00")[-1:] == b";"
    if p == ".webp":
        return int.from_bytes(head[4:8], "little") + 8 <= size
    return p is not None   # TIFF has no end marker, only the server's length checks it


@_old_kwargs(delka="declared_len")
def is_complete(data, declared_len=None):
    """A complete image: the length matches the server's (Content-Length), if given, and it has an end marker."""
    if declared_len is not None and len(data) != declared_len:
        return False
    return _is_complete(data[:16], data[-1024:], len(data))


def is_complete_file(path):
    """The same for a saved file (reads only the start and the end)."""
    try:
        n = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(16)
            f.seek(max(0, n - 1024))
            return _is_complete(head, f.read(), n)
    except OSError:
        return False


# --- images by address (saved by the brake in brake.py) ---------------------------------------------------------
def url_key(url):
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


def find_url(url):
    """The saved image for an address, or None."""
    k = cache_path(url_key(url))
    for _, p in EXTENSIONS + ((None, ".webp"),):
        if os.path.exists(k + p):
            if not is_complete_file(k + p):   # truncated (saved by an older version), delete it and download again
                try:
                    os.remove(k + p)
                except OSError:
                    pass
                return None
            _touch(k + p)
            return k + p
    return None


_saved_count = [0]


@_old_kwargs(delka="declared_len")
def save_url(url, data, declared_len=None):
    """Saves an image downloaded from an address (only a real, complete image). Returns the path or None."""
    p = extension_of(data)
    return save(url_key(url) + p, data) if p and is_complete(data, declared_len) else None


# --- shared -----------------------------------------------------------------------------------------------------
def _touch(p):
    try:
        os.utime(p)   # last used; the cleanup deletes the least recently used
    except OSError:
        pass


def cleanup():
    """Over the limit, deletes the least recently used files (down to 90% of the limit)."""
    files = []
    for d, _, fs in os.walk(ROOT_DIR):
        for f in fs:
            if ".tmp" not in f:
                p = os.path.join(d, f)
                try:
                    st = os.stat(p)
                    files.append((st.st_mtime, st.st_size, p))
                except OSError:
                    pass
    total = sum(s for _, s, _ in files)
    if total <= LIMIT:
        return
    for _, s, p in sorted(files):
        try:
            os.remove(p)
            total -= s
        except OSError:
            continue
        if total <= LIMIT * 0.9:
            break


@_old_kwargs(klic="key")
def save(key, data):
    """Writes bytes to the cache atomically (parallel downloads of the same image do not collide)."""
    p = cache_path(key)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = f"{p}.{os.getpid()}.{id(data)}.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    except OSError:   # full disk, read-only sandbox; the cache only saves work, it must not stop it
        return None
    _saved_count[0] += 1
    if _saved_count[0] % 200 == 1:   # clean up only now and then (it walks the whole folder)
        cleanup()
    return p


def _magick():
    return (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
            or (os.name != "nt" and shutil.which("convert")))


@_old_kwargs(zmenseni="scale_down")
def derive(src, out, crop=None, scale_down=1):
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
    if scale_down > 1:
        args += ["-resize", f"{100 / scale_down:g}%"]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    return subprocess.run(args + ["-quality", "90", out], capture_output=True).returncode == 0


# --- scans from the viewer (eBadatelna, FamilySearch, ZA Opava) -----------------------------------------------------------------------------
EBAD = re.compile(r"ebadatelna\.soapraha\.cz/(d|a)/(\d+)/(\d+)")


EBAD_WEB = "ebadatelna.soapraha.cz"


def _brake():
    """The brake tools/brake.py from the same folder (python -I does not add the script folder to the path)."""
    d = os.path.dirname(os.path.abspath(__file__))
    if d not in sys.path:
        sys.path.insert(0, d)
    import slusne as brake   # the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
    return brake


def _count(host, size, from_disk=True):
    """Statistics for brake.py status (downloaded from the archive / taken from disk). Without the brake nothing is counted."""
    try:
        brake = _brake()
        brake.count_image(host, size, from_disk)
    except Exception:   # noqa: BLE001 - statistics must not stop the work
        pass


@_old_kwargs(druh="kind")
def ebadatelna_key(kind, xid, n):
    return f"ebadatelna/{kind}/{xid}/sn{int(n):04d}.jpg"


# FamilySearch: the ARK "3:1:XXXX-XXXX-XXX" identifies the scan, the same in the $dist address and the permalink /ark:/61903/3:1:...
FS = re.compile(r"familysearch\.org/.*?\b3:1:([0-9A-Z]{4}-[0-9A-Z-]{4,})")
FS_WEB = "www.familysearch.org"

# ZA Opava: myImageUuid in the image viewer address (showZoomifySeparate) identifies the scan without opening it
ZAO = re.compile(r"archives\.cz/da/showZoomifySeparate\?.*?\bmyImageUuid=([0-9A-Fa-f-]{32,36})")
ZAO_WEB = "images.archives.cz"
# AHMP (the new Archive Catalogue digi.ahmp.cz since 30 Nov 2026): the same software as ZA Opava
AHMP = re.compile(r"digi\.ahmp\.cz/pragapublica/showZoomifySeparate\?.*?\bmyImageUuid=([0-9A-Fa-f-]{32,36})")
AHMP_WEB = "digi-images.ahmp.cz"


@_old_kwargs(adresa="address")
def from_viewer(address):
    """(cache key, site) for a scan address from the viewer (eBadatelna, FamilySearch, ZA Opava, AHMP), otherwise None."""
    m = EBAD.search(address or "")
    if m:
        return ebadatelna_key(*m.groups()), EBAD_WEB
    m = FS.search(address or "")
    if m:
        return f"familysearch/3_1_{m.group(1)}.jpg", FS_WEB   # no colons, Windows does not allow them in file names
    m = ZAO.search(address or "")
    if m:
        return f"zaopava/{m.group(1).replace('-', '').lower()}.jpg", ZAO_WEB
    m = AHMP.search(address or "")
    if m:
        return f"ahmp/{m.group(1).replace('-', '').lower()}.jpg", AHMP_WEB
    return None


def _dimensions(p):
    """Width and height of a saved scan (ImageMagick), otherwise None."""
    M = _magick()
    r = subprocess.run([M, p + "[0]", "-format", "%w %h", "info:"], capture_output=True, text=True) if M else None
    return tuple(map(int, r.stdout.split())) if r and re.fullmatch(r"\d+ \d+", r.stdout.strip()) else None


# --- ZA Opava and AHMP: tiles from the browser cache -----------------------------------------------------------------
# The archives send tiles with "Cache-Control: ... public" (ZA Opava 10 hours, AHMP 1 hour), and Chrome keeps them on disk.
# We read only files on disk, with no request to the archive. Chrome has two cache formats: "simple" (files <hash>_0;
# macOS, Linux) and "blockfile" (index, data_0-3, f_XXXXXX; Windows).
TILE = re.compile(r"(/ximage/\S+?\.jpg)/TileGroup\d+/(\d+)-(\d+)-(\d+)\.jpg$", re.I)


def _browser_cache_dirs():
    """Cache_Data folders of all Chrome, Edge, Brave and Chromium profiles."""
    home = os.path.expanduser("~")
    lad = os.environ.get("LOCALAPPDATA") or ""
    bases = [os.path.join(home, "Library", "Caches", *p) for p in
               (("Google", "Chrome"), ("Microsoft Edge",), ("BraveSoftware", "Brave-Browser"), ("Chromium",))]
    bases += [os.path.join(home, ".cache", p) for p in
                ("google-chrome", "microsoft-edge", "BraveSoftware/Brave-Browser", "chromium")]
    bases += [os.path.join(lad, *p, "User Data") for p in
                (("Google", "Chrome"), ("Microsoft", "Edge"), ("BraveSoftware", "Brave-Browser"), ("Chromium",))] if lad else []
    return [d for z in bases for d in glob.glob(os.path.join(z, "*", "Cache", "Cache_Data"))]


def _simple(folder, needle):
    eof = (0xf4fa6f45970d41d8).to_bytes(8, "little")
    for f in glob.glob(os.path.join(folder, "*_0")):
        try:
            b = open(f, "rb").read()
        except OSError:
            continue
        if len(b) < 24 or b[:8] != (0xfcfb6d1ba7725c30).to_bytes(8, "little"):
            continue
        n = int.from_bytes(b[12:16], "little")
        key = b[24:24 + n].decode("utf-8", "replace")
        if needle in key:
            end = b.find(eof, 24 + n)
            yield key, b[24 + n:end if end > 0 else None]


def _blockfile(folder, needle):
    """The blockfile format (net/disk_cache/blockfile/disk_format.h): 256 B entries in data_1, the key in the entry,
    the response body (stream 1) in data_N or in a separate f_XXXXXX."""
    files = {}

    def block(address, size):
        if not address >> 31:
            return None
        block_type = (address >> 28) & 7
        if block_type == 0:   # separate file f_XXXXXX
            try:
                return open(os.path.join(folder, f"f_{address & 0x0FFFFFFF:06x}"), "rb").read(size)
            except OSError:
                return None
        bs = {1: 36, 2: 256, 3: 1024, 4: 4096}.get(block_type)
        if not bs:
            return None
        n = (address >> 16) & 0xFF
        if n not in files:
            try:
                files[n] = open(os.path.join(folder, f"data_{n}"), "rb").read()
            except OSError:
                return None
        start = 8192 + (address & 0xFFFF) * bs
        return files[n][start:start + size]

    try:
        d1 = open(os.path.join(folder, "data_1"), "rb").read()
    except OSError:
        return
    for o in range(8192, len(d1) - 256, 256):
        n = int.from_bytes(d1[o + 32:o + 36], "little")
        if not 0 < n <= 928:   # key stored in the entry itself (up to 4 blocks)
            continue
        key = d1[o + 96:o + 96 + n].decode("utf-8", "replace")
        if needle not in key:
            continue
        size = int.from_bytes(d1[o + 44:o + 48], "little")
        address = int.from_bytes(d1[o + 60:o + 64], "little")
        data = block(address, size) if 0 < size < 2 ** 24 else None
        if data:
            yield key, data


@_old_kwargs(cesta_obrazku="image_path")
def viewer_tiles(image_path):
    """{(level, x, y): bytes} for the scan by Z.imagePath from all browser caches; returns (tiles, formats)."""
    needle = urlsplit(image_path).path if "://" in image_path else image_path
    t, formats = {}, set()
    for folder in _browser_cache_dirs():
        if os.path.exists(os.path.join(folder, "data_1")):
            formats.add("blockfile")
            source = _blockfile(folder, needle)
        else:
            formats.add("simple")
            source = _simple(folder, needle)
        for key, data in source:
            m = TILE.search(key)
            if m and data[:2] == b"\xff\xd8" and is_complete(data):
                t[tuple(map(int, m.group(2, 3, 4)))] = data
    return t, formats


def zoom_levels(W, H, T=256):
    """Sizes of the Zoomify levels from the smallest (0) to full resolution."""
    d = []
    while True:
        d.insert(0, (W, H))
        if W <= T and H <= T:
            return d
        W, H = (W + 1) // 2, (H + 1) // 2


@_old_kwargs(cesta_obrazku="image_path", plne="full_res")
def assemble_from_viewer(image_path, W, H, out, full_res=False):
    """Assembles the scan from tiles in the browser cache. Returns (w, h, missing [(x, y)], formats)."""
    t, formats = viewer_tiles(image_path)
    d = zoom_levels(W, H)
    L = len(d) - 1 if full_res else len(d) - 2
    w, h = d[L]
    nx, ny = -(-w // 256), -(-h // 256)
    missing = [(x, y) for y in range(ny) for x in range(nx) if (L, x, y) not in t]
    if missing:
        return w, h, missing, formats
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
    return w, h, [], formats


def _load_json_file(path):
    d = json.loads(open(path, encoding="utf-8").read())
    if isinstance(d, str):   # Playwright saves the result as a JSON string
        d = json.loads(d)
    return d


PREVIEW_PX = 1600


def _preview(src, out, width=None):
    """A preview PREVIEW_PX wide (a smaller scan is just copied)."""
    if not out:
        return
    if not width:
        M = _magick()
        r = subprocess.run([M, src + "[0]", "-format", "%w", "info:"], capture_output=True, text=True) if M else None
        width = int(r.stdout) if r and r.stdout.strip().isdigit() else PREVIEW_PX
    if derive(src, out, scale_down=max(1, int(width) / PREVIEW_PX)):
        print("preview:", out)
    else:
        print("the preview failed (is ImageMagick missing?). The scan is saved; make the preview with ebadatelna.py scan ... preview")


def main(a):
    for s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too, without -X utf8
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    preview = None
    for flag in ("--preview", "--nahled"):
        if flag in a:
            i = a.index(flag)
            if i + 1 >= len(a):
                sys.exit(f"{flag} needs a file, for example {flag} pracovni/preview.jpg")
            preview = a[i + 1]
            a = a[:i] + a[i + 2:]
    if not a:
        sys.exit(__doc__)
    a = [_CLI_ALIASES.get(a[0], a[0])] + ["--full" if x == "--plne" else x for x in a[1:]]
    if a[0] == "status":
        n = s = 0
        for d, _, fs in os.walk(ROOT_DIR):
            for f in fs:
                n += 1
                s += os.path.getsize(os.path.join(d, f))
        print(f"{ROOT_DIR}: {n} files, {s / 1024 ** 2:.0f} MB of {LIMIT / 1024 ** 3:g} GB "
              "(over the limit, the least recently used are deleted automatically)")
        try:
            brake = _brake()
            brake._cache_status(brake._state_dir())
        except Exception:   # noqa: BLE001
            pass
    elif a[0] == "save" and len(a) > 1:
        d = _load_json_file(a[1])
        source = from_viewer(d.get("adresa", ""))
        if d.get("chybi"):
            sys.exit(f"missing tiles: {d['chybi']}. The viewer did not load them; run the tile snippet again "
                     "(it adds only the missing ones) and then the assembly")
        if not source or not str(d.get("data", "")).startswith("data:image/"):
            sys.exit("the file is not a snippet result for eBadatelna, FamilySearch or ZA Opava (the scan address "
                     "or the image is missing)")
        key, site = source
        again = os.path.exists(cache_path(key))   # the scan was already saved, so the viewer loaded it from the archive for nothing
        data = base64.b64decode(d["data"].split(",", 1)[1])
        if not is_complete(data):
            sys.exit("the scan from the viewer is not complete (the end of the image is missing). Wait for it to load and save it again")
        old = _dimensions(cache_path(key)) if again and site in (ZAO_WEB, AHMP_WEB) else None
        if old and d.get("w") and old[0] > int(d["w"]):   # ZA Opava: a smaller resolution does not overwrite a larger one
            print(f"the cache already has a larger scan ({old[0]} × {old[1]}), keeping it:", cache_path(key))
            os.remove(a[1])
            _preview(cache_path(key), preview, old[0])
            return
        p = save(key, data)
        _count(site, len(data), from_disk=False)
        if not p:
            sys.exit(f"cannot write to {ROOT_DIR}")
        os.remove(a[1])
        print("saved:", p, f"({d.get('w')} × {d.get('h')})")
        if again:
            print('note: this scan was already in the cache. Next time ask "cache.py find <address>" first')
        if len(a) > 2:
            os.makedirs(os.path.dirname(os.path.abspath(a[2])), exist_ok=True)
            shutil.copyfile(p, a[2])
            print(a[2])
        _preview(p, preview, d.get("w"))
    elif a[0] == "from-chrome" and len(a) > 3:
        full_res = "--full" in a
        a = [x for x in a if x != "--full"]
        source = from_viewer(a[1])
        size_m = re.fullmatch(r"(\d+)[x×](\d+)", a[3])
        if not source or source[1] not in (ZAO_WEB, AHMP_WEB) or not size_m:
            sys.exit('usage: cache.py from-chrome "<showZoomifySeparate...myImageUuid=... address>" <Z.imagePath> '
                     "<Z.imageW>x<Z.imageH> [output.jpg] [--full] [--preview preview.jpg]")
        if not _browser_cache_dirs():
            sys.exit("no Chrome, Edge or Brave cache was found. Read the scan from screenshots (portaly.md)")
        W, H = map(int, size_m.groups())
        key = source[0]
        old = _dimensions(cache_path(key)) if os.path.exists(cache_path(key)) else None
        target = cache_path(key) + f".{os.getpid()}.tmp.jpg"
        os.makedirs(os.path.dirname(target), exist_ok=True)
        w, h, missing, formats = assemble_from_viewer(a[2], W, H, target, full_res)
        if missing:
            z = 1 if full_res else 0.5
            rows = sorted({y for _, y in missing})
            sys.exit(f"the browser cache is missing {len(missing)} tiles (rows {rows[0]}-{rows[-1]} of "
                     f"{-(-h // 256)}; format {', '.join(sorted(formats))}). The image viewer did not load them: go "
                     f"through the page view by view (Z.Viewport.zoomAndPanToView(x, y, {z}), pause 2.5 s) and run again. "
                     "If they still do not appear, the browser cache cannot be read. Read from screenshots.")
        if old and old[0] > w:
            os.remove(target)
            print(f"the cache already has a larger scan ({old[0]} × {old[1]}), keeping it:", cache_path(key))
            p = cache_path(key)
        else:
            os.replace(target, cache_path(key))
            p = cache_path(key)
            print("saved:", p, f"({w} × {h})")
        _touch(p)
        if len(a) > 4:
            os.makedirs(os.path.dirname(os.path.abspath(a[4])), exist_ok=True)
            shutil.copyfile(p, a[4])
            print(a[4])
        _preview(p, preview, w)
    elif a[0] == "find" and len(a) > 1:
        source = from_viewer(a[1])
        p = cache_path(source[0]) if source else None
        if not p or not os.path.exists(p):
            sys.exit(1)
        if not is_complete_file(p):   # truncated, delete it; the scan will be saved again from the viewer
            os.remove(p)
            sys.exit(1)
        _touch(p)
        _count(source[1], os.path.getsize(p))   # the scan does not need to be opened in the viewer again
        r = _dimensions(p)
        print(p, f"({r[0]} × {r[1]})" if r else "")
        _preview(p, preview)
    else:
        sys.exit(__doc__)


# --- Czech names kept until every known workspace uses the English names (issue #17) --
_DEPRECATED = {
    "KOREN": "ROOT_DIR", "PRIPONY": "EXTENSIONS", "cesta": "cache_path", "pripona": "extension_of",
    "cely": "is_complete", "cely_soubor": "is_complete_file", "klic_url": "url_key", "najdi_url": "find_url",
    "uloz_url": "save_url", "uklid": "cleanup", "uloz": "save", "odvod": "derive",
    "klic_ebadatelna": "ebadatelna_key", "z_prohlizece": "from_viewer", "dlazdice_z_prohlizece": "viewer_tiles",
    "urovne": "zoom_levels", "sloz_z_prohlizece": "assemble_from_viewer", "NAHLED_PX": "PREVIEW_PX",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"cache.{name} is deprecated, use cache.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"cache.{old} is deprecated, use cache.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


_CLI_ALIASES = {"stav": "status", "uloz": "save", "najdi": "find", "z-chromu": "from-chrome"}


if __name__ == "__main__":
    main(sys.argv[1:])
