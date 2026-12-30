"""Slice 2 review round 1: privacy of placed photos, reader integrity and packaging. Invented data."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core import publication  # noqa: E402
from engine.core.pdf_facts import pdf_facts  # noqa: E402
from engine.core.publication import build_proof  # noqa: E402
from engine.core.publication_approval import answer, approve, shared_files  # noqa: E402
from engine.core.publication_package import package, strip_image_metadata  # noqa: E402
from test_publication import _with_reader  # noqa: E402
from test_publication_flow import _answer_all, renderer  # noqa: E402,F401
import publication_fixture as pf  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401


def _manifest(tmp_path, change):
    folder = tmp_path / "unpacked"
    data = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    change(data)
    (folder / "publication.json").write_text(json.dumps(data), encoding="utf-8")


def _spy_import(monkeypatch, documents=None):
    """Record what the importer is asked to bring in; optionally write documents as the import layer does."""
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace
    calls = []

    def spy(path, ws, *, root_person=None, approved_media=None, extra_media=None, **kwargs):
        calls.append({"approved": approved_media or [], "extra": extra_media or []})
        g = Path(path)
        result = original(str(g if g.is_file() else next(g.glob("*.ged"))), ws, root_person=root_person, **kwargs)
        if documents:
            (Path(ws) / "documents").mkdir(exist_ok=True)
            docs = {}
            for doc_id, rel, caption, people in documents:
                (Path(ws) / "documents" / f"{doc_id}.jpg").write_bytes((pf.FIXTURE / rel).read_bytes())
                docs[doc_id] = {"caption": caption, "person_ids": people, "private": True,
                                "approved_for_book": True, "source": {"path": rel}}
            (Path(ws) / "data" / "documents.json").write_text(json.dumps(docs), encoding="utf-8")
        return result
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", spy)
    return calls


def _restrict_ada(tmp_path):
    """Ada (I2) is restricted, so her parents Will (I7) and Jane (I8) are left out of the shared book. The story and
    the title do not name her family, so the shared book itself can still clear."""
    ged = tmp_path / "unpacked" / "family.ged"
    ged.write_text(ged.read_text(encoding="utf-8").replace("1 NAME Ada /Corran/\n", "1 NAME Ada /Corran/\n1 RESN privacy\n"),
                   encoding="utf-8")
    (tmp_path / "unpacked" / "stories" / "wedding.md").write_text(
        "# The wedding at Brockmere\n\nTom Ashwell married at Brockmere in 1947.\n\n## The miller\n\n"
        "Tom was the son of John Ashwell, the Brockmere miller.\n", encoding="utf-8")
    _manifest(tmp_path, lambda m: m.update(title="The Ashwells"))


# I1 ---------------------------------------------------------------------------------------------------------------

def test_a_restricted_persons_picture_never_reaches_the_importer(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path)
    _manifest(tmp_path, lambda m: m["media"][0].update(rights="permitted", person="@I8@"))   # Jane Hale, RESN
    calls = _spy_import(monkeypatch)
    build_proof(package_zip, tmp_path / "p")
    assert all(e["path"] != "media/brockmere.jpg" for e in calls[-1]["extra"] + calls[-1]["approved"])


def test_a_picture_of_someone_cut_by_the_generation_limit_stays_out(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path)
    _manifest(tmp_path, lambda m: m["media"][0].update(rights="permitted", person="@I5@"))   # John, a grandparent
    calls = _spy_import(monkeypatch)
    build_proof(package_zip, tmp_path / "p", {"generations": 1})
    assert all(e["path"] != "media/brockmere.jpg" for e in calls[-1]["extra"] + calls[-1]["approved"])


# I2 ---------------------------------------------------------------------------------------------------------------

def test_shared_photos_leave_out_ancestors_of_restricted_people(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path)
    _restrict_ada(tmp_path)
    _spy_import(monkeypatch, [("doc_w", "media/tom-1950.jpg", "Will at the forge", ["I7"])])
    build_proof(package_zip, tmp_path / "p")
    shared = (tmp_path / "p" / "work" / "shared" / "book-interior.html")
    assert shared.exists()
    assert "Will at the forge" not in shared.read_text(encoding="utf-8")


# I3 ---------------------------------------------------------------------------------------------------------------

def _approved_package(tmp_path, monkeypatch, settings=None, documents=None, story=None):
    package_zip = _with_reader(monkeypatch, tmp_path)
    if story:
        (tmp_path / "unpacked" / "stories" / "wedding.md").write_text(story, encoding="utf-8")
    _spy_import(monkeypatch, documents)
    out = tmp_path / "p"
    report = build_proof(package_zip, out, settings or {})
    report = _answer_all(out, report)
    result = approve(out, shared_files(report))
    assert result["approved"], result
    return out, report


def test_reader_stories_keep_link_labels_but_no_link_targets(tmp_path, renderer, monkeypatch):
    story = ("# The wedding at Brockmere\n\nTom married [Ada](/person/ada-corran-1924) at "
             "[the mill](https://example.invalid/mill).\n\n## The two families\n\nTom was the son of John.\n")
    out, _ = _approved_package(tmp_path, monkeypatch, story=story)
    edition = Path(package(out, tmp_path / "eds")["path"])
    text = "".join(p.read_text(encoding="utf-8") for p in (edition / "reader" / "stories").glob("*.md"))
    assert "Tom married Ada at the mill." in text
    assert "/person/" not in text and "http" not in text and "](" not in text


# I4, I5 -----------------------------------------------------------------------------------------------------------

def test_the_reader_files_are_part_of_the_approval(tmp_path, renderer, monkeypatch):
    out, report = _approved_package(tmp_path, monkeypatch)
    approved = json.loads((out / "approval.json").read_text(encoding="utf-8"))["files"]
    assert "proof/shared/reader/tree.json" in approved and "proof/shared/reader/contents.json" in approved
    edition = Path(package(out, tmp_path / "eds")["path"])
    assert (edition / "reader" / "tree.json").read_bytes() == (out / "proof/shared/reader/tree.json").read_bytes()


def test_a_changed_reader_file_invalidates_the_approval(tmp_path, renderer, monkeypatch):
    out, _ = _approved_package(tmp_path, monkeypatch)
    with open(out / "proof" / "shared" / "reader" / "tree.json", "a", encoding="utf-8") as f:
        f.write(" ")
    assert package(out, tmp_path / "eds") == {"packaged": False, "reason": "files_changed"}


def test_the_reader_follows_the_edition_that_was_approved(tmp_path, renderer, monkeypatch):
    import engine.core.book_model as bm
    seen = []
    original = bm.build_book_model
    monkeypatch.setattr(bm, "build_book_model", lambda *a, **k: seen.append(k.get("edition")) or original(*a, **k))
    _approved_package(tmp_path, monkeypatch, settings={"edition": "personal"})
    assert "personal" in seen and "general" not in [e for e in seen if e is not None]


def test_packaging_never_publishes_bytes_that_differ_from_the_approval(tmp_path, renderer, monkeypatch):
    out, _ = _approved_package(tmp_path, monkeypatch)
    import engine.core.publication_package as pp
    real_copy = pp.shutil.copyfile

    def tampered(src, dst, *a, **k):
        real_copy(src, dst, *a, **k)
        if str(dst).endswith("book-interior.pdf"):
            with open(dst, "ab") as f:
                f.write(b"%changed")
    monkeypatch.setattr(pp.shutil, "copyfile", tampered)
    assert package(out, tmp_path / "eds") == {"packaged": False, "reason": "files_changed"}
    assert not [p for p in (tmp_path / "eds").glob("*") if p.is_dir()] if (tmp_path / "eds").exists() else True


# I6 ---------------------------------------------------------------------------------------------------------------

def test_quoted_pages_come_from_the_shared_interior(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path)
    _restrict_ada(tmp_path)
    _spy_import(monkeypatch)
    out = tmp_path / "p"
    report = build_proof(package_zip, out)
    shared = pdf_facts((out / "proof" / "shared" / "book-interior.pdf").read_bytes())["pages"]
    proof = pdf_facts((out / "proof" / "book-interior.pdf").read_bytes())["pages"]
    assert shared != proof
    book = next(l for l in report["layouts"] if l["id"] == "book")
    assert book["volumes"][0]["interior_pages"] == shared and book["proof_interior_pages"] == proof


# I7 ---------------------------------------------------------------------------------------------------------------

def test_permitting_a_photo_in_a_plain_tree_zip_imports_it(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path, kind="tree_zip")
    calls = _spy_import(monkeypatch)
    out = tmp_path / "p"
    report = build_proof(package_zip, out)
    decision = next(d for d in report["decisions"] if d["kind"] == "media_rights")
    answer(out, decision["id"], "permit")
    assert [e["path"] for e in calls[-1]["approved"]] == ["media/tom-1950.jpg"]


# I8 ---------------------------------------------------------------------------------------------------------------

def test_metadata_between_jpeg_scans_is_stripped():
    soi, eoi = bytes.fromhex("ffd8"), bytes.fromhex("ffd9")
    sos = bytes.fromhex("ffda0002")
    com = bytes.fromhex("fffe") + (13).to_bytes(2, "big") + b"secret-gps!"
    app = bytes.fromhex("ffe1") + (10).to_bytes(2, "big") + b"Exif\x00\x00XY"
    jpeg = soi + bytes.fromhex("ffdb0004") + b"\x00\x01" + sos + b"scan1\xff\x00data" + com + app + sos + b"scan2" + eoi
    clean = strip_image_metadata(jpeg, ".jpg")
    assert b"secret-gps" not in clean and b"Exif" not in clean
    assert b"scan1\xff\x00data" in clean and b"scan2" in clean and clean.endswith(eoi)


# M2 ---------------------------------------------------------------------------------------------------------------

def test_an_opening_paragraph_after_a_heading_stays_with_its_photos(tmp_path, renderer, monkeypatch):
    story = "## The two families\n\nTom was the son of John Ashwell.\n\nAda came from Fennick.\n"
    package_zip = _with_reader(monkeypatch, tmp_path)
    (tmp_path / "unpacked" / "stories" / "wedding.md").write_text(story, encoding="utf-8")
    _manifest(tmp_path, lambda m: (m["chapters"][0].update(illustrations=[
        {"file": "media/tom-1950.jpg", "section": "The two families", "paragraph": 1}]),
        m["media"][0].update(person="@I1@")))
    _spy_import(monkeypatch, [("doc_t", "media/tom-1950.jpg", "Tom in 1950", ["I1"])])
    build_proof(package_zip, tmp_path / "p")
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    keep = html[html.index('<div class="photo-keep">'):]
    assert keep.index("om was the son of John Ashwell") < keep.index("Tom in 1950") < keep.index("Ada came from")


# #192: the poster states the generations it draws ----------------------------------------------------------------

def test_the_poster_reports_drawn_and_requested_generations_and_its_notes(tmp_path, renderer, monkeypatch):
    from test_publication import _FakeChart, _STATED, _unrestricted_gedcom
    note = "This tree fills a small part of the poster at the largest type the chart uses."
    chart = _FakeChart(dict(_STATED, generations=2, requested_generations=6,
                            warnings=[note, "Showing 2 of the 6 requested generations so the type stays legible.", note]))
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    poster = next(l for l in report["layouts"] if l["id"] == "poster")
    assert poster["generations"] == 2 and poster["requested_generations"] == 6
    notes = [d for d in report["decisions"] if d["kind"] == "chart_note"]
    assert [d["message"] for d in notes] == [note, "Showing 2 of the 6 requested generations so the type stays legible."]
    assert all(d["blocking"] is False for d in notes)


# round 2 --------------------------------------------------------------------------------------------------------

def test_a_shared_photo_of_a_restricted_and_an_open_person_stays_out(tmp_path, renderer, monkeypatch):
    """One OBJE record linked from Tom (open) and Jane (restricted): the importer's refs drop Jane, the publisher
    must still see her from the original tree."""
    package_zip = _with_reader(monkeypatch, tmp_path)
    ged = tmp_path / "unpacked" / "family.ged"
    text = ged.read_text(encoding="utf-8")
    text = text.replace("1 OBJE\n2 FILE media/tom-1950.jpg\n3 FORM jpeg\n2 TITL Tom Ashwell, 1950\n", "1 OBJE @M1@\n")
    text = text.replace("1 NAME Jane /Hale/\n", "1 NAME Jane /Hale/\n1 OBJE @M1@\n")
    text = text.replace("0 TRLR", "0 @M1@ OBJE\n1 FILE media/tom-1950.jpg\n2 FORM jpeg\n1 TITL Two at the mill\n0 TRLR")
    ged.write_text(text, encoding="utf-8")
    calls = _spy_import(monkeypatch)        # the import layer's refs name only Tom, as after dropping Jane
    build_proof(package_zip, tmp_path / "p")
    assert all(e["path"] != "media/tom-1950.jpg" for e in calls[-1]["approved"] + calls[-1]["extra"])


def test_a_stuffed_byte_at_the_start_of_a_scan_does_not_hide_metadata():
    soi, eoi = bytes.fromhex("ffd8"), bytes.fromhex("ffd9")
    sos = bytes.fromhex("ffda0002")
    com = bytes.fromhex("fffe") + (13).to_bytes(2, "big") + b"secret-gps!"
    jpeg = soi + sos + b"\xff\x00\x10\x20scan" + com + sos + b"\xff\x00more" + eoi
    clean = strip_image_metadata(jpeg, ".jpg")
    assert b"secret-gps" not in clean
    assert b"\xff\x00\x10\x20scan" in clean and b"\xff\x00more" in clean and clean.endswith(eoi)


def test_poster_notes_show_on_the_page_and_in_the_summary(tmp_path, renderer, monkeypatch, capsys):
    from test_publication import _FakeChart, _STATED, _unrestricted_gedcom
    from engine.core.publication import print_summary
    from engine.core.publication_server import _page
    note = "Showing 4 of the 6 requested generations so the type stays at 10.0 pt or larger."
    monkeypatch.setattr(publication, "_couple_chart",
                        lambda: _FakeChart(dict(_STATED, generations=4, requested_generations=6, warnings=[note])))
    out = tmp_path / "p"
    report = build_proof(_unrestricted_gedcom(tmp_path), out, {"focus": {"family": "@F1@"}})
    assert note in _page(out, "tok")
    print_summary(report, out)
    assert note in capsys.readouterr().out


def test_builds_render_with_a_fixed_date_and_leave_the_environment_as_it_was(monkeypatch, tmp_path):
    import engine.core.publication as publication
    seen = []
    monkeypatch.setattr(publication, "_build_proof", lambda *a: seen.append(os.environ.get("SOURCE_DATE_EPOCH")) or {})
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    publication.build_proof(tmp_path / "x.ged", tmp_path / "out")
    assert seen == [publication.REPRODUCIBLE_EPOCH] and "SOURCE_DATE_EPOCH" not in os.environ
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1234")
    publication.build_proof(tmp_path / "x.ged", tmp_path / "out")
    assert seen[-1] == "1234" and os.environ["SOURCE_DATE_EPOCH"] == "1234"


# round 3 --------------------------------------------------------------------------------------------------------

_OWNERS_GED = """0 HEAD
1 CHAR {char}
0 @I1@ INDI
1 NAME Tom /Ashwell/
1 OBJE @M1@
0 @I2@ INDI
  1  NAME Jane /Hale/
  1  BIRT
    2  OBJE @M1@
