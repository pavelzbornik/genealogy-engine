"""Mark a parent the records never name (illegitimate child, foundling) so the slot reads as a dead end."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.audit import run_audit
from engine.core.db import connect_db, default_db_path
from engine.core.edits import set_unnamed_parent, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="en", root_name="Ann Brook",
                   root_sex="F", root_birth_year=1950)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "PA", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "Elmford", "country": "GB", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {"id": "rec_b", "volume_id": "vol_x", "kind": "baptism", "date": "1871-04-02",
                   "title": "Baptism", "summary": "Mary, daughter of Jane Hill.", "transcription": {"orig": "Mary Hill"}},
        "new_persons": [{"id": "I2", "full_name": "Mary Hill", "sex": "F"},
                        {"id": "I3", "full_name": "Jane Hill", "sex": "F"},
                        {"id": "I4", "full_name": "Tom Reed", "sex": "M"}],
        "events": [{"id": "ev_b", "kind": "baptism", "date": "1871-04-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "principal"}, {"person_id": "I3", "role": "mother"}]}],
        "relationships": [{"id": "rel_m", "kind": "parent_child", "from_person_id": "I3", "to_person_id": "I2",
                           "role": "mother", "evidence": [{"record_id": "rec_b", "confidence": "doc"}]}],
    })
    return root


def _person(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid]


def test_set_replace_and_clear(tmp_path):
    root = _workspace(tmp_path)
    res = set_unnamed_parent(root, "I2", "father", record_id="rec_b", note="Mother only.")
    assert res["unnamed_parent"] == {"record_id": "rec_b", "note": "Mother only."}
    assert res["previous"] is None
    assert _person(root, "I2")["unnamed_parents"] == {"father": {"record_id": "rec_b", "note": "Mother only."}}

    res = set_unnamed_parent(root, "I2", "father", record_id="rec_b", public=True)
    assert res["previous"] == {"record_id": "rec_b", "note": "Mother only."}
    assert _person(root, "I2")["unnamed_parents"]["father"] == {"record_id": "rec_b", "public": True}

    con = connect_db(default_db_path(root))
    extra = json.loads(con.execute("SELECT extra_json FROM persons WHERE id='I2'").fetchone()[0])
    assert extra["unnamed_parents"]["father"]["record_id"] == "rec_b"

    res = set_unnamed_parent(root, "I2", "father", clear=True)
    assert res["unnamed_parent"] is None
    assert "unnamed_parents" not in _person(root, "I2")


def test_refuses_when_that_parent_is_linked(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="rel_m"):
        set_unnamed_parent(root, "I2", "mother", record_id="rec_b")


def test_refuses_unknown_record_person_and_role(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown record"):
        set_unnamed_parent(root, "I2", "father", record_id="rec_nope")
    with pytest.raises(ValueError, match="Unknown person"):
        set_unnamed_parent(root, "I99", "father", record_id="rec_b")
    with pytest.raises(ValueError, match="father or mother"):
        set_unnamed_parent(root, "I2", "uncle", record_id="rec_b")
    with pytest.raises(ValueError, match="record"):
        set_unnamed_parent(root, "I2", "father")


def test_audit_warns_when_flag_and_relationship_disagree(tmp_path):
    root = _workspace(tmp_path)
    set_unnamed_parent(root, "I2", "father", record_id="rec_b")
    con = connect_db(default_db_path(root))
    codes = [f["code"] for f in run_audit(con, root, sections=["graph"])["findings"]]
    assert "unnamed_parent_conflict" not in codes

    apply_record_bundle(root, {
        "record": {"id": "rec_l", "volume_id": "vol_x", "kind": "legitimation", "date": "1875-06-01",
                   "title": "Legitimation", "summary": "Tom Reed acknowledges Mary.", "transcription": {"orig": "Tom Reed"}},
        "events": [{"id": "ev_l", "kind": "legitimation", "date": "1875-06-01", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "principal"}, {"person_id": "I4", "role": "father"}]}],
        "relationships": [{"id": "rel_f", "kind": "parent_child", "from_person_id": "I4", "to_person_id": "I2",
                           "role": "father", "evidence": [{"record_id": "rec_l", "confidence": "doc"}]}],
    })
    con = connect_db(default_db_path(root))
    hits = [f for f in run_audit(con, root, sections=["graph"])["findings"] if f["code"] == "unnamed_parent_conflict"]
    assert len(hits) == 1
    assert hits[0]["entity_ids"] == ["I2", "rel_f"]
    assert "--clear" in hits[0]["message"]


def test_cli(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "unnamed-parent", "I2", "father", "--record", "rec_b",
                 "--note", "No father in the register."]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["unnamed_parent"]["note"] == "No father in the register."
    assert main(["--root", root, "person", "unnamed-parent", "I2", "father", "--clear"]) == 0
    assert "unnamed_parents" not in _person(root, "I2")
    assert main(["--root", root, "person", "unnamed-parent", "I2", "father"]) != 0


def test_record_removal_is_blocked_by_a_mark_and_cascade_clears_it(tmp_path):
    from engine.core.edits import remove_record
    root = _workspace(tmp_path)
    apply_record_bundle(root, {
        "record": {"id": "rec_n", "volume_id": "vol_x", "kind": "baptism", "date": "1871-04-02",
                   "title": "Copy", "summary": "Second copy of the baptism.", "transcription": {"orig": "Mary Hill"}},
        "events": [{"id": "ev_n", "kind": "baptism", "date": "1871-04-02", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "principal"}]}],
    })
    set_unnamed_parent(root, "I2", "father", record_id="rec_n")
    with pytest.raises(ValueError, match="unnamed father of I2 cites it"):
        remove_record(root, "rec_n")
    assert _person(root, "I2")["unnamed_parents"]["father"]["record_id"] == "rec_n"

    res = remove_record(root, "rec_n", cascade=True)
    assert res["cleared_unnamed_parents"] == ["I2"]
    assert "unnamed_parents" not in _person(root, "I2")
