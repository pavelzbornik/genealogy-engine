"""relationship retarget and relationship remove fix a relationship that names the wrong person or should not exist."""
from __future__ import annotations

import glob
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.batch import run_manifest
from engine.core.db import default_db_path
from engine.core.edits import remove_relationship, retarget_relationship, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    """Oliver (P_kid) with a mother relationship to the wrong woman (P_mar); the baptism names Ruth (P_ruth)."""
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Ashby", "country": "FR", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_old", "volume_id": "vol_x", "kind": "burial", "date": "1790-01-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "text"}},
        "new_persons": [{"id": "P_kid", "full_name": "Oliver Archer", "sex": "M"},
                        {"id": "P_mar", "full_name": "Martha Fowler", "sex": "F"},
                        {"id": "P_ruth", "full_name": "Ruth Archer", "sex": "F"},
                        {"id": "P_hen", "full_name": "Henry Archer", "sex": "M"},
                        {"id": "P_tom", "full_name": "Tom Fowler", "sex": "M"}],
        "events": [{"id": "ev_old", "kind": "burial", "date": "1790-01-01", "place_id": "pl_x",
                    "participants": [{"person_id": "P_hen", "role": "principal"}]}],
        "relationships": [
            {"id": "rel_mar_kid", "kind": "parent_child", "from_person_id": "P_mar", "to_person_id": "P_kid",
             "role": "mother", "evidence": [{"record_id": None, "confidence": "fam", "note": "migrated"}]},
            {"id": "rel_hen_kid", "kind": "parent_child", "from_person_id": "P_hen", "to_person_id": "P_kid",
             "role": "father"},
        ],
    })
    apply_record_bundle(root, {
        "record": {"id": "rec_bap", "volume_id": "vol_x", "kind": "baptism", "date": "1756-03-01", "title": "R",
                   "summary": "R.", "transcription": {"orig": "Henricus ux. Ruth"}},
        "events": [{"id": "ev_bap", "kind": "baptism", "date": "1756-03-01", "place_id": "pl_x",
                    "participants": [{"person_id": "P_kid", "role": "principal"},
                                     {"person_id": "P_ruth", "role": "mentioned"}]}],
    })
    return root


def _rels(root):
    out = {}
    for path in glob.glob(os.path.join(root, "data", "relationships", "*.json")):
        out.update(read_json(path, {}))
    return out


def _log_rows(root):
    rows = []
    for path in sorted(glob.glob(os.path.join(root, "data", "log", "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return rows


# --- retarget ------------------------------------------------------------------------------------------


def test_retarget_moves_the_parent_and_replaces_the_evidence(tmp_path):
    root = _workspace(tmp_path)
    res = retarget_relationship(root, "rel_mar_kid", from_person="P_ruth", reason="the baptism names Ruth",
                                evidence={"record_id": "rec_bap", "confidence": "doc"})
    assert res["previous"] == {"from_person_id": "P_mar", "to_person_id": "P_kid"}
    rel = _rels(root)["rel_mar_kid"]
    assert rel["from_person_id"] == "P_ruth" and rel["to_person_id"] == "P_kid" and rel["role"] == "mother"
    assert rel["evidence"] == [{"record_id": "rec_bap", "confidence": "doc", "note": ""}]
    row = _log_rows(root)[-1]
    assert row["kind"] == "relationship_correction" and row["record_ids"] == ["rec_bap"]
    assert {p["id"] for p in row["persons"]} == {"P_mar", "P_ruth", "P_kid"}
    assert all(s in row["text"] for s in ("rel_mar_kid", "P_mar", "P_ruth", "the baptism names Ruth", "fam"))
    # the replaced citation goes to the log whole, note included, so its provenance is not lost
    assert '"note": "migrated"' in row["text"]
    assert res["log_id"] == row["id"] and res["warnings"] == []


def test_retarget_without_evidence_keeps_it_and_warns(tmp_path):
    root = _workspace(tmp_path)
    res = retarget_relationship(root, "rel_mar_kid", from_person="P_ruth", reason="x")
    assert _rels(root)["rel_mar_kid"]["evidence"] == [{"record_id": None, "confidence": "fam", "note": "migrated"}]
    assert any("evidence" in w for w in res["warnings"])


def test_retarget_the_child(tmp_path):
    root = _workspace(tmp_path)
    retarget_relationship(root, "rel_hen_kid", to_person="P_ruth", reason="his daughter, not his son")
    assert _rels(root)["rel_hen_kid"]["to_person_id"] == "P_ruth"


@pytest.mark.parametrize("kwargs, needle", [
    ({"from_person": "P_ruth", "reason": ""}, "--reason"),
    ({"reason": "x"}, "--from or --to"),
    ({"from_person": "P_nobody", "reason": "x"}, "Unknown person"),
    ({"from_person": "P_mar", "reason": "x"}, "already"),
    ({"from_person": "P_kid", "reason": "x"}, "itself"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": "rec_none", "confidence": "doc"}},
     "Unknown record"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": "rec_bap", "confidence": "sure"}},
     "confidence"),
    ({"from_person": "P_tom", "reason": "x"}, "sex"),  # a man as mother: the reasoner refuses it
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"confidence": "doc"}}, "record_id"),
    ({"from_person": "P_ruth", "reason": "x", "evidence": {"record_id": " ", "confidence": "doc"}}, "record_id"),
])
def test_retarget_rejects_bad_requests(tmp_path, kwargs, needle):
    root = _workspace(tmp_path)
    before, rows = _rels(root), len(_log_rows(root))
    with pytest.raises(ValueError, match=needle):
        retarget_relationship(root, "rel_mar_kid", **kwargs)
    assert _rels(root) == before and len(_log_rows(root)) == rows


