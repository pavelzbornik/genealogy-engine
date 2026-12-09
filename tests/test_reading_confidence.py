"""Tests for record reading confidence, review status, and uncertain-readings report."""
from __future__ import annotations

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.db import connect_db, sync_db
from engine.core.edits import set_reading_status
from engine.core.reports import format_report, record_report, uncertain_readings_report
from engine.core.storage import read_json
from engine.core.writer import ValidationError, apply_record_bundle


def _init_workspace(tmp_path):
    root = tmp_path / "ws"
    (root / "data" / "persons").mkdir(parents=True)
    (root / "data" / "events").mkdir(parents=True)
    (root / "data" / "records").mkdir(parents=True)
    (root / "data" / "relationships").mkdir(parents=True)
    (root / "data" / "log").mkdir(parents=True)
    (root / "project.json").write_text(
        json.dumps({"id": "test", "name": "Test", "root_person_id": "I1", "locale": "cs"}),
        encoding="utf-8",
    )
    (root / "data" / "volumes.json").write_text(
        json.dumps({"vol1": {"id": "vol1", "archive": "SOA", "portal": "trebon", "title": "Matrika 1"}}),
        encoding="utf-8",
    )
    (root / "data" / "places.json").write_text(
        json.dumps({"pl1": {"id": "pl1", "name": "Semice"}}),
        encoding="utf-8",
    )
    (root / "data" / "addresses.json").write_text("{}", encoding="utf-8")
    (root / "data" / "exceptions.json").write_text("[]", encoding="utf-8")
    (root / "data" / "persons" / "bucket_00.json").write_text(
        json.dumps({
            "I1": {"id": "I1", "full_name": "Pavel Test", "sex": "M"},
            "I2": {"id": "I2", "full_name": "Jan Predka", "sex": "M"},
            "I3": {"id": "I3", "full_name": "Cizi Svedek", "sex": "M"},
        }),
        encoding="utf-8",
    )
    (root / "data" / "relationships" / "bucket_00.json").write_text(
        json.dumps({
            "rel_I2_I1": {
                "id": "rel_I2_I1",
                "kind": "parent_child",
                "from_person_id": "I2",
                "to_person_id": "I1",
                "role": "father",
                "status": "accepted",
                "evidence": [{"record_id": None, "confidence": "fam", "note": ""}],
            }
        }),
        encoding="utf-8",
    )
    db_path = str(root / "work" / "engine.sqlite")
    sync_db(str(root), db_path=db_path)
    return root, db_path


def _sample_bundle(rec_id, person_id, year, **rec_extra):
    rec = {
        "id": rec_id,
        "volume_id": "vol1",
        "scan": "12",
        "kind": "baptism",
        "date": {"iso": f"{year}-05-01", "year": year, "precision": "exact"},
        "title": f"Krest {rec_id}",
        "summary": f"Zapis {rec_id}",
        "transcription": {"orig_lang": "cs", "orig": "Pokrten Jan", "translation": ""},
    }
    rec.update(rec_extra)
    return {
        "record": rec,
        "events": [{
            "id": f"ev_{rec_id}",
            "kind": "baptism",
            "date": {"iso": f"{year}-05-01", "year": year, "precision": "exact"},
            "place_id": "pl1",
            "participants": [{"person_id": person_id, "role": "principal"}],
        }],
        "relationships": [],
    }


def test_bundle_persists_and_validates_reading_fields(tmp_path):
    root, db_path = _init_workspace(tmp_path)

    # Invalid reading_confidence rejected
    bad_conf = _sample_bundle("rec_bad_conf", "I2", 1720, reading_confidence="maybe")
    with pytest.raises(ValidationError):
        apply_record_bundle(str(root), bad_conf, db_path=db_path)

    # Invalid reading_review rejected
    bad_rev = _sample_bundle("rec_bad_rev", "I2", 1720, reading_review="escalated")
    with pytest.raises(ValidationError):
        apply_record_bundle(str(root), bad_rev, db_path=db_path)

    # Valid bundle persists to JSON and SQLite
    good = _sample_bundle(
        "rec_good",
        "I2",
        1724,
        reading_confidence="uncertain",
        reading_review="council",
        reading_note="Prijmeni nevesty necitelne",
        read_by="gemini-4-neon",
    )
    apply_record_bundle(str(root), good, db_path=db_path)

    shard = read_json(str(root / "data" / "records" / "vol1.json"), {})
    assert shard["rec_good"]["reading_confidence"] == "uncertain"
    assert shard["rec_good"]["reading_review"] == "council"
    assert shard["rec_good"]["reading_note"] == "Prijmeni nevesty necitelne"
    assert shard["rec_good"]["read_by"] == "gemini-4-neon"

    con = connect_db(db_path, read_only=True)
    try:
        row = dict(con.execute("SELECT * FROM records WHERE id='rec_good'").fetchone())
        assert row["reading_confidence"] == "uncertain"
        assert row["reading_review"] == "council"
        assert row["reading_note"] == "Prijmeni nevesty necitelne"
        assert row["read_by"] == "gemini-4-neon"
        rep = record_report(con, "rec_good")[0]
        assert rep["reading_confidence"] == "uncertain"
        assert rep["reading_review"] == "council"
    finally:
        con.close()


