"""Offline unit tests for Tier 2 CZ/Central-European adapters (#255, #125, #124, #123, #122, #121, #117)."""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.cz  # noqa: E402,F401


def test_portafontium_census_overview_district_and_houses(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["portafontium.py", "info"])
    pf = importlib.import_module("portafontium")
    monkeypatch.setattr(pf, "ENGINE_ROOT", str(tmp_path))

    overview_html = '<a href="/census/soap-kt/1921/okres-planice">Plánice</a><a href="/census/soap-kt/1910/okres-planice">Plánice</a>'
    district_html = '<a href="/iipimage/12345" title="Neprochovy (Neprachow)">Neprochovy</a> (42 domů, <a href="/iipimage/12399">souhrn</a>)'
    house_html = (
        '<title>Census 1921 Neprochovy (Neprachow) | Porta fontium</title>'
        '<big>Nr. 1</big><a href="/iipimage/12346">Nr. 2</a><a href="/iipimage/12350">Nr. 10</a>'
        '<a href="/iipimage/99999">1910</a>'
        '<img data-iip-path="soap-kt/census/1.jp2"/>'
    )

    def fake_get(url, binary=False):
        if url == "/contents/census":
            return overview_html
        if url.startswith("/census/soap-kt/"):
            return district_html
        if url == "/iipimage/12345":
            return house_html
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(pf, "get", fake_get)

    ov = pf.census_overview()
    assert ov == [("soap-kt", "okres-planice", [1910, 1921])]

    hits = pf.census_search("Neprochovy", "Plánice")
    assert len(hits) == 2
    assert hits[0][2] == 42 and hits[0][3] == "12345"

    rows = pf.census_houses("12345")
    assert [r[0] for r in rows] == ["1", "2", "10"]
    out = capsys.readouterr().out
    assert "1910 -> 99999" in out

    k, fields, scans, _ = pf.info("12345")
    assert k == "12345"
    assert "Nr. 1" in fields["Název"]
    assert scans == ["soap-kt/census/1.jp2"]


