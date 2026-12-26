"""`record update` sets `extraction_state` to complete or partial, with the checks `record apply` runs."""
from __future__ import annotations

import pytest

from test_coverage_warnings import _bundle, _codes, _workspace
from engine.core.batch import run_manifest
from engine.core.edits import set_verified, show_record, update_record
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


def _record(tmp_path, state="complete"):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _bundle(state="partial" if state == "partial" else "complete"))
    if state not in ("complete", "partial"):
        path = CanonicalStore(root).record_shard_path("vol_x")
        records = read_json(path)
        if state is None:
            del records["rec_1"]["extraction_state"]
        else:
            records["rec_1"]["extraction_state"] = state
        write_json_atomic(path, records)
    return root


@pytest.mark.parametrize("old", ["complete", None])
def test_partial_clears_the_verified_mark(tmp_path, old):
    root = _record(tmp_path, old)
    set_verified(root, "rec_1")
    result = update_record(root, "rec_1", {"extraction_state": "partial"})
    assert result["changed"] == ["extraction_state", "extraction_verified"]
    assert not result.get("warnings")
    record = show_record(root, "rec_1")
    assert record["extraction_state"] == "partial" and "extraction_verified" not in record


@pytest.mark.parametrize("dry_run", [True, False])
def test_complete_gives_the_warnings_of_record_apply(tmp_path, dry_run):
    root = _record(tmp_path, "partial")
    result = update_record(root, "rec_1", {"extraction_state": "complete"}, dry_run=dry_run)
    assert _codes(result["warnings"]) == ["age_not_extracted", "occupation_not_extracted", "occupation_not_extracted"]
    assert show_record(root, "rec_1")["extraction_state"] == ("partial" if dry_run else "complete")


def test_an_unrelated_update_gives_no_completeness_warnings(tmp_path):
    root = _record(tmp_path)
    assert "warnings" not in update_record(root, "rec_1", {"summary": "New"})


@pytest.mark.parametrize("value", ["cited", "legacy_backfill", "done", "", None, True, ["partial"]])
def test_other_values_are_refused(tmp_path, value):
    root = _record(tmp_path)
    with pytest.raises(ValueError, match="extraction_state.*complete or partial"):
        update_record(root, "rec_1", {"extraction_state": value})
    assert show_record(root, "rec_1")["extraction_state"] == "complete"


@pytest.mark.parametrize("old", ["cited", "legacy_backfill"])
@pytest.mark.parametrize("new", ["complete", "partial"])
def test_a_state_the_engine_set_stays(tmp_path, old, new):
    root = _record(tmp_path, old)
    with pytest.raises(ValueError, match=f"rec_1 has extraction_state {old}.*record apply"):
        update_record(root, "rec_1", {"extraction_state": new})
    assert update_record(root, "rec_1", {"summary": "New"})["changed"] == ["summary"]
    assert show_record(root, "rec_1")["extraction_state"] == old


def test_batch_step(tmp_path):
    root = _record(tmp_path)
    step = {"op": "record update", "record_id": "rec_1", "patch": {"extraction_state": "partial"}}
    assert run_manifest(root, {"steps": [step]})["ok"]
    assert show_record(root, "rec_1")["extraction_state"] == "partial"
    step["patch"] = {"extraction_state": "cited"}
    assert not run_manifest(root, {"steps": [step]})["ok"]
