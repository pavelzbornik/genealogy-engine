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

from engine.core.db import connect_db, default_db_path
from engine.core.export_gedcom import _ged_lines, export_gedcom, export_gedcom_bundle
from engine.core.writer import apply_record_bundle
from test_engine_bridges import _seed_family
from test_unnamed_parent import _workspace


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
        web = export_gedcom(con, privacy="web")
        person = _person_block(web, "I1")
        assert "1 NAME Žijící osoba" in person
        assert "Pavel" not in web and "Novák" not in person
        assert "1 SEX" not in person
        assert "1 BIRT" not in person and "1987" not in person
        assert "LIV-111" not in web
        assert "1 FAMC @F1@" in person
        # Deceased parents stay unmasked and connected.
        father = _person_block(web, "I2")
        assert "1 NAME Jan /Novák/" in father
        assert "1 _FSFTID FS-222" in father

        priv = export_gedcom(con, privacy="private")
        person_priv = _person_block(priv, "I1")
        assert "1 NAME Žijící osoba" in person_priv and "1987" not in person_priv
        assert "Pavel" not in priv

        full = export_gedcom(con, privacy="full")
        assert "1 NAME Pavel /Novák/" in full
        assert "12 MAY 1987" in full
        assert "1 _FSFTID LIV-111" in full
    finally:
        con.close()