def test_consent_gate_blocks_without_tty_consent_and_allows_when_recorded(tmp_path, monkeypatch):
    consent = importlib.import_module("consent")
    monkeypatch.setenv("CONSENT_STATE", str(tmp_path))

    assert consent.has_consent("arolsen", "terms v1") is False
    with pytest.raises(SystemExit) as exc:
        consent.require_consent("arolsen", "Arolsen", "terms v1", "arolsen.py consent")
    assert exc.value.code == 4

    # Non-TTY cannot confirm
    monkeypatch.setattr(consent, "_is_tty", lambda: False)
    with pytest.raises(SystemExit) as exc2:
        consent.confirm_consent("arolsen", "Arolsen", "terms v1", "https://example.test", "arolsen.py consent")
    assert exc2.value.code == 4

    # Interactive TTY with "yes" records consent
    monkeypatch.setattr(consent, "_is_tty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    consent.confirm_consent("arolsen", "Arolsen", "terms v1", "https://example.test", "arolsen.py consent")
    assert consent.has_consent("arolsen", "terms v1") is True
    assert consent.has_consent("arolsen", "terms v2 changed") is False


def test_smoke_test_evaluate_classifies_all_five_statuses():
    st = importlib.import_module("smoke_test")
    assert st.evaluate(0, "count 5", "", "count", False)[0] == "OK"
    assert st.evaluate(3, "", "stopped by brake", "count", False)[0] == "BRAKED"
    assert st.evaluate(4, "", "needs consent", "|", False)[0] == "SKIPPED"
    assert st.evaluate(1, "", "HTTP Error 503", "count", False)[0] == "UNAVAILABLE"
    assert st.evaluate(0, "unexpected html", "", "count", False)[0] == "ERROR"
    cint_cmd = dict((name, cmd) for name, cmd, *_ in st.TESTS)["cintoriny"]
    assert "--surname" in cint_cmd and "--pages" in cint_cmd and "--max" not in cint_cmd


def test_arolsen_date_and_search_parsing(monkeypatch, capsys):
    ar = importlib.import_module("arolsen")
    assert ar.format_date("05/14/1905") == "14. 5. 1905"

    def fake_post(method, data):
        if method == "GetCount":
            return 1
        if method == "GetPersonList":
            return [{
                "ObjId": 42, "LastName": "Novák", "FirstName": "Josef", "MaidenName": "",
                "Dob": "05/14/1905", "PlaceBirth": "Praha", "PrisonerNumber": "1234",
                "Nationality": "Czech", "Signature": "Dachau", "Father": "Jan",
            }]
        return {}

    monkeypatch.setattr(ar, "post", fake_post)
    rows = ar.search("Novák Josef", maxn=10, detail=True)
    assert len(rows) == 1
    out = capsys.readouterr().out
    assert "42 | Novák | Josef | - | 14. 5. 1905 | Praha | 1234 | Czech" in out
    assert "father: Jan" in out


def test_holocaust_parse_results():
    hc = importlib.import_module("holocaust")
    sample = (
        '<div class="victims-wrapper"><p>'
        '<a href="https://www.holocaust.cz/databaze-obeti/obet/1-anna/">Anna Neumannová</a>'
        '<br>* 12. 03. 1890<br>Transport AAs</p></div>'
    )
    rows = hc.parse_results(sample)
    assert rows == [("Anna Neumannová", "* 12. 03. 1890 | Transport AAs", "https://www.holocaust.cz/databaze-obeti/obet/1-anna/")]


def test_mauthausen_parse_entries():
    mh = importlib.import_module("mauthausen")
    sample = (
        '<div class="entry"><h1><a href="https://raumdernamen.mauthausen-memorial.org/p/1">Josef Novak '
        '<span class="years">1905–1942</span></a></h1>'
        '<p class="subtext">Geboren 14.05.1905 Prag<br>Gestorben 02.04.1942 Mauthausen</p></div>'
    )
    rows = mh.parse_entries(sample)
    assert len(rows) == 1
    assert rows[0]["name"] == "Josef Novak"
    assert rows[0]["years"] == "1905–1942"
    assert rows[0]["born"] == "14.05.1905 Prag"


def test_brno_encyklopedie_parse_search_html():
    be = importlib.import_module("brno_encyklopedie")
    sample = '<a href="?acc=profil-osobnosti&load=15#generator" title="B">Břetislav Bakala</a><p>Dirigent v ((Brno|Brně)).</p>'
    rows = be.parse_search_html(sample)
    assert rows == [("person", "Břetislav Bakala", "Dirigent v Brno.", "https://encyklopedie.brna.cz/home-mmb/?acc=profil-osobnosti&load=15")]


def test_cintoriny_date_and_search_parsing(monkeypatch, capsys):
    ci = importlib.import_module("cintoriny")
    assert ci.parse_date("1903", False) == "1903-01-01"
    assert ci.parse_date("1903", True) == "1903-12-31"
    assert ci.parse_date("7. 5. 1903", False) == "1903-05-07"

    sample = (
        "Počet záznamov: 1"
        "<div>Obec/mesto: Bratislava</div>"
        'Cintorín: <a data-cemetery-id="68">Slávičie údolie</a>'
        '<div><a data-grave-id="68002334" data-deceased-id="1">Ján Novák</a></div>'
        "<div>* 01.01.1903</div><div>† 10.05.1975</div><div>72</div>"
    )
    monkeypatch.setattr(ci, "get", lambda path, data=None, binary=False: sample)
    rows = ci.search({"surname": "Novák"}, pages=1)
    assert len(rows) == 1
    assert "Ján Novák | * 01.01.1903 | † 10.05.1975 | 72 | Slávičie údolie (Bratislava) | grave 68:68002334" in rows[0]


def test_arolsen_download_card_fast_fails_403_and_aborts_after_two_timeouts(tmp_path, monkeypatch):
    """v0.13.0: arolsen card download fast-fails on 403/404/429 and aborts after 2 unresponsive pages."""
    import io, urllib.error
    ar = importlib.import_module("arolsen")
    monkeypatch.setattr(ar.time, "sleep", lambda _s: None)
    monkeypatch.setattr(ar, "post", lambda method, data: [
        {"image": "https://collections-server.arolsen-archives.org/1.jpg", "title": "p1", "relatedLink": "en/document/1"},
        {"image": "https://collections-server.arolsen-archives.org/2.jpg", "title": "p2", "relatedLink": "en/document/1"},
        {"image": "https://collections-server.arolsen-archives.org/3.jpg", "title": "p3", "relatedLink": "en/document/1"},
    ])

    # 1. Fast-fail on HTTP 403 without retrying
    calls = {"n": 0}
    def fake_403(req, timeout=20):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b""))
    monkeypatch.setattr(ar._op, "open", fake_403)
    with pytest.raises(SystemExit) as exc:
        ar.download_card("12345", str(tmp_path / "card.jpg"))
    assert "403" in str(exc.value)
    assert calls["n"] == 1

    # 2. Aborts after 2 failed pages instead of requesting page 3
    seen_urls = []
    def fake_timeout(req, timeout=20):
        seen_urls.append(req.full_url)
        raise TimeoutError("timed out")
    monkeypatch.setattr(ar._op, "open", fake_timeout)
    with pytest.raises(SystemExit) as exc2:
        ar.download_card("12345", str(tmp_path / "card2.jpg"))
    assert "not complete" in str(exc2.value).lower() or "incomplete" in str(exc2.value).lower()
    assert not any(u.endswith("/3.jpg") for u in seen_urls)

