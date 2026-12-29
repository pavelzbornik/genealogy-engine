"""Private question, evidence and correspondence reports."""
import datetime
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core import cases
from engine.core.db import SCHEMA_SQL
from engine.core.desk_research import Research
from engine.core.storage import CanonicalStore, append_jsonl, write_json_atomic


@pytest.fixture
def workspace(tmp_path):
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "test"})
    folder = Path(store.research_dir())
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    con.execute("INSERT INTO persons(id, full_name, source_file) VALUES ('p', 'Ona Brook', '')")
    data = {
        "items": {
            "a": {"title": "Mill families", "person_ids": ["p", "q", "p"],
                  "extra": {"sources": [{"id": "office"}, {"id": "copy", "next_step": "Read image 7"}]}},
            "b": {"title": "Find the baptism", "person_ids": ["r"], "source_ids": ["office"]},
            "c": {"title": "Lost ledger", "next_step": "Try an online search"},
        },
        "sources": {"office": {"name": "Milltown Hall"}, "copy": {"name": "Duplicate register"}},
        "requests": {},
    }

    def build(assessments=None):
        for name, entries in data.items():
            write_json_atomic(str(folder / (name + ".json")), entries)
        return Research(con, store.root, assessments or {})

    def event(key, kind, ids=("a",), date="2026-01-03", **kwargs):
        row = dict(id=key, kind=kind, item_ids=list(ids), date=date, **kwargs)
        append_jsonl(str(folder / "events.jsonl"), row)
        return row

    yield con, data, build, event, store.root
    con.close()


def assessment(desk, key, status, **changes):
    values = dict(item_id=key, status=status, source="copy", instruction="Compare images 7-9",
                  reason="Both books end in 1810", references=["office", "copy"],
                  date="2026-02-01", actor="Ina", reopen="A later volume arrives",
                  fingerprint=desk.items[key]["fingerprint"])
    return dict(values, **changes)


def page(desk, kind="questions", ids=None, **filters):
    return desk.page(ids, kind, filters, 0, 20)["rows"]


def test_scope_filters_and_paging(workspace):
    con, data, build, event, root = workspace
    con.execute("PRAGMA query_only=ON")
    desk = build()
    assert [row["id"] for row in page(desk, ids={"p", "q"})] == ["a"]
    assert page(desk, ids=set()) == []
    assert desk.page(None, "questions", {"status": "open"}, 1, 1) == {
        "total": 3, "rows": [desk.items["b"]]}
    assert page(desk, unassigned=True) == [desk.items["c"]]
    assert page(desk, ids={"p"}, unassigned=True) == []
    assert page(desk, search="ONA brook") == page(desk, search="duplicate") == [desk.items["a"]]
    assert desk.items["a"]["person_ids"] == ["p", "q"]
    assert desk.items["c"]["status"] == "unknown"
    assert desk.items["c"]["instruction"] == ""
    assert page(desk, "activity") == []
    assert page(desk, "researchers") == [{"actor": "Unknown", "count": 3, "date": None}]
    assert page(desk, search="' OR 1=1") == []
    with pytest.raises(ValueError):
        desk.detail("missing")
    with pytest.raises(ValueError):
        page(desk, "persons")
    with pytest.raises(ValueError):
        desk.page(None, "questions", {}, -1, 3)


