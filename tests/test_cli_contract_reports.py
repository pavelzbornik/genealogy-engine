"""Public JSON results from fictional workspaces."""
from contextlib import closing
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from cli_contract import json_cli, run_cli
import couple_fixture as fx
from test_backlog import _make_workspace
from test_connection_context import context
from test_connections import branches_fixture
from test_coverage_warnings import _bundle, _workspace
from engine import __main__ as cli
from engine.core import db, web_check
from engine.core.writer import apply_record_bundle


# Command, query and required keys of a result row (or of the whole object).
REPORTS = {
    "person": ("P_DOC_SIDE", "[id full_name events relationships history]"),
    "record": ("rec_1", "[id persons history transcription_missing]"),
    "volume": ("vol_1 --scan 2", "[id title records history scan_check]"),
    "place": ("pl_1", "[id name address_count events jurisdictions records]"),
    "line": ("fern", "[slug ancestors branches hypotheses]"),
    "branches": ("fern", "[lineage people on_the_line branches problems]"),
    "log": ("", "[id log_date text]"),
    "status": ("", "persons records living direct_ancestors"),
    "missing": ("", "without_transcription unlinked_records unlinked_logs documented_ancestors_without_records"),
    "conflicts": ("", "[person_id kind events]"),
    "missing-parents": ("", "[id parent_count sources named_near_cue]"),
    "uncertain": ("", "[id reading_confidence reading_review persons]"),
    "handoff": ("", "desk in_progress overdue_requests ready_requests recent_log content_warnings"),
    "weak-links": ("", "summary links no_evidence"),
    "line-ends": ("", "summary ends"),
    "backlog": ("", "generated_at summary items"),
}
CONNECTIONS = [
    "compare ada --candidate iris --candidate other", "explain ada bram", "gaps --person ada",
    "person ada", "record fern_42", "witness iris", "between ada bram", "branch first away",
    "house east", "place fern", "organization guild", "scan",
]
RESPONSES = {
    **{"report " + name: f"0 --json {keys}, 2 invalid query or database error"
       for name, (_, keys) in REPORTS.items()},
    **{"connections " + cmd.split()[0]:
       "0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable"
       for cmd in CONNECTIONS},
    "sql": "0 --json columns, rows. 2 invalid or disallowed query",
    "date": "0 JSON iso, year, month, day, precision, orig_text, orig_calendar. Unknown words warn on stderr",
    "ontology describe": "0 JSON kind, roles, required_roles, structured_fields, enabled_adapters. 2 unknown event",
    "sync": "0 JSON db_path, changed_files, deleted_files, total_files, full_rebuild",
    "check": "0 --json hard, soft, info and counts, optional audit or fixed_event_copies. "
             "With --staged, ok, errors, checked_files, elapsed_s. 1 findings, 2 staged check failed",
    "audit": "0 --json summary and findings, 1 errors or strict warnings, 2 database error",
    "search": "0 JSON hits with entity type, ID and snippet",
    "web-check": "0 --json broken_count, broken, visited_paths or comparison counts and lists. 1 broken links",
    "coverage": "0 JSON summary, snapshots, queue_total, queue. --json returns the full queue or, with --by, archives. "
                "Diff gives nove_zapisy, nove_fs, splnene_kroky, souhrn_pred, souhrn_po. 2 invalid options",
    "ideas": "0 --json categories of suggestions",
    "consistency export": "0 JSON out, records plus JSONL with record_id and participants. 2 I/O or database error",
    "consistency import": "0 JSON dry_run, participants_filled, values_written, refused. 2 unreadable or malformed file",
    "extraction eval": "0 --json verified_records and checks, --list [id, kind, verified]. 2 no verified records",
    "book migrate": "0 JSON stories, project, dry_run and sync on write. 2 invalid plan",
    "export book": "0 JSON scope, persons, chapters, html_path, pdf_path, privacy. 2 blocked JSON or invalid options",
    "export gedcom": "0 GEDCOM or file message. 2 blocked JSON clearance, summary, people, next on stderr (stdout with --out)",
    "export engine-package": "0 JSON target_dir, copied_engine_files, copied_test_files, privacy_leaks. 2 target exists without --overwrite",
    "import gedcom": "0 JSON workspace, root_person_id, counts, privacy_warnings, reasoner, fidelity. 2 missing or invalid input or uninitialized workspace",
}
RESPONSES["report backlog"] += ". With --diff, tiers, resolved_keys, added_keys"


