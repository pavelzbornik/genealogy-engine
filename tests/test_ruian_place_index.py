"""Tests for the country-agnostic offline place index and Czech ČÚZK RÚIAN adapter.

All test places and people are made up; no private workspace data is referenced.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# Synthetic RÚIAN VFR XML (ST_UZSZ structure) with made-up Czech regions, districts,
# municipalities, parts of municipalities, city districts, and basic settlement units.
# Coordinates are valid S-JTSK (EPSG:5514) points in two far-apart fictional regions:
#   - South cluster ("Modrá"): around (-760000, -1120000) -> ~49.30 N, 14.15 E
#   - East cluster ("Zelená"): around (-550000, -1160000) -> ~49.23 N, 17.26 E
#   - North cluster ("Bílá"): around (-740000, -1020000) -> ~50.29 N, 14.48 E
SYNTHETIC_RUIAN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<vf:VymennyFormat xmlns:vf="urn:cz:isvs:ruian:schemas:VymennyFormatTypy:v1"
                  xmlns:gml="http://www.opengis.net/gml/3.2"
                  xmlns:vci="urn:cz:isvs:ruian:schemas:VuscIntTypy:v1"
                  xmlns:oki="urn:cz:isvs:ruian:schemas:OkresIntTypy:v1"
                  xmlns:obi="urn:cz:isvs:ruian:schemas:ObecIntTypy:v1"
                  xmlns:coi="urn:cz:isvs:ruian:schemas:CastObceIntTypy:v1"
                  xmlns:mci="urn:cz:isvs:ruian:schemas:MomcIntTypy:v1"
                  xmlns:kui="urn:cz:isvs:ruian:schemas:KatUzIntTypy:v1"
                  xmlns:zji="urn:cz:isvs:ruian:schemas:ZsjIntTypy:v1">
  <vf:Hlavicka>
    <vf:VerzeVFR>2.0</vf:VerzeVFR>
    <vf:PlatnostDatK>
      <vf:ISUI>2026-11-30T23:59:59</vf:ISUI>
    </vf:PlatnostDatK>
  </vf:Hlavicka>
  <vf:Data>
    <vf:Vusc>
      <vf:Vusc gml:id="VC.101">
        <vci:Kod>101</vci:Kod>
        <vci:Nazev>Jižní kraj</vci:Nazev>
        <vci:Geometrie><vci:DefinicniBod><gml:Point><gml:pos>-760000.00 -1120000.00</gml:pos></gml:Point></vci:DefinicniBod></vci:Geometrie>
      </vf:Vusc>
      <vf:Vusc gml:id="VC.102">
        <vci:Kod>102</vci:Kod>
        <vci:Nazev>Východní kraj</vci:Nazev>
        <vci:Geometrie><vci:DefinicniBod><gml:Point><gml:pos>-550000.00 -1160000.00</gml:pos></gml:Point></vci:DefinicniBod></vci:Geometrie>
      </vf:Vusc>
      <vf:Vusc gml:id="VC.103">
        <vci:Kod>103</vci:Kod>
        <vci:Nazev>Severní kraj</vci:Nazev>
        <vci:Geometrie><vci:DefinicniBod><gml:Point><gml:pos>-740000.00 -1020000.00</gml:pos></gml:Point></vci:DefinicniBod></vci:Geometrie>
      </vf:Vusc>
      <vf:Vusc gml:id="VC.19">
        <vci:Kod>19</vci:Kod>
        <vci:Nazev>Hlavní město Praha</vci:Nazev>
        <vci:Geometrie><vci:DefinicniBod><gml:Point><gml:pos>-743100.00 -1043300.00</gml:pos></gml:Point></vci:DefinicniBod></vci:Geometrie>
      </vf:Vusc>
    </vf:Vusc>
    <vf:Okresy>
      <vf:Okres gml:id="OK.3301">
        <oki:Kod>3301</oki:Kod>
        <oki:Nazev>Modrá</oki:Nazev>
        <oki:Vusc><vci:Kod>101</vci:Kod></oki:Vusc>
        <oki:Geometrie><oki:DefinicniBod><gml:Point><gml:pos>-760000.00 -1120000.00</gml:pos></gml:Point></oki:DefinicniBod></oki:Geometrie>
      </vf:Okres>
      <vf:Okres gml:id="OK.3701">
        <oki:Kod>3701</oki:Kod>
        <oki:Nazev>Zelená</oki:Nazev>
        <oki:Vusc><vci:Kod>102</vci:Kod></oki:Vusc>
        <oki:Geometrie><oki:DefinicniBod><gml:Point><gml:pos>-550000.00 -1160000.00</gml:pos></gml:Point></oki:DefinicniBod></oki:Geometrie>
      </vf:Okres>
      <vf:Okres gml:id="OK.3209">
        <oki:Kod>3209</oki:Kod>
        <oki:Nazev>Bílá</oki:Nazev>
        <oki:Vusc><vci:Kod>103</vci:Kod></oki:Vusc>
        <oki:Geometrie><oki:DefinicniBod><gml:Point><gml:pos>-740000.00 -1020000.00</gml:pos></gml:Point></oki:DefinicniBod></oki:Geometrie>
      </vf:Okres>
    </vf:Okresy>
    <vf:Obce>
      <vf:Obec gml:id="OB.500011">
        <obi:Kod>500011</obi:Kod>
        <obi:Nazev>Háj</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-760000.00 -1120000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500020">
        <obi:Kod>500020</obi:Kod>
        <obi:Nazev>Lhota</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-763000.00 -1122000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500038">
        <obi:Kod>500038</obi:Kod>
        <obi:Nazev>Lhota</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-552000.00 -1161000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500046">
        <obi:Kod>500046</obi:Kod>
        <obi:Nazev>Lhota</obi:Nazev>
        <obi:Okres><oki:Kod>3209</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-741000.00 -1021000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500054">
        <obi:Kod>500054</obi:Kod>
        <obi:Nazev>Březina</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-757000.00 -1118000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500062">
        <obi:Kod>500062</obi:Kod>
        <obi:Nazev>Březina</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-548000.00 -1158000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500071">
        <obi:Kod>500071</obi:Kod>
        <obi:Nazev>Jediná</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-755000.00 -1125000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500089">
        <obi:Kod>500089</obi:Kod>
        <obi:Nazev>Stará Ves</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-762000.00 -1115000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500097">
        <obi:Kod>500097</obi:Kod>
        <obi:Nazev>Velké Město</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-550000.00 -1160000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500101">
        <obi:Kod>500101</obi:Kod>
        <obi:Nazev>Ztracenka</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-545000.00 -1155000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.554782">
        <obi:Kod>554782</obi:Kod>
        <obi:Nazev>Praha</obi:Nazev>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-743100.00 -1043300.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500119">
        <obi:Kod>500119</obi:Kod>
        <obi:Nazev>Krusice</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-761000.00 -1123000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500127">
        <obi:Kod>500127</obi:Kod>
        <obi:Nazev>Krušice</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-554000.00 -1162000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500135">
        <obi:Kod>500135</obi:Kod>
        <obi:Nazev>Městečko</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:MluvnickeCharakteristiky><coi:Pad2>Městečka; Městečku</coi:Pad2></obi:MluvnickeCharakteristiky>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-546000.00 -1156000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500143">
        <obi:Kod>500143</obi:Kod>
        <obi:Nazev>Nová Ves</obi:Nazev>
        <obi:Okres><oki:Kod>3701</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-544000.00 -1154000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500151">
        <obi:Kod>500151</obi:Kod>
        <obi:Nazev>Nová Ves</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-764000.00 -1124000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <!-- Two competing "Mezník" villages at ~18 km and ~24 km from Háj (-760000, -1120000) -->
      <vf:Obec gml:id="OB.500160">
        <obi:Kod>500160</obi:Kod>
        <obi:Nazev>Mezník</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-778000.00 -1120000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
      <vf:Obec gml:id="OB.500178">
        <obi:Kod>500178</obi:Kod>
        <obi:Nazev>Mezník</obi:Nazev>
        <obi:Okres><oki:Kod>3301</oki:Kod></obi:Okres>
        <obi:Geometrie><obi:DefinicniBod><gml:Point><gml:pos>-736000.00 -1120000.00</gml:pos></gml:Point></obi:DefinicniBod></obi:Geometrie>
      </vf:Obec>
    </vf:Obce>
    <vf:Momc>
      <vf:Momc gml:id="MC.500119">
        <mci:Kod>500119</mci:Kod>
        <mci:Nazev>Praha 4</mci:Nazev>
        <mci:Obec><obi:Kod>554782</obi:Kod></mci:Obec>
        <mci:Geometrie><mci:DefinicniBod><gml:Point><gml:pos>-742000.00 -1046500.00</gml:pos></gml:Point></mci:DefinicniBod></mci:Geometrie>
      </vf:Momc>
    </vf:Momc>
    <vf:CastiObci>
      <!-- Duplicate name of municipality Háj: should deduplicate into municipality entry -->
      <vf:CastObce gml:id="CO.10001">
        <coi:Kod>10001</coi:Kod>
        <coi:Nazev>Háj</coi:Nazev>
        <coi:Obec><obi:Kod>500011</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-760010.00 -1120010.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
      <!-- Part of Háj: Dolní Kout (also exists in Velké Město!) -->
      <vf:CastObce gml:id="CO.10002">
        <coi:Kod>10002</coi:Kod>
        <coi:Nazev>Dolní Kout</coi:Nazev>
        <coi:Obec><obi:Kod>500011</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-759000.00 -1121500.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
      <vf:CastObce gml:id="CO.10003">
        <coi:Kod>10003</coi:Kod>
        <coi:Nazev>Dolní Kout</coi:Nazev>
        <coi:Obec><obi:Kod>500097</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-551000.00 -1162000.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
      <!-- Part of Velké Město: Podhradí (unique part of a town) -->
      <vf:CastObce gml:id="CO.10004">
        <coi:Kod>10004</coi:Kod>
        <coi:Nazev>Podhradí</coi:Nazev>
        <coi:Obec><obi:Kod>500097</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-549200.00 -1159400.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
      <!-- Part of Velké Město: Paseka (competes with ZSJ Paseka inside Háj!) -->
      <vf:CastObce gml:id="CO.10005">
        <coi:Kod>10005</coi:Kod>
        <coi:Nazev>Paseka</coi:Nazev>
        <coi:Obec><obi:Kod>500097</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-553000.00 -1163000.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
      <!-- Part of Praha: Podolí -->
      <vf:CastObce gml:id="CO.10006">
        <coi:Kod>10006</coi:Kod>
        <coi:Nazev>Podolí</coi:Nazev>
        <coi:Obec><obi:Kod>554782</obi:Kod></coi:Obec>
        <coi:Geometrie><coi:DefinicniBod><gml:Point><gml:pos>-743300.00 -1046200.00</gml:pos></gml:Point></coi:DefinicniBod></coi:Geometrie>
      </vf:CastObce>
    </vf:CastiObci>
    <vf:KatastralniUzemi>
      <vf:KatastralniUzemi gml:id="KU.600011">
        <kui:Kod>600011</kui:Kod>
        <kui:Nazev>Háj</kui:Nazev>
        <kui:Obec><obi:Kod>500011</obi:Kod></kui:Obec>
      </vf:KatastralniUzemi>
    </vf:KatastralniUzemi>
    <vf:Zsj>
      <vf:Zsj gml:id="ZJ.20001">
        <zji:Kod>20001</zji:Kod>
        <zji:Nazev>Paseka</zji:Nazev>
        <zji:KatastralniUzemi><kui:Kod>600011</kui:Kod></zji:KatastralniUzemi>
        <zji:Geometrie><zji:DefinicniBod><gml:MultiPoint><gml:pointMembers><gml:Point><gml:pos>-758500.00 -1119000.00</gml:pos></gml:Point></gml:pointMembers></gml:MultiPoint></zji:DefinicniBod></zji:Geometrie>
      </vf:Zsj>
    </vf:Zsj>
  </vf:Data>
</vf:VymennyFormat>
"""


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_ruian_zip(tmp_path: Path) -> Path:
    zp = tmp_path / "20261130_ST_UZSZ.xml.zip"
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("20261130_ST_UZSZ.xml", SYNTHETIC_RUIAN_XML.encode("utf-8"))
    return zp


