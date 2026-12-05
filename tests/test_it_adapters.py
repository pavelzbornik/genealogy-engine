"""Tests for Italian archive adapters (engine/adapters/it/), polite-fetch rules and log coverage."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.it import (
    birth_window,
    given_name_variants,
    holdings,
    parse_children,
    parse_detail_text,
    parse_search,
    search_pages,
)
from engine.core.history import log_coverage
from engine.core.ontology import load_ontology
from engine.core.scaffold import init_workspace
from engine.core.writer import append_search_log

SEARCH_JSON = {"data": {"countTotal": 3, "units": [{"items": [
    {"title": "Comune di Introd", "route": "https://archivinazionali.cultura.gov.it/it/luogo-di-conservazione/-/sc/view/12248454"},
    {"title": "Comune di Introd (1576-1929)", "route": "https://archivinazionali.cultura.gov.it/it/patrimonio-documentario/-/ca/view/12249534"},
    {"title": "Inventario dell'archivio storico del Comune di Introd", "route": "https://archivinazionali.cultura.gov.it/it/guida-ed-inventario/-/sdr/view/12249519"},
]}]}}

CHILDREN_JSON = {"status": "success", "data": {"nodi": [
    {"id": "12249543", "title": "Deliberazioni", "data": {"estremiCronologici": ["1816 - 1959"]},
     "hasChildren": False, "type": "Serie", "hasOggettiDigitali": False},
    {"id": "12249615", "title": "Liste di leva e affari militari", "data": {"estremiCronologici": ["1792 - 1899"]},
     "hasChildren": False, "type": "Serie", "hasOggettiDigitali": False},
]}}

BASE_CA = "https://archivinazionali.cultura.gov.it/it/patrimonio-documentario/-/ca/view/"

DETAIL_HTML = """<html><head><title>x</title><script>var a=1;</script></head><body>
<h1>Liste di leva e affari militari</h1>
<dl><dt>Estremi cronologici</dt><dd>1792 - 1899</dd>
<dt>Consistenza</dt><dd>Integrazione alla descrizione 5 regg. e 46 docc.</dd>
<dt>Ambiti e contenuto</dt><dd>Comprende in particolare: - Liste di leva (cl. 1792-1899)</dd>
<dt>Condizioni di accesso e di utilizzo</dt><dd>Condizioni di accesso Note: a richiesta</dd>
<dt>Compilatori</dt><dd>Tealdi Elisa</dd></dl></body></html>"""


def test_parse_search_classifies_routes():
    items = parse_search(SEARCH_JSON)
    assert [(i["kind"], i["id"]) for i in items] == [
        ("place", "12248454"), ("fonds", "12249534"), ("finding_aid", "12249519")]
    assert items[1]["ark"] == "https://n2t.net/ark:/22580/ca_12249534"


def test_parse_children_and_detail():
    nodes = parse_children(CHILDREN_JSON)
    assert nodes[1] == {"id": "12249615", "title": "Liste di leva e affari militari", "years": "1792-1899",
                        "type": "Serie", "has_children": False, "digital": False,
                        "url": "https://archivinazionali.cultura.gov.it/it/patrimonio-documentario/-/ca/view/12249615"}
    det = parse_detail_text(DETAIL_HTML)
    assert det["extent"] == "5 regg. e 46 docc."
    assert det["access"] == "a richiesta"
    assert det["content"].startswith("Comprende in particolare")


def test_holdings_walks_fonds_with_injected_fetchers():
    calls = []

    def fetch_json(url):
        calls.append(url)
        if "multiple_search" in url:
            return SEARCH_JSON
        if url.endswith("entitaId=12249534"):
            return CHILDREN_JSON
        raise AssertionError(url)

    def fetch_text(url):
        calls.append(url)
        assert url.endswith("/12249615")
        return DETAIL_HTML

    res = holdings("Introd", fetch_json=fetch_json, fetch_text=fetch_text, match="leva")
    fonds = res["fonds"][0]
    assert fonds["id"] == "12249534"
    leva = [n for n in fonds["children"] if n["id"] == "12249615"][0]
    assert leva["detail"]["access"] == "a richiesta"
    assert res["coverage"] == [{
        "repository": "Comune di Introd", "collection": "Liste di leva e affari militari",
        "ref": "SIAS 12249615", "years": "1792-1899", "checked": "catalog", "access": "on_request",
        "url": "https://n2t.net/ark:/22580/ca_12249615"}]
    # Only the matching series detail page is fetched; Deliberazioni is not.
    assert not any(c.endswith("/12249543") for c in calls)


def test_birth_window_and_name_variants():
    assert birth_window(35, "1911-06-09") == ("1875-06-10", "1876-06-09")
    assert birth_window(37, "1913-05-13") == ("1875-05-14", "1876-05-13")
    v = given_name_variants("Michel Léonard")
    assert "Michele" in v["it"] and "Leonardo" in v["it"]
    assert "Michael" in v["la"] and "Leonardus" in v["la"]
    assert "Orsola" in given_name_variants("Ursule")["it"]
    assert "Lorenzo" in given_name_variants("Laurent")["it"]
    assert given_name_variants("Xyzzy") == {"it": [], "la": []}


def test_search_pages_is_accent_insensitive_with_context():
    pages = ["Indice\nfoo", "Registrazioni dei Morti\nn. 2  1670-1686  collocazione 15\naltro",
             "Registrazioni di Battesimo n. 1 1582-1624"]
    hits = search_pages(pages, ["morti", "1670"], context=1)
    assert [(h["page"], h["line"]) for h in hits] == [(2, 1)]
    assert "collocazione 15" in hits[0]["text"]
    assert search_pages(pages, ["battésimo"])[0]["page"] == 3


def test_italian_ontology_overlay_loads():
    ont = load_ontology(["it"])
    assert "it" in ont.adapters
    assert "comune" in ont.adapters["it"]["jurisdiction_kinds"]


def test_slusne_italian_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSNE_STAV", str(tmp_path))
    sys.path.insert(0, str(ROOT / "engine" / "adapters" / "common"))
    import slusne
    for url in ("https://antenati.cultura.gov.it/search-registry/?localita=Introd",
                "https://beweb.chiesacattolica.it/istituti/",
                "https://www.familysearch.org/en/search/catalog/results",
                "https://archiviodistatotorino.cultura.gov.it/fondi/?id=509000"):
        with pytest.raises(slusne.Stopped):
            slusne.check_banned(slusne.urlsplit(url).hostname, url)
    slusne.check_banned("archiviodistatotorino.cultura.gov.it",
                 "https://archiviodistatotorino.cultura.gov.it/ruoli-matricolari-distretto-militare-di-torino/")
    slusne.check_banned("iiif-antenati.cultura.gov.it", "https://iiif-antenati.cultura.gov.it/iiif/2/x/full/full/0/default.jpg")
    assert slusne._site_group("iiif-antenati.cultura.gov.it")[1] == (3.0, 1.0)
    assert slusne._site_group("archivinazionali.cultura.gov.it")[1] == (3.0, 3.0)


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    res = init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                         root_sex="M", root_birth_year=1890)
    return str(ws), res["root_person_id"]


def test_log_coverage_validation_and_listing(tmp_path):
    root, pid = _workspace(tmp_path)
    cov = {"repository": "Comune di Introd", "collection": "Liste di leva", "ref": "SIAS 12249615",
           "years": "1792-1899", "checked": "catalog", "access": "on_request"}
    append_search_log(root, {"id": "log_a", "date": "2026-12-05", "outcome": "limited", "text": "catalogue",
                             "persons": [{"id": pid, "role": "searched", "how": "id"}], "coverage": [cov]})
    with pytest.raises(ValueError, match="checked"):
        append_search_log(root, {"id": "log_b", "outcome": "limited", "text": "x",
                                 "persons": [{"id": pid, "role": "searched", "how": "id"}],
                                 "coverage": [dict(cov, checked="glanced")]})
    with pytest.raises(ValueError, match="not_found"):
        append_search_log(root, {"id": "log_c", "outcome": "not_found", "text": "x",
                                 "persons": [{"id": pid, "role": "searched", "how": "id"}], "coverage": [cov]})
    append_search_log(root, {"id": "log_d", "date": "2026-12-06", "outcome": "not_found", "text": "read",
                             "persons": [{"id": pid, "role": "searched", "how": "id"}],
                             "coverage": [dict(cov, collection="Nati 1876", checked="register", access="browser")]})
    rows = log_coverage(root)
    assert [(r["log_id"], r["collection"]) for r in rows] == [("log_a", "Liste di leva"), ("log_d", "Nati 1876")]
    assert [r["log_id"] for r in log_coverage(root, access="on_request")] == ["log_a"]
    assert log_coverage(root, person_id=pid)[0]["person_ids"] == [pid]


def test_it_iiif_volume_entry_names_italian_archive(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("SLUSNE_STAV", str(tmp_path))
    from engine.__main__ import main
    from engine.adapters.fr import iiif as iiif_mod
    monkeypatch.setattr(iiif_mod, "fetch_manifest",
                        lambda url: iiif_mod.parse_manifest({"@context": "", "label": "Nati 1876", "sequences": []}, url))
    assert main(["it", "iiif", "https://dam-antenati.cultura.gov.it/antenati/containers/x/manifest",
                 "--volume-id", "it_introd_n_1876"]) == 0
    entry = json.loads(capsys.readouterr().out)["volume_entry"]
    assert entry["archive"] == "Portale Antenati"


def test_holdings_repository_per_fonds_and_request_cap():
    search = {"data": {"units": [{"items": [
        {"title": "Comune di Introd", "route": BASE_CA + "1"},
        {"title": "Parrocchia di Introd (1600-1900)", "route": BASE_CA + "2"},
    ]}]}}
    kids = {"1": [{"id": "11", "title": "Liste di leva", "hasChildren": False}],
            "2": [{"id": "21", "title": "Liste di leva parrocchiali", "hasChildren": False}]}
    sent = []

    def fetch_json(url):
        sent.append(url)
        return search if "multiple_search" in url else {"data": {"nodi": kids[url.rsplit("=", 1)[1]]}}

    res = holdings("Introd", fetch_json=fetch_json, fetch_text=lambda u: DETAIL_HTML, match="leva")
    assert [c["repository"] for c in res["coverage"]] == ["Comune di Introd", "Parrocchia di Introd"]
    search["data"]["units"][0]["items"][1]["title"] = "Parrocchia di Introd (sezione 2)"
    again = holdings("Introd", fetch_json=fetch_json, fetch_text=lambda u: DETAIL_HTML, match="leva")
    assert again["coverage"][1]["repository"] == "Parrocchia di Introd (sezione 2)"
    assert res["truncated"] is False
    sent.clear()
    capped = holdings("Introd", fetch_json=fetch_json, fetch_text=lambda u: DETAIL_HTML, match="leva", max_nodes=3)
    assert len(sent) + len(capped["coverage"]) <= 3 and capped["truncated"] is True
    sent.clear()
    assert holdings("Introd", fetch_json=fetch_json, max_nodes=0)["truncated"] is True and sent == []


def test_access_kind_restriction_beats_digital_flag():
    from engine.adapters.it import access_kind
    assert access_kind({"access": "non consultabile"}, digital=True) == "blocked"
    assert access_kind({"access": ""}, digital=True) == "browser"
