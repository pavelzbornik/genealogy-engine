"""Privacy and text handling in the GEDCOM exporter.

The placeholder names "Žijící osoba" and "Chráněná osoba" are the exporter's own output for a cs-locale project.
"""
from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from engine.core.db import connect_db
from engine.core.export_gedcom import _ged_lines, export_gedcom, export_gedcom_bundle
from test_engine_bridges import _seed_family


def _person_block(text, xref):
    return text.split(f"0 @{xref}@ INDI\n")[1].split("\n0 ", 1)[0]


def test_long_text_is_wrapped_without_losing_spaces():
    value = ("alpha beta " * 60) + "\nlast line"
    lines = _ged_lines(1, "NOTE", value)
    assert max(map(len, lines)) <= 255
    first_cont = next(i for i, line in enumerate(lines) if " CONT " in line)
    rebuilt = "".join(line.split(" ", 2)[2] if len(line.split(" ", 2)) == 3 else "" for line in lines[:first_cont])
    assert rebuilt == value.split("\n")[0]


def test_privacy_profiles_hide_living_details(tmp_path):
    _, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=True)
    try:
        person = _person_block(export_gedcom(con, privacy="web"), "I1")
        assert "1 SEX" not in person
        assert "2 DATE 1987" in person and "12 MAY" not in person
        person = _person_block(export_gedcom(con, privacy="private"), "I1")
        assert "Žijící osoba" in person and "1987" not in person
        assert "12 MAY 1987" in export_gedcom(con, privacy="full")
    finally:
        con.close()


def test_bundle_copies_media_and_refuses_to_overwrite(tmp_path):
    root, db = _seed_family(tmp_path)
    media = Path(root) / "vyrezy"
    media.mkdir()
    (media / "rec_bapt_jan.jpg").write_bytes(b"image")
    con = connect_db(db, read_only=True)
    try:
        out = Path(root) / "bundle"
        export_gedcom_bundle(con, out, root, bundle_mode="dir")
        assert (out / "media" / "rec_bapt_jan.jpg").read_bytes() == b"image"
        assert "2 FILE media/rec_bapt_jan.jpg" in (out / "rodokmen.ged").read_text(encoding="utf-8")
        with pytest.raises(FileExistsError):
            export_gedcom_bundle(con, out, root, bundle_mode="dir")
        zipped = Path(root) / "bundle.zip"
        export_gedcom_bundle(con, zipped, root, bundle_mode="zip")
        with zipfile.ZipFile(zipped) as archive:
            assert archive.read("media/rec_bapt_jan.jpg") == b"image"
    finally:
        con.close()


def test_family_marriage_and_address_privacy(tmp_path):
    _, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    try:
        con.execute("INSERT INTO events(id,kind,status,date_iso,precision,place_id,address_id,source_file) "
                    "VALUES ('w','marriage','accepted','1900-05-01','exact','pl_lhota','addr_lhota_81','test')")
        con.executemany("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES ('w',?,?, 'test')",
                        [("I2", "groom"), ("I3", "bride")])
        con.execute("INSERT INTO event_evidence(event_id,record_id,confidence,source_file) "
                    "VALUES ('w','rec_bapt_jan','doc','test')")
        text = export_gedcom(con, privacy="full")
        assert "1 MARR\n2 DATE 1 MAY 1900\n2 PLAC Horní Lhota\n2 ADDR čp. 81" in text
        assert "2 PLAC Horní Lhota, čp. 81" in export_gedcom(con, privacy="full", house_in_place=True)
        con.execute("UPDATE person_computed SET is_living=1 WHERE person_id='I3'")
        assert "1 MARR" not in export_gedcom(con, privacy="web")
        assert "1 MARR" not in export_gedcom(con, privacy="private")
    finally:
        con.close()


def test_direct_sources_notes_recent_deaths_and_subtree(tmp_path):
    _, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    try:
        con.execute("UPDATE persons SET notes='a note' WHERE id='I3'")
        con.execute("UPDATE person_computed SET death_year=2020 WHERE person_id='I3'")
        con.execute("UPDATE records SET translation_text='translated text' WHERE id='rec_bapt_jan'")
        con.execute("INSERT INTO person_records(person_id,record_id,via,confidence) "
                    "VALUES ('I3','rec_bapt_jan','test','doc')")
        text = export_gedcom(con, privacy="full", root_person_id="I1")
        assert "1 NOTE a note" in text
        assert "1 SOUR @S_rec_bapt_jan@" in text
        assert "1 TEXT translated text" in text
        assert "1 PUBL Example Archive, Horní Lhota N 1830, 42" in text
        assert "@I4@ INDI" not in text
        person = _person_block(export_gedcom(con, privacy="private", today_year=2026), "I3")
        assert "Chráněná osoba" in person and "a note" not in person and "SOUR" not in person
    finally:
        con.close()


def test_nonstandard_ids_have_unique_safe_references(tmp_path):
    _, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    try:
        con.execute("UPDATE persons SET id='K32' WHERE id='I4'")
        con.execute("INSERT INTO persons(id,given_name,surname,source_file) VALUES ('IK32','A','B','test')")
        con.execute("INSERT INTO persons(id,given_name,surname,source_file) VALUES ('IS89-foo','C','D','test')")
        text = export_gedcom(con, only_main_component=False, privacy="full")
        assert "0 @IK32@ INDI" in text and "0 @IK32_2@ INDI" in text
        assert "0 @IS89_foo@ INDI" in text
    finally:
        con.close()


def test_null_record_id_in_event_evidence_does_not_crash(tmp_path):
    _, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    try:
        con.execute("INSERT INTO event_evidence(event_id, record_id, confidence, source_file) "
                    "VALUES ('ev_jan_b', NULL, 'fam', 'test')")
        assert "0 @I1@ INDI" in export_gedcom(con, privacy="web")
    finally:
        con.close()
