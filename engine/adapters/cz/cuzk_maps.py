#!/usr/bin/env python3
"""ČÚZK archive maps (ags.cuzk.gov.cz/archiv) from the command line, the stable cadastre for house locations.

A project extension (not part of the rodokmen skill). The token comes from the public GenerateToken service, the same
way the ČÚZK Archive web app gets it; the tool saves it for just under an hour to work/.cuzk_token.

Usage (from the project root, python -I -X utf8 tools/cuzk_maps.py ...):
  services                                services in the Archiv folder (ImageServer/MapServer)
  info <service>                          service description (extent, coordinate system, raster fields)
  rasters <service> <pattern> [field]     rasters (sheets) whose name contains pattern
  around <service> <lat> <lon> <output.jpg> [radius_m=200] [px=1600] [raster_id]
                                          crop of a georeferenced layer around a point (WGS84); with raster_id only that sheet
  list <service> <raster_id> <output.jpg> [px=1500] [x0,y0,x1,y1]
                                          one sheet of an unmerged service (stable, skici, nonstable) whole, or a crop
                                          of it (fractions 0-1 from the top left corner), width px
  point <service> <lat> <lon> <radius_m> <x> <y>
                                          converts a point in an "around" crop (x, y as fractions 0-1 of width and height) to lat, lon
The Czech aliases sluzby, rastry, kolem and bod still work until every known workspace uses the English names.
Spare the server: download only the crops you actually read.
"""
import json, math, os, sys, time, urllib.parse, urllib.request
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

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


_WORK = _workspace_folder(ROOT, "work", "pracovni")
TOKEN_FILE = os.path.join(_WORK, ".cuzk_token")
REFERER = "https://ags.cuzk.gov.cz/archiv/"
BASE = "https://ags.cuzk.gov.cz/arcgis4/rest/services/Archiv"
GEN = "https://ags.cuzk.gov.cz/arcgis2/rest/services/GenerateToken/Token/GPServer/GenerateToken"


