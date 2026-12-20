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

def test_a_plain_gedcom_is_accepted_with_counts(tmp_path):
    ged = pf.build(tmp_path, "gedcom")
    summary = inspect_input(ged)
    assert summary["verdict"] == "accepted", summary["refusals"]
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


# --- packages -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["publication_zip", "tree_zip", "folder"])
def test_packages_wait_for_the_package_reader(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(publication, "_package_reader", lambda: None)
    summary = inspect_input(pf.build(tmp_path, kind))
    assert summary["verdict"] == "refused"
    assert summary["refusals"][0]["reason"] == "package_reader_unavailable"


class _FakeReader:
    """Stands in for engine.core.gedcom_package with the agreed account() report shape."""

    def __init__(self, folder: Path, verdict="accepted", refusals=None):
        self.folder, self.verdict, self.refusals = folder, verdict, refusals or []

    def open_package(self, path, tmp_dir, gedcom=None):
        return {"root": str(self.folder), "gedcom": "family.ged"}

    def account(self, package, profile="publication"):
        files = sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file())
        return {
            "schema": 1, "profile": profile, "verdict": self.verdict, "refusals": self.refusals,
            "input": {"kind": "zip", "gedcom": "family.ged", "version": "5.5.1", "charset": "UTF-8"},
            "categories": {"media": {"read": 2, "mapped": 1, "skipped": 0, "flagged": 1}},
            "inventory": {
                "gedcom": "family.ged", "files": files,
                "individuals": sorted(pf.PEOPLE), "families": ["@F1@", "@F2@", "@F3@"],
                "media_links": [
                    {"refs": ["@I1@"], "path": "media/tom-1950.jpg", "outcome": "present"},
                    {"refs": ["@I3@"], "path": None, "outcome": "remote_not_fetched"},
                ],
            },
        }

    def check_image(self, path, profile="publication"):
        return None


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
    refusal = {"reason": "multiple_trees", "entry": "second.ged", "correction": "Choose one family tree."}
    summary = inspect_input(_with_reader(monkeypatch, tmp_path, verdict="refused", refusals=[refusal]))
    assert summary["refusals"][0]["reason"] == "multiple_trees"
    assert summary["refusals"][0]["message"] == "Choose one family tree."


def test_an_image_that_fails_the_decoder_refuses_the_package(tmp_path, monkeypatch):
    package = _with_reader(monkeypatch, tmp_path)
    reader = publication._package_reader()
    reader.check_image = lambda path, profile="publication": {"reason": "image_decoder_unavailable",
                                                              "correction": "Install Pillow to include these photos, "
                                                                            "or retry with the tree alone"}
    monkeypatch.setattr(publication, "_package_reader", lambda: reader)
    summary = inspect_input(package)
    assert summary["refusals"][0]["reason"] == "image_decoder_unavailable"
    assert summary["refusals"][0]["field"].startswith("media/")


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
