"""Family sources (records in a portal "family" volume) and the session handoff report."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.db import connect_db, default_db_path, fts_search, sync_db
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


def _research_workspace(tmp_path):
    from engine.core.research import add_item, write_event
    from engine.core.writer import append_search_log
    store = _workspace(tmp_path)
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    research = os.path.join(store.data_dir, "research")
    write_json_atomic(os.path.join(research, "sources.json"), {"soa": {"id": "soa", "name": "Regional archive"}})
    write_json_atomic(os.path.join(research, "requests.json"),
                      {"r1": {"id": "r1", "source_id": "soa", "item_ids": ["q_waiting"]}})
    for item_id, title in (("q_waiting", "Marriage of John Miller"), ("q_next", "Birth of Anne Carter"),
                           ("q_closed", "Death of George Miller"), ("q_idle", "Origin of the mill")):
        add_item(store.root, {"id": item_id, "title": title}, db_path=db_path)
    write_event(store.root, {"kind": "odeslani", "request_id": "r1", "item_ids": ["q_waiting"], "date": "2026-10-01"},
                db_path=db_path)
    write_event(store.root, {"kind": "dalsi_krok", "item_ids": ["q_next"], "next_step": "Read the 1850 baptisms."},
                db_path=db_path)
    write_event(store.root, {"kind": "dalsi_krok", "item_ids": ["q_closed"], "next_step": "Old step."}, db_path=db_path)
    write_event(store.root, {"kind": "uzavreni", "item_ids": ["q_closed"], "reason": "vyreseno"}, db_path=db_path)
    for day in ("2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"):
        append_search_log(store.root, {"date": day, "text": f"Searched register on {day}"}, db_path=db_path)
    os.makedirs(os.path.join(store.data_dir, "stories"), exist_ok=True)
    open(os.path.join(store.data_dir, "stories", "empty.md"), "w", encoding="utf-8").close()
    sync_db(store.root, db_path=db_path)
    return store, db_path


def test_handoff_report_lists_what_the_next_session_needs(tmp_path):
    from engine.core.reports import format_handoff, handoff_report
    store, db_path = _research_workspace(tmp_path)
    con = connect_db(db_path, read_only=True)
    try:
        report = handoff_report(con, store.root, today="2026-12-05")
    finally:
        con.close()

    in_progress = {item["id"]: item for item in report["in_progress"]}
    assert set(in_progress) == {"q_waiting", "q_next"}
    assert in_progress["q_waiting"]["status"] == "cekame"
    assert in_progress["q_next"]["next_step"] == "Read the 1850 baptisms."
    assert [r["id"] for r in report["overdue_requests"]] == ["r1"]
    assert report["overdue_requests"][0]["sent_date"] == "2026-10-01"
    assert [log["date"] for log in report["recent_log"]] == ["2026-11-02", "2026-11-03", "2026-11-04"]
    assert [w["code"] for w in report["content_warnings"]] == ["story_empty"]

    text = format_handoff(report)
    for heading in ("## In progress", "## Overdue requests", "## Recent log", "## Content warnings"):
        assert heading in text
    assert "Read the 1850 baptisms." in text


def test_handoff_cli(tmp_path, capsys):
    from engine.__main__ import main
    store, _ = _research_workspace(tmp_path)
    assert main(["--root", store.root, "report", "handoff", "--today", "2026-12-05"]) == 0
    assert "## In progress" in capsys.readouterr().out
    assert main(["--root", store.root, "report", "handoff", "--today", "2026-12-05", "--json"]) == 0
    assert '"overdue_requests"' in capsys.readouterr().out


def test_family_text_stays_private_when_its_volume_disappears(tmp_path):
    store = _workspace(tmp_path)
    db_path = _apply_interview(store)
    write_json_atomic(store.volumes_path(), {})
    sync_db(store.root, db_path=db_path)
    assert _record_row(db_path)["orig_text"] == ""
    con = connect_db(db_path, read_only=True)
    try:
        assert [h["entity_type"] for h in fts_search(con, "flood")] == ["private_record"]
    finally:
        con.close()


def test_top_level_public_flag_does_not_publish(tmp_path):
    db_path = _apply_interview(_workspace(tmp_path, {"public": True}))
    assert _record_row(db_path)["orig_text"] == ""


def test_reapplying_a_family_record_keeps_it_private(tmp_path):
    store = _workspace(tmp_path)
    db_path = _apply_interview(store)
    con = connect_db(db_path, read_only=True)
    try:
        stored = record_report(con, "fam_paul_2026_10_29")[0]
    finally:
        con.close()
    assert stored["orig_text"] == INTERVIEW
    _apply_interview(store)
    assert _record_row(db_path)["orig_text"] == ""
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM private_record_texts").fetchone()[0] == INTERVIEW
    finally:
        con.close()


def test_reports_count_family_text_as_transcribed(tmp_path):
    from engine.core.reports import missing_report, person_report
    db_path = _apply_interview(_workspace(tmp_path))
    con = connect_db(db_path, read_only=True)
    try:
        assert "fam_paul_2026_10_29" not in [r["id"] for r in missing_report(con)["without_transcription"]]
        records = person_report(con, "P1")[0]["records"]
        assert [r["transcription_missing"] for r in records] == [False]
    finally:
        con.close()


def test_handoff_recent_log_sorts_dates_like_report_log(tmp_path):
    from engine.core.reports import handoff_report
    from engine.core.writer import append_search_log
    store, db_path = _research_workspace(tmp_path)
    append_search_log(store.root, {"date": "9. 3. 2024", "text": "Old migrated entry"}, db_path=db_path)
    con = connect_db(db_path, read_only=True)
    try:
        dates = [log["date"] for log in handoff_report(con, store.root, today="2026-12-05")["recent_log"]]
    finally:
        con.close()
    assert dates == ["2026-11-02", "2026-11-03", "2026-11-04"]


def test_family_text_stays_private_after_volume_loss_and_rebuild(tmp_path):
    store = _workspace(tmp_path)
    db_path = _apply_interview(store)
    write_json_atomic(store.volumes_path(), {})
    sync_db(store.root, db_path=db_path, force=True)
    assert _record_row(db_path)["orig_text"] == ""
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM private_record_texts").fetchone()[0] == INTERVIEW
        assert [h["entity_type"] for h in fts_search(con, "flood")] == ["private_record"]
    finally:
        con.close()


def _private_flag(db_path, rec_id="fam_paul_2026_10_29"):
    con = connect_db(db_path, read_only=True)
    try:
        return con.execute("SELECT private FROM records WHERE id=?", (rec_id,)).fetchone()[0]
    finally:
        con.close()


def test_records_carry_a_private_flag_for_the_web(tmp_path):
    assert _private_flag(_apply_interview(_workspace(tmp_path / "private"))) == 1
    assert _private_flag(_apply_interview(_workspace(tmp_path / "public", {"extra": {"public": True}}))) == 0


def test_private_flag_set_when_the_volume_disappears_even_without_text(tmp_path):
    store = _workspace(tmp_path, {"extra": {"public": True}})
    db_path = _apply_interview(store)
    assert _private_flag(db_path) == 0
    write_json_atomic(store.volumes_path(), {})
    sync_db(store.root, db_path=db_path)
    assert _private_flag(db_path) == 1
    sync_db(store.root, db_path=db_path, force=True)
    assert _private_flag(db_path) == 1


def _media_for(store, db_path):
    for folder in ("zdroje", "vyrezy"):
        os.makedirs(os.path.join(store.root, folder), exist_ok=True)
        with open(os.path.join(store.root, folder, "fam_paul_2026_10_29.jpg"), "wb") as fh:
            fh.write(b"\xff\xd8\xff")
    media = {}
    con = connect_db(db_path, read_only=True)
    try:
        export_gedcom(con, only_main_component=False, _media_root=store.root, _media=media)
    finally:
        con.close()
    return media


def test_gedcom_bundle_leaves_out_private_record_media(tmp_path):
    store = _workspace(tmp_path / "private")
    assert _media_for(store, _apply_interview(store)) == {}
    public = _workspace(tmp_path / "public", {"extra": {"public": True}})
    assert list(_media_for(public, _apply_interview(public))) == ["media/fam_paul_2026_10_29.jpg"]


def _family_bundle(events, rec_date="2026-10-29"):
    return {
        "record": {
            "id": "fam_grave_1", "volume_id": "vol_family_paul", "kind": "gravestone",
            "date": rec_date, "title": "Gravestone of John Miller",
        },
        "events": events,
    }


def test_family_record_date_is_not_compared_with_event_dates(tmp_path):
    store = _workspace(tmp_path)
    apply_record_bundle(store.root, _family_bundle([{
        "id": "ev_john_death_fam", "kind": "death", "date": "1910-03-01", "place_id": "pl_hilltown",
        "participants": [{"person_id": "P1", "role": "principal"}],
        "evidence": [{"record_id": "fam_grave_1", "confidence": "fam"}],
    }]))


def test_family_record_needs_no_events(tmp_path):
    store = _workspace(tmp_path)
    from engine.core.reports import missing_report
    bundle = _family_bundle([])
    # A house number in the text needs an event to carry it, and there is none yet.
    bundle["record"]["summary"] = "Grave of John Miller, Hilltown čp. 81"
    res = apply_record_bundle(store.root, bundle)
    assert res["record_id"] == "fam_grave_1"
    con = connect_db(default_db_path(store.root), read_only=True)
    try:
        # It stays on the to-do list until a later apply adds events or another record's event cites it.
        assert "fam_grave_1" in [r["id"] for r in missing_report(con)["unlinked_records"]]
    finally:
        con.close()


def test_parish_record_still_needs_events_and_a_matching_date(tmp_path):
    import pytest
    from engine.core.writer import ValidationError
    store = _workspace(tmp_path)
    volumes = {"vol_parish": {"archive": "Archive", "portal": "actapublica", "title": "Hilltown parish"}}
    write_json_atomic(store.volumes_path(), volumes)
    bundle = _family_bundle([])
    bundle["record"]["volume_id"] = "vol_parish"
    with pytest.raises(ValidationError, match="missing_events"):
        apply_record_bundle(store.root, bundle)
    bundle = _family_bundle([{
        "id": "ev_john_death", "kind": "death", "date": "1910-03-01", "place_id": "pl_hilltown",
        "participants": [{"person_id": "P1", "role": "principal"}],
    }])
    bundle["record"]["volume_id"] = "vol_parish"
    with pytest.raises(ValidationError, match="record_date_mismatch"):
        apply_record_bundle(store.root, bundle)


def test_family_record_skips_the_jurisdiction_check(tmp_path):
    from engine.core.reasoner import run_reasoner
    store = _workspace(tmp_path)
    write_json_atomic(store.places_path(), {"pl_hilltown": {
        "name": "Hilltown", "country": "CZ",
        "jurisdictions": [{"kind": "parish", "name": "Hilltown", "from_year": 1700, "to_year": 1950,
                           "volume_ids": ["vol_parish"]}],
    }})
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    apply_record_bundle(store.root, _family_bundle([{
        "id": "ev_john_death_fam", "kind": "death", "date": "1910", "place_id": "pl_hilltown",
        "participants": [{"person_id": "P1", "role": "principal"}],
        "evidence": [{"record_id": "fam_grave_1", "confidence": "fam"}],
    }]), db_path=db_path)
    con = connect_db(db_path, read_only=False)
    try:
        found = run_reasoner(con, write_results=False)
    finally:
        con.close()
    assert not [f for f in found["hard"] + found["soft"] if f["rule_id"] == "jurisdiction_mismatch"]


def test_update_keeps_family_transcription_private(tmp_path):
    from engine.core.edits import update_record

    store = _workspace(tmp_path)
    db_path = _apply_interview(store)
    result = update_record(store.root, "fam_paul_2026_10_29", {"transcription": "Private correction"}, db_path=db_path)
    assert "Private correction" not in str(result)
    assert _record_row(db_path)["orig_text"] == ""
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM private_record_texts").fetchone()[0] == "Private correction"
    finally:
        con.close()


def _db_workspace(tmp_path, volume_entry=None):
    store = _workspace(tmp_path)
    vol = {"archive": "Open data", "portal": "", "kind": "database", "title": "National register"}
    if volume_entry:
        vol.update(volume_entry)
    write_json_atomic(store.volumes_path(), {"vol_open": vol})
    return store


def _apply_open_record(store, rec_id, db_path, *, private=None, text="Secret register entry"):
    rec = {
        "id": rec_id, "volume_id": "vol_open", "kind": "other",
        "date": "2026-12-24", "title": f"Register {rec_id}",
        "summary": f"Summary {text}",
        "transcription": {"orig_lang": "en", "orig": text},
    }
    if private is not None:
        rec["private"] = private
    apply_record_bundle(store.root, {
        "record": rec,
        "events": [{
            "id": f"ev_{rec_id}", "kind": "residence", "date": "2020", "place_id": "pl_hilltown",
            "participants": [{"person_id": "P1", "role": "principal"}],
            "evidence": [{"record_id": rec_id, "confidence": "prob"}],
        }],
    }, db_path=db_path)


def test_explicit_private_flag_on_record_in_non_family_volume(tmp_path):
    from engine.core.book_library import build_guard
    from engine.core.edits import update_record, upsert_registry

    store = _db_workspace(tmp_path)
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    _apply_open_record(store, "rec_priv", db_path, private=True, text="PrivateAlphaToken")
    _apply_open_record(store, "rec_pub", db_path, private=False, text="PublicBetaToken")

    con = connect_db(db_path, read_only=True)
    try:
        priv_row = dict(con.execute("SELECT * FROM records WHERE id='rec_priv'").fetchone())
        pub_row = dict(con.execute("SELECT * FROM records WHERE id='rec_pub'").fetchone())
        assert priv_row["private"] == 1
        assert priv_row["summary"] == "" and priv_row["orig_text"] == ""
        assert pub_row["private"] == 0
        assert "PublicBetaToken" in pub_row["orig_text"]
        stashed = dict(con.execute("SELECT * FROM private_record_texts WHERE record_id='rec_priv'").fetchone())
        assert stashed["orig_text"] == "PrivateAlphaToken"
        assert [(h["entity_type"], h["entity_id"]) for h in fts_search(con, "PrivateAlphaToken")] == [
            ("private_record", "rec_priv")
        ]
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_priv'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_pub'").fetchone()[0] == 1
        guard = build_guard(con, store.root, [])
        assert "rec_priv" not in guard["records"]
        assert "rec_pub" in guard["records"]
        ged = export_gedcom(con, only_main_component=False)
        assert "PrivateAlphaToken" not in ged
    finally:
        con.close()

    # An incremental sync touching only volumes.json must keep record-level private=1 intact.
    upsert_registry(store.root, "volumes", "vol_other", {"archive": "Other", "portal": "iiif", "title": "Other"},
                    db_path=db_path)
    assert _private_flag(db_path, "rec_priv") == 1
    assert _private_flag(db_path, "rec_pub") == 0

    # Toggling private via record update moves text back and forth cleanly.
    update_record(store.root, "rec_priv", {"private": False}, db_path=db_path)
    assert _private_flag(db_path, "rec_priv") == 0
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM records WHERE id='rec_priv'").fetchone()[0] == "PrivateAlphaToken"
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_priv'").fetchone()[0] == 1
    finally:
        con.close()

    update_record(store.root, "rec_pub", {"private": True}, db_path=db_path)
    assert _private_flag(db_path, "rec_pub") == 1
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM records WHERE id='rec_pub'").fetchone()[0] == ""
        assert con.execute("SELECT orig_text FROM private_record_texts WHERE record_id='rec_pub'").fetchone()[0] == "PublicBetaToken"
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_pub'").fetchone()[0] == 0
    finally:
        con.close()


def test_explicit_private_flag_on_volume(tmp_path):
    store = _db_workspace(tmp_path, {"private": True})
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    # Even a record with private=False stays private inside a private volume (fail closed).
    _apply_open_record(store, "rec_in_priv_vol", db_path, private=False, text="VolumeSecretToken")
    assert _private_flag(db_path, "rec_in_priv_vol") == 1
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM records WHERE id='rec_in_priv_vol'").fetchone()[0] == ""
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_in_priv_vol'").fetchone()[0] == 0
    finally:
        con.close()

    # Removing private from the volume restores text and sets private=0.
    write_json_atomic(store.volumes_path(), {
        "vol_open": {"archive": "Open data", "portal": "", "kind": "database", "title": "National register"},
    })
    sync_db(store.root, db_path=db_path)
    assert _private_flag(db_path, "rec_in_priv_vol") == 0
    con = connect_db(db_path, read_only=True)
    try:
        assert con.execute("SELECT orig_text FROM records WHERE id='rec_in_priv_vol'").fetchone()[0] == "VolumeSecretToken"
        assert con.execute("SELECT COUNT(*) FROM visitor_fts WHERE entity_id='rec_in_priv_vol'").fetchone()[0] == 1
    finally:
        con.close()

    # extra.private=True also marks a volume private, even on a family volume with extra.public=True.
    write_json_atomic(store.volumes_path(), {
        "vol_open": {"archive": "Family", "portal": "family", "title": "Mixed", "extra": {"public": True, "private": True}},
    })
    sync_db(store.root, db_path=db_path)
    assert _private_flag(db_path, "rec_in_priv_vol") == 1


def test_non_boolean_private_flag_rejected(tmp_path):
    import pytest
    from engine.core.edits import update_record
    from engine.core.writer import ValidationError

    store = _db_workspace(tmp_path)
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    with pytest.raises(ValidationError, match="private"):
        _apply_open_record(store, "rec_bad_priv", db_path, private="yes")
    _apply_open_record(store, "rec_ok_priv", db_path, private=False)
    with pytest.raises(ValueError, match="private"):
        update_record(store.root, "rec_ok_priv", {"private": "yes"}, db_path=db_path)


def test_marking_volume_private_refreshes_stored_reasoner_findings(tmp_path):
    from engine.core.edits import upsert_registry

    store = _db_workspace(tmp_path)
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    for idx, surname in enumerate(("Miller", "Kessler", "Quimby")):
        rid = f"rec_cr_{idx}"
        apply_record_bundle(store.root, {
            "record": {
                "id": rid, "volume_id": "vol_open", "kind": "other",
                "date": f"189{idx}-05-01", "title": f"Entry {idx}", "summary": "Entry",
            },
            "events": [{
                "id": f"ev_cr_{idx}", "kind": "residence", "date": f"189{idx}-05-01", "place_id": "pl_hilltown",
                "participants": [{"person_id": "P1", "role": "principal", "recorded": {"surname": surname}}],
                "evidence": [{"record_id": rid, "confidence": "prob"}],
            }],
        }, db_path=db_path)

    con = connect_db(db_path, read_only=True)
    try:
        msgs_before = [r[0] for r in con.execute(
            "SELECT message FROM reasoner_findings WHERE rule_id='cross_record_name'"
        )]
    finally:
        con.close()
    assert msgs_before and any("Kessler" in m for m in msgs_before)

    # Mark the volume private without touching any record shard.
    upsert_registry(store.root, "volumes", "vol_open", {"private": True}, db_path=db_path)

    con = connect_db(db_path, read_only=True)
    try:
        msgs_after = [r[0] for r in con.execute(
            "SELECT message FROM reasoner_findings WHERE rule_id='cross_record_name'"
        )]
    finally:
        con.close()
    assert msgs_after
    assert all("Kessler" not in m and "(private record)" in m for m in msgs_after)


