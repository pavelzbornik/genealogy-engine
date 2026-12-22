"""Tests for the `engine access` CLI subcommands."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def isolated_cli(tmp_path, monkeypatch):
    from engine.adapters.common import access, brake

    clock = [1_000_000.0]
    monkeypatch.setattr(brake, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(brake, "_other_state_dirs", lambda: [])
    monkeypatch.setattr(access.time, "time", lambda: clock[0])
    monkeypatch.setattr(access.time, "sleep", lambda dt: clock.__setitem__(0, clock[0] + dt))
    monkeypatch.setattr(brake.time, "time", lambda: clock[0])
    return tmp_path, clock


def test_access_take_status_done_cli(isolated_cli, capsys):
    from engine.__main__ import main

    _, clock = isolated_cli

    # Take first ticket -> go (exit 0)
    rc = main(["access", "take", "ad38", "--count", "20", "--owner", "alpha"])
    assert rc == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("go ad38-") and "until " in out
    t1 = out.split()[1]

    # Second ticket -> wait position 1 (exit 2)
    rc = main(["access", "take", "ad38", "--count", "10", "--owner", "beta"])
    assert rc == 2
    out2 = capsys.readouterr().out.strip()
    assert out2.startswith("wait ad38-") and "position 1" in out2 and "about " in out2
    t2 = out2.split()[1]

    # Status --json shows both tickets and 20 items in the last hour
    rc = main(["access", "status", "ad38", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 1
    assert data[0]["source"] == "ad38"
    assert data[0]["items_last_hour"] == 20
    assert len(data[0]["queue"]) == 2

    # Done on t1 -> exit 0, empty stdout
    clock[0] += 30
    rc = main(["access", "done", t1, "--used", "15"])
    assert rc == 0
    assert capsys.readouterr().out == ""

    # Advance past 600s pause (keeping t2 alive) -> poll t2 -> go (exit 0)
    clock[0] += 300
    assert main(["access", "take", "ad38", "--count", "10", "--ticket", t2]) == 2
    capsys.readouterr()
    clock[0] += 300
    rc = main(["access", "take", "ad38", "--count", "10", "--ticket", t2, "--json"])
    assert rc == 0
    res = json.loads(capsys.readouterr().out)
    assert res["state"] == "go" and res["ticket"] == t2


def test_access_next_and_unknown_done(isolated_cli, capsys):
    from engine.__main__ import main

    _, clock = isolated_cli
    rc = main(["access", "take", "familysearch", "--count", "2", "--json"])
    assert rc == 0
    ticket = json.loads(capsys.readouterr().out)["ticket"]

    assert main(["access", "next", ticket]) == 0
    assert capsys.readouterr().out.strip() == "1"

    assert main(["access", "next", ticket]) == 0
    assert capsys.readouterr().out.strip() == "2"

    # 3rd next -> exit 2 (lease used up)
    assert main(["access", "next", ticket]) == 2
    capsys.readouterr()

    # Unknown ticket on done -> exit 2
    assert main(["access", "done", "familysearch-deadbeef"]) == 2


def test_access_block_exits_3_and_stops_take(isolated_cli, capsys):
    from engine.__main__ import main

    rc = main(["access", "take", "ad38", "--count", "5", "--json"])
    assert rc == 0
    ticket = json.loads(capsys.readouterr().out)["ticket"]

    assert main(["access", "block", ticket, "Attack detected"]) == 3
    capsys.readouterr()

    assert main(["access", "take", "ad38", "--count", "5"]) == 3


def test_access_usage_errors_exit_1(isolated_cli, capsys):
    from engine.__main__ import main

    assert main(["access", "take", "ad38", "--count", "99"]) == 1
    assert main(["access", "take", "nominatim", "--count", "1"]) == 1
    assert main(["access", "status", "nonexistent-source"]) == 1
    assert main(["access", "block", "localhost", "nope"]) == 1
    assert "not a braked host" in capsys.readouterr().err


def test_go_line_and_json_name_the_unit_and_gaps(isolated_cli, capsys):
    from engine.__main__ import main

    assert main(["access", "take", "familysearch", "--count", "3", "--use", "api"]) == 0
    out = capsys.readouterr().out.strip()
    assert "3 items" in out and "1 item = 1 person or plan item" in out and "requests at least 4 s apart" in out
    ticket = out.split()[1]

    assert main(["access", "take", "familysearch", "--count", "3", "--ticket", ticket, "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert {k: res[k] for k in ("state", "ticket", "source", "use", "unit", "count", "item_gap", "request_gap")} == {
        "state": "go", "ticket": ticket, "source": "familysearch", "use": "api", "unit": "person or plan item",
        "count": 3, "item_gap": 4, "request_gap": 4,
    }
    assert res["expires_at"] == res["granted_at"] + 1800

    assert main(["access", "take", "familysearch", "--count", "1", "--use", "tree"]) == 1


def test_take_help_explains_items(capsys):
    from engine.__main__ import main

    with pytest.raises(SystemExit):
        main(["access", "take", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "1 item = 1 person or plan item" in out and "1 item = 1 image" in out and "requests at least 4 s apart" in out
    assert "nothing is sent" in out


def test_status_shows_policy_uses_and_group(isolated_cli, capsys):
    from engine.__main__ import main

    assert main(["access", "status"]) == 0
    rows = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()}
    assert "manual only" in rows["matricula"]
    assert "needs the user's yes" in rows["geneanet"]
    assert "scripts allowed" in rows["nominatim"]
    assert "browser only" in rows["familysearch"] and "1 item = 1 person or plan item" in rows["familysearch"]
    assert "shared queue arkotheque: ad38, ad04, ad83" in rows["ad04"]

    assert main(["access", "status", "matricula", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert row["policy"] == "manual_only" and "manual only" in row["policy_text"] and "terms" in row["policy_reason"]
    assert main(["access", "status", "familysearch", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert [u["name"] for u in row["uses"]] == ["image", "api"]


def test_take_says_a_ticket_is_not_the_users_yes(isolated_cli, capsys):
    from engine.__main__ import main

    assert main(["access", "take", "soa-trebon", "--count", "15", "--json"]) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)["state"] == "go"
    assert "page layers digi.ceskearchivy.cz --check browser" in cap.err
    ticket = json.loads(cap.out)["ticket"]
    main(["access", "block", ticket, "429"])
    capsys.readouterr()
    assert main(["access", "take", "soa-trebon", "--count", "15"]) == 3
    assert "page layers digi.ceskearchivy.cz --check browser" in capsys.readouterr().err
    main(["access", "take", "familysearch", "--count", "1"])
    assert capsys.readouterr().err == ""


def test_wait_line_names_the_shared_queue(isolated_cli, capsys):
    from engine.__main__ import main

    main(["access", "take", "ad04", "--count", "1"])
    capsys.readouterr()
    assert main(["access", "take", "ad38", "--count", "1"]) == 2
    assert "shared queue arkotheque: ad38, ad04, ad83" in capsys.readouterr().out


def test_take_on_manual_only_source_refuses_with_the_reason(isolated_cli, capsys):
    from engine.__main__ import main

    assert main(["access", "take", "matricula", "--count", "1"]) == 1
    err = capsys.readouterr().err
    assert "manual only" in err and "terms" in err


def test_done_warns_on_an_overrun(isolated_cli, capsys):
    from engine.__main__ import main

    main(["access", "take", "familysearch", "--count", "10"])
    ticket = capsys.readouterr().out.split()[1]
    assert main(["access", "done", ticket, "--used", "20"]) == 0
    cap = capsys.readouterr()
    assert cap.out == "" and "10 more than the ticket allowed" in cap.err
