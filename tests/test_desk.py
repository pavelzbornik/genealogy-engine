"""Integration boundaries of the private researcher workspace."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core.desk import Desk, change, check_access
from engine.core.desk_queue import DeskQueue
from engine.core.db import default_db_path
from engine.core.storage import CanonicalStore, write_json_atomic


@pytest.fixture
def family(tmp_path):
    root = str(tmp_path)
    store = CanonicalStore(root)
    store.save_project({"id": "vale", "locale": "fr", "layout": "english", "root_person_id": "p1"})
    store.upsert_sharded_dict(store.person_shard_path("p1"), {"p1": {"id": "p1", "full_name": "Ada Vale"}})
    write_json_atomic(Path(store.research_dir()) / "sources.json", {"local": {"id": "local", "name": "Copies", "kind": "local"}})
    write_json_atomic(Path(store.research_dir()) / "items.json", {
        "q": {"id": "q", "person_ids": ["p1"], "title": "Baptism?", "source_ids": ["local"]},
        "u": {"id": "u", "title": "Lease?"}
    })
    return root


def assess(root, source="local"):
    return change(root, default_db_path(root), "assess", dict(
        item_id="q", actor="Archivist", source=source, status="ai",
        instruction="Check the second register.", references=["B4"]))


def test_web_paging_scope_conflict_and_no_cli_actions(family):
    assess(family)
    app = Desk(family, default_db_path(family))
    overview = app({"op": "home"})
    assert overview["questions"]["ai"] == 1
    assert overview["questions"]["unknown"] == 1
    assert overview["locale"] == "fr"
    for payload in [{"op": "claim"}, {"op": "result"}, {"op": "assess"}, {"op": "sql"},
                    {"op": "fs", "offset": -1}, {"op": "fs", "offset": True},
                    {"op": "home", "scope": {"custom": "x"}}]:
        with pytest.raises(ValueError):
            app(payload)
    req = {"op": "add", "item_id": "q", "revision": overview["revision"],
           "instruction": "Read image 6", "source": "forged", "fingerprint": "forged"}
    assert app(req)["tasks"][0]["source"] == "local"
    assert app(req)["error"] == "conflict"
    assert app({"op": "refresh"})["tasks"][0]["item_id"] == "q"
    app.close()


def test_handoff_does_not_claim_and_result_keeps_references(family):
    db = default_db_path(family)
    assess(family)
    app = Desk(family, db)
    app({"op": "add", "item_id": "q", "revision": 1, "instruction": "Check the page"})
    app.close()
    out = subprocess.check_output([sys.executable, "-I", str(ROOT / "cli.py"), "--root", family,
                                   "report", "handoff", "--json"])
    assert "Check the page" in json.loads(out)["desk"]["tasks"][0]["instruction"]
    assert DeskQueue(family).state()["revision"] == 2
    task = change(family, db, "claim", {"session": "agent-1"})["claimed"]
    result = change(family, db, "result", {"item_id": "q", "claim_id": task["claim_id"],
                                          "result": "Partial", "references": ["Log 8"]})
    assert not result["tasks"] and result["history"][-1]["references"] == ["Log 8"]


def test_claim_rechecks_access_and_changed_evidence(family):
    db = default_db_path(family)
    assess(family)
    app = Desk(family, db)
    app({"op": "add", "item_id": "q", "revision": 1, "instruction": "Check the page"})
    app.close()
    path = Path(CanonicalStore(family).research_dir()) / "items.json"
    items = json.loads(path.read_text())
    items["q"]["title"] = "A different question"
    write_json_atomic(path, items)
    result = change(family, db, "claim", {"session": "agent-2", "checks": {"q": {"eligible": True}}})
    assert result["claimed"] is None and result["tasks"][0]["status"] == "blocked"


def test_access_never_confers_new_consent(monkeypatch):
    from engine.adapters.common import access
    assert check_access("local") == ""
    assert check_access("not-a-registered-source")
    for policy, stopped, queue in [("manual_only", None, []), ("browser_needs_yes", None, []),
                                   ("scripts_allowed", {"until": 10}, []), ("scripts_allowed", None, [{}])]:
        monkeypatch.setattr(access, "status", lambda _: [dict(policy=policy, stopped=stopped, queue=queue)])
        assert check_access("archive")


def test_real_projection_rebuild_preserves_assessment(family):
    from engine.core.db import sync_db
    assess(family)
    before = DeskQueue(family).state()
    sync_db(family, force=True)
    assert DeskQueue(family).state() == before


def test_desk_refuses_missing_workspace(tmp_path):
    missing = tmp_path / "typo"
    result = subprocess.run([sys.executable, "-I", str(ROOT / "cli.py"), "--root", str(missing),
                             "desk", "state"], capture_output=True)
    assert result.returncode == 2 and b"project.json" in result.stderr
    assert not missing.exists()


def test_replacing_instructions_invalidates_old_queue_entry(family):
    db = default_db_path(family)
    assess(family)
    app = Desk(family, db)
    app({"op": "add", "item_id": "q", "revision": 1, "instruction": "Check the page"})
    change(family, db, "assess", dict(item_id="q", actor="Archivist", source="local",
                                      status="ai", instruction="Check a different volume."))
    assert app({"op": "home"})["stale"]
    assert change(family, db, "claim", {"session": "agent-2"})["claimed"] is None


def test_restricted_script_paths_stay_unassessed(monkeypatch):
    from engine.adapters.common import access, sources
    monkeypatch.setattr(access, "status", lambda _: [dict(policy="scripts_allowed", stopped=None, queue=[])])
    archive = next(src for src in sources.SOURCES.values()
                   if src.ban_message and sources.access_policy(src)[0] == "scripts_allowed"
                   and not src.script_paths.match("/"))
    assert check_access("https://" + archive.hosts[0] + "/")


@pytest.mark.parametrize("error", [ValueError, KeyError, TypeError])
def test_refresh_failure_retains_queue_and_snapshot(family, monkeypatch, error):
    app = Desk(family, default_db_path(family))
    before = app({"op": "home"})

    def fail():
        raise error("unavailable")

    monkeypatch.setattr(app, "_refresh", fail)
    assert app({"op": "refresh"}) == {"error": "refreshFailed"}
    after = app({"op": "home"})
    assert after["as_of"] == before["as_of"] and after["stale"]
    assert after["summary"] == before["summary"] and after["revision"] == before["revision"]


def test_inspections_follow_selected_people(family):
    app = Desk(family, default_db_path(family))
    scope = {"connection": "direct"}
    assert app({"op": "people", "scope": scope})["page"]["total"] == 1
    assert app({"op": "quality", "scope": scope})["selection"] == {"connection": "Direct ancestors"}
    assert app({"op": "fs", "scope": scope})["page"]["total"] == app({"op": "home"})["fs"]["eligible"]
    assert app({"op": "questions", "filters": {"unassigned": "yes"}})["page"]["rows"][0]["id"] == "u"
    assert app({"op": "question", "value": "q"})["task"] is None
    for payload in [{"op": "home", "sort": "bad"}, {"op": "quality", "kind": "bad"},
                    {"op": "add", "item_id": [], "revision": 0},
                    {"op": "add", "item_id": "u", "instruction": "No assessment", "revision": 0}]:
        with pytest.raises(ValueError):
            app(payload)


def test_cli_transport_and_serve_lifecycle(family, tmp_path, monkeypatch, capsys):
    import secrets
    from http.server import ThreadingHTTPServer
    from engine.core.desk import command

    db = default_db_path(family)
    with pytest.raises(ValueError, match="project.json"):
        command(str(tmp_path / "missing"), db, "state", {}, 0)
    monkeypatch.setenv("GENEALOGY_ENGINE_DB", db)
    with pytest.raises(ValueError, match="Unset"):
        command(family, db, "state", {}, 0)
    monkeypatch.delenv("GENEALOGY_ENGINE_DB")
    with pytest.raises(ValueError, match="object"):
        change(family, db, "state", [])
    with pytest.raises(ValueError, match="linked"):
        assess(family, source="other")
    command(family, db, "state", {}, 0)
    assert json.loads(capsys.readouterr().out)["revision"] == 0
    assess(family)
    command(family, db, "withdraw", {"actor": "Test", "item_id": "q", "reason": "Recheck"}, 0)
    assert "history" not in json.loads(capsys.readouterr().out)
    monkeypatch.delenv("GENEALOGY_DESK_KEY", raising=False)
    with pytest.raises(ValueError, match="1Password"):
        command(family, db, "serve", {}, 0)
    monkeypatch.setenv("GENEALOGY_DESK_KEY", secrets.token_hex(24))
    with pytest.raises(ValueError, match="port"):
        command(family, db, "serve", {}, -1)

    def stop(httpd):
        raise KeyboardInterrupt

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", stop)
    monkeypatch.setenv("GENEALOGY_DESK_KEY", secrets.token_hex(24))
    command(family, db, "serve", {}, 0)
    assert capsys.readouterr().out.startswith("http://127.0.0.1:")


def test_portal_ownership_and_missing_sources(family, monkeypatch):
    from engine.core import desk
    from engine.adapters.common import access, sources
    db = default_db_path(family)
    folder = Path(CanonicalStore(family).research_dir())
    source = next(s for s in sources.SOURCES.values() if sources.access_policy(s)[0] == "scripts_allowed"
                  and not s.ban_message)
    url = "https://" + source.hosts[0] + "/index"
    write_json_atomic(folder / "sources.json", {"index": {"id": "index", "name": "Index", "url": url}})
    write_json_atomic(folder / "items.json", {"q": {"id": "q", "source_ids": ["index"], "title": "Baptism?"}})
    monkeypatch.setattr(access, "status", lambda _: [dict(policy="manual_only", stopped=None, queue=[])])
    preview = Desk(family, db)({"op": "question", "value": "q"})["detail"]
    assert preview["assessment"] is None
    assert preview["sources"][0]["access_reason"] == "Archive requires a separate access decision"
    assess(family, source="index")
    monkeypatch.setattr(access, "status", lambda _: [dict(policy="scripts_allowed", stopped=None, queue=[])])
    app = Desk(family, db)
    task = app({"op": "add", "revision": 1, "item_id": "q", "instruction": "Read image 6"})["tasks"][0]
    checks = desk._checks(app.research, [task, dict(task, status="claimed"),
                                         dict(task, status="claimed", item_id="gone")])
    assert not checks["q"]["eligible"] and "gone" not in checks
    assert desk._portal(task, {"sources": [{"id": "index"}]}) == "index"
    assert not desk._portal(task, {"sources": []})
    monkeypatch.setattr(access, "status", lambda _: [dict(policy="scripts_allowed", stopped=None, queue=[{}])])
    assert app({"op": "refresh"})["questions"]["unknown"] == 1
    assert change(family, db, "claim", {"session": "agent"})["claimed"] is None


def test_researcher_releases_interrupted_work(family):
    db = default_db_path(family)
    assess(family)
    app = Desk(family, db)
    app({"op": "add", "revision": 1, "item_id": "q", "instruction": "Read image 6"})
    claim = change(family, db, "claim", {"session": "agent"})["claimed"]
    out = app({"op": "release", "revision": 3, "item_id": "q", "claim_id": claim["claim_id"],
               "reason": "Checked the log"})
    assert out["tasks"][0]["status"] == "queued"


def test_private_instructions_do_not_reach_exports(family, tmp_path):
    assess(family)
    app = Desk(family, default_db_path(family))
    app({"op": "add", "revision": 1, "item_id": "q", "instruction": "veiledtask"})
    app.close()
    for kind, name in (("gedcom", "tree.ged"), ("book", "book.html")):
        target = tmp_path / name
        subprocess.run([sys.executable, "-I", str(ROOT / "cli.py"), "--root", family,
                        "export", kind, "-o", str(target)], check=True)
        assert target.stat().st_size and b"veiledtask" not in target.read_bytes()


def test_claim_cannot_supply_a_newer_revision_than_its_checks(family, monkeypatch):
    from engine.core.desk_queue import QueueConflict

    db = default_db_path(family)
    assess(family)
    app = Desk(family, db)
    app({"op": "add", "revision": 1, "item_id": "q", "instruction": "Read image 6"})
    read = DeskQueue.state

    def change_after_read(queue):
        snapshot = read(queue)
        queue.change("edit", {"revision": 2, "item_id": "q", "instruction": "Read image 7"})
        return snapshot

    monkeypatch.setattr(DeskQueue, "state", change_after_read)
    with pytest.raises(QueueConflict):
        change(family, db, "claim", {"session": "agent", "revision": 3})
    assert read(app.queue)["tasks"][0]["status"] == "queued"


def test_overview_skips_seen_history_and_detects_new_assessments(family, monkeypatch):
    assess(family)
    app = Desk(family, default_db_path(family))
    decoded = []
    loads = json.loads

    def track(data, *args, **kwargs):
        row = loads(data, *args, **kwargs)
        if isinstance(row, dict) and "action" in row:
            decoded.append(row["revision"])
        return row

    monkeypatch.setattr(json, "loads", track)
    assert not app({"op": "home"})["stale"]
    assert decoded == []
    assess(family)
    assert app({"op": "home"})["stale"]
    decoded.clear()
    assert app({"op": "home"})["stale"]
    assert decoded == []
    assert app({"op": "queue"})["history"]["total"] == 2
    assert not app({"op": "refresh"})["stale"]


def test_empty_scope_and_history_page(family):
    app = Desk(family, default_db_path(family))
    assert app({"op": "home", "scope": {"connection": "outside"}})["size"] == 0
    for i in range(14):
        app.queue.change("add", dict(revision=i, item_id=str(i), source="local",
                                     instruction="Check", fingerprint="fixture"))
    out = app({"op": "queue", "history_offset": 12})
    assert len(out["page"]["rows"]) == 12 and len(out["history"]["rows"]) == 2
    with pytest.raises(ValueError):
        app({"op": "queue", "history_offset": -1})


def test_handoff_does_not_depend_on_queue_initialization(family):
    from engine.core import reports
    from engine.core.db import connect_db, sync_db
    from contextlib import closing
    db = default_db_path(family)
    sync_db(family)
    with closing(connect_db(db)) as con:
        assert reports.handoff_report(con, family)["desk"]["tasks"] == []
        path = Path(db).with_name("desk.sqlite3")
        path.touch()
        assert "Queue unavailable" in reports.format_handoff(reports.handoff_report(con, family))
        assert not path.stat().st_size
        DeskQueue(family)
        assert reports.handoff_report(con, family)["desk"]["revision"] == 0


def test_home_focus_counts_and_scope(family):
    path = Path(CanonicalStore(family).research_dir()) / "items.json"
    items = json.loads(path.read_text())
    items["q"]["next_step"] = "Read a scan"
    write_json_atomic(path, items)
    app = Desk(family, default_db_path(family))
    home = app({"op": "home"})
    assert home["questions"]["steps"] == home["questions"]["plan"] == 1
    assert home["page"]["rows"][0]["next_step"] == "Read a scan"
    scoped = app({"op": "home", "scope": {"connection": "direct"}, "filters": {"focus": "plan"}})
    assert scoped["page"]["total"] == scoped["questions"]["plan"] == 0
    assert scoped["groups"]["rows"][0]["steps"] == 1


def test_person_search_profile_and_questions(family, monkeypatch):
    monkeypatch.delenv("GENEALOGY_DESK_FAMILY_ORIGIN", raising=False)
    app = Desk(family, default_db_path(family))
    assert app({"op": "people", "filters": {"search": "missing"}})["page"]["total"] == 0
    assert app({"op": "people", "filters": {"search": "AdA"}})["page"]["total"] == 1
    profile = app({"op": "person", "value": "p1"})
    assert profile["person"]["full_name"] == "Ada Vale"
    assert profile["person"]["family_url"] is None
    assert profile["page"]["rows"][0]["id"] == "q"
    assert profile["detail"]["id"] == "q"
    work = app({"op": "questions", "question": "gone"})
    assert work["detail"]["id"] == work["page"]["rows"][0]["id"]
    with pytest.raises(ValueError):
        app({"op": "person", "value": "missing"})
    assert app({"op": "home"})["names"]["p1"] == "Ada Vale"


def decision(app, **values):
    view = app({"op": "question", "value": "q"})
    args = dict(op="decide", item_id="q", revision=view["revision"], fingerprint=view["detail"]["fingerprint"],
                priority="high", status="ai", source="local", instruction="Compare baptism scans")
    return app(dict(args, **values))


def test_web_decision_priority_and_withdrawal(family):
    db = default_db_path(family)
    app = Desk(family, db)
    assert decision(app)["revision"] == 1
    view = Desk(family, db)({"op": "question", "value": "q"})
    assert not view["queued"] and view["detail"]["priority"] == "high"
    assert view["detail"]["status"] == "ai"
    task = app({"op": "add", "revision": 1, "item_id": "q", "instruction": "Compare baptism scans"})["tasks"][0]
    other = Desk(family, db)
    decision(app, status="priority", priority="low")
    assert app({"op": "question", "value": "q"})["detail"]["priority"] == "low"
    assert app({"op": "queue"})["tasks"][0] == task
    assert other({"op": "queue"})["tasks"][0] == task
    assert other({"op": "question", "value": "q"})["detail"]["priority"] == "low"
    decision(app, status="priority", priority="")
    assert other({"op": "questions"})["detail"]["priority"] == ""
    claim = change(family, db, "claim", {"session": "agent"})["claimed"]
    assert claim["item_id"] == "q"
    change(family, db, "release", dict(item_id="q", claim_id=claim["claim_id"], reason="Later", actor="Ina"))
    decision(app, status="manual", reason="Paper only")
    assert app({"op": "queue"})["tasks"][0]["status"] == "blocked"
    decision(app, status="withdraw", reason="Corrected", priority="")
    detail = app({"op": "question", "value": "q"})["detail"]
    assert detail["assessment"] is None and not detail["priority"]
    assert change(family, db, "claim", {"session": "agent"})["claimed"] is None


def test_decision_rejects_stale_or_incomplete_writes(family):
    app = Desk(family, default_db_path(family))
    for edit in (dict(revision=7), dict(fingerprint="old")):
        assert decision(app, **edit)["error"] == "conflict"
    for edit in (dict(status="waiting", reason="No request"), dict(source="unknown"),
                 dict(priority="urgent"), dict(status="exhausted", reason="No proof")):
        assert decision(app, **edit)["error"] == "invalidDecision"
    path = Path(CanonicalStore(family).research_dir()) / "items.json"
    items = json.loads(path.read_text())
    items["q"]["next_step"] = "Read a scan"
    write_json_atomic(path, items)
    assert decision(app)["error"] == "conflict"
    assert DeskQueue(family).state()["revision"] == 0


def test_priority_survives_without_a_linked_source(family):
    app = Desk(family, default_db_path(family))
    question = app({"op": "question", "value": "u"})["detail"]
    assert decision(app, item_id="u", fingerprint=question["fingerprint"], status="manual",
                    reason="Ask for permission", source="Town office")["revision"] == 1
    assert app({"op": "question", "value": "u"})["detail"]["status"] == "manual"


def test_person_overview_pages_history_and_letters(family):
    from engine.core.storage import append_jsonl
    directory = Path(CanonicalStore(family).research_dir())
    write_json_atomic(directory / "requests.json", {"letter": {"id": "letter", "source_id": "local", "item_ids": ["q"]}})
    for i in range(19):
        append_jsonl(directory / "events.jsonl", dict(id=str(i), kind="pokus", date="2025-02-01", item_ids=["q"]))
    app = Desk(family, default_db_path(family))
    detail = app({"op": "person", "value": "p1", "history_offset": 12, "filters": {"history": "events"}})["detail"]
    assert len(detail["events"]) == 7 and detail["totals"]["events"] == 19
    assert app({"op": "letters"})["page"]["rows"][0]["recipient"] == "Copies"


def test_order_reports_and_conflicts(family):
    from datetime import date, timedelta
    from engine.core.storage import append_jsonl

    directory = Path(CanonicalStore(family).research_dir())
    write_json_atomic(directory / "requests.json", {
        k: dict(id=k, source_id="local", item_ids=["q"] if k != "solo" else []) for k in ("a", "b", "solo")})
    for key, days in [("a", 30), ("b", 31)]:
        append_jsonl(directory / "events.jsonl", dict(id=key, kind="odeslani", item_ids=["q"],
                     request_id=key, date=str(date.today() - timedelta(days=days)), text="Scans please"))
    app = Desk(family, default_db_path(family))
    read = app({"op": "letters", "filters": {"search": "Ada"}})
    assert read["page"]["total"] == 2 and read["counts"]["overdue"] == 1
    assert read["selected"]["id"] == "a"
    moved = app(dict(op="letters", value="a", filters={"overdue": "yes"}))
    assert moved["moved"] and moved["selected"]["id"] == "b"
    assert app({"op": "letters", "filters": {"overdue": "yes"}})["selected"]["id"] == "b"
    req = dict(op="organize", action="save", order_revision=0, brief="Milltown",
               questions=["q", "u"], thread="a", due="2031-02-01")
    key = app(req)["id"]
    assert app(req) == {"error": "conflict"}
    app(dict(op="organize", action="link", order_revision=1, thread="b", id=key))
    app(dict(op="organize", action="labels", order_revision=2, thread="solo", people=["p1"]))
    order = app({"op": "orders", "filters": {"search": "Baptism"}})["selected"]
    assert order["due"] == "2031-02-01" and len(order["threads"]) == 2
    assert order["questions"] == ["q", "u"]
    assert app({"op": "question", "value": "q"})["related_orders"][0]["id"] == key
    assert len(app({"op": "person", "value": "p1"})["threads"]) == 3
    assert app({"op": "home"})["mail"]["overdue"] == 1
    assert app({"op": "letters", "filters": {"search": key}})["page"]["total"] == 2
    assert app({"op": "branchTasks", "value": "q"})["paths"][0]["distance"] == 0
    assert app({"op": "branchTasks"})["page"]["count"] == 2
    assert app({"op": "pick", "kind": "questions", "value": "Lease"})["rows"][0]["id"] == "u"
    write_json_atomic(directory / "items.json", {})
    with pytest.raises(ValueError):
        app(dict(req, order_revision=3))
    assert app({"op": "orders"})["order_revision"] == 3


def test_new_assessment_does_not_conflict_with_order_draft(family):
    app = Desk(family, default_db_path(family))
    assess(family)
    assert app(dict(op="organize", action="save", brief="Copies", questions=["q"], order_revision=0))["id"]
    assert app({"op": "home"})["stale"]


def test_labeled_mail_matches_scoped_overview(family):
    directory = Path(CanonicalStore(family).research_dir())
    write_json_atomic(directory / "requests.json", {"m": dict(id="m", source_id="local", item_ids=[])})
    desk = Desk(family, default_db_path(family))
    desk(dict(op="organize", action="labels", thread="m", people=["p1"], order_revision=0))
    scope = dict(connection="direct")
    assert desk(dict(op="letters", scope=scope, linked=True))["page"]["total"] == 1
    assert desk(dict(op="home", scope=scope))["letters"]["total"] == 1
    assert desk(dict(op="pick", kind="branches", value="unmatched"))["rows"][0]["id"] == "unmatched"


def test_inbox_uses_latest_events_and_pages_messages(family):
    from engine.core.storage import append_jsonl

    directory = Path(CanonicalStore(family).research_dir())
    write_json_atomic(directory / "requests.json", {
        k: dict(id=k, source_id="local", item_ids=["q"], **({"waits_on": ["mail"]} if k == "later" else {}))
        for k in ("mail", "later")})
    log = directory / "events.jsonl"
    for i in range(13):
        append_jsonl(log, dict(id=str(i), kind="koncept", request_id="mail", date=f"2020-01-{i+1:02}",
                               item_ids=["q"], text=f"Version {i}"))
    append_jsonl(log, dict(id="sent", kind="odeslani", request_id="mail", date="2020-01-20", item_ids=["q"]))
    app = Desk(family, default_db_path(family))
    reply = app(dict(op="letters", filters={"plan": "blocked"}))
    assert reply["selected"]["blocked_by"] == ["mail"]
    assert reply["selected"]["events"]["total"] == 0
    assert app(dict(op="letters", filters={"id": "mail"}, history_offset=12))["selected"]["events"]["total"] == 14
    assert "events" not in app(dict(op="question", value="q"))["detail"]["letters"][0]
    response = dict(id="reply", kind="odpoved", request_id="mail", date="2020-01-21", item_ids=["q"],
                    text="Bad reference")
    append_jsonl(log, response)
    append_jsonl(log, dict(id="fix", corrects="reply", event=dict(response, text="Correct reference")))
    app({"op": "refresh"})
    assert not app(dict(op="letters", filters={"overdue": "yes"}))["page"]["total"]
    assert not app(dict(op="letters", filters={"search": "bad reference"}))["page"]["total"]
    assert app(dict(op="letters", filters={"plan": "replied"}))["selected"]["preview"] == "Correct reference"
    append_jsonl(log, dict(id="cancel", corrects="reply", event=dict(response, cancel=True)))
    app({"op": "refresh"})
    assert app(dict(op="letters", filters={"overdue": "yes"}))["page"]["total"] == 1


def test_linked_threads_page_independently_of_order_and_person(family):
    directory = Path(CanonicalStore(family).research_dir())
    requests = {str(i): dict(id=str(i), source_id="local", item_ids=["q"]) for i in range(13)}
    write_json_atomic(directory / "requests.json", requests)
    app = Desk(family, default_db_path(family))
    order = app(dict(op="organize", action="save", brief="Copies", order_revision=0))["id"]
    for rev, thread in enumerate(requests, 1):
        app(dict(op="organize", action="link", thread=thread, id=order, order_revision=rev))
    for op, value in (("person", "p1"), ("orders", order)):
        pages = []
        for offset in (0, 12):
            page = app(dict(op=op, value=value, filters={"history": "threads"}, history_offset=offset))
            pages.append(page.get("selected", page))
        assert [len(p["threads"]) for p in pages] == [12, 1]
        assert {t["id"] for p in pages for t in p["threads"]} == set(requests)
        assert pages[0]["thread_count"] == 13


def test_private_family_tree(family):
    app = Desk(family, default_db_path(family))
    overview = app({"op": "tree"})
    assert overview["size"] == 1 and overview["unplaced"] == 1
    assert overview["page"]["rows"][0]["count"] == 1
    detail = app({"op": "tree", "kind": "graph", "value": "p1"})
    assert detail["questions"]["rows"][0]["id"] == "q"
    assert detail["person"]["full_name"] == "Ada Vale"
    assert not detail["person"]["family_url"]
    assert app({"op": "home"})["queued"] == 0


def test_graph_titles_include_citations_beyond_the_source_preview(family):
    store = CanonicalStore(family)
    store.upsert_sharded_dict(store.person_shard_path("p2"), {"p2": {"id": "p2", "full_name": "Leon Vale"}})
    store.upsert_sharded_dict(store.person_shard_path("p3"), {"p3": {"id": "p3", "full_name": "Rosa Vale"}})
    data = Path(family) / "data"
    records = {f"r{i}": dict(id=f"r{i}", title=f"Entry {i}") for i in range(7)}
    write_json_atomic(data / "records" / "book.json", records)
    write_json_atomic(data / "relationships" / "r.json", {
        "father": dict(from_person_id="p2", to_person_id="p1", role="father",
                       evidence=[dict(record_id=k, confidence="doc") for k in list(records)[:4]]),
        "mother": dict(from_person_id="p3", to_person_id="p1", role="mother",
                       evidence=[dict(record_id=k, confidence="doc") for k in list(records)[4:]])})
    app = Desk(family, default_db_path(family))
    graph = app(dict(op="tree", kind="graph", value="p1"))
    assert len(graph["person"]["sources"]) == 6
    assert graph["citation_titles"] == {k: r["title"] for k, r in records.items()}


def test_profile_uses_displayed_connection_while_tasks_use_cited_path(family):
    store = CanonicalStore(family)
    for pid in ("p2", "p3"):
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: dict(id=pid, full_name=pid)})
    data = Path(family) / "data"
    write_json_atomic(data / "records" / "book.json", {"r": dict(id="r", title="Entry")})
    cited = [dict(record_id="r", confidence="doc")]
    write_json_atomic(data / "relationships" / "r.json", {
        "father": dict(from_person_id="p2", to_person_id="p1", role="father"),
        "mother": dict(from_person_id="p3", to_person_id="p1", role="mother", evidence=cited),
        "grandfather": dict(from_person_id="p2", to_person_id="p3", role="father", evidence=cited)})
    write_json_atomic(Path(store.research_dir()) / "items.json", {
        "q": dict(id="q", person_ids=["p2"], title="Birth?", source_ids=["local"])})
    app = Desk(family, default_db_path(family))
    decision(app, status="priority", priority="low")
    person = app(dict(op="person", value="p2"))
    assert [(s["role"], s["cited"]) for s in person["connection"]] == [("father", False)]
    assert person["relation"]["relation"] == "father"
    assert person["relation"]["distance"] == 1
    tasks = app(dict(op="branchTasks", value="q"))
    assert tasks["detail"]["priority"] == "low"
    task = tasks["paths"][0]
    assert task["relation"] == "grandfather" and task["distance"] == 2
    assert [s["id"] for s in task["steps"]] == ["p1", "p3", "p2"]


def test_person_evidence_across_desk(family):
    app = Desk(family, default_db_path(family))
    person = app({"op": "person", "value": "p1"})
    assert person["states"]["p1"]["birth"] == "absent"
    assert person["timeline"] == []
    for query in ({"op": "tree", "kind": "graph", "value": "p1"}, {"op": "people"},
                  {"op": "quality"}, {"op": "branchTasks"}):
        assert app(query)["states"]["p1"] == person["states"]["p1"]
    assert app({"op": "branches"})["coverage"]["birth"]["absent"] == 1