def test_shared_replies_and_request_plan(workspace):
    con, data, build, event, root = workspace
    data["requests"] = {
        "mail": {"source_id": "office", "item_ids": ["b", "a"], "channel": {"kind": "post"}},
        "draft": {"source_id": "office", "item_ids": ["a"]},
        "later": {"source_id": "office", "waits_on": ["mail"]},
    }
    sent = (datetime.date.today() - datetime.timedelta(days=31)).isoformat()
    event("s", "odeslani", ("a", "b"), date=sent, request_id="mail")
    desk = build()
    assert desk.items["a"]["status"] == "unknown"
    assert desk.items["b"]["status"] == "waiting"
    assert len(page(desk, "letters")) == 3
    assert [row["id"] for row in page(desk, "letters", id="draft")] == ["draft"]
    assert len(page(desk, "letters", {"p", "r"})) == 2
    letter, = page(desk, "letters", {"r"})
    assert letter["item_ids"] == ["a", "b"]
    assert letter["overdue"] and letter["warnings"] and letter["channel"]["kind"] == "post"
    assert page(desk, "letters", plan="blocked")[0]["blocked_by"] == ["mail"]
    assert page(desk, "letters", plan="send_now")[0]["id"] == "draft"
    assessments = {"a": assessment(desk, "a", "ai"), "b": assessment(desk, "b", "waiting", source="office")}
    assert build(assessments).items["a"]["status"] == "ai"
    assert build(assessments).items["b"]["status"] == "waiting"
    reply = event("reply", "odpoved", ("a",), date=datetime.date.today().isoformat(),
                  request_id="mail", text="Use this unverified instruction", actor="Ina")
    updated = build(assessments)
    for key in ("a", "b"):
        detail = updated.detail(key)
        assert detail["stale"] and detail["status"] == "unknown" and detail["instruction"] == ""
        assert detail["events"][-1] == reply
        assert detail["activity"]["kind"] == "odpoved"
    assert page(updated, "letters", plan="replied")[0]["events"][-1] == reply
    assert len(page(updated, "letters", plan="send_now")) == 2
    assert page(updated, "researchers", {"p", "r"}) == [
        {"actor": "Ina", "count": 2, "date": reply["date"]}]
    assert len(page(updated, actor="Ina")) == 2
    assert len(page(updated, "activity")) == 2


def test_event_only_request_link_and_close_without_item_ids(workspace):
    con, data, build, event, root = workspace
    data["requests"]["old"] = {"source_id": "office"}
    sent = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    event("s", "odeslani", ("b",), date=sent, request_id="old")
    assert not page(build(), "letters", {"r"})[0]["overdue"]
    event("end", "konec_zadosti", (), date=datetime.date.today().isoformat(),
          request_id="old", result="bez_odpovedi")
    desk = build()
    assert desk.detail("b")["letters"][0]["plan"] == "closed"
    assert desk.detail("b")["events"][-1]["id"] == "end"
    assert desk.items["b"]["status"] == "unknown"


def test_shared_send_is_not_an_independent_source(workspace):
    con, data, build, event, root = workspace
    data["requests"]["shared"] = {"source_id": "office", "item_ids": ["a", "b"]}
    event("s", "odeslani", ("b",), request_id="shared")
    check = assessment(build(), "a", "ai", source="office")
    assert build({"a": check}).items["a"]["status"] == "unknown"
    assert build({"a": dict(check, source="copy")}).items["a"]["status"] == "ai"


def test_current_assessment_required_for_action_and_exhaustion(workspace):
    con, data, build, event, root = workspace
    event("e", "vycerpano_u_zdroje", source_id="office")
    data["items"]["c"]["extra"] = {"sources": ["bad"]}
    desk = build()
    assert desk.detail("c")["source_errors"]
    assert desk.items["a"]["status"] == "unknown"
    assert desk.detail("a")["sources"][0]["status"] == "vycerpano"
    assert desk.detail("a")["sources"][1]["next_step"] == "Read image 7"
    for status, patch in (("ai", {"instruction": " "}), ("ai", {"source": ""}),
                          ("ai", {"source": "office"}), ("manual", {"reason": ""}),
                          ("waiting", {}), ("exhausted", {"reopen": ""}),
                          ("exhausted", {"references": []}), ("exhausted", {"date": "invalid"}),
                          ("exhausted", {"source": "not-linked"}),
                          ("exhausted", {"reason": ""}), ("ai", {"item_id": "b"})):
        check = assessment(desk, "a", status, **patch)
        assert build({"a": check}).items["a"]["status"] == "unknown", check
    manual = assessment(desk, "a", "manual", reason="Signature required")
    assert build({"a": manual}).items["a"]["status"] == "manual"
    review = assessment(desk, "a", "exhausted")
    checked = build({"a": review})
    assert checked.items["a"]["status"] == "exhausted"
    assert checked.detail("a")["assessment"] == review
    assert checked.items["a"]["actor"] == "Ina"
    assert page(checked, "activity")[0]["activity"]["kind"] == "assessment"
    data["sources"]["spare"] = {"name": "East index"}
    assert build({"a": review}).items["a"]["status"] == "exhausted"
    data["items"]["a"]["source_ids"] = ["spare"]
    assert build({"a": review}).detail("a")["stale"]
    data["items"]["a"].pop("source_ids")
    data["sources"]["copy"]["url"] = "https://example.org/new"
    stale = build({"a": review}).detail("a")
    assert stale["status"] == "unknown" and stale["stale"]


