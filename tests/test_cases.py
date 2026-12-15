"""Tests for homonymous-couple disambiguation BFS cases (ported from rodokmen-skill #126)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.cases import (  # noqa: E402
    add_candidate,
    add_record,
    add_task,
    case_overlap,
    case_status,
    complete_task,
    create_case,
    list_cases,
)
from engine.core.scaffold import init_workspace  # noqa: E402


def _ws(tmp_path: Path) -> str:
    ws = tmp_path / "fam"
    init_workspace(str(ws), project_id="fam", name="Fam", locale="cs", root_name="Jan Novák", root_sex="M")
    return str(ws)


def test_case_bfs_workflow_and_overlap_scoring(tmp_path: Path):
    ws = _ws(tmp_path)
    create_case(ws, "vaclav_novak_1780", subject="Václav Novák & Kateřina (Horní Lhota)", notes="Two couples with same names")
    assert "vaclav_novak_1780" in list_cases(ws)

    # Anchor record for our known ancestor
    add_record(
        ws, "vaclav_novak_1780", target="anchor", record_id="rec_a1",
        summary="Birth of Josef Novák 1785",
        houses=["Horní Lhota čp. 14"],
        people=[
            {"name": "Matěj Dvořák", "role": "godparent"},
            {"name": "Anna Svobodová", "role": "godparent"},
        ],
    )

    add_candidate(ws, "vaclav_novak_1780", "cand_1", label="Václav Novák (sedlák čp. 14) + Kateřina")
    add_candidate(ws, "vaclav_novak_1780", "cand_2", label="Václav Novák (podruh čp. 32) + Kateřina")

    # Add layer-1 and layer-2 tasks for both candidates
    t1 = add_task(ws, "vaclav_novak_1780", "cand_1", layer=1, description="Find marriage of cand_1")
    t2 = add_task(ws, "vaclav_novak_1780", "cand_2", layer=1, description="Find marriage of cand_2")
    add_task(ws, "vaclav_novak_1780", "cand_1", layer=2, description="List siblings & godparents of cand_1")

    st = case_status(ws, "vaclav_novak_1780")
    assert st["current_layer"] == 1
    assert len(st["next_tasks"]) == 2

    complete_task(ws, "vaclav_novak_1780", t1["id"], outcome="Found marriage 1781 at čp. 14")
    complete_task(ws, "vaclav_novak_1780", t2["id"], outcome="Found marriage 1782 at čp. 32")

    st2 = case_status(ws, "vaclav_novak_1780")
    assert st2["current_layer"] == 2
    assert len(st2["next_tasks"]) == 1

    # Add candidate records and score overlap against anchors
    add_record(
        ws, "vaclav_novak_1780", target="cand_1", record_id="rec_c1",
        summary="Marriage 1781",
        houses=["Horní Lhota čp. 14"],
        people=[{"name": "Matěj Dvořák", "role": "witness"}],
    )
    add_record(
        ws, "vaclav_novak_1780", target="cand_2", record_id="rec_c2",
        summary="Marriage 1782",
        houses=["Horní Lhota čp. 32"],
        people=[{"name": "František Král", "role": "witness"}],
    )

    ov = case_overlap(ws, "vaclav_novak_1780")
    assert ov["candidates"]["cand_1"]["shared_houses"] == ["horni lhota cp. 14"]
    assert ov["candidates"]["cand_1"]["shared_people"] == ["matej dvorak"]
    assert ov["candidates"]["cand_1"]["score"] > ov["candidates"]["cand_2"]["score"]

    # Exclude cand_2 and confirm cand_1
    add_candidate(ws, "vaclav_novak_1780", "cand_2", status="excluded", reason="Wrong house and no shared witnesses")
    add_candidate(ws, "vaclav_novak_1780", "cand_1", status="confirmed", reason="Matches house čp. 14 and witness Matěj Dvořák")
    st3 = case_status(ws, "vaclav_novak_1780")
    assert st3["candidates"]["cand_1"]["status"] == "confirmed"
    assert st3["candidates"]["cand_2"]["status"] == "excluded"


def test_case_cli_roundtrip(tmp_path: Path):
    ws = _ws(tmp_path)

    def run_cli(*args):
        res = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "engine", "--root", ws, "case", *args],
            capture_output=True, encoding="utf-8", cwd=str(ROOT), timeout=30,
        )
        assert res.returncode == 0, res.stderr
        return json.loads(res.stdout)

    created = run_cli("new", "case_01", "--subject", "Jan & Marie")
    assert created["id"] == "case_01"
    run_cli("candidate", "case_01", "c1", "--label", "Jan (čp. 5)")
    run_cli("task", "case_01", "c1", "--layer", "1", "--desc", "Check marriage")
    st = run_cli("status", "case_01")
    assert st["current_layer"] == 1
    assert len(st["next_tasks"]) == 1
    listed = run_cli("list")
    assert "case_01" in listed["cases"]


def _cli(ws, capsys):
    from engine.__main__ import main

    def run(command, *args, error=None):
        code = main(["--root", ws, "case", command, "pair", *args])
        out, err = capsys.readouterr()
        if error:
            assert code == 2 and error in err, (code, out, err)
        else:
            assert code == 0, err
            return json.loads(out)

    return run


def test_case_lifecycle(tmp_path, capsys):
    ws = _ws(tmp_path)
    run = _cli(ws, capsys)
    run("new", "--subject", "Two couples", "--notes", "Check houses")
    path = Path(ws, "data/research/cases/pair.json")
    before = path.read_bytes()
    run("update", '{"subject":" "}', error="subject")
    run("update", '{"notes":null,"id":"other"}', error="id")
    preview = run("remove", "--dry-run")
    assert not preview["blockers"] and preview["file"].endswith("pair.json")
    assert path.read_bytes() == before
    run("update", '{"subject":"Same surname"}')
    assert run("show")["notes"] == "Check houses"
    run("update", '{"notes":null}')
    assert "notes" not in run("show")
    run("candidate", "east", "--label", "Mill")
    run("candidate", "east", "--status", "excluded", "--reason", "Wrong house")
    run("archive")
    case = run("show")
    assert case["archived"] and case["subject"] == "Same surname"
    assert case["candidates"]["east"]["label"] == "Mill"
    assert case["candidates"]["east"]["reason"] == "Wrong house"
    assert "east" in str(run("remove", "--dry-run")["blockers"])
    run("remove", error="east")
    run("reopen")
    assert not run("status")["archived"]
    run("remove-candidate", "east", "--dry-run")
    run("remove-candidate", "east")
    run("remove")
    assert not path.exists()


def test_detach_legacy_duplicate(tmp_path, capsys):
    ws = _ws(tmp_path)
    run = _cli(ws, capsys)
    source = Path(ws, "data/records/book.json")
    source.parent.mkdir(exist_ok=True)
    original = b'{"r1":{"id":"r1","summary":"Source text"}}'
    source.write_bytes(original)
    run("new", "--subject", "Same names")
    run("candidate", "west")
    run("record", "anchor", "r1", "--summary", "Original")
    run("record", "west", "r1", "--house", "7")
    path = Path(ws, "data/research/cases/pair.json")
    data = run("show")
    records = data["candidates"]["west"]["records"]
    records.append(dict(records[0], summary="Other"))
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    run("record", "anchor", "r1", error="Duplicate")
    run("record", "west", "r1", error="Duplicate")
    run("remove-candidate", "west", error="r1")
    run("detach", "west", "r1", error="occurrence")
    run("update-record", "west", "r1", '{}', error="occurrence")
    run("detach", "west", "r1", "--occurrence", "0", error="occurrence")
    run("update-record", "anchor", "r1", '{"people":[{}]}', error="people")
    assert path.read_bytes() == before
    run("update-record", "west", "r1", '{"summary":"Corrected","houses":null}', "--occurrence", "2")
    edited = run("show")["candidates"]["west"]["records"]
    assert edited == [records[0], {"summary": "Corrected", "record_id": "r1", "people": []}]
    assert run("detach", "west", "r1", "--occurrence", "1", "--dry-run")["record_id"] == "r1"
    run("detach", "west", "r1", "--occurrence", "1")
    assert run("show")["candidates"]["west"]["records"] == edited[1:]
    run("detach", "west", "r1")
    run("remove-candidate", "west")
    run("remove", error="r1")
    assert run("show")["anchors"] == data["anchors"]
    assert source.read_bytes() == original


def test_task_ids_after_removal(tmp_path, capsys):
    ws = _ws(tmp_path)
    run = _cli(ws, capsys)
    run("new", "--subject", "Same names")
    run("candidate", "west")
    run("candidate", "east")
    for layer in ("1", "2", "3"):
        run("task", "west", "--layer", layer, "--desc", "Check sources")
    run("remove-task", "t3", "--dry-run")
    assert run("status")["total_tasks"] == 3
    run("remove-task", "t3")
    run("remove-task", "t1")
    assert run("task", "east", "--layer", "3", "--desc", "Parents")["id"] == "t4"
    assert [t["id"] for t in run("show")["tasks"]] == ["t2", "t4"]
    run("update-task", "t2", '{"layer":true}', error="layer")
    run("update-task", "t2", '{"candidate_id":"absent"}', error="candidate")
    run("update-task", "t2", '{"layer":1,"description":"Find marriage","candidate_id":"east"}')
    run("remove-candidate", "west")
    run("done", "t2", "--outcome", "Found")
    assert run("status")["current_layer"] == 3
    run("remove-candidate", "east", error="t2")
    run("reopen-task", "t2")
    task = run("status")["next_tasks"][0]
    assert task["id"] == "t2" and task["outcome"] == "Found" and task["description"] == "Find marriage"
    run("archive")
    assert run("status")["current_layer"] is None
    run("reopen")
    assert run("status")["current_layer"] == 1
    run("done", "t2")
    assert run("show")["tasks"][0]["outcome"] == "Found"
    run("update-task", "t2", '{"outcome":null}')
    assert "outcome" not in run("show")["tasks"][0]
    path = Path(ws, "data/research/cases/pair.json")
    data = run("show")
    data["tasks"].append(data["tasks"][0])
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    run("done", "t2", error="Ambiguous")
    run("remove-task", "t2", error="Ambiguous")
    assert path.read_bytes() == before
