"""Tests for the Centre Généalogique du Dauphiné index search (`fr cgd`)."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.adapters.fr import cgd

ROBOTS = (
    "User-agent: *\nCrawl-delay: 10\nRequest-rate: 1/5 # one page every 5 seconds\n"
    "Visit-time: 0100-0645 # only visit between 1:00 AM and 6:45 AM UT (GMT)\n"
)

MAR_PAGE = """<HTML><body>
Il y a 2 r&eacute;ponses &agrave; votre requ&ecirc;te.
<table border='1' summary='Liste des r&eacute;sultats'>
<tr class='rowheader'><th>Ann\xe9e</th><th>Nom \xe9poux</th><th>Nom \xe9pouse</th><th>acc&egrave;s G&eacute;n&eacute;abank</th></tr>
<tr><td>1781</td><td>REVILLET</td><td>PELLOUX</td><td><center><a href='https://caids.geneabank.org/cgi-bin/cgdauphine/gbk-search.pl?offset=6297035&language=fr&table=marcgd&indexdata=indexmarcgd&title=1'>acc&egrave;s direct</a></center></td></tr>
<tr><td>1768</td><td>GRIZOLET</td><td>BATI</td></tr>

</table>
</BODY></HTML>""".encode("iso-8859-1")

EMPTY_PAGE = b"<HTML><body><H3><h3>Pas de r&eacute;ponse</h3>Avez-vous pens&eacute;...</H3></BODY></HTML>"

NIGHT = dt.datetime(2026, 12, 6, 2, 0, tzinfo=dt.timezone.utc)
DAY = dt.datetime(2026, 12, 6, 14, 0, tzinfo=dt.timezone.utc)


def query_of(url):
    return dict(parse_qsl(urlsplit(url).query))


def test_marriage_url_uses_couple_fields_and_year_range():
    url = cgd.build_search_url("mar", husband="GRIZOLET", husband_given="JOSEPH", wife="BATI",
                               commune="GONCELIN", year_from=1768, year_to=1768)
    assert url.startswith("https://caids.geneabank.org/cgi-bin/cgdauphine/gbk-search.pl?")
    q = query_of(url)
    assert q["table"] == "marcgd" and q["indexdata"] == "indexmarcgd"
    assert q["qNom_époux"] == "GRIZOLET" and q["qPrénoms_époux"] == "JOSEPH" and q["qNom_épouse"] == "BATI"
    assert q["qCommune"] == "GONCELIN" and q["gAnnée"] == "1768" and q["lAnnée"] == "1768"
    assert "%C3%A9" in url  # UTF-8 percent-encoding, as the site's own form sends it


def test_baptism_url_uses_person_and_mother_fields():
    q = query_of(cgd.build_search_url("bap", surname="BOURN*", given="JEAN", mother="SADO*",
                                      year_from=1755, year_to=1775))
    assert q["table"] == "bapcgd" and q["qNom"] == "BOURN*" and q["qPrénoms"] == "JEAN"
    assert q["qNom_mére"] == "SADO*"
    assert "qCommune" not in q


def test_wrong_fields_for_kind_are_rejected():
    with pytest.raises(ValueError, match="--husband"):
        cgd.build_search_url("dec", husband="X", year_from=1700, year_to=1710)
    with pytest.raises(ValueError, match="--surname"):
        cgd.build_search_url("mar", surname="X", year_from=1700, year_to=1710)
    with pytest.raises(ValueError, match="year"):
        cgd.build_search_url("dec", surname="X", year_from=1800, year_to=1700)


def test_parse_results_reads_count_columns_rows_and_direct_link():
    res = cgd.parse_results(MAR_PAGE.decode("iso-8859-1"))
    assert res["count"] == 2
    assert res["columns"] == ["Année", "Nom époux", "Nom épouse"]
    assert res["rows"][0] == {
        "Année": "1781", "Nom époux": "REVILLET", "Nom épouse": "PELLOUX",
        "direct_url": "https://caids.geneabank.org/cgi-bin/cgdauphine/gbk-search.pl?offset=6297035&language=fr&table=marcgd&indexdata=indexmarcgd&title=1",
    }
    assert res["rows"][1]["Nom épouse"] == "BATI" and "direct_url" not in res["rows"][1]


def test_parse_results_no_answer_and_unknown_page():
    assert cgd.parse_results(EMPTY_PAGE.decode("ascii"))["count"] == 0
    assert cgd.parse_results("<html>maintenance</html>")["count"] is None


def test_robots_policy_reads_crawl_delay_and_visit_time():
    policy = cgd.robots_policy(ROBOTS, cgd.build_search_url("dec", surname="X", year_from=1700, year_to=1710))
    assert policy["crawl_delay"] == 10
    assert policy["visit_time"] == (60, 405)


def test_robots_disallow_refuses():
    with pytest.raises(cgd.CgdRefused, match="robots.txt"):
        cgd.robots_policy("User-agent: *\nDisallow: /cgi-bin/\n",
                          cgd.build_search_url("dec", surname="X", year_from=1700, year_to=1710))


def test_slusne_holds_the_host_to_robots_crawl_delay():
    sys.path.insert(0, str(ROOT / "engine" / "adapters" / "common"))
    import slusne
    assert slusne._skupina("caids.geneabank.org")[1][0] >= 10.0


class FakeSite:
    def __init__(self, pages=None, robots=ROBOTS):
        self.robots = robots
        self.pages = pages or {}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return self.robots
        return self.pages.get(query_of(url).get("qCommune", ""), MAR_PAGE).decode("iso-8859-1")


def test_search_checks_robots_first_and_saves_html_and_url(tmp_path: Path):
    site = FakeSite(pages={"THEYS": EMPTY_PAGE})
    res = cgd.search(str(tmp_path), "mar", communes=["GONCELIN", "THEYS"], husband="GRIZOL*", wife="BATI",
                     year_from=1760, year_to=1770, fetch_text=site, now=NIGHT)
    assert site.calls[0] == "https://caids.geneabank.org/robots.txt"
    assert len(site.calls) == 3
    first, second = res["results"]
    assert first["commune"] == "GONCELIN" and first["count"] == 2 and second["count"] == 0
    html_path = tmp_path / first["saved_html"]
    url_path = tmp_path / first["saved_url"]
    assert html_path.parent == tmp_path / "pracovni"
    assert html_path.name == "cgd-mar-grizol-bati-goncelin-1760-1770.html"
    assert "REVILLET" in html_path.read_text(encoding="utf-8")
    assert url_path.read_text(encoding="utf-8").strip() == first["url"]
    assert res["skipped_communes"] == []


def test_search_outside_visit_time_runs_three_queries_and_warns(tmp_path: Path):
    site = FakeSite()
    communes = ["A", "B", "C", "D", "E"]
    res = cgd.search(str(tmp_path), "dec", communes=communes, surname="BATI", year_from=1700, year_to=1750,
                     fetch_text=site, now=DAY)
    assert [r["commune"] for r in res["results"]] == ["A", "B", "C"]
    assert res["skipped_communes"] == ["D", "E"]
    assert any("Visit-time" in w for w in res["warnings"])
    assert len(site.calls) == 4  # robots.txt + 3 searches


def test_search_refused_by_robots_fetches_nothing_else(tmp_path: Path):
    site = FakeSite(robots="User-agent: *\nDisallow: /\n")
    with pytest.raises(cgd.CgdRefused):
        cgd.search(str(tmp_path), "dec", communes=["A"], surname="X", year_from=1700, year_to=1701,
                   fetch_text=site, now=NIGHT)
    assert site.calls == ["https://caids.geneabank.org/robots.txt"]
    assert not (tmp_path / "pracovni").exists()


def test_cli_fr_cgd_prints_rows(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    monkeypatch.setattr(cgd, "_fetch_text", FakeSite())
    monkeypatch.setattr(cgd, "_utcnow", lambda: NIGHT)
    rc = main(["--root", str(tmp_path), "fr", "cgd", "mar", "--husband", "GRIZOLET", "--wife", "BATI",
               "--commune", "GONCELIN", "--from", "1768", "--to", "1768"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "GONCELIN: 2" in out and "REVILLET" in out
