"""publication.json version 1: field checks, placement and file assignment (spec: Input, checks 4 and 5)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core.publication_input import check_assignment, resolve_manifest, validate_manifest  # noqa: E402
import publication_fixture as pf  # noqa: E402


def _inventory(folder: Path) -> dict:
    """The inventory the importer's account() will provide; built by hand from the fixture for these unit tests."""
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    return {
        "gedcom": "family.ged",
        "files": files,
        "individuals": set(pf.PEOPLE),
        "families": {"@F1@", "@F2@", "@F3@"},
        "gedcom_media": {"media/tom-1950.jpg"} if "media/tom-1950.jpg" in files and "1 OBJE\n2 FILE media/tom-1950.jpg"
        in (folder / "family.ged").read_text(encoding="utf-8") else set(),
    }


def _check(tmp_path, fault=None):
    folder = pf.build(tmp_path, "folder", fault)
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    return validate_manifest(manifest, _inventory(folder), folder)


def test_the_synthetic_package_passes(tmp_path):
    assert _check(tmp_path) == []


@pytest.mark.parametrize("fault, field, reason", [
    ("wrong_format", "format", "format_unsupported"),
    ("version2", "version", "version_unsupported"),
    ("wrong_tree", "tree", "tree_mismatch"),
    ("shared_audience", "audience", "audience_invalid"),
    ("bad_focus", "focus", "focus_unknown"),
    ("missing_chapter", "chapters[0].file", "missing_file"),
    ("bad_family", "chapters[0].family", "family_unknown"),
    ("missing_family", "chapters[0].family", "family_required"),
    ("bad_illustration", "chapters[0].illustrations[0]", "illustration_undeclared"),
    ("bad_rights", "media[0].rights", "rights_invalid"),
    ("bad_person", "media[1].person", "person_unknown"),
    ("unplaced_media", "media[1]", "media_unplaced"),
])
def test_each_fault_names_its_field(tmp_path, fault, field, reason):
    refusals = _check(tmp_path, fault)
    assert refusals, fault
    assert refusals[0]["field"] == field
    assert refusals[0]["reason"] == reason
    assert refusals[0]["message"]


def test_version_must_be_an_integer(tmp_path):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["version"] = "1"
    assert validate_manifest(manifest, _inventory(folder), folder)[0]["field"] == "version"


def test_checks_run_in_the_published_order(tmp_path):
    folder = pf.build(tmp_path, "folder", "wrong_tree")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["family"] = "@F9@"
    fields = [r["field"] for r in validate_manifest(manifest, _inventory(folder), folder)]
    assert fields[0] == "tree"
    assert "chapters[0].family" in fields


def test_an_unsupported_version_stops_before_any_other_field(tmp_path):
    folder = pf.build(tmp_path, "folder", "version2")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["family"] = "@F9@"
    assert [r["field"] for r in validate_manifest(manifest, _inventory(folder), folder)] == ["version"]


def test_markdown_with_raw_html_or_images_is_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    story = folder / "stories" / "wedding.md"
    for text in ('<script>alert(1)</script>\n', '![view](https://example.invalid/a.jpg)\n', '<iframe src="x"></iframe>\n'):
        story.write_text("# Title\n\n" + text, encoding="utf-8")
        manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
        refusal = validate_manifest(manifest, _inventory(folder), folder)[0]
        assert (refusal["field"], refusal["reason"]) == ("chapters[0].file", "markdown_unsafe")


def test_markdown_must_be_utf8(tmp_path):
    folder = pf.build(tmp_path, "folder")
    (folder / "stories" / "wedding.md").write_bytes("Café\n".encode("latin-1"))
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    assert validate_manifest(manifest, _inventory(folder), folder)[0]["reason"] == "markdown_not_utf8"


def test_unknown_fields_are_reported_not_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["colour_scheme"] = "blue"
    assert validate_manifest(manifest, _inventory(folder), folder) == []
    assert resolve_manifest(manifest)["unknown_fields"] == ["colour_scheme"]


