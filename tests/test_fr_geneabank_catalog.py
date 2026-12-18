"""Tests for the GeneaBank coverage catalog (`fr geneabank`)."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.adapters.fr import cgd, geneabank_catalog as gbk

SAMPLE_HTML = """<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"><title>GeneaBank</title></head>
<body>
<table class="nav-table"><tr><td>Ignored navigation table</td></tr></table>

<H3>France - 38</H3>
<TABLE class="gbk-data-table" border="1">
<tr><th>Lieu</th><th>Type</th><th>D&eacute;but</th><th>Fin</th><th>Nombre d'actes</th><th>D&eacute;pos&eacute; par:</th></tr>
<tr><td>&Eacute;chirolles</td><td>Bapt&ecirc;mes</td><td>1650</td><td>1792</td><td>1&nbsp;170</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
<tr><td>Saint-&Eacute;tienne-de-Crossey</td><td>Mariages</td><td>1680</td><td>1800</td><td>432</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
<tr><td>Grenoble (Me Bernard, notaire)</td><td>Contrats de mariage</td><td>1710</td><td>1755</td><td>2&nbsp;345</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
<tr><td>Grenoble (Me Bernard, notaire)</td><td>Testaments</td><td>1720</td><td>1760</td><td>89</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
<tr><td>Goncelin</td><td>Mariages</td><td>1700</td><td>1792</td><td>1&nbsp;024</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
<tr><td>Goncelin</td><td>D&eacute;c&egrave;s</td><td>1793</td><td>1850</td><td>615</td><td><a href="https://www.geneabank.org/gensocs/cgd.html">CGDauphin&eacute;</a></td></tr>
</TABLE>

<H3>France - 73</H3>
<TABLE class='gbk-data-table'>
<tr><td>Lieu</td><td>Type</td><td>Début</td><td>Fin</td><td>Nombre d'actes</td><td>Déposé par:</td></tr>
<tr><td>Petit-C\u0153ur</td><td>S&eacute;pultures</td><td>1690</td><td>1790</td><td>12&nbsp;345</td><td><a href="https://www.geneabank.org/gensocs/cgs.html">CGS</a></td></tr>
</TABLE>

<H3>France - 2A</H3>
<TABLE class="gbk-data-table">
<tr><td>Ajaccio</td><td>Mariages</td><td>1750</td><td></td><td>-</td><td>CG Corse</td></tr>
</TABLE>

<H3>Belgique - Hainaut</H3>
<TABLE class="gbk-data-table">
<tr><td>Tournai</td><td>Bapt&ecirc;mes</td><td>1600</td><td>1795</td><td>4&nbsp;500</td><td><a href="https://www.geneabank.org/gensocs/be.html">AGFH</a></td></tr>
</TABLE>

