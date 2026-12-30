"""Approved edition packages: print handoff and reader package (spec: Approved edition packages). Invented data."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core.publication_approval import approve  # noqa: E402
from engine.core.publication_package import package, strip_image_metadata  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401
from test_publication_flow import _answer_all, _proof, _shared_hashes, renderer  # noqa: E402,F401


def _approved(tmp_path):
    out, report = _proof(tmp_path)
    report = _answer_all(out, report)
    assert approve(out, _shared_hashes(report))["approved"]
    return out, report


def _content_sha(files):
    return hashlib.sha256("".join(f"{f['sha256']}  {f['path']}\n" for f in sorted(files, key=lambda f: f["path"]))
                          .encode()).hexdigest()


def _read_edition(edition, approved):
    """Read the v1 manifests without using the writer's helpers."""
    index = json.loads((edition / "manifest.json").read_text(encoding="utf-8"))
    assert (index["format"], index["version"]) == ("family-edition", 1)
    assert index["edition"]["rendition"] == "shared" and index["edition"]["edition_version"] == 1
    parts = {}
    for part, kind in (("print", "genealogy-print-handoff"), ("reader", "genealogy-reader-package")):
        entry = index["parts"][part]
        assert entry["manifest"] == f"{part}/manifest.json"
        raw = (edition / entry["manifest"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
        manifest = parts[part] = json.loads(raw)
        assert (manifest["format"], manifest["version"]) == (kind, 1)
        files = (manifest["files"] if part == "reader" else
                 [a for item in manifest["items"] for a in item["artwork"]])
        assert manifest["edition"] == dict(index["edition"], content_sha256=_content_sha(files))
        folder = edition / part
        on_disk = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        assert on_disk == {"manifest.json", *(f["path"] for f in files)}
        for f in files:
            path = f["path"]
            if path in ("poster.pdf", "name-poster.pdf", "who-is-who.pdf"):
                source = f"proof/{path}"
            elif part == "print" or path == "book.pdf":
                source = "proof/shared/" + ("book-interior.pdf" if path == "book.pdf" else path)
            else:
                source = f"proof/shared/reader/{path}"
            data = (folder / path).read_bytes()
            assert len(data) == f["bytes"]
            assert hashlib.sha256(data).hexdigest() == f["sha256"] == approved[source]
    return parts["print"], parts["reader"]


def test_nothing_is_packaged_without_approval(tmp_path, renderer):
    out, _ = _proof(tmp_path)
    assert package(out, tmp_path / "editions") == {"packaged": False, "reason": "not_approved"}
    assert not (tmp_path / "editions").exists()


def test_a_changed_file_after_approval_stops_packaging(tmp_path, renderer):
    out, _ = _approved(tmp_path)
    with open(out / "proof" / "shared" / "book-cover.pdf", "ab") as f:
        f.write(b"%")
    assert package(out, tmp_path / "editions")["reason"] == "files_changed"


def test_real_edition_contains_only_approved_artwork_stories_and_portraits(tmp_path):
    pytest.importorskip("weasyprint")
    pymupdf = pytest.importorskip("pymupdf")
    image = pytest.importorskip("PIL.Image")
    import publication_fixture as pf
    from engine.core.publication import build_proof
    from engine.core.publication_posters import set_name_poster

    source = pf.build(tmp_path, "publication_zip")
    out, dest = tmp_path / "book", tmp_path / "editions"
    report = build_proof(source, out, answers={"media:media/brockmere.jpg": "leave_out"})
    assert report["verdict"] == "accepted", report["refusals"]
    assert report["counts"]["photos_printed"] == 1
    assert package(out, dest)["reason"] == "not_approved"
    report = set_name_poster(source, out, {"person": "I1", "name": "Ashwell", "forms": ["Ashwell"], "size": "50x70"})
    for item in ("book", "poster", "name-poster"):
        assert report["privacy"]["items"][item]["shared_clear"], report["decisions"]
    assert approve(out, _shared_hashes(report))["reason"] == "decisions_open"
    report = _answer_all(out, report)
    hashes = _shared_hashes(report)
    assert approve(out, {})["reason"] == "files_changed"
    assert approve(out, hashes)["approved"]
    result = package(out, dest)
    assert result["packaged"] and result["portraits"] == 1
    edition = Path(result["path"])
    handoff, manifest = _read_edition(edition, hashes)
    quotes = {item["id"]: item["quote"] for item in handoff["items"]}
    assert set(quotes) == {"book", "poster", "name-poster"}
    assert {f["role"] for f in manifest["files"]} == {
        "tree", "contents", "book", "story", "portrait", "poster", "name_poster", "name_list"}

    reader = edition / "reader"
    with pymupdf.open(reader / "book.pdf") as pdf:
        assert len(pdf) == quotes["book"]["pages"] > 1
        assert any(page.get_images() for page in pdf)
    for path in reader.glob("*.pdf"):
        with pymupdf.open(path) as pdf:
            text = " ".join(page.get_text() for page in pdf).lower()
            assert "ashwell" in text, path.name
            for hidden in ("mary", "jane", "hale", "1981", "1898", "1975", "imagined view"):
                assert hidden not in text, (path.name, hidden)
    tree = json.loads((reader / "tree.json").read_text(encoding="utf-8"))
    people = {p["display_name"]: p for p in tree["people"]}
    assert "Ada Corran" in people and not {"Mary Ashwell", "Jane Hale"} & people.keys()
    portrait = people["Tom Ashwell"]["portrait"]
    with image.open(reader / portrait) as photo:
        photo.load()
        assert photo.format == "JPEG" and not photo.getexif()
    (out / "proof" / "shared" / "reader" / portrait).write_bytes(b"changed")
    assert package(out, dest)["reason"] == "files_changed"
    assert (reader / portrait).read_bytes() != b"changed"


def test_an_edition_has_an_index_a_print_handoff_and_a_reader_package(tmp_path, renderer):
    out, report = _approved(tmp_path)
    result = package(out, tmp_path / "editions")
    assert result["packaged"] is True
    edition = Path(result["path"])
    saved = json.loads((out / "publish.json").read_text(encoding="utf-8"))
    assert edition.name == f"{saved['publication_id']}-v1"

    handoff, _ = _read_edition(edition, _shared_hashes(report))
    book = next(i for i in handoff["items"] if i["id"] == "book")
    assert book["quote"]["pages"] == next(l for l in report["layouts"] if l["id"] == "book")["volumes"][0]["interior_pages"]
    assert book["quote"]["trim_mm"] == [210.0, 297.0]
    artwork = book["artwork"]
    assert {a["role"] for a in artwork} == {"interior", "cover"}
    assert handoff["edition"]["content_sha256"] == _content_sha(artwork)
    shared = (out / "proof" / "shared" / "book-interior.pdf").read_bytes()
    assert (edition / "print" / "book-interior.pdf").read_bytes() == shared

    assert (edition / "reader" / "book.pdf").read_bytes() == shared
    assert {p.suffix for p in (edition / "reader").rglob("*") if p.is_file()} <= {".json", ".md", ".pdf", ".jpg", ".webp"}
    assert not list(edition.rglob("*.html")) and not list(edition.rglob("*.ged"))


def test_the_reader_tree_holds_only_people_the_shared_book_prints(tmp_path, renderer):
    out, _ = _approved(tmp_path)
    edition = Path(package(out, tmp_path / "editions")["path"])
    tree = json.loads((edition / "reader" / "tree.json").read_text(encoding="utf-8"))
    names = {p["display_name"] for p in tree["people"]}
    assert "Tom Ashwell" in names and "Ada Corran" in names
    assert not {"Mary Ashwell", "Jane Hale"} & names                  # living and restricted
    ids = {p["id"] for p in tree["people"]}
    for person in tree["people"]:
        assert len(person["parent_ids"]) == 2
        assert set(filter(None, person["parent_ids"])) <= ids
        assert set(person["partner_ids"]) <= ids and set(person["child_ids"]) <= ids
    text = (edition / "reader" / "tree.json").read_text(encoding="utf-8")
    assert "Jane" not in text and "Hale" not in text and "Mary" not in text


def test_reader_stories_follow_the_shared_book_and_the_agreed_front_matter(tmp_path, renderer, monkeypatch):
    from engine.core import publication
    from test_publication import _with_reader
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    out = tmp_path / "book"
    report = publication.build_proof(_with_reader(monkeypatch, tmp_path), out)
    report = _answer_all(out, report)
    assert approve(out, _shared_hashes(report))["approved"]
    edition = Path(package(out, tmp_path / "editions")["path"])
    contents = json.loads((edition / "reader" / "contents.json").read_text(encoding="utf-8"))
    chapter = contents["chapters"][0]
    story = (edition / "reader" / "stories" / f"{chapter['story']}.md").read_text(encoding="utf-8")
    head, body = story.split("---\n", 2)[1], story.split("---\n", 2)[2]
    keys = [line.split(":", 1)[0] for line in head.strip().splitlines()]
    assert keys == ["title", "people", "book_pages"]
    assert "## The two families" in body and "Tom was the son of John Ashwell" in body
    assert "<" not in body


def test_image_metadata_is_stripped_without_reencoding():
    jpeg = bytes.fromhex("ffd8") + bytes.fromhex("ffe1") + (18).to_bytes(2, "big") + b"Exif\x00\x00GPS-secret" + \
        bytes.fromhex("ffdb0004") + b"\x00\x01" + bytes.fromhex("ffda0002") + b"pixels" + bytes.fromhex("ffd9")
    clean = strip_image_metadata(jpeg, ".jpg")
    assert b"GPS-secret" not in clean and b"Exif" not in clean
    assert clean.startswith(bytes.fromhex("ffd8")) and clean.endswith(b"pixels" + bytes.fromhex("ffd9"))
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", b"x" * 13) + _png_chunk(b"tEXt", b"Author\x00Someone") + \
        _png_chunk(b"eXIf", b"gps") + _png_chunk(b"IDAT", b"data") + _png_chunk(b"IEND", b"")
    clean = strip_image_metadata(png, ".png")
    assert b"tEXt" not in clean and b"eXIf" not in clean and b"IDAT" in clean


def _png_chunk(kind, data):
    import zlib
    return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")



def test_every_reader_image_is_a_referenced_portrait(tmp_path, renderer, monkeypatch):
    from engine.core import publication
    from test_publication import _imported_as_documents, _with_reader
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    _imported_as_documents(monkeypatch, [("doc_a", "media/tom-1950.jpg", "Tom, 1950", ["I1"]),
                                         ("doc_b", "media/brockmere.jpg", "Tom at the mill", ["I1"])])
    out = tmp_path / "book"
    report = publication.build_proof(_with_reader(monkeypatch, tmp_path), out)
    report = _answer_all(out, report)
    assert approve(out, _shared_hashes(report))["approved"]
    edition = Path(package(out, tmp_path / "editions")["path"])
    tree = json.loads((edition / "reader" / "tree.json").read_text(encoding="utf-8"))
    portraits = {p["portrait"] for p in tree["people"] if p.get("portrait")}
    media = {p.relative_to(edition / "reader").as_posix() for p in (edition / "reader" / "media").glob("*")}
    assert media == portraits and len(media) == 1


@pytest.mark.skipif(__import__("shutil").which("magick") is None, reason="needs ImageMagick")
def test_reader_portraits_are_no_larger_than_1600_px(tmp_path, renderer, monkeypatch):
    import subprocess
    from engine.core import publication
    from engine.core.gedcom_package import check_image
    from test_publication import _with_reader
    import engine.core.import_gedcom as ig
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    big = tmp_path / "big.jpg"
    subprocess.run(["magick", "-size", "1800x2400", "gradient:white-gray", str(big)], check=True)
    original = ig.import_gedcom_to_workspace

    def import_with_big_photo(gedcom_path, ws, *, root_person=None, approved_media=None, extra_media=None, **kw):
        g = Path(gedcom_path)
        result = original(str(g if g.is_file() else next(g.glob("*.ged"))), ws, root_person=root_person, **kw)
        (Path(ws) / "documents").mkdir(exist_ok=True)
        (Path(ws) / "documents" / "doc_big.jpg").write_bytes(big.read_bytes())
        (Path(ws) / "data" / "documents.json").write_text(json.dumps({"doc_big": {
            "caption": "Tom, large scan", "person_ids": ["I1"], "private": True, "approved_for_book": True,
            "source": {"path": "media/tom-1950.jpg"}}}), encoding="utf-8")
        return result
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", import_with_big_photo)
    out = tmp_path / "book"
    report = publication.build_proof(_with_reader(monkeypatch, tmp_path), out)
    report = _answer_all(out, report)
    assert approve(out, _shared_hashes(report))["approved"]
    edition = Path(package(out, tmp_path / "editions")["path"])
    (portrait,) = list((edition / "reader" / "media").glob("*.jpg"))
    info = check_image(str(portrait), profile="local")
    assert max(info["width"], info["height"]) == 1600
    reader = json.loads((edition / "reader" / "manifest.json").read_text(encoding="utf-8"))
    assert any(f["path"] == portrait.relative_to(edition / "reader").as_posix() for f in reader["files"])
