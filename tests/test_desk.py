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


def test_refresh_failure_retains_queue_and_snapshot(family, monkeypatch):
    app = Desk(family, default_db_path(family))
    before = app({"op": "home"})

    def fail():
        raise ValueError("unavailable")

    monkeypatch.setattr(app, "_refresh", fail)
    assert app({"op": "refresh"}) == {"error": "refreshFailed"}
    after = app({"op": "home"})
    assert after["as_of"] == before["as_of"] and after["stale"]
    assert after["summary"] == before["summary"] and after["revision"] == before["revision"]