def test_a_gedcom_reference_alone_places_a_media_entry(tmp_path):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["media"][1].pop("person")   # still referenced by @I1@'s OBJE
    assert validate_manifest(manifest, _inventory(folder), folder) == []


def test_resolve_orders_chapters_and_splits_media_by_rights(tmp_path):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    resolved = resolve_manifest(manifest)
    assert [c["name"] for c in resolved["chapters"]] == ["chapter-1"]
    assert resolved["chapters"][0]["file"] == "stories/wedding.md"
    assert [m["file"] for m in resolved["permitted"]] == ["media/tom-1950.jpg"]
    assert [m["file"] for m in resolved["review_required"]] == ["media/brockmere.jpg"]
    assert resolved["focus"] == {"family": "@F1@"}
    assert resolved["language"] == "en"


def test_missing_rights_mean_review(tmp_path):
    manifest = {"format": "genealogy-publication-input", "version": 1, "tree": "family.ged",
                "audience": "private-draft", "media": [{"file": "media/tom-1950.jpg"}]}
    assert [m["file"] for m in resolve_manifest(manifest)["review_required"]] == ["media/tom-1950.jpg"]


def test_every_extra_file_must_be_assigned(tmp_path):
    folder = pf.build(tmp_path, "folder", "unassigned_docx")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    refusals = check_assignment(_inventory(folder), manifest)
    assert [(r["field"], r["reason"]) for r in refusals] == [("notes.docx", "unassigned")]


def test_a_tree_zip_without_manifest_accepts_only_referenced_images(tmp_path):
    folder = pf.build(tmp_path, "folder")
    (folder / "publication.json").unlink()
    refusals = check_assignment(_inventory(folder), None)
    assert sorted(r["field"] for r in refusals) == ["media/brockmere.jpg", "stories/wedding.md"]
    assert {r["reason"] for r in refusals} == {"unassigned"}


def test_the_plain_tree_folder_passes_assignment(tmp_path):
    folder = pf.build(tmp_path, "folder")
    for name in ("publication.json", "stories/wedding.md", "media/brockmere.jpg"):
        (folder / name).unlink()
    assert check_assignment(_inventory(folder), None) == []


def _edit(manifest, change):
    change(manifest)
    return manifest


@pytest.mark.parametrize("change, field, reason", [
    (lambda m: m.update(language="de"), "language", "language_unsupported"),
    (lambda m: m.update(title="x" * 121), "title", "title_invalid"),
    (lambda m: m.update(example="yes"), "example", "example_invalid"),
    (lambda m: m.update(media={}), "media", "media_invalid"),
    (lambda m: m.update(chapters="wedding"), "chapters", "chapters_invalid"),
    (lambda m: m["chapters"].append("wedding"), "chapters[1]", "chapter_invalid"),
    (lambda m: m["chapters"][0].update(file="wedding.md"), "chapters[0].file", "not_under_stories"),
    (lambda m: m["media"].append("tom"), "media[2]", "media_invalid"),
    (lambda m: m["media"].append(dict(m["media"][1])), "media[2].file", "duplicate_file"),
    (lambda m: m["media"][0].update(kind="painting"), "media[0].kind", "kind_invalid"),
    (lambda m: m["media"][0].update(file="family.ged"), "media[0].file", "unsupported_format"),
])
def test_other_field_faults(tmp_path, change, field, reason):
    folder = pf.build(tmp_path, "folder")
    manifest = _edit(json.loads((folder / "publication.json").read_text(encoding="utf-8")), change)
    refusals = validate_manifest(manifest, _inventory(folder), folder)
    assert (field, reason) in [(r["field"], r["reason"]) for r in refusals]


def test_an_added_picture_outside_media_is_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    (folder / "extra.png").write_bytes(b"\x89PNG")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["media"].append({"file": "extra.png", "person": "@I1@"})
    refusals = validate_manifest(manifest, _inventory(folder), folder)
    assert ("media[2].file", "not_under_media") in [(r["field"], r["reason"]) for r in refusals]