def test_retarget_refuses_a_duplicate_and_an_unknown_relationship(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="rel_hen_kid"):
        retarget_relationship(root, "rel_mar_kid", from_person="P_hen", reason="x")
    with pytest.raises(ValueError, match="Unknown relationship"):
        retarget_relationship(root, "rel_none", from_person="P_ruth", reason="x")


def test_migrated_null_proof_does_not_block_edits(tmp_path, capsys):
    root = _workspace(tmp_path)
    path = CanonicalStore(root).relationship_shard_path("rel_mar_kid")
    rows = read_json(path)
    rows["rel_mar_kid"]["proof"] = None
    write_json_atomic(path, rows)
    retarget_relationship(root, "rel_mar_kid", from_person="P_ruth", reason="the baptism names Ruth")
    rel = _rels(root)["rel_mar_kid"]
    assert rel["from_person_id"] == "P_ruth" and rel["proof"] is None and "proof" in rel
    _relationship(root, capsys, "update", "rel_mar_kid", '{"notes":"checked"}', "--reason", "test")
    assert _rels(root)["rel_mar_kid"] == dict(rel, notes="checked")
    _relationship(root, capsys, "update", "rel_mar_kid", '{"proof":"text"}', "--reason", "test",
                  error="proof must be an object")


# --- remove --------------------------------------------------------------------------------------------


def test_remove_drops_the_relationship_and_logs_why(tmp_path):
    root = _workspace(tmp_path)
    res = remove_relationship(root, "rel_mar_kid", reason="no source names her as his mother")
    assert res["removed"]["from_person_id"] == "P_mar" and "rel_mar_kid" not in _rels(root)
    assert "rel_hen_kid" in _rels(root)
    row = _log_rows(root)[-1]
    assert row["kind"] == "relationship_correction" and {p["id"] for p in row["persons"]} == {"P_mar", "P_kid"}
    assert "rel_mar_kid" in row["text"] and "no source names her" in row["text"]


def test_remove_deletes_a_shard_left_empty(tmp_path):
    root = _workspace(tmp_path)
    remove_relationship(root, "rel_mar_kid", reason="x")
    remove_relationship(root, "rel_hen_kid", reason="x")
    assert all(read_json(p, {}) for p in glob.glob(os.path.join(root, "data", "relationships", "*.json")))


@pytest.mark.parametrize("rel_id, reason, needle", [
    ("rel_mar_kid", " ", "--reason"),
    ("rel_none", "x", "Unknown relationship"),
])
def test_remove_rejects_bad_requests(tmp_path, rel_id, reason, needle):
    root = _workspace(tmp_path)
    before = _rels(root)
    with pytest.raises(ValueError, match=needle):
        remove_relationship(root, rel_id, reason=reason)
    assert _rels(root) == before


# --- CLI and batch -------------------------------------------------------------------------------------


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "relationship", "retarget", "rel_mar_kid", "--from", "P_ruth",
                 "--evidence", "rec_bap", "--confidence", "doc", "--reason", "baptism"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "rel_mar_kid"
    assert _rels(root)["rel_mar_kid"]["evidence"][0]["record_id"] == "rec_bap"
    assert main(["--root", root, "relationship", "retarget", "rel_mar_kid", "--from", "P_ruth",
                 "--evidence", "rec_bap", "--reason", "x"]) == 2
    assert "--confidence" in capsys.readouterr().err
    assert main(["--root", root, "relationship", "remove", "rel_hen_kid"]) == 2
    assert "--reason" in capsys.readouterr().err
    assert main(["--root", root, "relationship", "remove", "rel_hen_kid", "--reason", "x"]) == 0
    capsys.readouterr()
    assert "rel_hen_kid" not in _rels(root)

    root = _workspace(tmp_path / "b")
    res = run_manifest(root, {"steps": [
        {"op": "relationship retarget", "rel_id": "rel_mar_kid", "from_person_id": "P_ruth", "reason": "baptism",
         "evidence": {"record_id": "rec_bap", "confidence": "doc"}},
        {"op": "relationship remove", "rel_id": "rel_hen_kid", "reason": "x"},
    ]})
    assert res["ok"], res
    assert _rels(root)["rel_mar_kid"]["from_person_id"] == "P_ruth" and "rel_hen_kid" not in _rels(root)


