"""Owner answers and approval bound to the exact shareable files (spec: Part 1 steps 3-6, Headless API).

All people, places and pictures are invented.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.core import publication  # noqa: E402
from engine.core.publication import build_proof  # noqa: E402
from engine.core.publication_approval import answer, answer_all, approve, approval_status  # noqa: E402
import publication_fixture as pf  # noqa: E402
from measure_once import measured_once  # noqa: E402,F401
from test_publication import _fake_pdf  # noqa: E402


@pytest.fixture
def renderer(monkeypatch):
    import engine.core.export_book as eb

    def render(html_path, pdf_path):
        html = Path(html_path).read_text(encoding="utf-8")
        pages = 1 if 'class="cover-page"' in html and "sec-guide" not in html else 10 + html.count(' id="p-')
        Path(pdf_path).write_bytes(_fake_pdf(pages))
    monkeypatch.setattr(eb, "render_pdf_from_html", render)
    monkeypatch.setattr(publication, "_couple_chart", lambda: None)


def _proof(tmp_path):
    out = tmp_path / "book"
    report = build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    return out, report


def _shared_hashes(report):
    from engine.core.publication_approval import shared_files
    return shared_files(report)


def _answer_all(out, report):
    choices = {"restricted_confirm": "keep_hidden", "owner_review": "reviewed", "privacy_warning": "acknowledged",
               "media_rights": "leave_out", "media_permission_confirm": "confirm"}
    for d in report["decisions"]:
        if d["blocking"]:
            report = answer(out, d["id"], choices[d["kind"]])
    return report


def test_the_proof_remembers_its_input_and_settings(tmp_path, renderer):
    out, report = _proof(tmp_path)
    saved = json.loads((out / "publish.json").read_text(encoding="utf-8"))
    assert saved["format"] == "genealogy-publish-settings" and saved["version"] == 1
    assert saved["settings"]["focus"] == {"family": "@F1@"}
    assert len(saved["publication_id"]) == 12
    assert report["settings"]["focus"] == {"family": "@F1@"}


def test_answers_resolve_decisions_and_survive_a_rebuild(tmp_path, renderer):
    out, report = _proof(tmp_path)
    assert any(d["blocking"] for d in report["decisions"])
    report = _answer_all(out, report)
    assert not [d for d in report["decisions"] if d["blocking"]]
    restricted = next(d for d in report["decisions"] if d["kind"] == "restricted_confirm")
    assert restricted["answer"] == "keep_hidden"
    rebuilt = build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    assert not [d for d in rebuilt["decisions"] if d["blocking"]]


def test_a_restricted_person_can_only_stay_hidden(tmp_path, renderer):
    out, report = _proof(tmp_path)
    decision = next(d for d in report["decisions"] if d["kind"] == "restricted_confirm")
    with pytest.raises(ValueError, match="keep_hidden"):
        answer(out, decision["id"], "show")


def test_an_unknown_decision_is_refused(tmp_path, renderer):
    out, _ = _proof(tmp_path)
    with pytest.raises(ValueError, match="no open decision"):
        answer(out, "nothing-here", "reviewed")


def test_approval_needs_every_decision_answered(tmp_path, renderer):
    out, report = _proof(tmp_path)
    result = approve(out, _shared_hashes(report))
    assert result["approved"] is False and result["reason"] == "decisions_open"
    assert not (out / "approval.json").exists()


def test_approval_binds_the_exact_shared_files(tmp_path, renderer):
    out, report = _proof(tmp_path)
    report = _answer_all(out, report)
    hashes = _shared_hashes(report)
    assert {"proof/shared/book-interior.pdf", "proof/shared/book-cover.pdf", "proof/shared/reader/tree.json"} <= set(hashes)
    result = approve(out, hashes)
    assert result["approved"] is True
    saved = json.loads((out / "approval.json").read_text(encoding="utf-8"))
    assert saved["files"] == hashes and saved["edition_version"] == 1 and saved["rendition"] == "shared"
    assert approval_status(out)["valid"] is True


def test_approval_refuses_hashes_the_person_did_not_see(tmp_path, renderer):
    out, report = _proof(tmp_path)
    report = _answer_all(out, report)
    hashes = _shared_hashes(report)
    hashes["proof/shared/book-interior.pdf"] = "0" * 64
    assert approve(out, hashes)["reason"] == "files_changed"


def test_a_changed_file_after_approval_invalidates_it(tmp_path, renderer):
    out, report = _proof(tmp_path)
    report = _answer_all(out, report)
    approve(out, _shared_hashes(report))
    with open(out / "proof" / "shared" / "book-interior.pdf", "ab") as f:
        f.write(b"%")
    assert approval_status(out) == {"valid": False, "reason": "files_changed"}


def test_a_new_approval_after_a_rebuild_is_a_new_edition(tmp_path, renderer):
    out, report = _proof(tmp_path)
    report = _answer_all(out, report)
    approve(out, _shared_hashes(report))
    report = build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}})
    assert not (out / "approval.json").exists()
    approve(out, _shared_hashes(report))
    saved = json.loads((out / "approval.json").read_text(encoding="utf-8"))
    assert saved["edition_version"] == 2


def test_nothing_to_share_cannot_be_approved(tmp_path, renderer, monkeypatch):
    import engine.core.export_book as eb
    original = eb.export_book

    def blocked(con, root, out_path, *args, rendition="proof", **kwargs):
        if rendition == "shared":
            from engine.core.publication_privacy import SharedEditionBlocked
            raise SharedEditionBlocked(["living_name:I4"])
        return original(con, root, out_path, *args, rendition=rendition, **kwargs)
    monkeypatch.setattr(eb, "export_book", blocked)
    out, report = _proof(tmp_path)
    assert _shared_hashes(report) == {}
    assert approve(out, {})["reason"] in ("decisions_open", "nothing_shared")


def test_leaving_a_picture_out_rebuilds_without_it(tmp_path, renderer, monkeypatch):
    from test_publication import _with_reader
    package = _with_reader(monkeypatch, tmp_path)
    out = tmp_path / "book"
    report = build_proof(package, out)
    review = next(d for d in report["decisions"] if d["kind"] == "media_rights")
    report = answer(out, review["id"], "leave_out")
    assert not [d for d in report["decisions"] if d["kind"] == "media_rights" and d["blocking"]]


def test_permitting_a_picture_brings_it_into_the_next_build(tmp_path, renderer, monkeypatch):
    from test_publication import _with_reader
    import engine.core.import_gedcom as ig
    seen = []
    original = ig.import_gedcom_to_workspace

    def spy(path, ws, *, root_person=None, approved_media=None, extra_media=None, **kwargs):
        seen.append(sorted(m["path"] for m in (approved_media or []) + (extra_media or [])))
        return original(path, ws, root_person=root_person, approved_media=approved_media, extra_media=extra_media,
                        **kwargs)
    monkeypatch.setattr(ig, "import_gedcom_to_workspace", spy)
    package = _with_reader(monkeypatch, tmp_path)
    out = tmp_path / "book"
    report = build_proof(package, out)
    review = next(d for d in report["decisions"] if d["kind"] == "media_rights")
    answer(out, review["id"], "permit")
    assert seen[-1] == ["media/brockmere.jpg", "media/tom-1950.jpg"]


# --- several answers, and answers that change nothing in the book ----------------------------------------------------

@pytest.fixture
def builds(monkeypatch):
    """The settings of every build, in order."""
    seen = []
    original = publication._build_proof

    def spy(path, out_dir, settings, *args):
        seen.append(settings)
        return original(path, out_dir, settings, *args)
    monkeypatch.setattr(publication, "_build_proof", spy)
    return seen


def test_a_check_is_recorded_without_building_the_book_again(tmp_path, renderer, builds):
    out, report = _proof(tmp_path)
    before = _shared_hashes(report)
    report = _answer_all(out, report)
    assert len(builds) == 1
    assert not [d for d in report["decisions"] if d["blocking"]]
    assert not [d for d in report["redacted"]["decisions"] if d["blocking"]]
    assert json.loads((out / "proof" / "report.json").read_text(encoding="utf-8")) == report
    assert _shared_hashes(report) == before
    assert approve(out, before)["approved"] is True


def test_a_check_needs_no_input_file(tmp_path, renderer):
    out, report = _proof(tmp_path)
    Path(json.loads((out / "publish.json").read_text(encoding="utf-8"))["input"]).unlink()
    assert not [d for d in _answer_all(out, report)["decisions"] if d["blocking"]]


def test_several_picture_answers_build_once(tmp_path, renderer, monkeypatch, builds):
    from test_publication import _with_reader
    out = tmp_path / "book"
    report = build_proof(_with_reader(monkeypatch, tmp_path), out)
    pictures = {d["id"]: "leave_out" for d in report["decisions"]
                if d["kind"] in ("media_rights", "media_permission_confirm")}
    assert len(pictures) == 2
    report = answer_all(out, pictures)
    assert len(builds) == 2
    assert not [d for d in report["decisions"] if d["id"] in pictures and d["blocking"]]


def test_one_wrong_answer_saves_none(tmp_path, renderer, builds):
    out, report = _proof(tmp_path)
    review = next(d["id"] for d in report["decisions"] if d["kind"] == "owner_review")
    with pytest.raises(ValueError, match="no open decision"):
        answer_all(out, {review: "reviewed", "nothing-here": "reviewed"})
    assert json.loads((out / "publish.json").read_text(encoding="utf-8"))["answers"] == {}
    assert len(builds) == 1


def test_changing_the_pictures_reopens_their_check_only(tmp_path, renderer, monkeypatch):
    from test_publication import _with_reader
    out = tmp_path / "book"
    report = build_proof(_with_reader(monkeypatch, tmp_path), out)
    checks = {d["id"]: "reviewed" for d in report["decisions"] if d["kind"] == "owner_review"}
    assert {"review:stories", "review:images"} <= set(checks)
    answer_all(out, checks)
    review = next(d["id"] for d in report["decisions"] if d["kind"] == "media_rights")
    report = answer(out, review, "permit")
    state = {d["id"]: d["blocking"] for d in report["decisions"]}
    assert state["review:images"] is True and state["review:stories"] is False


def test_a_picture_answer_whose_build_never_ran_is_not_settled_by_a_retry(tmp_path, renderer, monkeypatch, builds):
    from test_publication import _with_reader
    package = _with_reader(monkeypatch, tmp_path)
    out = tmp_path / "book"
    build_proof(package, out)
    away = package.rename(tmp_path / "moved.zip")
    assert answer(out, "media:permitted", "leave_out")["written"] is False
    assert json.loads((out / "publish.json").read_text(encoding="utf-8"))["answers"] == {}
    away.rename(package)
    before = len(builds)
    report = answer(out, "media:permitted", "leave_out")
    assert len(builds) == before + 1
    assert report["counts"]["photos_printed"] == 0


def test_the_pictures_are_checked_again_even_when_ticked_with_the_change(tmp_path, renderer, monkeypatch):
    from test_publication import _with_reader
    out = tmp_path / "book"
    report = build_proof(_with_reader(monkeypatch, tmp_path), out)
    review = next(d["id"] for d in report["decisions"] if d["kind"] == "media_rights")
    report = answer_all(out, {"review:images": "reviewed", review: "permit"})
    assert next(d for d in report["decisions"] if d["id"] == "review:images")["blocking"] is True


def test_pictures_can_be_settled_before_the_first_build(tmp_path, renderer, monkeypatch, builds):
    from test_publication import _with_reader
    package = _with_reader(monkeypatch, tmp_path)
    found = publication.pictures(publication.inspect_input(package))
    assert found == [{"file": "media/brockmere.jpg", "rights": "review_required"},
                     {"file": "media/tom-1950.jpg", "rights": "permitted"}]
    out = tmp_path / "book"
    report = build_proof(package, out, answers={"media:permitted": "confirm", "media:media/brockmere.jpg": "permit"})
    assert len(builds) == 1
    assert not [d for d in report["decisions"] if d["id"].startswith("media:") and d["blocking"]]


def _needing_permission(monkeypatch, tmp_path, *also):
    """The package with only its unpermitted picture declared, plus the rights named in `also`."""
    from test_publication import _with_reader
    package, inspect = _with_reader(monkeypatch, tmp_path), publication.inspect_input

    def only(*args, **kwargs):
        summary = inspect(*args, **kwargs)
        for rights in {"permitted", "review_required", "withheld"} - {"review_required", *also}:
            summary["manifest"][rights] = []
        return summary
    monkeypatch.setattr(publication, "inspect_input", only)
    return package


def test_a_picture_permitted_by_name_is_not_asked_about_again(tmp_path, renderer, monkeypatch):
    package = _needing_permission(monkeypatch, tmp_path)
    report = build_proof(package, tmp_path / "book", answers={"media:media/brockmere.jpg": "permit"})
    assert report["counts"]["photos_printed"] == 1
    assert not {"media:permitted", "media:media/brockmere.jpg"} & {d["id"] for d in report["decisions"]}


def test_a_decision_to_leave_pictures_out_names_no_picture_that_is_printed(tmp_path, renderer, monkeypatch):
    package = _needing_permission(monkeypatch, tmp_path, "permitted")
    report = build_proof(package, tmp_path / "book",
                         answers={"media:permitted": "leave_out", "media:media/brockmere.jpg": "permit"})
    assert report["counts"]["photos_printed"] == 1
    assert not [d for d in report["decisions"] if d.get("answer") == "leave_out"]


def test_a_build_stopped_while_saving_the_answers_leaves_no_old_proof(tmp_path, renderer, monkeypatch):
    out, _report = _proof(tmp_path)

    def stopped(*_args):
        raise KeyboardInterrupt
    monkeypatch.setattr(publication, "save_publishing_settings", stopped)
    with pytest.raises(KeyboardInterrupt):
        build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}}, answers={})
    assert not (out / "proof").exists()


def test_answers_given_to_a_build_replace_the_saved_ones(tmp_path, renderer):
    out, report = _proof(tmp_path)
    _answer_all(out, report)
    report = build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}}, answers={})
    assert [d for d in report["decisions"] if d["blocking"]]


def test_a_tree_without_pictures_has_none_to_settle(tmp_path):
    assert publication.pictures(publication.inspect_input(pf.build(tmp_path, "gedcom"))) == []


@pytest.mark.parametrize("language, note", [
    ("en", "Only people printed in this edition are listed"), ("fr", "Seules les personnes imprimées"),
    ("cs", "Uvedeni jsou jen lidé")])
def test_the_selection_note_is_in_the_books_language(tmp_path, renderer, language, note):
    out = tmp_path / "book"
    build_proof(pf.build(tmp_path, "gedcom"), out, {"focus": {"family": "@F1@"}, "language": language})
    tree = json.loads((out / "proof" / "shared" / "reader" / "tree.json").read_text(encoding="utf-8"))
    assert tree["selection_note"].startswith(note)


# --- command line -------------------------------------------------------------------------------------------------

from engine.__main__ import main as cli_main  # noqa: E402


def test_publish_answer_says_when_the_book_could_not_be_built(tmp_path, renderer, monkeypatch, capsys):
    from test_publication import _with_reader
    package = _with_reader(monkeypatch, tmp_path)
    out = tmp_path / "book"
    build_proof(package, out)
    package.unlink()
    assert cli_main(["publish", "answer", str(out), "--decision", "media:permitted", "--choice", "leave_out"]) == 1
    printed = capsys.readouterr().out
    assert "does not exist" in printed and "Recorded" not in printed


def test_publish_approve_without_a_terminal_refuses(tmp_path, renderer, monkeypatch, capsys):
    out, report = _proof(tmp_path)
    _answer_all(out, report)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli_main(["publish", "approve", str(out)]) == 2
    assert not (out / "approval.json").exists()
    assert "needs a person at a terminal" in capsys.readouterr().out


def test_publish_approve_in_a_terminal_asks_and_approves(tmp_path, renderer, monkeypatch, capsys):
    out, report = _proof(tmp_path)
    _answer_all(out, report)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli_main(["publish", "approve", str(out)]) == 0
    assert json.loads((out / "approval.json").read_text(encoding="utf-8"))["edition_version"] == 1


def test_publish_approve_with_open_decisions_exits_2(tmp_path, renderer, monkeypatch, capsys):
    out, _ = _proof(tmp_path)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli_main(["publish", "approve", str(out)]) == 2
    assert "still open" in capsys.readouterr().out


def test_publish_answer_and_package_from_the_command_line(tmp_path, renderer, monkeypatch, capsys):
    out, report = _proof(tmp_path)
    decision = next(d for d in report["decisions"] if d["kind"] == "restricted_confirm")
    assert cli_main(["publish", "answer", str(out), "--decision", decision["id"], "--choice", "keep_hidden"]) == 0
    assert cli_main(["publish", "answer", str(out), "--decision", decision["id"], "--choice", "show"]) == 1
    assert cli_main(["publish", "package", str(out)]) == 2
    report = json.loads((out / "proof" / "report.json").read_text(encoding="utf-8"))
    _answer_all(out, report)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli_main(["publish", "approve", str(out)]) == 0
    assert cli_main(["publish", "package", str(out), "--dest", str(tmp_path / "eds")]) == 0
    assert list((tmp_path / "eds").glob("*-v1/manifest.json"))