<H3>Suisse</H3>
<TABLE class="gbk-data-table">
<tr><td>Gen&egrave;ve</td><td>Mariages</td><td>1550</td><td>1798</td><td>8&nbsp;910</td><td><a href="https://www.geneabank.org/gensocs/ch.html">SGG</a></td></tr>
</TABLE>
</body>
</html>
"""

# Note: Petit-Cœur uses UTF-8 or HTML entity &#339; because œ is not in iso-8859-1.
SAMPLE_HTML_LATIN1 = SAMPLE_HTML.replace("\u0153", "&#339;").encode("iso-8859-1")

NIGHT = dt.datetime(2026, 12, 6, 2, 0, tzinfo=dt.timezone.utc)
CGD_ROBOTS = "User-agent: *\nCrawl-delay: 10\nVisit-time: 0100-0645\n"
CGD_EMPTY = b"<HTML><body><h3>Pas de r&eacute;ponse</h3></body></HTML>"


def _write_sample(tmp_path: Path, name: str = "catalog.html") -> Path:
    p = tmp_path / name
    p.write_bytes(SAMPLE_HTML_LATIN1)
    return p


def test_parse_html_handles_accents_nbsp_sections_notaries_and_links():
    rows = gbk.parse_catalog_html(SAMPLE_HTML_LATIN1)
    assert len(rows) == 10

    ech = rows[0]
    assert ech["country"] == "France"
    assert ech["dept"] == "38"
    assert ech["place"] == "Échirolles"
    assert ech["record_type"] == "Baptêmes"
    assert ech["year_start"] == 1650
    assert ech["year_end"] == 1792
    assert ech["act_count"] == 1170
    assert ech["association"] == "CGDauphiné"
    assert ech["association_url"] == "https://www.geneabank.org/gensocs/cgd.html"

    notary = rows[2]
    assert notary["place"] == "Grenoble (Me Bernard, notaire)"
    assert notary["record_type"] == "Contrats de mariage"
    assert notary["act_count"] == 2345

    savoie = rows[6]
    assert savoie["country"] == "France"
    assert savoie["dept"] == "73"
    assert savoie["place"] == "Petit-Cœur"
    assert savoie["record_type"] == "Sépultures"
    assert savoie["act_count"] == 12345

    corse = rows[7]
    assert corse["country"] == "France"
    assert corse["dept"] == "2A"
    assert corse["year_start"] == 1750
    assert corse["year_end"] is None
    assert corse["act_count"] is None
    assert corse["association"] == "CG Corse"
    assert corse["association_url"] == ""

    belgium = rows[8]
    assert belgium["country"] == "Belgique"
    assert belgium["dept"] == "Hainaut"

    swiss = rows[9]
    assert swiss["country"] == "Suisse"
    assert swiss["dept"] == ""
    assert swiss["place"] == "Genève"


def test_status_when_missing(tmp_path: Path):
    st = gbk.catalog_status(str(tmp_path))
    assert st["exists"] is False
    assert st["fetched_at"] is None
    assert st["row_count"] == 0
    assert st["db_path"].endswith("geneabank_catalog.sqlite")


def test_refresh_from_file_creates_sqlite_with_metadata_and_indexes(tmp_path: Path):
    sample = _write_sample(tmp_path)
    summary = gbk.refresh_catalog(str(tmp_path), file_path=str(sample))
    assert summary["row_count"] == 10
    assert summary["departments"] == 4  # France-38, France-73, France-2A, Belgique-Hainaut (Suisse has no dept)
    assert summary["associations"] == 5  # CGD, CGS, CG Corse, AGFH, SGG
    assert summary["fetched_at"]
    db_file = Path(summary["db_path"])
    assert db_file.is_file()

    with sqlite3.connect(db_file) as conn:
        assert conn.execute("PRAGMA application_id").fetchone()[0] == gbk.APPLICATION_ID
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        assert meta["row_count"] == "10"
        assert meta["fetched_at"] == summary["fetched_at"]
        assert meta["source_url"]
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert "idx_entries_country_dept" in indexes
        assert "idx_entries_place" in indexes
        assert "idx_entries_type" in indexes
        assert "idx_entries_years" in indexes
        assert "idx_entries_association" in indexes

    st = gbk.catalog_status(str(tmp_path))
    assert st["exists"] is True
    assert st["row_count"] == 10
    assert st["fetched_at"] == summary["fetched_at"]


def test_refresh_live_respects_robots_txt(tmp_path: Path):
    calls = []

    def fake_fetch(url: str) -> bytes:
        calls.append(url)
        if url.endswith("/robots.txt"):
            return b"User-agent: *\nDisallow: /cgi-bin/\n"
        return SAMPLE_HTML_LATIN1

    with pytest.raises(gbk.GeneaBankRefused, match="robots.txt"):
        gbk.refresh_catalog(str(tmp_path), fetch_bytes=fake_fetch)
    assert len(calls) == 1  # never fetched the catalog URL

    calls.clear()

    def allowed_fetch(url: str) -> bytes:
        calls.append(url)
        if url.endswith("/robots.txt"):
            return b"User-agent: *\nAllow: /\n"
        return SAMPLE_HTML_LATIN1

    summary = gbk.refresh_catalog(str(tmp_path), fetch_bytes=allowed_fetch)
    assert summary["row_count"] == 10
    assert len(calls) == 2


def test_search_filters_and_accent_insensitive_matching(tmp_path: Path):
    sample = _write_sample(tmp_path)
    gbk.refresh_catalog(str(tmp_path), file_path=str(sample))

    # Accent-insensitive place substring
    res = gbk.search_catalog(str(tmp_path), place="echirolles")
    assert res["total"] == 1
    assert res["results"][0]["place"] == "Échirolles"

    # Punctuation-insensitive place substring
    res = gbk.search_catalog(str(tmp_path), place="saint etienne")
    assert res["total"] == 1
    assert res["results"][0]["place"] == "Saint-Étienne-de-Crossey"

    # Ligature oe matching œ
    res = gbk.search_catalog(str(tmp_path), place="coeur")
    assert res["total"] == 1
    assert res["results"][0]["place"] == "Petit-Cœur"

    # Notary match
    res = gbk.search_catalog(str(tmp_path), place="bernard", record_type="contrats")
    assert res["total"] == 1
    assert res["results"][0]["record_type"] == "Contrats de mariage"

    # Department case-insensitive
    res = gbk.search_catalog(str(tmp_path), dept="2a")
    assert res["total"] == 1
    assert res["results"][0]["place"] == "Ajaccio"

    # Country filter
    res = gbk.search_catalog(str(tmp_path), country="belgique")
    assert res["total"] == 1
    assert res["results"][0]["dept"] == "Hainaut"

    # Association filter
    res = gbk.search_catalog(str(tmp_path), association="sgg")
    assert res["total"] == 1
    assert res["results"][0]["place"] == "Genève"

    # Point-in-time year overlap
    res = gbk.search_catalog(str(tmp_path), dept="38", place="goncelin", year=1750)
    assert [r["record_type"] for r in res["results"]] == ["Mariages"]

    res = gbk.search_catalog(str(tmp_path), dept="38", place="goncelin", year=1820)
    assert [r["record_type"] for r in res["results"]] == ["Décès"]

    # Open-ended year_end (Ajaccio 1750 - None)
    res = gbk.search_catalog(str(tmp_path), dept="2A", year=1800)
    assert res["total"] == 1

    # Range overlap (--from / --to)
    res = gbk.search_catalog(str(tmp_path), dept="38", place="goncelin", year_from=1790, year_to=1800)
    assert len(res["results"]) == 2  # both 1700-1792 and 1793-1850 overlap 1790-1800

    res = gbk.search_catalog(str(tmp_path), dept="38", place="goncelin", year_from=1600, year_to=1699)
    assert res["total"] == 0

    # Limit and truncated
    res = gbk.search_catalog(str(tmp_path), dept="38", limit=2)
    assert res["total"] == 6
    assert len(res["results"]) == 2
    assert res["truncated"] is True


def test_search_validation_and_missing_cache(tmp_path: Path):
    with pytest.raises(ValueError, match="refresh"):
        gbk.search_catalog(str(tmp_path), dept="38")

    sample = _write_sample(tmp_path)
    gbk.refresh_catalog(str(tmp_path), file_path=str(sample))

    with pytest.raises(ValueError, match="--year"):
        gbk.search_catalog(str(tmp_path), year=1750, year_from=1700)
    with pytest.raises(ValueError, match="--to"):
        gbk.search_catalog(str(tmp_path), year_from=1800, year_to=1700)
    with pytest.raises(ValueError, match="limit"):
        gbk.search_catalog(str(tmp_path), limit=0)


def test_lookup_and_has_coverage_helpers(tmp_path: Path):
    assert gbk.lookup_coverage(str(tmp_path), place="Goncelin", dept="38") is None
    assert gbk.has_coverage(str(tmp_path), place="Goncelin", dept="38") is None

    sample = _write_sample(tmp_path)
    gbk.refresh_catalog(str(tmp_path), file_path=str(sample))

    cov = gbk.lookup_coverage(str(tmp_path), place="Goncelin", dept="38", record_type="mariages", year_from=1760, year_to=1770)
    assert cov is not None
    assert cov["has_coverage"] is True
    assert cov["total"] == 1
    assert cov["year_min"] == 1700
    assert cov["year_max"] == 1792
    assert cov["act_count"] == 1024
    assert gbk.has_coverage(str(tmp_path), place="Goncelin", dept="38", record_type="mariages", year_from=1760, year_to=1770) is True
    assert gbk.has_coverage(str(tmp_path), place="Goncelin", dept="38", record_type="mariages", year_from=1850, year_to=1860) is False


def test_cgd_search_adds_non_blocking_hint_only_when_catalog_cached(tmp_path: Path):
    def fake_fetch(url: str):
        return CGD_ROBOTS if url == cgd.ROBOTS_URL else CGD_EMPTY

    # Without cached catalog: no coverage warning
    res_no_cache = cgd.search(
        str(tmp_path), "mar", communes=["GONCELIN"], husband="TEST", year_from=1850, year_to=1860,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert res_no_cache["ok"] is True
    assert not any("GeneaBank catalog" in w for w in res_no_cache["warnings"])

    # With cached catalog: Goncelin marriages only cover 1700-1792 -> hint warning for 1850-1860
    sample = _write_sample(tmp_path)
    gbk.refresh_catalog(str(tmp_path), file_path=str(sample))

    res_out_of_range = cgd.search(
        str(tmp_path), "mar", communes=["GONCELIN"], husband="TEST", year_from=1850, year_to=1860,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert res_out_of_range["ok"] is True
    assert any("GeneaBank catalog" in w and "1700-1792" in w for w in res_out_of_range["warnings"])

    # With cached catalog and covered range: no coverage warning
    res_covered = cgd.search(
        str(tmp_path), "mar", communes=["GONCELIN"], husband="TEST", year_from=1760, year_to=1770,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert res_covered["ok"] is True
    assert not any("GeneaBank catalog" in w for w in res_covered["warnings"])

    # Burials (`sep`) are listed under `décès` by CGDauphiné in the real catalog
    res_sep_covered = cgd.search(
        str(tmp_path), "sep", communes=["GONCELIN"], surname="TEST", year_from=1800, year_to=1820,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert res_sep_covered["ok"] is True
    assert not any("GeneaBank catalog" in w for w in res_sep_covered["warnings"])

    res_sep_out = cgd.search(
        str(tmp_path), "sep", communes=["GONCELIN"], surname="TEST", year_from=1700, year_to=1750,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert res_sep_out["ok"] is True
    assert any("GeneaBank catalog" in w and "1793-1850" in w for w in res_sep_out["warnings"])

    # Hint scopes to CGDauphiné (does not match another department/association)
    res_other_dept = cgd.search(
        str(tmp_path), "mar", communes=["AJACCIO"], husband="TEST", year_from=1760, year_to=1770,
        fetch_text=fake_fetch, now=NIGHT,
    )
    assert any("GeneaBank catalog" in w and "no marriages coverage" in w for w in res_other_dept["warnings"])


def test_cli_fr_geneabank_end_to_end(tmp_path: Path, capsys):
    # Status before refresh
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "status"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["exists"] is False

    # Search before refresh fails cleanly
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "search", "--dept", "38"])
    assert rc == 1
    assert "refresh" in capsys.readouterr().err

    # Refresh from file
    sample = _write_sample(tmp_path)
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "refresh", "--file", str(sample)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["row_count"] == 10
    assert out["departments"] == 4
    assert out["associations"] == 5

    # Status after refresh
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "status"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["exists"] is True
    assert out["row_count"] == 10

    # Search via CLI
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "search", "--dept", "38", "--place", "bernard", "--type", "testaments"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total"] == 1
    assert out["results"][0]["place"] == "Grenoble (Me Bernard, notaire)"


def test_failed_refresh_preserves_existing_cache_and_unmigrated_workspace(tmp_path: Path):
    (tmp_path / "pracovni").mkdir()
    sample = _write_sample(tmp_path)
    summary = gbk.refresh_catalog(str(tmp_path), file_path=str(sample))
    assert Path(summary["db_path"]).parent.name == "pracovni"

    bad = tmp_path / "empty.html"
    bad.write_text("<html><body>Maintenance</body></html>", encoding="utf-8")
    with pytest.raises(ValueError, match="No GeneaBank catalog rows"):
        gbk.refresh_catalog(str(tmp_path), file_path=str(bad))

    # Original cache is untouched
    st = gbk.catalog_status(str(tmp_path))
    assert st["exists"] is True
    assert st["row_count"] == 10


def test_refuses_symlink_cache(tmp_path: Path):
    work = tmp_path / "work"
    work.mkdir()
    other = tmp_path / "outside.sqlite"
    other.write_bytes(b"")
    (work / gbk.DB_FILENAME).symlink_to(other)
    with pytest.raises(ValueError, match="symlink"):
        gbk.catalog_status(str(tmp_path))


def test_cli_returns_3_when_robots_refuses(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(gbk, "_fetch_bytes", lambda url: b"User-agent: *\nDisallow: /cgi-bin/\n")
    rc = main(["--root", str(tmp_path), "fr", "geneabank", "refresh"])
    assert rc == 3
    assert "robots.txt" in capsys.readouterr().err


def test_relative_root_works_for_status_search_and_lookup(tmp_path: Path, monkeypatch):
    sample = _write_sample(tmp_path)
    monkeypatch.chdir(tmp_path)
    gbk.refresh_catalog(".", file_path=str(sample))
    assert gbk.catalog_status(".")["exists"] is True
    assert gbk.search_catalog(".", dept="38", place="goncelin")["total"] == 2
    assert gbk.has_coverage(".", place="goncelin", dept="38") is True

