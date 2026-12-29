"""Public archive commands with synthetic local inputs and no live services."""
from contextlib import closing
import csv
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cli_contract import json_cli, run_cli
from engine.core.db import SCHEMA_SQL, connect_db, default_db_path


RESPONSES = {
    "fr td": "0 JSON tables_decennales[], census_years[]",
    "fr military": "0 JSON classe, birth_year, notes[], search URLs",
    "fr classe": "0 JSON country, birth_years[], classes[]. 2 invalid inputs",
    "fr mairie": "0 letter or --json subject, body, access, parsed_date",
    "fr coverage": "0 JSON place, online[], offline[], unknown[]. 1 invalid period",
    "fr sources": "0 JSON array of sources. 1 invalid period",
    "fr insee import": "0 JSON count, files[], skipped. 1 invalid data",
    "fr insee status": "0 JSON exists and, if present, count, files[], skipped. 1 invalid cache",
    "fr insee clear": "0 JSON cleared. 1 missing confirmation or invalid cache",
    "fr insee search": "0 JSON array of deaths. 1 missing index",
    "fr insee match": "0 JSON array of people with candidates[]. 1 missing index or tree",
    "fr geneabank refresh": "0 JSON row_count, departments, associations. 1 bad data, 3 refused",
    "fr geneabank status": "0 JSON exists, row_count, fetched_at, db_path. 1 bad cache",
    "fr geneabank search": "0 JSON results[], total, truncated, limit. 1 missing cache or bad query",
    "fr geneanet-diff": "0 Markdown or --json gedcom_individuals, matched_count, new_candidates[]",
    "fr geocode": "0 JSON dry_run, updated[], failed[], counts",
    "fr cgd": "0 text or --json ok, exit_code, results[], warnings[]. 1 request failed, 2 invalid, 3 refused",
    "fr mdh list": "0 tab-separated base, cache state, file count, title",
    "fr mdh fetch": "0 JSON array of key, title, downloaded, folder. 1 fetch failed, 2 unknown base",
    "fr mdh search": "0 TSV and coverage or --json searched[], hits[], coverage[]. 2 missing cache or bad query",
    "fr ligeo search": "0 JSON host, url, plus bytes and text on fetch. 1 request failed, 2 invalid, 4 blocked",
    "fr ligeo record": "0 JSON host, ark, naan, title, cote, dates. 1 request failed, 2 invalid, 4 blocked",
    "fr ligeo views": "0 JSON host, ark, views[] or downloaded[], optional volume_entry. "
                      "1 request failed, 2 invalid, 4 blocked",
    "fr arko js": "0 JavaScript. 2 invalid or waiting, 3 stopped",
    "fr arko status-js": "0 JavaScript",
    "fr arko stop": "3 stopped, no JSON",
    "fr arko collect": "0 JSON copied[], missing[], optional size_mismatch[]. 1 incomplete, 2 invalid",
    "fr arko fetch": "0 JSON copied[], missing[]. 1 incomplete, 2 invalid, 3 stopped, 4 gate",
    "fr fsfilm list-js": "0 JavaScript. 2 invalid, 3 stopped",
    "fr fsfilm stop": "3 stopped, no JSON",
    "fr fsfilm collect": "0 JSON copied[], missing[], truncated[]. 1 incomplete or empty, 2 invalid",
    "it military": "0 JSON sources[], gaps[], plus people[], uncertain[] for trees. 1 invalid class or period",
    "it holdings": "0 text or --json matches[], fonds[], coverage[], truncated",
    "it inventory": "0 text or --json source, file, hits[]. 1 I/O failure, 2 timeout",
    "it rubrica": "0 text or --json status, pages[], images[], warnings[]. 1 read failed, 2 invalid",
    "it window": "0 JSON optional birth_window, given_name_variants. 2 missing or invalid date for age",
    "nearby-parishes": "0 text or --json anchor, rings[]. 2 invalid year or anchor",
    "spatial bootstrap": "0 JSON dry_run, proposals[], proposal_count, applied_count",
    "spatial geocode": "0 text or --json dry_run, updated[], ambiguous[], unmatched[], failed[]",
    "spatial index status": "0 text or --json country map of provider, built, path. 2 unknown country",
    "spatial index update": "0 text or --json country, provider, entry_count, source_name. 2 unknown country",
    "spatial index clear": "0 text or --json country, provider, path, removed. 2 unknown country",
    "open-data status": "0 JSON country, datasets, place_index. 2 adapter failure",
    "open-data search": "0 summary or --json dry_run, datasets_searched[], new_candidates[], counts, "
                        "optional emitted_files for report, batch and org_refs. 2 blocked or failed",
}
for country in ("fr", "it"):
    RESPONSES[f"{country} iiif"] = ("0 JSON title, api_version, canvas_count, optional volume_entry and downloaded[]. "
                                    "1 I/O failure or invalid image, 2 timeout, 3 stopped")
