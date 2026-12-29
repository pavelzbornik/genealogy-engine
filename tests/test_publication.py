"""Headless publishing API (spec: Headless API, Input). All people, places and pictures are invented."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core import publication  # noqa: E402
from engine.core.publication import inspect_input, inventory_from_account  # noqa: E402
import publication_fixture as pf  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401


def _tree_hash(folder: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            h.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def _no_private_detail(view) -> None:
    text = json.dumps(view, ensure_ascii=False)
    for name in pf.PEOPLE.values():
        for part in name.split():
            assert part not in text, part
    assert "@I" not in text and "@F" not in text
    assert "media/" not in text and ".ged" not in text and ".md" not in text


# --- plain GEDCOM -------------------------------------------------------------------------------------------------

def test_a_plain_gedcom_is_accounted_by_the_import_reader(tmp_path):
    ged = pf.build(tmp_path, "gedcom")
    summary = inspect_input(ged)
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["fidelity"]["schema"] == 1 and summary["fidelity"]["profile"] == "publication"
    assert summary["input"]["kind"] == "gedcom"
    assert summary["input"]["sha256"] == hashlib.sha256(ged.read_bytes()).hexdigest()
    assert summary["counts"]["people"] == 8
    assert summary["counts"]["families"] == 3
    assert summary["counts"]["media_links"] == {"present": 0, "missing_file": 1, "remote_not_fetched": 1}
    assert summary["omissions"] == ["1 photo link not fetched. 1 linked file not included."]


def test_focus_candidates_name_the_couples(tmp_path):
    summary = inspect_input(pf.build(tmp_path, "gedcom"))
    first = summary["focus_candidates"][0]
    assert first == {"family": "@F1@", "label": "Tom Ashwell & Ada Corran", "year": 1947}
    assert summary["focus"] == {"family": "@F1@"}


def test_the_redacted_view_holds_counts_and_codes_only(tmp_path):
    summary = inspect_input(pf.build(tmp_path, "gedcom"))
    redacted = summary["redacted"]
    assert redacted["counts"]["people"] == 8
    _no_private_detail(redacted)


def test_inspecting_reads_nothing_from_the_network(tmp_path, monkeypatch):
    import socket

    def refuse(*args, **kwargs):
        raise AssertionError("network access during inspection")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert inspect_input(pf.build(tmp_path, "gedcom"))["counts"]["media_links"]["remote_not_fetched"] == 1


@pytest.mark.parametrize("content, name, reason", [
    (b"0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NAME A /B/\n0 TRLR\n", "tree.ged", "version_unsupported"),
    (b"PK\x03\x04anything", "tree.gdz", "version_unsupported"),
    (b"Dear cousin, here is the family.", "notes.txt", "not_a_tree"),
    (b"0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n0 TRLR\n", "empty.ged", "structure_invalid"),
])
def test_unreadable_inputs_get_a_named_reason(tmp_path, content, name, reason):
    path = tmp_path / name
    path.write_bytes(content)
    summary = inspect_input(path)
    assert summary["verdict"] == "refused"
    assert summary["refusals"][0]["reason"] == reason
    assert summary["refusals"][0]["message"]


def test_inputs_over_50_mb_are_refused_before_reading(tmp_path, monkeypatch):
    monkeypatch.setattr(publication, "MAX_INPUT_BYTES", 100)
    summary = inspect_input(pf.build(tmp_path, "gedcom"))
    assert summary["refusals"][0]["reason"] == "input_too_large"
    assert "50 MB" in summary["refusals"][0]["message"]


def test_a_utf8_byte_order_mark_is_accepted(tmp_path):
    ged = pf.build(tmp_path, "gedcom")
    ged.write_bytes(b"\xef\xbb\xbf" + ged.read_bytes())
    assert inspect_input(ged)["verdict"] == "accepted"


class _FakeReader:
    """Stands in for engine.core.gedcom_package with the agreed account() report shape."""

    def __init__(self, folder: Path, verdict="accepted", refusals=None, plain=False):
        self.folder, self.verdict, self.refusals, self.plain = folder, verdict, refusals or [], plain

    def open_package(self, path, tmp_dir, gedcom=None):
        if self.plain:
            return {"root": None, "gedcom": Path(path).name, "gedcom_path": str(path), "input_kind": "gedcom"}
        return {"root": str(self.folder), "gedcom": "family.ged", "gedcom_path": str(self.folder / "family.ged"),
                "input_kind": "zip"}

    def account(self, package, profile="publication"):
        files = (["family.ged"] if self.plain else
                 sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file()))
        return {
            "schema": 1, "profile": profile, "verdict": self.verdict, "refusals": self.refusals,
            "input": {"kind": "zip", "gedcom": "family.ged", "version": "5.5.1", "charset": "UTF-8"},
            "categories": {"media": {"read": 2, "mapped": 1, "skipped": 0, "flagged": 1}},
            "inventory": {
                "gedcom": "family.ged", "files": files,
                "individuals": sorted(pf.PEOPLE), "families": ["@F1@", "@F2@", "@F3@"],
                "media_links": [
                    {"refs": ["@I1@"], "path": "media/tom-1950.jpg", "outcome": "missing_file" if self.plain else "present"},
                    {"refs": ["@I3@"], "path": None, "outcome": "remote_not_fetched"},
                ],
            },
        }

    def check_image(self, path, profile="publication"):
        return {"status": "ok", "format": "jpeg", "width": 480, "height": 320, "decoded": True}

    def resolve_path(self, package, value, base="root"):
        """Like the import layer's: backslashes are normalised, and a path leaving the package is unsafe."""
        path = value.replace("\\", "/")
        if path.startswith("/") or ".." in path.split("/"):
            return {"outcome": "unsafe_path", "path": None, "normalised": False}
        present = (self.folder / path).is_file()
        return {"outcome": "present" if present else "missing_file", "path": path, "normalised": path != value}


def _with_reader(monkeypatch, tmp_path, kind="publication_zip", fault=None, **kwargs):
    import zipfile

    package = pf.build(tmp_path, kind, fault)
    folder = tmp_path / "unpacked"
    shutil.rmtree(folder, ignore_errors=True)
    zipfile.ZipFile(package).extractall(folder)
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(folder, **kwargs))
    return package


def test_inventory_from_account_maps_the_agreed_report(tmp_path):
    folder = pf.build(tmp_path, "folder")
    inventory = inventory_from_account(_FakeReader(folder).account(None))
    assert inventory["gedcom"] == "family.ged"
    assert inventory["individuals"] == set(pf.PEOPLE)
    assert inventory["families"] == {"@F1@", "@F2@", "@F3@"}
    assert inventory["gedcom_media"] == {"media/tom-1950.jpg"}
    assert "stories/wedding.md" in inventory["files"]


