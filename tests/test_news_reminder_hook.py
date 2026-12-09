"""Tests for deterministic non-blocking news reminder in pre-commit hook."""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.hooks import check_staged, format_hook_result


def _git(cwd, *args):
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_ws(tmp_path, news_name="data/novinky.md"):
    root = tmp_path / "ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    (root / "project.json").write_text(
        json.dumps({"id": "test", "name": "Test", "root_person_id": "I1", "locale": "cs"}),
        encoding="utf-8",
    )
    (root / "data" / "volumes.json").write_text(
        json.dumps({"vol1": {"id": "vol1", "archive": "SOA", "portal": "trebon", "title": "Matrika 1"}}),
        encoding="utf-8",
    )
    (root / "data" / "places.json").write_text("{}", encoding="utf-8")
    (root / "data" / "addresses.json").write_text("{}", encoding="utf-8")
    (root / "data" / "exceptions.json").write_text("[]", encoding="utf-8")
    (root / "data" / "persons" / "bucket_00.json").write_text(
        json.dumps({"I1": {"id": "I1", "full_name": "Jan Test", "sex": "M"}}),
        encoding="utf-8",
    )
    (root / news_name).write_text("# Novinky\n", encoding="utf-8")
    _git(root, "init")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")
    return root


def test_precommit_emits_nonblocking_news_reminder_when_family_data_staged(tmp_path):
    root = _init_git_ws(tmp_path, news_name="data/novinky.md")
    (root / "data" / "records" / "vol1.json").write_text(
        json.dumps({"rec_1": {"id": "rec_1", "volume_id": "vol1", "scan": "1", "kind": "baptism", "title": "Krest"}}),
        encoding="utf-8",
    )
    _git(root, "add", "data/records/vol1.json")

    res = check_staged(str(root))
    assert res["ok"] is True
    assert res["warnings"], "Expected a non-blocking news reminder warning"
    assert "data/novinky.md" in res["warnings"][0]
    formatted = format_hook_result(res)
    assert "OK" in formatted
    assert "data/novinky.md" in formatted

    # Staging data/novinky.md clears the reminder
    (root / "data" / "novinky.md").write_text("# Novinky\n\n- Novy zapis.\n", encoding="utf-8")
    _git(root, "add", "data/novinky.md")
    res2 = check_staged(str(root))
    assert res2["ok"] is True
    assert res2["warnings"] == []


def test_precommit_uses_news_md_when_english_workspace(tmp_path):
    root = _init_git_ws(tmp_path, news_name="data/news.md")
    (root / "data" / "records" / "vol1.json").write_text(
        json.dumps({"rec_2": {"id": "rec_2", "volume_id": "vol1", "scan": "2", "kind": "baptism", "title": "Baptism"}}),
        encoding="utf-8",
    )
    _git(root, "add", "data/records/vol1.json")

    res = check_staged(str(root))
    assert res["ok"] is True
    assert res["warnings"]
    assert "data/news.md" in res["warnings"][0]
