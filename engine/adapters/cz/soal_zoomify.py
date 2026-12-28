#!/usr/bin/env python3
"""A parish register scan in Zoomify format (SOA Litoměřice) at full resolution, without a browser and without cookies.

Since November 2026 ZA Opava (images.archives.cz) blocks tools (robots.txt, images return HTTP 403/404). Save scans
from there in the scan viewer (reference/portaly.md, ZA Opava; Claude in Chrome).

Usage (from the project root):
  soal_zoomify.py <path or address> <reduction> <output.jpg>
    (at the end of October 2026 SOA Litoměřice changed the paths to .../CZ-214000010/NAD-<number>/dao/images/...; pass the whole address)
    path      = older SOA Litoměřice addresses: the part of the image address after ".../CZ-214000010/matriky/". Take it once
                from the browser: open a scan in the digital reading room and find the request to
                https://images.soalitomerice.cz/ximage/matriky/zoomify/cz/archives/CZ-214000010/matriky/<path>/ImageProperties.xml
                in the network traffic (other scans of the same book have the same path and differ only in the image number)
    address   = the whole image address starting with https:// (with or without "/ImageProperties.xml" at the end), e.g.
                https://images.soalitomerice.cz/ximage/matriky/zoomify/cz/archives/CZ-214000010/NAD-<number>/dao/images/<folder>/<uuid>.jpg
                or census sheets (Operáty):
                https://images.soalitomerice.cz/ximage/operaty/zoomify/cz/archives/CZ-224106010/operaty/dao/images/<folder>/<uuid>.jpg
    reduction = 0 full resolution (for reading and crops), 1 half (for orientation), 2 quarter
WARNING: the digi.soalitomerice.cz application blocks access for 30 minutes after about 100 quick requests. Use the browser
only to find the book and the path to the images, then download the scans one at a time with this tool.
"""
import glob, math, os, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
import concurrent.futures as cf
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://images.soalitomerice.cz/ximage/matriky/zoomify/cz/archives/CZ-214000010/matriky/"
HOSTS = ("images.soalitomerice.cz",)   # only the archive's image server (ImageMagick processes the scans); not ZA Opava (see above)


def magick():
    """Path to ImageMagick. When it is missing, exits right away (before downloading) with a clear message."""
    m = (shutil.which("magick") or next(iter(sorted(glob.glob(r"C:\Program Files\ImageMagick*\magick.exe"))), None)
         or (os.name != "nt" and shutil.which("convert")))   # ImageMagick 6 has no magick; on Windows convert.exe is a different program
    if not m:
        sys.exit("ImageMagick is missing (the magick command). Install it (macOS: brew install imagemagick, "
                 "Windows: winget install ImageMagick.ImageMagick and restart Claude Code) and run the tool again.")
    return m


def get(url):
    err = None
    for _ in range(3):
        try:
            return urllib.request.urlopen(url, timeout=30).read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 503):   # the archive refuses: do not retry, put a stop on the site in the brake (images too)
                host = urllib.parse.urlsplit(url).hostname
                brake.stop_site(host, f"HTTP {e.code} on a scan")
                sys.exit(f"The archive refused the scan (HTTP {e.code}). The brake has stopped the site {host}. Stop using it "
                         "for today and try another day; the user should save the scans you need now in the browser.")
            if e.code == 404:   # do not retry: a wrong path, or the archive refuses the tool (the browser loads the scan)
                sys.exit(f"Scan not found (HTTP 404): {url[:160]}\nCheck that this is the whole image address from the browser "
                         "(paths change, the .JPG extension too). When the browser loads it and the tool does not, the archive "
                         "refuses the tool. Stop and save the scan from the browser (reference/portaly.md).")
            time.sleep(1)
            err = e
        except Exception as e:
            time.sleep(1)
            err = e
    raise err


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    arg = sys.argv[1].strip().removesuffix("/ImageProperties.xml").strip("/")
    base = arg if arg.startswith("http") else BASE + arg
    if urllib.parse.urlsplit(base).hostname in ("images.archives.cz", "digi.archives.cz"):
        sys.exit("Since November 2026 ZA Opava blocks tools (robots.txt, images return HTTP 403/404). Save the scan "
                 "in Claude in Chrome, as a screenshot or with cache.py from-chrome (reference/portaly.md, ZA Opava).")
    if urllib.parse.urlsplit(base).scheme != "https" or urllib.parse.urlsplit(base).hostname not in HOSTS:
        sys.exit(f"The address must be https:// on the archive's server ({', '.join(HOSTS)}), not {base[:80]}")
    red, out = int(sys.argv[2]), sys.argv[3]
    MAGICK = magick()
    x = get(base + "/ImageProperties.xml").decode()
    W, H, T = (int(re.search(fr'{k}="(\d+)"', x).group(1)) for k in ("WIDTH", "HEIGHT", "TILESIZE"))
    dims, w, h = [], W, H   # Zoomify levels from the smallest to full resolution
    while True:
        dims.append((w, h))
        if w <= T and h <= T:
            break
        w, h = (w + 1) // 2, (h + 1) // 2
    dims = dims[::-1]
    counts = [math.ceil(a / T) * math.ceil(b / T) for a, b in dims]
    L = len(dims) - 1 - red
    w, h = dims[L]
    nx, ny = math.ceil(w / T), math.ceil(h / T)
    start = sum(counts[:L])
    d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out)))
    try:   # clean up the temporary folder even on a network outage or an ImageMagick error
        def tile(yx):
            y, xx = yx
            g = (start + y * nx + xx) // 256
            f = os.path.join(d, f"{y:03d}_{xx:03d}.jpg")
            with open(f, "wb") as fh:
                fh.write(get(f"{base}/TileGroup{g}/{L}-{xx}-{y}.jpg"))
        with cf.ThreadPoolExecutor(4) as ex:   # 4 at once: several times faster, no more load on the archive's server than 4 browsers
            list(ex.map(tile, [(y, xx) for y in range(ny) for xx in range(nx)]))
        # rows of tiles with +append, then the rows stacked with -append (montage on ImageMagick 7.1.2 crashes without a font);
        # short names (cwd=d) and row by row: the whole page in one command would exceed the Windows command-line limit
        rows = []
        for y in range(ny):
            rows.append(f"row{y:03d}.miff")   # MIFF keeps the JPEG properties (chroma subsampling)
            subprocess.run([MAGICK, *[f"{y:03d}_{xx:03d}.jpg" for xx in range(nx)], "+append", rows[-1]], check=True, cwd=d)
        subprocess.run([MAGICK, *rows, "-append", "-crop", f"{w}x{h}+0+0", "+repage", "-quality", "88",
                        os.path.abspath(out)], check=True, cwd=d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print(out, w, h)


if __name__ == "__main__":
    main()