for country in ("cz", "it", "at", "fr"):
    RESPONSES[f"{country} explain"] = "0 JSON original, terms[]"
    for action in ("property", "emigration", "succession"):
        RESPONSES[f"{country} {action}"] = "0 JSON sources[], steps[], capture, gaps[]. 1 invalid query"
    if country != "fr":
        for action in ("sources", "coverage", "residence"):
            RESPONSES[f"{country} {action}"] = "0 JSON place, canonical, sources[], gaps[]. 1 invalid period"
        RESPONSES[f"{country} index search"] = "0 JSON records[], truncated, path. 1 invalid file or limit"
        RESPONSES[f"{country} index match"] = "0 JSON records[] with candidates[], truncated, path. 1 bad data or limit"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    import socket

    def unexpected_connection(*args, **kwargs):
        pytest.fail("Archive contract tests must not open a connection")

    monkeypatch.setattr(socket.socket, "connect", unexpected_connection)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected_connection)
    monkeypatch.setenv("GENEALOGY_PLACE_INDEX_DIR", str(tmp_path))
    limit = csv.field_size_limit()
    yield
    csv.field_size_limit(limit)  # The MDH reader widens the process-wide limit.


@pytest.mark.parametrize("country,term", [("fr", "BMS"), ("cz", "čp."), ("it", "ASFi"), ("at", "KG")])
def test_research_guides(tmp_path, country, term):
    explained = json_cli(tmp_path, [country, "explain", term])
    assert explained["original"] == term and explained["terms"][0]["token"] == term
    queries = {
        "property": ["--place", "Valfictif", "--parcel", "4"],
        "succession": ["--place", "Valfictif", "--surname", "Vallombre"],
        "emigration": ["--port", "Valfictif", "--surname", "Vallombre"],
        "sources": [],
        "coverage": ["Valfictif"],
    }
    if country != "fr":
        queries["residence"] = ["--place", "Valfictif"]
    for action, options in queries.items():
        args = [country, action, *options]
        result = json_cli(tmp_path, args)
        if action == "sources":
            sources = result if country == "fr" else result["sources"]
            assert {"kind", "holder", "url"} <= sources[0].keys()
        elif country == "fr" and action == "coverage":
            assert result["online"] == [] and 1901 in result["unknown"]
        else:
            assert isinstance(result["sources"], list) and isinstance(result["gaps"], list)
            if action in ("property", "succession", "emigration"):
                assert result["steps"] and result["capture"]
            else:
                assert result["place"] == "Valfictif" and result["gaps"]
        assert run_cli(tmp_path, [*args, "--from", "1910", "--to", "1900"], 1) == ""


@pytest.fixture
def tree(tmp_path):
    with closing(connect_db(default_db_path(str(tmp_path)))) as db:
        db.executescript(SCHEMA_SQL)
        db.execute("INSERT INTO persons(id,given_name,surname,source_file) VALUES ('p','Lio','Vallombre','test')")
        db.commit()
    return tmp_path


