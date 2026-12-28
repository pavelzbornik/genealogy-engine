#!/usr/bin/env python3
"""Downloads a parish register scan from the ARON portal (SOA Zámrsk, aron.vychodoceskearchivy.cz).

Usage:
  aron_img.py <apu_id> <scan> [level] [output.jpg] [x0,y0,x1,y1]
      level: 0 = full resolution (default, for reading), 1 = half, 2 = quarter (browsing only)
      x0,y0,x1,y1: only a crop (fractions 0..1 of the whole page)
      Downloads the whole scan in one request (like the "download" button in ARON) and makes the crop and the
      downscale from disk; the scan is saved to the shared cache (tools/cache.py), so later crops of the same page
      no longer go to the archive. When the scan cannot be downloaded, it uses tiles (slower, dozens of requests).
  aron_img.py <apu_id> info          -> volume name and number of scans
  aron_img.py <apu_id> link <n>      -> permanent link to scan n in the ARON viewer (field "odkaz" in zaznamy.json)
  aron_img.py <apu_id> volume        -> writes the volume to data/svazky.json (key = first 8 characters of apu_id)
  aron_img.py links [--fix]          -> finds old ARON viewer links in data/ that use PUBLISHED file ids (which open
                                        the book on scan 1); with --fix rewrites them to the matching TILE file id

The Czech alias svazek still works until every known workspace uses the English names.

Volume descriptions are saved to work/.cache_aron/<apu_id>.json (pracovni/ in an unmigrated workspace) in the
workspace, the --engine-root folder when given.
"""
import glob, json, math, os, re, shutil, ssl, subprocess, sys, tempfile, time, urllib.error, urllib.request
import concurrent.futures as cf
import xml.etree.ElementTree as ET
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
import cache  # noqa: E402 - crop and downscale from the saved scan
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too, without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

API = "https://aron.vychodoceskearchivy.cz/api/aron"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


ENGINE_ROOT = None   # the workspace from --engine-root


def _find_engine():
    """Put the engine checkout on sys.path when this adapter runs in place from engine/adapters/cz/.

    Through a workspace's tools/ shim the engine is importable already, and __file__ points into the workspace."""
    import importlib.util
    if importlib.util.find_spec("engine") is None:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))


def magick():
    """Path to ImageMagick; when it is missing, exits right away (before downloading) with a clear message."""
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 has no magick; on Windows convert.exe is a different program
    if not m:
        sys.exit("ImageMagick (the magick command) is missing. Install it (macOS: brew install imagemagick, "
                 "Windows: winget install ImageMagick.ImageMagick and restart Claude Code) and run the tool again.")
    return m


def get(url, binary=False, tries=4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                data = r.read()
            return data if binary else data.decode("utf-8")
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))


def volume(apu_id, root=None):
    cache_dir = os.path.join(_workspace_folder(root or ENGINE_ROOT or ROOT, "work", "pracovni"), ".cache_aron")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, apu_id + ".json")
    if not os.path.exists(path):
        data = get(f"{API}/apu/{apu_id}")
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        os.replace(tmp, path)  # atomic, safe when several processes fetch the same volume
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def tiles_by_order(vol):
    out = {}
    for dao in vol.get("digitalObjects", []):
        for f in dao["files"]:
            if f["type"] == "TILE":
                out[f["order"]] = f["referencedFile"]
    return out


def tile_level(level, explicit, crop):
    """Level for tile-stitch fallback when whole-scan download fails. Full-page tiles at level 0 take ~4x as many
    requests as half-res, so default to level >= 1 unless level or crop was explicitly given."""
    return level if explicit or crop else max(level, 1)