def _relationship(root, capsys, *args, error=None):
    code = main(["--root", root, "relationship", *args])
    output = capsys.readouterr()
    if error:
        assert code == 2 and error in output.err, output
    else:
        assert code == 0, output.err
        return json.loads(output.out)


def _data(root):
    return {p: p.read_bytes() for p in (Path(root) / "data").rglob("*") if p.is_file()}


def _couple():
    return {"id": "rel_pair", "kind": "couple", "role": "marriage", "from_person_id": "P_mar",
            "to_person_id": "P_tom", "notes": "private text", "proof": {"summary": "private text"},
            "evidence": [{"record_id": "rec_old", "confidence": "prob"}]}


def test_relationship_roundtrip(tmp_path, capsys):
    root = _workspace(tmp_path)
    entry = _couple()
    before = _data(root)
    preview = _relationship(root, capsys, "add", json.dumps(entry), "--dry-run")
    assert preview["id"] == "rel_pair" and _data(root) == before
    _relationship(root, capsys, "add", json.dumps(entry))
    assert _relationship(root, capsys, "show", "rel_pair") == dict(entry, status="accepted")
    for status in ("disputed", "superseded"):
        patch = {"status": status, "role": "unmarried", "notes": None}
        args = ["update", "rel_pair", json.dumps(patch), "--reason", "new reading"]
        before = _data(root)
        preview = _relationship(root, capsys, *args, "--dry-run")
        assert "status" in preview["changed"] and _data(root) == before
        result = _relationship(root, capsys, *args)
        assert "sync" in result
        rel = _relationship(root, capsys, "show", "rel_pair")
        assert rel == dict({k: v for k, v in entry.items() if k != "notes"}, role="unmarried", status=status)
        assert "new reading" in _log_rows(root)[-1]["text"]
        assert "private text" not in _log_rows(root)[-1]["text"]


def test_relationship_refusals(tmp_path, capsys):
    root = _workspace(tmp_path)
    before = _data(root)
    for fields, error in [
        ({"id": "rel_mar_kid"}, "already"), ({"id": "../"}, "ASCII"),
        ({"to_person_id": "P_mar"}, "itself"), ({"to_person_id": "unknown"}, "Unknown person"),
        ({"kind": "parent_child", "role": "father"}, "sex"),
        ({"kind": "parent_child", "role": "mother", "to_person_id": "P_kid"}, "rel_mar_kid"),
        ({"evidence": []}, "evidence"), ({"evidence": [{"record_id": "bad", "confidence": "doc"}]}, "Unknown record"),
        ({"role": "father"}, "role"), ({"status": "ok"}, "status"), ({"extra": 1}, "Unknown"),
    ]:
        _relationship(root, capsys, "add", json.dumps(dict(_couple(), **fields)), error=error)
    for patch, error in [({"from_person_id": "P_tom"}, "Unknown"), ({"evidence": []}, "Unknown"),
                         ({"notes": 1}, "notes"), ({"role": None}, "role"), ({"role": "father"}, "sex")]:
        _relationship(root, capsys, "update", "rel_mar_kid", json.dumps(patch), "--reason", "test", error=error)
    _relationship(root, capsys, "update", "rel_mar_kid", '{"status":"disputed"}', error="--reason")
    assert _data(root) == before
    (Path(root) / "data/relationships/extra.json").write_text(json.dumps(_rels(root)), encoding="utf-8")
    _relationship(root, capsys, "show", "rel_mar_kid", error="Ambiguous")
    _relationship(root, capsys, "remove", "rel_mar_kid", "--reason", "mistake", error="Ambiguous")


