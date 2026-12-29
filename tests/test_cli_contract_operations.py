"""Operation contracts with a private queue and doubles for Git, browsers and services."""
from contextlib import closing, nullcontext
from functools import partial
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from unittest.mock import Mock

from cli_contract import json_cli, run_cli
from engine.adapters.common import brake, page_reader, signin, sources, workspace_browser


RESPONSES = {
    "access status": "0 --json [source, policy, queue, uses, stopped], 1 unknown source",
    "access take": "0 --json go ticket with expiry and gaps, 2 wait ticket with position and estimate, 1 invalid, 3 stopped",
    "access next": "0 item number, 2 invalid or spent ticket, 3 stopped",
    "access done": "0 silent, 1 invalid used count, 2 invalid ticket",
    "access block": "3 stopped, 1 invalid host",
    "access check-env": "0 ok, 2 missing explicit file or invalid slots",
    "brake": "0 status, book or unblock text, curl output and status, 1 invalid arguments, 2 unknown verb or budget, 3 stopped",
    "signin status": "0 JSON source, state, may_start, reason, attempts_last_hour, 2 invalid source",
    "signin start": "0 two JSON lines (port, token, url, timeout, login_url, js, attempt then served, next), 1 unserved, 2 invalid, 3 busy",
    "signin report": "0 JSON sign-in status, 2 invalid source, 3 stale attempt",
    "browser setup": "0 text, 1 installation failed, 2 disabled or invalid",
    "browser status": "0 JSON backend, reachable, tabs, 1 unreachable, 2 disabled or invalid",
    "page setup": "0 text, 1 installation failed, 2 disabled",
    "page read": "0 JSON url, final_url, status, title, text, challenge, route. 1 challenge or error, 2 denied, 3 stopped (no page content)",
    "page override": "0 JSON site and route, cleared or overrides list, 2 denied",
    "page robots": "0 JSON site and until, cleared or overrides list, 2 denied",
    "page gate": "0 JSON click, allowance, cleared or allowances list, 2 denied, 3 stopped",
    "page load-check": "0 JSON load, allowance, cleared or allowances list, 2 denied, 3 stopped",
    "page layers": "0 JSON site and layers, own_route, check, note, change or allowances list, 2 denied, 3 stopped",
    "downloads list": "0 --json [path, name, size, mtime, mtime_iso, ext], 2 missing directory",
    "downloads ingest": "0 JSON mode, dry_run, count, ingested, 2 invalid plan",
    "deploy netlify": "0 text, 1 deploy error or delegated exit code",
    "upstream check": "0 JSON repo, since, latest, up_to_date, watched_changes, ignored_changes_count, optional commits. 1 I/O failure, 2 timeout",
    "hook install": "0 JSON hook, command, installed, guards, 2 refused",
    "hook uninstall": "0 JSON hook, removed, 2 refused",
    "hook check": "0 --json ok, errors, checked_files, elapsed_s, 1 findings, 2 refused",
    "merge-driver install": "0 JSON gitattributes, gitattributes_added, git_config, 2 refused",
    "skills list": "0 JSON [name, group, description]",
    "skills sync": "0 JSON workspace, adapters, dry_run, selected, updated, unchanged, pruned",
    "skills check": "0 --json ok, files_checked, total_bytes, sizes, issues, 1 findings",
    "desk serve": "0 loopback URL, 2 unavailable",
    "desk state": "0 JSON revision, tasks, history, can_undo, 2 unavailable",
    "desk claim": "0 JSON revision, tasks, can_undo, claimed (task or null), 2 invalid",
    "init": "0 JSON root, project_id, locale, root_person_id, adapters, skills, merge_drivers, sync. 2 already initialized",
    "migrate": "0 JSON dry_run, already_migrated, steps, mentions_left, notes, 2 refused",
    "backfill": "0 JSON dry_run, ready_count, queued_count, applied_count, rolled_back_reasoner",
    "backfill-ages": "0 JSON dry_run, counts, filled, skipped, optional sync or sync_error",
    "backfill-page-text": "0 JSON dry_run, counts, converted, skipped, optional sync or sync_error, 2 invalid",
    "fs-local": "0 JSON count and duplicates, --duplicates-only [fs_id, person_ids, count]",
    "publish": "0 --json proof report (format, version, verdict, files, decisions, refusals), 1 refused. "
               "Answer, approve and package print text (0 success, 1 answer refused, 2 blocked). MCP uses JSON-RPC.",
}
for action in ("assess", "withdraw", "release", "result", "correct"):
    RESPONSES["desk " + action] = "0 JSON revision, tasks, can_undo, 2 invalid or stale"
