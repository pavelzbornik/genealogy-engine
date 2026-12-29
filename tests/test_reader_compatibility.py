"""Read older and current fictional inputs and check refusal or recovery."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import publication_fixture as pf
from engine.core import coverage, publication, publication_upload, skills_sync

FIXTURES = ROOT / "tests" / "fixtures" / "readers"


def test_publisher_reads_both_couple_report_shapes():
    old = json.loads((FIXTURES / "couple.json").read_text(encoding="utf-8"))
    current = dict(old, kind="couple", requested_generations=5, warning_codes=["compact_cards"])
    assert publication.chart_warning_codes(old) == ["poster_underfilled"]
    assert publication.chart_warning_codes(current) == ["compact_cards", "generations_limited"]
    for report in (old, current):
        assert publication._shared_clearance(report)["shared_clear"]
        for field in ("report_version", "audience", "clearance"):
            incomplete = report.copy()
            del incomplete[field]
            assert not publication._shared_clearance(incomplete)["shared_clear"]
        assert not publication._shared_clearance(dict(report, report_version=2))["shared_clear"]


def test_skill_sync_updates_an_older_bundle_and_keeps_local_files(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    with monkeypatch.context() as old:
        old.setattr(skills_sync, "ENGINE_SKILLS_DIR", FIXTURES / "skills")
        initial = skills_sync.sync_skills(str(ws), adapters=["cz"])
        assert initial["updated"] == ["genealogy-core"]
        with pytest.raises(FileNotFoundError, match="archives-fr"):
            skills_sync.sync_skills(str(ws), adapters=["fr"], dry_run=True)

    installed = ws / ".agents" / "skills"
    local = installed / "genealogy-core" / "local.md"
    local.write_text("Family notes", encoding="utf-8")
    result = skills_sync.sync_skills(str(ws), adapters=["cz"], prune=True)
    assert {"genealogy-core", "genealogy-publish", "archives-cz"} <= set(result["updated"])
    assert "archives-fr" not in result["selected"]
    marker = json.loads((installed / skills_sync.MANAGED_MARKER).read_text(encoding="utf-8"))
    assert marker["managed_skills"] == sorted(result["selected"])
    assert local.read_text(encoding="utf-8") == "Family notes"
    assert (installed / "genealogy-core" / "briefs.md").is_file()
    assert not skills_sync.sync_skills(str(ws), adapters=["cz"])["updated"]


def test_publication_reads_both_illustration_forms_and_checks_placement(tmp_path):
    pytest.importorskip("PIL")
    folder = pf.build(tmp_path, "folder")
    path = folder / "publication.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))

    def inspect_zip():
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return publication.inspect_input(shutil.make_archive(str(tmp_path / "input"), "zip", folder))

    chapter = manifest["chapters"][0]
    (photo,) = chapter["illustrations"]
    old = inspect_zip()
    assert old["verdict"] == "accepted", old["refusals"]
    assert old["manifest"]["chapters"][0]["placements"] == [
        {"file": photo, "section": None, "paragraph": None}]

    spot = {"file": photo, "section": "The two families", "paragraph": 1}
    chapter["illustrations"] = [spot]
    current = inspect_zip()
    assert current["verdict"] == "accepted", current["refusals"]
    assert current["manifest"]["chapters"][0]["placements"] == [spot]
    assert current["counts"]["media_rights"] == old["counts"]["media_rights"]

    spot["paragraph"] = 2
    refused = inspect_zip()
    assert refused["verdict"] == "refused"
    assert refused["refusals"][0]["reason"] == "paragraph_out_of_range"


def test_upload_discovery_accepts_extra_fields_but_refuses_a_different_contract(monkeypatch):
    host = "https://books.example.invalid"
    contract = {"format": "genealogy-upload", "version": 1, "client_id": "example", "scope": "upload"}
    for endpoint in ("authorize", "token", "draft", "confirm", "slot"):
        contract[endpoint + "_url"] = f"{host}/{endpoint}"
    monkeypatch.setattr(publication_upload, "_open", lambda request: contract.copy())
    assert publication_upload.discover(host)["draft_url"] == f"{host}/draft"
    contract["description"] = "Example"
    assert publication_upload.discover(host)["draft_url"] == f"{host}/draft"
    contract["version"] = 2
    with pytest.raises(publication_upload.UploadError) as error:
        publication_upload.discover(host)
    assert error.value.code == "contract_unsupported"


def test_stale_snapshot_versions_cannot_supply_extra_ids(tmp_path):
    source = tmp_path / "snapshot.json"
    source.write_text('{"sources": {"FS-001": {}}}', encoding="utf-8")
    cache = tmp_path / "cache.json"
    paths = [str(source)]
    expected = coverage.read_snapshots(paths)
    assert expected[0]["sources"] == {"FS-001"}
    assert coverage.read_snapshots(paths, str(cache)) == expected
    for version in (1, 99):
        data = json.loads(cache.read_text(encoding="utf-8"))
        assert data["version"] == 2
        data["version"] = version
        data["ids"]["sources"].append("FS-002")
        cache.write_text(json.dumps(data), encoding="utf-8")
        assert coverage.read_snapshots(paths, str(cache)) == expected
        assert json.loads(cache.read_text(encoding="utf-8"))["version"] == 2
