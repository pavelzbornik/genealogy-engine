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
from engine.core.db import default_db_path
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
