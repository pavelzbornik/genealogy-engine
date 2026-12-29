"""One fictional workspace through the private tools and the files intended for readers."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core.charts import CHART_KINDS, render_chart
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.desk import Desk
from engine.core.export_gedcom import export_gedcom, export_gedcom_bundle
from privacy_family import create, withdraw


@pytest.fixture
def family(tmp_path):
    root = tmp_path / "family"
    create(root)
    return root


def database(root):
    return closing(connect_db(default_db_path(str(root)), read_only=True))


def visitor_index(root):
    with database(root) as con:
        return sorted(tuple(row) for row in con.execute("SELECT * FROM visitor_fts"))


def test_withdrawal_updates_visitor_search_and_keeps_private_evidence(family, monkeypatch):
    monkeypatch.setenv("GENEALOGY_DESK_FAMILY_ORIGIN", "https://fixture.test")
    before = str(visitor_index(family))
    assert "Millwrights" in before and "Ashwell" in before
    assert "Sealed" not in before
    withdraw(family)
    after = visitor_index(family)
    assert "Ashwell" in str(after)
    assert not re.search("Millwrights|Mary|Jane|Sealed|1948", str(after))
    sync_db(str(family), force=True)
    assert visitor_index(family) == after

    for term, hit in [("Sealedtitle", "millcase"), ("Sealedsearch", "log_hidden"), ("Sealednote", "I4")]:
        result = subprocess.check_output([sys.executable, str(ROOT / "cli.py"), "--root", str(family),
                                          "search", term], text=True)
        assert hit in result
    with closing(Desk(str(family), default_db_path(str(family)))) as desk:
        def person(pid):
            return desk({"op": "person", "value": pid})["person"]

        for pid, name in [("I4", "Mary Ashwell"), ("I8", "Jane Hale")]:
            assert person(pid)["full_name"] == name
            assert not person(pid)["family_url"]
        assert person("I1")["family_url"].startswith("https://fixture.test/")
        assert person("I3")["birth_year"] == 1948
        assert "Mary Ashwell" in str(person("I1")["related"])
        detail = desk({"op": "question", "value": "millcase"})["detail"]
        assert detail["title"] == "Sealedtitle"
        assert "Sealedreply" in str(detail["events"])


def assert_shared(text, source):
    forbidden = re.search(r"\bMary\b|\bJane\b|\bHale\b|Sealed|bookonly|\bp-I[48]\b|\b(?:1981|1898|1975|1948)\b",
                          text, re.I)
    assert not forbidden, (source, forbidden)


def test_gedcom_profiles_and_bundled_media(family, tmp_path):
    with database(family) as con:
        # Even the full export respects source restrictions.
        full = export_gedcom(con, privacy="full")
        assert "Mary /Ashwell/" in full and "Sealednote" in full
        assert "Jane" not in full and "1948" not in full
        for profile in ("web", "private"):
            target = tmp_path / (profile + ".zip")
            export_gedcom_bundle(con, target, family, privacy=profile, today_year=2026)
            with zipfile.ZipFile(target) as bundle:
                assert sorted(bundle.namelist()) == ["media/mill.jpg", "rodokmen.ged"]
                assert bundle.read("media/mill.jpg") == (family / "crops/mill.jpg").read_bytes()
                tree = bundle.read("rodokmen.ged").decode()
            assert_shared(tree, profile)
            assert "Tom /Ashwell/" in tree and "1 CHIL " in tree
            assert "1 NAME Protected person" in tree and "1 NAME Living person" in tree
            assert ("Ned /Ashwell/" in tree) == (profile == "web")  # Died in 2015.


def test_shared_chart_kinds_and_book(family, tmp_path):
    from engine.core.export_book import export_book

    with database(family) as con:
        for kind in CHART_KINDS:
            path = tmp_path / (kind + ".html")
            person = "I3" if kind in {"bowtie", "fan", "pedigree"} else "I1"
            report = render_chart(con, family, str(path), kind=kind, audience="shared",
                                  person="ashwell" if kind == "branch-tree" else person)
            assert not report["unsupported"], (kind, report)
            assert report["clearance"] == [], kind
            markup = path.read_text(encoding="utf-8")
            assert "Ashwell" in markup, kind
            assert_shared(markup, kind)
        path = tmp_path / "book.html"
        report = export_book(con, family, str(path), rendition="shared")
        assert report["privacy"]["clearance"] == "passed"
        assert report["privacy"]["restricted"] == report["privacy"]["restricted_events"] == 1
        book = path.read_text(encoding="utf-8")
        assert "Tom Ashwell" in book and "Ned Ashwell" in book
        assert_shared(book, "book")


@pytest.mark.parametrize("profile,full", [("print", False), ("print", True), ("mobile", False)])
def test_shared_research_list_after_withdrawal(family, tmp_path, profile, full):
    from engine.core.export_book import export_book

    for published in (True, False):
        if not published:
            withdraw(family)
        with database(family) as con:
            path = tmp_path / "questions.html"
            export_book(con, family, str(path), rendition="shared", profile=profile, editorial={"full_research": full})
        text = path.read_text(encoding="utf-8")
        assert ("Millwrights at Brockmere" in text) == published
        assert ("Check the millrace" in text) == (published and (full or profile == "mobile"))
        assert not re.search("Sealedquestion|Sealedliving|Sealedtitle|Sealedstep", text)


def test_restricted_birth_evidence_stays_private(family, tmp_path):
    from engine.core.book_model import build_book_model
    from engine.core.export_book import export_book

    with database(family) as con:
        assert con.execute("SELECT title FROM records WHERE id = 'sealedbirth'").fetchone()[0] == "Sealedcertificate"
        assert_shared(export_gedcom(con, privacy="web"), "GEDCOM evidence")
        model = build_book_model(con, family, rendition="shared", editorial={
            "records": {"sealedbirth": {"publication": "both"}}})
        assert "https://example.invalid/sealedbirth" in model.withheld_urls
        assert "sealedbirth" not in model.source_no_by_record
        path = tmp_path / "evidence.html"
        export_book(con, family, str(path), rendition="shared")
        assert_shared(path.read_text(encoding="utf-8"), "book evidence")
