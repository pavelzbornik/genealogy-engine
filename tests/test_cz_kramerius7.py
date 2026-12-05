"""Kramerius 7: stored JVK responses, query building and the CLI, without network access."""
from __future__ import annotations

import copy
import importlib
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401  (puts cz/ and common/ on sys.path)

kr = importlib.import_module("kramerius7")

FIX = Path(__file__).parent / "fixtures" / "kramerius7"
PID = "uuid:81d9edc5-435f-11dd-b505-00145e5790ea"


def _read(name):
    return (FIX / name).read_text(encoding="utf-8")


def _data(name):
    return json.loads(_read(name + ".json"))


def _network(monkeypatch, responses):
    urls = []

    def fetch(url):
        urls.append(url)
        assert len(urls) <= len(responses), "Unexpected extra network request"
        return responses[len(urls) - 1]

    monkeypatch.setattr(kr, "_fetch", fetch)
    return urls


def test_search_metadata_and_highlighting():
    h = kr.parse_search(_data("search"))
    assert h["celkem"] == 503
    assert len(h["vysledky"]) == 2
    v = h["vysledky"][0]
    assert v["pid"] == PID
    assert v["nazev"] == "(3)"
    assert v["koren_nazev"] == "Národní listy"
    assert v["koren_pid"] == "uuid:ae876087-435d-11dd-b505-00145e5790ea"
    assert v["rok"] == "21.7.1883"
    assert v["model"] == "page"
    assert v["dostupnost"] == "public"
    assert v["licence"] == ["public"]
    assert "[Dvořák]" in v["uryvek"]
    assert "<strong>" not in v["uryvek"]
    assert v["odkaz"] == "https://kramerius.cbvk.cz/uuid/" + PID


def test_title_search_and_licences_from_ancestors():
    h = kr.parse_search(_data("title"))
    assert h["celkem"] == 145
    map_, article = h["vysledky"][:2]
    assert map_["nazev"] == "Písek - Blatná"
    assert map_["rok"] == "1912" and map_["model"] == "map"
    assert map_["licence"] == ["public"]
    assert article["nazev"] == "Naše město Blatná"
    assert article["dostupnost"] == "private"
    assert article["licence"] == ["onsite"]
    assert article["uryvek"] == ""


def test_highlighting_under_a_compound_key_and_missing_fields():
    d = _data("search")
    hl = d["highlighting"].pop(PID)
    d["highlighting"][d["response"]["docs"][0]["root.pid"] + "!" + PID] = hl
    assert "[Dvořák]" in kr.parse_search(d)["vysledky"][0]["uryvek"]
    v = kr.parse_item({"pid": PID, "title.search": ["Strana"]})
    assert v["nazev"] == "Strana"
    assert v["rok"] == "" and v["licence"] == [] and v["dostupnost"] == ""


def test_empty_response():
    assert kr.parse_search({"response": {"numFound": 0, "docs": []}}) == {"celkem": 0, "vysledky": []}


@pytest.mark.parametrize("data", [{}, {"message": "Bad query"}, {"response": {"numFound": 1, "docs": None}}])
def test_api_error_is_not_an_empty_result(data):
    with pytest.raises(ValueError, match="Invalid API response"):
        kr.parse_search(data)


def test_ocr_query_and_filters():
    p = kr.search_params("Dvořák", year_from=1800, year_to=1920, rows=15, public_only=True)
    assert p["q"] == 'text_ocr:"Dvořák"'
    assert p["rows"] == 15
    assert p["fq"] == ("model:page AND accessibility:public AND "
                       "date_range_start.year:[* TO 1920] AND date_range_end.year:[1800 TO *]")
    assert p["hl"] == "true" and p["hl.fl"] == "text_ocr"
    assert p["hl.fragsize"] == 120


def test_map_searches_titles_and_title_search_does_not_restrict_the_model():
    p = kr.search_params("Blatná", model="map")
    assert p["q"] == 'title.search:"Blatná"' and p["fq"] == "model:map"
    assert "hl" not in p
    p = kr.search_params("Blatná", titles=True)
    assert p["q"] == 'title.search:"Blatná"'
    assert "fq" not in p
    assert kr.search_params("Dvořák", model="page")["q"] == 'text_ocr:"Dvořák"'


def test_year_bounds_can_be_one_sided():
    assert "date_range_end.year:[1850 TO *]" in kr.search_params("x", year_from=1850)["fq"]
    assert "date_range_start.year:[* TO 1900]" in kr.search_params("x", year_to=1900)["fq"]


def test_words_are_not_read_as_another_solr_condition():
    assert kr.search_params('Jan "Dvořák" \\')["q"] == 'text_ocr:"Jan \\"Dvořák\\" \\\\"'


# A reversed year range, rows=0 and empty words are covered through the CLI in test_cz_english_names_c.py.
@pytest.mark.parametrize("kw", [{"year_from": 0}, {"year_to": -1}, {"model": "map OR *:*"}])
def test_invalid_filters(kw):
    with pytest.raises(ValueError):
        kr.search_params("Dvořák", **kw)


def test_search_builds_the_url_and_uses_the_parser(monkeypatch):
    urls = _network(monkeypatch, [_read("maps.json")])
    h = kr.search("Blatná", model="map", year_from=1900, year_to=1920)
    assert h["vysledky"][0]["nazev"] == "Písek - Blatná"
    u = urlsplit(urls[0])
    assert u.scheme == "https" and u.netloc == "kramerius.cbvk.cz"
    assert u.path == "/search/api/client/v7.0/search"
    assert parse_qs(u.query)["q"] == ['title.search:"Blatná"']


