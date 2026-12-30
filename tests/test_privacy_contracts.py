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


def test_approval_and_reader_files_follow_portrait_permission(family, tmp_path):
    pytest.importorskip("weasyprint")
    pymupdf = pytest.importorskip("pymupdf")
    from engine.core.publication import build_proof
    from engine.core.publication_approval import answer_all, approve, shared_files
    from engine.core.publication_package import package

    out, dest = tmp_path / "proofs", tmp_path / "editions"
    previous = None
    for permitted in (True, False):
        if not permitted:
            withdraw(family)
        report = build_proof(family, out)
        assert report["verdict"] == "accepted", report["refusals"]
        assert report["counts"]["photos_printed"] == int(permitted)
        assert package(out, dest)["reason"] == "not_approved"
        choices = {"restricted_confirm": "keep_hidden", "owner_review": "reviewed", "privacy_warning": "acknowledged"}
        report = answer_all(out, {d["id"]: choices[d["kind"]] for d in report["decisions"] if d["blocking"]})
        if previous:
            assert approve(out, previous)["reason"] == "files_changed"
        previous = shared_files(report)
        assert approve(out, previous)["approved"]
        result = package(out, dest)
        assert result["packaged"] and result["portraits"] == int(permitted)
        edition = Path(result["path"])
        tree = json.loads((edition / "reader/tree.json").read_text(encoding="utf-8"))
        people = {p["id"]: p for p in tree["people"]}
        assert people["I3"]["display_name"] == "Ned Ashwell"
        assert set(people["I3"]["parent_ids"]) == {"I1", "I2"}
        assert not {"I4", "I8"} & people.keys()
        for person in people.values():
            for field in ("child_ids", "partner_ids", "parent_ids"):
                assert set(person[field]) <= set(people) | {None}
        assert ("portrait" in people["I1"]) == permitted
        assert (edition / "print/manifest.json").is_file()
        assert (edition / "print/book-interior.pdf").is_file()
        assert (edition / "reader/book.pdf").is_file()
        for path in edition.rglob("*"):
            if not path.is_file():
                continue
            assert_shared(path.relative_to(edition).as_posix(), path)
            assert b"Sealedcamera" not in path.read_bytes(), path
            if path.suffix == ".pdf":
                with pymupdf.open(path) as pdf:
                    text = " ".join(page.get_text() for page in pdf)
                    links = [value for page in pdf for link in page.get_links()
                             for value in link.values() if isinstance(value, str)]
                    contents = [text, pdf.metadata, pdf.get_xml_metadata(), pdf.get_toc(), list(pdf.resolve_names()), links]
                    sizes = set()
                    for page in pdf:
                        for image in page.get_images():
                            sizes.add(image[2:4])
                            assert b"Sealedcamera" not in pdf.xref_stream_raw(image[0]), path
                            assert b"Sealedcamera" not in pdf.extract_image(image[0])["image"]
                    if path.name in ("book.pdf", "book-interior.pdf"):
                        # The approved portrait is the fixture's only 240 by 320 image.
                        assert ((240, 320) in sizes) == permitted, path
                        words = " ".join(text.casefold().split())
                        assert "Ashwell" in text
                        assert ("wheelwright portrait" in words) == permitted
                        assert ("millwrights at brockmere" in words) == permitted
                    assert_shared(str(contents), path)
            elif path.suffix != ".jpg":
                assert_shared(path.read_text(encoding="utf-8"), path)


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
    from engine.core.publication_privacy import record_problems

    with database(family) as con:
        assert con.execute("SELECT title FROM records WHERE id = 'sealedbirth'").fetchone()[0] == "Sealedcertificate"
        assert_shared(export_gedcom(con, privacy="web"), "GEDCOM evidence")
        model = build_book_model(con, family, rendition="shared", editorial={
            "records": {"sealedbirth": {"publication": "both"}}})
        assert "https://example.invalid/sealedbirth" in model.withheld_urls
        assert "sealedbirth" not in model.source_no_by_record
        problems = record_problems('<a href="https://example.invalid/sealedbirth">Link</a>', (), (), model.guarded_records)
        assert problems == ["sealedbirth: link to a withheld record"]
        path = tmp_path / "evidence.html"
        export_book(con, family, str(path), rendition="shared")
        assert_shared(path.read_text(encoding="utf-8"), "book evidence")


def test_withheld_sources_leave_no_footnote_or_duplicate_archive_url(family, tmp_path):
    from engine.core.export_book import export_book

    url = "https://example.invalid/sealedbirth"
    story = ("---\ntitle: The mill\n---\n\nThe [water gate](/record/sealedbirth/) is on the "
             f"[old page]({url}). See the [deed](/record/deed/) and [map](https://example.invalid/map).")
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("INSERT INTO stories(path,title,body,source_file) VALUES ('data/story.md','The mill',?,'file')",
                    (story,))
        con.execute("INSERT INTO records(id,kind,title,url,private,source_file) "
                    "VALUES ('deed','other','Mill deed',?,0,'file')", (url,))
        con.execute("INSERT INTO person_records(person_id,record_id,via) VALUES ('I1','deed','file')")
        path = tmp_path / "cited.html"
        for restricted in (True, False):
            if not restricted:
                con.execute("UPDATE persons SET extra_json='{}' WHERE id='I3'")
            export_book(con, family, str(path), rendition="shared")
            text = path.read_text(encoding="utf-8")
            assert "water gate" in text and "Mill deed" in text and 'href="https://example.invalid/map"' in text
            assert ('water gate<a class="sup-ref"' in text) != restricted
            assert (url in text) != restricted
            if restricted:
                assert 'deed<a class="sup-ref" href="#src-' in text
                assert_shared(text, "cited book")