for action in ("add", "list", "rename", "renew", "revoke"):
    RESPONSES["invites " + action] = "0 text, 1 invalid invite data"
for kind in ("json", "jsonl", "news"):
    RESPONSES["merge-driver " + kind] = "0 merged file, 3 conflict"


def test_access(tmp_path, monkeypatch):
    # Ticket accounting is local. This source has no live counterpart and no delays.
    policy = sources.BrowserPolicy("view", 2, 10, 0, 0, 120)
    monkeypatch.setitem(sources.SOURCES, "vale", sources.Source("vale", ("vale.example.org",), browser=policy))
    take = ["access", "take", "vale", "--count", "1", "--json"]
    grant = json_cli(tmp_path, take)
    ticket = grant["ticket"]
    assert grant["state"] == "go" and grant["owner"] == tmp_path.name
    assert grant["count"] == 1 and grant["unit"] == "image" and grant["item_gap"] == grant["request_gap"] == 0
    assert grant["expires_at"] == grant["granted_at"] + 120
    queued = json_cli(tmp_path, take + ["--owner", "next"], 2)
    assert queued["state"] == "wait" and queued["position"] == 1 and queued["estimated_at"] > 0
    row, = json_cli(tmp_path, ["access", "status", "vale", "--json"])
    assert row["source"] == "vale" and row["items_last_hour"] == 1
    assert [entry["ticket"] for entry in row["queue"]] == [ticket, queued["ticket"]]
    assert run_cli(tmp_path, ["access", "next", ticket]).strip() == "1"
    assert run_cli(tmp_path, ["access", "next", ticket], 2) == ""
    assert run_cli(tmp_path, ["access", "done", ticket, "--used", "-1"], 1) == ""
    assert run_cli(tmp_path, ["access", "done", ticket]) == ""
    assert run_cli(tmp_path, ["access", "done", "vale-missing"], 2) == ""
    assert run_cli(tmp_path, ["access", "block", "vale", "test refusal"], 3) == ""
    assert run_cli(tmp_path, take, 3) == ""
    assert run_cli(tmp_path, ["access", "next", queued["ticket"]], 3) == ""
    assert run_cli(tmp_path, ["access", "take", "unknown", "--count", "1"], 1) == ""
    assert run_cli(tmp_path, ["access", "block", "localhost", "invalid"], 1) == ""
    assert run_cli(tmp_path, ["access", "status", "unknown"], 1) == ""
    assert run_cli(tmp_path, ["access", "check-env"]).strip() == "ok"
    assert run_cli(tmp_path, ["access", "check-env", str(tmp_path / "missing")], 2) == ""


def test_brake_passthrough(tmp_path, monkeypatch):
    driver = Mock()
    monkeypatch.setattr(brake, "main", driver)
    assert run_cli(tmp_path, ["brake", "unknown"], 2) == ""
    driver.assert_not_called()
    for args, code in [(["status"], 0), (["book", "vale.example.org", "2"], 2),
                       (["stop", "vale.example.org"], 3), (["unblock", "vale.example.org"], 0),
                       (["curl", "https://vale.example.org"], 1)]:
        driver.return_value = code
        assert run_cli(tmp_path, ["brake", *args], code) == ""
        driver.assert_called_with(args)


