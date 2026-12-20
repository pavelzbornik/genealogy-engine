"""Read-only accounting of GEDCOM inputs: profiles, decoding, structure, media links and inventory.

All people, places and files are invented.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import socket
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.core.gedcom_package as gp
from engine.core.gedcom_fidelity import account, redact, resolve_path
from engine.core.gedcom_package import open_package

FIXTURE = ROOT / "tests" / "fixtures" / "gedcom" / "fidelity-551.ged"
TREE = (
    "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n2 FORM LINEAGE-LINKED\n1 CHAR UTF-8\n"
    "0 @I1@ INDI\n1 NAME Wren /Ashby/\n1 BIRT\n2 DATE 1801\n{extra}"
    "0 TRLR\n"
)
def _jpeg():
    from test_gedcom_images import JPEG
    return JPEG


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def decodes(monkeypatch):
    """A stand-in for the optional decoder: valid unless the file holds the word BROKEN."""
    def decoder(path):
        data = Path(path).read_bytes()
        if b"BROKEN" in data:
            raise ValueError("cannot decode")
        res = gp.check_image(path, profile="local", decoder=lambda p: ("x", 0, 0))
        return res["format"], res["width"], res["height"]
    monkeypatch.setattr(gp, "_pillow_decoder", lambda: decoder)


@pytest.fixture
def no_decoder(monkeypatch):
    monkeypatch.setattr(gp, "_pillow_decoder", lambda: None)


def _tree(tmp_path, extra="", name="tree.ged", text=None, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes((text if text is not None else TREE.format(extra=extra)).encode(encoding))
    return p


def _account(path, tmp_path, profile="publication", **kw):
    return account(open_package(str(path), str(tmp_path / "work"), max_input_bytes=None if profile == "local" else gp.PUBLICATION_MAX_INPUT), profile=profile, **kw)


def _codes(report):
    return [r["code"] for r in report["refusals"]]


def _issue(report, reason):
    return [i for i in report["issues"] if i["reason"] == reason]


def _invariants(report):
    for cat in report["categories"].values():
        assert cat["read"] == cat["mapped"] + cat["skipped"] + cat["flagged"]
    lines = report["lines"]
    assert lines["total"] == lines["consumed"] + lines["reported"]


def test_fixture_is_fully_accounted(tmp_path):
    rep = _account(FIXTURE, tmp_path, profile="local")
    _invariants(rep)
    assert rep["verdict"] == "accepted"
    assert rep["lines"]["total"] == 126
    cats = rep["categories"]
    assert cats["sources"] == {"read": 4, "mapped": 4, "skipped": 0, "flagged": 0}
    assert cats["citations"] == {"read": 9, "mapped": 8, "skipped": 0, "flagged": 1}
    assert cats["notes"] == {"read": 1, "mapped": 1, "skipped": 0, "flagged": 0}
    assert cats["media"] == {"read": 7, "mapped": 0, "skipped": 0, "flagged": 7}
    assert cats["other"] == {"read": 4, "mapped": 0, "skipped": 0, "flagged": 4}
    assert [i["refs"] for i in _issue(rep, "unresolved_xref") if i["category"] == "citations"] == [["@I2@"]]
    assert {u["path"] for u in rep["unsupported"]} == {"INDI._MILT", "HEAD.SUBM", "HEAD.NOTE", "SUBM"}
    assert rep["lines"]["reported"] == 5            # the four above, with the submitter's NAME line
    assert _issue(rep, "awaiting_review")[0]["count"] == 7
    outcomes = sorted(link["outcome"] for link in rep["inventory"]["media_links"])
    # a standalone tree has no package, so no file is opened
    assert outcomes == ["missing_file"] * 5 + ["remote_not_fetched", "unsafe_path"]


def test_standalone_tree_with_photo_links_is_a_text_proof(tmp_path):
    extra = "".join(f"1 OBJE\n2 FILE https://photos.example.org/p{i}.jpg\n3 FORM jpg\n" for i in range(12))
    rep = _account(_tree(tmp_path, extra), tmp_path)
    assert rep["verdict"] == "accepted"
    assert rep["categories"]["media"] == {"read": 12, "mapped": 0, "skipped": 0, "flagged": 12}
    assert redact(rep)["summary"]["photo_links_remote"] == 12


def _package_dir(tmp_path):
    folder = tmp_path / "export"
    (folder / "media").mkdir(parents=True)
    shutil.copy(str(FIXTURE), str(folder / "tree.ged"))
    jpeg = _jpeg()
    from test_gedcom_images import png
    (folder / "media" / "mill.jpg").write_bytes(jpeg)
    (folder / "media" / "tobias.png").write_bytes(png())
    (folder / "media" / "wedding.jpg").write_bytes(jpeg)
    (folder / "media" / "hester-letter.pdf").write_bytes(b"%PDF-1.4\n")
    return folder


def _zip_dir(folder, out, extra=None):
    with zipfile.ZipFile(str(out), "w") as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(str(p), p.relative_to(folder).as_posix())
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out


def test_folder_in_local_profile_sorts_media(tmp_path):
    rep = _account(_package_dir(tmp_path), tmp_path, profile="local")
    _invariants(rep)
    assert rep["categories"]["media"] == {"read": 7, "mapped": 0, "skipped": 3, "flagged": 4}
    by_reason = {i["reason"]: i["count"] for i in rep["issues"] if i["category"] == "media"}
    assert by_reason == {"not_approved": 3, "missing_file": 1, "unsafe_path": 1, "remote_not_fetched": 1,
                         "unsupported_format": 1}


def test_folder_is_not_a_publication_input(tmp_path, decodes):
    assert _codes(_account(_package_dir(tmp_path), tmp_path)) == ["input_unsupported"]


def test_zip_inventory_roles_and_links(tmp_path, decodes):
    z = _zip_dir(_package_dir(tmp_path), tmp_path / "in.zip",
                 extra={"publication.json": "{}", "stories/wedding.md": "# Wedding\n", "sub/publication.json": "{}"})
    rep = _account(z, tmp_path)
    assert rep["verdict"] == "refused"     # the PDF is linked from the tree and is not a photo
    roles = {e["path"]: e["role"] for e in rep["inventory"]["entries"]}
    assert roles["tree.ged"] == "gedcom"
    assert roles["media/mill.jpg"] == roles["media/wedding.jpg"] == roles["media/tobias.png"] == "gedcom_media"
    assert roles["publication.json"] == "manifest_candidate"
    assert roles["stories/wedding.md"] == roles["sub/publication.json"] == "unassigned"
    mill = next(e for e in rep["inventory"]["entries"] if e["path"] == "media/mill.jpg")
    assert mill["refs"] == ["@I1@"] and mill["image"]["status"] == "ok" and mill["image"]["decoded"] is True
    assert rep["inventory"]["unassigned"] == 2
    inv = rep["inventory"]
    assert inv["gedcom"] == "tree.ged"
    assert inv["files"] == sorted(inv["files"]) and "stories/wedding.md" in inv["files"]
    assert inv["individuals"] == ["@I1@", "@I2@", "@I3@", "@I4@"] and inv["families"] == ["@F0@", "@F1@"]
    link = next(l for l in inv["media_links"] if l["record"] == "@M1@")
    assert link == {"refs": ["@I1@"], "record": "@M1@", "value": "media/mill.jpg", "path": "media/mill.jpg",
                    "outcome": "present", "normalised": False}
    remote = next(l for l in inv["media_links"] if l["outcome"] == "remote_not_fetched")
    assert remote["path"] is None and remote["refs"] == ["@I2@"]
    assert rep["input"]["selection_digest"] == "sha256:" + hashlib.sha256(z.read_bytes()).hexdigest()


def test_corrupt_supplied_photo_refuses_but_absent_link_does_not(tmp_path, decodes):
    folder = _package_dir(tmp_path)
    (folder / "media" / "hester-letter.pdf").unlink()           # now an absent link: an omission
    (folder / "media" / "wedding.jpg").write_bytes(_jpeg()[:-2] + b"BROKEN")
    rep = _account(_zip_dir(folder, tmp_path / "a.zip"), tmp_path)
    assert rep["verdict"] == "refused"
    assert [(r["code"], r["entry"]) for r in rep["refusals"]] == [("unsupported_format", "media/wedding.jpg")]
    assert "tree alone" in rep["refusals"][0]["correction"]
    (folder / "media" / "wedding.jpg").write_bytes(_jpeg())
    ok = _account(_zip_dir(folder, tmp_path / "b.zip"), tmp_path / "2")
    assert ok["verdict"] == "accepted"
    assert {i["reason"] for i in ok["issues"] if i["category"] == "media"} >= {"missing_file", "not_approved"}


def test_no_decoder_blocks_photos_not_trees(tmp_path, no_decoder):
    folder = _package_dir(tmp_path)
    (folder / "media" / "hester-letter.pdf").unlink()
    rep = _account(_zip_dir(folder, tmp_path / "a.zip"), tmp_path)
    assert rep["verdict"] == "refused"
    assert set(_codes(rep)) == {"image_decoder_unavailable"}
    assert _account(FIXTURE, tmp_path / "2")["verdict"] == "accepted"


def test_paths_resolve_against_gedcom_folder_and_root(tmp_path, decodes):
    extra = "1 OBJE\n2 FILE photos\\ann.jpg\n3 FORM jpg\n1 OBJE\n2 FILE C:\\Users\\x\\b.jpg\n3 FORM jpg\n"
    z = tmp_path / "p.zip"
    with zipfile.ZipFile(str(z), "w") as zz:
        zz.writestr("export/tree.ged", TREE.format(extra=extra))
        zz.writestr("export/photos/ann.jpg", _jpeg())
    pkg = open_package(str(z), str(tmp_path / "w"))
    rep = account(pkg)
    links = {l["value"]: l for l in rep["inventory"]["media_links"]}
    assert links["photos\\ann.jpg"]["outcome"] == "present"
    assert links["photos\\ann.jpg"]["path"] == "export/photos/ann.jpg" and links["photos\\ann.jpg"]["normalised"]
    assert links["C:\\Users\\x\\b.jpg"]["outcome"] == "unsafe_path"
    assert resolve_path(pkg, "export/photos/ann.jpg")["outcome"] == "present"
    assert resolve_path(pkg, "photos/ann.jpg", base="gedcom")["path"] == "export/photos/ann.jpg"
    assert resolve_path(pkg, "photos/ann.jpg")["outcome"] == "missing_file"
    assert resolve_path(pkg, "../x.jpg", base="gedcom")["outcome"] == "missing_file"
    assert resolve_path(pkg, "../../x.jpg", base="gedcom")["outcome"] == "unsafe_path"
    for url in ("https://x.example/a.jpg", "file:///etc/x.jpg", "data:image/png;base64,AA"):
        assert resolve_path(pkg, url)["outcome"] == "remote_not_fetched"


@pytest.mark.parametrize("text,encoding,code", [
    (TREE.format(extra=""), "utf-8-sig", None),
    (TREE.format(extra="").replace("1 CHAR UTF-8\n", "1 CHAR UNICODE\n"), "utf-16", None),
    (TREE.format(extra="").replace("1 CHAR UTF-8\n", ""), "utf-8", None),
    (TREE.format(extra="1 NOTE caf\u00e9\n").replace("UTF-8", "ANSEL"), "latin-1", "charset_unsupported"),
    (TREE.format(extra="1 NOTE caf\u00e9\n"), "latin-1", "charset_unsupported"),
    (TREE.format(extra="1 NOTE caf\u00e9\n").replace("UTF-8", "ASCII"), "utf-8", "charset_unsupported"),
])
def test_decoding(tmp_path, text, encoding, code):
    rep = _account(_tree(tmp_path, text=text, encoding=encoding), tmp_path)
    assert _codes(rep) == ([code] if code else [])
    if code:
        local = _account(_tree(tmp_path, text=text, encoding=encoding, name="b.ged"), tmp_path / "2", profile="local")
        assert local["verdict"] == "accepted" and _issue(local, "charset_unsupported")


def test_missing_char_is_a_note(tmp_path):
    rep = _account(_tree(tmp_path, text=TREE.format(extra="").replace("1 CHAR UTF-8\n", "")), tmp_path)
    assert rep["verdict"] == "accepted" and _issue(rep, "charset_missing")


@pytest.mark.parametrize("version,code", [("5.5.1", None), ("5.5", "version_unsupported"),
                                          ("7.0", "version_unsupported")])
def test_versions(tmp_path, version, code):
    p = _tree(tmp_path, text=TREE.format(extra="").replace("5.5.1", version))
    assert _codes(_account(p, tmp_path)) == ([code] if code else [])
    local = _account(p, tmp_path / "2", profile="local")
    assert local["verdict"] == "accepted"
    assert bool(_issue(local, "version_unsupported")) == (version == "7.0")


@pytest.mark.parametrize("text,line", [
    (TREE.format(extra="").replace("0 TRLR\n", ""), None),
    (TREE.format(extra="1 BIRT\n3 DATE 1801\n"), 11),
    (TREE.format(extra="0 @I1@ INDI\n1 NAME Other /Ashby/\n"), 10),
    ("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n0 TRLR\n", None),
    (TREE.format(extra="this is not a line\n"), 10),
    (TREE.format(extra="").replace("1 GEDC\n2 VERS 5.5.1\n2 FORM LINEAGE-LINKED\n", ""), None),
])
def test_broken_structure(tmp_path, text, line):
    rep = _account(_tree(tmp_path, text=text), tmp_path)
    assert _codes(rep) == ["structure_invalid"]
    if line:
        assert rep["refusals"][0]["line"] == line
    local = _account(_tree(tmp_path, text=text, name="b.ged"), tmp_path / "2", profile="local")
    assert local["verdict"] == "accepted" and _issue(local, "structure_invalid")


def test_dangling_pointer_is_an_omission(tmp_path):
    rep = _account(_tree(tmp_path, "1 FAMC @F404@\n"), tmp_path)
    assert rep["verdict"] == "accepted" and _issue(rep, "unresolved_xref")


def test_size_limit_applies_to_plain_trees(tmp_path, monkeypatch):
    p = _tree(tmp_path)
    pkg = open_package(str(p), str(tmp_path / "w"), max_input_bytes=None)
    monkeypatch.setattr(gp, "PUBLICATION_MAX_INPUT", 10)
    assert _codes(account(pkg)) == ["archive_limit"]
    assert account(pkg, profile="local")["verdict"] == "accepted"


def test_package_refusals_carry_over(tmp_path):
    z = tmp_path / "two.zip"
    with zipfile.ZipFile(str(z), "w") as zz:
        zz.writestr("a.ged", TREE.format(extra=""))
        zz.writestr("b.ged", TREE.format(extra=""))
    rep = _account(z, tmp_path)
    assert _codes(rep) == ["multiple_trees"]
    assert rep["input"]["tree_candidates"] == ["a.ged", "b.ged"]


def test_inventory_lists_record_ids_for_focus_checks(tmp_path):
    inv = _account(FIXTURE, tmp_path)["inventory"]
    assert inv["individuals"] == ["@I1@", "@I2@", "@I3@", "@I4@"] and inv["families"] == ["@F0@", "@F1@"]
    assert inv["gedcom"] == "fidelity-551.ged" and inv["files"] == ["fidelity-551.ged"]


def test_redacted_view_has_no_names_paths_xrefs_or_digest(tmp_path, decodes):
    folder = _package_dir(tmp_path)
    rep = _account(_zip_dir(folder, tmp_path / "a.zip"), tmp_path)
    red = json.dumps(redact(rep))
    for leak in ("Tobias", "Fenwick", "mill.jpg", "media/", "@I1@", "@M1@", "sha256", "tree.ged", "Ashgrove", "@"):
        assert leak not in red, leak
    assert "inventory" not in redact(rep)
    assert redact(rep)["verdict"] == rep["verdict"]
    assert redact(rep)["refusals"] == {"unsupported_format": 1}


def test_same_input_same_report(tmp_path, decodes):
    z = _zip_dir(_package_dir(tmp_path), tmp_path / "a.zip")
    a = _account(z, tmp_path / "one")
    b = _account(z, tmp_path / "two")
    for rep in (a, b):
        rep["input"].pop("path", None)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_report_is_json(tmp_path):
    json.dumps(_account(FIXTURE, tmp_path))


def test_family_events_without_both_partners_are_reported_not_consumed(tmp_path):
    single = "0 @F1@ FAM\n1 HUSB @I1@\n1 MARR\n2 DATE 1820\n"
    text = TREE.format(extra="1 FAMS @F1@\n").replace("0 TRLR\n", single + "0 TRLR\n")
    rep = _account(_tree(tmp_path, text=text), tmp_path)
    assert any(u["path"] == "FAM.MARR" for u in rep["unsupported"])


def test_real_decoder_end_to_end(tmp_path):
    pytest.importorskip("PIL")
    z = tmp_path / "real.zip"
    with zipfile.ZipFile(str(z), "w") as zz:
        zz.writestr("tree.ged", TREE.format(extra="1 OBJE\n2 FILE media/a.jpg\n3 FORM jpg\n"
                                                  "1 OBJE\n2 FILE media/b.jpg\n3 FORM jpg\n"))
        zz.writestr("media/a.jpg", _jpeg())
        zz.writestr("media/b.jpg", _jpeg()[:-80])
    rep = _account(z, tmp_path)
    assert [(r["code"], r["entry"]) for r in rep["refusals"]] == [("unsupported_format", "media/b.jpg")]
    a = next(e for e in rep["inventory"]["entries"] if e["path"] == "media/a.jpg")
    assert a["image"]["decoded"] is True


def test_package_module_exposes_account_and_resolve_path(tmp_path):
    import engine.core.gedcom_fidelity as gf
    pkg = open_package(str(FIXTURE), str(tmp_path / "w"))
    assert gp.account(pkg) == gf.account(pkg)
    assert gp.resolve_path(pkg, "x.jpg") == gf.resolve_path(pkg, "x.jpg")


def test_pedigree_restriction_and_dangling_links_are_reported(tmp_path):
    extra = ("1 RESN privacy\n1 FAMC @F9@\n2 PEDI adopted\n1 FAMS @F8@\n1 SOUR @S7@\n1 NOTE @N7@\n"
             "1 OBJE @M7@\n")
    rep = _account(_tree(tmp_path, extra), tmp_path)
    assert rep["verdict"] == "accepted"
    paths = {u["path"] for u in rep["unsupported"]}
    assert "INDI.FAMC" in paths                         # the dangling link and its PEDI are reported together
    assert "INDI.RESN" not in paths                     # the importer keeps the restriction
    unresolved = {i["category"]: i["count"] for i in _issue(rep, "unresolved_xref")}
    assert unresolved == {"tree": 2, "citations": 1, "notes": 1, "media": 1}


# --- Review round 1 ----------------------------------------------------------------------------------------

def _paths(rep):
    return {u["path"] for u in rep["unsupported"]}


def test_utf16_trees_are_read_by_the_importer_too(tmp_path):
    from engine.core.import_gedcom import parse_gedcom
    text = TREE.format(extra="").replace("1 CHAR UTF-8\n", "1 CHAR UNICODE\n")
    p = _tree(tmp_path, text=text, encoding="utf-16")
    assert list(parse_gedcom(str(p))["individuals"]) == ["I1"]
    assert _account(p, tmp_path)["lines"]["reported"] == 0


def test_lowercase_tags_the_importer_skips_are_reported(tmp_path):
    rep = _account(_tree(tmp_path, "1 occu miller\n"), tmp_path, profile="local")
    assert "INDI.occu" in _paths(rep)


def test_name_parts_count_only_when_the_name_keeps_them(tmp_path):
    same = _account(_tree(tmp_path, "", text=TREE.format(extra="").replace(
        "1 NAME Wren /Ashby/\n", "1 NAME Wren /Ashby/\n2 GIVN Wren\n2 SURN Ashby\n")), tmp_path)
    assert same["lines"]["reported"] == 0
    other = _account(_tree(tmp_path, "", name="b.ged", text=TREE.format(extra="").replace(
        "1 NAME Wren /Ashby/\n", "1 NAME Wren /Ashby/\n2 GIVN Wren Amelia\n2 NICK Wee\n")), tmp_path / "2")
    assert {"INDI.NAME.GIVN", "INDI.NAME.NICK"} <= _paths(other)


def test_events_the_importer_drops_are_reported(tmp_path):
    rep = _account(_tree(tmp_path, "1 BAPM\n2 NOTE At sea\n1 DEAT\n2 NOTE Lost in the flood\n"), tmp_path)
    assert {"INDI.BAPM", "INDI.DEAT.NOTE"} <= _paths(rep)
    assert "INDI.DEAT" not in _paths(rep)          # still marks the person as dead


def test_family_links_count_only_when_they_make_relationships(tmp_path):
    fams = ("0 @I2@ INDI\n1 NAME Ivo /Ashby/\n1 FAMC @F2@\n"
            "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I9@\n1 MARR\n2 DATE 1820\n"
            "0 @F2@ FAM\n1 HUSB @I1@\n")
    text = TREE.format(extra="1 FAMS @F1@\n").replace("0 TRLR\n", fams + "0 TRLR\n")
    rep = _account(_tree(tmp_path, text=text), tmp_path, profile="local")
    assert {"FAM.WIFE", "FAM.MARR", "INDI.FAMC"} <= _paths(rep)
    assert "INDI.FAMS" not in _paths(rep) and "FAM.HUSB" not in _paths(rep)


def test_redacted_version_is_a_version_number_or_other(tmp_path):
    rep = _account(_tree(tmp_path, text=TREE.format(extra="").replace("5.5.1", "Wren Ashby 1801")), tmp_path)
    assert redact(rep)["input"]["version"] == "other"
    assert redact(_account(FIXTURE, tmp_path / "2"))["input"]["version"] == "5.5.1"


def test_deep_nesting_is_a_structure_error_not_a_crash(tmp_path):
    deep = "".join(f"{i} _X{i} v\n" for i in range(2, 160))
    rep = _account(_tree(tmp_path, "1 _X1 v\n" + deep), tmp_path)
    assert _codes(rep) == ["structure_invalid"]
    local = _account(_tree(tmp_path, "1 _X1 v\n" + deep, name="b.ged"), tmp_path / "2", profile="local")
    assert local["verdict"] == "accepted"


def test_byte_order_mark_does_not_override_the_declared_charset(tmp_path):
    ansel = TREE.format(extra="").replace("UTF-8", "ANSEL")
    assert _codes(_account(_tree(tmp_path, text=ansel, encoding="utf-8-sig"), tmp_path)) == ["charset_unsupported"]
    bare = TREE.format(extra="").replace("1 CHAR UTF-8\n", "")
    rep = _account(_tree(tmp_path, text=bare, encoding="utf-8-sig", name="b.ged"), tmp_path / "2")
    assert rep["verdict"] == "accepted" and _issue(rep, "charset_missing")


def test_name_parts_follow_the_importer_for_names_without_slashes(tmp_path):
    text = TREE.format(extra="").replace("1 NAME Wren /Ashby/\n", "1 NAME Wren Ashby\n2 GIVN Wren\n2 SURN Ashby\n")
    assert _account(_tree(tmp_path, text=text), tmp_path)["lines"]["reported"] == 0


def test_char_is_found_after_a_long_header_note(tmp_path):
    note = "1 NOTE " + "x" * 9000 + "\n"
    text = TREE.format(extra="").replace("1 CHAR UTF-8\n", note + "1 CHAR ANSEL\n")
    assert _codes(_account(_tree(tmp_path, text=text), tmp_path)) == ["charset_unsupported"]


def test_source_title_extras_are_reported(tmp_path):
    text = TREE.format(extra="").replace("0 TRLR\n", "0 @S1@ SOUR\n1 TITL Register\n2 _COLOR blue\n0 TRLR\n")
    rep = _account(_tree(tmp_path, text=text), tmp_path, profile="local")
    assert "SOUR.TITL._COLOR" in _paths(rep)
