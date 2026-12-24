"""Engine bridges: GEDCOM 5.5.1 export, the coverage worklist and the FamilySearch local view.

`_seed_family` builds a small synthetic family that test_engine_fs_bridge, test_engine_gedcom and
test_engine_history reuse. Coverage step texts and keys (`krok`, `kroky`, `scitani_chybi`, `domácnost`…)
are the engine's own output and are asserted as they are. Census record IDs follow the engine's
`<place>_scitani_<year>_…` key convention, which coverage uses to tell the census year.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.calendars import parse_date
from engine.core.coverage import build_coverage, diff_coverage
from engine.core.db import connect_db, sync_db
from engine.core.export_gedcom import export_gedcom
from engine.core.fs_bridge import export_fs_local_view, fs_id_duplicates
from engine.core.reasoner import run_reasoner
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.migrate_v1 import legacy_marriage_dates

CLI = [sys.executable, "-I", "-X", "utf8", os.path.join(ROOT, "cli.py")]


def _seed_family(tmp_path):
    """Living root I1 with deceased parents I2 and I3, and godparent I4 of I2."""
    store = CanonicalStore(str(tmp_path))
    store.save_project({
        "schema_version": 1, "id": "t", "locale": "cs", "name": "Test",
        "root_person_id": "I1", "adapters": ["cz"],
        "living_policy": {"show_on_web": True, "gedcom_redact_living": True, "presumed_dead_after_years": 100},
        "url_policy": {"ancestor_prefix": "/person/", "relative_prefix": "/relative/", "record_prefix": "/source/"},
    })
    write_json_atomic(store.volumes_path(), {
        "v1": {"archive": "Example Archive", "title": "Horní Lhota N 1830", "url": "https://example.org/v1"},
    })
    write_json_atomic(store.places_path(), {
        "pl_lhota": {"name": "Horní Lhota", "country": "CZ",
                     "jurisdictions": [{"kind": "parish", "name": "Horní Lhota", "from_year": 1700,
                                        "to_year": 1900, "volume_ids": ["v1"]}]}
    })
    write_json_atomic(store.addresses_path(), {"addr_lhota_81": {"place_id": "pl_lhota", "label": "čp. 81"}})
    write_json_atomic(store.exceptions_path(), [])

    for p in (
        {"id": "I1", "slug": "pavel", "given_name": "Pavel", "surname": "Novák", "full_name": "Pavel Novák",
         "sex": "M", "living_override": True, "external_ids": {"familysearch": "LIV-111"}},
        {"id": "I2", "slug": "jan", "given_name": "Jan", "surname": "Novák", "full_name": "Jan Novák",
         "sex": "M", "living_override": False, "external_ids": {"familysearch": "FS-222"}},
        {"id": "I3", "slug": "anna", "given_name": "Anna", "surname": "Nová", "full_name": "Anna Nová",
         "sex": "F", "living_override": False},
        {"id": "I4", "slug": "karel", "given_name": "Karel", "surname": "Kmotr", "full_name": "Karel Kmotr",
         "sex": "M", "living_override": False},
    ):
        store.upsert_sharded_dict(store.person_shard_path(p["id"]), {p["id"]: p})

    for rel in (
        {"id": "r1", "kind": "parent_child", "from_person_id": "I2", "to_person_id": "I1", "role": "father",
         "status": "accepted", "evidence": [{"confidence": "doc"}]},
        {"id": "r2", "kind": "parent_child", "from_person_id": "I3", "to_person_id": "I1", "role": "mother",
         "status": "accepted", "evidence": [{"confidence": "doc"}]},
        {"id": "r3", "kind": "couple", "from_person_id": "I2", "to_person_id": "I3", "role": "marriage",
         "status": "accepted", "evidence": [{"confidence": "doc"}]},
    ):
        store.upsert_sharded_dict(store.relationship_shard_path(rel["id"]), {rel["id"]: rel})

    write_json_atomic(store.record_shard_path("v1"), {
        "rec_bapt_jan": {"id": "rec_bapt_jan", "volume_id": "v1", "scan": "42", "kind": "baptism",
                         "title": "Baptism of Jan", "date": parse_date("1955-09-07")}
    })
    write_json_atomic(os.path.join(store.data_dir, "events", "by-volume", "v1.json"), {
        "ev_jan_b": {
            "id": "ev_jan_b", "kind": "baptism", "status": "accepted",
            "date": parse_date("1955-09-07"), "place_id": "pl_lhota", "address_id": "addr_lhota_81",
            "participants": [
                {"person_id": "I2", "role": "principal"},
                {"person_id": "I4", "role": "godparent"},
            ],
            "evidence": [{"record_id": "rec_bapt_jan", "confidence": "doc"}],
        },
        "ev_pavel_b": {
            "id": "ev_pavel_b", "kind": "birth", "status": "accepted",
            "date": parse_date("1987-05-12"), "place_id": "pl_lhota",
            "participants": [{"person_id": "I1", "role": "principal"}],
            "evidence": [{"confidence": "fam"}],
        },
    })
    db_path = os.path.join(store.root, "pracovni", "engine.sqlite")
    sync_db(store.root, db_path=db_path)
    con = connect_db(db_path, read_only=False)
    run_reasoner(con, write_results=True, only_main_component=True)
    con.close()
    return store.root, db_path


def _row(con, root, person_id, **kwargs):
    return next(r for r in build_coverage(con, root=root, **kwargs)["queue"] if r["person_id"] == person_id)


def test_gedcom_coverage_and_fs_bridges(tmp_path):
    _, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=True)
    try:
        # GEDCOM masks living I1 and exports QUAY 3, PAGE and _FSFTID for deceased I2.
        ged = export_gedcom(con, only_main_component=True, redact_living=True)
        assert "1 NAME Žijící osoba" in ged
        assert "Pavel" not in ged
        assert "1987" not in ged  # birth year of a living person is redacted
        assert "LIV-111" not in ged      # FS ID of a living person is redacted
        assert "1 _FSFTID FS-222" in ged
        assert "3 PAGE Horní Lhota N 1830 sn. 42" in ged
        assert "3 QUAY 3" in ged

        # Coverage keeps the inferred birth window and puts the FS step first.
        cov = build_coverage(con)
        assert cov["summary"]["total_main_family"] == 3
        assert cov["summary"]["missing_birth_doc"] >= 1
        i3_item = next(x for x in cov["queue"] if x["person_id"] == "I3")
        assert i3_item["est_birth_window"] is not None
        assert i3_item["krok"] == 1
        d = diff_coverage(cov, cov)
        assert d["nove_zapisy"] == d["nove_fs"] == d["splnene_kroky"] == []

        # The FS local view leaves out living I1 and has no duplicate FS IDs.
        fs_view = export_fs_local_view(con)
        assert "I1" not in fs_view
        assert "I2" in fs_view and fs_view["I2"]["fs_id"] == "FS-222"
        assert fs_id_duplicates(con) == []
    finally:
        con.close()


def test_coverage_cli_json_and_diff_subcommand(tmp_path):
    root, _ = _seed_family(tmp_path)
    command = CLI + ["--root", root, "coverage"]
    result = subprocess.run(command + ["--json"], capture_output=True, text=True, encoding="utf-8", check=True)
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(json.loads(result.stdout)), encoding="utf-8")
    result = subprocess.run(command + ["rozdil", str(path), "--json"],
                            capture_output=True, text=True, encoding="utf-8", check=True)
    diff = json.loads(result.stdout)
    assert diff["nove_zapisy"] == diff["nove_fs"] == diff["splnene_kroky"] == []


def test_legacy_diff_refuses_to_write_normal_snapshot(tmp_path):
    root, _ = _seed_family(tmp_path)
    old = tmp_path / "old.json"
    old.write_text("[]", encoding="utf-8")
    out = tmp_path / "out.json"
    result = subprocess.run(CLI + ["--root", root, "coverage", "rozdil", str(old), "--out", str(out)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0 and not out.exists()


def test_coverage_cli_exposes_legacy_steps_and_snapshot_option(tmp_path):
    root, _ = _seed_family(tmp_path)
    snapshots = tmp_path / "snapshot-one.json"
    snapshots.write_text(json.dumps({"sources": {"FS-222": []}}), encoding="utf-8")
    result = subprocess.run(CLI + ["--root", root, "coverage", "--json", "--snapshots", str(snapshots)],
                            capture_output=True, text=True, encoding="utf-8", check=True)
    rows = json.loads(result.stdout)["queue"]
    anna = next(row for row in rows if row["person_id"] == "I3")
    assert anna["krok"] == 1
    assert anna["gid"] == "I3"
    jan = next(row for row in rows if row["person_id"] == "I2")
    assert jan["krok"] != 2


def test_coverage_uses_original_place_when_migrated_place_has_no_id(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE events SET place_id=NULL, detail='Unterdorf 2' WHERE id='ev_jan_b'")
        con.execute("UPDATE event_evidence SET note='migrated:gedcom' WHERE event_id='ev_jan_b'")
        con.execute("UPDATE events SET kind='birth', year=1899, date_iso='1899-01-01' WHERE id='ev_jan_b'")
        con.execute("UPDATE person_computed SET birth_year=1899, birth_place_id=NULL WHERE person_id='I2'")
        row = _row(con, root, "I2", snapshots="missing-*")
        assert any(k == 3 and "Unterdorf" in text for k, text in row["kroky"])
    finally:
        con.close()


def test_coverage_retains_legacy_place_when_migration_merged_duplicate_events(tmp_path):
    root, db_path = _seed_family(tmp_path)
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-legacy-vitals.json").write_text(
        json.dumps({"I2": {"birth": ["1899", "Unterdorf"]}}), encoding="utf-8")
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1899, birth_place_id=NULL WHERE person_id='I2'")
        row = _row(con, root, "I2")
        assert any(y == 1900 and "Unterdorf" in place for y, place in row["scitani_chybi"])
    finally:
        con.close()


def test_coverage_does_not_treat_death_description_as_place(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE events SET kind='death', year=1900, date_iso='1900', place_id=NULL, "
                    "detail='† před 1900' WHERE id='ev_jan_b'")
        con.execute("UPDATE event_evidence SET note='migrated:osoby_f' WHERE event_id='ev_jan_b'")
        con.execute("UPDATE person_computed SET birth_year=1880, death_date='1900', death_year=1900 "
                    "WHERE person_id='I2'")
        row = _row(con, root, "I2")
        assert all("†" not in text for _, text in row["kroky"])
    finally:
        con.close()


def test_coverage_includes_only_connected_deceased_people(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=True)
    try:
        assert {r["person_id"] for r in build_coverage(con, root=root)["queue"]} == {"I2", "I3"}
    finally:
        con.close()


def test_coverage_keeps_native_person_whose_id_starts_with_k(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE persons SET id='K42' WHERE id='I3'")
        con.execute("UPDATE person_computed SET person_id='K42' WHERE person_id='I3'")
        assert any(r["person_id"] == "K42" for r in build_coverage(con, root=root)["queue"])
    finally:
        con.close()


def test_synthetic_person_is_included_after_receiving_fs_id(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE persons SET extra_json=?, familysearch_id='ABCD-123' WHERE id='I3'",
                    (json.dumps({"legacy_synthetic": True}),))
        assert _row(con, root, "I3")["person_id"] == "I3"
    finally:
        con.close()


def test_coverage_uses_current_ancestor_number_and_warns_without_snapshots(tmp_path, capsys):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("INSERT INTO person_legacy_ids(legacy_id,person_id,source_file) VALUES ('@I3@','I3','test')")
        con.execute("UPDATE person_computed SET primary_kekule=17 WHERE person_id='I3'")
        assert _row(con, root, "I3")["k"] == 17
        assert "snapshot" in capsys.readouterr().err.lower()
    finally:
        con.close()


def test_familysearch_hint_lists_father_before_mother(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE persons SET familysearch_id=NULL WHERE id='I1'")
        con.execute("UPDATE persons SET familysearch_id='FS-333' WHERE id='I3'")
        con.execute("UPDATE person_computed SET is_living=0 WHERE person_id='I1'")
        con.execute("DELETE FROM relationships WHERE id='r1'")
        con.execute("INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status,source_file) "
                    "VALUES ('r1','parent_child','I2','I1','father','accepted','test')")
        row = _row(con, root, "I1")
        assert row["popis"].index("Jan Novák") < row["popis"].index("Anna Nová")
    finally:
        con.close()


def test_coverage_uses_marriage_date_for_spouse_household(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1890, birth_place_id=NULL WHERE person_id='I2'")
        con.execute("INSERT INTO events(id,kind,status,source_file) VALUES ('undated','marriage','accepted','test')")
        con.execute("INSERT INTO events(id,kind,status,year,date_iso,source_file) "
                    "VALUES ('wedding','marriage','accepted',1905,'1905','test')")
        for event_id in ("undated", "wedding"):
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,'I2','groom','test')",
                        (event_id,))
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,'I3','bride','test')",
                        (event_id,))
        con.execute("INSERT INTO records(id, kind, title, source_file) "
                    "VALUES ('lhota_scitani_1910_cp1', 'census', 'Sčítání 1910: Horní Lhota čp. 1', 'test')")
        con.execute("INSERT INTO person_records(person_id, record_id, via) VALUES ('I3', 'lhota_scitani_1910_cp1', 'legacy')")
        row = _row(con, root, "I2")
        assert any(k == 3 and "domácnost Anna" in text for k, text in row["kroky"])
    finally:
        con.close()


def test_coverage_uses_migrated_marriage_date_for_household(tmp_path):
    people = {"p1": {"gid": "@I1@", "spouses": [{"id": "p2", "marr": "1905"}]},
              "p2": {"gid": "@I2@", "spouses": [{"id": "p1", "marr": "1905"}]}}
    dates = legacy_marriage_dates(people, {"@I1@": "I2", "@I2@": "I3"})
    root, db_path = _seed_family(tmp_path)
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-marriages.json").write_text(json.dumps(dates), encoding="utf-8")
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("INSERT INTO events(id,kind,status,year,date_iso,source_file) "
                    "VALUES ('wedding','marriage','accepted',1905,'1905','test')")
        con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                    "VALUES ('wedding','I2','principal','test')")
        con.execute("UPDATE person_computed SET birth_year=1890, birth_place_id=NULL WHERE person_id='I2'")
        con.execute("INSERT INTO records(id,kind,title,source_file) "
                    "VALUES ('lhota_scitani_1910_cp1','census','Sčítání 1910: Horní Lhota','test')")
        con.execute("INSERT INTO person_records(person_id,record_id,via) VALUES ('I3','lhota_scitani_1910_cp1','legacy')")
        row = _row(con, root, "I2")
        assert any(k == 3 and "domácnost Anna" in text for k, text in row["kroky"])
    finally:
        con.close()


def test_coverage_does_not_use_burial_as_death_date(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1775, death_date='1880-03-23', death_year=1880, "
                    "death_place_id='pl_lhota' WHERE person_id='I2'")
        con.execute("UPDATE events SET kind='burial', date_iso='1880-03-23', year=1880 WHERE id='ev_jan_b'")
        row = _row(con, root, "I2")
        assert all(year != 1880 for year, _ in row["scitani_chybi"])
    finally:
        con.close()


def test_coverage_ignores_other_persons_residence(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1890 WHERE person_id='I2'")
        con.execute("UPDATE events SET kind='residence', date_iso='1910', year=1910 WHERE id='ev_jan_b'")
        con.execute("UPDATE event_participants SET role='witness' WHERE event_id='ev_jan_b' AND person_id='I2'")
        row = _row(con, root, "I2")
        assert all("bydliště" not in text for _, text in row["kroky"])
    finally:
        con.close()


def test_coverage_uses_original_gedcom_residence_before_later_events(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1882, birth_place_id=NULL WHERE person_id='I2'")
        for eid, year, note in [("later", 1921, ""), ("original", 1905, "migrated:gedcom")]:
            con.execute("INSERT INTO events(id,kind,status,year,date_iso,detail,source_file) "
                        "VALUES (?,'residence','accepted',?,?, 'Dolní Ves','test')", (eid, year, str(year)))
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                        "VALUES (?,'I2','principal','test')", (eid,))
            con.execute("INSERT INTO event_evidence(event_id,confidence,note,source_file) VALUES (?,'mh',?,'test')",
                        (eid, note))
        row = _row(con, root, "I2")
        assert any(y == 1900 and "Dolní Ves" in p for y, p in row["scitani_chybi"])
    finally:
        con.close()


def test_coverage_uses_ranked_death_not_burial_place(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1850, birth_place_id=NULL, death_place_id='pl_lhota' "
                    "WHERE person_id='I2'")
        con.execute("UPDATE events SET kind='burial', year=1910, date_iso='1910' WHERE id='ev_jan_b'")
        con.execute("INSERT INTO events(id,kind,status,year,date_iso,precision,source_file) "
                    "VALUES ('death1','death','accepted',1900,'1900','year','test')")
        con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                    "VALUES ('death1','I2','principal','test')")
        row = _row(con, root, "I2")
        assert all("místo úmrtí" not in text for _, text in row["kroky"])
    finally:
        con.close()


def test_coverage_prefers_documented_death_over_earlier_weaker_event(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1850, birth_place_id=NULL WHERE person_id='I2'")
        for eid, year, confidence in [("weak", 1900, "mh"), ("strong", 1911, "doc")]:
            con.execute("INSERT INTO events(id,kind,status,year,date_iso,precision,place_id,source_file) "
                        "VALUES (?,'death','accepted',?,?,'year','pl_lhota','test')", (eid, year, str(year)))
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                        "VALUES (?,'I2','principal','test')", (eid,))
            con.execute("INSERT INTO event_evidence(event_id,confidence,source_file) VALUES (?,?,'test')",
                        (eid, confidence))
        row = _row(con, root, "I2")
        assert 1910 in [y for y, place in row["scitani_chybi"] if "Horní Lhota" in place]
    finally:
        con.close()


def test_coverage_ranks_missing_evidence_as_unknown(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1850, birth_place_id=NULL WHERE person_id='I2'")
        for eid, year, precision in [("unknown", 1900, "unknown"), ("exact", 1911, "exact")]:
            con.execute("INSERT INTO events(id,kind,status,year,date_iso,precision,place_id,source_file) "
                        "VALUES (?,'death','accepted',?,?,?,'pl_lhota','test')", (eid, year, str(year), precision))
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                        "VALUES (?,'I2','principal','test')", (eid,))
        con.execute("INSERT INTO event_evidence(event_id,confidence,source_file) VALUES ('unknown','unk','test')")
        row = _row(con, root, "I2")
        assert 1910 in [y for y, place in row["scitani_chybi"] if "Horní Lhota" in place]
    finally:
        con.close()


def test_undated_documented_death_overrides_gedcom_date(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1800, birth_place_id=NULL WHERE person_id='I2'")
        for eid, year, confidence in [("verified", None, "doc"), ("gedcom", 1911, "mh")]:
            con.execute("INSERT INTO events(id,kind,status,year,date_iso,place_id,source_file) "
                        "VALUES (?,'death','accepted',?,?, 'pl_lhota','test')",
                        (eid, year, str(year) if year else None))
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) "
                        "VALUES (?,'I2','principal','test')", (eid,))
            con.execute("INSERT INTO event_evidence(event_id,confidence,source_file) VALUES (?,?,'test')",
                        (eid, confidence))
        row = _row(con, root, "I2")
        assert all(y <= 1890 for y, _ in row["scitani_chybi"])
    finally:
        con.close()


def test_legacy_diff_extras_do_not_change_census_or_baptism_steps(tmp_path):
    root, db_path = _seed_family(tmp_path)
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-legacy-extra.json").write_text(json.dumps({"I3": ["lhota_scitani_1900_cp1"]}), encoding="utf-8")
    (tmp_path / "data" / "fary.json").write_text(json.dumps({"Horní Lhota": {"fara": "Horní Lhota"}}),
                                                 encoding="utf-8")
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("UPDATE person_computed SET birth_year=1890, birth_place_id='pl_lhota' WHERE person_id='I3'")
        con.execute("INSERT INTO records(id,kind,title,source_file) "
                    "VALUES ('lhota_scitani_1900_cp1','census','Sčítání 1900: Horní Lhota','test')")
        con.execute("INSERT INTO person_records(person_id,record_id,via) VALUES ('I3','lhota_scitani_1900_cp1','event')")
        row = _row(con, root, "I3", legacy_before=[{"gid": "I3", "zapisy": []}])
        assert 4 in [k for k, _ in row["kroky"]]
        assert 1900 in [y for y, _ in row["scitani_chybi"]]
    finally:
        con.close()


def test_legacy_coverage_links_are_used_only_for_legacy_diff(tmp_path):
    root, db_path = _seed_family(tmp_path)
    folder = tmp_path / "data" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "coverage-legacy-links.json").write_text(json.dumps({"I3": ["rec_bapt_jan", "missing"]}),
                                                       encoding="utf-8")
    con = connect_db(db_path, read_only=False)
    try:
        assert _row(con, root, "I3")["zapisy"] == []
        assert _row(con, root, "I3", legacy_before=[{"gid": "I3"}])["zapisy"] == ["rec_bapt_jan"]
    finally:
        con.close()


def test_coverage_derives_current_own_and_matching_group_records(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        cards = [{"matches": {"I3": "vlastni"}, "records": ["rec_bapt_jan"]},
                 {"matches": {"I3": "skupina"},
                  "records": ["lhota_baptism_anna_nova_1900", "lhota_baptism_josef_novak_1900"]}]
        con.execute("UPDATE persons SET extra_json=? WHERE id='I2'", (json.dumps({"side_notes": cards}),))
        con.execute("UPDATE person_computed SET primary_kekule=NULL, birth_year=1900 WHERE person_id='I3'")
        for rec in cards[1]["records"]:
            con.execute("INSERT INTO records(id,kind,title,source_file) VALUES (?,'other','other','test')", (rec,))
        assert _row(con, root, "I3")["zapisy"] == ["rec_bapt_jan", "lhota_baptism_anna_nova_1900"]
    finally:
        con.close()


def test_coverage_does_not_count_relationship_proof_as_person_record(tmp_path):
    root, db_path = _seed_family(tmp_path)
    con = connect_db(db_path, read_only=False)
    try:
        con.execute("INSERT INTO person_records(person_id,record_id,via,role) "
                    "VALUES ('I3','rec_bapt_jan','relationship','mother')")
        assert _row(con, root, "I3")["zapisy"] == []
    finally:
        con.close()