0 @I3@ INDI
1 NAME Ann /Corran/
1 DEAT
2 OBJE
3 FILE media/Cafe\u0301.jpg
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 OBJE
3 FILE MEDIA/WED.JPG
0 @M1@ OBJE
1 FILE media/two.jpg
0 TRLR
"""


@pytest.mark.parametrize("encoding,char", [("utf-8", "UTF-8"), ("utf-16", "UNICODE")])
def test_media_owners_follow_the_importer_parser_resolver_and_decoding(tmp_path, encoding, char):
    """Event-level and indented OBJE links count, file names match as the package reader matches them (NFC,
    casefold), and a UTF-16 tree is read like a UTF-8 one."""
    import unicodedata
    import zipfile
    from engine.core.gedcom_package import open_package, resolve_path
    from engine.core.publication import gedcom_media_owners
    archive = tmp_path / "tree.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("family.ged", _OWNERS_GED.format(char=char).encode(encoding))
        for name in ("media/two.jpg", unicodedata.normalize("NFC", "media/Caf\u00e9.jpg"), "media/wed.jpg"):
            z.writestr(name, (pf.FIXTURE / "media" / "tom-1950.jpg").read_bytes())
    package = open_package(str(archive), str(tmp_path / "x"))
    raw = Path(package.gedcom_path).read_bytes()
    owners = gedcom_media_owners(raw, lambda v: resolve_path(package, v, base="gedcom").get("path"))
    key = publication.media_key
    assert owners[key("media/two.jpg")] == {"I1", "I2"}
    assert owners[key("media/Caf\u00e9.jpg")] == {"I3"}
    assert owners[key("media/wed.jpg")] == {"I1", "I2"}


def test_a_utf16_tree_keeps_a_restricted_owner_of_a_shared_photo(tmp_path, renderer, monkeypatch):
    package_zip = _with_reader(monkeypatch, tmp_path)
    ged = tmp_path / "unpacked" / "family.ged"
    text = ged.read_text(encoding="utf-8")
    text = text.replace("1 NAME Jane /Hale/\n", "1 NAME Jane /Hale/\n1 BIRT\n2 OBJE\n3 FILE media/tom-1950.jpg\n")
    text = text.replace("1 CHAR UTF-8", "1 CHAR UNICODE")
    ged.write_bytes(text.encode("utf-16"))
    calls = _spy_import(monkeypatch)
    build_proof(package_zip, tmp_path / "p")
    assert calls and all(e["path"] != "media/tom-1950.jpg" for e in calls[-1]["approved"] + calls[-1]["extra"])


# intake: the poster layout carries the chart's depth and fit facts as stable codes -------------------------------

def test_the_poster_layout_carries_depth_fit_facts_and_warning_codes(tmp_path, renderer, monkeypatch):
    from test_publication import _FakeChart, _STATED, _unrestricted_gedcom
    notes = ["This tree fills a small part of the poster at the largest type the chart uses. The A4 spread uses "
             "the space better.", "Compact cards: places are left out so the names stay legible at this depth.",
             "Something new the chart says."]
    chart = _FakeChart(dict(_STATED, generations=4, requested_generations=6, recorded_generations={"a": 5, "b": 7},
                            min_pt=10.0, warnings=notes))
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    poster = next(l for l in report["layouts"] if l["id"] == "poster")
    assert poster["generations"] == 4 and poster["requested_generations"] == 6
    assert poster["recorded_generations"] == {"a": 5, "b": 7} and poster["min_pt"] == 10.0
    assert poster["warnings"] == ["poster_underfilled", "compact_cards", "chart_note", "generations_limited"]
    assert poster["notes"] == notes


def test_codes_the_chart_supplies_pass_through_and_a_full_poster_has_no_warnings(tmp_path, renderer, monkeypatch):
    from test_publication import _FakeChart, _STATED, _unrestricted_gedcom
    monkeypatch.setattr(publication, "_couple_chart", lambda: _FakeChart(dict(
        _STATED, generations=6, requested_generations=6, warnings=[])))
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    poster = next(l for l in report["layouts"] if l["id"] == "poster")
    assert poster["warnings"] == [] and poster["notes"] == []
    assert publication.chart_warning_codes({"warning_codes": ["poster_underfilled"],
                                            "warnings": ["This tree fills a small part of the poster."]}) == \
        ["poster_underfilled"]


@pytest.mark.parametrize("where,value", [
    ("illustrations", 3), ("illustrations", "media/tom-1950.jpg"), ("family", ["@F1@"]), ("family", {"id": "@F1@"}),
    ("person", ["@I1@"]), ("person", {"id": "@I1@"}), ("focus.family", ["@F1@"]), ("focus.person", {"x": 1}),
])
def test_malformed_publication_json_values_are_refused_not_raised(where, value):
    """Any JSON value in any field gives a named refusal; an exception would cost the owner the field message."""
    from engine.core.publication_input import validate_manifest
    manifest = json.loads((pf.FIXTURE / "publication.json").read_text(encoding="utf-8"))
    if where in ("illustrations", "family"):
        manifest["chapters"][0][where] = value
    elif where == "person":
        manifest["media"][0]["person"] = value
    else:
        manifest["focus"] = {where.split(".")[1]: value}
    inventory = {"gedcom": "family.ged", "files": {"family.ged", "stories/wedding.md", "media/brockmere.jpg",
                                                   "media/tom-1950.jpg"},
                 "individuals": set(pf.PEOPLE), "families": {"@F1@", "@F2@", "@F3@"},
                 "gedcom_media": {"media/tom-1950.jpg"}}
    refusals = validate_manifest(manifest, inventory, pf.FIXTURE)
    assert refusals and all(r["reason"] for r in refusals)


def test_a_tree_with_no_more_generations_is_not_reported_as_limited():
    """generations_limited means the chart cut generations to fit, not that the tree records no more."""
    shallow = {"generations": 1, "requested_generations": 6, "recorded_generations": {"a": 1, "b": 1}, "warnings": []}
    assert publication.chart_warning_codes(shallow) == []
    cut = dict(shallow, recorded_generations={"a": 5, "b": 2})
    assert publication.chart_warning_codes(cut) == ["generations_limited"]


# PR #195 review threads ------------------------------------------------------------------------------------------

def _story(path, title, paragraphs, lead=None):
    from types import SimpleNamespace
    return SimpleNamespace(path=path, title=title, paragraphs=paragraphs, lead=lead)


def test_reader_stories_with_the_same_file_name_each_keep_their_own_file(tmp_path):
    from types import SimpleNamespace
    from engine.core.publication_package import _reader_stories
    model = SimpleNamespace(chapters=[SimpleNamespace(stories=[
        _story("stories/ashwell/story.md", "The mill", [("p", "Tom ran the mill.")]),
        _story("stories/corran/story.md", "The farm", [("p", "Ada kept the farm.")]),
        _story("stories/Story!.md", "A third", [("p", "A third story.")])])])
    chapters, files = _reader_stories(tmp_path, model, ["I1"])
    slugs = [c["story"] for c in chapters]
    assert len(set(slugs)) == 3 and len(files) == 3
    assert all(re.fullmatch(r"[a-z0-9-]+", s) for s in slugs), slugs     # a reading site routes on URL slugs
    texts = [(tmp_path / "stories" / f"{s}.md").read_text(encoding="utf-8") for s in slugs]
    assert "Tom ran the mill." in texts[0] and "Ada kept the farm." in texts[1] and "A third story." in texts[2]


def test_reader_stories_keep_the_lead_the_book_prints_and_lead_only_stories(tmp_path):
    from types import SimpleNamespace
    from engine.core.publication_package import _reader_stories
    model = SimpleNamespace(chapters=[SimpleNamespace(stories=[
        _story("stories/a.md", "With a lead", [("p", "The body.")], lead="The opening line."),
        _story("stories/b.md", "Lead only", [], lead="Only this."),
        _story("stories/c.md", "Empty", [], lead=None)])])
    chapters, _ = _reader_stories(tmp_path, model, [])
    assert [c["title"] for c in chapters] == ["With a lead", "Lead only"]
    first = (tmp_path / "stories" / "a.md").read_text(encoding="utf-8")
    assert first.index("The opening line.") < first.index("The body.")
    assert "Only this." in (tmp_path / "stories" / "b.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("field,value", [("section", ["x"]), ("section", {"a": 1}), ("section", 3),
                                         ("paragraph", [1]), ("paragraph", {"n": 1}), ("file", ["a"])])
def test_a_placement_with_a_wrong_type_is_refused_not_raised(field, value):
    from engine.core.publication_input import validate_manifest
    manifest = json.loads((pf.FIXTURE / "publication.json").read_text(encoding="utf-8"))
    placement = {"file": "media/tom-1950.jpg", "section": "The two families", "paragraph": 1, field: value}
    manifest["chapters"][0]["illustrations"] = [placement]
    inventory = {"gedcom": "family.ged", "files": {"family.ged", "stories/wedding.md", "media/brockmere.jpg",
                                                   "media/tom-1950.jpg"},
                 "individuals": set(pf.PEOPLE), "families": {"@F1@", "@F2@", "@F3@"},
                 "gedcom_media": {"media/tom-1950.jpg"}}
    refusals = validate_manifest(manifest, inventory, pf.FIXTURE)
    assert any(r["field"].startswith("chapters[0].illustrations[0]") for r in refusals), refusals
