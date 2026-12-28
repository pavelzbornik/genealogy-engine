"""Tests for engine/adapters/cz/zayt.py (Jewish registers, control registers, familiant books)."""
from __future__ import annotations

import importlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMMON = ROOT / "engine" / "adapters" / "common"
CZ = ROOT / "engine" / "adapters" / "cz"
for p in (str(COMMON), str(CZ)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _import_zayt():
    return importlib.import_module("zayt")


def test_book_slug_accepts_slug_and_url_and_rejects_other_hosts():
    zayt = _import_zayt()
    assert zayt.book_slug("jewish-registers-1784-1949/o-2902") == "jewish-registers-1784-1949/o-2902"
    assert zayt.book_slug("https://zayt.org/collections/jewish-registers-1784-1949/o-2902?p=5") == "jewish-registers-1784-1949/o-2902"
    with pytest.raises(SystemExit):
        zayt.book_slug("https://example.invalid/collections/jewish-registers-1784-1949/o-2902")
    with pytest.raises(SystemExit):
        zayt.book_slug("bad/slug/extra")


def test_parse_book_html_extracts_metadata_and_scans():
    zayt = _import_zayt()
    sample = (
        '{title:"O 1840-1890 (i)",place:"Křivý Dvůr",'
        'alternate_places:["Křivý Dvůr","Malá Studánka"],'
        'vademecum_permalink:"https://vademecum.nacr.cz/vademecum/permalink?xid=abc",'
        'pages:[{page_number:1,url:"https://files.zayt.org/hbma/2902/001/"},'
        '{page_number:2,url:"https://files.zayt.org/hbma/2902/002"}]}'
    )
    info = zayt.parse_book_html(sample)
    assert info["title"] == "O 1840-1890 (i)"
    assert info["place"] == "Křivý Dvůr"
    assert info["places"] == ["Křivý Dvůr", "Malá Studánka"]
    assert info["link"] == "https://vademecum.nacr.cz/vademecum/permalink?xid=abc"
    assert info["scans"] == {
        1: "https://files.zayt.org/hbma/2902/001",
        2: "https://files.zayt.org/hbma/2902/002",
    }


def test_search_retries_without_diacritics_when_empty(monkeypatch, capsys):
    zayt = _import_zayt()
    calls = []

    def fake_query(term, collection):
        calls.append((term, collection))
        if term == "Křivý Dvůr":
            return {"count": 0, "books": []}
        return {
            "count": 1,
            "books": [{
                "full_slug": "familiants/kn-12",
                "title": "Familianti Krivy Dvur",
                "place": "Krivy Dvur",
                "num_pages": 40,
                "vademecum_permalink": "https://vademecum.nacr.cz/p/12",
            }],
        }

    monkeypatch.setattr(zayt, "query_api", fake_query)
    zayt.search("Křivý Dvůr", ["familianti"])
    assert calls == [("Křivý Dvůr", "familianti"), ("Krivy Dvur", "familianti")]
    out = capsys.readouterr().out
    assert "familiants/kn-12" in out
    assert "40 scans" in out


def test_fetch_scan_falls_back_to_partial_on_404(monkeypatch):
    zayt = _import_zayt()
    seen = []

    def fake_get(url):
        seen.append(url)
        if "/partial/" not in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
        return b"tile-bytes"

    monkeypatch.setattr(zayt, "get", fake_get)
    data = zayt.get_scan("https://files.zayt.org/hbma/2902/001/ImageProperties.xml")
    assert data == b"tile-bytes"
    assert seen == [
        "https://files.zayt.org/hbma/2902/001/ImageProperties.xml",
        "https://files.zayt.org/partial/hbma/2902/001/ImageProperties.xml",
    ]


def test_get_stops_brake_on_403_429_503(monkeypatch):
    zayt = _import_zayt()
    stopped = []
    monkeypatch.setattr(zayt.brake, "stop_site", lambda host, reason: stopped.append((host, reason)))

    def fake_urlopen(req, timeout=30):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b""))

    monkeypatch.setattr(zayt.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(urllib.error.HTTPError):
        zayt.get("https://zayt.org/api/books?q={}")
    assert stopped == [("zayt.org", "HTTP 429")]


def test_zoomify_level_and_fractions():
    zayt = _import_zayt()
    level, w, h, start = zayt.zoomify_level(1024, 512, 256, 0)
    assert (w, h) == (1024, 512)
    assert level == 2
    assert start == 1 + 2  # level 0: 1x1=1, level 1: 2x1=2

    assert zayt.parse_fractions("0.1,0.2,0.8,0.9") == (0.1, 0.2, 0.8, 0.9)
    with pytest.raises(SystemExit):
        zayt.parse_fractions("0.5,0.2,0.4,0.9")