def fetch_image(dzi_url, level_offset=0, out="page.jpg", crop=None):
    MAGICK = magick()
    dzi = ET.fromstring(get(dzi_url))
    ns = {"d": "http://schemas.microsoft.com/deepzoom/2009"}
    ts = int(dzi.get("TileSize"))
    ov = int(dzi.get("Overlap"))
    size = dzi.find("d:Size", ns)
    W, H = int(size.get("Width")), int(size.get("Height"))
    maxlevel = math.ceil(math.log2(max(W, H)))
    level = maxlevel - level_offset
    scale = 2 ** level_offset
    w, h = math.ceil(W / scale), math.ceil(H / scale)
    cols, rows = math.ceil(w / ts), math.ceil(h / ts)
    c0, r0, c1, r1 = 0, 0, cols - 1, rows - 1
    if crop:
        x0, y0, x1, y1 = crop
        c0, c1 = int(x0 * w // ts), min(cols - 1, int(x1 * w // ts))
        r0, r1 = int(y0 * h // ts), min(rows - 1, int(y1 * h // ts))
    base = dzi_url[: -len(".dzi")] + "_files"
    tmp = tempfile.mkdtemp(prefix="aron_")
    try:
        jobs = []
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                jobs.append((c, r, f"{base}/{level}/{c}_{r}.jpg", os.path.join(tmp, f"{c}_{r}.jpg")))

        def dl(job):
            c, r, url, p = job
            with open(p, "wb") as f:
                f.write(get(url, binary=True, tries=6))
            return job

        # 4 threads: the brake lets 10 images per second through anyway, and more parallel requests break name
        # resolution on macOS (URLError [Errno 8] nodename nor servname) at full resolution
        with cf.ThreadPoolExecutor(4) as ex:
            list(ex.map(dl, jobs))
        # a tile with c > 0 (r > 0) carries `ov` extra pixels on its left (top) edge;
        # crop every tile to its own ts x ts cell, then append rows and columns
        # row by row: one command for the whole page would exceed the Windows command line length limit (32,767 characters)
        row_files = []
        for r in range(r0, r1 + 1):
            args = [MAGICK]
            for c in range(c0, c1 + 1):
                p = os.path.join(tmp, f"{c}_{r}.jpg")
                cw, ch = min(ts, w - c * ts), min(ts, h - r * ts)
                ox, oy = (ov if c > 0 else 0), (ov if r > 0 else 0)
                args += ["(", p, "-crop", f"{cw}x{ch}+{ox}+{oy}", "+repage", ")"]
            row_files.append(os.path.join(tmp, f"row_{r}.miff"))   # MIFF keeps the JPEG properties (chroma subsampling)
            subprocess.run(args + ["+append", row_files[-1]], check=True)
        subprocess.run([MAGICK, *row_files, "-append", "-quality", "88", out], check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)   # clean up even when the download or magick fails
    return out, (W, H)


def published_scan_url(vol, n):
    """The whole scan n (the PUBLISHED file) in one request; None when the volume does not have it."""
    for dao in vol.get("digitalObjects", []):
        for f in dao.get("files", []):
            if f.get("type") == "PUBLISHED" and f.get("order") == n:
                return f"{API}/referencedfiles/{f['id']}"
    return None


def scan_link(apu, vol, n):
    """Permanent viewer URL for scan n, preferring TILE -> PUBLISHED -> THUMBNAIL; None if scan n is absent.

    The ARON viewer opens scan n by its TILE file id; using PUBLISHED on a tiled volume opens scan 1.
    """
    dao = (vol.get("digitalObjects") or [{}])[0]
    files = dao.get("files", [])
    chosen = next(
        (f for kind in ("TILE", "PUBLISHED", "THUMBNAIL")
         for f in files if f.get("type") == kind and f.get("order") == n),
        None,
    )
    if chosen is None:
        return None
    return f"https://aron.vychodoceskearchivy.cz/apu/{apu}/dao/{dao['id']}/file/{chosen['id']}"


ARON_LINK_RE = re.compile(
    r"aron\.vychodoceskearchivy\.cz/apu/([0-9a-f-]{36})/dao/([0-9a-f-]{36})/file/([0-9a-f-]{36})"
)


def fix_links(apply=False, root=None):
    """Scan data/*.json and data/*.md for old ARON links using PUBLISHED file ids and replace them with TILE ids."""
    base_root = root or ENGINE_ROOT or ROOT
    files = sorted(glob.glob(os.path.join(base_root, "data", "*.json"))
                   + glob.glob(os.path.join(base_root, "data", "*.md")))
    texts = {}
    for p in files:
        with open(p, encoding="utf-8", newline="") as f:   # newline="" preserves existing line endings
            texts[p] = f.read()
    replacements, unknown, fetch_failed, ok_count = {}, [], [], 0
    vols, failed_apus = {}, set()
    unique_refs = sorted({m.groups() for t in texts.values() for m in ARON_LINK_RE.finditer(t)})
    for apu, dao_id, file_id in unique_refs:
        if apu in failed_apus:
            fetch_failed.append(f".../apu/{apu}/dao/{dao_id}/file/{file_id}")
            continue
        if apu not in vols:
            try:
                vols[apu] = volume(apu, root=base_root)
            except (urllib.error.HTTPError, *NETWORK_ERRORS, ValueError):
                failed_apus.add(apu)
                fetch_failed.append(f".../apu/{apu}/dao/{dao_id}/file/{file_id}")
                continue
        dao = next((d for d in vols[apu].get("digitalObjects", []) if d.get("id") == dao_id), {})
        f = next((item for item in dao.get("files", []) if item.get("id") == file_id), None)
        tile = f and next((t for t in dao.get("files", [])
                           if t.get("type") == "TILE" and t.get("order") == f.get("order")), None)
        if f and (f.get("type") == "TILE" or (tile is None and f.get("type") in ("PUBLISHED", "THUMBNAIL"))):
            ok_count += 1
        elif tile:
            replacements[file_id] = tile["id"]
        else:
            unknown.append(f".../apu/{apu}/dao/{dao_id}/file/{file_id}")
    changed = {}
    for p, t in texts.items():
        updated = t
        for old_id, tile_id in replacements.items():
            updated = updated.replace(old_id, tile_id)
        if updated != t:
            changed[p] = (updated, sum(t.count(old_id) for old_id in replacements))
    total = ok_count + len(replacements) + len(unknown) + len(fetch_failed)
    print(f"ARON scan links: {total} unique, {ok_count} valid, "
          f"{len(replacements)} pointing to scan 1"
          + (f", {len(unknown)} not found in volume" if unknown else "")
          + (f", {len(fetch_failed)} unreachable" if fetch_failed else ""))
    for p, (_, count) in changed.items():
        print(f"  {os.path.relpath(p, base_root)}: {count}x {'fixed' if apply else 'to fix'}")
    for u in unknown:
        print("  not found:", u)
    for u in fetch_failed:
        print("  unreachable:", u)
    if apply:
        for p, (updated, _) in changed.items():
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(updated)
    elif replacements:
        print("Fix them with: aron_img.py links --fix")
    return {
        "ok": ok_count, "fixed": len(replacements), "unknown": unknown,
        "unreachable": fetch_failed, "files": len(changed),
    }


def parse_download_args(apu, args):
    """Parse <scan> [level] [output.jpg] [x0,y0,x1,y1]; defaults level to 0 (full resolution)."""
    n = int(args[0])
    lo = int(args[1]) if len(args) > 1 else 0
    out = args[2] if len(args) > 2 else f"{apu[:8]}_{n:04d}.jpg"
    crop = tuple(float(v) for v in args[3].split(",")) if len(args) > 3 else None
    return n, lo, out, crop


def fetch_scan(url, level_offset=0, out="page.jpg", crop=None):
    """Downloads the whole scan and makes the crop and downscale from disk. Returns (out, (W, H)), or None (then tiles)."""
    M = magick()
    data = get(url, binary=True)
    if cache.extension_of(data) != ".jpg" or not cache.is_complete(data):
        return None
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = f"{out}.{os.getpid()}.sken.jpg"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        r = subprocess.run([M, tmp + "[0]", "-format", "%w %h", "info:"], capture_output=True, text=True)
        W, H = map(int, r.stdout.split())
        if level_offset == 0 and not crop:
            os.replace(tmp, out)   # full resolution: the original scan unchanged (no second JPEG save)
        elif not cache.derive(tmp, out, crop, 2 ** level_offset):
            return None
    except ValueError:
        return None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out, (W, H)


def missing_scan(vol, tiles, n):
    """Scan n is not in the volume: a clear message instead of a KeyError."""
    if not tiles:
        sys.exit(f"Volume \"{vol.get('name', '')}\" has no published scans in ARON (scans: 0). Try another volume of "
                 "the parish (there is often a separate index or a duplicate copy), or find it in the ARON viewer.")
    sys.exit(f"Scan {n} is not in the volume. The volume has scans {min(tiles)}-{max(tiles)} (aron_img.py <apu_id> info).")


NETWORK_ERRORS = (urllib.error.URLError, ssl.SSLError, ConnectionError, TimeoutError)   # network errors (not local file errors)


def archive_error(e):
    """An outage on ARON's side (certificate, another page instead of the scan, no response): a message instead of a traceback."""
    reason = getattr(e, "reason", e)
    if isinstance(reason, ssl.SSLError) or isinstance(e, ET.ParseError):
        sys.exit("ARON: the image server has an invalid certificate or returns another page instead of the scan. The "
                 f"fault is on the archive's side ({type(reason).__name__}). Try again later; info and link still work, "
                 "and you can plan volumes. Do not turn off certificate checking.")
    if isinstance(e, urllib.error.HTTPError):
        sys.exit(f"ARON returned HTTP error {e.code}. The fault is on the archive's side, try again later.")
    sys.exit(f"ARON does not respond ({reason}). Try again later.")


_DEPRECATED = {
    "sken": "published_scan_url", "fetch_sken": "fetch_scan", "bez_snimku": "missing_scan", "SIT": "NETWORK_ERRORS",
    "chyba_archivu": "archive_error",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"aron_img.{name} is deprecated, use aron_img.{new}", DeprecationWarning, stacklevel=2)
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
    warnings.warn(f"aron_img.{old} is deprecated, use aron_img.{new}", DeprecationWarning, stacklevel=3)


sys.modules[__name__].__class__ = _CompatModule


if __name__ == "__main__":
    if '--engine-root' in sys.argv:
        pos = sys.argv.index('--engine-root')
        ENGINE_ROOT = os.path.abspath(sys.argv[pos + 1])
        del sys.argv[pos:pos + 2]
    if sys.argv[1:2] == ["links"]:
        fix_links(apply="--fix" in sys.argv[2:])
        sys.exit(0)
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    apu = sys.argv[1]
    try:
        vol = volume(apu)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            sys.exit(f"Volume {apu} is not in ARON (HTTP 404). Check the apu_id (the full id from aron_search.py); "
                     "ARON itself does not publish some volumes that search finds, so try another volume of the parish.")
        archive_error(e)
    except NETWORK_ERRORS + (ValueError,) as e:
        archive_error(e)
    tiles = tiles_by_order(vol)
    if sys.argv[2] == "info":
        print(vol["name"], "|", vol.get("description"))
        print("scans:", len(tiles))
        sys.exit(0)
    if sys.argv[2] in ("volume", "svazek"):
        fond, _, rest = vol["name"].partition(": ")
        record = {"archiv": fond if rest else "", "portal": "ARON", "svazek": rest or vol["name"],
                  "popis": (vol.get("description") or "")[:300], "snimku": len(tiles),
                  "url": f"https://aron.vychodoceskearchivy.cz/apu/{vol['id']}"}
        if ENGINE_ROOT or (os.path.isfile(os.path.join(ROOT, 'project.json')) and
                           not os.path.exists(os.path.join(ROOT, 'data', 'osoby.py'))):
            _find_engine()
            from engine.core.ref_data import upsert_volume_engine
            upsert_volume_engine(ENGINE_ROOT or ROOT, apu[:8], record)
        else:
            import zapis
            zapis.zapis("svazky", apu[:8], record, sloucit=True)
        print(apu[:8], "->", record["svazek"])
        sys.exit(0)
    if sys.argv[2] == "link":
        n = int(sys.argv[3])
        url = scan_link(apu, vol, n)
        if url is None:
            missing_scan(vol, tiles, n)
        print(url)
        sys.exit(0)
    lo_explicit = len(sys.argv) > 3
    n, lo, out, crop = parse_download_args(apu, sys.argv[2:])
    if n not in tiles:
        missing_scan(vol, tiles, n)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    result = None
    if published_scan_url(vol, n):
        try:
            result = fetch_scan(published_scan_url(vol, n), lo, out, crop)
        except NETWORK_ERRORS:
            result = None
        if not result:
            print("The whole scan cannot be downloaded. Trying tiles (slower).", file=sys.stderr)
    lo_tiles = tile_level(lo, lo_explicit, crop)
    if not result and lo_tiles != lo:
        print("Downloading tiles at half resolution (full resolution takes ~4x as many requests); "
              "for full resolution, pass level 0 explicitly or specify a crop.", file=sys.stderr)
    try:
        path, dims = result or fetch_image(tiles[n], lo_tiles, out, crop)
    except NETWORK_ERRORS + (ET.ParseError,) as e:
        archive_error(e)
    print(path, "full size", dims)