def test_signin(tmp_path, monkeypatch):
    policy = sources.SigninPolicy("https://vale.example.org", "https://vale.example.org/login", "input")
    monkeypatch.setitem(sources.SOURCES, "vale", sources.Source("vale", ("vale.example.org",), signin=policy))
    monkeypatch.setattr(signin.credentials, "resolve", lambda *args: "")
    monkeypatch.setattr(signin.http.server, "HTTPServer", Mock(return_value=Mock(server_address=("127.0.0.1", 1))))
    monkeypatch.setattr(signin.secrets, "token_urlsafe", lambda n: "example")
    monkeypatch.setattr(signin.Handoff, "serve", lambda handoff: setattr(handoff, "served", True))
    assert run_cli(tmp_path, ["signin", "status", "unknown"], 2) == ""
    assert json_cli(tmp_path, ["signin", "status", "vale"])["may_start"] is True
    start = ["signin", "start", "vale"]
    first, last = map(json.loads, run_cli(tmp_path, start).splitlines())
    assert first["login_url"] == policy.login_url and first["timeout"] == 120 and first["port"] == 1
    assert first["token"] == "example" and first["url"].endswith("/example") and first["url"] in first["js"]
    assert last["served"] is True and first["attempt"] in last["next"]
    assert run_cli(tmp_path, start, 3) == ""
    report = ["signin", "report", "vale", "ok", "--attempt", first["attempt"]]
    state = json_cli(tmp_path, report)
    assert state["state"] == "signed_in" and state["may_start"] is False and state["attempts_last_hour"] == 1
    assert run_cli(tmp_path, report, 3) == ""
    monkeypatch.setattr(signin.Handoff, "serve", lambda handoff: None)
    _, last = map(json.loads, run_cli(tmp_path, start + ["--force"], 1).splitlines())
    assert last["served"] is False and json_cli(tmp_path, ["signin", "status", "vale"])["state"] == "abandoned"


def test_browser_and_page(tmp_path, monkeypatch):
    for argv in (["browser", "status"], ["browser", "setup"], ["page", "setup"]):
        assert run_cli(tmp_path, argv, 2) == ""
    cfg = {"optional_tools": ["workspace-browser", "camoufox"],
           "workspace_browser": {"backend": "cdp", "endpoint": "http://127.0.0.1:1234"}}
    (tmp_path / "project.json").write_text(json.dumps(cfg), encoding="utf-8")
    for module, name in [(workspace_browser, "browser"), (page_reader, "page")]:
        monkeypatch.setattr(module, "home", lambda: tmp_path)
        runner = Mock(return_value=Mock(returncode=0))
        monkeypatch.setattr(module, "setup", partial(module.setup, run=runner))
        assert run_cli(tmp_path, [name, "setup"]).strip()
        runner.return_value.returncode = 1
        assert run_cli(tmp_path, [name, "setup"], 1) == ""
    opener = Mock(side_effect=[BytesIO(b'{"User-Agent":"test"}'), BytesIO(b'[{"type":"page"}]'), OSError()])
    monkeypatch.setattr(workspace_browser, "status", partial(workspace_browser.status, urlopen=opener))
    info = json_cli(tmp_path, ["browser", "status"])
    assert info["backend"] == "cdp" and info["reachable"] is True and info["tabs"] == 1
    assert json_cli(tmp_path, ["browser", "status"], 1)["reachable"] is False
    monkeypatch.setattr(page_reader.credentials, "is_set", lambda *args: False)
    runner = Mock(side_effect=[{"status": 200, "text": "Vale"}, {"title": "Just a moment...", "status": 403},
                               {"error": "failed"}, {"robots": "disallowed"}, {"status": 403, "text": "block"}])
    monkeypatch.setattr(page_reader, "subprocess_runner", runner)
    read = ["page", "read", "https://vale.example.org"]
    page = json_cli(tmp_path, read)
    assert page["url"] == page["final_url"] == read[-1] and page["status"] == 200 and page["text"] == "Vale"
    assert page["route"] == "direct" and page["challenge"] is False and "html" not in page
    assert json_cli(tmp_path, read, 1)["challenge"] is True
    assert run_cli(tmp_path, read, 1) == ""
    assert run_cli(tmp_path, read, 2) == ""
    refused = json_cli(tmp_path, read + ["--html"], 3)
    assert refused["status"] == 403 and {"text", "title", "html"}.isdisjoint(refused)


def test_page_permissions(tmp_path, monkeypatch):
    for name in ("gate", "load-check", "layers", "robots", "override"):
        key = "overrides" if name in ("robots", "override") else "allowances"
        assert json_cli(tmp_path, ["page", name, "--list"])[key] == []
        if name in ("gate", "load-check"):
            field = "click" if name == "gate" else "load"
            assert json_cli(tmp_path, ["page", name], 2)[field] is False
        else:
            assert run_cli(tmp_path, ["page", name], 2) == ""
    layers = ["page", "layers", "vale.example.org"]
    report = json_cli(tmp_path, layers)
    assert "browser" in {row["layer"] for row in report["layers"]} and "next" in report
    denied = json_cli(tmp_path, layers + ["--check", "browser"], 2)
    assert denied["site"] == "vale.example.org" and denied["layer"] == "browser"
    monkeypatch.setattr(brake, "stopped_until", lambda host: 12345)
    monkeypatch.setattr(brake, "stop_holds", lambda host, layer: True)
    assert json_cli(tmp_path, layers + ["--check", "browser"], 3)["stopped_until"] == 12345
    portal = sources.Source("vale", ("vale.example.org",), group="arkotheque")
    monkeypatch.setattr(sources, "source_for", lambda host: portal)
    monkeypatch.setattr(page_reader, "_project", lambda root: {"gate_click": "ask", "load_check": "ask"})
    for action, permission in (("gate", "click"), ("load-check", "load")):
        stopped = json_cli(tmp_path, ["page", action, "vale.example.org"], 3)
        assert stopped[permission] is False and stopped["stopped_until"] == 12345


