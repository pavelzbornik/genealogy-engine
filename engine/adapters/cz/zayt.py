#!/usr/bin/env python3
"""Czech Jewish registers, Catholic control registers, and Bohemian familiant books on zayt.org without a browser.

Ported from rodokmen-skill #291 (`zayt.py`). Routed through brake.py.

Usage (from the project root):
  zayt.py search|hledej "<place>" [matriky|kontrolni|familianti]
        -> books mentioning the place (omitting collection searches all three):
           slug | title | place | scan count | National Archives permalink
  zayt.py info <book>
        -> title, places covered, scan count, zayt.org URL, National Archives permalink
  zayt.py scan|snimek <book> <scan> <reduction> <output.jpg>
        -> reduction 0 = full resolution (reading, crops), 1 = half (orientation), 2 = quarter, 3 = eighth
  zayt.py overview|prehled <book> <from>-<to> <output.jpg> [x0,y0,x1,y1]
        -> montage of the same crop across up to 20 consecutive scans at half resolution;
           default crop targets the familiant name column on the left page
  <book> = book slug from `search` (or full zayt.org URL), e.g. jewish-registers-1784-1949/o-2902
Download only the scans you read, not whole books.
"""
from __future__ import annotations

import concurrent.futures as cf
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

_sys_path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _sys_path)   # even if it is on the path already: a workspace's forwarder puts the engine's folders first
_common = os.path.normpath(os.path.join(_sys_path, "..", "common"))
if _common not in sys.path:
    sys.path.append(_common)   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name (issue #17)

for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

WEB = "https://zayt.org"
COLLECTIONS = {
    "matriky": (1, "Jewish registers 1784-1949"),
    "kontrolni": (2, "Jewish control registers 1780-1911 (kept by Catholic priests)"),
    "familianti": (8, "Bohemian familiant books 1811-1848"),
}
NAME_CROP = (0.13, 0.13, 0.28, 0.45)   # x0,y0,x1,y1: familiant name on the left page
MAX_OVERVIEW, COLS, MAX_LIST = 20, 5, 50


def magick():
    """Path to ImageMagick; exits immediately before downloading if missing."""
    m = (
        shutil.which("magick")
        or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
        or (os.name != "nt" and shutil.which("convert"))   # IM6 has no magick; Windows convert.exe is unrelated
    )
    if not m:
        sys.exit(
            "ImageMagick is missing (the magick command). Install it (macOS: brew install imagemagick, "
            "Windows: winget install ImageMagick.ImageMagick) and run the tool again."
        )
    return m


def get(url):
    """Fetch URL bytes. 403/429/503 stops the host in brake; 404 raises HTTPError."""
    try:
        return urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": brake.UA}),
            timeout=30,
        ).read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 429, 503):
            brake.stop_site(urllib.parse.urlsplit(url).hostname, f"HTTP {e.code}")
        raise


def get_scan(url):
    """Fetch a scan tile or XML; some books live under /partial/ and are retried only on 404."""
    try:
        return get(url)
    except urllib.error.HTTPError as e:
        if e.code != 404 or "/partial/" in url:
            raise
        return get(url.replace("files.zayt.org/", "files.zayt.org/partial/", 1))