def test_reports(tmp_path, capsys):
    root, path, con = _make_workspace(tmp_path)
    database = ["--db", str(path)]
    with closing(con):
        project = {"root_person_id": "P_ROOT", "lineages": [{"slug": "fern", "name": "Fern", "legacy_k": 2}]}
        con.execute("INSERT INTO _meta VALUES ('project_json', ?)", (json.dumps(project),))
        con.execute("INSERT INTO search_log(id, text, source_file) VALUES ('log1', 'Checked', 'fixture')")
        con.execute("UPDATE records SET orig_text='Doc Relative, son of Fern', reading_confidence='uncertain' WHERE id='rec_1'")
        con.execute("INSERT INTO events(id,kind,date_iso,source_file) VALUES ('alt','birth','1811-01-01','fixture')")
        con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                    "VALUES ('alt','P_ANC_DEAD','principal','fixture')")
        con.commit()

    results = {}
    for name, (query, fields) in REPORTS.items():
        args = ["report", name, *query.split(), "--json", "--no-sync"]
        data = results[name] = json_cli(root, database + args)
        row = data[0] if fields.startswith("[") else data
        assert set(fields.strip("[]").split()) <= row.keys(), name
        assert run_cli(tmp_path, args, 2) == "" and capsys.readouterr().err, name
    assert results["person"][0]["id"] == "P_DOC_SIDE"
    assert results["missing-parents"][0]["sources"][0]["record_id"] == "rec_1"
    assert results["conflicts"][0]["person_id"] == "P_ANC_DEAD"
    assert results["status"]["persons"] == 7
    assert results["volume"][0]["scan_check"]["already_read"] is False
    snapshot = tmp_path / "before.json"
    snapshot.write_text(json.dumps(results["backlog"]), encoding="utf-8")
    diff = json_cli(root, database + ["report", "backlog", "--json", "--no-sync", "--diff", str(snapshot)])
    assert diff["added_keys"] == diff["resolved_keys"] == [] and diff["tiers"]
    assert run_cli(root, database + ["report", "weak-links", "--no-sync", "--limit", "-1"], 2) == ""
    assert run_cli(root, database + ["report", "branches", "unknown", "--no-sync"], 2) == ""


def test_connections(tmp_path, capsys):
    with closing(context(branches_fixture())) as src, closing(db.connect_db(db.default_db_path(str(tmp_path)))) as dest:
        src.backup(dest)
    for command in CONNECTIONS:
        args = ["connections", *command.split(), "--json", "--no-sync"]
        data = json_cli(tmp_path, args)
        assert data["schema_version"] == 1 and data["mode"] == args[1]
        assert data["status"] and isinstance(data["scope"], dict)
        assert isinstance(data["warnings"], list) and "frequent" in data
        page = data["page"]
        assert (page["limit"], page["offset"]) == (20, 0)
        assert page["returned"] == len(data["groups"]) <= page["total"]
        for group in data["groups"]:
            assert group["key"] and group["evidence_count"] >= 0
        assert run_cli(tmp_path, args + ["--offset", "-1"], 2) == ""
        assert capsys.readouterr().err


def test_date_and_ontology(tmp_path, capsys):
    result = json_cli(tmp_path, ["date", "1900-03-14"])
    assert (result["iso"], result["year"], result["precision"]) == ("1900-03-14", 1900, "exact")
    assert json_cli(tmp_path, ["date", "unknownword 1900"])["precision"] == "approx"
    assert capsys.readouterr().err
    root = _workspace(tmp_path)
    event = json_cli(root, ["ontology", "describe", "birth"])
    assert event["kind"] == "birth" and event["roles"]["principal"]["required"]
    assert run_cli(root, ["ontology", "describe", "unknown"], 2) == ""