def test_downloads(tmp_path):
    source = tmp_path / "scan.jpg"
    source.write_bytes(b"\xff\xd8\xff\xe0")
    target = tmp_path / "copy.jpg"
    listing = ["downloads", "list", "--json", "--dir"]
    assert run_cli(tmp_path, listing + [str(tmp_path / "missing")], 2) == ""
    row, = json_cli(tmp_path, listing + [str(tmp_path)])
    assert row["name"] == source.name and row["size"] == 4 and row["mtime_iso"]
    plan = ["downloads", "ingest", str(target), "--dir", str(tmp_path), "--dry-run"]
    report = json_cli(tmp_path, plan)
    assert report["mode"] == "copy" and report["dry_run"] is True and report["count"] == 1
    step, = report["ingested"]
    assert step["src"] == str(source) and step["dest"] == str(target)
    assert run_cli(tmp_path, plan + ["--count", "0"], 2) == ""
    assert not target.exists() and source.read_bytes() == b"\xff\xd8\xff\xe0"


def test_invites(tmp_path, monkeypatch):
    from engine.core import invites

    # Keep the entire list in memory, including renew and revoke.
    entries = []

    def save(root, rows):
        entries[:] = rows

    monkeypatch.setattr(invites, "load", lambda root: entries.copy())
    monkeypatch.setattr(invites, "save", save)
    monkeypatch.setattr(invites.secrets, "token_urlsafe", Mock(side_effect=["first", "second", "third"]))
    assert "/?k=first" in run_cli(tmp_path, ["invites", "add", "Ada"])
    assert "p1" in run_cli(tmp_path, ["invites", "rename", "p1", "Bea"])
    listing = run_cli(tmp_path, ["invites", "list"])
    assert "Bea" in listing and "first" not in listing and entries[0]["hash"] not in listing
    assert "/?k=second" in run_cli(tmp_path, ["invites", "renew", "p1"])
    assert "p1" in run_cli(tmp_path, ["invites", "revoke", "p1"]) and not entries
    for args in (["add", " "], ["rename", "missing", "Bea"], ["renew", "missing"], ["revoke", "missing"]):
        assert run_cli(tmp_path, ["invites", *args], 1) == ""
    monkeypatch.setattr(invites, "load", Mock(side_effect=ValueError("ambiguous list")))
    assert run_cli(tmp_path, ["invites", "list"], 1) == ""


def test_deploy_and_upstream(tmp_path, monkeypatch):
    from engine import upstream
    from engine.core import deploy

    upload = Mock(side_effect=[0, 7, deploy.DeployError("invalid project")])
    monkeypatch.setattr(deploy, "deploy_netlify", upload)
    command = ["deploy", "netlify"]
    run_cli(tmp_path, command)
    assert upload.call_args.kwargs["prod"] is True
    run_cli(tmp_path, command + ["--draft"], 7)
    assert upload.call_args.kwargs["prod"] is False
    assert run_cli(tmp_path, command, 1) == ""
    (tmp_path / ".upstream_archive_ref").write_text("v2", encoding="utf-8")
    monkeypatch.setattr(upstream, "_github_json", Mock(side_effect=[
        {"tag_name": "v2"}, {"tag_name": "v2"}, {"commits": [{"commit": {"message": "Change\nDetails"}}]}
    ]))
    check = ["upstream", "check"]
    same = json_cli(tmp_path, check)
    assert same["up_to_date"] is True and same["since"] == same["latest"] == "v2"
    assert same["watched_changes"] == [] and same["ignored_changes_count"] == 0
    changed = json_cli(tmp_path, check + ["--since", "v1"])
    assert changed["up_to_date"] is False and changed["since"] == "v1" and changed["commits"] == ["Change"]