def _build_index(tmp_path: Path) -> Path:
    from engine.adapters.cz.ruian import CzRuianProvider

    zp = _make_ruian_zip(tmp_path)
    idx_dir = tmp_path / "place_index"
    prov = CzRuianProvider()
    meta = prov.build(index_path=prov.default_index_path(str(idx_dir)), source=str(zp))
    assert meta.data_date == "2026-11-30"
    assert meta.licence == "CC BY 4.0"
    assert "ČÚZK" in meta.attribution
    return idx_dir


def _build_workspace(tmp_path: Path, places: dict, events: dict | None = None, persons: dict | None = None) -> Path:
    ws = tmp_path / "ws"
    _write_json(ws / "project.json", {
        "schema_version": 1,
        "layout": "english",
        "countries": ["CZ"],
        "root_person_id": "p_jana",
    })
    _write_json(ws / "data" / "places.json", places)
    _write_json(ws / "data" / "persons" / "a.json", persons or {
        "p_jana": {"full_name": "Jana Nová", "given_name": "Jana", "surname": "Nová", "sex": "F"},
        "p_petr": {"full_name": "Petr Nový", "given_name": "Petr", "surname": "Nový", "sex": "M"},
    })
    _write_json(ws / "data" / "events" / "by-volume" / "all.json", events or {})
    _write_json(ws / "data" / "volumes.json", {})
    _write_json(ws / "data" / "records" / "all.json", {})
    return ws