@pytest.mark.parametrize("locale,living_label,protected_label", [
    ("cs", "Žijící osoba", "Chráněná osoba"),
    ("fr", "Personne vivante", "Personne protégée"),
    ("en", "Living person", "Protected person"),
])
def test_web_and_private_mask_living_names_ids_records_and_unconnected(tmp_path, locale, living_label, protected_label):
    import json
    from engine.core.gedcom_fidelity import account
    from engine.core.gedcom_package import open_package

    root, db = _seed_family(tmp_path)
    con = connect_db(db, read_only=False)
    try:
        proj = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
        proj["locale"] = locale
        con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(proj),))
        # Living person in main component whose id contains name + birth year, with notes and married/alias text.
        con.execute("UPDATE persons SET id='fam_novak_pavel_1987', notes='Private living note', "
                    "maiden_surname='Stary' WHERE id='I1'")
        con.execute("UPDATE person_computed SET person_id='fam_novak_pavel_1987' WHERE person_id='I1'")
        con.execute("UPDATE relationships SET to_person_id='fam_novak_pavel_1987' WHERE to_person_id='I1'")
        con.execute("UPDATE event_participants SET person_id='fam_novak_pavel_1987' WHERE person_id='I1'")
        # Unconnected living person outside main component with name + year in id.
        con.execute("INSERT INTO persons(id, given_name, surname, full_name, sex, living_override, notes, source_file) "
                    "VALUES ('od_morel_claire_1992', 'Claire', 'Morel', 'Claire Morel', 'F', 1, 'Solo note', 'test')")
        con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, birth_year) "
                    "VALUES ('od_morel_claire_1992', 0, 1, 1992)")
        con.execute("INSERT INTO events(id, kind, status, date_iso, year, precision, source_file) "
                    "VALUES ('ev_claire_b', 'birth', 'accepted', '1992-07-04', 1992, 'exact', 'test')")
        con.execute("INSERT INTO event_participants(event_id, person_id, role, source_file) "
                    "VALUES ('ev_claire_b', 'od_morel_claire_1992', 'principal', 'test')")
        # A record linked to both deceased father I2 and living child must stay out of web/private exports.
        con.execute("INSERT INTO records(id, volume_id, kind, title, date_iso, private, source_file) "
                    "VALUES ('fam_novak_pavel_interview', 'v1', 'interview', 'Interview with Pavel Novák', '2025-01-01', 0, 'test')")
        con.executemany("INSERT INTO person_records(person_id, record_id, via, confidence) VALUES (?, 'fam_novak_pavel_interview', 'test', 'fam')",
                        [("I2",), ("fam_novak_pavel_1987",)])
        # A deceased relative whose id embeds the living person's id must not leak it in their xref.
        con.execute("INSERT INTO persons(id, given_name, surname, full_name, sex, living_override, source_file) "
                    "VALUES ('fam_novak_pavel_1987_m', 'Marie', 'Dvorak', 'Marie Dvorak', 'F', 0, 'test')")
        con.execute("INSERT INTO person_computed(person_id, in_main_component, is_living, death_year) "
                    "VALUES ('fam_novak_pavel_1987_m', 1, 0, 1990)")
        # Recently deceased person (for private profile label check).
        con.execute("UPDATE person_computed SET death_year=2020 WHERE person_id='I3'")
        con.commit()

        for only_main in (True, False):
            ged = export_gedcom(con, only_main_component=only_main, privacy="web", today_year=2026)
            for forbidden in ("Pavel", "1987", "fam_novak_pavel", "Private living note", "Stary",
                              "LIV-111", "Claire", "Morel", "1992", "od_morel_claire", "Solo note"):
                assert forbidden not in ged, f"leaked {forbidden!r} with only_main={only_main}"
            assert f"1 NAME {living_label}\n" in ged
            # Family structure stays connected: F1 has deceased HUSB I2, WIFE I3, and opaque CHIL xref.
            assert "1 HUSB @I2@\n1 WIFE @I3@\n" in ged
            assert "1 CHIL @I1@\n" in ged
            # Deceased relatives stay unmasked.
            assert "1 NAME Jan /Novák/\n" in ged
            assert "1 NAME Anna /Nová/\n" in ged
            # Exported masked file parses cleanly through gedcom_package and gedcom_fidelity.
            ged_path = tmp_path / f"out_{locale}_{only_main}.ged"
            ged_path.write_text(ged, encoding="utf-8")
            pkg = open_package(str(ged_path), str(tmp_path / f"pkg_{locale}_{only_main}"))
            assert pkg.ok, pkg.refusals
            rep = account(pkg, profile="local")
            assert not rep["refusals"]

        # --all includes the unconnected masked entry (2 living people -> 2 masked labels).
        ged_all = export_gedcom(con, only_main_component=False, privacy="web", today_year=2026)
        assert ged_all.count(f"1 NAME {living_label}\n") == 2

        # Subtree export excluding the living person still masks a deceased relative whose id embeds the living id.
        ged_sub = export_gedcom(con, root_person_id="fam_novak_pavel_1987_m", privacy="web", today_year=2026)
        assert "1 NAME Marie /Dvorak/\n" in ged_sub
        assert "fam_novak_pavel" not in ged_sub and "1987" not in ged_sub

        # private profile uses localized living and protected labels and masks recent deaths too.
        ged_priv = export_gedcom(con, only_main_component=True, privacy="private", today_year=2026)
        assert f"1 NAME {living_label}\n" in ged_priv
        assert f"1 NAME {protected_label}\n" in ged_priv
        assert "Anna" not in ged_priv and "Pavel" not in ged_priv and "fam_novak_pavel" not in ged_priv

        # full profile remains unmasked for the owner.
        ged_full = export_gedcom(con, only_main_component=False, privacy="full", today_year=2026)
        assert "1 NAME Pavel /Novák/\n" in ged_full
        assert "12 MAY 1987" in ged_full
        assert "1 NAME Claire /Morel/\n" in ged_full
        assert "4 JUL 1992" in ged_full
        assert "Interview with Pavel Novák" in ged_full
    finally:
        con.close()


def _death_db(tmp_path, *, birth="1994", date="1995-2000", preferred_year=False, status="accepted", kind="death"):
    root = _workspace(tmp_path)
    principal = {"person_id": "child", "role": "principal"}
    apply_record_bundle(root, {
        "record": {"id": "rec_birth", "volume_id": "vol_x", "kind": "birth", "date": birth,
                   "title": "Birth", "summary": "Birth of a child"},
        "new_persons": [{"id": "child", "given_name": "Kit", "surname": "Alder", "sex": "F"}],
        "events": [{"id": "birth", "kind": "birth", "date": birth, "place_id": "pl_x",
                    "participants": [principal]}],
    })
    apply_record_bundle(root, {
        "record": {"id": "rec_range", "volume_id": "vol_x", "kind": kind, "date": date,
                   "title": "Register entry", "summary": "Entry for a child"},
        "events": [{"id": "range", "kind": kind, "status": status, "date": date, "place_id": "pl_x",
                    "participants": [principal, {"person_id": "I2", "role": "mentioned"}]}],
    })
    if preferred_year:
        apply_record_bundle(root, {
            "record": {"id": "rec_year", "volume_id": "vol_x", "kind": "death", "date": "1995",
                       "title": "Death", "summary": "Death of a child"},
            "events": [{"id": "year", "kind": "death", "date": "1995", "place_id": "pl_x",
                        "participants": [principal]}],
        })
    return default_db_path(root)