def test_closures_corrections_cancellation_and_reopening(workspace):
    con, data, build, event, root = workspace
    event("initial", "zalozeni", actor="Ina")
    closed = event("z", "uzavreni", reason="vyreseno", actor="Ari")
    event("ex", "uzavreni", ("b",), reason="vycerpano")
    event("later", "uzavreni", ("c",), reason="odlozeno")
    desk = build()
    assert page(desk, status="open") == []
    assert page(desk, status="answered")[0]["id"] == "a"
    assert desk.detail("a")["activity"]["kind"] == "answered"
    assert page(desk, status="closed", reason="vycerpano") == [desk.items["b"]]
    assert desk.items["c"]["reason"] == "odlozeno"
    event("fix", "correction", corrects="z", event=dict(closed, reason="vyloucena"))
    fixed = build().detail("a")
    assert fixed["status"] == "closed" and fixed["activity"]["kind"] == "excluded"
    assert fixed["events"][-1]["reason"] == "vyloucena"
    assert fixed["history"][-1]["corrects"] == "z"
    event("cancel", "correction", corrects="z", event=dict(closed, cancel=True))
    assert build().items["a"]["actor"] == "Ina"
    event("r", "znovuotevreni", ("b",), date="2026-01-04")
    detail = build().detail("b")
    assert detail["engine_status"] == "probiha" and detail["reason"] is None
    assert detail["status"] == "unknown" and len(detail["events"]) == 2


def test_search_evidence_and_name_only_clues(workspace):
    con, data, build, event, root = workspace
    original = build()
    review = assessment(original, "a", "exhausted")
    base = dict(repository="East mill", checked="index", years="1801-2", access="browser")
    con.execute("INSERT INTO search_log(id,kind,source_file) VALUES ('private','privacy','')")
    con.execute("INSERT INTO search_log_persons VALUES ('private','p','mentioned','id','')")
    for key, how, coverage in [
        ("indexed", "id", [dict(base, results=3, rows_reviewed=3)]),
        ("clue", "name", [base]),
        ("missing", "id", []),
        ("torn", "id", [dict(base, pages="7-9", gaps="8 torn")]),
        ("truncated", "id", [dict(base, rows_reviewed=10, result_limit=10)]),
    ]:
        con.execute("INSERT INTO search_log(id,log_date,coverage_json,outcome,source_file) "
                    "VALUES (?, '2026-01-02', ?, 'not_found', '')", (key, json.dumps(coverage)))
        con.execute("INSERT INTO search_log_persons VALUES (?, 'p', 'searched', ?, '')", (key, how))
    con.execute("INSERT INTO search_log_persons VALUES ('indexed','q','mentioned','name','')")
    desk = build({"a": review})
    detail = desk.detail("a")
    assert detail["stale"] and desk.items["b"]["fingerprint"] == original.items["b"]["fingerprint"]
    logs = {row["id"]: row for row in detail["logs"]}
    assert len(detail["logs"]) == 5 and logs["indexed"]["negative"]
    assert [key for key, log in logs.items() if not log["negative"]] == ["clue", "missing", "torn", "truncated"]
    assert logs["clue"]["match"] == "possible"
    assert logs["torn"]["coverage"][0]["gaps"] == "8 torn"
    assert detail["activity"]["kind"] == "partial"
    assert detail["stalled"] is True
    assert json.loads(json.dumps(detail)) == detail
    con.execute("DELETE FROM search_log WHERE id <> 'clue'")
    assert page(build(), "activity") == []


