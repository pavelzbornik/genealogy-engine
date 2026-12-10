"""Tests for swapped-parent given-name vs sex check in reasoner (ported from rodokmen-skill #256)."""
from __future__ import annotations

import json
import sys
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import sync_db  # noqa: E402
from engine.core.reasoner import run_reasoner  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402
from engine.core.storage import CanonicalStore, write_json_atomic  # noqa: E402


def _setup_family(tmp_path: Path, father_name: str, mother_name: str, exceptions=None, subdir: str = "fam"):
    ws = tmp_path / subdir
    init_workspace(str(ws), project_id="fam", name="Fam", locale="cs", root_name="Petr Novák", root_sex="M")
    store = CanonicalStore(str(ws))
    persons_path = Path(store.data_dir) / "persons" / "p_test.json"
    persons = {
        "p_child": {"id": "p_child", "given_name": "Karel", "surname": "Novák", "full_name": "Karel Novák", "sex": "M"},
        "p_father": {"id": "p_father", "given_name": father_name, "surname": "Novák", "full_name": f"{father_name} Novák", "sex": "M"},
        "p_mother": {"id": "p_mother", "given_name": mother_name, "surname": "Nováková", "full_name": f"{mother_name} Nováková", "sex": "F"},
    }
    write_json_atomic(str(persons_path), persons)
    rels_path = Path(store.data_dir) / "relationships" / "r_test.json"
    rels = {
        "r_f": {"id": "r_f", "kind": "parent_child", "status": "accepted", "role": "father", "from_person_id": "p_father", "to_person_id": "p_child"},
        "r_m": {"id": "r_m", "kind": "parent_child", "status": "accepted", "role": "mother", "from_person_id": "p_mother", "to_person_id": "p_child"},
    }
    write_json_atomic(str(rels_path), rels)
    if exceptions is not None:
        write_json_atomic(store.exceptions_path(), exceptions)
    sync_db(str(ws))
    con = sqlite3.connect(str(ws / "work" / "engine.sqlite"))
    con.row_factory = sqlite3.Row
    return con


def test_swapped_parent_names_trigger_soft_finding(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="Anna", mother_name="Jan")
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert len(hits) == 2
    assert all(f["severity"] == "soft" for f in hits)
    assert {f["entity_ids"][0] for f in hits} == {"p_father", "p_mother"}


def test_normal_and_exception_parent_names_do_not_trigger(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="Nikola", mother_name="Elisabeth")
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert hits == []

    ws2 = _setup_family(tmp_path, father_name="Jan", mother_name="Marie", subdir="fam2")
    report2 = run_reasoner(ws2)
    assert [f for f in report2["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []

    ws3 = _setup_family(tmp_path, father_name="Paul", mother_name="Mary", subdir="fam3")
    report3 = run_reasoner(ws3)
    assert [f for f in report3["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []


def test_unknown_and_initial_parent_names_do_not_trigger(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="N. N.", mother_name="A.")
    report = run_reasoner(ws)
    assert [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []


def test_swapped_parent_finding_is_suppressible_via_exceptions(tmp_path: Path):
    ws = _setup_family(
        tmp_path,
        father_name="Anna",
        mother_name="Marie",
        exceptions=[{"id": "ex1", "rule_id": "parent_name_sex_mismatch", "entity_ids": ["p_father"], "reason": "Verified"}],
    )
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert hits == []
