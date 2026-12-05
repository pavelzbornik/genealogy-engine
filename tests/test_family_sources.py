"""Family sources (records in a portal "family" volume) and the session handoff report."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.db import connect_db, fts_search, sync_db
from engine.core.export_gedcom import export_gedcom
from engine.core.reports import record_report
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.writer import apply_record_bundle

INTERVIEW = "Grandmother said the family came from the mill at Hilltown after the great flood."


def _workspace(tmp_path, family_volume_extra=None):
    store = CanonicalStore(str(tmp_path))
    store.save_project({
        "schema_version": 1, "id": "test", "locale": "en", "name": "Test", "root_person_id": "P1",
        "adapters": ["cz"],
        "url_policy": {"ancestor_prefix": "/person/", "relative_prefix": "/relative/", "record_prefix": "/record/"},
        "living_policy": {"show_on_web": True, "presumed_dead_after_years": 100},
    })
    family = {"archive": "Family", "portal": "family", "title": "Paul Miller (family testimony)"}
    family.update(family_volume_extra or {})
    write_json_atomic(store.volumes_path(), {"vol_family_paul": family})
    write_json_atomic(store.places_path(), {"pl_hilltown": {"name": "Hilltown", "country": "CZ", "jurisdictions": []}})
    write_json_atomic(store.addresses_path(), {})
    write_json_atomic(store.exceptions_path(), [])
    store.upsert_sharded_dict(store.person_shard_path("P1"), {
        "P1": {"id": "P1", "full_name": "John Miller", "given_name": "John", "surname": "Miller", "sex": "M"},
    })
    return store


def _apply_interview(store):
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    apply_record_bundle(store.root, {
        "record": {
            "id": "fam_paul_2026_10_29", "volume_id": "vol_family_paul", "kind": "interview",
            "date": "2026-10-29", "title": "Interview with Paul Miller",
            "summary": "Where the Millers came from",
            "transcription": {"orig_lang": "en", "orig": INTERVIEW, "translation": INTERVIEW},
        },
        "events": [{
            "id": "ev_john_birth_fam", "kind": "birth", "date": "1850", "place_id": "pl_hilltown",
            "participants": [{"person_id": "P1", "role": "principal"}],
            "evidence": [{"record_id": "fam_paul_2026_10_29", "confidence": "fam"}],
        }],
    }, db_path=db_path)
    sync_db(store.root, db_path=db_path)
    return db_path


def _record_row(db_path):
    con = connect_db(db_path, read_only=True)
    try:
        return dict(con.execute("SELECT * FROM records WHERE id='fam_paul_2026_10_29'").fetchone())
    finally:
        con.close()


def test_family_record_text_stays_out_of_the_web_tables(tmp_path):
    db_path = _apply_interview(_workspace(tmp_path))
    row = _record_row(db_path)
    assert row["title"] == "Interview with Paul Miller"
    assert row["orig_text"] == row["translation_text"] == row["summary"] == ""

    con = connect_db(db_path, read_only=True)
    try:
        private = dict(con.execute("SELECT * FROM private_record_texts WHERE record_id='fam_paul_2026_10_29'").fetchone())
        assert private["orig_text"] == INTERVIEW
        assert private["summary"] == "Where the Millers came from"

        report = record_report(con, "fam_paul_2026_10_29")[0]
        assert report["orig_text"] == INTERVIEW and report["summary"] == "Where the Millers came from"

        hits = fts_search(con, "flood")
        assert [(h["entity_type"], h["entity_id"]) for h in hits] == [("private_record", "fam_paul_2026_10_29")]

        ged = export_gedcom(con, only_main_component=False)
        assert "Interview with Paul Miller" in ged
        assert "flood" not in ged and "Where the Millers" not in ged
    finally:
        con.close()


def test_public_family_volume_keeps_its_text(tmp_path):
    db_path = _apply_interview(_workspace(tmp_path, {"extra": {"public": True}}))
    assert _record_row(db_path)["orig_text"] == INTERVIEW


def test_making_a_family_volume_public_restores_text_on_next_sync(tmp_path):
    store = _workspace(tmp_path)
    db_path = _apply_interview(store)
    write_json_atomic(store.volumes_path(), {"vol_family_paul": {
        "archive": "Family", "portal": "family", "title": "Paul Miller (family testimony)", "extra": {"public": True},
    }})
    sync_db(store.root, db_path=db_path)
    assert _record_row(db_path)["orig_text"] == INTERVIEW
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM private_record_texts").fetchone()[0] == 0
        assert [h["entity_type"] for h in fts_search(con, "flood")] == ["record"]
    finally:
        con.close()
