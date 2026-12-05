"""Tests for the Centre Généalogique du Dauphiné index search (`fr cgd`)."""
from __future__ import annotations

import datetime as dt
import re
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
    assert slusne._site_group("caids.geneabank.org")[1][0] >= 10.0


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
    assert html_path.parent == tmp_path / "work"
    assert re.fullmatch(r"cgd-mar-grizol-bati-goncelin-1760-1770-[0-9a-f]{8}\.html", html_path.name)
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
    assert not (tmp_path / "work").exists() and not (tmp_path / "pracovni").exists()


def test_cli_fr_cgd_prints_rows(tmp_path: Path, monkeypatch, capsys):
    from engine.__main__ import main
    monkeypatch.setattr(cgd, "_fetch_text", FakeSite())
    monkeypatch.setattr(cgd, "_utcnow", lambda: NIGHT)
    rc = main(["--root", str(tmp_path), "fr", "cgd", "mar", "--husband", "GRIZOLET", "--wife", "BATI",
               "--commune", "GONCELIN", "--from", "1768", "--to", "1768"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "GONCELIN: 2" in out and "REVILLET" in out


# ---- review round 1 ----

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_parse_real_saved_result_page():
    page = (FIXTURES / "cgd_deaths_two_results.html").read_bytes().decode("iso-8859-1")
    res = cgd.parse_results(page)
    assert res["count"] == 2 and res["columns"] == ["Année", "Nom"]
    assert [r["Nom"] for r in res["rows"]] == ["BILLET", "SOURD BILLARD"]
    assert all(r["direct_url"].startswith("https://caids.geneabank.org/") for r in res["rows"])
    assert res["warnings"] == []


def test_count_without_parsed_rows_warns():
    res = cgd.parse_results("<html>Il y a 3 r&eacute;ponses <table><tr class=\"x\"><td>1770</td></tr></table></html>")
    assert res["count"] == 3 and res["rows"] == []
    assert any("no rows" in w for w in res["warnings"])


def test_similar_queries_do_not_overwrite_each_other(tmp_path):
    site = FakeSite()
    res = cgd.search(str(tmp_path), "dec", communes=["SAINT PIERRE*", "SAINT PIERRE", "saint pierre"],
                     surname="BATI", year_from=1700, year_to=1750, fetch_text=site, now=NIGHT)
    saved = [r["saved_html"] for r in res["results"]]
    assert len(saved) == 2 and len(set(saved)) == 2  # duplicate commune dropped, wildcard kept apart
    other = cgd.search(str(tmp_path), "dec", communes=["SAINT PIERRE"], mother="BATI",
                       year_from=1700, year_to=1750, fetch_text=FakeSite(), now=NIGHT)
    assert other["results"][0]["saved_html"] not in saved


def test_network_error_mid_run_keeps_earlier_results(tmp_path):
    import urllib.error

    class Flaky(FakeSite):
        def __call__(self, url):
            if "qCommune=THEYS" in url:
                raise urllib.error.URLError("timed out")
            return super().__call__(url)

    res = cgd.search(str(tmp_path), "mar", communes=["GONCELIN", "THEYS", "TENCIN"], husband="X",
                     year_from=1760, year_to=1770, fetch_text=Flaky(), now=NIGHT)
    assert [r["commune"] for r in res["results"]] == ["GONCELIN"]
    assert res["ok"] is False and "THEYS" in res["error"]
    assert res["skipped_communes"] == ["TENCIN"]


def test_html_robots_page_is_refused(tmp_path):
    with pytest.raises(cgd.CgdRefused, match="robots.txt"):
        cgd.search(str(tmp_path), "dec", communes=["A"], surname="X", year_from=1700, year_to=1701,
                   fetch_text=FakeSite(robots="<html><body>Maintenance</body></html>"), now=NIGHT)


def test_larger_crawl_delay_than_the_brake_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(cgd, "_sleep", lambda s: None)
    res = cgd.search(str(tmp_path), "dec", communes=["A"], surname="X", year_from=1700, year_to=1701,
                     fetch_text=FakeSite(robots="User-agent: *\nCrawl-delay: 30\n"), now=NIGHT)
    assert any("Crawl-delay" in w for w in res["warnings"])


def test_saved_page_keeps_its_declared_charset(tmp_path):
    page = (FIXTURES / "cgd_deaths_two_results.html").read_bytes().decode("iso-8859-1")
    site = FakeSite()
    site.pages = {"A": page.encode("iso-8859-1")}
    res = cgd.search(str(tmp_path), "dec", communes=["A"], surname="X", year_from=1700, year_to=1701,
                     fetch_text=site, now=NIGHT)
    raw = (tmp_path / res["results"][0]["saved_html"]).read_bytes()
    assert "Année".encode("iso-8859-1") in raw


# ---- review round 2 minors ----

def test_header_cells_with_attributes_and_uppercase_unquoted_href():
    page = ("Il y a 1 r&eacute;ponse<table><TR class='rowheader'><TH align=center>Ann\xe9e</TH><th>Nom</th>"
            "<th>acc&egrave;s G&eacute;n&eacute;abank</th></TR>"
            "<TR><TD>1770</TD><TD>BILLET</TD><TD><A HREF=https://caids.geneabank.org/x?offset=1>acc</A></TD></TR></table>")
    res = cgd.parse_results(page)
    assert res["rows"] == [{"Année": "1770", "Nom": "BILLET", "direct_url": "https://caids.geneabank.org/x?offset=1"}]


def test_bytes_from_the_fetcher_are_saved_unchanged(tmp_path):
    raw = (FIXTURES / "cgd_deaths_two_results.html").read_bytes()

    def fetch(url):
        return ROBOTS if url.endswith("/robots.txt") else raw

    res = cgd.search(str(tmp_path), "dec", communes=["A"], surname="X", year_from=1700, year_to=1701,
                     fetch_text=fetch, now=NIGHT)
    assert (tmp_path / res["results"][0]["saved_html"]).read_bytes() == raw
    assert res["results"][0]["count"] == 2


def test_brake_stop_mid_run_keeps_partial_results(tmp_path):
    class Stopping(FakeSite):
        def __call__(self, url):
            if "qCommune=THEYS" in url:
                raise SystemExit(3)
            return super().__call__(url)

    res = cgd.search(str(tmp_path), "mar", communes=["GONCELIN", "THEYS", "TENCIN"], husband="X",
                     year_from=1760, year_to=1770, fetch_text=Stopping(), now=NIGHT)
    assert [r["commune"] for r in res["results"]] == ["GONCELIN"]
    assert res["exit_code"] == 3 and res["skipped_communes"] == ["THEYS", "TENCIN"]


def test_larger_crawl_delay_is_waited_out(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(cgd, "_sleep", waits.append)
    cgd.search(str(tmp_path), "dec", communes=["A", "B"], surname="X", year_from=1700, year_to=1701,
               fetch_text=FakeSite(robots="User-agent: *\nCrawl-delay: 30\n"), now=NIGHT)
    assert waits == [20.0]


def test_cli_exit_code_and_output_after_failed_request(tmp_path, monkeypatch, capsys):
    import urllib.error
    from engine.__main__ import main

    class Flaky(FakeSite):
        def __call__(self, url):
            if "qCommune=THEYS" in url:
                raise urllib.error.URLError("timed out")
            return super().__call__(url)

    monkeypatch.setattr(cgd, "_fetch_text", Flaky())
    monkeypatch.setattr(cgd, "_utcnow", lambda: NIGHT)
    rc = main(["--root", str(tmp_path), "fr", "cgd", "mar", "--husband", "X", "--commune", "GONCELIN",
               "--commune", "THEYS", "--from", "1768", "--to", "1768"])
    out = capsys.readouterr().out
    assert rc == 1 and "GONCELIN: 2" in out and "error: THEYS" in out