def test_sjtsk_to_wgs84_accuracy():
    from engine.adapters.cz.ruian import sjtsk_to_wgs84

    # Prague Old Town reference (-743100, -1043300) -> ~50.0847 N, 14.4183 E
    lat, lon = sjtsk_to_wgs84(-743100.0, -1043300.0)
    assert 50.08 < lat < 50.09
    assert 14.41 < lon < 14.43

    # East Moravia reference (-515561.05, -1166540.03) -> ~49.2176 N, 17.7444 E
    lat2, lon2 = sjtsk_to_wgs84(-515561.05, -1166540.03)
    assert 49.21 < lat2 < 49.225
    assert 17.74 < lon2 < 17.75


def test_build_and_lookup_ruian_index_offline(tmp_path: Path):
    from engine.adapters.cz.ruian import CzRuianProvider
    from engine.core.place_index import get_place_index_provider

    idx_dir = _build_index(tmp_path)
    prov = get_place_index_provider("CZ")
    assert isinstance(prov, CzRuianProvider)
    idx_path = prov.default_index_path(str(idx_dir))
    assert prov.is_built(idx_path)

    st = prov.status(idx_path)
    assert st["built"] is True
    assert st["data_date"] == "2026-11-30"
    assert st["licence"] == "CC BY 4.0"
    assert st["municipality_count"] == 18
    assert st["size_bytes"] > 0

    # Same-name CastObce of municipality Háj was deduplicated; only one Háj exists
    haj = prov.lookup_by_name("Háj", index_path=idx_path)
    assert len(haj) == 1
    assert haj[0].code == "500011"
    assert haj[0].kind == "municipality"
    assert haj[0].district == "Modrá"
    assert haj[0].region == "Jižní kraj"

    # Case & diacritic folding
    assert len(prov.lookup_by_name("haj", index_path=idx_path)) == 1

    # Homonymous Lhota returns all 3 municipalities
    lhoty = prov.lookup_by_name("Lhota", index_path=idx_path)
    assert len(lhoty) == 3
    assert {c.district for c in lhoty} == {"Modrá", "Zelená", "Bílá"}

    # Settlement (ZSJ) Paseka inside Háj AND CastObce Paseka inside Velké Město are BOTH returned
    paseky = prov.lookup_by_name("Paseka", index_path=idx_path)
    assert len(paseky) == 2
    assert {c.municipality_code for c in paseky} == {"500011", "500097"}

    # Lookup by code
    by_code = prov.lookup_by_code("500020", index_path=idx_path)
    assert len(by_code) == 1
    assert by_code[0].name == "Lhota"
    assert by_code[0].district == "Modrá"