def test_index_reports(tree):
    path = tree / "deaths.csv"
    path.write_text("source,kind,surname,given,date\nA,death,Vallombre,Lio,1900\n", encoding="utf-8")
    for country in ("cz", "at", "it"):
        for action in ("search", "match"):
            args = [country, "index", action, str(path)]
            report = json_cli(tree, args)
            assert report["path"] == str(path) and report["truncated"] is False
            row, = report["records"]
            assert row["surname"] == "Vallombre" and row["precision"] == "year"
            if action == "match":
                assert row["candidates"][0]["person"] == "p" and row["ambiguous"] is False
            assert run_cli(tree, [*args, "--limit", "0"], 1) == ""


def test_insee(tree):
    prefix = ["fr", "insee"]
    assert json_cli(tree, [*prefix, "clear", "--confirm"])["cleared"] is False
    assert run_cli(tree, [*prefix, "search", "Vallombre"], 1) == ""
    assert run_cli(tree, [*prefix, "match", "--tree"], 1) == ""
    path = tree / "deces-2001.txt"
    path.write_text(f"{'VALLOMBRE*LIO/':80}11930050799001{'':30}{'FICTIVIE':30}2001050899999{'000123':9}\n",
                    encoding="utf-8")
    imported = json_cli(tree, [*prefix, "import", str(path)])
    assert imported["count"] == 1 and imported["files"][0]["registration"] == "2001"
    rows = json_cli(tree, [*prefix, "search", "Vallombre"])
    assert rows[0]["act"] == "000123" and rows[0]["country"] == "FICTIVIE"
    matched = json_cli(tree, [*prefix, "match", "--tree"])
    assert matched[0]["person"] == "p" and matched[0]["candidates"][0]["act"] == "000123"
    assert run_cli(tree, [*prefix, "clear"], 1) == ""
    assert run_cli(tree, [*prefix, "import", str(tree / "missing")], 1) == ""
    assert json_cli(tree, [*prefix, "status"])["count"] == 1


def test_invalid_catalogs(tmp_path):
    from engine.adapters.fr import geneabank_catalog

    path = geneabank_catalog.default_db_path(tmp_path)
    path.parent.mkdir(exist_ok=True)
    for service, cache in (("geneabank", path), ("insee", path.parent / "insee.sqlite")):
        cache.write_bytes(b"not a database")
        assert run_cli(tmp_path, ["fr", service, "status"], 1) == ""
        assert cache.read_bytes() == b"not a database"


def test_french_calculators_and_letter(tmp_path):
    years = json_cli(tmp_path, ["fr", "td", "1901"])
    assert years["census_years"] == [1901] and years["tables_decennales"][0]["start"] == 1893
    result = json_cli(tmp_path, ["fr", "military", "Vallombre", "1890"])
    assert result["classe"] == 1910 and "Vallombre" in result["memoire_des_hommes_url"]
    result = json_cli(tmp_path, ["fr", "classe", "--born", "1890"])
    assert result["country"] == "fr" and result["classes"] == [1910]
    assert run_cli(tmp_path, ["fr", "classe", "--age", "20"], 2) == ""
    args = ["fr", "mairie", "--commune", "Valfictif", "--name", "Lio Vallombre", "--date", "1890-01-02"]
    letter = json_cli(tmp_path, [*args, "--json"])
    assert letter["access"]["public_access"] is True and "Vallombre" in letter["body"]
    assert run_cli(tmp_path, args) == letter["body"]


