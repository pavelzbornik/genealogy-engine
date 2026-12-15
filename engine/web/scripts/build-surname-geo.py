"""Build the outline maps for the surname section, and the MV ČR → ORP code map.

Run once when a source changes; the outputs are committed. Nothing is downloaded: pass the sources.

  python3 build-surname-geo.py fr <departements.geojson>      -> src/data/geo/fr-departements.json
  python3 build-surname-geo.py cz <orp.geojson>               -> src/data/geo/cz-orp.json
  uv run --with xlrd python build-surname-geo.py cz-map <cisloc.xls> <orp.geojson>
                                                              -> engine/adapters/cz/mvcr_orp_map.json

Sources:
  fr: departements-version-simplifiee.geojson from github.com/gregoiredavid/france-geojson
      (IGN Admin Express, Licence Ouverte 2.0).
  cz: ČÚZK RÚIAN map service, layer ObecSRozsirenouPusobnosti, queried as GeoJSON in EPSG:4326
      with maxAllowableOffset=0.004 (CC BY 4.0).
  cz-map: cisloc.xls (sheet povob) from the MV ČR name-frequency release.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEO_DIR = os.path.join(HERE, "..", "src", "data", "geo")
MAP_PATH = os.path.join(HERE, "..", "..", "adapters", "cz", "mvcr_orp_map.json")
MIN_STEP = 2.4  # px: drop points closer than this to the last kept one

PRESETS = {
    "fr": {"out": "fr-departements.json", "code_key": "code", "name_key": "nom", "lat0": 46.5, "scale": 60.0,
           "attribution": "Outlines: IGN Admin Express, Licence Ouverte 2.0"},
    "cz": {"out": "cz-orp.json", "code_key": "kod", "name_key": "nazev", "lat0": 49.8, "scale": 110.0,
           "attribution": "Outlines: ČÚZK RÚIAN, CC BY 4.0"},
}

# MV ČR spellings that differ from RÚIAN names (the release has a broken "ť").
MV_NAME_OVERRIDES = {"Náměš» nad Oslavou": "Náměšť nad Oslavou"}
PRAGUE_ORP = "Hlavní město Praha"


def build(features, *, code_key, name_key, lat0, scale, attribution):
    k = math.cos(math.radians(lat0))
    regions, xs, ys = {}, [], []
    for feat in features:
        code = str(feat["properties"][code_key])
        geom = feat["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        rings = []
        for poly in polys:
            for ring in poly:
                pts = [(p[0] * k * scale, -p[1] * scale) for p in ring]
                kept = [pts[0]]
                for p in pts[1:]:
                    if math.hypot(p[0] - kept[-1][0], p[1] - kept[-1][1]) >= MIN_STEP:
                        kept.append(p)
                if len(kept) >= 4:
                    rings.append(kept)
                    xs += [p[0] for p in kept]
                    ys += [p[1] for p in kept]
        regions[code] = (str(feat["properties"][name_key]), rings)
    x0, y0 = min(xs), min(ys)
    out = {}
    for code, (name, rings) in regions.items():
        d = "".join("M" + "L".join(f"{x - x0:.0f},{y - y0:.0f}" for x, y in r) + "Z" for r in rings)
        out[code] = {"name": name, "d": d}
    return {"viewBox": f"0 0 {max(xs) - x0:.0f} {max(ys) - y0:.0f}", "attribution": attribution, "regions": out}


def mv_orp_map(mv_names, orp_codes):
    """Map MV office codes to RÚIAN ORP codes by name. Prague districts (3101–3122) go to Prague.

    Returns (mapping, unmatched) where unmatched lists MV entries that are neither an ORP nor a district."""
    mapping, unmatched = {}, []
    for code, name in sorted(mv_names.items()):
        if 3101 <= code <= 3122:
            target = PRAGUE_ORP
        else:
            target = MV_NAME_OVERRIDES.get(name, name)
        if target in orp_codes:
            mapping[str(code)] = str(orp_codes[target])
        else:
            unmatched.append(f"{code} {name}")
    return mapping, unmatched


def _write(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        fh.write("\n")
    print(f"wrote {os.path.normpath(path)} ({os.path.getsize(path) // 1024} KB)")


def _features(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["features"]


def main(argv):
    if len(argv) >= 2 and argv[0] in PRESETS:
        p = dict(PRESETS[argv[0]])
        out = p.pop("out")
        _write(os.path.join(GEO_DIR, out), build(_features(argv[1]), **p))
    elif len(argv) == 3 and argv[0] == "cz-map":
        import xlrd  # only this step reads .xls

        sheet = xlrd.open_workbook(argv[1]).sheet_by_name("povob")
        mv = {int(r[0]): str(r[1]).strip() for r in (sheet.row_values(i) for i in range(sheet.nrows))
              if isinstance(r[0], float)}
        orp = {f["properties"]["nazev"]: f["properties"]["kod"] for f in _features(argv[2])}
        mapping, unmatched = mv_orp_map(mv, orp)
        missing = sorted(set(map(str, orp.values())) - set(mapping.values()))
        print("not ORPs (ignored):", ", ".join(unmatched))
        if missing:
            sys.exit("ORPs with no MV code: " + ", ".join(missing))
        _write(MAP_PATH, mapping)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