def test_projection(tmp_path, monkeypatch):
    root, con, ids = fx.build_tiny_workspace(tmp_path)
    con.close()
    synced = json_cli(root, ["sync"])
    assert synced["full_rebuild"] is False and synced["deleted_files"] == synced["changed_files"] == 0
    assert Path(synced["db_path"]).is_file() and synced["total_files"] > 0
    query = ["sql", "--json", "--no-sync"]
    assert json_cli(root, query + ["SELECT count(*) AS n FROM persons"]) == {"columns": ["n"], "rows": [[5]]}
    assert run_cli(root, query + ["BEGIN"], 2) == ""
    hits = json_cli(root, ["search", "Jean", "--type", "person"])
    assert hits[0]["entity_id"] == ids["Jean"] and hits[0]["snippet"]
    assert json_cli(root, ["search", "AbsentName"]) == []
    result = json_cli(root, ["check", "--json", "--audit"])
    assert result["hard"] == [] and result["soft_count"] == len(result["soft"])
    assert result["audit"]["summary"]["error"] == 0
    assert json_cli(root, ["audit", "--json"])["summary"]["error"] == 0
    assert run_cli(tmp_path, ["audit", "--json", "--no-sync"], 2) == ""
    monkeypatch.setattr(cli.audit_mod, "run_audit", lambda *a, **kw: {"summary": {"error": 0, "warning": 1}})
    assert json_cli(root, ["audit", "--strict", "--json"], 1)["summary"]["warning"] == 1
    monkeypatch.setattr(cli, "run_reasoner", lambda *a, **kw: {"hard_count": 1, "hard": [{}], "soft": [], "soft_count": 0})
    assert json_cli(root, ["check", "--json"], 1)["hard_count"] == 1


def test_web_check(tmp_path, monkeypatch):
    def fetch(url, **kwargs):
        return (404 if "broken.invalid" in url else 200, "text/html", url, b"")

    monkeypatch.setattr(web_check, "_fetch", fetch)
    good, bad = "https://good.invalid", "https://broken.invalid"
    assert json_cli(tmp_path, ["web-check", good, "--json"])["broken"] == []
    assert json_cli(tmp_path, ["web-check", bad, "--json"], 1)["broken_count"] == 1
    compared = json_cli(tmp_path, ["web-check", bad, "--compare", good, "--json"], 1)
    assert compared["missing_on_new_count"] == compared["new_broken_count"] == 1


def test_consistency_and_extraction(tmp_path):
    root = _workspace(tmp_path)
    evaluate = ["extraction", "eval", "--json"]
    assert run_cli(root, evaluate, 2) == ""
    bundle = _bundle(father={"age_text": "30", "occupation": "cultivateur"}, godfather={"occupation": "tisserand"})
    apply_record_bundle(root, bundle)
    json_cli(root, ["record", "verify", "rec_1"])
    assert json_cli(root, evaluate + ["--list"])[0]["id"] == "rec_1"
    data = json_cli(root, evaluate)
    assert data["verified_records"] == 1 and data["checks"]["age"]["removals"] == 1
    path = tmp_path / "records.jsonl"
    result = json_cli(root, ["consistency", "export", str(path), "--persons", "all"])
    assert result == {"out": str(path), "records": 1}
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row["record_id"] == "rec_1" and row["participants"]
    row["participants"][0]["recorded"] = {"given_name": "AbsentName"}
    path.write_text(json.dumps(row), encoding="utf-8")
    result = json_cli(root, ["consistency", "import", str(path), "--dry-run"])
    assert result["dry_run"] and result["values_written"] == 0 and result["refused"]
    assert run_cli(root, ["consistency", "export", str(tmp_path)], 2) == ""
    assert run_cli(root, ["consistency", "import", str(tmp_path)], 2) == ""