def test_hooks(tmp_path, monkeypatch):
    from engine.core import hooks

    monkeypatch.delenv("SKIP_GENEALOGY_HOOK", raising=False)
    path = tmp_path / "pre-commit"
    monkeypatch.setattr(hooks, "require_repository_top", Mock())
    monkeypatch.setattr(hooks, "_hook_path", lambda root: str(path))
    monkeypatch.setattr(hooks, "hook_file", lambda root, name: str(tmp_path / name))
    monkeypatch.setattr(hooks, "hook_command", lambda root: "engine hook check")
    monkeypatch.setattr(hooks, "_write_hook", Mock())
    installed = json_cli(tmp_path, ["hook", "install"])
    assert installed["installed"] is True and installed["hook"] == str(path) and installed["guards"]
    assert json_cli(tmp_path, ["hook", "uninstall"])["removed"] is False
    path.write_text("unmanaged", encoding="utf-8")
    for action in ("install", "uninstall"):
        assert run_cli(tmp_path, ["hook", action], 2) == ""
        assert path.read_text(encoding="utf-8") == "unmanaged"
    monkeypatch.setattr(hooks, "_git_staged_changes", Mock(side_effect=[[], [], RuntimeError(), RuntimeError()]))
    monkeypatch.setattr(hooks, "_skills_drift_findings", lambda *args, **kwargs: ([], []))
    check = ["hook", "check", "--json"]
    staged = json_cli(tmp_path, check)
    assert staged["ok"] is True and staged["checked_files"] == 0 and not staged["errors"] and staged["elapsed_s"] >= 0
    assert json_cli(tmp_path, ["check", "--staged", "--json"])["ok"] is True
    assert run_cli(tmp_path, ["check", "--staged", "--json"], 2) == ""
    (tmp_path / "project.json").write_text("{", encoding="utf-8")
    failed = json_cli(tmp_path, check + ["--all"], 1)
    assert failed["ok"] is False and failed["errors"]
    assert run_cli(tmp_path, check, 2) == ""


def test_merge_drivers(tmp_path, monkeypatch):
    from engine import __main__ as cli
    from engine.core import merge_driver

    monkeypatch.setattr(cli, "git_launch_findings", lambda root: [])
    monkeypatch.setattr(merge_driver, "require_repository_top", Mock(side_effect=[None, RuntimeError("subfolder")]))
    monkeypatch.setattr(merge_driver, "driver_command", lambda kind, root: kind)
    monkeypatch.setattr(merge_driver, "_git", Mock(return_value=Mock(stdout="true", returncode=0)))
    output = Mock()
    monkeypatch.setattr(merge_driver, "_write", output)
    monkeypatch.setattr(merge_driver, "_leave_markers", Mock())
    registration = json_cli(tmp_path, ["merge-driver", "install"])
    assert registration["git_config"] == "registered" and registration["gitattributes_added"]
    assert run_cli(tmp_path, ["merge-driver", "install"], 2) == ""
    for kind, prefix in (("json", ""), ("jsonl", ""), ("news", "## Monday\n- ")):
        base, ours, theirs = [tmp_path / (name + kind) for name in ("base", "ours", "theirs")]
        for path, value in ((base, "base"), (ours, "ours"), (theirs, "theirs")):
            path.write_text(prefix + json.dumps({"id": "q", "value": value}) + "\n", encoding="utf-8")
        command = ["merge-driver", kind, str(base), str(ours)]
        if kind == "jsonl":
            base.write_text("", encoding="utf-8")  # JSONL logs only permit appends.
        assert run_cli(tmp_path, command + [str(ours)]) == ""
        assert output.call_args.args[0] == str(ours) and "ours" in output.call_args.args[1]
        assert run_cli(tmp_path, command + [str(theirs)], 3) == ""