@pytest.mark.parametrize("preferred_year", [False, True])
def test_private_death_range_uses_latest_accepted_end(tmp_path, preferred_year):
    with connect_db(_death_db(tmp_path, preferred_year=preferred_year), read_only=True) as con:
        row = con.execute("SELECT is_living, death_year, death_year_end FROM person_computed "
                          "WHERE person_id='child'").fetchone()
        assert tuple(row) == (0, 1995, None if preferred_year else 2000)

        def export(profile, year):
            return export_gedcom(con, root_person_id="child", privacy=profile, today_year=year)

        for profile, year in (("web", 2026), ("full", 2026), ("private", 2030), ("private", 2031)):
            visible = export(profile, year)
            assert "Alder" in visible and "1 BIRT\n2 DATE 1994" in visible
            assert "1 DEAT" in visible and "rec_range" in visible
        for year in (2026, 2029):
            masked = export("private", year)
            assert "1 NAME Protected person" in masked
            assert not any(text in masked for text in ("Alder", "1 BIRT", "1 DEAT", "rec_range", "rec_year"))


@pytest.mark.parametrize("preferred_year", [False, True])
def test_private_death_range_hides_shared_source_outside_subtree(tmp_path, preferred_year):
    with connect_db(_death_db(tmp_path, preferred_year=preferred_year), read_only=True) as con:
        def subtree(profile, year):
            return export_gedcom(con, root_person_id="I2", privacy=profile, today_year=year)

        for profile, year in (("web", 2026), ("full", 2026), ("private", 2030)):
            visible = subtree(profile, year)
            assert "rec_range" in visible and "Alder" not in visible
        private = subtree("private", 2026)
        assert "Mary" in private  # A mention does not make this her death.
        assert "rec_range" not in private


