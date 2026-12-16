"""Offline Italian surname checks on synthetic saved pages."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from engine.__main__ import main


GANINO = """<link rel="canonical" href="https://ganino.com/cognomi_italiani_f">
<table><tr><td>FONTERI<br>FONTELLI</td><td>Also mentions Fontello.</td></tr>
<tr><td><b>FONTELLO<br>FONTELLA</b></td><td>Forse da <i>fontana</i> &amp; fonte.</td></tr></table>"""
HISTORY = """<link href="https://www.antenati-italiani.org/it/cognomi/123-fontello" rel="canonical">
<h1>Storia del cognome Fontello</h1>
<table><thead><th>Comune</th><th>Eventi</th><th>Periodo</th></thead>
<tbody><tr><td><a>Villafonte</a>, XX</td><td><a>7</a></td><td>1873-1892</td></tr></tbody></table>
<table><tr><td>Unrelated</td><td>8</td><td>1900</td></tr></table>"""


def query(directory, name="Fontello"):
    return main(["surname", "lookup", name, "--source", "it", "--directory", str(directory)])


def test_separate_sources_and_whole_headwords(tmp_path, capsys):
    (tmp_path / "cognomi_italiani_f.html").write_text(GANINO, encoding="utf-8")
    (tmp_path / "antenati-italiani-fontello.html").write_text(HISTORY, encoding="utf-8")
    assert query(tmp_path, "FONTELLO") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ganino"]["matches"] == [
        {"headword": "FONTELLO", "excerpt": "Forse da fontana & fonte."}
    ]
    assert data["antenati_italiani"]["events"] == [
        {"municipality": "Villafonte, XX", "events": 7, "period": "1873-1892"}
    ]
    assert data["antenati_italiani"]["url"].endswith("/123-fontello")
    assert data["map"]["url"] == "https://www.mappadeicognomi.it/FONTELLO.html"
    assert query(tmp_path, "Fontell") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ganino"]["status"] == "no_exact_match"
    assert data["antenati_italiani"]["status"] == "not_loaded"


def test_default_location_and_unchecked_sources(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    root = tmp_path / "genealogy-engine/it-surnames"
    root.mkdir(parents=True)
    (root / "cognomi_italiani_f.html").write_text(GANINO, encoding="utf-8")
    assert main(["surname", "lookup", "Fontella", "--source", "it"]) == 0
    assert json.loads(capsys.readouterr().out)["ganino"]["matches"][0]["headword"] == "FONTELLA"
    assert query(tmp_path, "D’Àlba") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ganino"]["status"] == "not_loaded"
    assert data["map"]["url"].endswith("D%27%C3%80LBA.html")


@pytest.mark.parametrize("filename,html", [
    ("cognomi_italiani_f.html", GANINO.replace("_f", "_b")),
    ("cognomi_italiani_f.html", "<html>Not a dictionary</html>"),
    ("antenati-italiani-fontello.html", HISTORY.replace("Fontello", "Fontelli")),
    ("antenati-italiani-fontello.html", HISTORY.replace("Eventi", "Nomi")),
    ("antenati-italiani-fontello.html", HISTORY.replace(">7<", ">?<")),
])
def test_wrong_or_unreadable_pages_fail(tmp_path, capsys, filename, html):
    (tmp_path / filename).write_text(html, encoding="utf-8")
    assert query(tmp_path) == 2
    assert filename in capsys.readouterr().err


def test_rejects_mixed_options_and_invalid_names(tmp_path):
    assert query(tmp_path, "../test") == 2
    assert main(["surname", "lookup", "Test", "--source", "it", "--book", "other"]) == 2
    assert main(["surname", "lookup", "Test", "--directory", str(tmp_path)]) == 2


def test_long_grouped_entry_shows_the_requested_name(tmp_path, capsys):
    page = GANINO.replace("Forse da", "Other spelling. " * 60 + "Fontella viene da")
    (tmp_path / "cognomi_italiani_f.html").write_text(page, encoding="utf-8")
    assert query(tmp_path, "Fontella") == 0
    excerpt = json.loads(capsys.readouterr().out)["ganino"]["matches"][0]["excerpt"]
    assert "Fontella viene da fontana" in excerpt and len(excerpt) <= 400


def test_map_uses_plus_for_multiword_names(tmp_path, capsys):
    assert query(tmp_path, "Di  Fontello") == 0
    assert json.loads(capsys.readouterr().out)["map"]["url"].endswith("/DI+FONTELLO.html")


def test_missing_explicit_directory_is_an_error(tmp_path, capsys):
    assert query(tmp_path / "typo") == 2
    assert "typo" in capsys.readouterr().err


def test_italian_thousands_grouping(tmp_path, capsys):
    path = tmp_path / "antenati-italiani-fontello.html"
    path.write_text(HISTORY.replace(">7<", ">1.234<"), encoding="utf-8")
    assert query(tmp_path) == 0
    assert json.loads(capsys.readouterr().out)["antenati_italiani"]["events"][0]["events"] == 1234
    path.write_text(HISTORY.replace(">7<", ">1.23<"), encoding="utf-8")
    assert query(tmp_path) == 2