def test_same_name_villages_never_guess_and_disambiguate_by_signals(tmp_path: Path):
    from engine.adapters.cz.ruian import sjtsk_to_wgs84
    from engine.core.geocoder import geocode_places

    idx_dir = _build_index(tmp_path)
    haj_lat, haj_lon = sjtsk_to_wgs84(-760000.0, -1120000.0)
    vm_lat, vm_lon = sjtsk_to_wgs84(-550000.0, -1160000.0)

    places = {
        # Already geocoded anchor places (Háj in Modrá, Velké Město in Zelená)
        "pl_haj": {
            "name": "Háj", "country": "CZ", "lat": haj_lat, "lon": haj_lon,
            "admin_code": "500011", "jurisdictions": [],
        },
        "pl_velke_mesto": {
            "name": "Velké Město", "country": "CZ", "lat": vm_lat, "lon": vm_lon,
            "admin_code": "500097", "jurisdictions": [],
        },
        # 1. Ambiguous Lhota with NO disambiguator -> MUST stay ambiguous, never guess, never call Nominatim!
        "pl_lhota_unclear": {
            "name": "Lhota", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # 2. Disambiguated by explicit district field ("okres Modrá")
        "pl_lhota_district": {
            "name": "Lhota", "country": "CZ", "district": "okres Modrá",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 3. Disambiguated by parenthetical qualifier in name
        "pl_lhota_paren": {
            "name": "Lhota (okres Zelená)", "country": "CZ",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 4. Disambiguated by existing admin_code (fills coords, keeps admin_code)
        "pl_lhota_code": {
            "name": "Lhota", "country": "CZ", "admin_code": "500046",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 5. Disambiguated by parish jurisdiction (Dolní Kout -> parish Háj)
        "pl_dolni_kout_parish": {
            "name": "Dolní Kout", "country": "CZ", "lat": None, "lon": None,
            "jurisdictions": [{"kind": "parish", "name": "Háj", "seat_place_id": "pl_haj"}],
        },
        # 6. Disambiguated by parent_place_id (Paseka inside Háj, not Paseka inside Velké Město)
        "pl_paseka_parent": {
            "name": "Paseka", "country": "CZ", "parent_place_id": "pl_haj",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 7. Parent mismatch rejected: Ztracenka with parent Háj must NOT match Ztracenka in Zelená 200 km away!
        "pl_ztracenka_bad_parent": {
            "name": "Ztracenka", "country": "CZ", "parent_place_id": "pl_haj",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 8. District mismatch rejected even for a unique name: Jediná only exists in Modrá, NOT Zelená!
        "pl_jedina_bad_district": {
            "name": "Jediná", "country": "CZ", "district": "okres Zelená",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # 9. Disambiguated by neighbouring places of the SAME person (p_jana lives in Háj and Březina)
        "pl_brezina_person": {
            "name": "Březina", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # 10. Ambiguous even WITH person links when the same person visited near BOTH candidates!
        "pl_brezina_both": {
            "name": "Březina", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
    }
    events = {
        "ev_1": {
            "kind": "birth", "status": "accepted", "place_id": "pl_haj",
            "participants": [{"person_id": "p_jana", "role": "principal"}],
        },
        "ev_2": {
            "kind": "marriage", "status": "accepted", "place_id": "pl_brezina_person",
            "participants": [{"person_id": "p_jana", "role": "principal"}],
        },
        "ev_3": {
            "kind": "birth", "status": "accepted", "place_id": "pl_haj",
            "participants": [{"person_id": "p_petr", "role": "principal"}],
        },
        "ev_4": {
            "kind": "residence", "status": "accepted", "place_id": "pl_velke_mesto",
            "participants": [{"person_id": "p_petr", "role": "principal"}],
        },
        "ev_5": {
            "kind": "death", "status": "accepted", "place_id": "pl_brezina_both",
            "participants": [{"person_id": "p_petr", "role": "principal"}],
        },
    }
    ws = _build_workspace(tmp_path, places, events=events)

    nominatim_calls = []

    def fail_if_called(url: str):
        nominatim_calls.append(url)
        return [{"lat": "49.000", "lon": "15.000", "display_name": "Should not be used"}]

    res = geocode_places(
        str(ws),
        country="CZ",
        dry_run=False,
        delay_sec=0.0,
        fetcher=fail_if_called,
        index_dir=str(idx_dir),
    )

    # Nominatim must NOT be called for ambiguous or mismatched places!
    assert nominatim_calls == []

    by_id = {u["place_id"]: u for u in res["updated"]}
    ambig_by_id = {a["place_id"]: a for a in res["ambiguous"]}
    unm_by_id = {u["place_id"]: u for u in res["unmatched"]}

    # Unclear Lhota -> ambiguous with 3 candidates, untouched
    assert "pl_lhota_unclear" in ambig_by_id
    assert len(ambig_by_id["pl_lhota_unclear"]["candidates"]) == 3
    assert "pl_lhota_unclear" not in by_id

    # District disambiguation
    assert by_id["pl_lhota_district"]["admin_code"] == "500020"
    assert by_id["pl_lhota_district"]["method"] == "district"

    # Parenthetical district disambiguation
    assert by_id["pl_lhota_paren"]["admin_code"] == "500038"
    assert by_id["pl_lhota_paren"]["method"] == "district"

    # Existing code disambiguation
    assert by_id["pl_lhota_code"]["admin_code"] == "500046"
    assert by_id["pl_lhota_code"]["method"] == "existing_code"

    # Parish disambiguation -> Dolní Kout in Háj (500011)
    assert by_id["pl_dolni_kout_parish"]["admin_code"] == "500011"
    assert by_id["pl_dolni_kout_parish"]["method"] == "parish"

    # Parent disambiguation -> Paseka in Háj (500011)
    assert by_id["pl_paseka_parent"]["admin_code"] == "500011"
    assert by_id["pl_paseka_parent"]["method"] == "parent_place"

    # Parent mismatch & district mismatch rejected
    assert "pl_ztracenka_bad_parent" in unm_by_id
    assert unm_by_id["pl_ztracenka_bad_parent"]["reason"] == "parent_mismatch"
    assert "pl_jedina_bad_district" in unm_by_id
    assert unm_by_id["pl_jedina_bad_district"]["reason"] == "district_mismatch"

    # Same-person neighbour disambiguation -> Březina in Modrá (500054)
    assert by_id["pl_brezina_person"]["admin_code"] == "500054"
    assert by_id["pl_brezina_person"]["method"] == "same_person_neighbors"

    # Person visited near BOTH candidates -> stays ambiguous!
    assert "pl_brezina_both" in ambig_by_id
    assert "pl_brezina_both" not in by_id

    # Verify places.json on disk kept unclear/mismatched places untouched
    saved = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
    assert saved["pl_lhota_unclear"]["lat"] is None
    assert saved["pl_brezina_both"]["lat"] is None
    assert saved["pl_ztracenka_bad_parent"]["lat"] is None
    assert saved["pl_jedina_bad_district"]["lat"] is None
    assert saved["pl_lhota_district"]["admin_code"] == "500020"


def test_never_overwrites_hand_set_coords_or_codes_and_fills_missing_code(tmp_path: Path):
    from engine.adapters.cz.ruian import sjtsk_to_wgs84
    from engine.core.geocoder import geocode_places

    idx_dir = _build_index(tmp_path)
    jed_lat, jed_lon = sjtsk_to_wgs84(-755000.0, -1125000.0)
    # Slightly offset hand-set coordinates (within 1 km of RÚIAN Jediná)
    hand_lat = round(jed_lat + 0.002, 6)
    hand_lon = round(jed_lon - 0.002, 6)

    places = {
        # Has hand-set coords, missing admin_code -> fills admin_code, preserves exact hand-set coords!
        "pl_jedina_hand_coords": {
            "name": "Jediná", "country": "CZ", "lat": hand_lat, "lon": hand_lon, "jurisdictions": [],
        },
        # Has hand-set coords FAR away (100+ km) -> coord_mismatch, neither coords nor code touched!
        "pl_jedina_far_coords": {
            "name": "Jediná", "country": "CZ", "lat": 50.500000, "lon": 15.500000, "jurisdictions": [],
        },
        # Has BOTH hand-set coords and hand-set admin_code -> skipped_existing, never overwritten!
        "pl_jedina_both_hand": {
            "name": "Jediná", "country": "CZ", "lat": hand_lat, "lon": hand_lon,
            "admin_code": "999999", "jurisdictions": [],
        },
    }
    ws = _build_workspace(tmp_path, places)

    res = geocode_places(str(ws), country="CZ", dry_run=False, offline_only=True, index_dir=str(idx_dir))
    assert res["codes_added"] == 1
    assert res["coords_added"] == 0
    assert res["skipped_existing"] == 1

    saved = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
    assert saved["pl_jedina_hand_coords"]["lat"] == hand_lat
    assert saved["pl_jedina_hand_coords"]["lon"] == hand_lon
    assert saved["pl_jedina_hand_coords"]["admin_code"] == "500071"

    assert saved["pl_jedina_far_coords"]["lat"] == 50.5
    assert saved["pl_jedina_far_coords"].get("admin_code") is None

    assert saved["pl_jedina_both_hand"]["lat"] == hand_lat
    assert saved["pl_jedina_both_hand"]["admin_code"] == "999999"


def test_aliases_town_parts_vanished_uncertain_and_nominatim_fallback(tmp_path: Path):
    from engine.core.geocoder import geocode_places

    idx_dir = _build_index(tmp_path)
    places = {
        # Historical German name resolved via alias
        "pl_altdorf": {
            "name": "Altdorf", "country": "CZ", "aliases": ["Stará Ves"],
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # Part of a town -> gets part's coords and parent municipality's admin_code
        "pl_podhradi": {
            "name": "Podhradí", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # Prague city part notation "Praha 4 - Podolí"
        "pl_praha_podoli": {
            "name": "Praha 4 - Podolí", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # Vanished village (not in RÚIAN) -> falls back to Nominatim when offline_only=False
        "pl_zanikla": {
            "name": "Zaniklá Osada", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # Uncertain reading with (?) -> skipped, never guessed or sent to Nominatim
        "pl_nejista": {
            "name": "Jediná (?)", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # Parish placeholder name -> skipped, never gets municipality admin_code
        "pl_farnost": {
            "name": "Farnost Háj", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
    }
    ws = _build_workspace(tmp_path, places)

    # First: offline-only dry-run makes zero network calls
    called = []
    dry = geocode_places(
        str(ws), country="CZ", dry_run=True, offline_only=True,
        fetcher=lambda u: called.append(u) or [], index_dir=str(idx_dir),
    )
    assert called == []
    assert dry["dry_run"] is True
    dry_by_id = {u["place_id"]: u for u in dry["updated"]}
    assert dry_by_id["pl_altdorf"]["admin_code"] == "500089"
    assert dry_by_id["pl_altdorf"]["matched_via"] == "alias: Stará Ves"
    assert dry_by_id["pl_podhradi"]["admin_code"] == "500097"
    assert dry_by_id["pl_praha_podoli"]["admin_code"] == "554782"
    unm = {u["place_id"]: u for u in dry["unmatched"]}
    assert unm["pl_zanikla"]["reason"] == "not_in_index"
    assert unm["pl_nejista"]["reason"] == "uncertain_name"
    assert unm["pl_farnost"]["reason"] == "jurisdiction_name"

    # Dry-run must NOT touch places.json
    assert json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))["pl_altdorf"]["lat"] is None

    # Now with Nominatim fallback enabled: ONLY pl_zanikla hits Nominatim
    def fake_nom(url: str):
        called.append(url)
        if "Zanikl" in url:
            return [{"lat": "49.111", "lon": "14.222", "display_name": "Zaniklá Osada, Česko"}]
        return []

    res = geocode_places(
        str(ws), country="CZ", dry_run=False, offline_only=False, delay_sec=0.0,
        fetcher=fake_nom, index_dir=str(idx_dir),
    )
    assert len(called) == 1 and "Zanikl" in called[0]
    by_id = {u["place_id"]: u for u in res["updated"]}
    assert by_id["pl_zanikla"]["provider"] == "cz-nominatim"
    assert by_id["pl_zanikla"]["lat"] == pytest.approx(49.111)


def test_cli_spatial_index_and_geocode_table(tmp_path: Path):
    zp = _make_ruian_zip(tmp_path)
    idx_dir = tmp_path / "idx"
    places = {
        "pl_jedina": {
            "name": "Jediná", "country": "CZ", "lat": None, "lon": None,
            "jurisdictions": [{"kind": "parish", "name": "Háj", "volume_ids": ["9999"]}],
        },
        "pl_lhota": {"name": "Lhota", "country": "CZ", "lat": None, "lon": None, "jurisdictions": []},
        "pl_zanikla": {"name": "Zaniklá Osada", "country": "CZ", "lat": None, "lon": None, "jurisdictions": []},
    }
    ws = _build_workspace(tmp_path, places)
    env = dict(os.environ, PYTHONPATH=str(ROOT))

    # 1. Status before build
    p_st0 = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "index", "status", "--country", "CZ", "--index-dir", str(idx_dir), "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_st0.returncode == 0, p_st0.stderr
    assert json.loads(p_st0.stdout)["CZ"]["built"] is False

    # 2. Build from local ZIP
    p_upd = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "index", "update", "--country", "CZ", "--source", str(zp), "--index-dir", str(idx_dir), "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_upd.returncode == 0, p_upd.stderr
    meta = json.loads(p_upd.stdout)
    assert meta["data_date"] == "2026-11-30"
    assert meta["licence"] == "CC BY 4.0"

    # 3. Dry-run table output (default non-JSON mode)
    p_dry = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "geocode", "--country", "CZ", "--dry-run", "--offline-only", "--index-dir", str(idx_dir)],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_dry.returncode == 0, p_dry.stderr
    assert "Jediná" in p_dry.stdout
    assert "500071" in p_dry.stdout
    assert "Lhota" in p_dry.stdout
    assert "Ambiguous" in p_dry.stdout or "ambiguous" in p_dry.stdout.lower()
    assert "Zaniklá Osada" in p_dry.stdout
    assert "CC BY 4.0" in p_dry.stdout
    # Dry-run leaves file untouched
    assert json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))["pl_jedina"]["lat"] is None

    # 4. Apply (writes through engine canonical path + syncs SQLite)
    p_app = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "geocode", "--country", "CZ", "--offline-only", "--index-dir", str(idx_dir), "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_app.returncode == 0, p_app.stderr
    out = json.loads(p_app.stdout)
    assert out["updated_count"] == 1
    assert out["ambiguous_count"] == 1
    assert out["unmatched_count"] == 1

    # Verify SQLite was synced with the new admin_code and coordinates
    from engine.core.db import connect_db, default_db_path

    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        row = con.execute("SELECT admin_code, lat, lon FROM places WHERE id='pl_jedina'").fetchone()
        assert row["admin_code"] == "500071"
        assert row["lat"] is not None and row["lon"] is not None
        row_lh = con.execute("SELECT admin_code, lat FROM places WHERE id='pl_lhota'").fetchone()
        assert row_lh["admin_code"] is None and row_lh["lat"] is None
    finally:
        con.close()

    # 5. Clear removes the cached index cleanly
    p_clr = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "index", "clear", "--country", "CZ", "--index-dir", str(idx_dir), "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_clr.returncode == 0, p_clr.stderr
    assert json.loads(p_clr.stdout)["removed"] is True
    p_st1 = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "engine", "--root", str(ws),
         "spatial", "index", "status", "--country", "CZ", "--index-dir", str(idx_dir), "--json"],
        capture_output=True, text=True, env=env, cwd=str(ROOT),
    )
    assert p_st1.returncode == 0, p_st1.stderr
    assert json.loads(p_st1.stdout)["CZ"]["built"] is False


def test_diacritic_exact_preference_extra_region_and_multi_genitive(tmp_path: Path):
    from engine.core.geocoder import geocode_places

    idx_dir = _build_index(tmp_path)
    places = {
        # Exact diacritic match "Krusice" must not be made ambiguous by "Krušice"
        "pl_krusice": {
            "name": "Krusice", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # District stored under extra.region (canonical schema extension)
        "pl_lhota_extra": {
            "name": "Lhota", "country": "CZ", "extra": {"region": "okres Modrá"},
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # Proximity alias using a semicolon-separated RÚIAN Pad2 genitive ("Městečka; Městečku")
        "pl_nova_ves_near": {
            "name": "Nová Ves", "country": "CZ", "aliases": ["Nová Ves u Městečka"],
            "lat": None, "lon": None, "jurisdictions": [],
        },
    }
    ws = _build_workspace(tmp_path, places)
    res = geocode_places(str(ws), country="CZ", dry_run=True, offline_only=True, index_dir=str(idx_dir))
    by_id = {u["place_id"]: u for u in res["updated"]}

    assert by_id["pl_krusice"]["admin_code"] == "500119"
    assert by_id["pl_krusice"]["matched_name"] == "Krusice"

    assert by_id["pl_lhota_extra"]["admin_code"] == "500020"
    assert by_id["pl_lhota_extra"]["method"] == "district"

    assert by_id["pl_nova_ves_near"]["admin_code"] == "500143"
    assert by_id["pl_nova_ves_near"]["method"] == "qualifier_proximity"


def test_review_fixes_conflicting_qualifiers_sources_uri_and_parish_seat(tmp_path: Path):
    from engine.adapters.cz.ruian import CzRuianProvider, sjtsk_to_wgs84
    from engine.core.geocoder import geocode_places

    # I4: SQLite path containing special URI characters ('#', '%', space)
    special_dir = tmp_path / "idx #1 %20"
    zp = _make_ruian_zip(tmp_path)
    prov = CzRuianProvider()
    idx_path = prov.default_index_path(str(special_dir))
    prov.build(index_path=idx_path, source=str(zp))
    assert prov.status(idx_path)["built"] is True
    assert len(prov.lookup_by_name("Háj", index_path=idx_path)) == 1

    # I2: missing local --source must raise FileNotFoundError (no network fallback)
    called = []
    with pytest.raises(FileNotFoundError):
        prov.build(
            index_path=idx_path,
            source=str(tmp_path / "does_not_exist.xml.zip"),
            fetcher=lambda u: called.append(u) or b"",
        )
    assert called == []

    # I2: empty/malformed XML must raise ValueError and NOT overwrite valid existing index
    empty_xml = tmp_path / "empty.xml"
    empty_xml.write_text("<vf:VymennyFormat xmlns:vf='urn:cz:isvs:ruian:schemas:VymennyFormatTypy:v1'/>", encoding="utf-8")
    with pytest.raises(ValueError):
        prov.build(index_path=idx_path, source=str(empty_xml))
    assert prov.status(idx_path)["municipality_count"] == 18

    # M2: empty 0-byte or corrupt SQLite file reports built=False instead of crashing
    corrupt_path = tmp_path / "empty.sqlite"
    corrupt_path.write_bytes(b"")
    assert prov.status(str(corrupt_path))["built"] is False
    corrupt_path.write_bytes(b"not a sqlite db")
    assert prov.status(str(corrupt_path))["built"] is False

    # I1, I3, I5, M3, M4: disambiguation edge cases
    haj_lat, haj_lon = sjtsk_to_wgs84(-760000.0, -1120000.0)
    vm_lat, vm_lon = sjtsk_to_wgs84(-550000.0, -1160000.0)
    places = {
        "pl_haj": {
            "name": "Háj", "aliases": ["Haj"], "country": "CZ",
            "lat": haj_lat, "lon": haj_lon, "admin_code": "500011", "jurisdictions": [],
        },
        "pl_far_seat": {
            "name": "Velké Město", "country": "CZ",
            "lat": vm_lat, "lon": vm_lon, "admin_code": "500097", "jurisdictions": [],
        },
        # I1a: unique name paired with a distant "u <anchor>" must NOT falsely match as unique_name
        "pl_jedina_far_near": {
            "name": "Jediná u Městečka", "country": "CZ", "lat": None, "lon": None, "jurisdictions": [],
        },
        # I1b: contradictory district and region must reject instead of matching on district alone
        "pl_lhota_conflict": {
            "name": "Lhota", "country": "CZ", "district": "okres Modrá", "region": "Východní kraj",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # I1c: conflicting parent_place_id and district must reject
        "pl_paseka_conflict": {
            "name": "Paseka", "country": "CZ", "parent_place_id": "pl_haj", "district": "okres Zelená",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # I3: accented "historický okres Háj" must parse and disambiguate Lhota to Modrá (near Háj)
        "pl_lhota_hist_accented": {
            "name": "Lhota (historický okres Háj)", "country": "CZ",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # I5: parish name "Háj" with seat_place_id pointing 200 km away (Velké Město) must pick the near one, NOT Háj!
        "pl_dolni_kout_far_seat": {
            "name": "Dolní Kout", "country": "CZ", "lat": None, "lon": None,
            "jurisdictions": [{"kind": "parish", "name": "Háj", "seat_place_id": "pl_far_seat"}],
        },
        # M3: whitespace-only admin_code must be populated cleanly and counted accurately
        "pl_stara_ves_ws_code": {
            "name": "Stará Ves", "country": "Česko", "admin_code": "   ",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # I1-delta: narrow 18 km vs 24 km proximity margin (< 30 km) must stay ambiguous, never guess!
        "pl_meznik_narrow_margin": {
            "name": "Mezník (u Háj)", "country": "CZ",
            "lat": None, "lon": None, "jurisdictions": [],
        },
        # I1: "X u <unknown>" where anchor cannot be resolved must NOT fall through to unique_name!
        "pl_jedina_unknown_anchor": {
            "name": "Jediná u Neexistujícího", "country": "CZ",
            "lat": None, "lon": None, "jurisdictions": [],
        },
    }
    ws = _build_workspace(tmp_path, places)
    # M4: legacy data/fary.json should also provide parish hints
    _write_json(ws / "data" / "fary.json", {"Březina": {"farnost": "Háj"}})
    pl_path = ws / "data" / "places.json"
    pl_all = json.loads(pl_path.read_text(encoding="utf-8"))
    pl_all["pl_brezina_fary"] = {"name": "Březina", "country": "CZ", "lat": None, "lon": None, "jurisdictions": []}
    _write_json(pl_path, pl_all)

    res = geocode_places(str(ws), country="CZ", dry_run=False, offline_only=True, index_dir=str(special_dir))
    by_id = {u["place_id"]: u for u in res["updated"]}
    unm_by_id = {u["place_id"]: u for u in res["unmatched"]}

    # I1 assertions
    assert "pl_jedina_far_near" in unm_by_id
    assert unm_by_id["pl_jedina_far_near"]["reason"] == "proximity_mismatch"
    assert "pl_lhota_conflict" in unm_by_id
    assert unm_by_id["pl_lhota_conflict"]["reason"] == "district_mismatch"
    assert "pl_paseka_conflict" in unm_by_id
    assert unm_by_id["pl_paseka_conflict"]["reason"] == "district_mismatch"

    # I3 assertion (also tests M4 duplicate self-alias on pl_haj!)
    assert by_id["pl_lhota_hist_accented"]["admin_code"] == "500020"
    assert by_id["pl_lhota_hist_accented"]["method"] == "qualifier_proximity"

    # I5 assertion: Dolní Kout in Velké Město (500097) near seat_place_id, NOT Háj (500011)
    assert by_id["pl_dolni_kout_far_seat"]["admin_code"] == "500097"
    assert by_id["pl_dolni_kout_far_seat"]["method"] == "parish"

    # M4 legacy fary.json assertion
    assert by_id["pl_brezina_fary"]["admin_code"] == "500054"
    assert by_id["pl_brezina_fary"]["method"] == "parish"

    # M3 assertion: whitespace admin_code actually written to places.json
    saved = json.loads(pl_path.read_text(encoding="utf-8"))
    assert saved["pl_stara_ves_ws_code"]["admin_code"] == "500089"

    # I1-delta assertions: narrow 18 km vs 24 km margin stays ambiguous, unverified anchor stays unmatched
    ambig_by_id = {a["place_id"]: a for a in res["ambiguous"]}
    assert "pl_meznik_narrow_margin" in ambig_by_id
    assert len(ambig_by_id["pl_meznik_narrow_margin"]["candidates"]) == 2
    assert "pl_meznik_narrow_margin" not in by_id
    assert unm_by_id["pl_jedina_unknown_anchor"]["reason"] == "proximity_unverified"