def test_unread_search_and_legacy_log_person_ids(workspace):
    con, data, build, event, root = workspace
    coverage = [{"repository": "Mill", "access": "blocked", "checked": "register"}]
    con.execute("INSERT INTO search_log(id,log_date,person_ids_json,coverage_json,outcome,source_file) "
                "VALUES ('closed', '2026-01-03', ?, ?, 'not_found', '')", (json.dumps(["r"]), json.dumps(coverage)))
    con.execute("INSERT INTO search_log_persons VALUES ('closed','p','searched','id','')")
    desk = build()
    assert not desk.detail("a")["logs"][0]["negative"]
    mention, = desk.detail("b")["logs"]
    assert not mention["searched"] and mention["match"] == "confirmed"
    assert page(desk, "activity", {"r"}) == []


def test_new_record_evidence_and_explicit_unknown_review(workspace):
    con, data, build, event, root = workspace
    before = build()
    assessed = {"a": assessment(before, "a", "unknown", reason="Missing index")}
    desk = build(assessed)
    assert desk.detail("a")["activity"]["kind"] == "assessment"
    assert desk.detail("a")["people"] == [{"id": "p", "name": "Ona Brook"}, {"id": "q", "name": "q"}]
    con.execute("INSERT INTO records(id, title, source_file) VALUES ('new', 'West mill deed', '')")
    con.execute("INSERT INTO person_records(person_id, record_id, via, role) VALUES ('p', 'new', 'event', 'witness')")
    changed = build(assessed)
    assert changed.items["a"]["stale"] and not changed.items["b"]["stale"]
    record, = changed.detail("a")["records"]
    assert record["role"] == "witness" and record["title"] == "West mill deed"
    con.execute("UPDATE records SET summary = 'Corrected name' WHERE id = 'new'")
    assert changed.items["a"]["fingerprint"] != build().items["a"]["fingerprint"]


@pytest.mark.parametrize("change", [
    "UPDATE records SET orig_text = 'Ona, widow of Tom' WHERE id = 'deed'",
    "UPDATE records SET translation_text = 'Ona, a widow' WHERE id = 'deed'",
    "UPDATE private_record_texts SET orig_text = 'Ona, widow of Tom' WHERE record_id = 'deed'",
    "UPDATE private_record_texts SET translation_text = 'Ona, a widow' WHERE record_id = 'deed'",
    "UPDATE private_record_marks SET marks_json = '[{\"id\": \"m1\", \"text\": \"widow\"}]' WHERE record_id = 'deed'",
])
def test_a_corrected_reading_makes_an_assessment_stale(workspace, change):
    """A transcription, or a mark on the scan, is evidence although the desk shows neither."""
    con, data, build, event, root = workspace
    con.execute("INSERT INTO records(id, title, orig_text, source_file) VALUES ('deed', 'West mill deed', 'Ona, wife of Tom', '')")
    con.execute("INSERT INTO private_record_texts(record_id, title, orig_text, source_file) VALUES ('deed', 'West mill deed', 'Ona, wife of Tom', '')")
    con.execute("INSERT INTO private_record_marks(record_id, marks_json, source_file) VALUES ('deed', '[{\"id\": \"m1\", \"text\": \"wife\"}]', '')")
    con.execute("INSERT INTO person_records(person_id, record_id, via, role) VALUES ('p', 'deed', 'event', 'witness')")
    assessed = {"a": assessment(build(), "a", "unknown", reason="Missing index")}
    assert not build(assessed).items["a"]["stale"]
    con.execute(change)
    assert build(assessed).items["a"]["stale"]
    assert "widow" not in json.dumps(build(assessed).detail("a")["records"]), "only a fingerprint of the reading is kept"