def test_geneabank(tmp_path, monkeypatch):
    from engine.adapters.fr import geneabank_catalog as catalog

    prefix = ["fr", "geneabank"]
    assert json_cli(tmp_path, [*prefix, "status"])["exists"] is False
    assert run_cli(tmp_path, [*prefix, "search"], 1) == ""
    path = tmp_path / "catalog.html"
    path.write_text('<h3>France - 38</h3><table class="gbk-data-table"><tr><td>Valfictif</td>'
                    '<td>Mariages</td><td>1800</td><td>1810</td><td>32</td><td>Society</td></tr></table>',
                    encoding="utf-8")
    result = json_cli(tmp_path, [*prefix, "refresh", "--file", str(path)])
    assert result["row_count"] == 1 and result["associations"] == 1
    assert json_cli(tmp_path, [*prefix, "status"])["row_count"] == 1
    report = json_cli(tmp_path, [*prefix, "search", "--year", "1805"])
    assert report["limit"] == 50 and report["results"][0]["act_count"] == 32
    assert run_cli(tmp_path, [*prefix, "refresh", "--file", str(tmp_path / "missing")], 1) == ""
    monkeypatch.setattr(catalog, "_fetch_bytes", Mock(side_effect=OSError()))
    assert run_cli(tmp_path, [*prefix, "refresh"], 3) == ""


def test_cgd(tmp_path, monkeypatch):
    from engine.adapters.fr import cgd

    args = ["fr", "cgd", "bap", "--from", "1800", "--to", "1810", "--surname", "Vallombre", "--json"]
    monkeypatch.setattr(cgd, "_fetch_text", Mock(side_effect=[
        "", b"<h3>Pas de r&eacute;ponse</h3>", "", OSError(), OSError(),
    ]))
    result = json_cli(tmp_path, args)
    assert result["ok"] is True and result["results"][0]["count"] == 0
    failure = json_cli(tmp_path, args, 1)
    assert failure["ok"] is False and failure["exit_code"] == 1
    assert run_cli(tmp_path, args, 3) == ""
    assert run_cli(tmp_path, [*args, "--husband", "Vallombre"], 2) == ""


def test_mdh(tmp_path, monkeypatch):
    from engine.adapters.fr import mdh

    cache = ["--cache", str(tmp_path)]
    search = ["fr", "mdh", "search", *cache, "--surname", "Vallombre", "--json"]
    assert run_cli(tmp_path, search, 2) == ""
    monkeypatch.setattr(mdh, "BASES", {"sample": ("Sample", ["https://example.invalid/a.csv"])})
    monkeypatch.setattr(mdh, "_http_fetch", lambda url, path: Path(path).write_text(
        "nom;prenom;id_conflit_intitule\nVALLOMBRE;Lio;Sample\n", encoding="utf-8"))
    fetch = ["fr", "mdh", "fetch", *cache]
    assert run_cli(tmp_path, [*fetch, "unknown"], 2) == ""
    downloaded, = json_cli(tmp_path, fetch)
    assert downloaded["key"] == "sample" and downloaded["downloaded"] == 1
    assert run_cli(tmp_path, ["fr", "mdh", "list", *cache]).startswith("sample\tcached\t")
    result = json_cli(tmp_path, search)
    assert result["searched"] == ["sample"] and result["hits"][0]["given"] == "Lio"
    assert result["coverage"][0]["checked"] == "index"
    monkeypatch.setattr(mdh, "_http_fetch", Mock(side_effect=OSError()))
    assert run_cli(tmp_path, [*fetch, "--cache", str(tmp_path / "empty")], 1) == ""