def test_cdk_searches_through_the_api_and_links_to_the_reader(monkeypatch, capsys):
    urls = _network(monkeypatch, [_read("search.json")])
    assert kr.main(["search", "Jan Dvořák", "--library", "cdk", "--json"]) == 0
    results = json.loads(capsys.readouterr().out)["vysledky"]
    assert results[0]["odkaz"] == "https://ceskadigitalniknihovna.cz/uuid/" + PID
    u = urlsplit(urls[0])
    assert u.netloc == "api.ceskadigitalniknihovna.cz"
    assert u.path == "/search/api/client/v7.0/search"
    assert parse_qs(u.query)["q"] == ['text_ocr:"Jan Dvořák"']


def test_cdk_refuses_ocr_of_pages_restricted_by_licence(monkeypatch):
    info = {"providedByLicenses": [], "data": {"ocr": {"text": True}}}
    urls = _network(monkeypatch, [_read("item.json"), json.dumps(info)])
    with pytest.raises(ValueError, match="ČDK did not confirm public access"):
        kr.ocr(PID, library="cdk")
    assert urls[1].endswith("/info")
    assert len(urls) == 2


def test_cdk_reads_ocr_after_confirming_a_public_licence(monkeypatch):
    info = {"providedByLicenses": ["public"], "data": {"ocr": {"text": True}}}
    urls = _network(monkeypatch, [_read("item.json"), json.dumps(info), _read("ocr.txt")])
    assert kr.ocr(PID, library="cdk")["text"] == _read("ocr.txt")
    assert urls[1].endswith("/info")
    assert urls[2].endswith("/ocr/text")


def test_ocr_of_a_public_page(monkeypatch):
    urls = _network(monkeypatch, [_read("item.json"), _read("ocr.txt")])
    d = kr.ocr(PID)
    assert d["text"] == _read("ocr.txt") and "Dvořák" in d["text"]
    assert parse_qs(urlsplit(urls[0]).query)["q"] == ['pid:"' + PID + '"']
    assert urlsplit(urls[1]).path.endswith("/items/uuid%3A81d9edc5-435f-11dd-b505-00145e5790ea/ocr/text")


def test_ocr_normalises_line_endings_and_strips_the_bom(monkeypatch):
    _network(monkeypatch, [_read("item.json"), "﻿První řádek\r\nDruhý řádek\r\n"])
    assert kr.ocr(PID)["text"] == "První řádek\nDruhý řádek\n"


@pytest.mark.parametrize("accessibility", ["private", None])
def test_ocr_of_a_private_or_unknown_page_is_not_fetched(monkeypatch, accessibility):
    d = copy.deepcopy(_data("item"))
    # A public licence must not stand in for explicitly public accessibility.
    d["response"]["docs"][0]["accessibility"] = accessibility
    urls = _network(monkeypatch, [json.dumps(d)])
    with pytest.raises(ValueError, match="explicitly public"):
        kr.ocr(PID)
    assert len(urls) == 1


def test_ocr_of_another_model_is_not_fetched(monkeypatch):
    urls = _network(monkeypatch, [_read("maps.json")])
    with pytest.raises(ValueError, match="single page"):
        kr.ocr(_data("maps")["response"]["docs"][0]["pid"])
    assert len(urls) == 1


def test_missing_item(monkeypatch):
    _network(monkeypatch, ['{"response":{"docs":[],"numFound":0}}'])
    with pytest.raises(ValueError, match="Item not found"):
        kr.item(PID)


@pytest.mark.parametrize("argv,fixture,key", [
    (["search", "Dvořák", "--json"], "search.json", "celkem"),
    (["--json", "title", "Blatná"], "title.json", "celkem"),
    (["item", PID, "--json"], "item.json", "pid"),
])
def test_cli_json(monkeypatch, capsys, argv, fixture, key):
    _network(monkeypatch, [_read(fixture)])
    assert kr.main(argv) == 0
    out = capsys.readouterr()
    assert key in json.loads(out.out) and out.err == ""


def test_cli_text_listing(monkeypatch, capsys):
    _network(monkeypatch, [_read("search.json")])
    assert kr.main(["search", "Dvořák"]) == 0
    out = capsys.readouterr().out
    assert "Found 503" in out and "Národní listy" in out
    assert "[Dvořák]" in out and "Licences: public" in out


def test_cli_error_without_a_traceback(monkeypatch, capsys):
    _network(monkeypatch, ["not JSON"])
    assert kr.main(["search", "Dvořák"]) == 2
    assert "Error" in capsys.readouterr().err


def test_a_brake_stop_is_not_swallowed(monkeypatch):
    def stop(url):
        raise SystemExit(3)
    monkeypatch.setattr(kr, "_fetch", stop)
    with pytest.raises(SystemExit) as e:
        kr.main(["search", "Dvořák"])
    assert e.value.code == 3


def test_another_library_sets_both_the_api_and_the_links(monkeypatch):
    monkeypatch.setitem(kr.LIBRARIES, "example", "https://library.example")
    urls = _network(monkeypatch, [_read("title.json")])
    h = kr.search("Blatná", library="example", titles=True)
    assert urls[0].startswith("https://library.example/search/api/client/v7.0/search?")
    assert h["vysledky"][0]["odkaz"].startswith("https://library.example/uuid/")