@pytest.mark.parametrize("status", ["disputed", "superseded"])
def test_private_death_range_ignores_unaccepted_deaths(tmp_path, status):
    with connect_db(_death_db(tmp_path, preferred_year=True, status=status), read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert "Alder" in ged and "1 BIRT" in ged


def test_private_death_range_preserves_disputed_burial_mask(tmp_path):
    db = _death_db(tmp_path, preferred_year=True, kind="burial", status="disputed")
    with connect_db(db, read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert "1 NAME Protected person" in ged and "Alder" not in ged


@pytest.mark.parametrize("date,preferred_year", [
    ("about 1995", False), ("about 1995", True), ("after 1995", False),
])
def test_private_uncertain_death_protects_person_and_shared_source(tmp_path, date, preferred_year):
    db = _death_db(tmp_path, date=date, preferred_year=preferred_year)
    with connect_db(db, read_only=True) as con:
        row = con.execute("SELECT is_living, death_year, death_year_end FROM person_computed "
                          "WHERE person_id='child'").fetchone()
        assert tuple(row) == (0, 1995, None)

        for root in ("child", "I2", None):
            def export(profile, year):
                return export_gedcom(con, root_person_id=root, only_main_component=False,
                                     privacy=profile, today_year=year)

            for profile in ("web", "full"):
                visible = export(profile, 2026)
                assert "rec_range" in visible
                assert ("Alder" in visible) == (root != "I2")
            for year in (2026, 2034, 2035):
                ged = export("private", year)
                masked = date == "after 1995" or year < 2035
                assert ("rec_range" not in ged) == masked
                if root != "child":
                    assert "Mary" in ged  # She was only mentioned.
                if root != "I2":
                    assert ("1 NAME Protected person" in ged) == masked
                    for detail in ("Alder", "1 BIRT\n2 DATE 1994", "1 DEAT", "rec_birth"):
                        assert (detail not in ged) == masked


@pytest.mark.parametrize("birth,date,last_year", [
    ("1880", "after 1890", 1996),  # Maximum age 115 plus a spare year for a late birthday.
    ("1881", "after 1890", 1997),
    ("about 1871", "after 1890", 1997),
    ("1880", None, 1996),
    ("after 1880", "after 1890", None),
    ("1994", None, 2110),
    ("1994", "before 1996", 1996),
    ("1994", "1996-05-01", 1996),
    ("1994", "1995-1996", 1996),
])
def test_private_uncertain_death_cutoff(tmp_path, birth, date, last_year):
    with connect_db(_death_db(tmp_path, birth=birth, date=date), read_only=True) as con:
        def visible(year):
            ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=year)
            return "Alder" in ged

        assert visible(2026) == (last_year is not None and last_year <= 1996)
        if last_year is not None:
            assert not visible(last_year + 29)
            assert visible(last_year + 30)


@pytest.mark.parametrize("status", ["disputed", "superseded"])
def test_private_uncertain_death_ignores_unaccepted_dates(tmp_path, status):
    db = _death_db(tmp_path, date="about 1995", status=status, preferred_year=True)
    with connect_db(db, read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert "Alder" in ged


@pytest.mark.parametrize("kind,status,visible", [
    ("death", "accepted", True), ("burial", "accepted", True),
    ("burial", "disputed", False), ("burial", "superseded", False),
])
def test_private_uncertain_death_needs_reliable_upper_bound(tmp_path, kind, status, visible):
    db = _death_db(tmp_path, date="after 1994")
    apply_record_bundle(str(tmp_path / "ws"), {
        "record": {"id": "other", "volume_id": "vol_x", "kind": kind, "date": "1995",
                   "title": "Another entry", "summary": "Entry for a child"},
        "events": [{"id": "other", "kind": kind, "status": status, "date": "1995", "place_id": "pl_x",
                    "participants": [{"person_id": "child", "role": "principal"}]}],
    })
    with connect_db(db, read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert ("Alder" in ged) == visible


def test_private_uncertain_death_cannot_use_relatives(tmp_path):
    root = _workspace(tmp_path)
    # I3's daughter was baptised in 1871. I3 has no birth date of her own.
    apply_record_bundle(root, {
        "record": {"id": "entry", "volume_id": "vol_x", "kind": "death", "date": "after 1871",
                   "title": "Register entry", "summary": "A death"},
        "events": [{"id": "death", "kind": "death", "date": "after 1871", "place_id": "pl_x",
                    "participants": [{"person_id": "I3", "role": "principal"}]}],
    })
    with connect_db(default_db_path(root), read_only=True) as con:
        ged = export_gedcom(con, root_person_id="I3", privacy="private", today_year=2026)
        assert "1 NAME Protected person" in ged and "Jane" not in ged


@pytest.mark.parametrize("role,visible", [("witness", True), ("mentioned", False)])
def test_private_uncertain_death_uses_only_roles_requiring_life(tmp_path, role, visible):
    from engine.core.edits import add_event_participant

    db = _death_db(tmp_path, birth="after 1800", date="after 1871")
    add_event_participant(str(tmp_path / "ws"), "ev_b", {"person_id": "child", "role": role})
    with connect_db(db, read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert ("Alder" in ged) == visible


@pytest.mark.parametrize("living", [True, False])
def test_private_uncertain_death_preserves_living_override(tmp_path, living):
    from engine.core.edits import set_person_living

    db = _death_db(tmp_path, date="after 1995")
    set_person_living(str(tmp_path / "ws"), "child", living)
    with connect_db(db, read_only=True) as con:
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert ("1 NAME Living person" if living else "1 NAME Protected person") in ged
        assert "Alder" not in ged


@pytest.mark.parametrize("kind", ["birth", "death"])
def test_private_uncertain_death_keeps_mask_for_conflicting_bounds(tmp_path, kind):
    db = _death_db(tmp_path, birth="1990", date="after 1994", preferred_year=True)
    with connect_db(db) as con:
        # Simulate a conflict in just one interval, beyond what the writer allows.
        year = 1880 if kind == "birth" else 1993
        con.execute("UPDATE events SET kind=?, year=?, date_iso=? WHERE id='year'", (kind, year, str(year)))
        ged = export_gedcom(con, root_person_id="child", privacy="private", today_year=2026)
        assert "1 NAME Protected person" in ged and "Alder" not in ged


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
