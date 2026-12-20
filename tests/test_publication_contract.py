"""End-to-end contract between the publishing layer and the import layer's package reader.

Runs only where engine.core.gedcom_package and engine.core.gedcom_fidelity exist: the real open_package and account
feed validate_manifest and check_assignment through inventory_from_account. Synthetic data only.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

pytest.importorskip("engine.core.gedcom_package", reason="the import layer's package reader is not in this engine yet")
pytest.importorskip("engine.core.gedcom_fidelity", reason="the import layer's accounting is not in this engine yet")

from engine.core.publication import inspect_input  # noqa: E402
import publication_fixture as pf  # noqa: E402

try:
    import PIL  # noqa: F401
    HAVE_DECODER = True
except ImportError:
    HAVE_DECODER = False


@pytest.mark.parametrize("kind, kind_out", [("gedcom", "gedcom"), ("tree_zip", "tree_zip"),
                                             ("publication_zip", "publication_zip")])
def test_valid_inputs_are_accepted(tmp_path, kind, kind_out):
    if kind != "gedcom" and not HAVE_DECODER:
        pytest.skip("photos need an installed image decoder")
    summary = inspect_input(pf.build(tmp_path, kind))
    assert summary["verdict"] == "accepted", summary["refusals"]
    assert summary["input"]["kind"] == kind_out
    assert summary["counts"]["people"] == 8 and summary["counts"]["families"] == 3
    assert summary["counts"]["media_links"]["remote_not_fetched"] == 1


def test_the_publication_package_reports_rights(tmp_path):
    if not HAVE_DECODER:
        pytest.skip("photos need an installed image decoder")
    summary = inspect_input(pf.build(tmp_path, "publication_zip"))
    assert summary["counts"]["chapters"] == 1
    assert summary["counts"]["media_rights"] == {"permitted": 1, "review_required": 1, "withheld": 0}


@pytest.mark.parametrize("fault, field, reason", [
    ("unassigned_text", "notes.txt", "unassigned"),
    ("bad_family", "chapters[0].family", "family_unknown"),
    ("version2", "version", "version_unsupported"),
    ("two_trees", "input", "multiple_trees"),
])
def test_faults_keep_their_field_and_reason(tmp_path, fault, field, reason):
    if not HAVE_DECODER:
        pytest.skip("photos need an installed image decoder")
    summary = inspect_input(pf.build(tmp_path, "publication_zip", fault))
    assert summary["verdict"] == "refused"
    assert (summary["refusals"][0]["field"], summary["refusals"][0]["reason"]) == (field, reason)


def test_gedcom_5_5_is_local_only(tmp_path):
    ged = tmp_path / "old.ged"
    ged.write_text(pf.FIXTURE.joinpath("family.ged").read_text(encoding="utf-8").replace("2 VERS 5.5.1", "2 VERS 5.5"),
                   encoding="utf-8")
    assert inspect_input(ged)["refusals"][0]["reason"] == "version_unsupported"
    assert inspect_input(ged, profile="local")["verdict"] == "accepted"