def test_italian_catalogues(tree, monkeypatch):
    from engine.adapters.it import rubrica

    report = json_cli(tree, ["it", "military"])
    assert report["people"] == [] and report["uncertain"] == []
    args = ["it", "military", "--place", "Valfictif", "--class"]
    assert json_cli(tree, [*args, "1890"])["start"] == 1890
    assert run_cli(tree, [*args, "0"], 1) == ""
    # A zero request budget yields the ordinary truncated report without a lookup.
    result = json_cli(tree, ["it", "holdings", "Valfictif", "--max-nodes", "0", "--json"])
    assert result["truncated"] is True and result["coverage"] == [] and result["fonds"] == []
    path = tree / "sample.txt"
    path.write_text("Valfictif\nSeries A", encoding="utf-8")
    result = json_cli(tree, ["it", "inventory", str(path), "valfictif", "--json"])
    hit, = result["hits"]
    assert hit["line"] == hit["page"] == 1 and "Series A" in hit["text"]
    pdf = tree / "sample.pdf"
    pdf.write_bytes(b"%PDF-")
    args = ["it", "rubrica", str(pdf), "--letter", "V", "--json", "--no-render"]
    monkeypatch.setattr(rubrica, "page_labels", lambda _: ["(-V-)"])
    result = json_cli(tree, args)
    assert result["status"] == "candidates" and result["pages"][0]["page"] == 1 and result["images"] == []
    monkeypatch.setattr(rubrica, "page_labels", Mock(side_effect=OSError()))
    assert run_cli(tree, args, 1) == ""
    assert run_cli(tree, [*args, "--letter", "XX"], 2) == ""
    window = ["it", "window", "--age", "20"]
    assert run_cli(tree, window, 2) == ""
    result = json_cli(tree, [*window, "--on", "1910-01-01", "--given", "Michel"])
    assert result["birth_window"] == {"from": "1889-01-02", "to": "1890-01-01"}
    assert "Michele" in result["given_name_variants"]["it"]


@pytest.mark.parametrize("country", ["fr", "it"])
def test_iiif(tmp_path, monkeypatch, country):
    url = "https://example.invalid/manifest"
    canvas = {"items": [{"items": [{"body": {"id": "https://example.invalid/scan"}}]}]}
    manifest = json.dumps({"label": "Book", "items": [canvas]}).encode()
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=[BytesIO(manifest), BytesIO(b"\xff\xd8\xff\xff\xd9")]))
    result = json_cli(tmp_path, [country, "iiif", url, "--volume-id", "v", "--out", str(tmp_path)])
    assert result["title"] == "Book" and result["api_version"] == 3 and result["canvas_count"] == 1
    assert result["volume_entry"]["id"] == "v" and result["downloaded"][0]["bytes"] == 5


def test_ligeo(tmp_path, monkeypatch):
    from engine.adapters.fr import ligeo

    prefix = ["fr", "ligeo"]
    host = "example.invalid"
    target = "https://example.invalid/ark:/1234/sample"
    search = [*prefix, "search", host, "Town"]
    assert json_cli(tmp_path, search)["host"] == host
    monkeypatch.setattr(ligeo, "_get", Mock(return_value=b'{"title":"Town","cote":"A1"}'))
    assert "Town" in json_cli(tmp_path, [*search, "--fetch"])["text"]
    result = json_cli(tmp_path, [*prefix, "record", target])
    assert result["ark"] == "sample" and result["cote"] == "A1" and result["naan"] == "1234"
    views = [*prefix, "views", target]
    view = b'[{"uuid":"scan","src":"1.jpg","label":"One"}]'
    monkeypatch.setattr(ligeo, "_get", Mock(side_effect=[view, view, b"\xff\xd8\xff"]))
    row, = json_cli(tmp_path, views)["views"]
    assert row["index"] == 0 and row["view_number"] == 1 and row["uuid"] == "scan"
    download = json_cli(tmp_path, [*views, "--volume-id", "v", "--out", str(tmp_path)])
    assert download["downloaded"][0]["bytes"] == 3 and download["volume_entry"]["kind"] == "cadastre"
    assert run_cli(tmp_path, [*prefix, "search", "", "Town"], 2) == ""
    for action in ("views", "record"):
        assert run_cli(tmp_path, [*prefix, action, "bare"], 2) == ""
    for args in (views, [*prefix, "record", target], [*search, "--fetch"]):
        monkeypatch.setattr(ligeo, "_get", Mock(side_effect=[OSError(), ligeo.BotCheck(host)]))
        assert run_cli(tmp_path, args, 1) == ""
        assert run_cli(tmp_path, args, 4) == ""