def test_set_reading_status_cli_and_clear(tmp_path, capsys):
    root, db_path = _init_workspace(tmp_path)
    apply_record_bundle(str(root), _sample_bundle("rec_edit", "I2", 1730), db_path=db_path)

    rc = main([
        "--root", str(root), "--db", db_path,
        "record", "reading", "rec_edit",
        "--confidence", "illegible",
        "--review", "council",
        "--note", "Vesnice nevesty necitelna",
        "--read-by", "gemini-4-neon",
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["reading_confidence"] == "illegible"
    assert payload["reading_review"] == "council"
    assert payload["reading_note"] == "Vesnice nevesty necitelna"
    assert payload["read_by"] == "gemini-4-neon"
    assert payload["log_id"].startswith("log_")

    # Invalid confidence returns exit 2
    with pytest.raises(ValueError):
        set_reading_status(str(root), "rec_edit", confidence="bogus", db_path=db_path)

    # Clear removes all reading fields
    rc2 = main(["--root", str(root), "--db", db_path, "record", "reading", "rec_edit", "--clear"])
    assert rc2 == 0
    cleared = json.loads(capsys.readouterr().out)
    assert cleared["reading_confidence"] == ""
    assert cleared["reading_review"] == ""

    shard = read_json(str(root / "data" / "records" / "vol1.json"), {})
    assert "reading_confidence" not in shard["rec_edit"]
    assert "reading_review" not in shard["rec_edit"]


def test_uncertain_readings_report_priority_and_detect(tmp_path, capsys):
    root, db_path = _init_workspace(tmp_path)
    # 1. Collateral council record
    apply_record_bundle(
        str(root),
        _sample_bundle("rec_collat", "I3", 1700, reading_confidence="illegible", reading_review="council"),
        db_path=db_path,
    )
    # 2. Direct ancestor needs_review
    apply_record_bundle(
        str(root),
        _sample_bundle("rec_dir_rev", "I2", 1750, reading_confidence="uncertain", reading_review="needs_review"),
        db_path=db_path,
    )
    # 3. Direct ancestor council
    apply_record_bundle(
        str(root),
        _sample_bundle("rec_dir_council", "I2", 1720, reading_confidence="uncertain", reading_review="council"),
        db_path=db_path,
    )
    # 4. Direct ancestor unflagged but with explicit text uncertainty
    apply_record_bundle(
        str(root),
        _sample_bundle(
            "rec_implicit",
            "I2",
            1740,
            summary="Prijmeni nevesty cteno nejiste.",
        ),
        db_path=db_path,
    )
    # 5. Clear record
    apply_record_bundle(
        str(root),
        _sample_bundle("rec_clear", "I2", 1760, reading_confidence="clear", reading_review="reviewed"),
        db_path=db_path,
    )

    con = connect_db(db_path, read_only=True)
    try:
        items = uncertain_readings_report(con)
        ids = [x["id"] for x in items]
        assert ids == ["rec_dir_council", "rec_dir_rev", "rec_collat"]
        assert items[0]["is_direct"] is True
        assert items[2]["is_direct"] is False

        direct_only = uncertain_readings_report(con, direct_only=True)
        assert [x["id"] for x in direct_only] == ["rec_dir_council", "rec_dir_rev"]

        council_only = uncertain_readings_report(con, review="council")
        assert [x["id"] for x in council_only] == ["rec_dir_council", "rec_collat"]

        with_detect = uncertain_readings_report(con, detect=True)
        assert "rec_implicit" in [x["id"] for x in with_detect]
        assert "rec_clear" not in [x["id"] for x in with_detect]

        txt = format_report(items, locale="cs")
        assert "Jistota čtení" in txt
        assert "rec_dir_council" in txt
    finally:
        con.close()

    rc = main(["--root", str(root), "--db", db_path, "report", "uncertain", "--direct-only", "--json"])
    assert rc == 0
    cli_items = json.loads(capsys.readouterr().out)
    assert [x["id"] for x in cli_items] == ["rec_dir_council", "rec_dir_rev"]
