"""The researcher queue and assessment ledger in a fictional workspace."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.core.desk_orders import Orders
from engine.core.desk_queue import DeskQueue, QueueConflict


@pytest.fixture
def queue(tmp_path):
    return DeskQueue(tmp_path)


def change(queue, action, **data):
    return queue.change(action, dict(revision=queue.state()["revision"], **data))


def add(queue, item_id="Q1", instruction="Read pages 2 to 4, then stop."):
    return change(queue, "add", item_id=item_id, instruction=instruction, source="Index",
                  fingerprint="v1", title="Where was Robin born?", references=["log-1"])


def checks(*items):
    return {item: {"eligible": True, "fingerprint": "v1"} for item in items}


def test_linked_checkout_uses_private_main_work_folder(tmp_path):
    repo = tmp_path / "main"
    workspace = repo / "family"
    workspace.mkdir(parents=True)
    (workspace / "project.json").write_text("{}", encoding="utf-8")
    (repo / ".gitignore").write_text("pracovni/\n", encoding="utf-8")
    linked = tmp_path / "linked"

    def git(*args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                        "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "workspace")
    git("worktree", "add", "-q", "--detach", str(linked))
    other = DeskQueue(linked / "family")
    saved = add(other)
    ref = Orders(other.path).change(0, "save", {"brief": "Check the index"}, set(), set(), set())
    assert Orders(DeskQueue(workspace).path).read()["orders"][ref]["brief"] == "Check the index"
    private = workspace / "pracovni" / "desk.sqlite3"
    assert private.is_file() and not (linked / "family" / "pracovni").exists()
    if os.name == "posix":
        assert private.stat().st_mode & 0o077 == 0
    (private.parent / "projection.sqlite3").write_bytes(b"rebuilt")
    assert DeskQueue(workspace).state() == other.state() == saved
    change(other, "assess", item_id="Q1", status="manual", source="Index", reason="Paper only",
           actor="Pat", fingerprint="v1", priority="high")
    assert DeskQueue(workspace).priorities() == {"Q1": "high"}
    assert DeskQueue(workspace).assessments()["Q1"]["reason"] == "Paper only"
    change(DeskQueue(workspace), "withdraw", item_id="Q1", actor="Pat", reason="New index")
    assert other.assessments() == {} and other.priorities() == {"Q1": "high"}
    assert DeskQueue(tmp_path).state()["tasks"] == []


def test_priority_edit_duplicate_remove_and_undo(queue):
    assert queue.state() == {"revision": 0, "tasks": [], "history": [], "can_undo": False}
    original = add(queue)
    assert add(queue, instruction="Overwrite?") == original
    assert change(queue, "undo")["tasks"] == []
    add(queue)
    two = add(queue, "Q2")
    moved = change(queue, "move", item_id="Q2", position=0)
    assert [t["item_id"] for t in moved["tasks"]] == ["Q2", "Q1"]
    assert change(queue, "undo")["tasks"] == two["tasks"]
    text = "Read only 1900. <script>no()</script>"
    edited = change(queue, "edit", item_id="Q1", instruction=text)
    assert edited["tasks"][0]["instruction"] == text
    assert edited["tasks"][0]["instruction_revision"] == edited["revision"]
    assert change(queue, "undo")["tasks"] == two["tasks"]
    assert [t["item_id"] for t in change(queue, "remove", item_id="Q1")["tasks"]] == ["Q2"]
    assert change(queue, "undo")["tasks"] == two["tasks"]
    with pytest.raises(QueueConflict):
        change(queue, "undo")


def test_claim_skips_changed_unchecked_and_access_blocked_tasks(queue):
    for item in ("Q1", "Q2", "Q3", "Q4", "Q5"):
        add(queue, item)
    live = checks("Q1", "Q3", "Q4", "Q5")
    live["Q1"]["fingerprint"] = "v2"
    live["Q3"].update(eligible=False, reason="Portal busy")
    state = change(queue, "claim", session="one", checks=live)
    first, missing, busy, chosen, last = state["tasks"]
    assert first["status"] == missing["status"] == busy["status"] == "blocked"
    assert first["reason"] == "Snapshot changed" and missing["reason"] == "Eligibility not verified"
    assert busy["reason"] == "Portal busy"
    assert chosen == state["claimed"] and chosen["status"] == "claimed"
    assert chosen["session"] == "one" and chosen["claimed_at"] and chosen["instruction_revision"] == 4
    assert last["status"] == "queued" and not state["can_undo"]
    blocked = change(queue, "claim", session="two", checks={"Q5": {"eligible": True}})
    assert blocked["claimed"] is None and blocked["tasks"][-1]["status"] == "blocked"
    assert blocked["tasks"][3] == chosen
    assert change(queue, "claim", session="two", checks=checks("Q3"))["claimed"]["item_id"] == "Q3"
    assert state["history"][-1]["skipped"][2] == {"item_id": "Q3", "reason": "Portal busy"}


def test_stale_tab_cannot_edit_or_claim_new_instruction(queue):
    old = add(queue)
    edited = change(queue, "edit", item_id="Q1", instruction="Check only page 4.")
    with pytest.raises(QueueConflict, match="reload"):
        queue.change("edit", dict(revision=old["revision"], item_id="Q1", instruction="Late edit"))
    with pytest.raises(QueueConflict, match="reload"):
        queue.change("claim", dict(revision=old["revision"], session="one", checks=checks("Q1")))
    assert queue.state() == edited


def test_missing_access_and_skipped_only_attempts_never_count_as_pickups(queue):
    add(queue)
    for decision in (1, "true", None):
        state = change(queue, "claim", session="one",
                       checks={"Q1": {"fingerprint": "v1", "eligible": decision}})
        assert state["claimed"] is None
        assert state["tasks"][0]["reason"] == "Eligibility not verified"
        with pytest.raises(ValueError, match="Invalid correction target"):
            change(queue, "correct", actor="Pat", reason="No pickup", target=state["revision"])


def test_two_claimants_share_one_atomic_pickup(queue, tmp_path):
    revision = add(queue)["revision"]
    ready = Barrier(2)

    def claim(session):
        other = DeskQueue(str(tmp_path))
        ready.wait(timeout=10)
        try:
            return other.change("claim", dict(revision=revision, session=session, checks=checks("Q1")))["claimed"]
        except QueueConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [t for t in pool.map(claim, ["one", "two"]) if t]
    assert len(winners) == 1 and queue.state()["tasks"] == winners
    assert change(queue, "claim", session="three", checks=checks("Q1"))["claimed"] is None
    assert len(queue.state()["history"]) == 2


def test_release_reclaim_return_and_correct_history(queue):
    add(queue)
    picked = change(queue, "claim", session="one", checks=checks("Q1"))
    claim = picked["claimed"]
    for action in ("edit", "remove", "move", "undo"):
        with pytest.raises(QueueConflict):
            change(queue, action, item_id="Q1", position=0, instruction="New text")
    old = dict(item_id="Q1", claim_id=claim["claim_id"])
    released = change(queue, "release", **old, actor="Pat", reason="Checked log after interruption")
    assert released["tasks"][0]["status"] == "queued" and "claim_id" not in released["tasks"][0]
    edit = change(queue, "edit", item_id="Q1", instruction="Read page 7 only.")
    second = change(queue, "claim", session="one", checks=checks("Q1"))["claimed"]
    assert second["claim_id"] != claim["claim_id"] and second["instruction_revision"] == edit["revision"]
    report = dict(result="Uncertain match", references=["log-2", "record-3"], uncertainty="Smudge",
                  remaining="Review the original")
    for action in ("release", "result"):
        with pytest.raises(QueueConflict):
            change(queue, action, **old, **report)
    returned = change(queue, "result", item_id="Q1", claim_id=second["claim_id"], **report)
    assert returned["tasks"] == []
    result = returned["history"][-1]
    assert result["task"] == second and all(result[key] == value for key, value in report.items())
    with pytest.raises(QueueConflict):
        change(queue, "result", item_id="Q1", claim_id=second["claim_id"], **report)
    add(queue)
    for revision in (picked["revision"], returned["revision"]):
        corrected = change(queue, "correct", target=revision, actor="Pat", reason="Page 8")
        assert corrected["history"][-1]["target"] == revision
    assert corrected["history"][:len(returned["history"])] == returned["history"]
    assert corrected["history"][1]["task"] == claim
    assert corrected["history"][2]["reason"] == "Checked log after interruption"
    json.dumps(corrected)


def test_assess_supersede_and_withdraw(queue, tmp_path):
    assert queue.assessments() == {}
    data = dict(item_id="Q1", status="ai", source="Index", instruction="Check 1900 only.", reason="Gap",
                references=["log-1"], actor="Pat", date="2026-12-27", reopen="", fingerprint="v1")
    change(queue, "assess", **data)
    assert DeskQueue(tmp_path).assessments() == {"Q1": data}
    for status in ("unknown", "manual", "waiting", "exhausted"):
        change(queue, "assess", **dict(data, status=status, reopen="New volume", fingerprint="v2"))
        assert queue.assessments()["Q1"]["status"] == status
    change(queue, "assess", **dict(data, item_id="Q2"))
    withdrawn = change(queue, "withdraw", item_id="Q1", actor="Pat", reason="Correction")
    assert list(queue.assessments()) == ["Q2"]
    assert withdrawn["history"][0]["assessment"] == data
    assert withdrawn["history"][-1]["action"] == "withdraw"
    with pytest.raises(QueueConflict):
        change(queue, "withdraw", item_id="Q1", actor="Pat", reason="Again")


def test_minimal_assessments_and_date_default(queue):
    state = change(queue, "assess", item_id="Q1", actor="Pat", reason="Source missing",
                   status="unknown", fingerprint="v1")
    current = queue.assessments()["Q1"]
    assert current["date"] == state["history"][-1]["at"][:10]
    assert current["source"] == current["instruction"] == current["reopen"] == ""
    assert current["references"] == []


def test_results_and_exhaustion_require_evidence(queue):
    add(queue)
    picked = change(queue, "claim", session="one", checks=checks("Q1"))
    with pytest.raises(ValueError, match="references"):
        change(queue, "result", item_id="Q1", claim_id=picked["claimed"]["claim_id"], result="No match")
    with pytest.raises(ValueError, match="references"):
        change(queue, "assess", item_id="Q1", actor="Pat", status="exhausted", source="Index",
               reason="All pages read", reopen="New volume", fingerprint="v1", references=[])
    assert queue.state()["revision"] == picked["revision"]


@pytest.mark.parametrize("data", [
    {"status": "closed"}, {"status": "exhausted", "reopen": ""}, {"date": "not a date"},
    {"references": "log"}, {"references": [5]}, {"fingerprint": " "}, {"instruction": ""},
])
def test_reject_incomplete_assessment(queue, data):
    payload = dict(item_id="Q1", status="ai", source="Index", instruction="Read 1900", actor="Pat",
                   reason="Gap", references=["log"], fingerprint="v1")
    with pytest.raises(ValueError):
        change(queue, "assess", **dict(payload, **data))
    assert queue.state()["revision"] == 0 and not queue.assessments()


@pytest.mark.parametrize("action,data", [
    ("move", {"position": -1}), ("move", {"position": True}), ("edit", {"instruction": " "}),
    ("claim", {"session": "agent", "checks": []}), ("correct", {"target": 1}), ("correct", {"target": 2**64}),
    ("release", {"claim_id": "old"}), ("edit", {"item_id": "missing"}), ("run", {}),
])
def test_invalid_change_is_atomic(queue, action, data):
    before = add(queue)
    with pytest.raises(ValueError):
        change(queue, action, **dict({"item_id": "Q1"}, **data))
    assert queue.state() == before


def test_every_change_requires_revision(queue):
    for payload in ({}, {"revision": False}, None):
        with pytest.raises(ValueError):
            queue.change("undo", payload)


def test_priority_history_is_separate_from_assessment(tmp_path):
    queue = DeskQueue(str(tmp_path))
    queue.change("priority", dict(revision=0, item_id="q", priority="high", actor="Ina"))
    assert queue.priorities() == {"q": "high"} and queue.assessments() == {}
    queue.change("priority", dict(revision=1, item_id="q", priority="", actor="Ina"))
    assert queue.priorities() == {}