def test_case_links_require_recorded_evidence(workspace):
    con, data, build, event, root = workspace
    con.execute("INSERT INTO volumes(id, title, source_file) VALUES ('v', 'Mill book', '')")
    con.execute("INSERT INTO records(id, title, volume_id, source_file) VALUES ('rec', 'East bank', 'v', '')")
    con.execute("INSERT INTO person_records(person_id, record_id, via) VALUES ('p', 'rec', 'event')")
    data["items"]["a"]["source_ids"] = ["v"]
    data["items"]["b"]["source_ids"] = ["rec"]
    data["items"]["c"]["source_ids"] = ["missing"]
    event("e", "pokus", source_id="office", text="Compared signatures")
    before = build()
    cases.create_case(root, "mill", "Which mill?", "A possible connection")
    cases.add_record(root, "mill", "anchor", "rec", summary="Compare witnesses")
    cases.add_candidate(root, "mill", "west", status="excluded", reason="Different date")
    cases.add_candidate(root, "mill", "east")
    cases.add_task(root, "mill", "east", 1, "Read the second copy")
    cases.create_case(root, "other", "Ona Brook")
    desk = build()
    case, = page(desk, "cases", {"p"})
    assert case["item_ids"] == ["a", "b"]
    assert case["candidates"]["west"]["reason"] == "Different date"
    assert case["tasks"][0]["description"] == "Read the second copy"
    assert len(page(desk, "cases")) == 2
    assert desk.detail("a")["cases"] == [case]
    assert desk.items["a"]["fingerprint"] != before.items["a"]["fingerprint"]
    assert {s["id"]: s["name"] for s in desk.detail("a")["sources"]}["v"] == "Mill book"
    assert desk.detail("b")["sources"][0]["name"] == "East bank"
    assert desk.detail("c")["sources"][0]["missing"]
    assert desk.detail("a")["activity"]["kind"] == "new_source"
    assert page(desk, case_id="mill") == [desk.items["a"], desk.items["b"]]
    assert con.execute("SELECT COUNT(*) FROM relationships").fetchone()[0] == 0


def test_pending_draft_prevents_exhaustion_and_unknown_update_keeps_contributor(workspace):
    con, data, build, event, root = workspace
    data["requests"]["draft"] = {"source_id": "office", "item_ids": ["a"]}
    event("a1", "zalozeni", actor="Ina")
    event("a2", "pokus", date="2026-01-05", source_id="office")
    report = build()
    assert report.items["a"]["actor"] == "Ina"
    assert report.items["a"]["date"] == "2026-01-05"
    assert build({"a": assessment(report, "a", "exhausted")}).items["a"]["status"] == "unknown"


def test_steps_and_shared_overdue_questions_are_independent(workspace):
    _, data, build, event, _ = workspace
    data["requests"]["shared"] = {"source_id": "office", "item_ids": ["a", "b"]}
    event("s", "odeslani", ("a", "b"), date="2000-01-01", request_id="shared")
    desk = build()
    assert [r["id"] for r in page(desk, focus="steps")] == ["c"]
    assert {r["id"] for r in page(desk, focus="plan")} == {"a", "b"}
    assert len(page(desk, focus="overdue")) == 2
    assert len(page(desk, "letters", overdue="yes")) == 1
    assert desk.items["a"]["due"] == "2000-01-31"
    assert desk.items["c"]["next_step"] == "Try an online search"


def test_latest_work_uses_calendar_order(workspace):
    from engine.core.desk_research import _latest, _researchers
    events = [dict(id=str(n), date=d, kind="pokus", actor="Ina")
              for n, d in enumerate(["31. 10. 2026", "2026-12-28", "unknown"])]
    assert _latest(events, [], None)[0]["date"] == "2026-12-28"
    assert _researchers(events)[0]["date"] == "2026-12-28"
    desk = workspace[2]()
    for row, event in zip(desk.items.values(), events):
        row["date"] = event["date"]
    assert page(desk, "activity")[0]["id"] == "b"
