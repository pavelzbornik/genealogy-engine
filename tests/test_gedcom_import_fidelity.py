"""GEDCOM sources, citations, shared notes and media brought into a workspace. All data is invented."""
from __future__ import annotations

import hashlib
import json
import shutil
import socket
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.core.gedcom_package as gp
from engine.core.db import default_db_path, sync_db
from engine.core.gedcom_fidelity import account
from engine.core.gedcom_package import open_package
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace

FIXTURE = ROOT / "tests" / "fixtures" / "gedcom" / "fidelity-551.ged"
SLUG = "fidelity-551"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def _decoder(monkeypatch):
    """A stand-in for the optional decoder so the default gate needs no imaging library."""
    def decode(path):
        res = gp.check_image(path, profile="local", decoder=lambda p: ("x", 0, 0))
        if b"BROKEN" in Path(path).read_bytes():
            raise ValueError("damaged")
        return res["format"], res["width"], res["height"]
    monkeypatch.setattr(gp, "_pillow_decoder", lambda: decode)


def _images():
    from test_gedcom_images import JPEG, png
    return JPEG, png()


def _folder(tmp_path, text=None):
    folder = tmp_path / "export"
    (folder / "media").mkdir(parents=True)
    if text is None:
        shutil.copy(str(FIXTURE), str(folder / f"{SLUG}.ged"))
    else:
        (folder / f"{SLUG}.ged").write_text(text, encoding="utf-8")
    jpeg, png = _images()
    (folder / "media" / "mill.jpg").write_bytes(jpeg)
    (folder / "media" / "tobias.png").write_bytes(png)
    (folder / "media" / "wedding.jpg").write_bytes(jpeg)
    (folder / "media" / "hester-letter.pdf").write_bytes(b"%PDF-1.4\n")
    return folder


def _ws(tmp_path, name="ws"):
    ws = tmp_path / name
    init_workspace(str(ws), project_id="fenwick", name="The Fenwicks", locale="en", build_db=False)
    return ws


def _json(ws, rel, default=None):
    p = ws / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _records(ws):
    out = {}
    for p in (ws / "data" / "records").glob("*.json"):
        out.update(json.loads(p.read_text(encoding="utf-8")))
    return out


def _events(ws):
    out = {}
    for p in (ws / "data" / "events").rglob("*.json"):
        out.update(json.loads(p.read_text(encoding="utf-8")))
    return out


def _evidence(ws, person, kind):
    for ev in _events(ws).values():
        if ev["kind"] == kind and any(p["person_id"] == person for p in ev["participants"]):
            return ev["evidence"]
    raise AssertionError(f"no {kind} for {person}")