def test_workspace_and_skills(tmp_path, monkeypatch):
    from engine.core import scaffold

    init = ["init", str(tmp_path), "--id", "vale", "--name", "Vale"]
    monkeypatch.setattr(scaffold, "install_merge_drivers", Mock(return_value={"git_config": "skipped"}))
    assert run_cli(tmp_path, ["migrate", "--dry-run"], 2) == ""
    info = json_cli(tmp_path, init)
    assert info["locale"] == "fr" and info["project_id"] == "vale" and info["root_person_id"]
    assert info["merge_drivers"]["git_config"] == "skipped" and isinstance(info["sync"], dict)
    migration = json_cli(tmp_path, ["migrate", "--dry-run"])
    assert migration["dry_run"] is True and migration["already_migrated"] is True and not migration["steps"]
    skills = json_cli(tmp_path, ["skills", "list", "--adapters", "fr"])
    assert "archives-fr" in {s["name"] for s in skills if s["group"] and s["description"]}
    plan = json_cli(tmp_path, ["skills", "sync", "--dry-run"])
    assert plan["dry_run"] is True and "archives-fr" in plan["selected"] and plan["pruned"] == []
    lint = ["skills", "check", "--json"]
    report = json_cli(tmp_path, lint)
    assert report["ok"] is True and report["files_checked"] > 0 and not report["issues"]
    failed = json_cli(tmp_path, lint + ["--max-total-bytes", "1"], 1)
    assert failed["ok"] is False and "total_budget_exceeded" in {issue["code"] for issue in failed["issues"]}


def test_local_reports_and_backfill(tmp_path):
    from engine.core.storage import CanonicalStore

    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "vale", "locale": "en", "layout": "english", "root_person_id": "p1"})
    for person in ("p1", "p2"):
        store.upsert_sharded_dict(store.person_shard_path(person),
                                  {person: {"id": person, "full_name": "Ada Vale",
                                            "external_ids": {"familysearch": "ABC-123"}}})
    view = json_cli(tmp_path, ["fs-local"])
    assert isinstance(view["count"], int)
    row, = json_cli(tmp_path, ["fs-local", "--duplicates-only"])
    assert view["duplicates"] == [row] and row["count"] == 2 and row["fs_id"] == "ABC-123"
    assert sorted(row["person_ids"]) == ["p1", "p2"]
    records = json_cli(tmp_path, ["backfill"])
    assert records["dry_run"] is True and records["ready_count"] == records["applied_count"] == 0
    ages = json_cli(tmp_path, ["backfill-ages"])
    assert ages["dry_run"] is True and ages["filled"] == ages["skipped"] == []
    command = ["backfill-page-text", "--summary-prefix"]
    pages = json_cli(tmp_path, command + ["Page"])
    assert pages["dry_run"] is True and pages["converted"] == [] and pages["counts"]["skipped"] == 0
    assert run_cli(tmp_path, command + [""], 2) == ""


def test_desk_commands(tmp_path, monkeypatch):
    from engine.core import desk, desk_server
    from engine.core.db import default_db_path
    from engine.core.storage import CanonicalStore, write_json_atomic

    assert run_cli(tmp_path, ["desk", "state"], 2) == ""
    root = str(tmp_path)
    store = CanonicalStore(root)
    store.save_project({"id": "vale", "locale": "en", "layout": "english", "root_person_id": "p1"})
    store.upsert_sharded_dict(store.person_shard_path("p1"), {"p1": {"id": "p1", "full_name": "Ada Vale"}})
    research = Path(store.research_dir())
    write_json_atomic(research / "sources.json", {"local": {"id": "local", "name": "Copies", "kind": "local"}})
    write_json_atomic(research / "items.json", {
        "q": {"id": "q", "title": "Baptism?", "person_ids": ["p1"], "source_ids": ["local"]}
    })

    def change(action, **fields):
        state = json_cli(root, ["desk", action, json.dumps(fields)])
        assert "history" not in state and isinstance(state["can_undo"], bool)
        assert isinstance(state["tasks"], list) and isinstance(state["revision"], int)
        return state

    for action in ("assess", "withdraw", "claim", "release", "result", "correct"):
        assert run_cli(root, ["desk", action, "[]"], 2) == ""
    assert change("claim", session="one")["claimed"] is None
    assessed = change("assess", actor="Editor", item_id="q", source="local", status="ai", instruction="Read page 2")
    with closing(desk.Desk(root, default_db_path(root))) as app:
        app({"op": "add", "revision": assessed["revision"], "item_id": "q", "instruction": "Read page 2"})
    first = change("claim", session="one")["claimed"]
    assert first["item_id"] == "q" and first["status"] == "claimed"
    released = change("release", item_id="q", claim_id=first["claim_id"], actor="Editor", reason="Pause")
    assert released["tasks"][0]["status"] == "queued"
    stale = {"item_id": "q", "claim_id": first["claim_id"], "result": "Missing", "references": ["Page 2"]}
    assert run_cli(root, ["desk", "result", json.dumps(stale)], 2) == ""
    second = change("claim", session="two")["claimed"]
    finished = change("result", item_id="q", claim_id=second["claim_id"], result="Found", references=["Page 2"])
    assert finished["tasks"] == []
    change("correct", target=finished["revision"], actor="Editor", reason="Page 3")
    withdrawn = change("withdraw", item_id="q", actor="Editor", reason="Resolved")
    final = json_cli(root, ["desk", "state"])
    assert final["revision"] == withdrawn["revision"] == 8
    assert [row["action"] for row in final["history"]][-3:] == ["result", "correct", "withdraw"]

    monkeypatch.delenv("GENEALOGY_DESK_KEY", raising=False)
    assert run_cli(root, ["desk", "serve"], 2) == ""
    server = Mock(server_port=1234)
    monkeypatch.setattr(desk_server, "server", Mock(return_value=nullcontext(server)))
    monkeypatch.setenv("GENEALOGY_DESK_KEY", "x" * 20)
    assert run_cli(root, ["desk", "serve"]).strip() == "http://127.0.0.1:1234"
    server.serve_forever.assert_called_once_with()


