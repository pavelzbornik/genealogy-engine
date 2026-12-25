"""Mark a person living or dead by hand when no dates support the computed rule."""
from __future__ import annotations

import datetime
import json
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
from engine.core.edits import set_person_living, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    # A census without ages gives no birth year. In 1880 it says I2 was born before the cutoff.
    apply_record_bundle(root, {
        "record": {"id": "rec_c", "volume_id": "vol_x", "kind": "census", "date": "1880-01-21",
                   "title": "Recensement", "summary": "Ménage Dupont.", "transcription": {"orig": "Dupont"}},
        "new_persons": [{"id": "I2", "full_name": "Lucie Dupont", "sex": "F"}],
        "events": [{"id": "ev_c", "kind": "census", "date": "1880-01-21", "place_id": "pl_x",
                    "participants": [{"person_id": "I2", "role": "resident"}]}],
    })
    return root


def _override(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid].get("living_override")


def _is_living(root, pid):
    con = sqlite3.connect(default_db_path(root))
    try:
        return con.execute("SELECT is_living FROM person_computed WHERE person_id=?", (pid,)).fetchone()[0]
    finally:
        con.close()


def test_long_ago_undated_person_counts_as_dead_until_marked_living(tmp_path):
    root = _workspace(tmp_path)
    assert _is_living(root, "I2") == 0
    res = set_person_living(root, "I2", True)
    assert res["living_override"] is True and res["previous"] is None
    assert _override(root, "I2") is True
    assert _is_living(root, "I2") == 1


def test_false_and_auto(tmp_path):
    root = _workspace(tmp_path)
    set_person_living(root, "I2", True)
    res = set_person_living(root, "I2", False)
    assert res["previous"] is True and _override(root, "I2") is False
    assert _is_living(root, "I2") == 0
    res = set_person_living(root, "I2", None)
    assert res["previous"] is False and res["living_override"] is None
    assert _override(root, "I2") is None
    assert _is_living(root, "I2") == 0


def test_rejects_unknown_person_and_bad_value(tmp_path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="Unknown person"):
        set_person_living(root, "NOBODY", True)
    with pytest.raises(ValueError, match="true, false or null"):
        set_person_living(root, "I2", "yes")
    for number in (0, 1, 1.0):
        with pytest.raises(ValueError, match="true, false or null"):
            set_person_living(root, "I2", number)
    assert _override(root, "I2") is None


def test_cli_and_batch(tmp_path, capsys):
    root = _workspace(tmp_path)
    assert main(["--root", root, "person", "living", "I2", "true"]) == 0
    assert json.loads(capsys.readouterr().out)["living_override"] is True
    assert _is_living(root, "I2") == 1
    assert main(["--root", root, "person", "living", "I2", "auto"]) == 0
    assert json.loads(capsys.readouterr().out)["living_override"] is None
    assert _override(root, "I2") is None
    res = run_manifest(root, {"steps": [{"op": "person living", "person_id": "I2", "living": False}]})
    assert res["ok"] is True, res
    assert _override(root, "I2") is False


YEAR = datetime.date.today().year


def _family(tmp_path, people=(), relationships=(), events=(), policy=None):
    """The base workspace plus undated people, links given as (kind, from, to, role) and events as
    (kind, year, person, role, and anyone the record only mentions)."""
    root = _workspace(tmp_path)
    if policy:
        path = Path(root) / "project.json"
        project = json.loads(path.read_text(encoding="utf-8"))
        project.setdefault("living_policy", {}).update(policy)
        path.write_text(json.dumps(project), encoding="utf-8")
    apply_record_bundle(root, {
        "record": {"id": "rec_f", "volume_id": "vol_x", "kind": "other", "date": "2021-01-22", "title": "Famille",
                   "summary": "Famille.", "transcription": {"orig": "Famille"}},
        "new_persons": [{"id": pid, "full_name": f"{pid} Dupont", "sex": sex} for pid, sex in people],
        "relationships": [{"id": f"rel_{a}_{b}", "kind": kind, "from_person_id": a, "to_person_id": b, "role": role}
                          for kind, a, b, role in relationships],
        "events": [{"id": f"ev_{n}", "kind": kind, "date": year if isinstance(year, dict) else str(year), "place_id": "pl_x",
                    "participants": [{"person_id": pid, "role": role},
                                    *({"person_id": other, "role": "mentioned"} for other in mentioned)]}
                   for n, (kind, year, pid, role, *mentioned) in enumerate(events)],
    })
    return root


def test_undated_child_of_a_recent_mother_is_living(tmp_path):
    root = _family(tmp_path, [("MUM", "F"), ("KID", "M")], [("parent_child", "MUM", "KID", "mother")],
                   [("birth", YEAR - 60, "MUM", "principal")])
    assert _is_living(root, "KID") == 1


def test_undated_child_of_a_distant_mother_is_dead(tmp_path):
    root = _family(tmp_path, [("MUM", "F"), ("KID", "M")], [("parent_child", "MUM", "KID", "mother")],
                   [("birth", YEAR - 200, "MUM", "principal")])
    assert _is_living(root, "KID") == 0


def test_undated_mother_and_grandmother_of_a_recent_child_are_living(tmp_path):
    root = _family(tmp_path, [("GRAN", "F"), ("MUM", "F"), ("KID", "M")],
                   [("parent_child", "GRAN", "MUM", "mother"), ("parent_child", "MUM", "KID", "mother")],
                   [("birth", YEAR - 20, "KID", "principal")])
    assert (_is_living(root, "MUM"), _is_living(root, "GRAN")) == (1, 1)


