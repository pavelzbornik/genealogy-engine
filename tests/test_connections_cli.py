import json
from contextlib import closing

import pytest
from test_backlog import _make_workspace
from test_connection_context import context
from test_connections import branches_fixture

from engine.__main__ import main
from engine.core import db
from engine.core.connections import query


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "projection.sqlite"
    (tmp_path / "project.json").write_text('{"locale":"en"}', encoding="utf-8")
    with closing(context(branches_fixture())) as src, closing(db.connect_db(str(path))) as dest:
        src.backup(dest)
    return ["--root", str(tmp_path), "--db", str(path)]


@pytest.mark.parametrize(
    "cmd",
    [
        "person ada",
        "record fern_42",
        "witness iris",
        "between ada bram",
        "branch first away",
        "house east",
        "place fern",
        "organization guild",
        "scan",
        "explain ada bram",
        "gaps",
    ],
)
def test_mode(workspace, cmd, capsys):
    mode, *ids = cmd.split()
    args = workspace + ["connections", mode, *ids]
    with pytest.raises(SystemExit) as exc:
        main(args + ["--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "--evidence" in help_text and f"Try engine connections {mode} " in help_text
    args += ["--no-sync", "--limit", "1"]
    with closing(db.connect_db(workspace[-1], read_only=True)) as con:
        expected = query(con, mode, ids, limit=1)
    assert main(args + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected
    assert main(args) == 0
    text = capsys.readouterr().out
    assert expected["status"] in text and f"of {expected['page']['total']}" in text
    for g in expected["groups"]:
        assert g["key"] in text and g["note"] in text
        assert main(args + ["--json", "--evidence", g["key"]]) == 0
        assert json.loads(capsys.readouterr().out)["page"]["total"] == g["evidence_count"]


@pytest.mark.parametrize(
    "cmd",
    [
        "person SECRET",
        "compare ada --candidate SECRET --candidate iris",
        "compare ada --candidate SECRET",
        "compare ada --candidate iris --candidate iris",
        "gaps --person ada --record SECRET",
        "explain ada SECRET",
        "record SECRET",
        "witness SECRET",
        "house SECRET",
        "organization SECRET",
        "branch first SECRET",
        "place SECRET",
        "between ada SECRET",
        "SECRET",
        "scan --limit SECRET",
        "person ada SECRET",
        "scan --SECRET",
        "person ada --from-year SECRET",
        "scan --expand SECRET",
        "scan --evidence SECRET",
        "place fern --to-year 1800 --from-year 1900",
        "scan --offset -1",
        "scan --limit 101",
        "scan --frequent-only --evidence SECRET",
    ],
)
def test_diagnostics(workspace, cmd, capsys):
    try:
        code = main(workspace + ["connections", *cmd.split(), "--no-sync"])
    except SystemExit as exc:
        code = exc.code
    out, err = capsys.readouterr()
    assert code == 2 and not out and err and "SECRET" not in err


@pytest.mark.parametrize(
    "cmd,options,label",
    [
        ("gaps --person ada", {"person": "ada"}, "clause"),
        ("gaps --record fern_42", {"record": "fern_42"}, "clause"),
        (
            "compare ada --candidate iris --candidate other --role mother",
            {"candidate": ["iris", "other"], "role": "mother"},
            "Next check",
        ),
        ("explain ada ella", {}, "uncited"),
    ],
)
def test_evidence_modes(workspace, cmd, options, label, capsys):
    with closing(db.connect_db(workspace[-1])) as c:
        c.execute("UPDATE records SET orig_text='Ada Fern daughter of Iris Lark' WHERE id='fern_42'")
        c.commit()
    mode, *args = cmd.split()
    ids = args[: {"gaps": 0, "compare": 1, "explain": 2}[mode]]
    with closing(db.connect_db(workspace[-1], read_only=True)) as c:
        expected = query(c, mode, ids, **options)
    with pytest.raises(SystemExit) as exc:
        main(workspace + ["connections", mode, "--help"])
    assert exc.value.code == 0 and f"Try engine connections {mode}" in capsys.readouterr().out
    argv = workspace + ["connections", mode, *args, "--no-sync"]
    assert main(argv + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert label in out and expected["groups"][0]["key"] in out
    assert "daughter of" not in out


def test_sync_and_empty(workspace, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr("engine.__main__.sync_db", lambda root, db_path: calls.append(db_path))
    args = workspace + ["connections", "witness", "ada", "--json"]
    assert main(args + ["--no-sync"]) == 0 and not calls
    assert json.loads(capsys.readouterr().out)["status"] == "empty"
    assert main(args) == 0 and calls == [workspace[-1]]


def test_sync_failure_is_distinct_and_private(workspace, capsys, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("SECRET in project file")

    monkeypatch.setattr("engine.__main__.sync_db", broken)
    assert main(workspace + ["connections", "person", "ada", "--json"]) == 2
    out, err = capsys.readouterr()
    assert not out and "sync failed" in err and "SECRET" not in err


def test_text_appearance_year(workspace, capsys):
    assert main(workspace + ["connections", "witness", "iris", "--no-sync"]) == 0
    assert "1880 · a · fern_42" in capsys.readouterr().out


def test_report_navigation(workspace, capsys):
    def run(*cmd):
        assert main(workspace + ["report", *cmd, "--no-sync", "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    for mode, key in [("person", "ada"), ("record", "fern_42")]:
        result = run(mode, key, "--connections")
        assert result[0].pop("next_queries") == [["connections", mode, key, "--json"]]
        assert result == run(mode, key)
    assert all("next_queries" not in row for row in run("record", "fern", "--connections"))
    for line in run("branches", "--connections"):
        for b in line["branches"]:
            assert b["next_queries"] == [["connections", "branch", line["lineage"], b["slug"], "--json"]]
    with closing(db.connect_db(workspace[-1])) as c:
        c.execute("UPDATE person_computed SET is_living=1 WHERE person_id='ada'")
        c.commit()
    assert "next_queries" not in run("person", "ada", "--connections")[0]
    assert "next_queries" not in run("record", "fern_42", "--connections")[0]


def test_backlog_and_handoff(tmp_path, capsys, monkeypatch):
    def no_graph(*args):
        pytest.fail("Backlog hints need only eligible IDs")

    monkeypatch.setattr("engine.core.connection_index.Index._families", no_graph)
    root, path, c = _make_workspace(tmp_path)
    c.close()

    def run(mode, *opts):
        assert main(["--root", str(root), "--db", str(path), "report", mode, "--no-sync", "--json", *opts]) == 0
        report = json.loads(capsys.readouterr().out)
        report.pop("generated_at", None)    # the clock may tick over between two reports
        return report

    handoff = run("handoff", "--connections")
    assert handoff.pop("next_queries") == [["connections", "scan", "--limit", "5", "--json"]]
    assert handoff == run("handoff")
    result = run("backlog", "--connections")
    hints = [q for item in result["items"] for q in item.pop("next_queries", [])]
    assert ["connections", "person", "P_ANC_DEAD", "--json"] in hints
    assert all(q[2] not in ("P_ROOT", "P_ANC_LIVE", "ev_disp") for q in hints)
    assert result == run("backlog")
