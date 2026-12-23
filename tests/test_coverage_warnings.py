"""age_not_extracted and occupation_not_extracted in record apply and audit --section extraction."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.audit import check_extraction
from engine.core.db import SCHEMA_SQL, default_db_path, sync_db
from engine.core.edits import upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.writer import apply_record_bundle

ORIG = ("Le deux mars, baptisé Jean, fils de Pierre Roux, cultivateur, âgé de trente ans, "
        "et de Marie Fabre. Parrain Claude Morel, tisserand.")


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    return root


def _bundle(father=None, godfather=None, state="complete"):
    father = {"person_id": "P2", "role": "father", **(father or {})}
    godfather = {"person_id": "P4", "role": "godparent", **(godfather or {})}
    return {
        "record": {"id": "rec_1", "volume_id": "vol_x", "kind": "baptism", "date": "1772-03-02", "title": "Baptême",
                   "summary": "Baptême de Jean.", "extraction_state": state, "transcription": {"orig": ORIG}},
        "new_persons": [{"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                        {"id": "P2", "full_name": "Pierre Roux", "sex": "M"},
                        {"id": "P3", "full_name": "Marie Fabre", "sex": "F"},
                        {"id": "P4", "full_name": "Claude Morel", "sex": "M"}],
        "events": [{"id": "ev_rec_1", "kind": "baptism", "date": "1772-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": "P1", "role": "principal"}, father,
                                     {"person_id": "P3", "role": "mother"}, godfather]}],
    }


def _codes(warnings):
    return sorted(w.split(":")[0] for w in warnings if w.startswith(("age_not_extracted", "occupation_not")))


def test_record_apply_warns_about_ages_and_occupations_left_in_the_text(tmp_path):
    root = _workspace(tmp_path)
    res = apply_record_bundle(root, _bundle(father={"occupation": "cultivateur"}))
    assert any("'âgé de trente ans'" in w and "30 year" in w for w in res["warnings"]), res["warnings"]
    assert any("'tisserand'" in w for w in res["warnings"]), res["warnings"]
    assert _codes(res["warnings"]) == ["age_not_extracted", "occupation_not_extracted"]


def test_record_apply_is_quiet_when_the_bundle_holds_them(tmp_path):
    root = _workspace(tmp_path)
    res = apply_record_bundle(root, _bundle(father={"occupation": "cultivateur", "age_text": "30"},
                                            godfather={"occupation": "tisserand"}))
    assert _codes(res["warnings"]) == []


def test_record_apply_skips_partial_records(tmp_path):
    root = _workspace(tmp_path)
    res = apply_record_bundle(root, _bundle(state="partial"))
    assert _codes(res["warnings"]) == []


def test_record_apply_honours_exceptions_in_the_bundle_and_stored(tmp_path):
    root = _workspace(tmp_path)
    bundle = _bundle(father={"occupation": "cultivateur"})
    bundle["exceptions"] = [
        {"id": "exc_rec_1_age", "rule_id": "age_not_extracted", "entity_ids": ["rec_1", "30 year"],
         "reason": "The age is the godfather's, not in this extract."},
        {"id": "exc_rec_1_occ", "rule_id": "occupation_not_extracted", "entity_ids": ["rec_1", "tisserand"],
         "reason": "Read as a place name."},
    ]
    assert _codes(apply_record_bundle(root, bundle)["warnings"]) == []
    bundle["new_persons"] = []
    del bundle["exceptions"]
    assert _codes(apply_record_bundle(root, bundle)["warnings"]) == []


def _audit_db():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"fr\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'iiif', 't')")
    for rid, state in (("r1", "complete"), ("r2", "partial")):
        con.execute("INSERT INTO records (id, volume_id, kind, extraction_state, orig_text, source_file) "
                    "VALUES (?, 'v', 'baptism', ?, ?, 't')", (rid, state, ORIG))
        con.execute("INSERT INTO events (id, kind, source_file) VALUES (?, 'baptism', 't')", ("e" + rid,))
        con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES (?, ?, 't')",
                    ("e" + rid, rid))
        for pid, role, occ in (("P2", "father", "cultivateur"), ("P4", "godparent", ""), ("P1", "principal", ""),
                               ("P3", "mother", "")):
            con.execute("INSERT INTO event_participants (event_id, person_id, role, occupation, source_file) "
                        "VALUES (?, ?, ?, ?, 't')", ("e" + rid, pid, role, occ))
    con.executemany("INSERT INTO persons (id, full_name, source_file) VALUES (?, ?, 't')",
                    [("P1", "Jean Roux"), ("P2", "Pierre Roux"), ("P3", "Marie Fabre"), ("P4", "Claude Morel")])
    return con


def test_audit_reports_both_rules_for_complete_records():
    found = sorted((f.code, tuple(f.entity_ids)) for f in check_extraction(_audit_db())
                   if f.code.endswith("_not_extracted"))
    assert found == [("age_not_extracted", ("r1", "30 year")), ("occupation_not_extracted", ("r1", "tisserand"))]


def test_audit_honours_exceptions():
    con = _audit_db()
    con.execute("INSERT INTO exceptions (id, rule_id, entity_ids_json, reason, source_file) VALUES "
                "('x1', 'occupation_not_extracted', '[\"r1\", \"tisserand\"]', 'A place here.', 't')")
    found = [f.code for f in check_extraction(con) if f.code.endswith("_not_extracted")]
    assert found == ["age_not_extracted"]


def _unnamed_witnesses(tmp_path, exceptions=()):
    root = _workspace(tmp_path)
    bundle = _bundle(state="complete")
    bundle["record"]["transcription"] = {"orig": "Baptisé Jean, en présence de plusieurs témoins illettrés. Durand curé"}
    bundle["exceptions"] = list(exceptions)
    return root, bundle


WITNESS_EXCEPTION = {"id": "exc_rec_1_witness", "rule_id": "extraction_incomplete", "entity_ids": ["rec_1", "witness"],
                     "record_id": "rec_1", "reason": "The act names no witness, only several who could not sign."}


def _missing_roles(root):
    sync_db(root)
    con = sqlite3.connect(default_db_path(root))
    try:
        return [f.entity_ids for f in check_extraction(con) if f.code == "extraction_incomplete"]
    finally:
        con.close()


def test_a_role_nobody_can_fill_takes_a_reasoned_exception(tmp_path):
    """The exception dismisses one role of one record, in record apply and in the audit; the officiant stays reported."""
    root, bundle = _unnamed_witnesses(tmp_path)
    before = [w for w in apply_record_bundle(root, bundle)["warnings"] if "text names a" in w]
    assert len(before) == 2 and all("`extraction_incomplete` exception" in w for w in before)
    assert any('["rec_1", "witness"]' in w for w in before)
    assert _missing_roles(root) == [["rec_1", "officiant"], ["rec_1", "witness"]]

    bundle["new_persons"], bundle["exceptions"] = [], [WITNESS_EXCEPTION]
    after = [w for w in apply_record_bundle(root, bundle)["warnings"] if "text names a" in w]
    assert len(after) == 1 and "officiant" in after[0]
    assert _missing_roles(root) == [["rec_1", "officiant"]]