def _hash_tree(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_sources_become_private_referenced_volumes(tmp_path):
    ws = _ws(tmp_path)
    res = import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    vols = _json(ws, "data/volumes.json")
    ged = {k: v for k, v in vols.items() if k.startswith("ged_")}
    assert sorted(ged) == [f"ged_{SLUG}_notes", f"ged_{SLUG}_s1", f"ged_{SLUG}_s2", f"ged_{SLUG}_s3",
                           f"ged_{SLUG}_s4"]
    s1 = ged[f"ged_{SLUG}_s1"]
    assert s1["title"] == "Ashgrove parish register, baptisms 1770-1812"
    assert s1["archive"] == "Ashgrove County Record Office"
    assert s1["portal"] == "gedcom" and s1["kind"] == "external_tree"
    assert s1["extra"]["call_number"] == "PR/ASH/1" and s1["extra"]["author"] == "Parish of St Brannoc, Ashgrove"
    assert s1["extra"]["cited_by"] == {"file": f"{SLUG}.ged", "xref": "@S1@"}
    assert s1["extra"].get("public") is not True
    assert ged[f"ged_{SLUG}_s2"]["extra"]["note"] == "Kept by the Lorne branch of the family."
    assert res["fidelity"]["categories"]["sources"] == {"read": 4, "mapped": 4, "skipped": 0, "flagged": 0}


def test_citations_become_cited_records_with_quality(tmp_path):
    ws = _ws(tmp_path)
    res = import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    recs = {k: v for k, v in _records(ws).items() if k.startswith("ged_")}
    assert len(recs) == 7
    assert all(r["extraction_state"] == "cited" and r["read_by"] == "GEDCOM import" for r in recs.values())
    entry = next(r for r in recs.values() if r["title"] == "fol. 12, entry 4")
    assert entry["volume_id"] == f"ged_{SLUG}_s1" and entry["kind"] == "birth"
    assert entry["transcription"]["orig"] == "Tobias son of Edmund Fenwick miller and Mirela his wife"
    birth = _evidence(ws, "I1", "birth")
    assert birth[0]["record_id"] == entry["id"] and birth[0]["confidence"] == "doc"
    assert _evidence(ws, "I4", "birth")[0]["record_id"] == entry["id"]          # one entry, cited twice
    assert _evidence(ws, "I3", "birth")[0]["confidence"] == "prob"
    death = {e["confidence"] for e in _evidence(ws, "I1", "death")}
    assert death == {"fam", "mh"}                                                # Bible QUAY 1 + recollection
    recollection = next(r for r in recs.values() if r["volume_id"] == f"ged_{SLUG}_notes")
    assert recollection["title"] == "Recollection of his granddaughter"
    assert _evidence(ws, "I1", "marriage")[0]["confidence"] == "doc"
    assert _evidence(ws, "I2", "birth") == [{"record_id": None, "confidence": "mh", "note": f"{SLUG}.ged"}]
    links = _json(ws, "data/legacy_record_links.json", [])
    flyleaf = next(r for r in recs.values() if r["title"] == "flyleaf")
    assert {"person_id": "I1", "record_id": flyleaf["id"], "origin": "gedcom"} in links
    # cited events sit in their record's volume file, as record apply places them
    assert (ws / "data" / "events" / "by-volume" / f"ged_{SLUG}_s1.json").is_file()
    assert res["fidelity"]["categories"]["citations"] == {"read": 9, "mapped": 8, "skipped": 0, "flagged": 1}


def test_shared_notes_and_report(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    res = import_gedcom_to_workspace(str(folder), str(ws))
    persons = {}
    for p in (ws / "data" / "persons").glob("*.json"):
        persons.update(json.loads(p.read_text(encoding="utf-8")))
    assert "green ledger" in persons["I1"]["notes"] and "The ledger is lost." in persons["I1"]["notes"]
    assert "@N1@" not in persons["I1"]["notes"]
    fid = res["fidelity"]
    assert fid["categories"]["notes"] == {"read": 1, "mapped": 1, "skipped": 0, "flagged": 0}
    assert fid["categories"]["media"] == {"read": 7, "mapped": 0, "skipped": 3, "flagged": 4}
    assert fid["categories"]["other"] == {"read": 4, "mapped": 0, "skipped": 0, "flagged": 4}
    assert {u["path"] for u in fid["unsupported"]} == {"HEAD.NOTE", "HEAD.SUBM", "INDI._MILT", "SUBM"}
    assert _json(ws, "data/gedcom-import.json") == json.loads(json.dumps(fid))
    again = account(open_package(str(folder), str(tmp_path / "w"), max_input_bytes=None), profile="local")
    assert again["categories"] == fid["categories"] and again["lines"] == fid["lines"]


def test_cited_records_stay_private_until_reviewed(tmp_path):
    from engine.core.book_model import build_book_model

    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    db = default_db_path(str(ws))
    with sqlite3.connect(db) as con:
        flags = {r[0] for r in con.execute("SELECT private FROM records WHERE id LIKE 'ged_%'")}
        assert flags == {1}
        con.row_factory = sqlite3.Row
        assert not [s for s in build_book_model(con, str(ws)).sources if s.record_id.startswith("ged_")]
    vols = _json(ws, "data/volumes.json")
    vols[f"ged_{SLUG}_s1"]["extra"]["public"] = True
    (ws / "data" / "volumes.json").write_text(json.dumps(vols), encoding="utf-8")
    sync_db(str(ws), db_path=db, force=True)
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        public = {r[0] for r in con.execute("SELECT id FROM records WHERE private = 0 AND id LIKE 'ged_%'")}
        assert public and all(r.startswith(f"ged_{SLUG}_s1_") for r in public)
        titles = {s.title for s in build_book_model(con, str(ws)).sources if s.record_id.startswith("ged_")}
        assert "Fol. 12, entry 4" in titles or "fol. 12, entry 4" in titles


def test_approved_media_become_private_documents(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    before = _hash_tree(folder)
    res = import_gedcom_to_workspace(str(folder), str(ws), approved_media=[
        {"path": "media/mill.jpg", "rights": "permitted", "caption": "The mill, from the family album"},
        {"path": "media/wedding.jpg", "rights": "permitted"},
        {"path": "media/tobias.png", "rights": "review_required"},
        {"path": "media/hester-letter.pdf", "rights": "permitted"},
        {"path": "../outside.jpg", "rights": "permitted"},
    ])
    assert _hash_tree(folder) == before
    docs = _json(ws, "data/documents.json")
    ged = {k: v for k, v in docs.items() if k.startswith("ged_")}
    assert len(ged) == 2
    mill = next(d for d in ged.values() if d["source"]["path"] == "media/mill.jpg")
    assert mill["caption"] == "The mill, from the family album" and mill["person_ids"] == ["I1"]
    assert mill["private"] is True and mill["approved_for_book"] is True
    assert mill["source"] == {"file": f"{SLUG}.ged", "path": "media/mill.jpg", "xref": "@M1@",
                              "title": "The Ashgrove mill about 1890", "supplied_by": "gedcom"}
    wedding = next(d for d in ged.values() if d["source"]["path"] == "media/wedding.jpg")
    assert wedding["caption"] == "Wedding day, invented sketch" and wedding["person_ids"] == ["I1", "I2"]
    copied = sorted((ws / "documents").glob("ged_*"))
    assert len(copied) == 2
    assert hashlib.sha256(copied[0].read_bytes()).hexdigest() in set(before.values())
    media = res["fidelity"]["categories"]["media"]
    assert media == {"read": 7, "mapped": 2, "skipped": 1, "flagged": 4}
    reasons = {(i["reason"]) for i in res["fidelity"]["issues"] if i["category"] == "media"}
    assert {"approval_refused"} <= reasons
    with sqlite3.connect(default_db_path(str(ws))) as con:
        assert not con.execute("SELECT 1 FROM documents WHERE id LIKE 'ged_%'").fetchall()


def test_extra_media_from_the_author(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    jpeg, _ = _images()
    (folder / "media" / "village.jpg").write_bytes(jpeg)
    res = import_gedcom_to_workspace(str(folder), str(ws), extra_media=[
        {"path": "media/village.jpg", "rights": "permitted", "caption": "Ashgrove, an invented drawing",
         "kind": "illustration"}])
    doc = next(d for d in _json(ws, "data/documents.json").values() if d["source"]["path"] == "media/village.jpg")
    assert doc["source"]["supplied_by"] == "author" and doc["person_ids"] == [] and doc["kind"] == "illustration"
    assert res["fidelity"]["categories"]["media"]["read"] == 8


RESTRICTED = (FIXTURE.read_text(encoding="utf-8")
              .replace("1 NAME Edmund /Fenwick/\n1 SEX M\n", "1 NAME Edmund /Fenwick/\n1 SEX M\n1 RESN privacy\n1 OBJE\n"
                       "2 FILE media/edmund.jpg\n3 FORM jpg\n")
              .replace("2 DATE 14 JUN 1810\n", "2 DATE 14 JUN 1810\n2 RESN confidential\n"))


def test_restricted_people_and_events_contribute_nothing(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path, RESTRICTED)
    jpeg, _ = _images()
    (folder / "media" / "edmund.jpg").write_bytes(jpeg)
    res = import_gedcom_to_workspace(str(folder), str(ws), approved_media=[
        {"path": "media/edmund.jpg", "rights": "permitted"}])
    recs = {k: v for k, v in _records(ws).items() if k.startswith("ged_")}
    assert not any(r["title"] == "fol. 40, entry 2" for r in recs.values())    # only the restricted birth cited it
    assert all(e["record_id"] is None for e in _evidence(ws, "I4", "birth"))
    entry = next(r for r in recs.values() if r["title"] == "fol. 12, entry 4")
    assert _evidence(ws, "I1", "birth")[0]["record_id"] == entry["id"]
    assert not any(d["source"]["path"] == "media/edmund.jpg" for d in _json(ws, "data/documents.json").values())
    fid = res["fidelity"]
    assert fid["categories"]["citations"] == {"read": 9, "mapped": 6, "skipped": 2, "flagged": 1}
    inv = dict(fid["inventory"])
    assert inv.pop("restricted_individuals") == ["@I4@"]          # the author's own view: who is withheld
    assert "@I4@" in inv.pop("individuals")                       # every record id, as agreed with publishing
    entries = inv.pop("entries")
    assert [e["role"] for e in entries if "edmund" in e["path"]] == ["withheld"]
    text = json.dumps({"issues": fid["issues"], "unsupported": fid["unsupported"], "inventory": inv})
    assert "@I4@" not in text and "edmund" not in json.dumps(inv["media_links"])
    from engine.core.gedcom_fidelity import redact
    assert "@" not in json.dumps(redact(fid)) and redact(fid)["summary"]["restricted_people"] == 1
    assert any(i["reason"] == "restricted" and i["category"] == "media" for i in fid["issues"])


def test_reimport_replaces_only_its_own_material(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    import_gedcom_to_workspace(str(folder), str(ws), approved_media=[
        {"path": "media/mill.jpg", "rights": "permitted"}, {"path": "media/wedding.jpg", "rights": "permitted"}])
    vols = _json(ws, "data/volumes.json")
    vols["vol_hand"] = {"title": "Hand-made register", "archive": "Town hall", "portal": "family"}
    (ws / "data" / "volumes.json").write_text(json.dumps(vols), encoding="utf-8")
    (ws / "data" / "records" / "vol_hand.json").write_text(json.dumps(
        {"rec_hand": {"volume_id": "vol_hand", "kind": "other", "title": "Kept"}}), encoding="utf-8")
    import_gedcom_to_workspace(str(folder), str(ws), approved_media=[{"path": "media/mill.jpg",
                                                                      "rights": "permitted"}])
    docs = {k: v for k, v in _json(ws, "data/documents.json").items() if k.startswith("ged_")}
    assert [d["source"]["path"] for d in docs.values()] == ["media/mill.jpg"]
    assert len(list((ws / "documents").glob("ged_*"))) == 1
    assert "vol_hand" in _json(ws, "data/volumes.json") and "rec_hand" in _records(ws)
    assert len({k for k in _records(ws) if k.startswith("ged_")}) == 7
    ids = [e["id"] for e in _events(ws).values()]
    assert len(ids) == len(set(ids))


def test_zip_package_imports_the_same_way(tmp_path):
    folder = _folder(tmp_path)
    z = tmp_path / "export.zip"
    with zipfile.ZipFile(str(z), "w") as zz:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                zz.write(str(p), p.relative_to(folder).as_posix())
    a = import_gedcom_to_workspace(str(folder), str(_ws(tmp_path, "a")))["fidelity"]
    b = import_gedcom_to_workspace(str(z), str(_ws(tmp_path, "b")))["fidelity"]
    assert a["categories"] == b["categories"] and a["lines"] == b["lines"]


def test_plain_tree_still_imports_and_refused_packages_stop(tmp_path):
    ws = _ws(tmp_path)
    res = import_gedcom_to_workspace(str(FIXTURE), str(ws))
    assert res["counts"]["persons"] == 4
    assert res["fidelity"]["categories"]["media"]["flagged"] == 7          # nothing next to it is opened
    two = tmp_path / "two.zip"
    with zipfile.ZipFile(str(two), "w") as zz:
        zz.writestr("a.ged", FIXTURE.read_text(encoding="utf-8"))
        zz.writestr("b.ged", FIXTURE.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="multiple_trees"):
        import_gedcom_to_workspace(str(two), str(_ws(tmp_path, "w2")))


def test_engine_export_round_trip_keeps_citations(tmp_path):
    from engine.core.db import connect_db
    from engine.core.export_gedcom import export_gedcom

    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        text = export_gedcom(con, privacy="full")
    finally:
        con.close()
    again = tmp_path / "again.ged"
    again.write_text(text, encoding="utf-8")
    ws2 = _ws(tmp_path, "ws2")
    res = import_gedcom_to_workspace(str(again), str(ws2))
    assert res["fidelity"]["categories"]["citations"]["mapped"] >= 7
    assert any(e["record_id"] for e in _evidence(ws2, "I1", "birth"))


def test_cli_accepts_packages_and_approvals(tmp_path, capsys):
    from engine.__main__ import main

    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    assert main(["--root", str(ws), "import", "gedcom", str(folder), "--approve-media", "media/mill.jpg"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["fidelity"]["categories"]["media"]["mapped"] == 1


# --- Review round 1 ----------------------------------------------------------------------------------------

def test_a_restricted_family_contributes_no_citations_or_photos(tmp_path):
    text = FIXTURE.read_text(encoding="utf-8").replace(
        "0 @F1@ FAM\n1 HUSB @I1@\n", "0 @F1@ FAM\n1 RESN privacy\n1 SOUR @S3@\n2 PAGE roll 2\n1 HUSB @I1@\n")
    ws = _ws(tmp_path)
    res = import_gedcom_to_workspace(str(_folder(tmp_path, text)), str(ws), approved_media=[
        {"path": "media/wedding.jpg", "rights": "permitted"}])
    assert not any(r["title"] in ("roll 2", "fol. 33") for r in _records(ws).values())
    assert not any(d["source"]["path"] == "media/wedding.jpg" for d in _json(ws, "data/documents.json").values())
    fid = res["fidelity"]
    assert "@F1@" not in json.dumps({k: fid[k] for k in ("issues", "unsupported")})
    assert "@F1@" not in json.dumps(fid["inventory"]["media_links"])


def test_unreviewed_citations_show_no_text_on_the_website(tmp_path):
    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    db = default_db_path(str(ws))
    with sqlite3.connect(db) as con:
        rows = con.execute("SELECT title, summary, orig_text, date_iso, year, date_text FROM records "
                           "WHERE id LIKE 'ged_%'").fetchall()
        assert rows and all(r == ("", "", "", None, None, "") for r in rows)
        vols = con.execute("SELECT id, title, archive, description, extra_json FROM volumes "
                           "WHERE id LIKE 'ged_%'").fetchall()
        assert all(v[1] == v[0] and v[2] == "" and "Ashgrove" not in v[4] for v in vols)
        hits = con.execute("SELECT entity_type FROM search_fts WHERE search_fts MATCH 'Recollection'").fetchall()
        assert hits and {h[0] for h in hits} == {"private_record"}
    vols = _json(ws, "data/volumes.json")
    vols[f"ged_{SLUG}_s1"]["extra"]["public"] = True
    (ws / "data" / "volumes.json").write_text(json.dumps(vols), encoding="utf-8")
    sync_db(str(ws), db_path=db)
    with sqlite3.connect(db) as con:
        titles = {r[0] for r in con.execute(f"SELECT title FROM records WHERE volume_id = 'ged_{SLUG}_s1'")}
        assert "fol. 12, entry 4" in titles
        assert con.execute(f"SELECT title FROM volumes WHERE id = 'ged_{SLUG}_s1'").fetchone()[0].startswith("Ashgrove")
        still = con.execute(f"SELECT title FROM records WHERE volume_id = 'ged_{SLUG}_notes'").fetchone()[0]
        assert still == ""


def test_a_refused_merge_changes_nothing(tmp_path):
    ws = _ws(tmp_path)
    folder = _folder(tmp_path)
    import_gedcom_to_workspace(str(folder), str(ws))
    shard = next((ws / "data" / "persons").glob("*.json"))
    people = json.loads(shard.read_text(encoding="utf-8"))
    for person in people.values():
        person["given_name"] = "Edited by hand"
    shard.write_text(json.dumps(people), encoding="utf-8")
    before = _hash_tree(ws / "data")
    with pytest.raises(ValueError, match="earlier GEDCOM import"):
        import_gedcom_to_workspace(str(folder), str(ws), replace_existing=False)
    assert _hash_tree(ws / "data") == before


def test_a_photo_only_merge_never_overwrites_documents(tmp_path):
    ws = _ws(tmp_path)
    jpeg, _ = _images()
    folder = tmp_path / "photos"
    (folder / "media").mkdir(parents=True)
    (folder / "media" / "a.jpg").write_bytes(jpeg)
    (folder / "t.ged").write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME Wren /Ashby/\n1 BIRT\n2 DATE 1801\n"
        "1 OBJE\n2 FILE media/a.jpg\n3 FORM jpg\n0 TRLR\n", encoding="utf-8")
    import_gedcom_to_workspace(str(folder), str(ws), approved_media=[
        {"path": "media/a.jpg", "rights": "permitted", "caption": "First"}])
    with pytest.raises(ValueError, match="earlier GEDCOM import"):
        import_gedcom_to_workspace(str(folder), str(ws), replace_existing=False, approved_media=[
            {"path": "media/a.jpg", "rights": "permitted", "caption": "Second"}])
    assert [d["caption"] for d in _json(ws, "data/documents.json").values()] == ["First"]


def test_sources_differing_only_in_case_stay_apart(tmp_path):
    text = ("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n0 @S1@ SOUR\n1 TITL Upper\n0 @s1@ SOUR\n1 TITL Lower\n"
            "0 @notes@ SOUR\n1 TITL Called notes\n"
            "0 @I1@ INDI\n1 NAME Wren /Ashby/\n1 BIRT\n2 DATE 1801\n2 SOUR @S1@\n2 SOUR @s1@\n2 SOUR Hearsay\n"
            "2 SOUR @notes@\n0 TRLR\n")
    ws = _ws(tmp_path)
    p = tmp_path / "case.ged"
    p.write_text(text, encoding="utf-8")
    import_gedcom_to_workspace(str(p), str(ws))
    vols = {k: v for k, v in _json(ws, "data/volumes.json").items() if k.startswith("ged_")}
    assert sorted(v["title"] for v in vols.values()) == sorted(
        ["Upper", "Lower", "Called notes", "Citations without a source record"])
    assert len({r["volume_id"] for r in _records(ws).values()}) == 4


def test_the_author_still_reads_unreviewed_citations_locally(tmp_path):
    from engine.core.db import connect_db
    from engine.core.reports import record_report

    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rid = next(k for k, v in _records(ws).items() if v["title"] == "fol. 12, entry 4")
        rec = record_report(con, rid)[0]
        assert rec["title"] == "fol. 12, entry 4" and "Edmund Fenwick" in rec["orig_text"]
    finally:
        con.close()


def test_citations_stay_withheld_when_their_volume_entry_is_gone(tmp_path):
    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    vols = _json(ws, "data/volumes.json")
    for vid in [k for k in vols if k.startswith("ged_")]:
        del vols[vid]
    (ws / "data" / "volumes.json").write_text(json.dumps(vols), encoding="utf-8")
    db = default_db_path(str(ws))
    sync_db(str(ws), db_path=db, force=True)
    with sqlite3.connect(db) as con:
        rows = con.execute("SELECT title, date_iso, year, date_text FROM records WHERE id LIKE 'ged_%'").fetchall()
        assert rows and all(r == ("", None, None, "") for r in rows)
        types = {r[0] for r in con.execute("SELECT entity_type FROM search_fts WHERE entity_id LIKE 'ged_%'")}
        assert types == {"private_record"}


def test_a_broad_record_query_still_shows_withheld_titles_to_the_author(tmp_path):
    from engine.core.db import connect_db
    from engine.core.reports import record_report

    ws = _ws(tmp_path)
    import_gedcom_to_workspace(str(_folder(tmp_path)), str(ws))
    con = connect_db(default_db_path(str(ws)), read_only=True)
    try:
        rows = record_report(con, "ged_")
        assert len(rows) > 5 and "fol. 12, entry 4" in {r["title"] for r in rows}
    finally:
        con.close()