def test_a_manifest_that_is_not_an_object_is_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    assert validate_manifest([], _inventory(folder), folder)[0]["reason"] == "manifest_invalid"


def test_a_chapter_over_one_megabyte_is_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    (folder / "stories" / "wedding.md").write_text("a" * (1024 * 1024 + 1), encoding="utf-8")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    assert validate_manifest(manifest, _inventory(folder), folder)[0]["reason"] == "chapter_too_large"


def test_without_a_root_the_chapter_text_is_not_read(tmp_path):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    assert validate_manifest(manifest, _inventory(folder)) == []


def test_a_declared_picture_missing_from_the_package_is_refused(tmp_path):
    folder = pf.build(tmp_path, "folder")
    (folder / "media" / "brockmere.jpg").unlink()
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    refusal = validate_manifest(manifest, _inventory(folder), folder)[0]
    assert (refusal["field"], refusal["reason"]) == ("media[0].file", "missing_file")


def test_manifest_checks_chapters_before_media(tmp_path):
    folder = pf.build(tmp_path, "folder", "bad_family")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["media"] = {}
    fields = [r["field"] for r in validate_manifest(manifest, _inventory(folder), folder)]
    assert fields.index("chapters[0].family") < fields.index("media")


# --- placing illustrations inside a chapter -----------------------------------------------------------------------

def _placed(tmp_path, illustrations):
    folder = pf.build(tmp_path, "folder")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["illustrations"] = illustrations
    return manifest, folder


def test_an_illustration_can_name_its_section_and_paragraph(tmp_path):
    manifest, folder = _placed(tmp_path, [{"file": "media/brockmere.jpg", "section": "The two families", "paragraph": 1}])
    assert validate_manifest(manifest, _inventory(folder), folder) == []
    placed = resolve_manifest(manifest)["chapters"][0]["placements"]
    assert placed == [{"file": "media/brockmere.jpg", "section": "The two families", "paragraph": 1}]


def test_a_plain_path_still_places_at_the_end_of_the_chapter(tmp_path):
    manifest, folder = _placed(tmp_path, ["media/brockmere.jpg"])
    assert validate_manifest(manifest, _inventory(folder), folder) == []
    assert resolve_manifest(manifest)["chapters"][0]["placements"] == [
        {"file": "media/brockmere.jpg", "section": None, "paragraph": None}]


@pytest.mark.parametrize("entry, field, reason", [
    ({"file": "media/brockmere.jpg", "section": "Nowhere"}, "chapters[0].illustrations[0].section", "section_unknown"),
    ({"file": "media/brockmere.jpg", "section": "The two families", "paragraph": 9},
     "chapters[0].illustrations[0].paragraph", "paragraph_out_of_range"),
    ({"file": "media/brockmere.jpg", "paragraph": 0}, "chapters[0].illustrations[0].paragraph", "paragraph_out_of_range"),
    ({"file": "media/nowhere.jpg"}, "chapters[0].illustrations[0]", "illustration_undeclared"),
    ({"section": "The two families"}, "chapters[0].illustrations[0]", "illustration_undeclared"),
    ({"file": "media/brockmere.jpg", "where": "left"}, "chapters[0].illustrations[0]", "placement_invalid"),
])
def test_placement_faults_name_their_field(tmp_path, entry, field, reason):
    manifest, folder = _placed(tmp_path, [entry])
    refusals = validate_manifest(manifest, _inventory(folder), folder)
    assert (field, reason) in [(r["field"], r["reason"]) for r in refusals]


def test_a_paragraph_without_a_section_counts_the_opening_paragraphs(tmp_path):
    manifest, folder = _placed(tmp_path, [{"file": "media/brockmere.jpg", "paragraph": 1}])
    assert validate_manifest(manifest, _inventory(folder), folder) == []
