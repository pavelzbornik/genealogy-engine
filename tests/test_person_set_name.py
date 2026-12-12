"""Update a person's primary given_name, surname, full_name and optional slug without hand-editing data/persons."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.audit import check_links
from engine.core.batch import run_manifest
from engine.core.db import connect_db, default_db_path, sync_db
from engine.core.edits import set_person_name, upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle


def _workspace(tmp_path: Path) -> str:
    ws = tmp_path / "ws"
    init_workspace(
        str(ws),
        project_id="ws",
        name="WS",
        locale="cs",
        root_name="Jan Novák",
        root_sex="M",
        root_birth_year=1890,
    )
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "SOA", "portal": "ebadatelna", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "CZ", "jurisdictions": []})
    apply_record_bundle(root, {
        "record": {
            "id": "rec_1",
            "volume_id": "vol_x",
            "kind": "baptism",
            "date": "1820-05-10",
            "title": "Křest",
            "summary": "Křest.",
            "transcription": {"orig": "Anna Maria"},
        },
        "new_persons": [
            {"id": "I2", "given_name": "Maria", "surname": "Anna", "full_name": "Maria Anna", "slug": "maria-anna-473", "sex": "F"},
            {"id": "I3", "given_name": "", "surname": "Georg", "full_name": "Georg", "slug": "georg", "sex": "M"},
            {"id": "I4", "given_name": "Katharina", "surname": "Katharina", "full_name": "Katharina Katharina", "sex": "F"},
            {"id": "I5", "given_name": "František", "surname": "", "full_name": "František", "sex": "M"},
            {"id": "I6", "given_name": "Johann", "surname": "Novak", "full_name": "Johann Novak", "sex": "M"},
        ],
        "events": [
            {
                "id": "ev_b2",
                "kind": "baptism",
                "date": "1820-05-10",
                "place_id": "pl_x",
                "participants": [
                    {"person_id": "I2", "role": "principal"},
                    {"person_id": "I3", "role": "father"},
                    {"person_id": "I4", "role": "mother"},
                ],
            },
        ],
    })
    return root


def _person(root: str, pid: str) -> dict:
    return read_json(CanonicalStore(root).person_shard_path(pid), {})[pid]


def _db_person(root: str, pid: str) -> dict:
    con = connect_db(default_db_path(root), read_only=True)
    try:
        row = con.execute(
            "SELECT given_name, surname, full_name, maiden_surname, slug, name_variants_json FROM persons WHERE id = ?",
            (pid,),
        ).fetchone()
        return dict(row)
    finally:
        con.close()


def test_set_name_updates_sharded_json_and_sqlite(tmp_path: Path):
    root = _workspace(tmp_path)
    res = set_person_name(root, "I2", given_name="Anna Maria", surname="Krause")
    assert res["id"] == "I2"
    assert res["given_name"] == "Anna Maria"
    assert res["surname"] == "Krause"
    assert res["full_name"] == "Anna Maria Krause"
    assert res["previous"]["given_name"] == "Maria"
    assert res["previous"]["surname"] == "Anna"
    assert res["previous"]["full_name"] == "Maria Anna"
    # Broken/subset placeholder "Maria Anna" is NOT auto-added to name_variants
    assert res["added_variant"] is None

    p = _person(root, "I2")
    assert p["given_name"] == "Anna Maria"
    assert p["surname"] == "Krause"
    assert p["full_name"] == "Anna Maria Krause"
    assert p.get("name_variants", []) == []

    db_p = _db_person(root, "I2")
    assert db_p["given_name"] == "Anna Maria"
    assert db_p["surname"] == "Krause"
    assert db_p["full_name"] == "Anna Maria Krause"


def test_set_name_partial_update_keeps_other_field(tmp_path: Path):
    root = _workspace(tmp_path)
    # Only set surname for František (given_name already "František", surname "")
    res = set_person_name(root, "I5", surname="Valenta")
    assert res["given_name"] == "František"
    assert res["surname"] == "Valenta"
    assert res["full_name"] == "František Valenta"
    # Old name had empty surname -> broken placeholder -> not added as variant
    assert res["added_variant"] is None


def test_set_name_auto_keeps_non_placeholder_old_name_as_variant(tmp_path: Path):
    root = _workspace(tmp_path)
    # Changing a real name "Johann Novak" -> "Jan Novák" preserves "Johann Novak" in name_variants by default
    res = set_person_name(root, "I6", given_name="Jan", surname="Novák")
    assert res["added_variant"] == "Johann Novak"
    variants = _person(root, "I6").get("name_variants") or []
    assert any((v.get("name") if isinstance(v, dict) else v) == "Johann Novak" for v in variants)


def test_set_name_keep_variant_flags_override_default(tmp_path: Path):
    root = _workspace(tmp_path)
    # Force keep even for broken placeholder
    res1 = set_person_name(root, "I4", given_name="Katharina", surname="Korbel", keep_variant=True)
    assert res1["added_variant"] == "Katharina Katharina"
    # Force no-keep even for real name
    res2 = set_person_name(root, "I6", given_name="Jan", surname="Novák", keep_variant=False)
    assert res2["added_variant"] is None
    assert _person(root, "I6").get("name_variants", []) == []


def test_set_name_explicit_slug_and_refresh_slug_preserve_legacy_id_and_warn_links(tmp_path: Path):
    root = _workspace(tmp_path)
    # Create a story and a person note linking to the old slug
    story_path = Path(root) / "data" / "pribehy" / "rod.md"
    story_path.parent.mkdir(parents=True, exist_ok=True)
    story_path.write_text("# Rod\n\nViz [Maria Anna](/osoba/maria-anna-473/).\n", encoding="utf-8")
    p3_shard = CanonicalStore(root).person_shard_path("I3")
    p3_data = read_json(p3_shard, {})
    p3_data["I3"]["notes"] = "Manželka [Anna](/osoba/maria-anna-473/)."
    write_json_atomic(p3_shard, p3_data)

    res = set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", refresh_slug=True)
    assert res["slug"] == "anna-maria-krause-1820"
    assert res["previous"]["slug"] == "maria-anna-473"
    p2 = _person(root, "I2")
    assert p2["slug"] == "anna-maria-krause-1820"
    assert "maria-anna-473" in (p2.get("legacy_ids") or [])
    # Warnings should mention both the story and I3's notes
    assert any("data/pribehy/rod.md" in w for w in res["warnings"])
    assert any("I3" in w for w in res["warnings"])

    # Existing links to /osoba/maria-anna-473/ must still pass audit check_links because legacy_ids holds it
    sync_db(root)
    con = connect_db(default_db_path(root), read_only=True)
    try:
        broken = [f for f in check_links(con, root) if f.code == "broken_internal_link"]
        assert broken == []
    finally:
        con.close()


def test_set_name_slug_collision_and_validation(tmp_path: Path):
    root = _workspace(tmp_path)
    with pytest.raises(ValueError, match="already used"):
        set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", slug="georg")
    with pytest.raises(ValueError, match="ASCII"):
        set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", slug="anna mária")
    with pytest.raises(ValueError, match="both"):
        set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", slug="anna-krause", refresh_slug=True)
    with pytest.raises(ValueError, match="Unknown person"):
        set_person_name(root, "NOBODY", given_name="Anna", surname="Krause")
    with pytest.raises(ValueError, match="at least one"):
        set_person_name(root, "I2")


def test_set_name_maiden_surname_and_full_name_only(tmp_path: Path):
    root = _workspace(tmp_path)
    res = set_person_name(root, "I3", full_name="Georg Krause")
    assert res["given_name"] == "Georg"
    assert res["surname"] == "Krause"
    assert res["full_name"] == "Georg Krause"

    res2 = set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", maiden_surname="Nováková")
    assert _person(root, "I2")["maiden_surname"] == "Nováková"
    assert _db_person(root, "I2")["maiden_surname"] == "Nováková"


def test_cli_and_batch(tmp_path: Path, capsys):
    root = _workspace(tmp_path)
    assert main([
        "--root", root, "person", "set-name", "I2",
        "--given", "Anna Maria", "--surname", "Krause", "--refresh-slug",
    ]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["full_name"] == "Anna Maria Krause"
    assert out["slug"] == "anna-maria-krause-1820"

    # Error exit code 2 on unknown person
    assert main(["--root", root, "person", "set-name", "NOBODY", "--surname", "X"]) == 2
    capsys.readouterr()

    # Batch op support
    res = run_manifest(root, {"steps": [
        {"op": "person set-name", "person_id": "I5", "surname": "Valenta", "refresh_slug": True},
    ]})
    assert res["ok"] is True, res
    p5 = _person(root, "I5")
    assert p5["full_name"] == "František Valenta"
    assert p5["slug"] == "frantisek-valenta"


def test_refresh_slug_ignores_superseded_birth_events(tmp_path: Path):
    root = _workspace(tmp_path)
    # Add a superseded birth event with an earlier year (1800) alongside the accepted 1820 baptism for I2
    apply_record_bundle(root, {
        "record": {
            "id": "rec_old",
            "volume_id": "vol_x",
            "kind": "birth",
            "date": "1800-01-01",
            "title": "Old",
            "summary": "Superseded birth.",
            "transcription": {"orig": "Anna"},
        },
        "events": [
            {
                "id": "ev_b2_old",
                "kind": "birth",
                "status": "superseded",
                "date": "1800-01-01",
                "place_id": "pl_x",
                "participants": [{"person_id": "I2", "role": "principal"}],
            },
        ],
    })
    res = set_person_name(root, "I2", given_name="Anna Maria", surname="Krause", refresh_slug=True)
    assert res["slug"] == "anna-maria-krause-1820"