def test_a_publication_package_is_accepted_through_the_reader(tmp_path, monkeypatch):
    summary = inspect_input(_with_reader(monkeypatch, tmp_path))
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["input"]["kind"] == "publication_zip"
    assert summary["counts"]["chapters"] == 1
    assert summary["counts"]["media_rights"] == {"permitted": 1, "review_required": 1, "withheld": 0}
    assert summary["focus"] == {"family": "@F1@"}
    _no_private_detail(summary["redacted"])


def test_a_tree_zip_needs_no_manifest(tmp_path, monkeypatch):
    summary = inspect_input(_with_reader(monkeypatch, tmp_path, kind="tree_zip"))
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["input"]["kind"] == "tree_zip"


@pytest.mark.parametrize("fault, field, reason", [
    ("bad_family", "chapters[0].family", "family_unknown"),
    ("unassigned_docx", "notes.docx", "unassigned"),
    ("version2", "version", "version_unsupported"),
])
def test_manifest_and_assignment_faults_stop_inspection(tmp_path, monkeypatch, fault, field, reason):
    summary = inspect_input(_with_reader(monkeypatch, tmp_path, fault=fault))
    assert summary["verdict"] == "refused"
    assert (summary["refusals"][0]["field"], summary["refusals"][0]["reason"]) == (field, reason)
    _no_private_detail(summary["redacted"])


def test_a_reader_refusal_is_passed_through(tmp_path, monkeypatch):
    refusal = {"code": "multiple_trees", "message": "Two trees.", "entry": "second.ged",
               "correction": "Choose one family tree."}
    summary = inspect_input(_with_reader(monkeypatch, tmp_path, verdict="refused", refusals=[refusal]))
    assert summary["refusals"][0]["reason"] == "multiple_trees"
    assert summary["refusals"][0]["message"] == "Two trees. Choose one family tree."