def get(url, params=None, binary=False):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    # the rodokmen name stays on purpose, see brake.UA
    req = urllib.request.Request(url, headers={"Referer": REFERER, "User-Agent": "rodokmen (badatel, rucni dotazy)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    return data if binary else json.loads(data.decode("utf-8"))


def token():
    if os.path.exists(TOKEN_FILE) and time.time() - os.path.getmtime(TOKEN_FILE) < 50 * 60:
        return open(TOKEN_FILE, encoding="utf-8").read().strip()
    job = get(f"{GEN}/submitJob", {"f": "json", "GenerateTokenURL": "https://ags.cuzk.gov.cz/arcgis4/tokens/",
                                   "Referer": REFERER, "Parametr": "", "expiration": 60})["jobId"]
    for _ in range(30):
        st = get(f"{GEN}/jobs/{job}", {"f": "json"})
        if st["jobStatus"] == "esriJobSucceeded":
            break
        if st["jobStatus"] in ("esriJobFailed", "esriJobCancelled"):
            sys.exit(f"token: {st}")
        time.sleep(1)
    tok = get(f"{GEN}/jobs/{job}/results/Token", {"f": "json"})["value"]
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    open(TOKEN_FILE, "w", encoding="utf-8").write(tok)
    return tok


def svc(name):
    d = get(BASE, {"f": "json", "token": token()})
    for s in d.get("services", []):
        if s["name"].split("/")[-1] == name:
            return f"https://ags.cuzk.gov.cz/arcgis4/rest/services/{s['name']}/{s['type']}"
    sys.exit(f"service {name} not found (python -I -X utf8 tools/cuzk_maps.py services)")


def to_mercator(lat, lon):
    x = lon * 20037508.34 / 180
    y = math.log(math.tan((90 + lat) * math.pi / 360)) * 6378137
    return x, y


def to_wgs(x, y):
    lon = x / 20037508.34 * 180
    lat = math.degrees(2 * math.atan(math.exp(y / 6378137)) - math.pi / 2)
    return lat, lon


def bbox(lat, lon, r):
    x, y = to_mercator(lat, lon)
    k = 1 / math.cos(math.radians(lat))          # Mercator metres are longer at our latitude
    return x - r * k, y - r * k, x + r * k, y + r * k


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    a[0] = _CLI_ALIASES.get(a[0], a[0])
    if a[0] == "services":
        for s in get(BASE, {"f": "json", "token": token()}).get("services", []):
            print(s["name"], s["type"])
    elif a[0] == "info":
        d = get(svc(a[1]), {"f": "json", "token": token()})
        print(json.dumps({k: d.get(k) for k in ("name", "description", "extent", "spatialReference", "fields", "pixelSizeX")},
                         ensure_ascii=False)[:4000])
    elif a[0] == "rasters":
        field = a[3] if len(a) > 3 else "Name"
        d = get(svc(a[1]) + "/query", {"f": "json", "token": token(), "where": f"{field} LIKE '%{a[2]}%'",
                                       "outFields": "*", "returnGeometry": "false"})
        for f in d.get("features", [])[:200]:
            print(json.dumps(f["attributes"], ensure_ascii=False))
    elif a[0] == "around":
        lat, lon, out = float(a[2]), float(a[3]), a[4]
        r, px = float(a[5]) if len(a) > 5 else 200, int(a[6]) if len(a) > 6 else 1600
        p = {"f": "image", "token": token(), "bbox": ",".join(map(str, bbox(lat, lon, r))), "bboxSR": 3857, "imageSR": 3857,
             "size": f"{px},{px}", "format": "jpgpng"}
        if len(a) > 7:
            p["mosaicRule"] = json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [int(a[7])]})
        url = svc(a[1])
        if url.endswith("MapServer"):              # merged (georeferenced) layers: export instead of exportImage
            p.update(format="jpg", transparent="false")
        data = get(url + ("/export" if url.endswith("MapServer") else "/exportImage"), p, binary=True)
        if data[:1] == b"{":
            sys.exit(data.decode("utf-8", "replace")[:500])
        open(out, "wb").write(data)
        print("saved", out, len(data), "B")
    elif a[0] == "list":
        url, rid, out = svc(a[1]), int(a[2]), a[3]
        px = int(a[4]) if len(a) > 4 else 1500
        g = get(url + "/query", {"f": "json", "token": token(), "objectIds": rid, "returnGeometry": "true", "outFields": "Name"})
        ring = g["features"][0]["geometry"]["rings"][0]
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        if len(a) > 5:
            f0, g0, f1, g1 = map(float, a[5].split(","))
            x0, x1, y0, y1 = x0 + f0 * (x1 - x0), x0 + f1 * (x1 - x0), y1 - g1 * (y1 - y0), y1 - g0 * (y1 - y0)
        h = max(1, round(px * (y1 - y0) / (x1 - x0)))
        p = {"f": "image", "token": token(), "bbox": f"{x0},{y0},{x1},{y1}", "size": f"{px},{h}", "format": "jpg",
             "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [rid]})}
        data = get(url + "/exportImage", p, binary=True)
        if data[:1] == b"{":
            sys.exit(data.decode("utf-8", "replace")[:500])
        open(out, "wb").write(data)
        print("saved", out, g["features"][0]["attributes"].get("Name"), f"{px}x{h}")
    elif a[0] == "point":
        lat, lon, r, fx, fy = map(float, a[2:7])
        x0, y0, x1, y1 = bbox(lat, lon, r)
        print("%.6f, %.6f" % to_wgs(x0 + fx * (x1 - x0), y1 - fy * (y1 - y0)))
    else:
        sys.exit(__doc__)


_CLI_ALIASES = {"sluzby": "services", "rastry": "rasters", "kolem": "around", "bod": "point"}


if __name__ == "__main__":
    main()