def test_browser_scripts_and_stops(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake, sources
    from engine.adapters.fr import fsfilm

    url = "https://example.invalid/#/_recherche-api/visionneuse-infos/m/f/field/image/1"
    monkeypatch.setattr(sources, "source_for", lambda _: SimpleNamespace(browser=True, name="sample"))
    grant = Mock(return_value=SimpleNamespace(ticket="fixture", expires_at=1000000))
    monkeypatch.setattr(access, "require_granted", grant)
    args = ["fr", "arko", "js", url, "--views", "1-2", "--prefix", "book", "--ticket", "fixture"]
    assert "window.__arkoDl" in run_cli(tmp_path, args)
    grant.assert_called_once_with("fixture", "sample", count=2)
    assert run_cli(tmp_path, [*args, "--views", "0"], 2) == ""
    grant.side_effect = brake.Stopped(3)
    assert run_cli(tmp_path, args, 3) == ""
    assert "window.__arkoDl" in run_cli(tmp_path, ["fr", "arko", "status-js"])
    monkeypatch.setattr(fsfilm, "check_not_stopped", Mock(side_effect=[None, brake.Stopped(3)]))
    frames = ["fr", "fsfilm", "list-js", "1234567", "--frames", "1-2"]
    assert "001234567" in run_cli(tmp_path, frames)
    assert run_cli(tmp_path, frames, 3) == ""
    assert run_cli(tmp_path, [*frames, "--frames", "0"], 2) == ""
    block = Mock(side_effect=brake.Stopped(3))
    monkeypatch.setattr(access, "block", block)
    assert run_cli(tmp_path, ["fr", "arko", "stop", url, "fixture"], 3) == ""
    block.assert_called_with("example.invalid", "fixture")
    assert run_cli(tmp_path, ["fr", "fsfilm", "stop", "fixture"], 3) == ""
    block.assert_called_with("familysearch.org", "fixture")


def test_arko_fetch(tmp_path, monkeypatch, capsys):
    from engine.adapters.fr import arko

    args = ["fr", "arko", "fetch", "https://example.invalid", "--views", "1", "--ticket", "fixture",
            "--dest", str(tmp_path)]
    fetch = Mock(side_effect=[
        (0, {"copied": [1], "missing": []}),
        (1, {"copied": [], "missing": [1], "error": "incomplete"}),
        (2, {"error": "bad ticket"}), (3, {"error": "stopped"}), (4, {"error": "gate"}),
    ])
    monkeypatch.setattr(arko, "fetch_views", fetch)
    assert json_cli(tmp_path, args)["copied"] == [1]
    fetch.assert_called_once_with(str(tmp_path), args[3], [1], str(tmp_path), "fixture",
                                  delay=6.0, click_gate=False, load_check=False)
    result = json_cli(tmp_path, args, 1)
    assert result["missing"] == [1] and "error" not in result
    assert "incomplete" in capsys.readouterr().err
    for code in (2, 3, 4):
        assert run_cli(tmp_path, args, code) == ""
        assert capsys.readouterr().err


def test_collect_downloads(tmp_path):
    src = tmp_path / "page.jpg"
    comment = b"film 1234567, frame 00001"
    src.write_bytes(b"\xff\xd8\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment + b"\xff\xd9")
    listing = tmp_path / "listing.json"
    listing.write_text(json.dumps([{"fileName": "book-vue-1.jpg", "path": str(src)}]), encoding="utf-8")
    for adapter, options in (("arko", ["--prefix", "book", "--views"]),
                             ("fsfilm", ["--film", "1234567", "--frames"])):
        args = ["fr", adapter, "collect", str(listing), str(tmp_path / adapter), *options]
        assert json_cli(tmp_path, [*args, "1"])["copied"] == [1]
        assert json_cli(tmp_path, [*args, "2"], 1)["missing"] == [2]
        assert run_cli(tmp_path, [*args, "0"], 2) == ""


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "project.json").write_text('{"id":"sample","adapters":["fr"],"locale":"fr"}', encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "places.json").write_text(
        '{"pl":{"id":"pl","name":"Valfictif","country":"FR","lat":45.3,"lon":5.7}}', encoding="utf-8")
    return tmp_path


def test_spatial_reports(workspace):
    args = ["nearby-parishes", "--place", "pl", "--json"]
    result = json_cli(workspace, [*args, "--year", "1900"])
    assert result["anchor"]["place_id"] == "pl" and result["years"] == [1900, 1900]
    assert isinstance(result["rings"], list)
    assert run_cli(workspace, [*args, "--years", "bad"], 2) == ""
    boot = json_cli(workspace, ["spatial", "bootstrap"])
    assert boot["dry_run"] is True and boot["applied_count"] == 0 and boot["proposals"] == []
    for args in (["fr", "geocode"], ["spatial", "geocode", "--offline-only", "--json"]):
        result = json_cli(workspace, [*args, "--dry-run"])
        assert result["dry_run"] is True and result["skipped_existing"] == 1 and result["updated"] == []


def test_spatial_index(tmp_path):
    prefix = ["spatial", "index"]
    options = ["--index-dir", str(tmp_path), "--country", "fr", "--json"]
    for action in ("clear", "status", "update"):
        assert run_cli(tmp_path, [*prefix, action, "--country", "ZZ"], 2) == ""
    missing = json_cli(tmp_path, [*prefix, "clear", *options])
    assert missing["removed"] is False and missing["country"] == "FR"
    (tmp_path / "v_commune_2026.csv").write_text("TYPECOM,COM,LIBELLE\nCOM,99999,Valfictif\n", encoding="utf-8")
    index = json_cli(tmp_path, [*prefix, "update", *options, "--source", str(tmp_path)])
    assert index["country"] == "FR" and index["entry_count"] == 1
    status = json_cli(tmp_path, [*prefix, "status", *options])
    assert status["FR"]["built"] is True and status["FR"]["entry_count"] == 1


def test_geneanet_diff(workspace):
    ged = workspace / "other.ged"
    ged.write_text("0 HEAD\n0 @I1@ INDI\n1 NAME Lio /Vallombre/\n0 TRLR\n", encoding="utf-8")
    diff = json_cli(workspace, ["fr", "geneanet-diff", str(ged), "--json"])
    assert diff["gedcom_individuals"] == 1 and diff["matched_count"] == 0 and diff["new_candidates"] == []


def test_open_data(workspace, monkeypatch):
    from engine.core import open_data

    (workspace / "leonore").mkdir()
    (workspace / "leonore" / "base_leonore.csv").write_text(
        "id_legionnaire,nom,prenoms,sexe,date_naissance,lieu_naissance,cote\n"
        "55,VALLOMBRE,Lio,homme,1880-03-10,Valfictif,A1\n", encoding="utf-8")
    options = ["--country", "fr", "--data-dir", str(workspace)]
    status = json_cli(workspace, ["open-data", "status", *options])
    assert status["country"] == "FR" and status["datasets"]["leonore"]["available"] is True
    assert status["place_index"]["built"] is False
    monkeypatch.setattr(open_data, "open_data_status", Mock(side_effect=OSError()))
    assert run_cli(workspace, ["open-data", "status", *options], 2) == ""
    args = ["open-data", "search", *options, "--surname", "Vallombre", "--json"]
    report = json_cli(workspace, args)
    assert report["dry_run"] is True and report["raw_entries_count"] == 1
    assert report["new_candidates"][0]["given_name"] == "Lio"
    out = workspace / "out"
    emit = [*args, "--out-dir", str(out), "--bulk-threshold", "0"]
    assert run_cli(workspace, emit, 2) == ""
    assert not out.exists()
    result = json_cli(workspace, [*emit, "--confirm-bulk"])
    assert result["dry_run"] is False
    files = result["emitted_files"]
    assert json.loads(Path(files["report"]).read_text(encoding="utf-8"))["new_candidates_count"] == 1
    assert len(json.loads(Path(files["batch"]).read_text(encoding="utf-8"))["steps"]) == files["batch_steps"]
    assert len(json.loads(Path(files["org_refs"]).read_text(encoding="utf-8"))) == files["org_refs_count"]
