"""Research items and their event log through the `research` CLI.

Event kinds and statuses (zalozeni, odeslani, probiha …) are the engine's stored data contract and stay as they are.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core import research
from engine.core.db import default_db_path, sync_db
from engine.core.storage import CanonicalStore, append_jsonl, read_json, read_jsonl, write_json_atomic
from engine.migrate_v1 import _merge_research_source

CLI = os.path.join(ROOT, "cli.py")


@pytest.fixture
def workspace(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test"})
    directory = store.research_dir()
    write_json_atomic(os.path.join(directory, "requests.json"), {"Z": {"id": "Z", "source_id": "X"}})
    write_json_atomic(os.path.join(directory, "sources.json"), {"X": {"id": "X", "name": "Archive"}})
    return store


def run(store, *args, ok=True):
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", CLI, "--root", store.root, "research", *args],
                            capture_output=True, text=True, encoding="utf-8")
    assert (result.returncode == 0) == ok, result.stderr
    return json.loads(result.stdout) if ok else result.stderr


def entry(store, name, data):
    path = os.path.join(store.root, name + ".json")
    write_json_atomic(path, data)
    return path


def add_question(store, **fields):
    run(store, "add", entry(store, "item", dict({"id": "A", "title": "Question"}, **fields)))


def test_add(workspace):
    add_question(workspace)
    assert read_json(os.path.join(workspace.research_dir(), "items.json"))["A"]["title"] == "Question"


def test_sync_preserves_private_research_and_rebuilds_coerced_flags(workspace):
    path = os.path.join(workspace.research_dir(), "items.json")
    items = {
        key: {"id": key, "title": "Working " + key, **fields}
        for key, fields in {
            "approved": {"public": True, "public_title": "The mill"},
            "private": {"public": False, "public_title": "The river"},
            "absent": {"public_title": "The bridge"},
            "string": {"public": "false", "public_title": "The road"},
            "number": {"public": 1, "public_title": "The school"},
            "numeric_title": {"public": True, "public_title": 42},
            "blank_title": {"public": True, "public_title": " \ufeff "},
            "array_title": {"public": True, "public_title": ["The farm"]},
        }.items()
    }
    write_json_atomic(path, items)
    sync_db(workspace.root)
    db = default_db_path(workspace.root)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE _meta SET value = '1.3.13' WHERE key = 'schema_version'")
        con.execute("UPDATE research_items SET public_flag = 1, public_title = '42'")
    assert sync_db(workspace.root)["full_rebuild"]
    with sqlite3.connect(db) as con:
        assert con.execute(
            "SELECT id, public_title FROM research_items WHERE public_flag = 1 AND public_title IS NOT NULL"
        ).fetchall() == [("approved", "The mill")]
        assert con.execute("SELECT COUNT(*) FROM research_items").fetchone()[0] == len(items)
    assert run(workspace, "status")["items"]["private"]["title"] == "Working private"
    assert read_json(path) == items


def test_event_validation(workspace):
    add_question(workspace)
    event = {"kind": "odeslani", "item_ids": ["A"], "request_id": "Z", "date": "2026-01-01"}
    run(workspace, "event", entry(workspace, "event", event))
    assert len(read_jsonl(os.path.join(workspace.research_dir(), "events.jsonl"))) == 1
    for changes in ({"kind": "unknown"}, {"item_ids": ["missing"]}, {"date": "2026-02-30"}):
        run(workspace, "event", entry(workspace, "bad", dict(event, **changes)), ok=False)


def test_fix_preserves_history(workspace):
    add_question(workspace)
    event = run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"], "text": "old"}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"text": "new"}))
    rows = read_jsonl(os.path.join(workspace.research_dir(), "events.jsonl"))
    assert rows[0]["text"] == "old" and rows[1]["corrects"] == event["id"]
    assert run(workspace, "status")["items"]["A"]["events"][0]["text"] == "new"
    with sqlite3.connect(default_db_path(workspace.root)) as con:
        assert con.execute("SELECT text FROM research_events WHERE id = ?", (event["id"],)).fetchone()[0] == "new"


def test_status_and_reminder(workspace):
    add_question(workspace)
    run(workspace, "event", entry(workspace, "event",
                                  {"kind": "odeslani", "item_ids": ["A"], "request_id": "Z", "date": "2026-01-01"}))
    assert run(workspace, "status", "--today", "2026-02-01")["overdue_requests"] == ["Z"]
    assert run(workspace, "status", "--today", "2026-01-31")["overdue_requests"] == []
    run(workspace, "event", entry(workspace, "answer",
                                  {"kind": "odpoved", "item_ids": ["A"], "request_id": "Z", "date": "2026-02-01"}))
    status = run(workspace, "status", "--today", "2026-02-01")
    assert status["overdue_requests"] == [] and status["items"]["A"]["status"] == "probiha"


def test_fix_changes_migrated_closed_status(workspace):
    add_question(workspace, status="uzavreno")
    event = run(workspace, "event", entry(workspace, "event", {"kind": "uzavreni", "item_ids": ["A"], "reason": "vyreseno"}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"kind": "pokus", "source_id": "X"}))
    assert run(workspace, "status")["items"]["A"]["status"] == "probiha"


def test_fix_can_cancel_event(workspace):
    add_question(workspace)
    event = run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"]}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"cancel": True}))
    assert run(workspace, "status")["items"]["A"]["events"] == []


def test_cancel_event_with_existing_sensitive_public_text(workspace):
    add_question(workspace)
    append_jsonl(os.path.join(workspace.research_dir(), "events.jsonl"),
                 {"id": "old", "kind": "zalozeni", "item_ids": ["A"], "public_text": "a@example.org"})
    run(workspace, "fix", "old", entry(workspace, "cancel", {"cancel": True}))
    assert run(workspace, "status")["items"]["A"]["events"] == []


def test_undated_event_can_be_corrected_and_cancelled(workspace):
    add_question(workspace)
    event = run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"], "date": None}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"text": "correction"}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"cancel": True}))
    assert run(workspace, "status")["items"]["A"]["events"] == []


@pytest.mark.parametrize("reserved", ["id", "corrects", "event", "cancel", "recorded_at"])
def test_new_event_rejects_reserved_fields(workspace, reserved):
    add_question(workspace)
    event = {"kind": "zalozeni", "item_ids": ["A"], reserved: "unexpected"}
    run(workspace, "event", entry(workspace, "event", event), ok=False)
    assert read_jsonl(os.path.join(workspace.research_dir(), "events.jsonl")) == []


# The price check matches the Czech currency (Kč / korun).
@pytest.mark.parametrize("text", ["write to a@example.org", "phone 123 456 789", "price 200 Kč", "Jan Novák"])
def test_public_text_rejects_sensitive_information(workspace, text):
    sources = os.path.join(workspace.research_dir(), "sources.json")
    write_json_atomic(sources, {"X": {"id": "X", "name": "Archive", "contacts": ["Jan Novák"]}})
    add_question(workspace)
    run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"], "public_text": text}),
        ok=False)


def test_public_item_title_and_source_are_checked(workspace):
    sources = os.path.join(workspace.research_dir(), "sources.json")
    write_json_atomic(sources, {"X": {"id": "X", "name": "call 123 456 789"}})
    item = {"id": "A", "title": "Question", "public": True, "public_title": "a@example.org",
            "extra": {"sources": [{"id": "X"}]}}
    run(workspace, "add", entry(workspace, "item", item), ok=False)
    item["public_title"] = "Question"
    run(workspace, "add", entry(workspace, "item", item), ok=False)


def test_migration_preserves_legacy_source_contacts():
    sources = {"X": {"id": "X", "name": "Archive"}}
    _merge_research_source(sources, "X", {"nazev": "Archive", "kontakty": ["Jan Novák"]})
    assert sources["X"]["contacts"] == ["Jan Novák"]


def test_recorded_at_increases_even_with_future_previous_event(workspace):
    add_question(workspace)
    path = os.path.join(workspace.research_dir(), "events.jsonl")
    append_jsonl(path, {"id": "old", "kind": "zalozeni", "item_ids": ["A"], "recorded_at": "2099-01-01T00:00:00"})
    event = run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"]}))
    assert event["recorded_at"] > "2099-01-01T00:00:00"


def test_event_reports_written_when_sync_fails(workspace, monkeypatch):
    research.add_item(workspace.root, {"id": "A", "title": "Question"})

    def fail_sync(*args, **kwargs):
        raise OSError("database locked")

    monkeypatch.setattr(research, "sync_db", fail_sync)
    result = research.write_event(workspace.root, {"kind": "zalozeni", "item_ids": ["A"]})
    assert "database locked" in result["sync_error"]
    assert len(read_jsonl(os.path.join(workspace.research_dir(), "events.jsonl"))) == 1


def test_source_states_and_next_steps(workspace):
    add_question(workspace, extra={"sources": [{"id": "X", "status": "probiha", "next_step": "Original"}]})

    def event(kind, date, **fields):
        run(workspace, "event", entry(workspace, "event", dict(kind=kind, date=date, item_ids=["A"], **fields)))

    event("odeslani", "2026-01-01", request_id="Z")
    assert run(workspace, "status")["items"]["A"]["sources"]["X"]["status"] == "cekame"
    event("odpoved", "2026-01-02", request_id="Z")
    assert run(workspace, "status")["items"]["A"]["sources"]["X"]["status"] == "probiha"
    event("dalsi_krok", "2026-01-03", source_id="X", next_step="Next")
    event("vycerpano_u_zdroje", "2026-01-04", source_id="X")
    event("uzavreni", "2026-01-05", reason="vyreseno")
    event("znovuotevreni", "2026-01-06")
    source = run(workspace, "status")["items"]["A"]["sources"]["X"]
    assert source == {"status": "vycerpano", "next_step": "Next"}


@pytest.mark.parametrize("first,second", [
    (None, {"kind": "odpoved", "request_id": "Z"}),
    ({"kind": "uzavreni", "reason": "vyreseno"}, {"kind": "uzavreni", "reason": "vyreseno"}),
    (None, {"kind": "znovuotevreni"}),
])
def test_sequence_rules(workspace, first, second):
    add_question(workspace)
    if first:
        run(workspace, "event", entry(workspace, "first", dict(first, item_ids=["A"], date="2026-01-01")))
    run(workspace, "event", entry(workspace, "second", dict(second, item_ids=["A"], date="2026-01-02")), ok=False)


def test_correction_cannot_break_later_sequence(workspace):
    add_question(workspace)
    sent = run(workspace, "event", entry(workspace, "sent",
                                         {"kind": "odeslani", "request_id": "Z", "item_ids": ["A"], "date": "2026-01-01"}))
    run(workspace, "event", entry(workspace, "answer",
                                  {"kind": "odpoved", "request_id": "Z", "item_ids": ["A"], "date": "2026-01-02"}))
    run(workspace, "fix", sent["id"], entry(workspace, "fix", {"cancel": True}), ok=False)


def test_draft_does_not_add_source(workspace):
    add_question(workspace)
    run(workspace, "event", entry(workspace, "concept", {"kind": "koncept", "request_id": "Z", "item_ids": ["A"]}))
    assert run(workspace, "status")["items"]["A"]["sources"] == {}


def test_research_item_archive_reopen(workspace):
    add_question(workspace, extra={"side_cards": ["Index"]})
    run(workspace, "request", "set", "Z", entry(workspace, "request", {"item_ids": ["A"]}))
    assert "Z" in run(workspace, "item", "remove", "A", ok=False)
    preview = run(workspace, "item", "archive", "A", "--dry-run")
    assert "events.jsonl" in str(preview["files"])
    assert run(workspace, "item", "list")["A"]["events"] == []
    run(workspace, "item", "archive", "A")
    closed = run(workspace, "item", "show", "A")
    assert closed["status"] == "uzavreno" and closed["reason"] == "odlozeno"
    run(workspace, "item", "archive", "A", ok=False)
    run(workspace, "item", "reopen", "A")
    run(workspace, "item", "reopen", "A", ok=False)
    view = run(workspace, "status")
    assert view["requests"]["Z"]["item_ids"] == ["A"]
    assert view["items"]["A"]["status"] == "probiha"
    assert [e["kind"] for e in view["items"]["A"]["events"]] == ["uzavreni", "znovuotevreni"]


def test_item_patch_and_unused_removal(workspace):
    add_question(workspace, public=True, public_title="Index", extra={"side_cards": ["Old"]})
    patch = entry(workspace, "changes", {"public_title": None, "title": "New", "extra": {"public_remaining": "Find"}})
    assert "New" not in str(run(workspace, "item", "update", "A", patch, "--dry-run"))
    assert run(workspace, "item", "show", "A")["public_title"] == "Index"
    run(workspace, "item", "update", "A", patch)
    item = run(workspace, "item", "show", "A")
    assert item["title"] == "New" and "public_title" not in item
    assert item["extra"] == {"side_cards": ["Old"], "public_remaining": "Find"}
    for bad in ({"extra": None}, {"title": None}, {"status": "closed"}, {"id": "B"}, {"person_ids": ["missing"]},
                {"extra": {"sources": [{"id": "missing"}]}}, {"extra": {"unknown": 1}},
                {"public_title": "a@example.org"}, {"title": "a@example.org"}, {"public": "false"}):
        run(workspace, "item", "update", "A", entry(workspace, "bad", bad), ok=False)
    assert run(workspace, "item", "show", "A") == item
    assert run(workspace, "item", "remove", "A", "--dry-run")["blockers"] == []
    run(workspace, "item", "remove", "A")
    assert run(workspace, "item", "list") == {}
    with sqlite3.connect(default_db_path(workspace.root)) as con:
        assert not con.execute("SELECT id FROM research_items").fetchall()


def _register_record_and_volume(store):
    write_json_atomic(store.volumes_path(), {"vol_mill": {"id": "vol_mill", "title": "Mill register"}})
    write_json_atomic(store.record_shard_path("vol_mill"), {"rec_mill": {"id": "rec_mill", "volume_id": "vol_mill"}})


@pytest.mark.parametrize("fields", [
    {"extra": {"sources": [{"id": "X"}, {"id": "rec_mill"}, {"id": "vol_mill"}]}},
    {"source_ids": ["X", "rec_mill", "vol_mill"]},
])
def test_add_and_update_accept_the_same_source_ids(workspace, fields):
    _register_record_and_volume(workspace)
    add_question(workspace, **fields)
    run(workspace, "item", "update", "A", entry(workspace, "patch", {"title": "New"}))
    add_question(workspace, id="B")
    run(workspace, "item", "update", "B", entry(workspace, "patch", fields))
    items = run(workspace, "item", "list")
    assert items["A"]["title"] == "New"
    for key, value in fields.items():
        assert items["A"][key] == items["B"][key] == value


@pytest.mark.parametrize("fields, needle", [
    ({"extra": {"sources": [{"id": "missing"}]}}, "Unknown research source: missing"),
    ({"source_ids": ["missing"]}, "Unknown research source: missing"),
    ({"source_ids": "X"}, "Expected a list of sources"),
    ({"extra": {"sources": {"id": "X"}}}, 'extra.sources must be a list of objects like {"id": "S1"}'),
    ({"extra": {"sources": ""}}, 'extra.sources must be a list of objects like {"id": "S1"}'),
    ({"extra": {"sources": [{"next_step": "Read"}]}}, "must be an object with an id"),
    ({"extra": {"sources": [{"id": " "}]}}, "must be an object with an id"),
    ({"extra": {"sources": [{"id": "X"}, "X"]}}, 'extra.sources[1] must be an object with an id, like {"id": "S1"}, not "X"'),
    ({"extra": {"sources": [{"id": "X", "page": "4"}]}}, "Invalid source fields"),
    ({"extra": {"sources": [{"id": "X", "status": 1}]}}, "Invalid source fields"),
])
def test_add_and_update_refuse_the_same_sources(workspace, fields, needle):
    add_question(workspace)
    path = os.path.join(workspace.research_dir(), "items.json")
    before = read_json(path)
    assert needle in run(workspace, "add", entry(workspace, "item", dict({"id": "B", "title": "Q"}, **fields)), ok=False)
    assert needle in run(workspace, "item", "update", "A", entry(workspace, "patch", fields), ok=False)
    assert read_json(path) == before


def test_malformed_stored_sources_are_shown_flagged_and_repairable(workspace):
    path = os.path.join(workspace.research_dir(), "items.json")
    stored = {
        "A": {"id": "A", "title": "Text", "public": True, "public_title": "Index",
              "extra": {"sources": ["X", {"id": "X", "status": "probiha"}, {"next_step": "Read"}]}},
        "B": {"id": "B", "title": "Not a list", "extra": {"sources": "X"}},
        "C": {"id": "C", "title": "Good", "extra": {"sources": [{"id": "X"}]}},
    }
    write_json_atomic(path, stored)
    listed = run(workspace, "item", "list")
    assert run(workspace, "status")["items"] == listed
    assert run(workspace, "item", "show", "A") == listed["A"]
    assert listed["A"]["extra"] == stored["A"]["extra"] and list(listed["A"]["sources"]) == ["X"]
    assert [e.split(" ")[0] for e in listed["A"]["source_errors"]] == ["extra.sources[0]", "extra.sources[2]"]
    assert listed["B"]["source_errors"] == ['extra.sources must be a list of objects like {"id": "S1"}']
    assert "source_errors" not in listed["C"]

    checked = subprocess.run([sys.executable, "-I", "-X", "utf8", CLI, "--root", workspace.root, "check", "--json"],
                             capture_output=True, text=True, encoding="utf-8")
    assert checked.returncode == 0, checked.stderr
    result = json.loads(checked.stdout)
    found = [f for f in result["soft"] if f["rule_id"] == "research_source_shape"]
    assert [f["entity_ids"] for f in found] == [["A"], ["B"]] and result["soft_count"] == len(result["soft"])
    assert "extra.sources[0]" in found[0]["message"]

    refused = run(workspace, "item", "update", "A", entry(workspace, "patch", {"title": "New"}), ok=False)
    assert "Item A: extra.sources[0]" in refused
    assert "Item B: extra.sources" in run(workspace, "item", "update", "B", entry(workspace, "patch", {"title": "New"}),
                                          ok=False)
    run(workspace, "item", "update", "A", entry(workspace, "patch", {"extra": {"sources": [{"id": "X"}]}}))
    assert "source_errors" not in run(workspace, "item", "show", "A")


def test_check_reports_an_unreadable_item_registry(workspace):
    write_json_atomic(os.path.join(workspace.research_dir(), "items.json"), {"A": {"id": "B", "title": "Question"}})
    finding, = research.source_findings(workspace.root)
    assert finding["severity"] == "soft" and "items.json: expected matching IDs for A" in finding["message"]


def test_add_refuses_a_source_id_that_is_not_text(workspace):
    item = {"id": "A", "title": "Question", "source_id": ["X"]}
    assert "Expected text for source_id" in run(workspace, "add", entry(workspace, "item", item), ok=False)


def test_update_keeps_an_unknown_source_stored_earlier(workspace):
    path = os.path.join(workspace.research_dir(), "items.json")
    links = [{"id": "gone", "stav": "probiha"}]
    write_json_atomic(path, {"A": {"id": "A", "title": "Old", "extra": {"sources": links}}})
    run(workspace, "item", "update", "A", entry(workspace, "patch", {"title": "New"}))
    assert read_json(path)["A"] == {"id": "A", "title": "New", "extra": {"sources": links}}
    patch = {"extra": {"sources": [{"id": "gone"}, {"id": "missing"}]}}
    assert "source: missing" in run(workspace, "item", "update", "A", entry(workspace, "patch", patch), ok=False)


def test_source_history_blocks_removal(workspace):
    add_question(workspace)
    add_question(workspace, id="B")
    for key in ("Y", "W"):
        run(workspace, "source", "set", key, entry(workspace, "src", {"name": "Office"}))
    event = run(workspace, "event", entry(workspace, "attempt", {"kind": "pokus", "source_id": "W", "item_ids": ["A"]}))
    fix = run(workspace, "fix", event["id"], entry(workspace, "fix", {"source_id": "Y", "item_ids": ["B"]}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"source_id": "X", "item_ids": ["A"]}))
    run(workspace, "fix", event["id"], entry(workspace, "fix", {"cancel": True}))
    for group, key, ref in [("source", "W", event), ("source", "Y", fix), ("item", "B", fix)]:
        preview = run(workspace, group, "remove", key, "--dry-run")
        assert ref["id"] in str(preview["blockers"])
        assert ref["id"] in run(workspace, group, "remove", key, ok=False)
        assert run(workspace, group, "show", key)["id"] == key


def test_source_edits_and_references(workspace):
    run(workspace, "source", "set", "Y", entry(workspace, "src", {"name": "Hall", "url": "old"}))
    add_question(workspace, public=True, public_title="Index", extra={"sources": [{"id": "Y"}]})
    run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"], "public_text": "Ledger"}))
    for bad in ({"name": "a@example.org"}, {"contacts": ["Index"]}, {"contacts": ["Ledger"]},
                {"contacts": ["Hall"]}, {"name": None}, {"unknown": True}):
        run(workspace, "source", "set", "Y", entry(workspace, "bad", bad), ok=False)
    assert run(workspace, "source", "list")["Y"] == {"id": "Y", "name": "Hall", "url": "old"}
    assert "A" in run(workspace, "source", "remove", "Y", ok=False)
    assert "Z" in run(workspace, "source", "remove", "X", ok=False)
    run(workspace, "source", "set", "Y", entry(workspace, "src", {"url": None}))
    assert run(workspace, "source", "show", "Y") == {"id": "Y", "name": "Hall"}
    run(workspace, "item", "update", "A", entry(workspace, "patch", {"extra": {"sources": None}}))
    run(workspace, "source", "remove", "Y", "--dry-run")
    run(workspace, "source", "remove", "Y")
    assert "Y" not in run(workspace, "source", "list")


def test_research_event_help():
    help_text = subprocess.check_output([sys.executable, CLI, "research", "event", "--help"], text=True)
    assert all(kind in help_text for kind in research.KINDS)
    assert "odeslano" not in help_text and "uzavreno" not in help_text


def test_research_patch_guards(workspace):
    add_question(workspace, source_ids=["X"], extra={"side_cards": ["Old"]})
    assert "A" in run(workspace, "source", "remove", "X", ok=False)
    run(workspace, "source", "set", "X", '{"contacts":["Ada Example"],"internal":{"note":"keep"}}')
    run(workspace, "item", "update", "A", '{"public":true}')
    run(workspace, "source", "set", "X", '{"contacts":null,"name":"Ada Example"}', ok=False)
    run(workspace, "source", "set", "X", '{"internal":{"year":1900}}')
    assert run(workspace, "source", "show", "X")["internal"] == {"note": "keep", "year": 1900}
    path = os.path.join(workspace.research_dir(), "items.json")
    write_json_atomic(path, {"A": {"id": "B", "title": "Incorrect"}})
    assert "matching IDs" in run(workspace, "item", "remove", "A", ok=False)
    assert read_json(path)["A"]["id"] == "B"


def test_migrated_private_notes_do_not_block_other_writes(workspace):
    add_question(workspace)
    path = os.path.join(workspace.research_dir(), "items.json")
    write_json_atomic(path, dict(read_json(path), old={"id": "old", "public": True, "title": "Index",
                                                     "next_step": "Pay 100 Kč", "reason": "Call 123456789"}))
    run(workspace, "event", entry(workspace, "event", {"kind": "zalozeni", "item_ids": ["A"]}))
    run(workspace, "source", "set", "X", '{"name":"Town Hall"}')
    error = run(workspace, "source", "set", "X", '{"contacts":["Index"]}', ok=False)
    assert "old" in error and "title" in error and "Index" not in error


def test_sync_replays_research_after_edits_and_deletions(workspace, tmp_path):
    directory = tmp_path / "data" / "research"
    items = directory / "items.json"
    events = directory / "events.jsonl"
    requests = directory / "requests.json"
    sources = directory / "sources.json"
    item = {"id": "A", "title": "Notes", "status": "uzavreno",
            "extra": {"sources": [{"id": "X", "stav": "vycerpano"}, {"id": "Y"}]}}
    write_json_atomic(str(items), [item])
    db = default_db_path(workspace.root)

    def check(expected, *, rebuild=False):
        before = {p: p.read_bytes() for p in directory.iterdir()}
        cli = run(workspace, "status")["items"]
        assert sync_db(workspace.root)["full_rebuild"] is rebuild
        fresh = str(tmp_path / "fresh.sqlite")
        sync_db(workspace.root, fresh, force=True)
        for path in (db, fresh):
            with sqlite3.connect(path) as con:
                rows = con.execute("SELECT id, status, source_status_json, extra_json FROM research_items").fetchall()
                assert {r[0]: r[1] for r in rows} == {k: v["status"] for k, v in cli.items()}
                if cli:
                    assert rows[0][1] == expected
                    assert json.loads(rows[0][2]) == (
                        {k: v["status"] for k, v in cli["A"]["sources"].items()} if events.exists() else {}
                    )
                    assert json.loads(rows[0][3]) == item["extra"]
        assert before == {p: p.read_bytes() for p in directory.iterdir()}

    sent = dict(id="Z", kind="odeslani", date="2026-01-01", recorded_at="09:00", request_id="Z", item_ids=["A"])
    reply = dict(sent, id="A", kind="odpoved", recorded_at="10:00")
    append_jsonl(str(events), reply)
    append_jsonl(str(events), sent)
    sync_db(workspace.root)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE _meta SET value = '1.3.14' WHERE key = 'schema_version'")
        con.execute("UPDATE research_items SET status = 'uzavreno'")
    check("probiha", rebuild=True)
    append_jsonl(str(events), {"corrects": "A", "event": dict(reply, recorded_at="09:00")})
    check("cekame")  # Same timestamp, Z sorts last.
    write_json_atomic(str(requests), {"Z": {"id": "Z", "source_id": "Y"}})
    check("cekame")
    requests.unlink()
    check("cekame")
    sources.unlink()
    check("cekame")
    append_jsonl(str(events), {"corrects": "Z", "event": dict(sent, cancel=True)})
    check("probiha")
    append_jsonl(str(events), {"corrects": "A", "event": dict(reply, cancel=True)})
    check("k_provereni")
    events.unlink()
    check("uzavreno")
    item["status"] = "cekame"
    write_json_atomic(str(items), [item])
    check("cekame")
    items.unlink()
    check(None)


def test_sync_keeps_legacy_last_row_when_publication_is_withdrawn(workspace):
    path = os.path.join(workspace.research_dir(), "items.json")
    item = dict(id="A", title="Draft", public=True, public_title="Question")
    write_json_atomic(path, [item])
    db = sync_db(workspace.root)["db_path"]
    write_json_atomic(path, [item, dict(item, public=False, extra={"sources": [{}]})])
    assert "appears twice" in run(workspace, "status", ok=False)
    sync_db(workspace.root)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT public_flag FROM research_items").fetchall() == [(0,)]
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_type = 'research'").fetchone() == (0,)


def _git(store, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(["git", "-C", store.root, *args], check=True, capture_output=True, env=env)


def _event(eid, person, confidence="doc", status="accepted", record="rec_mill_1850"):
    return {"id": eid, "kind": "birth", "status": status, "date": {"iso": "1850-04-02", "year": 1850},
            "participants": [{"person_id": person, "role": "principal"}],
            "evidence": [{"record_id": record, "confidence": confidence}]}


def _records(store, name, *ids):
    write_json_atomic(os.path.join(store.data_dir, "records", name + ".json"),
                      {rid: {"id": rid, "kind": "birth"} for rid in ids})


@pytest.mark.parametrize("same_second", [False, True])
def test_stale_lists_open_items_with_newer_doc_events(workspace, same_second):
    stamp = lambda day: "2026-01-01T10:00:00+00:00" if same_second else f"2026-01-0{day}T10:00:00+00:00"
    _git(workspace, "init", "-q")
    items = {key: {"id": key, "title": "Question " + key, "person_ids": people}
             for key, people in {"A": ["p_ada"], "B": ["p_ada"], "C": ["p_bo"], "D": ["p_cy"],
                                 "E": ["p_eve"], "F": ["p_fay"]}.items()}
    del items["F"]["id"]   # keyed registries may leave the id out
    write_json_atomic(os.path.join(workspace.research_dir(), "items.json"), items)
    shard = os.path.join(workspace.data_dir, "events", "unlinked", "a.json")
    imported = _event("ev_import", "p_eve", confidence="mh", record="rec_tree")
    write_json_atomic(shard, {"ev_old": _event("ev_old", "p_bo", record="rec_old"), "ev_import": imported})
    _records(workspace, "old", "rec_old", "rec_tree")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-qm", "items", when=stamp(1))
    for item_id in ("A", "B", "C", "E"):
        run(workspace, "event", entry(workspace, "ev", {"kind": "dalsi_krok", "item_ids": [item_id], "date": "2026-01-02", "next_step": "Read the register"}))
    run(workspace, "event", entry(workspace, "ev", {"kind": "uzavreni", "item_ids": ["B"], "date": "2026-01-02",
                                                     "reason": "vyreseno"}))
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-qm", "research", when=stamp(2))
    # A newly read act documents the imported birth under its old id.
    imported["evidence"].append({"record_id": "rec_eve_1850", "confidence": "doc"})
    write_json_atomic(shard, {
        "ev_old": _event("ev_old", "p_bo", record="rec_old"),
        "ev_import": imported,
        "ev_new": _event("ev_new", "p_ada"),
        "ev_fay": _event("ev_fay", "p_fay", record="rec_fay"),
        "ev_guess": _event("ev_guess", "p_ada", confidence="prob"),
        "ev_wrong": _event("ev_wrong", "p_ada", status="rejected"),
    })
    _records(workspace, "new", "rec_mill_1850", "rec_eve_1850", "rec_fay")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-qm", "acts", when=stamp(3))
    other = os.path.join(workspace.data_dir, "events", "unlinked", "b.json")
    write_json_atomic(other, {"ev_draft": _event("ev_draft", "p_cy", record="rec_draft")})
    _records(workspace, "draft", "rec_draft")

    result = run(workspace, "stale")
    found = {item["id"]: item for item in result["items"]}
    assert sorted(found) == ["A", "D", "E", "F"]
    assert found["A"]["last_event_date"] == "2026-01-02"
    assert [(e["event_id"], e["record_ids"]) for e in found["A"]["doc_events"]] == [("ev_new", ["rec_mill_1850"])]
    assert [(e["event_id"], e["record_ids"]) for e in found["E"]["doc_events"]] == [("ev_import", ["rec_eve_1850"])]
    assert [e["event_id"] for e in found["F"]["doc_events"]] == ["ev_fay"]
    assert found["D"]["last_event_date"] is None
    assert [e["event_id"] for e in found["D"]["doc_events"]] == ["ev_draft"]
    # The check only reports: no item gains a closing event.
    assert research.status(workspace.root)["items"]["A"]["status"] != "uzavreno"


@pytest.mark.parametrize("text, kinds", [
    ("Décès de Jean Moulin à Valbois", {"death", "burial"}),
    ("Úmrtí a pohřeb Josefa", {"death", "burial"}),
    ("Matrimonio di Rosa Verdi", {"banns", "marriage"}),
    ("Mariage et baptême à Pinsart", {"banns", "marriage", "birth", "baptism"}),
    ("Narození Anny", {"birth", "baptism"}),
    ("Ruoli matricolari di Valbosco", {"military"}),
    ("Décès de Jean-Baptiste Moulin", {"death", "burial"}),
    ("Morte di Giovanni Battista Verdi", {"death", "burial"}),
    ("Baptisé à Valbois", {"birth", "baptism"}),
    ("Résidence de Jean Moulin", {"census", "residence"}),
    ("Property of Rose Moulin", {"property", "succession"}),
    ("Where did Rose Moulin live in 1850", set()),
    ("Marie Moulin, origines", set()),
])
def test_item_kinds_come_from_title_and_id(text, kinds):
    assert research.item_kinds({"id": "x", "title": text}) == kinds
    assert research.item_kinds({"id": text.lower().replace(" ", "-"), "title": "?"}) == kinds


def _kind_event(eid, kind, person, role="principal", record="rec_new"):
    return dict(_event(eid, person, record=record), kind=kind, participants=[{"person_id": person, "role": role}])


def test_stale_counts_only_events_the_item_asks_about(workspace):
    _git(workspace, "init", "-q")
    write_json_atomic(os.path.join(workspace.research_dir(), "items.json"), {
        "deces-jean": {"id": "deces-jean", "title": "Décès de Jean Moulin", "person_ids": ["p_jean", "p_rose"]},
        "M": {"id": "M", "title": "Mariage de Rose Moulin", "person_ids": ["p_rose"]},
        "G": {"id": "G", "title": "Origines des Moulin", "person_ids": ["p_jean"]},
        "N": {"id": "N", "title": "Naissance de Jean Moulin", "person_ids": ["p_jean"]},
    })
    _records(workspace, "old", "rec_old")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-qm", "items", when="2026-01-01T10:00:00+00:00")
    write_json_atomic(os.path.join(workspace.data_dir, "events", "unlinked", "a.json"), {
        "ev_res": _kind_event("ev_res", "residence", "p_jean", record="rec_census"),
        "ev_wit": _kind_event("ev_wit", "death", "p_jean", role="witness", record="rec_neighbour"),
        "ev_death": _kind_event("ev_death", "death", "p_jean", record="rec_death"),
        "ev_marr": _kind_event("ev_marr", "marriage", "p_rose", role="bride", record="rec_old"),
    })
    _records(workspace, "new", "rec_census", "rec_neighbour", "rec_death")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-qm", "acts", when="2026-01-03T10:00:00+00:00")

    result = run(workspace, "stale")
    # The item that asks about a death ranks first; one only rebuilt from an old act follows; no-kind items last.
    assert [item["id"] for item in result["items"]] == ["deces-jean", "M", "G"]
    found = {item["id"]: item for item in result["items"]}
    assert found["deces-jean"]["match"] == "kind" and found["deces-jean"]["asks"] == ["burial", "death"]
    assert [(e["event_id"], e["role"], e["record_new"]) for e in found["deces-jean"]["doc_events"]] == [
        ("ev_death", "principal", True)]
    assert "death of p_jean (principal), record rec_death" in found["deces-jean"]["doc_events"][0]["why"]
    assert found["deces-jean"]["strength"] == "strong"
    assert found["M"]["strength"] == "event"
    assert [e["event_id"] for e in found["M"]["doc_events"]] == ["ev_marr"]
    assert found["G"]["match"] == "broad"
    assert [e["event_id"] for e in found["G"]["doc_events"]] == ["ev_death", "ev_res"]

    broad = {item["id"]: item for item in run(workspace, "stale", "--all")["items"]}
    assert sorted(broad) == ["G", "M", "N", "deces-jean"]
    assert [e["event_id"] for e in broad["deces-jean"]["doc_events"]] == ["ev_death", "ev_marr", "ev_res", "ev_wit"]