def test_an_image_that_fails_the_decoder_refuses_the_package(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    reader = publication._package_reader()
    reader.check_image = lambda path, profile="publication": {
        "status": "image_decoder_unavailable", "decoded": False,
        "message": "Install Pillow to include these photos, or retry with the tree alone"}
    monkeypatch.setattr(publication, "_package_reader", lambda: reader)
    summary = inspect_input(package)
    assert summary["refusals"][0]["reason"] == "image_decoder_unavailable"
    assert summary["refusals"][0]["field"] == "media[0].file"


def test_assignment_is_checked_before_the_manifest(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path, fault="unassigned_docx")
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["family"] = "@F9@"
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert inspect_input(package)["refusals"][0]["reason"] == "unassigned"


# --- native workspace ---------------------------------------------------------------------------------------------

def _workspace(tmp_path: Path) -> Path:
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ashwell", name="Ashwell & Corran", locale="en", build_db=False)
    import_gedcom_to_workspace(str(pf.build(tmp_path, "gedcom")), str(ws), root_person="Tom Ashwell")
    return ws


def test_a_native_workspace_is_read_and_never_written(tmp_path):
    ws = _workspace(tmp_path)
    before = _tree_hash(ws)
    summary = inspect_input(ws)
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["input"]["kind"] == "workspace"
    assert summary["counts"]["people"] == 8
    assert summary["focus_candidates"]
    assert _tree_hash(ws) == before


def test_a_missing_path_is_refused(tmp_path):
    assert inspect_input(tmp_path / "nowhere.ged")["refusals"][0]["reason"] == "not_found"


def test_the_package_reader_is_the_import_layer_module_when_present():
    reader = publication._package_reader()
    assert reader is None or hasattr(reader, "open_package")


def test_an_unreadable_manifest_is_refused(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    (tmp_path / "unpacked" / "publication.json").write_text("{ not json", encoding="utf-8")
    summary = inspect_input(package)
    assert (summary["refusals"][0]["field"], summary["refusals"][0]["reason"]) == ("publication.json", "manifest_invalid")


def test_focus_labels_hide_protected_partners_and_skip_single_parents():
    parsed = {
        "individuals": {"I1": {"given_name": "Tom", "surname": "Ashwell"},
                        "I2": {"given_name": "Ada", "surname": "Corran", "privacy": "restricted"},
                        "I3": {"given_name": "Ned", "surname": "Ashwell"}},
        "families": {"F1": {"husb": "I1", "wife": "I2", "children": ["I3"], "events": []},
                     "F2": {"husb": "I3", "wife": None, "children": [], "events": []}},
    }
    candidates = publication._focus_candidates(parsed)
    assert candidates == [{"family": "@F1@", "label": "Tom Ashwell & Protected person", "year": None}]


def test_a_workspace_focus_names_the_couple(tmp_path):
    summary = inspect_input(_workspace(tmp_path))
    assert summary["focus"] == {"couple": summary["focus_candidates"][0]["couple"]}
    assert summary["focus_candidates"][0]["label"] == "Tom Ashwell & Ada Corran"


# --- build_proof --------------------------------------------------------------------------------------------------

from engine.core.publication import build_proof, cleanup  # noqa: E402


def _fake_pdf(pages: int) -> bytes:
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = [b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
            f"2 0 obj << /Type /Pages /Kids [{kids}] /Count {pages} >> endobj".encode()]
    objs += [f"{3 + i} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] >> endobj".encode()
             for i in range(pages)]
    return b"%PDF-1.7\n" + b"\n".join(objs) + b"\n%%EOF\n"


@pytest.fixture
def fake_renderer(monkeypatch):
    """Stand in for WeasyPrint: one page per unique biography, so page counts follow the content."""
    import engine.core.export_book as eb
    rendered = []

    def render(html_path, pdf_path):
        html = Path(html_path).read_text(encoding="utf-8")
        pages = 1 if 'class="cover-page"' in html and "sec-guide" not in html else 10 + html.count(' id="p-')
        Path(pdf_path).write_bytes(_fake_pdf(pages))
        rendered.append((html_path, pages))
    monkeypatch.setattr(eb, "render_pdf_from_html", render)
    return rendered


def test_a_gedcom_proof_has_interior_cover_facts_and_a_report(tmp_path, fake_renderer, monkeypatch):
    ged = pf.build(tmp_path, "gedcom")
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    before = ged.read_bytes()
    out = tmp_path / "proof-run"
    report = build_proof(ged, out, {"focus": {"family": "@F1@"}, "language": "en"})
    assert report["verdict"] == "accepted", report["refusals"]
    assert ged.read_bytes() == before
    proof = out / "proof"
    assert (proof / "book-interior.pdf").is_file() and (proof / "book-cover.pdf").is_file()
    assert json.loads((proof / "report.json").read_text(encoding="utf-8")) == report
    assert report["format"] == "genealogy-proof-report" and report["version"] == 1
    book = next(layout for layout in report["layouts"] if layout["id"] == "book")
    interior = next(f for f in report["files"] if f["role"] == "interior")
    assert book["volumes"] == [{"volume": 1, "interior_pages": book["volumes"][0]["interior_pages"],
                                "chapters": [], "cover": "separate"}]
    assert book["volumes"][0]["interior_pages"] >= 10
    assert book["trim_mm"] == [210.0, 297.0]
    assert interior["sha256"] == hashlib.sha256((out / interior["path"]).read_bytes()).hexdigest()
    assert report["settings"]["anchor"] == "I3"
    assert report["settings"]["partners"] == ["I1", "I2"]


def test_the_poster_waits_for_the_chart(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert "poster" not in report["privacy"]["items"]
    poster = next(layout for layout in report["layouts"] if layout["id"] == "poster")
    assert poster == {"id": "poster", "product": "poster", "available": False, "reason": "chart_unavailable"}


def test_living_people_are_counted_and_unenforced_restrictions_block(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["privacy"]["living"] >= 1
    kinds = {d["kind"]: d for d in report["decisions"]}
    if report["privacy"]["restricted"] is None:          # this engine cannot store GEDCOM restrictions yet
        assert kinds["restrictions_not_enforced"]["blocking"] is True
    else:
        assert report["privacy"]["restricted"] == 1


def test_generations_shrink_the_register(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    ged = pf.build(tmp_path, "gedcom")
    full = build_proof(ged, tmp_path / "all", {"focus": {"family": "@F1@"}})
    one = build_proof(ged, tmp_path / "one", {"focus": {"family": "@F1@"}, "generations": 1})
    assert one["settings"]["kept_people"] < full["settings"]["kept_people"]
    pages = lambda r: next(x for x in r["layouts"] if x["id"] == "book")["volumes"][0]["interior_pages"]
    assert pages(one) < pages(full)


def test_a_refused_input_builds_nothing(tmp_path, fake_renderer):
    bad = tmp_path / "notes.txt"
    bad.write_text("Dear cousin", encoding="utf-8")
    report = build_proof(bad, tmp_path / "p")
    assert report["verdict"] == "refused" and report["refusals"][0]["reason"] == "not_a_tree"
    assert not (tmp_path / "p" / "proof" / "book-interior.pdf").exists()
    assert fake_renderer == []


def test_a_childless_focus_family_is_refused(tmp_path, fake_renderer):
    ged = pf.build(tmp_path, "gedcom")
    ged.write_text(ged.read_text(encoding="utf-8").replace("1 CHIL @I3@\n1 CHIL @I4@\n", ""), encoding="utf-8")
    report = build_proof(ged, tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["refusals"][0]["reason"] == "focus_family_childless"


def test_a_rebuild_clears_the_approval(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    out = tmp_path / "p"
    build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    (out / "approval.json").write_text("{}", encoding="utf-8")
    build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    assert not (out / "approval.json").exists()


def test_a_workspace_proof_leaves_the_workspace_untouched(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    ws = _workspace(tmp_path)
    before = _tree_hash(ws)
    report = build_proof(ws, tmp_path / "p")
    assert report["verdict"] == "accepted", report["refusals"]
    assert report["input"]["kind"] == "workspace"
    assert _tree_hash(ws) == before


def test_a_publication_package_brings_its_chapter_and_media_decisions(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _with_reader(monkeypatch, tmp_path)
    report = build_proof(package, tmp_path / "p")
    assert report["verdict"] == "accepted", report["refusals"]
    story = (tmp_path / "p" / "work" / "ws" / "data" / "story.md").read_text(encoding="utf-8")
    assert story.startswith("---\ntitle: The wedding at Brockmere\n")
    assert "## The two families" in story
    book = next(layout for layout in report["layouts"] if layout["id"] == "book")
    assert book["volumes"][0]["chapters"] == ["chapter-1"]
    media = [d for d in report["decisions"] if d["kind"] == "media_rights"]
    assert [d["file"] for d in media] == ["media/brockmere.jpg"]
    assert any(d["kind"] == "media_permission_confirm" for d in report["decisions"])


def test_cleanup_removes_the_temporary_workspace(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    out = tmp_path / "p"
    build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    cleanup(out)
    assert not (out / "work").exists()
    assert (out / "proof" / "report.json").exists()



def test_with_the_reader_a_plain_gedcom_is_accounted_like_a_zip(tmp_path, monkeypatch):
    ged = pf.build(tmp_path, "gedcom")
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    summary = inspect_input(ged)
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["input"]["kind"] == "gedcom"
    assert summary["counts"]["media_links"] == {"present": 0, "missing_file": 1, "remote_not_fetched": 1}
    assert summary["fidelity"]["profile"] == "publication"


def test_a_reader_refusal_of_a_plain_gedcom_keeps_its_code(tmp_path, monkeypatch):
    ged = pf.build(tmp_path, "gedcom")
    refusal = {"code": "version_unsupported", "message": "GEDCOM 5.5 is not a publication input.", "line": 3,
               "correction": "Export GEDCOM 5.5.1 from your genealogy program."}
    reader = _FakeReader(tmp_path, verdict="refused", refusals=[refusal], plain=True)
    monkeypatch.setattr(publication, "_package_reader", lambda: reader)
    summary = inspect_input(ged)
    assert summary["verdict"] == "refused"
    assert summary["refusals"][0] == {"field": "line 3", "reason": "version_unsupported",
                                      "message": "GEDCOM 5.5 is not a publication input. "
                                                 "Export GEDCOM 5.5.1 from your genealogy program."}


def test_a_good_image_status_is_not_a_refusal(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    assert inspect_input(package)["verdict"] == "accepted"


def test_workspace_children_belong_only_to_their_own_parents_union(tmp_path):
    ws = tmp_path / "remarried"
    (ws / "data" / "persons").mkdir(parents=True)
    (ws / "data" / "relationships").mkdir(parents=True)
    (ws / "project.json").write_text("{}", encoding="utf-8")
    people = {pid: {"id": pid, "given_name": g, "surname": "Vale"} for pid, g in
              (("H", "Hal"), ("W1", "Ivy"), ("W2", "Joy"), ("K1", "Kit"), ("K2", "Lea"))}
    (ws / "data" / "persons" / "0.json").write_text(json.dumps(people), encoding="utf-8")
    rels = {"c1": {"id": "c1", "kind": "couple", "from_person_id": "H", "to_person_id": "W1"},
            "c2": {"id": "c2", "kind": "couple", "from_person_id": "H", "to_person_id": "W2"}}
    for n, (parent, child) in enumerate((("H", "K1"), ("W1", "K1"), ("H", "K2"), ("W2", "K2"))):
        rels[f"p{n}"] = {"id": f"p{n}", "kind": "parent_child", "from_person_id": parent, "to_person_id": child}
    (ws / "data" / "relationships" / "0.json").write_text(json.dumps(rels), encoding="utf-8")
    captured = {}
    original = publication._focus_candidates
    monkeypatch_fc = lambda parsed: captured.setdefault("parsed", parsed) and original(parsed)
    publication._focus_candidates, saved = monkeypatch_fc, original
    try:
        inspect_input(ws)
    finally:
        publication._focus_candidates = saved
    families = captured["parsed"]["families"]
    assert families["c1"]["children"] == ["K1"]
    assert families["c2"]["children"] == ["K2"]


class _FakeChart:
    def __init__(self, report=None, error=None, media_box=(0, 0, 1984.25, 1417.32), trim_box=None):
        self.report, self.error, self.box, self.trim, self.calls = report or {}, error, media_box, trim_box, []

    def render_couple_chart(self, con, root, out_path, partner_a, partner_b=None, layout="poster", generations=None,
                            theme=None, locale=None, audience="private"):
        self.calls.append((partner_a, partner_b, layout, locale, audience))
        if self.error:
            raise ValueError(self.error)
        boxes = f"/MediaBox [{' '.join(map(str, self.box))}]"
        if self.trim:
            boxes = f"/TrimBox [{' '.join(map(str, self.trim))}] " + boxes
        pdf = _fake_pdf(1).replace(b"/MediaBox [0 0 595.28 841.89]", boxes.encode())
        Path(out_path).write_bytes(pdf)
        return dict(self.report, path=out_path)


_STATED = {"report_version": 1, "audience": "shared", "clearance": [],
           "print": {"trim_mm": [700, 500], "bleed_mm": 3, "pages": 1},
           "privacy": {"withheld": 2, "restricted": 1, "living": 1, "unnamed_parents_hidden": 0}}


def _unrestricted_gedcom(tmp_path):
    """The fixture without its RESN line, so poster clearance depends only on the renderer's statements."""
    ged = pf.build(tmp_path, "gedcom")
    ged.write_text(ged.read_text(encoding="utf-8").replace("1 RESN privacy\n", ""), encoding="utf-8")
    return ged


def _poster(report):
    return next(layout for layout in report["layouts"] if layout["id"] == "poster")


def test_children_do_not_count_as_ancestor_generations_left_out():
    report = {"generations": 0, "requested_generations": 7, "recorded_generations": {"a": 0, "b": 0, "descendants": 2}}
    assert publication.chart_warning_codes(report) == []
    assert publication.chart_warning_codes({**report, "recorded_generations": {"a": 3}}) == ["generations_limited"]


def test_a_poster_that_states_a_shared_rendering_is_clear(tmp_path, fake_renderer, monkeypatch):
    chart = _FakeChart(_STATED)
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}, "language": "fr"})
    assert chart.calls == [("I1", "I2", "poster", "fr", "shared")]
    assert sorted(p.name for p in (tmp_path / "p" / "proof").glob("poster*")) == ["poster.pdf"]
    assert report["privacy"]["items"]["poster"] == {"shared_clear": True, "audience": "shared", "clearance": "passed"}
    assert _poster(report) == {"id": "poster", "product": "poster", "size": "50x70", "style": "cards", "trim_mm": [700, 500],
                               "bleed_mm": 3, "sheets": 1, "warnings": [], "notes": []}
    assert any(f["role"] == "poster" for f in report["files"])


def test_a_poster_without_explicit_privacy_statements_fails_closed(tmp_path, fake_renderer, monkeypatch):
    chart = _FakeChart({"report_version": 1, "audience": "shared", "clearance": None, "print": _STATED["print"],
                        "privacy": {"withheld": 2}})
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["privacy"]["items"]["poster"] == {"shared_clear": False, "reason": "renderer_unverified"}


def test_a_trim_box_that_disagrees_with_the_renderer_is_flagged(tmp_path, fake_renderer, monkeypatch):
    chart = _FakeChart(_STATED, media_box=(0, 0, 2001.26, 1434.33))
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert _poster(report)["warnings"] == ["trim_box_mismatch"]


def test_a_withheld_partner_turns_the_poster_into_a_note(tmp_path, fake_renderer, monkeypatch):
    chart = _FakeChart(error="A partner is withheld.")
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert _poster(report)["reason"] == "chart_refused"
    assert {"kind": "chart_refused", "blocking": False} in report["redacted"]["decisions"]


# --- command line -------------------------------------------------------------------------------------------------

from engine.__main__ import main as cli_main  # noqa: E402


def test_publish_builds_a_proof_and_prints_its_summary(tmp_path, fake_renderer, monkeypatch, capsys):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    out = tmp_path / "book"
    code = cli_main(["publish", str(pf.build(tmp_path, "gedcom")), str(out), "--focus", "@F1@", "--no-browser"])
    printed = capsys.readouterr().out
    assert code == 0
    assert (out / "proof" / "report.json").is_file()
    assert "Private proof" in printed and "interior pages" in printed
    assert str(out / "proof" / "book-interior.pdf") in printed


def test_publish_json_prints_the_report(tmp_path, fake_renderer, monkeypatch, capsys):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    code = cli_main(["publish", str(pf.build(tmp_path, "gedcom")), str(tmp_path / "b"), "--json",
                     "--focus", "@I3@", "--generations", "2", "--language", "fr"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["settings"]["focus"] == {"person": "@I3@"}
    assert report["settings"]["generations"] == 2 and report["settings"]["language"] == "fr"


def test_publish_refuses_an_unreadable_input_with_exit_1(tmp_path, capsys):
    bad = tmp_path / "notes.txt"
    bad.write_text("Dear cousin", encoding="utf-8")
    code = cli_main(["publish", str(bad), str(tmp_path / "b")])
    printed = capsys.readouterr().out
    assert code == 1
    assert "not_a_tree" in printed and "We need your family tree" in printed


def test_publish_defaults_the_folder_next_to_the_input(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    ged = pf.build(tmp_path, "gedcom")
    assert cli_main(["publish", str(ged), "--focus", "@F1@", "--no-browser"]) == 0
    assert (tmp_path / "family-publication" / "proof" / "report.json").is_file()


def test_the_profile_reaches_the_import_reader(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    reader = _FakeReader(tmp_path, plain=True)
    seen = []
    original = reader.account
    reader.account = lambda package, profile="publication": seen.append(profile) or original(package, profile)
    monkeypatch.setattr(publication, "_package_reader", lambda: reader)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}, "profile": "local"})
    assert seen == ["local"] and report["settings"]["profile"] == "local"


def test_the_summary_reports_a_drawn_poster(tmp_path, fake_renderer, monkeypatch, capsys):
    monkeypatch.setattr(publication, "_couple_chart", lambda: _FakeChart(_STATED))
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    assert cli_main(["publish", str(pf.build(tmp_path, "gedcom")), str(tmp_path / "b"), "--focus", "@F1@",
                     "--no-browser"]) == 0
    assert "Poster: 700 x 500 mm, bleed 3 mm" in capsys.readouterr().out



def test_a_chart_pdf_whose_trim_box_is_the_whole_sheet_is_held_back_from_print(tmp_path, fake_renderer, monkeypatch):
    """The couple chart's draft output: TrimBox = MediaBox = 706 x 506 mm while the report says 700 x 500 + 3 mm."""
    sheet = (0, 0, 2001.259843, 1434.330709)
    chart = _FakeChart(_STATED, media_box=sheet, trim_box=sheet)
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    poster = _poster(report)
    assert poster["trim_mm"] == [700, 500] and poster["bleed_mm"] == 3     # bleed is not added twice
    assert poster["warnings"] == ["trim_box_mismatch"]
    decision = next(d for d in report["decisions"] if d["kind"] == "trim_box_mismatch")
    assert decision["blocks"] == ["print"] and "706 x 506" in decision["message"]


def test_a_chart_pdf_with_a_correct_trim_box_passes(tmp_path, fake_renderer, monkeypatch):
    chart = _FakeChart(_STATED, media_box=(0, 0, 2001.259843, 1434.330709),
                       trim_box=(8.503937, 8.503937, 1992.755906, 1425.826772))
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert _poster(report)["warnings"] == []
    assert not [d for d in report["decisions"] if d["kind"] == "trim_box_mismatch"]


# --- review round 1 -----------------------------------------------------------------------------------------------

def test_output_inside_the_source_folder_is_refused_and_nothing_is_deleted(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    work = tmp_path / "research" / "work"
    work.mkdir(parents=True)
    ged = work / "family.ged"
    ged.write_bytes(pf.FIXTURE.joinpath("family.ged").read_bytes())
    report = build_proof(ged, tmp_path / "research", {"focus": {"family": "@F1@"}})
    assert report["refusals"][0]["reason"] == "output_overlaps_input"
    assert ged.is_file()


def test_an_unrelated_existing_folder_is_never_emptied(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    other = tmp_path / "photos"
    (other / "work").mkdir(parents=True)
    (other / "work" / "keep.txt").write_text("mine", encoding="utf-8")
    report = build_proof(pf.build(tmp_path, "gedcom"), other, {"focus": {"family": "@F1@"}})
    assert report["refusals"][0]["reason"] == "output_not_empty"
    assert (other / "work" / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_a_publishing_folder_can_be_rebuilt(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    ged = pf.build(tmp_path, "gedcom")
    out = tmp_path / "book"
    assert build_proof(ged, out, {"focus": {"family": "@F1@"}})["verdict"] != "refused"
    assert build_proof(ged, out, {"focus": {"family": "@F1@"}})["verdict"] != "refused"


def test_building_inside_a_git_checkout_leaves_its_config_alone(tmp_path, fake_renderer, monkeypatch):
    import subprocess
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    config = (repo / ".git" / "config").read_bytes()
    ged = pf.build(tmp_path, "gedcom")
    build_proof(ged, repo / "book", {"focus": {"family": "@F1@"}})
    assert (repo / ".git" / "config").read_bytes() == config


def test_a_poster_is_not_cleared_when_restrictions_were_lost(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: _FakeChart(_STATED))
    monkeypatch.setattr(publication, "_package_reader", lambda: _FakeReader(tmp_path, plain=True))
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace

    def without_restrictions(*args, **kwargs):
        result = original(*args, **kwargs)
        result.get("counts", {}).pop("restricted", None)      # an importer that cannot carry RESN
        return result
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", without_restrictions)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["privacy"]["items"]["poster"] == {"shared_clear": False, "reason": "restrictions_not_preserved"}


def test_the_proof_renders_the_snapshot_that_was_inspected(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    ged = pf.build(tmp_path, "gedcom")
    original = publication.inspect_input

    def inspect_then_change(path, **kwargs):
        summary = original(path, **kwargs)
        ged.write_text(ged.read_text(encoding="utf-8").replace("Tom /Ashwell/", "Changed /Afterwards/"), encoding="utf-8")
        return summary
    monkeypatch.setattr(publication, "inspect_input", inspect_then_change)
    report = build_proof(ged, tmp_path / "p", {"focus": {"family": "@F1@"}})
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    assert "Changed" not in html and "Tom" in html
    assert report["input"]["sha256"] != hashlib.sha256(ged.read_bytes()).hexdigest()


def test_more_than_one_chapter_is_refused_until_the_book_can_place_them(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    (folder / "stories" / "second.md").write_text("# Later\n\nMore.\n", encoding="utf-8")
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"].append({"file": "stories/second.md", "family": "@F2@"})
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = build_proof(package, tmp_path / "p")
    assert report["refusals"][0] == {"field": "chapters[1]", "reason": "chapters_unsupported",
                                     "message": report["refusals"][0]["message"]}
    assert "one chapter" in report["refusals"][0]["message"]


def test_photos_are_reported_as_not_printed_and_tree_photos_need_review(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(_with_reader(monkeypatch, tmp_path, kind="tree_zip"), tmp_path / "p")
    assert report["verdict"] == "accepted", report["refusals"]
    media = [d for d in report["decisions"] if d["kind"] == "media_rights"]
    assert [d["file"] for d in media] == ["media/tom-1950.jpg"]
    assert "1 picture accepted, but none is printed until you confirm you may reproduce it." in report["omissions"]


def test_workspace_title_and_language_reach_the_book(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(_workspace(tmp_path), tmp_path / "p", {"language": "fr", "title": "Livre des Ashwell"})
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    assert '<html lang="fr">' in html and "Livre des Ashwell" in html
    assert report["settings"]["language"] == "fr"


def test_workspace_focus_and_generations_are_refused_not_ignored(tmp_path, fake_renderer):
    report = build_proof(_workspace(tmp_path), tmp_path / "p", {"generations": 2})
    assert report["refusals"][0]["reason"] == "setting_unsupported_for_workspace"


def test_exporter_privacy_warnings_become_blocking_decisions(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    import engine.core.export_book as eb
    original = eb.export_book

    def warn(*args, **kwargs):
        result = original(*args, **kwargs)
        result["privacy_warnings"] = ["Omitted a paragraph naming a living person."] * 2
        return result
    monkeypatch.setattr(eb, "export_book", warn)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    warnings = [d for d in report["decisions"] if d["kind"] == "privacy_warning"]
    assert len(warnings) == 1 and warnings[0]["blocking"] is True
    assert warnings[0]["message"] == "Omitted a paragraph naming a living person."


def test_a_package_folder_is_snapshotted_whole(tmp_path):
    folder = pf.build(tmp_path, "folder")
    copy = publication._snapshot(folder, tmp_path / "snap")
    assert _tree_hash(copy) == _tree_hash(folder)
    (copy / "family.ged").write_text("changed", encoding="utf-8")
    assert (folder / "family.ged").read_text(encoding="utf-8") != "changed"



@pytest.mark.parametrize("changed", [
    {"report_version": 2}, {"audience": "private"}, {"clearance": ["living_name:I4"]}, {"clearance": None},
])
def test_a_poster_clears_only_on_the_pinned_shared_contract(tmp_path, fake_renderer, monkeypatch, changed):
    chart = _FakeChart(dict(_STATED, **changed))
    monkeypatch.setattr(publication, "_couple_chart", lambda: chart)
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["privacy"]["items"]["poster"] == {"shared_clear": False, "reason": "renderer_unverified"}


def test_a_blocked_shared_poster_becomes_a_blocking_decision(tmp_path, fake_renderer, monkeypatch):
    class SharedEditionBlocked(Exception):
        def __init__(self, problems):
            super().__init__("blocked")
            self.problems = problems

    class Blocking(_FakeChart):
        def render_couple_chart(self, *args, **kwargs):
            raise SharedEditionBlocked(["inferred_year:I8", "placeholder:sosa-21"])
    monkeypatch.setattr(publication, "_couple_chart", lambda: Blocking())
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert _poster(report)["reason"] == "chart_blocked"
    blocked = next(d for d in report["decisions"] if d["kind"] == "shared_edition_blocked")
    assert blocked["blocking"] is True and blocked["problems"] == ["inferred_year:I8", "placeholder:sosa-21"]
    assert "poster" not in report["privacy"]["items"]


# --- review round 2 -----------------------------------------------------------------------------------------------

def test_cleanup_leaves_a_folder_it_did_not_create(tmp_path):
    other = tmp_path / "ws"
    (other / "work").mkdir(parents=True)
    (other / "work" / "engine.sqlite").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError):
        cleanup(other)
    assert (other / "work" / "engine.sqlite").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("change", [{"media": 1}, {"chapters": True}, {"media": [1]}, {"chapters": ["x"]}])
def test_malformed_declarations_are_refused_not_raised(tmp_path, monkeypatch, change):
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest.update(change)
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    summary = inspect_input(package)
    assert summary["verdict"] == "refused"
    assert summary["refusals"][0]["reason"] in ("unassigned", "media_invalid", "chapters_invalid", "chapter_invalid")


def test_a_missing_input_is_refused_before_any_copy(tmp_path):
    report = build_proof(tmp_path / "nowhere.ged", tmp_path / "p")
    assert report["refusals"][0]["reason"] == "not_found"


def test_a_chart_that_does_not_fit_becomes_a_note(tmp_path, fake_renderer, monkeypatch):
    class ChartDoesNotFit(Exception):
        pass

    class TooBig(_FakeChart):
        def render_couple_chart(self, *args, **kwargs):
            raise ChartDoesNotFit("Too many generations to stay legible at 10 pt.")
    monkeypatch.setattr(publication, "_couple_chart", lambda: TooBig())
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert _poster(report)["reason"] == "chart_refused"
    note = next(d for d in report["decisions"] if d["kind"] == "chart_refused")
    assert "legible" in note["message"]



def test_manifest_paths_are_resolved_by_the_import_layer(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["file"] = "stories\\wedding.md"
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    summary = inspect_input(package)
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["manifest"]["chapters"][0]["file"] == "stories/wedding.md"


def test_a_manifest_path_leaving_the_package_is_refused(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["media"][0]["file"] = "../outside.jpg"
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    summary = inspect_input(package)
    assert (summary["refusals"][0]["field"], summary["refusals"][0]["reason"]) == ("media[0].file", "unsafe_path")



def test_a_repeated_importer_message_is_shown_once(tmp_path, monkeypatch):
    same = "Install Pillow to include these photos, or retry with the tree alone."
    refusal = {"code": "image_decoder_unavailable", "message": same, "correction": same, "entry": "media/tom-1950.jpg"}
    reader = _FakeReader(tmp_path, verdict="refused", refusals=[refusal], plain=True)
    monkeypatch.setattr(publication, "_package_reader", lambda: reader)
    assert inspect_input(pf.build(tmp_path, "gedcom"))["refusals"][0]["message"] == same


def test_one_permitted_picture_reads_naturally(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(_with_reader(monkeypatch, tmp_path), tmp_path / "p")
    confirm = next(d for d in report["decisions"] if d["kind"] == "media_permission_confirm")
    assert confirm["message"] == "Confirm you may reproduce this picture."


# --- slice 2, task 8: the shared book rendition -------------------------------------------------------------------

def _with_shared_book(monkeypatch, clearance="passed", blocked=None, review=("stories", "images")):
    """An export_book that accepts `rendition`, shaped like the privacy branch's shared book API version 1."""
    import engine.core.export_book as eb
    original = eb.export_book
    calls = []

    class SharedEditionBlocked(Exception):
        def __init__(self, problems):
            super().__init__("blocked")
            self.problems = problems

    def export_book(con, root, out_path, *args, rendition="proof", **kwargs):
        calls.append((Path(out_path).parent.name, rendition, kwargs.get("cover")))
        if rendition == "shared" and blocked:
            raise SharedEditionBlocked(blocked)
        result = original(con, root, out_path, *args, **kwargs)
        result["privacy"] = {"version": 1, "rendition": rendition, "restricted": 1, "left_out_ancestors": 2,
                             "clearance": clearance if rendition == "shared" else "not_checked",
                             "needs_owner_review": list(review)}
        return result
    monkeypatch.setattr(eb, "export_book", export_book)
    return calls


def test_the_shared_book_is_rendered_apart_and_cleared_on_passed(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    calls = _with_shared_book(monkeypatch)
    out = tmp_path / "p"
    report = build_proof(_unrestricted_gedcom(tmp_path), out, {"focus": {"family": "@F1@"}})
    assert ("shared", "shared", "omit") in calls and ("shared", "shared", "only") in calls
    assert (out / "proof" / "shared" / "book-interior.pdf").is_file()
    assert not list((out / "proof").rglob("*.html")) and not (out / "proof" / "shared" / ".book_thumbs").exists()
    assert report["privacy"]["items"]["book"] == {"shared_clear": True, "rendition": "shared", "clearance": "passed"}
    roles = {f["role"]: f["path"] for f in report["files"]}
    assert roles["shared_interior"] == "proof/shared/book-interior.pdf"
    assert roles["shared_cover"] == "proof/shared/book-cover.pdf"
    review = [d for d in report["decisions"] if d["kind"] == "owner_review"]
    assert [d["subject"] for d in review] == ["stories", "images"] and all(d["blocking"] for d in review)
    assert report["privacy"]["left_out_ancestors"] == 2


def test_a_blocked_shared_book_stays_private_with_its_problems(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    _with_shared_book(monkeypatch, blocked=["living_name:I4"])
    out = tmp_path / "p"
    report = build_proof(_unrestricted_gedcom(tmp_path), out, {"focus": {"family": "@F1@"}})
    assert report["privacy"]["items"]["book"] == {"shared_clear": False, "reason": "shared_edition_blocked"}
    blocked = next(d for d in report["decisions"] if d["kind"] == "shared_edition_blocked" and d["id"] == "book:shared")
    assert blocked["problems"] == ["living_name:I4"] and blocked["blocking"] is True
    assert not (out / "proof" / "shared" / "book-interior.pdf").exists()
    assert (out / "proof" / "book-interior.pdf").is_file()


def test_a_shared_book_without_a_passed_clearance_fails_closed(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    _with_shared_book(monkeypatch, clearance="not_checked")
    report = build_proof(_unrestricted_gedcom(tmp_path), tmp_path / "p", {"focus": {"family": "@F1@"}})
    assert report["privacy"]["items"]["book"] == {"shared_clear": False, "reason": "renderer_unverified"}


def test_without_the_rendition_parameter_no_shared_book_is_attempted(tmp_path, fake_renderer, monkeypatch):
    """An exporter from before the shared book API: the book stays private."""
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    import engine.core.export_book as eb
    original = eb.export_book

    def old_export_book(con, root, out_path, scope="family", target=None, theme=None, profile="print", duplex=False,
                        html_out=None, thumb_dir=None, edition="general", editorial=None, basemap=False,
                        cover="include", photos=None):
        return original(con, root, out_path, scope=scope, target=target, theme=theme, profile=profile, duplex=duplex,
                        html_out=html_out, thumb_dir=thumb_dir, edition=edition, editorial=editorial,
                        basemap=basemap, cover=cover, photos=photos)
    monkeypatch.setattr(eb, "export_book", old_export_book)
    out = tmp_path / "p"
    report = build_proof(_unrestricted_gedcom(tmp_path), out, {"focus": {"family": "@F1@"}})
    assert not (out / "proof" / "shared").exists()
    assert report["privacy"]["items"]["book"] == {"shared_clear": False, "reason": "renderer_unverified"}


def test_an_importer_that_takes_media_gets_the_package_and_permitted_pictures(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace
    seen = {}

    def import_with_media(gedcom_path, workspace_root, *, root_person=None, approved_media=None, extra_media=None,
                          **kwargs):
        seen.update(path=Path(gedcom_path), approved=approved_media, extra=extra_media)
        ged = Path(gedcom_path)
        tree = ged if ged.is_file() else next(ged.glob("*.ged"))
        return original(str(tree), workspace_root, root_person=root_person, **kwargs)
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", import_with_media)
    report = build_proof(_with_reader(monkeypatch, tmp_path), tmp_path / "p", {"generations": 1})
    assert report["verdict"] == "accepted", report["refusals"]
    assert seen["path"].is_dir() and (seen["path"] / "media" / "tom-1950.jpg").is_file()
    assert [m["path"] for m in seen["approved"]] == ["media/tom-1950.jpg"]
    assert seen["approved"][0]["rights"] == "permitted" and seen["approved"][0]["caption"] == "Tom Ashwell, 1950"
    assert seen["extra"] == []          # brockmere.jpg is review_required, so it is not passed
    ged_text = next(seen["path"].glob("*.ged")).read_text(encoding="utf-8")
    assert "@I5@" not in ged_text       # the generation limit was applied to the package's own tree
    assert len(list(seen["path"].glob("*.ged"))) == 1


def test_a_permitted_manifest_only_picture_goes_in_as_extra_media(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["media"][0]["rights"] = "permitted"
    manifest["media"][0]["person"] = "@I2@"
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace
    seen = {}

    def import_with_media(gedcom_path, workspace_root, *, root_person=None, approved_media=None, extra_media=None,
                          **kwargs):
        seen.update(extra=extra_media)
        return original(str(next(Path(gedcom_path).glob("*.ged"))), workspace_root, root_person=root_person, **kwargs)
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", import_with_media)
    build_proof(package, tmp_path / "p")
    assert seen["extra"] == [{"path": "media/brockmere.jpg", "caption": "Brockmere, an imagined view",
                              "kind": "illustration", "rights": "permitted", "person": "@I2@"}]


# --- approved photos ----------------------------------------------------------------------------------------------

def _with_imported_photos(monkeypatch, documents):
    """An importer that copies approved pictures into documents/, as the import layer's media hand-off does."""
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace

    def import_with_media(gedcom_path, workspace_root, *, root_person=None, approved_media=None, extra_media=None,
                          **kwargs):
        ged = Path(gedcom_path)
        result = original(str(ged if ged.is_file() else next(ged.glob("*.ged"))), workspace_root,
                          root_person=root_person, **kwargs)
        ws = Path(workspace_root)
        (ws / "documents").mkdir(exist_ok=True)
        entries = {}
        for doc_id, caption, people in documents:
            (ws / "documents" / f"{doc_id}.jpg").write_bytes((pf.FIXTURE / "media" / "tom-1950.jpg").read_bytes())
            entries[doc_id] = {"caption": caption, "person_ids": people, "private": True, "approved_for_book": True,
                               "source": {"file": "x.zip", "path": "media/tom-1950.jpg", "supplied_by": "gedcom"}}
        (ws / "data" / "documents.json").write_text(json.dumps(entries), encoding="utf-8")
        return result
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", import_with_media)


def test_approved_photos_reach_the_book_and_photos_of_withheld_people_do_not(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    _with_imported_photos(monkeypatch, [("ged_family_m1", "Tom Ashwell, 1950", ["I1"]),
                                        ("ged_family_m2", "Mary at school", ["I4"])])
    import engine.core.export_book as eb
    seen = []
    original = eb.export_book
    monkeypatch.setattr(eb, "export_book", lambda *a, photos=None, **k: seen.append(photos) or original(*a, photos=photos, **k))
    report = build_proof(_with_reader(monkeypatch, tmp_path), tmp_path / "p")
    assert [p["caption"] for p in seen[0]] == ["Tom Ashwell, 1950"]
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    assert "Tom Ashwell, 1950" in html and "Mary at school" not in html
    assert report["counts"]["photos_printed"] == 1
    assert "1 picture shows someone who is hidden, so it was left out." in report["omissions"]
    assert not any("cannot print photos yet" in line for line in report["omissions"])


def test_printed_pictures_always_need_the_owners_own_look(tmp_path, fake_renderer, monkeypatch):
    """The automatic check cannot judge an image, so a printed picture is an owner confirmation even when the
    exporter's report does not ask for one."""
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    _with_imported_photos(monkeypatch, [("ged_family_m1", "Tom Ashwell, 1950", ["I1"])])
    report = build_proof(_with_reader(monkeypatch, tmp_path), tmp_path / "p")
    review = [d for d in report["decisions"] if d["kind"] == "owner_review" and d["subject"] == "images"]
    assert len(review) == 1 and review[0]["blocking"] is True


def test_one_restricted_person_reads_naturally(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    report = build_proof(pf.build(tmp_path, "gedcom"), tmp_path / "p", {"focus": {"family": "@F1@"}})
    confirm = next(d for d in report["decisions"] if d["kind"] == "restricted_confirm")
    assert confirm["message"] == "1 person is marked private and stays hidden. Confirm before approving."


# --- photographs placed in stories --------------------------------------------------------------------------------

def _placed_package(monkeypatch, tmp_path, illustrations, permit_brockmere=True):
    package = _with_reader(monkeypatch, tmp_path)
    folder = tmp_path / "unpacked"
    manifest = json.loads((folder / "publication.json").read_text(encoding="utf-8"))
    manifest["chapters"][0]["illustrations"] = illustrations
    if permit_brockmere:
        manifest["media"][0]["rights"] = "permitted"
    (folder / "publication.json").write_text(json.dumps(manifest), encoding="utf-8")
    return package


def _imported_as_documents(monkeypatch, entries):
    """entries: (doc_id, package path, caption, person_ids)."""
    import engine.core.import_gedcom as ig
    original = ig.import_gedcom_to_workspace

    def import_with_media(gedcom_path, workspace_root, *, root_person=None, approved_media=None, extra_media=None,
                          **kwargs):
        ged = Path(gedcom_path)
        result = original(str(ged if ged.is_file() else next(ged.glob("*.ged"))), workspace_root,
                          root_person=root_person, **kwargs)
        ws = Path(workspace_root)
        (ws / "documents").mkdir(exist_ok=True)
        docs = {}
        for doc_id, rel, caption, people in entries:
            (ws / "documents" / f"{doc_id}.jpg").write_bytes((pf.FIXTURE / rel).read_bytes())
            docs[doc_id] = {"caption": caption, "person_ids": people, "private": True, "approved_for_book": True,
                            "source": {"file": "family.ged", "path": rel, "supplied_by": "author"}}
        (ws / "data" / "documents.json").write_text(json.dumps(docs), encoding="utf-8")
        return result
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", import_with_media)


def _order(html, *needles):
    return [html.index(n) for n in needles]


def test_a_placed_photo_prints_after_its_paragraph_not_in_the_gallery(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _placed_package(monkeypatch, tmp_path,
                              [{"file": "media/brockmere.jpg", "section": "The two families", "paragraph": 1}])
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Brockmere, an imagined view", ["I1"]),
                                         ("doc_t", "media/tom-1950.jpg", "Tom Ashwell, 1950", ["I1"])])
    report = build_proof(package, tmp_path / "p")
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    para, photo, after = _order(html, "Tom was the son of John Ashwell", "Brockmere, an imagined view",
                                "After the wedding")
    assert para < photo < after
    assert html.count("Brockmere, an imagined view</") == 1                 # printed once, not again in the gallery
    gallery = html[html.index("photos-section"):]
    gallery = gallery[:gallery.index("</section>")]
    assert "Tom Ashwell, 1950" in gallery and "Brockmere" not in gallery     # unplaced permitted photo: gallery
    facts = {f["caption"]: f for f in report["photos"]}
    assert facts["Brockmere, an imagined view"]["placement"] == {"section": "The two families", "paragraph": 1}
    assert facts["Tom Ashwell, 1950"]["placement"] is None
    assert facts["Brockmere, an imagined view"]["effective_ppi"] > 0


def test_two_photos_at_one_paragraph_share_a_row(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    spot = {"section": "The two families", "paragraph": 1}
    package = _placed_package(monkeypatch, tmp_path, [dict(spot, file="media/brockmere.jpg"),
                                                      dict(spot, file="media/tom-1950.jpg")])
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Brockmere view", ["I1"]),
                                         ("doc_t", "media/tom-1950.jpg", "Tom in 1950", ["I1"])])
    build_proof(package, tmp_path / "p")
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    row = html[html.index('class="story-photos"'):]
    row = row[:row.index("</div>")]
    assert "Brockmere view" in row and "Tom in 1950" in row
    assert "photos-section" not in html                                       # nothing left for the gallery


def test_a_withheld_persons_photo_and_caption_never_print_through_a_placement(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _placed_package(monkeypatch, tmp_path,
                              [{"file": "media/brockmere.jpg", "section": "The two families", "paragraph": 1}])
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Mary at the mill", ["I4"])])   # I4 living
    report = build_proof(package, tmp_path / "p")
    for rel in ("work/book-interior.html", "work/shared/book-interior.html"):
        path = tmp_path / "p" / rel
        if path.exists():
            assert "Mary at the mill" not in path.read_text(encoding="utf-8")
    assert report["photos"] == []
    assert "1 picture shows someone who is hidden, so it was left out." in report["omissions"]


def test_a_low_resolution_photo_is_flagged_for_the_owner(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    monkeypatch.setattr(publication, "_image_size", lambda path: (200, 300))
    package = _placed_package(monkeypatch, tmp_path, [{"file": "media/brockmere.jpg", "section": "The two families"}])
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Small scan", ["I1"])])
    report = build_proof(package, tmp_path / "p")
    assert report["photos"][0]["low_resolution"] is True
    note = next(d for d in report["decisions"] if d["kind"] == "low_resolution")
    assert note["blocking"] is False and "Small scan" in note["message"]


def test_a_short_paragraph_stays_on_the_page_with_its_pictures(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _placed_package(monkeypatch, tmp_path,
                              [{"file": "media/brockmere.jpg", "section": "After the wedding", "paragraph": 1}])
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Brockmere view", ["I1"])])
    build_proof(package, tmp_path / "p")
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    keep = html[html.index('<div class="photo-keep">'):]
    keep = keep[:keep.index('</figure></div></div>') + len('</figure></div></div>')]
    assert "Their son Ned was born the following year." in keep and "Brockmere view" in keep


def test_a_long_paragraph_flows_and_its_pictures_follow(tmp_path, fake_renderer, monkeypatch):
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)
    package = _placed_package(monkeypatch, tmp_path,
                              [{"file": "media/brockmere.jpg", "section": "After the wedding", "paragraph": 1}])
    story = tmp_path / "unpacked" / "stories" / "wedding.md"
    story.write_text(story.read_text(encoding="utf-8").replace(
        "Their son Ned was born the following year.",
        "Their son Ned was born the following year. " + "The mill kept them busy through every season. " * 30),
        encoding="utf-8")
    _imported_as_documents(monkeypatch, [("doc_b", "media/brockmere.jpg", "Brockmere view", ["I1"])])
    build_proof(package, tmp_path / "p")
    html = (tmp_path / "p" / "work" / "book-interior.html").read_text(encoding="utf-8")
    assert '<div class="photo-keep">' not in html and "Brockmere view" in html