def test_publish(tmp_path, monkeypatch):
    from engine import __main__ as cli
    from engine.core import publication, publication_approval, publication_package

    monkeypatch.setattr(cli, "_serve_proof", Mock(side_effect=AssertionError("unexpected browser")))
    source = tmp_path / "vale.ged"
    folder = tmp_path / "vale-publication"
    command = ["publish", str(source), "--json"]
    refusal = json_cli(tmp_path, command, 1)
    assert refusal["format"] == "genealogy-proof-report" and refusal["version"] == 1
    assert refusal["verdict"] == "refused" and refusal["refusals"][0]["reason"] == "not_found"
    assert refusal["written"] is False and not folder.exists()
    report = {"format": "genealogy-proof-report", "version": 1, "verdict": "accepted",
              "refusals": [], "decisions": [], "files": []}
    build = Mock(return_value=report)
    monkeypatch.setattr(publication, "build_proof", build)
    assert json_cli(tmp_path, command + ["--focus", "@F1@"]) == report
    build.assert_called_once_with(str(source), str(folder), {
        "edition": "general", "profile": "publication", "focus": {"family": "@F1@"}})
    (folder / "proof").mkdir(parents=True)
    (folder / "proof" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    answer = ["publish", "answer", str(folder), "--decision", "photo", "--choice", "leave_out"]
    monkeypatch.setattr(publication_approval, "answer", Mock(side_effect=[report, ValueError("invalid choice")]))
    assert run_cli(tmp_path, answer).strip()
    assert run_cli(tmp_path, answer, 1).strip()
    approve = ["publish", "approve", str(folder)]
    monkeypatch.setattr(sys, "stdin", StringIO())
    assert run_cli(tmp_path, approve, 2).strip()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    monkeypatch.setattr(publication_approval, "approve", Mock(return_value={"approved": True, "edition_version": 7}))
    assert "7" in run_cli(tmp_path, approve)
    package = ["publish", "package", str(folder)]
    assert run_cli(tmp_path, package, 2).strip()
    write = Mock(return_value={"packaged": True, "path": "edition-7", "print_items": ["book"]})
    monkeypatch.setattr(publication_package, "package", write)
    assert "edition-7" in run_cli(tmp_path, package)
    write.assert_called_once_with(str(folder), str(folder / "editions"))


def test_publish_mcp(tmp_path, monkeypatch):
    # Only feed local JSON-RPC requests that never open the picker or contact a host.
    command = ["publish", "mcp", str(tmp_path)]
    assert run_cli(tmp_path, command, 2) == ""
    requests = [{"jsonrpc": "2.0", "id": n, "method": method}
                for n, method in enumerate(("initialize", "tools/list", "unknown"))]
    monkeypatch.setattr(sys, "stdin", StringIO("\n".join(map(json.dumps, requests))))
    output = run_cli(tmp_path, command + ["--host", "https://vale.example.org"])
    init, listing, refused = map(json.loads, output.splitlines())
    assert init["jsonrpc"] == "2.0" and init["id"] == 0 and init["result"]["capabilities"] == {"tools": {}}
    assert {tool["name"] for tool in listing["result"]["tools"]} >= {
        "choose_input", "describe_input", "select_and_send"}
    assert refused["id"] == 2 and refused["error"]["code"] == -32601