def test_relationship_citation_isolation(tmp_path, capsys):
    root = _workspace(tmp_path)
    rel_id = "rel_hen_kid"
    first = _rels(root)[rel_id]["evidence"][0]
    entry = {"record_id": "rec_bap", "confidence": "prob", "note": "private text"}
    _relationship(root, capsys, "add-evidence", rel_id, json.dumps(entry))
    assert _rels(root)[rel_id]["evidence"] == [first, entry]
    for patch in ({"confidence": "doc"}, {"note": "revision"}, {"note": None}):
        args = ["add-evidence", rel_id, json.dumps(dict(patch, record_id="rec_bap", replace=True)),
                "--reason", "checked scan"]
        before = _data(root)
        preview = _relationship(root, capsys, *args, "--dry-run")
        assert "rec_bap" in preview["record_ids"] and before == _data(root)
        result = _relationship(root, capsys, *args)
        assert "sync" in result and "private text" not in _log_rows(root)[-1]["text"]
        entry.update(patch)
        if entry["note"] is None:
            del entry["note"]
        assert _rels(root)[rel_id]["evidence"] == [first, entry]
        with sqlite3.connect(default_db_path(root)) as con:
            row = con.execute("SELECT confidence, note FROM relationship_evidence WHERE relationship_id=? "
                              "AND record_id=?", (rel_id, "rec_bap")).fetchone()
            assert row == (entry["confidence"], entry.get("note", ""))
    args = ["remove-evidence", rel_id, "rec_bap", "--reason", "wrong family"]
    before = _data(root)
    preview = _relationship(root, capsys, *args, "--dry-run")
    assert "rec_bap" in preview["record_ids"] and before == _data(root)
    _relationship(root, capsys, *args)
    assert _rels(root)[rel_id]["evidence"] == [first]
    assert all(value in _log_rows(root)[-1]["text"] for value in ("rec_bap", "wrong family"))


def test_relationship_evidence_refusals(tmp_path, capsys):
    root = _workspace(tmp_path)
    before = _data(root)
    citation = {"record_id": "rec_old", "confidence": "doc"}
    for patch, error in [({}, "already"), ({"record_id": "missing"}, "Unknown record"),
                         ({"replace": "yes"}, "replace"), ({"replace": True, "confidence": "bad"}, "confidence"),
                         ({"replace": True, "note": []}, "note"), ({"extra": 1}, "evidence"),
                         ({"replace": True, "record_id": "rec_bap"}, "does not cite")]:
        _relationship(root, capsys, "add-evidence", "rel_hen_kid", json.dumps(dict(citation, **patch)),
                      "--reason", "test", error=error)
    _relationship(root, capsys, "add-evidence", "rel_hen_kid", json.dumps(dict(citation, replace=True)),
                  error="--reason")
    for flags in ([], ["--dry-run"]):
        _relationship(root, capsys, "remove-evidence", "rel_hen_kid", "rec_old", "--reason", "x", *flags,
                      error="last")
    _relationship(root, capsys, "remove-evidence", "rel_hen_kid", "rec_bap", "--reason", "x", error="does not cite")
    assert _data(root) == before


def test_relationship_destructive_previews(tmp_path, capsys):
    root = _workspace(tmp_path)
    before = _data(root)
    for args in (["retarget", "rel_mar_kid", "--from", "P_ruth"], ["remove", "rel_mar_kid"]):
        preview = _relationship(root, capsys, *args, "--dry-run", "--reason", "mistake")
        assert preview["dry_run"] and "P_mar" in preview["person_ids"]
        assert any(p.startswith("data/relationships/") for p in preview["files"])
        assert any(p.startswith("data/log/") for p in preview["files"])
    assert _data(root) == before
    (Path(root) / "data/exceptions.json").write_text('[{"entity_ids":["rel_mar_kid"]}]', encoding="utf-8")
    before = _data(root)
    for flags in ([], ["--dry-run"]):
        _relationship(root, capsys, "remove", "rel_mar_kid", "--reason", "x", *flags, error="exceptions.json")
    assert _data(root) == before


def test_relationship_proof_and_cycle(tmp_path, capsys):
    root = _workspace(tmp_path)
    entry = dict(_couple(), kind="parent_child", role="mother")
    _relationship(root, capsys, "add", json.dumps(entry))
    _relationship(root, capsys, "update", "rel_pair", '{"proof":{"detail":"new"}}', "--reason", "more evidence")
    assert _rels(root)["rel_pair"]["proof"] == {"summary": "private text", "detail": "new"}
    link = dict(entry, id="rel_tom", from_person_id="P_tom", to_person_id="P_hen", role="father")
    _relationship(root, capsys, "add", json.dumps(link))
    before = _data(root)
    cycle = dict(link, id="rel_cycle", from_person_id="P_hen", to_person_id="P_mar")
    _relationship(root, capsys, "add", json.dumps(cycle), "--allow-soft", error="cycle")
    assert _data(root) == before