def test_coverage_and_ideas(tmp_path):
    root, con, _ = fx.build_tiny_workspace(tmp_path)
    con.close()
    snapshot = tmp_path / "snapshot.json"
    args = ["coverage", "--snapshots", "absent-*.json"]
    report = json_cli(root, args + ["--out", str(snapshot)])
    assert report["queue_total"] == len(report["queue"])
    assert report["snapshots"] and "summary" in report
    grouped = json_cli(root, args + ["--by", "archive", "--json"])
    assert "archives" in grouped and grouped["queue_total"] == report["queue_total"]
    diff = json_cli(root, args + ["--diff", str(snapshot)])
    assert diff["souhrn_pred"] == diff["souhrn_po"] and not diff["nove_zapisy"]
    assert run_cli(root, args + ["rozdil"], 2) == ""
    ideas = json_cli(root, ["ideas", "--json"])
    assert isinstance(ideas, dict) and all(isinstance(lines, list) for lines in ideas.values())


def test_book(tmp_path):
    root, con, _ = fx.build_tiny_workspace(tmp_path)
    con.close()
    plan = json_cli(root, ["book", "migrate", "{}", "--dry-run"])
    assert plan["dry_run"] and plan["stories"] == [] and "project" in plan
    assert run_cli(root, ["book", "migrate", '{"unknown":1}', "--dry-run"], 2) == ""
    out = tmp_path / "book.html"
    args = ["export", "book", "-o", str(out)]
    assert run_cli(root, args + ["--scope", "branch"], 2) == "" and not out.exists()
    result = json_cli(root, args)
    assert result["scope"] == "family" and result["persons"] == 3
    assert result["privacy"]["rendition"] == "proof"
    assert result["html_path"] == str(out) and out.is_file()


def test_gedcom(tmp_path, monkeypatch, capsys):
    from engine.core.publication_privacy import SharedEditionBlocked
    from engine.core.scaffold import init_workspace

    root = tmp_path / "new"
    init_workspace(str(root), project_id="new", name="New family", locale="fr")
    source = tmp_path / "tiny.ged"
    source.write_text("0 HEAD\n0 @I8@ INDI\n1 NAME Rose /Fern/\n1 SEX F\n0 TRLR\n", encoding="utf-8")
    result = json_cli(root, ["import", "gedcom", str(source), "--merge"])
    assert result["counts"]["persons"] == 1 and result["root_person_id"] and "fidelity" in result
    assert run_cli(root, ["import", "gedcom", str(source), "--merge"], 2) == ""
    export = ["export", "gedcom"]
    assert run_cli(root, export).startswith("0 HEAD")
    blocked = SharedEditionBlocked(["withheld"])
    blocked.review = {"summary": {"findings": 1}, "people": [], "fields": {}, "kept": {}}
    monkeypatch.setattr(cli, "export_gedcom", Mock(side_effect=blocked))
    out = tmp_path / "shared.ged"
    response = json_cli(root, export + ["--out", str(out)], 2)
    assert response["clearance"] == "blocked" and response["summary"]["findings"] == 1 and not out.exists()
    capsys.readouterr()
    assert run_cli(root, export, 2) == ""
    assert json.loads(capsys.readouterr().err)["clearance"] == "blocked"


def test_extraction_destination(tmp_path, monkeypatch):
    from engine import extract

    target = tmp_path / "target"
    extract_repo = Mock(return_value={"target_dir": str(target), "copied_engine_files": 2,
                                      "copied_test_files": 1, "privacy_leaks": 0})
    monkeypatch.setattr(extract, "extract_engine_repo", extract_repo)
    result = json_cli(tmp_path, ["export", "engine-package", str(target)])
    extract_repo.assert_called_once_with(str(tmp_path), str(target), overwrite=False)
    assert result["target_dir"] == str(target) and result["privacy_leaks"] == 0