def strip_diacritics(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def query_api(text, collection):
    q = json.dumps(
        {"query": {"searchTerm": text, "hasFilters": False}, "collectionID": COLLECTIONS[collection][0], "range": [0, MAX_LIST - 1]},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return json.loads(get(f"{WEB}/api/books?q={urllib.parse.quote(q)}"))


def search(text, collections):
    for col in collections:
        d = query_api(text, col)
        if not d["books"] and strip_diacritics(text) != text:   # familiant book titles only match without diacritics
            d = query_api(strip_diacritics(text), col)
        print(f"== {COLLECTIONS[col][1]}: {d['count']}")
        for b in d["books"]:
            print(
                f"{b['full_slug']} | {b['title']} | {b['place']} | {b['num_pages']} scans | "
                f"{b.get('vademecum_permalink') or 'no NA link'}"
            )
        if d["count"] > len(d["books"]):
            print(f"... showing first {len(d['books'])}; narrow the query (Prague district, nearby town)")


def book_slug(arg):
    """'collection/book' or full zayt.org URL -> 'collection/book'."""
    if "://" in arg:
        u = urllib.parse.urlsplit(arg)
        if u.scheme != "https" or u.hostname not in ("zayt.org", "www.zayt.org"):
            sys.exit(f"URL must be on https://zayt.org, not {arg[:80]}")
        arg = u.path
    m = re.fullmatch(r"/?(?:collections/)?([a-z0-9-]+/[a-z0-9-]+)/?", arg.split("?")[0])
    if not m:
        sys.exit(f"Cannot parse book slug '{arg[:80]}' (expected e.g. jewish-registers-1784-1949/o-2902 from `search`).")
    return m.group(1)


def parse_book_html(page_html):
    """Extract book metadata and scan URLs {page_number: base_url} from the book page HTML."""
    def field(key):
        m = re.search(rf'[{{,]{key}:("(?:[^"\\]|\\.)*")', page_html)
        return json.loads(m.group(1)) if m else ""

    m = re.search(r'alternate_places:(\[(?:"(?:[^"\\]|\\.)*",?)*\])', page_html)
    return {
        "title": field("title"),
        "place": field("place"),
        "places": json.loads(m.group(1)) if m else [],
        "link": field("vademecum_permalink"),
        "scans": {
            int(n): u.rstrip("/")
            for n, u in re.findall(r'page_number:(\d+),url:"(https://files\.zayt\.org/[A-Za-z0-9/_.-]+)"', page_html)
        },
    }


def load_book(arg):
    slug = book_slug(arg)
    try:
        info = parse_book_html(get(f"{WEB}/collections/{slug}").decode("utf-8"))
    except urllib.error.HTTPError as e:
        sys.exit(f"Book {slug} not found on zayt.org (HTTP {e.code}); locate it with `search`.")
    if not info["scans"]:
        sys.exit(
            f"No scan URLs found on {slug} (the portal may have changed). Open it in the browser: "
            f"{WEB}/collections/{slug}"
        )
    return slug, info


def scan_url(info, n):
    if n not in info["scans"]:
        sys.exit(f"Scan {n} is not in this book (available: {min(info['scans'])}-{max(info['scans'])}).")
    return info["scans"][n]


def zoomify_level(W, H, T, red):
    """Zoomify: (level_index, width, height, first_tile_offset) for reduction 0, 1, 2..."""
    dims, w, h = [], W, H
    while True:
        dims.append((w, h))
        if w <= T and h <= T:
            break
        w, h = max(1, w // 2), max(1, h // 2)
    dims = dims[::-1]
    level = max(0, len(dims) - 1 - red)
    return (level, *dims[level], sum(math.ceil(a / T) * math.ceil(b / T) for a, b in dims[:level]))


def download_scan(base, red, out, crop, magick_bin):
    """Stitch a Zoomify scan (or fractional crop) from tiles, fetching only the tiles intersecting the crop."""
    xml = get_scan(base + "/ImageProperties.xml").decode()
    W, H, T = (int(re.search(rf'{k}="(\d+)"', xml).group(1)) for k in ("WIDTH", "HEIGHT", "TILESIZE"))
    level, w, h, start = zoomify_level(W, H, T, red)
    nx = math.ceil(w / T)
    x0, y0, x1, y1 = (round(a * b) for a, b in zip(crop, (w, h, w, h)))
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)   # guard against 0-width/height crop geometry on very thin crops
    cols, rows = range(x0 // T, (x1 - 1) // T + 1), range(y0 // T, (y1 - 1) // T + 1)
    tmp_dir = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out)))
    try:
        def fetch_tile(yx):
            y, xx = yx
            data = get_scan(f"{base}/TileGroup{(start + y * nx + xx) // 256}/{level}-{xx}-{y}.jpg")
            with open(os.path.join(tmp_dir, f"{y:03d}_{xx:03d}.jpg"), "wb") as fh:
                fh.write(data)

        with cf.ThreadPoolExecutor(4) as ex:
            list(ex.map(fetch_tile, [(y, xx) for y in rows for xx in cols]))
        row_files = []
        for y in rows:
            row_files.append(f"row{y:03d}.miff")
            subprocess.run([magick_bin, *[f"{y:03d}_{xx:03d}.jpg" for xx in cols], "+append", row_files[-1]], check=True, cwd=tmp_dir)
        subprocess.run(
            [
                magick_bin,
                *row_files,
                "-append",
                "-crop",
                f"{x1 - x0}x{y1 - y0}+{x0 - cols[0] * T}+{y0 - rows[0] * T}",
                "+repage",
                "-quality",
                "88",
                os.path.abspath(out),
            ],
            check=True,
            cwd=tmp_dir,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return x1 - x0, y1 - y0


def overview(info, start_n, end_n, out, crop):
    nums = list(range(start_n, end_n + 1))
    for n in nums:
        scan_url(info, n)
    magick_bin = magick()
    tmp_dir = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out)))
    try:
        sizes = [download_scan(info["scans"][n], 1, os.path.join(tmp_dir, f"{n:04d}.jpg"), crop, magick_bin) for n in nums]
        max_w, max_h = max(r[0] for r in sizes), max(r[1] for r in sizes)
        row_files = []
        for i in range(0, len(nums), COLS):
            chunk = nums[i:i + COLS]
            row_files.append(f"row{i:04d}.miff")
            subprocess.run(
                [
                    magick_bin,
                    *[f"{n:04d}.jpg" for n in chunk],
                    "-background",
                    "white",
                    "-gravity",
                    "NorthWest",
                    "-extent",
                    f"{max_w + 8}x{max_h + 8}",
                    "+append",
                    row_files[-1],
                ],
                check=True,
                cwd=tmp_dir,
            )
            print(f"row {i // COLS + 1}: scans {', '.join(map(str, chunk))}")
        subprocess.run(
            [magick_bin, *row_files, "-background", "white", "-append", "-quality", "88", os.path.abspath(out)],
            check=True,
            cwd=tmp_dir,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    print(out)


def parse_fractions(s):
    try:
        vals = tuple(float(a) for a in s.split(","))
    except ValueError:
        vals = ()
    if len(vals) != 4 or not (0 <= vals[0] < vals[2] <= 1 and 0 <= vals[1] < vals[3] <= 1):
        sys.exit("Crop must be 4 page fractions x0,y0,x1,y1 (0..1, top-left to bottom-right), e.g. 0.1,0.1,0.5,0.4")
    return vals


def check_output(out):
    if not os.path.isdir(os.path.dirname(os.path.abspath(out))):
        sys.exit(f"Output directory for {out} does not exist.")
    return out


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    if cmd in ("search", "hledej") and len(a) in (2, 3) and a[1].strip() and (len(a) == 2 or a[2] in COLLECTIONS):
        return search(a[1].strip(), [a[2]] if len(a) == 3 else list(COLLECTIONS))
    if cmd == "info" and len(a) == 2:
        slug, info = load_book(a[1])
        print(
            f"{info['title']}\nplace: {info['place']}\nplaces: {'; '.join(info['places']) or '-'}\n"
            f"scans: {len(info['scans'])}\nzayt.org: {WEB}/collections/{slug}\n"
            f"National Archives: {info['link'] or '-'}"
        )
        return None
    if cmd in ("scan", "snimek") and len(a) == 5 and a[2].isdigit() and a[3] in ("0", "1", "2", "3"):
        out, magick_bin = check_output(a[4]), magick()
        slug, info = load_book(a[1])
        w, h = download_scan(scan_url(info, int(a[2])), int(a[3]), out, (0, 0, 1, 1), magick_bin)
        print(out, w, h, f"\nlink: {WEB}/collections/{slug}?p={a[2]}")
        return None
    m = re.fullmatch(r"(\d+)-(\d+)", a[2]) if cmd in ("overview", "prehled") and len(a) in (4, 5) else None
    if m:
        crop, out = parse_fractions(a[4]) if len(a) == 5 else NAME_CROP, check_output(a[3])
        if not 0 < int(m[2]) - int(m[1]) + 1 <= MAX_OVERVIEW:
            sys.exit(f"At most {MAX_OVERVIEW} scans at once (from-to, e.g. 3-22).")
        return overview(load_book(a[1])[1], int(m[1]), int(m[2]), out, crop)
    sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        sys.exit(f"zayt.org returned HTTP {e.code}: {e.url[:160]}")
    except urllib.error.URLError as e:
        sys.exit(f"zayt.org did not respond ({e.reason}); try again later.")