def test_undated_partner_follows_the_partner(tmp_path):
    root = _family(tmp_path, [("A", "F"), ("B", "M"), ("C", "F"), ("D", "M")],
                   [("couple", "A", "B", "partner"), ("couple", "C", "D", "partner")],
                   [("birth", YEAR - 60, "A", "principal"), ("birth", YEAR - 160, "C", "principal")])
    assert (_is_living(root, "B"), _is_living(root, "D")) == (1, 0)


def test_undated_person_in_a_recent_record_is_living(tmp_path):
    root = _family(tmp_path, [(p, "F") for p in ("A", "B", "C", "NEW", "OLD")], events=[
        ("residence", YEAR - 5, "A", "principal"), ("residence", YEAR - 5, "NEW", "principal", "B"),
        ("residence", YEAR - 150, "OLD", "principal", "C")])
    assert [_is_living(root, p) for p in "ABC"] == [1, 1, 0]


def test_a_birth_known_only_as_after_a_recent_year_reaches_the_relatives(tmp_path):
    after = {"year": YEAR - 60, "precision": "after"}
    root = _family(tmp_path, [("MUM", "F"), ("KID", "F"), ("MATE", "M")],
                   [("parent_child", "MUM", "KID", "mother"), ("couple", "KID", "MATE", "partner")],
                   [("birth", after, "MUM", "principal")])
    assert [_is_living(root, p) for p in ("KID", "MATE")] == [1, 1]


def test_the_deduction_passes_down_and_across_undated_people(tmp_path):
    root = _family(tmp_path, [("NEW", "F"), ("DAD", "M"), ("WIFE", "F"), ("KID", "F"), ("GRANDKID", "M"),
                              ("A", "F"), ("B", "M"), ("STEP", "M"), ("ADOPTED", "F")],
                   [("couple", "DAD", "WIFE", "partner"), ("parent_child", "DAD", "KID", "father"),
                    ("parent_child", "KID", "GRANDKID", "mother"), ("couple", "A", "B", "partner"),
                    ("parent_child", "B", "STEP", "father"), ("parent_child", "A", "ADOPTED", "adoptive_mother")],
                   [("residence", YEAR - 30, "NEW", "principal", "DAD"), ("birth", YEAR - 60, "A", "principal")])
    assert [_is_living(root, p) for p in ("DAD", "WIFE", "KID", "GRANDKID")] == [1, 1, 1, 1]
    assert [_is_living(root, p) for p in ("B", "STEP", "ADOPTED")] == [1, 1, 1]


def test_a_dead_partner_still_places_the_other_one(tmp_path):
    root = _family(tmp_path, [("A", "F"), ("B", "M")], [("couple", "A", "B", "partner")],
                   [("birth", YEAR - 60, "A", "principal"), ("death", YEAR - 5, "A", "principal")])
    assert (_is_living(root, "A"), _is_living(root, "B")) == (0, 1)


def test_a_new_link_alone_refreshes_the_visitor_search(tmp_path):
    """is_living decides what the search may show, and a relationship can change it."""
    from engine.core import db

    root = _family(tmp_path, [("MUM", "F"), ("KID", "M")], events=[("birth", YEAR - 60, "MUM", "principal")])
    path = Path(root) / "data" / "relationships" / "zz.json"
    path.write_text(json.dumps({"rel_new": {
        "id": "rel_new", "kind": "parent_child", "from_person_id": "MUM", "to_person_id": "KID", "role": "mother",
        "status": "accepted", "evidence": []}}), encoding="utf-8")
    con = sqlite3.connect(default_db_path(root))
    con.execute("DELETE FROM visitor_fts")
    con.commit()
    con.close()
    db.sync_db(root)
    assert _is_living(root, "KID") == 1
    con = sqlite3.connect(default_db_path(root))
    try:
        assert con.execute("SELECT count(*) FROM visitor_fts WHERE entity_type='record'").fetchone()[0] > 0
    finally:
        con.close()


def test_a_recorded_death_a_mark_and_no_evidence_beat_the_deduction(tmp_path):
    kids = ("DIED", "BURIED", "MARKED")
    root = _family(tmp_path, [("MUM", "F"), ("ALONE", "M"), *((k, "M") for k in kids)],
                   [("parent_child", "MUM", k, "mother") for k in kids],
                   [("birth", YEAR - 60, "MUM", "principal"), ("death", YEAR - 10, "DIED", "principal"),
                    ("burial", YEAR - 10, "BURIED", "principal")])
    set_person_living(root, "MARKED", False)
    assert [_is_living(root, p) for p in (*kids, "ALONE")] == [0, 0, 0, 0]


def test_deduction_uses_the_workspace_cutoff(tmp_path):
    people, links = [("MUM", "F"), ("KID", "M")], [("parent_child", "MUM", "KID", "mother")]
    events = [("birth", YEAR - 145, "MUM", "principal")]      # the child was born 90 years ago at the latest
    assert _is_living(_family(tmp_path / "a", people, links, events), "KID") == 1
    root = _family(tmp_path / "b", people, links, events, {"presumed_dead_after_years": 80})
    assert _is_living(root, "KID") == 0
