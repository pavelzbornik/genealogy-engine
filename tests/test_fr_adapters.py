"""Tests for French genealogy adapters (engine/adapters/fr/) and workspace scaffolding (engine init)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.fr import (
    build_image_url,
    census_years,
    diff_geneanet_gedcom,
    format_diff_markdown,
    francearchives_search_url,
    generate_mairie_letter,
    legal_access_status,
    manifest_to_volume_entry,
    match_td_entries,
    memoire_des_hommes_url,
    military_class_year,
    normalize_fr_surname,
    parse_francearchives_results,
    parse_gedcom_file,
    parse_manifest,
    tables_decennales_windows,
)
from engine.core.audit import run_audit
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.scaffold import init_workspace
from engine.core.writer import apply_record_bundle


def test_iiif_v2_and_v3_manifest_parsing():
    v2 = {
        "@id": "https://archives.example.fr/iiif/reg42/manifest.json",
        "label": "Lyon - Naissances 1850",
        "attribution": "Archives du Rhone",
        "sequences": [{
            "canvases": [{
                "label": "Vue 1",
                "width": 2000,
                "height": 3000,
                "images": [{
                    "resource": {
                        "@id": "https://archives.example.fr/img/1/full/full/0/default.jpg",
                        "service": {"@id": "https://archives.example.fr/img/1"},
                    }
                }],
            }]
        }],
    }
    m2 = parse_manifest(v2)
    assert m2.api_version == 2
    assert len(m2.canvases) == 1
    assert build_image_url(m2.canvases[0].image_service_url, api_version=2) == (
        "https://archives.example.fr/img/1/full/full/0/default.jpg"
    )
    vol = manifest_to_volume_entry(m2, "ad69_lyon_n_1850", archive="AD Rhone")
    assert vol["scan_count"] == 1
    assert vol["iiif_manifest_url"] == "https://archives.example.fr/iiif/reg42/manifest.json"

    v3 = {
        "id": "https://archives.example.fr/iiif3/reg99/manifest",
        "label": {"fr": ["Bordeaux - Mariages An VII"]},
        "items": [{
            "label": {"fr": ["Page 1"]},
            "items": [{
                "items": [{
                    "body": {
                        "id": "https://archives.example.fr/iiif3/p1/full/max/0/default.jpg",
                        "service": [{"id": "https://archives.example.fr/iiif3/p1", "type": "ImageService3"}],
                    }
                }]
            }],
        }],
    }
    m3 = parse_manifest(v3)
    assert m3.api_version == 3
    assert m3.title == "Bordeaux - Mariages An VII"
    assert build_image_url(m3.canvases[0].image_service_url, size="full", api_version=3).endswith("/full/max/0/default.jpg")


def test_tables_decennales_and_census_windows():
    wins = tables_decennales_windows(1798, 1815)
    labels = [w["label"] for w in wins]
    assert "1792-1802 (An I-X)" in labels
    assert "1802-1812" in labels
    assert "1813-1822" in labels

    # 1871 shifted to 1872, 1916 skipped
    cy = census_years(1866, 1922)
    assert 1871 not in cy and 1872 in cy
    assert 1916 not in cy and 1921 in cy

    assert normalize_fr_surname("de la Fontaine") == "fontaine"
    assert normalize_fr_surname("D'Artagnan") == "artagnan"

    rows = [
        {"surname": "de la Fontaine", "given_name": "Jean Baptiste", "date": "14 Nivose An VII", "kind": "birth"},
        {"surname": "Dupont", "given_name": "Marie", "date": "12 mai 1852", "kind": "marriage"},
    ]
    hits = match_td_entries(rows, surname="Fontaine", given_name="Jean", year_min=1798, year_max=1800)
    assert len(hits) == 1
    assert hits[0]["parsed_date"]["iso"] == "1799-01-03"
    assert hits[0]["parsed_date"]["orig_calendar"] == "republican"


def test_francearchives_and_military_class():
    url = francearchives_search_url("Jean Dupont", departement="AD69", date_from=1880, date_to=1920)
    assert "francearchives.gouv.fr" in url and "AD69" in url
    mdh = memoire_des_hommes_url("Dupont", given_name="Jean", birth_year=1895, birth_dept="69")
    assert "memoiredeshommes" in mdh and "1895" in mdh

    mil = military_class_year(1896)
    assert mil["classe"] == 1916
    assert mil["ww1_eligible"] is True

    parsed = parse_francearchives_results({
        "results": [{"title": "Registre matricule 1916", "publisher": "AD Rhone", "url": "/fr/findingaid/123"}]
    })
    assert parsed[0]["url"] == "https://francearchives.gouv.fr/fr/findingaid/123"


def test_mairie_access_rules_and_letter():
    assert legal_access_status("death", 2020, reference_year=2026)["public_access"] is True
    assert legal_access_status("birth", 1960, reference_year=2026)["public_access"] is False
    assert legal_access_status("birth", 1940, reference_year=2026)["public_access"] is True

    letter = generate_mairie_letter(
        commune="Lyon",
        departement="Rhone (69)",
        kind="birth",
        full_name="Jean Dupont",
        date_text="14 Nivose An VII",
        parents="Pierre Dupont et Marie Martin",
        requester_name="Claire Martin",
        reference_year=2026,
    )
    assert "1799-01-03" in letter["body"]
    assert "Code du patrimoine" in letter["body"]
    assert letter["access"]["public_access"] is True


def test_scaffold_fr_workspace_and_geneanet_diff(tmp_path: Path):
    ws = tmp_path / "famille-dupont"
    res = init_workspace(
        str(ws),
        project_id="famille-dupont",
        name="Famille Dupont",
        locale="fr",
        root_name="Jean Dupont",
        root_sex="M",
        root_birth_year=1890,
    )
    assert res["locale"] == "fr"
    assert (ws / "project.json").is_file()
    cfg = json.loads((ws / "project.json").read_text(encoding="utf-8"))
    assert cfg["url_policy"]["ancestor_prefix"] == "/personne/"

    # Verify audit passes cleanly on freshly scaffolded workspace
    db_path = default_db_path(str(ws))
    con = connect_db(db_path, read_only=True)
    try:
        rep = run_audit(con, root=str(ws), sections=["links", "graph"])
        assert rep["summary"]["error"] == 0
    finally:
        con.close()

    # Create a local Geneanet GEDCOM export with 1 matched person + 1 discrepancy + 1 new father candidate
    ged = tmp_path / "geneanet_export.ged"
    ged.write_text(
        "\n".join([
            "0 HEAD",
            "1 CHAR UTF-8",
            "0 @I10@ INDI",
            "1 NAME Jean /Dupont/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 14 MAY 1891",
            "2 PLAC Lyon, Rhone, France",
            "1 DEAT",
            "2 DATE 1962",
            "1 FAMC @F1@",
            "0 @I11@ INDI",
            "1 NAME Pierre /Dupont/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE @#DFRENCH R@ 14 NIVO 7",
            "1 FAMS @F1@",
            "0 @F1@ FAM",
            "1 HUSB @I11@",
            "1 CHIL @I10@",
            "0 TRLR",
        ]),
        encoding="utf-8",
    )
    parsed = parse_gedcom_file(str(ged))
    assert parsed["individuals"]["I11"]["birth"]["date"]["iso"] == "1799-01-03"

    diff = diff_geneanet_gedcom(str(ged), db_path)
    assert diff["matched_count"] == 1
    assert len(diff["matched_discrepancies"]) == 1
    assert diff["matched_discrepancies"][0]["discrepancies"][0]["geneanet"] == 1891
    assert len(diff["matched_enrichments"]) == 1
    assert len(diff["new_candidates"]) == 1
    assert diff["new_candidates"][0]["name"] == "Pierre Dupont"
    md = format_diff_markdown(diff)
    assert "People in the GEDCOM" in md and "Matched with this workspace" in md
    assert not re.search("[ěščřžůťďň]", md), "the report is in English"
    assert "Pierre Dupont" in md


def test_fr_geocoder_and_fr_census_coverage(tmp_path: Path):
    from engine.adapters.fr import geocode_french_places
    from engine.core.coverage import build_coverage
    from engine.core.storage import CanonicalStore, write_json_atomic

    ws = tmp_path / "fr_geo"
    init_workspace(
        str(ws),
        project_id="fr-geo",
        name="Famille Geo",
        locale="fr",
        root_name="Jean Martin",
        root_sex="M",
        root_birth_year=1884,
        build_db=False,
    )
    store = CanonicalStore(str(ws))
    write_json_atomic(store.places_path(), {
        "pl_goncelin": {"id": "pl_goncelin", "name": "Goncelin", "country": "FR", "admin_code": "38181", "lat": None, "lon": None}
    })
    sync_db(str(ws), default_db_path(str(ws)), force=True)

    def fake_fetcher(url: str):
        assert "38181" in url
        return {"nom": "Goncelin", "codeDepartement": "38", "centre": {"coordinates": [5.9786, 45.3435]}}

    res = geocode_french_places(str(ws), delay_sec=0, fetcher=fake_fetcher)
    assert res["updated_count"] == 1
    places = json.loads((ws / "data" / "places.json").read_text(encoding="utf-8"))
    assert abs(places["pl_goncelin"]["lat"] - 45.3435) < 1e-4
    assert abs(places["pl_goncelin"]["lon"] - 5.9786) < 1e-4

    # Coverage on FR workspace must use French 5-year census years (1886, 1891, ...), not Czech 1890
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        cov = build_coverage(con, root=str(ws))
        missing_yrs = [yr for yr, _ in cov["queue"][0]["scitani_chybi"]]
        assert 1886 in missing_yrs and 1891 in missing_yrs
        assert 1890 not in missing_yrs
    finally:
        con.close()


def test_arko_viewer_url_views_js_and_collect(tmp_path: Path):
    from engine.adapters.fr.arko import (
        arko_downloader_js,
        collect_arko_downloads,
        parse_arko_viewer_url,
        parse_view_ranges,
    )
    import pytest

    url = (
        "https://archivesenligne1.archives-isere.fr/etat-civil-et-registres-paroissiaux-5"
        "#/_recherche-api/visionneuse-infos/arko_default_68495321cfc3a/arko_fiche_685d3b298e62d"
        "/arko_default_68495562d31a4/image/92979"
    )
    parsed = parse_arko_viewer_url(url)
    assert parsed["origin"] == "https://archivesenligne1.archives-isere.fr"
    assert parsed["image_id"] == 92979
    assert parsed["infos_path"] == (
        "/_recherche-api/visionneuse-infos/arko_default_68495321cfc3a/arko_fiche_685d3b298e62d"
        "/arko_default_68495562d31a4/image/92979"
    )
    with pytest.raises(ValueError):
        parse_arko_viewer_url("https://example.org/no-viewer-here")

    assert parse_view_ranges("97-99, 110,98") == [97, 98, 99, 110]
    with pytest.raises(ValueError):
        parse_view_ranges("0-2")

    js = arko_downloader_js(url, [97, 98], "lt1", delay_sec=1.0)
    assert parsed["infos_path"] in js
    with pytest.raises(ValueError):
        arko_downloader_js(url, list(range(1, 22)), "lt1")
    assert "3000" in js  # the delay never drops below 3 s between views
    assert '"prefix": "lt1"' in js and "-vue-" in js and "/full/full/0/default.jpg" in js

    downloads = tmp_path / "dl"
    downloads.mkdir()
    (downloads / "opaque-a").write_bytes(b"old")
    (downloads / "opaque-b").write_bytes(b"b" * 22)
    (downloads / "opaque-c").write_bytes(b"new")
    listing = [
        {"fileName": "lt1-vue-97.jpg", "path": str(downloads / "opaque-a"), "completedAt": "2026-12-05T15:00:00Z"},
        {"fileName": "lt1-vue-98.jpg", "path": str(downloads / "opaque-b"), "completedAt": "2026-12-05T15:00:04Z"},
        {"fileName": "lt1-vue-97.jpg", "path": str(downloads / "opaque-c"), "completedAt": "2026-12-05T15:10:00Z"},
        {"fileName": "other-vue-99.jpg", "path": str(downloads / "opaque-b"), "completedAt": "2026-12-05T15:00:08Z"},
        {"fileName": "lt1-vue-100.jpg", "path": str(downloads / "gone"), "completedAt": "2026-12-05T15:00:09Z"},
    ]
    dest = tmp_path / "scans"
    res = collect_arko_downloads(listing, dest, "lt1", [97, 98, 99, 100])
    assert res == {"copied": [97, 98], "missing": [99, 100]}
    assert (dest / "vue-97.jpg").read_bytes() == b"new"  # the latest download of a name wins
    assert (dest / "vue-98.jpg").read_bytes() == b"b" * 22
    assert (downloads / "opaque-a").exists()  # nothing is deleted
    mixed = [listing[0], {"fileName": "lt1-vue-97.jpg", "path": str(downloads / "opaque-c")}]
    collect_arko_downloads(mixed, dest, "lt1", [97])
    assert (dest / "vue-97.jpg").read_bytes() == b"new"  # without timestamps, list order decides


def test_arko_js_guards():
    from engine.adapters.fr.arko import arko_downloader_js

    js = arko_downloader_js("https://x.fr/#/_recherche-api/visionneuse-infos/a/b/c/image/1", [1], "p")
    assert "already running" in js and "revokeObjectURL" in js and "blocked" in js


def test_arko_batches_respect_brake_stop_and_hourly_cap(tmp_path: Path, monkeypatch):
    from engine.adapters.common import brake
    from engine.adapters.fr import arko
    import pytest

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    host = "archivesenligne1.archives-isere.fr"
    assert brake._site_group(host)[0] == "arkotheque"
    now = 1_000_000.0
    arko.reserve_batch(host, 20, now=now)
    with pytest.raises(ValueError, match="pause"):
        arko.reserve_batch(host, 20, now=now + 60)
    arko.reserve_batch(host, 10, now=now + brake.browser_limits(host)[1])
    with pytest.raises(ValueError, match="hour"):
        arko.reserve_batch(host, 1, now=now + 2 * brake.browser_limits(host)[1])
    arko.reserve_batch(host, 20, now=now + 3600 + 1)

    with pytest.raises(SystemExit):
        arko.stop_portal(host, "test block")
    with pytest.raises(SystemExit):
        arko.reserve_batch(host, 1, now=None)

    js = arko.arko_downloader_js("https://x.fr/#/_recherche-api/visionneuse-infos/a/b/c/image/1", [1], "p")
    assert "Attack detected" in js and "654" in js and "BLOCKED" in js and "'ERROR '+m" in js


def test_arko_collect_checks_sizes_reported_by_the_server(tmp_path: Path):
    from engine.adapters.fr.arko import collect_arko_downloads, parse_status_sizes

    (tmp_path / "f1").write_bytes(b"x" * 5)
    (tmp_path / "f2").write_bytes(b"y" * 7)
    listing = [{"fileName": "p-vue-1.jpg", "path": str(tmp_path / "f1")},
               {"fileName": "p-vue-2.jpg", "path": str(tmp_path / "f2")}]
    sizes = parse_status_sizes("done 1:5 2:9 3:none")
    assert sizes == {1: 5, 2: 9}
    res = collect_arko_downloads(listing, tmp_path / "out", "p", [1, 2], expected_sizes=sizes)
    assert res == {"copied": [1], "missing": [], "size_mismatch": [2]}
    assert not (tmp_path / "out" / "vue-2.jpg").exists()


def test_brake_spaces_requests_to_ad69():
    sys.path.insert(0, str(ROOT / "engine" / "adapters" / "common"))
    import brake
    assert brake._site_group("archives.rhone.fr")[1] == (3.0, 3.0)


def test_fr_arko_cli_ticket_flow(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    from engine.adapters.common import access, brake

    clock = [1_000_000.0]
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(access.time, "time", lambda: clock[0])
    monkeypatch.setattr(brake.time, "time", lambda: clock[0])

    url = "https://archivesenligne1.archives-isere.fr/mdr/index.php/docnumViewer/calculHierarchieDocNum/1/2/3#/_recherche-api/visionneuse-infos/m/f/field/image/1"

    # First call -> go, prints ticket on stderr and JS on stdout
    rc = main(["fr", "arko", "js", url, "--views", "1-2", "--prefix", "b1"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "window.__arkoDl" in captured.out
    assert "ticket: ad38-" in captured.err
    ticket = captured.err.split("ticket: ", 1)[1].split()[0]

    # Second call while first holds lease -> wait (exit 2) with position
    rc2 = main(["fr", "arko", "js", url, "--views", "3-4", "--prefix", "b2"])
    assert rc2 == 2
    err2 = capsys.readouterr().err
    assert "wait ad38-" in err2 and "position 1" in err2

    # Unlisted Arkotheque portal -> refused (exit 2)
    other_url = "https://archives.example-dept.fr/mdr/#/_recherche-api/visionneuse-infos/m/f/field/image/1"
    assert main(["fr", "arko", "js", other_url, "--views", "1", "--prefix", "b3"]) == 2
    capsys.readouterr()

    # Collect with --ticket releases the ticket and returns unused items
    dl_file = tmp_path / "dl1.jpg"
    dl_file.write_bytes(b"img")
    dl_json = tmp_path / "dl.json"
    dl_json.write_text(json.dumps([{"fileName": "b1-vue-1.jpg", "path": str(dl_file)}]))
    rc_col = main(["fr", "arko", "collect", str(dl_json), str(tmp_path / "out"), "--prefix", "b1", "--views", "1", "--ticket", ticket])
    assert rc_col == 0
    capsys.readouterr()
    st = access.status("ad38", now=clock[0])[0]
    assert all(e["ticket"] != ticket for e in st["queue"])
    assert st["items_last_hour"] == 1

    # Stop -> exit 3, and subsequent js -> exit 3
    assert main(["fr", "arko", "stop", url, "Attack detected"]) == 3
    capsys.readouterr()
    assert main(["fr", "arko", "js", url, "--views", "5", "--prefix", "b4"]) == 3


def test_arko_reserve_batch_default_clock_wait_raises_value_error(tmp_path: Path, monkeypatch):
    import pytest
    from engine.adapters.common import brake
    from engine.adapters.fr import arko

    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    host = "archivesenligne1.archives-isere.fr"
    arko.reserve_batch(host, 5)
    with pytest.raises(ValueError, match="pause"):
        arko.reserve_batch(host, 5)


def test_fr_arko_js_refuses_ticket_reuse_and_collect_clamps_used(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    from engine.adapters.common import access, brake

    clock = [1_000_000.0]
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(access.time, "time", lambda: clock[0])
    monkeypatch.setattr(brake.time, "time", lambda: clock[0])

    url = "https://archivesenligne1.archives-isere.fr/mdr/index.php/docnumViewer/calculHierarchieDocNum/1/2/3#/_recherche-api/visionneuse-infos/m/f/field/image/1"

    # Take ticket via access take, dispatch once with fr arko js --ticket -> ok
    assert main(["access", "take", "ad38", "--count", "2", "--json"]) == 0
    ticket = json.loads(capsys.readouterr().out)["ticket"]

    assert main(["fr", "arko", "js", url, "--views", "1-2", "--prefix", "b1", "--ticket", ticket]) == 0
    capsys.readouterr()

    # Second fr arko js --ticket with same ticket -> refused (exit 2)
    assert main(["fr", "arko", "js", url, "--views", "3-4", "--prefix", "b2", "--ticket", ticket]) == 2
    assert "already" in capsys.readouterr().err

    # Collect with more copied files than ticket count (3 > 2) clamps used and releases lease
    dl_entries = []
    for i in (1, 2, 3):
        p = tmp_path / f"dl{i}.jpg"
        p.write_bytes(b"img")
        dl_entries.append({"fileName": f"b1-vue-{i}.jpg", "path": str(p)})
    dl_json = tmp_path / "dl.json"
    dl_json.write_text(json.dumps(dl_entries))
    assert main(["fr", "arko", "collect", str(dl_json), str(tmp_path / "out"), "--prefix", "b1", "--views", "1-3", "--ticket", ticket]) == 0
    capsys.readouterr()
    st = access.status("ad38", now=clock[0])[0]
    assert st["queue"] == []
    assert st["items_last_hour"] == 2

    # Ticket acquired directly by fr arko js (without --ticket) also cannot be reused
    clock[0] += 600
    assert main(["fr", "arko", "js", url, "--views", "5", "--prefix", "b3"]) == 0
    ticket2 = capsys.readouterr().err.split("ticket: ", 1)[1].split()[0]
    assert main(["fr", "arko", "js", url, "--views", "6", "--prefix", "b4", "--ticket", ticket2]) == 2
    assert "already" in capsys.readouterr().err

