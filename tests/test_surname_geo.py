"""Surname map geometry: the build script and the committed files."""
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
GEO = os.path.join(ROOT, "engine", "web", "src", "data", "geo")
SCRIPT = os.path.join(ROOT, "engine", "web", "scripts", "build-surname-geo.py")


def _script():
    spec = importlib.util.spec_from_file_location("build_surname_geo", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _square(code, name, lon, lat, size):
    ring = [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]
    return {"type": "Feature", "properties": {"code": code, "nom": name},
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


def test_build_projects_and_simplifies():
    mod = _script()
    features = [_square("A1", "Aval", 0.0, 0.0, 1.0), _square("B2", "Bamont", 1.0, 0.0, 1.0)]
    out = mod.build(features, code_key="code", name_key="nom", lat0=0.0, scale=10.0, attribution="test")
    assert out["viewBox"] == "0 0 20 10"
    assert out["attribution"] == "test"
    assert out["regions"]["A1"] == {"name": "Aval", "d": "M0,10L10,10L10,0L0,0L0,10Z"}
    assert out["regions"]["B2"]["name"] == "Bamont"


def test_build_drops_tiny_rings():
    mod = _script()
    features = [_square("A1", "Aval", 0.0, 0.0, 1.0), _square("A1", "Aval", 5.0, 5.0, 0.01)]
    features = [{**features[0], "geometry": {"type": "MultiPolygon", "coordinates": [
        features[0]["geometry"]["coordinates"], features[1]["geometry"]["coordinates"]]}}]
    out = mod.build(features, code_key="code", name_key="nom", lat0=0.0, scale=10.0, attribution="t")
    assert out["regions"]["A1"]["d"].count("M") == 1


def test_mv_map_joins_on_name_with_prague_and_overrides():
    mod = _script()
    mv = {3201: "Benešov", 3101: "Praha 1", 3122: "Praha 22", 14: "Hlavní Město Praha", 3771: "Náměš» nad Oslavou"}
    orp = {"Benešov": 27, "Hlavní město Praha": 19, "Náměšť nad Oslavou": 99}
    mapping, unmatched = mod.mv_orp_map(mv, orp)
    assert mapping == {"3101": "19", "3122": "19", "3201": "27", "3771": "99"}
    assert unmatched == ["14 Hlavní Město Praha"]


def _load(name):
    path = os.path.join(GEO, name)
    assert os.path.getsize(path) < 60 * 1024
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def test_committed_fr_departements():
    data = _load("fr-departements.json")
    assert "IGN" in data["attribution"]
    assert len(data["regions"]) == 96
    assert data["regions"]["69"]["name"] == "Rhône"
    assert {"2A", "2B"} <= set(data["regions"])


def test_committed_cz_orp_and_map():
    data = _load("cz-orp.json")
    assert "ČÚZK" in data["attribution"]
    assert len(data["regions"]) == 206
    assert data["regions"]["19"]["name"] == "Hlavní město Praha"
    with open(os.path.join(ROOT, "engine", "adapters", "cz", "mvcr_orp_map.json"), encoding="utf-8") as fh:
        mapping = json.load(fh)
    assert mapping["3101"] == mapping["3122"] == "19"
    assert set(mapping.values()) == set(data["regions"])
