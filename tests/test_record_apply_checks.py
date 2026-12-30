"""record apply: id rules, slugs for new persons and profile URLs, and renaming a person id."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.db import default_db_path
from engine.core.edits import upsert_registry
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, read_json
from engine.core.writer import ValidationError, apply_record_bundle


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale="fr", root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1890)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    return root


def _baptism(rec_id, person, year="1772", **record):
    rec = {"id": rec_id, "volume_id": "vol_x", "kind": "baptism", "date": f"{year}-03-02",
           "title": "Baptême", "summary": "Baptême.", "transcription": {"orig": "Le deux mars"}}
    rec.update(record)
    return {
        "record": rec,
        "new_persons": [person],
        "events": [{"id": f"ev_{rec_id}", "kind": "baptism", "date": f"{year}-03-02", "place_id": "pl_x",
                    "participants": [{"person_id": person["id"], "role": "principal"}]}],
    }


def _computed(root, pid):
    con = sqlite3.connect(default_db_path(root))
    con.row_factory = sqlite3.Row
    try:
        return dict(con.execute("SELECT * FROM person_computed WHERE person_id=?", (pid,)).fetchone())
    finally:
        con.close()


def _person(root, pid):
    return read_json(CanonicalStore(root).person_shard_path(pid), {}).get(pid)


def test_record_apply_rejects_non_ascii_ids(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_é", {"id": "ad38_françois_bourne_1772", "full_name": "François Bourne", "sex": "M"})
    bundle["events"][0]["id"] = "ev_baptême"
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    bad = {e["message"].split("'")[1] for e in exc.value.errors if e["code"] == "invalid_id"}
    assert bad == {"ad38_françois_bourne_1772", "rec_é", "ev_baptême"}
    assert "ad38_francois_bourne_1772" in str(exc.value)


def test_record_apply_gives_new_persons_a_readable_unique_slug(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_1", {"id": "ad38_bourne_1", "full_name": "François Bourne", "sex": "M"}))
    apply_record_bundle(root, _baptism("rec_2", {"id": "ad38_bourne_2", "full_name": "François Bourne", "sex": "M"},
                                       year="1772"), allow_homonym=True)
    apply_record_bundle(root, _baptism("rec_3", {"id": "ad38_bourne_3", "given_name": "Anne", "surname": "Bourne",
                                                 "sex": "F", "slug": "anne-b"}))
    assert _person(root, "ad38_bourne_1")["slug"] == "francois-bourne-1772"
    assert _person(root, "ad38_bourne_2")["slug"] == "francois-bourne-1772-2"
    # A slug the bundle gives is kept.
    assert _person(root, "ad38_bourne_3")["slug"] == "anne-b"


def test_record_apply_rejects_a_slug_already_taken(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_1", {"id": "P1", "full_name": "Anne Bourne", "sex": "F", "slug": "anne"}))
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, _baptism("rec_2", {"id": "P2", "full_name": "Marie Roux", "sex": "F",
                                                     "slug": "anne"}))
    assert [e["code"] for e in exc.value.errors] == ["duplicate_slug"]


def test_profile_url_falls_back_to_the_id_like_the_web(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_1", {"id": "P1", "name_status": {"kind": "unknown"}, "sex": "F"}))
    # No name, so no slug: the URL uses the id, as the web's personUrl does.
    assert _person(root, "P1").get("slug") is None
    assert _computed(root, "P1")["profile_url"] == "/parent/P1/"


def test_person_rename_id_moves_every_reference(tmp_path, capsys):
    root = _workspace(tmp_path)
    old, new = "ad38_françois_bourne_1772", "ad38_francois_bourne_1772"
    store = CanonicalStore(root)
    # Written by hand: record apply now refuses this id.
    store.upsert_sharded_dict(store.person_shard_path(old), {old: {"id": old, "full_name": "François Bourne",
                                                                    "sex": "M", "slug": "francois-bourne"}})
    apply_record_bundle(root, {
        "record": {"id": "rec_m", "volume_id": "vol_x", "kind": "marriage", "date": "1800-01-02",
                   "title": "Mariage", "summary": "Mariage.", "transcription": {"orig": "Le deux janvier"}},
        "new_persons": [{"id": "P_bride", "full_name": "Anne Roux", "sex": "F"}],
        "events": [{"id": "ev_m", "kind": "marriage", "date": "1800-01-02", "place_id": "pl_x",
                    "participants": [{"person_id": old, "role": "groom"}, {"person_id": "P_bride", "role": "bride"}]}],
        "relationships": [{"id": "rel_m", "kind": "couple", "from_person_id": old, "to_person_id": "P_bride",
                           "role": "spouse"}],
    })
    assert main(["--root", root, "person", "rename-id", old, new]) == 0
    capsys.readouterr()
    assert _person(root, old) is None
    moved = _person(root, new)
    assert moved["id"] == new and moved["slug"] == "francois-bourne" and moved["full_name"] == "François Bourne"
    assert moved["legacy_ids"] == [old]
    con = sqlite3.connect(default_db_path(root))
    try:
        assert con.execute("SELECT person_id FROM event_participants WHERE event_id='ev_m' AND role='groom'"
                           ).fetchone() == (new,)
        assert con.execute("SELECT from_person_id FROM relationships WHERE id='rel_m'").fetchone() == (new,)
    finally:
        con.close()


def test_person_rename_id_refuses_bad_or_taken_ids(tmp_path, capsys):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_1", {"id": "P1", "full_name": "Anne Bourne", "sex": "F"}))
    assert main(["--root", root, "person", "rename-id", "P1", "P_é"]) == 2
    assert "ASCII" in capsys.readouterr().err
    assert main(["--root", root, "person", "rename-id", "P1", "I1"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert main(["--root", root, "person", "rename-id", "nobody", "P9"]) == 2
    assert "Unknown person" in capsys.readouterr().err


def test_record_apply_warns_when_the_text_names_an_officiant_or_godparent_not_extracted(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                      transcription={"orig": "Baptisé Jean, parrain Pierre Bard, Guerraz vicaire"})
    res = apply_record_bundle(root, bundle)
    assert sorted(w.split("'")[1] for w in res["warnings"]) == ["parrain", "vicaire"]
    assert any("officiant" in w for w in res["warnings"])


def test_missing_address_message_quotes_the_mention(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                      summary="Baptême de Jean, né au hameau de Ruche.")
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    msg = next(e["message"] for e in exc.value.errors if e["code"] == "missing_address_id")
    assert "hameau de Ruche" in msg
    assert "čp." not in msg


def test_missing_address_reads_the_original_text(tmp_path):
    # French acts keep the text in `orig` with no translation, so the hamlet is only there.
    root = _workspace(tmp_path)
    for i, orig in enumerate(["fille de jean grisolet habitans de Ruche hameau de cette paroisse",
                              "Jean Exemple, propriétaire domicilié au lieu de la Loire à Saint-Exemple",
                              "Michel Exemple, tisserand, résidant au bourg de Saint-Exemple",
                              "cultivateur au lieu dit les Granges",
                              "domicilié au\nlieu de la Loire", "née au lieu du Chirat",
                              "décédé au lieu des Granges", "demeurant au lieu de la Loire",
                              "résidant au lieu du Loi", "habitans au lieu de Giriat"]):
        bundle = _baptism(f"rec_{i}", {"id": f"P{i}", "full_name": "Jean Roux", "sex": "M"},
                          transcription={"orig": orig})
        with pytest.raises(ValidationError) as exc:
            apply_record_bundle(root, bundle)
        assert "missing_address_id" in [e["code"] for e in exc.value.errors], orig


def test_missing_address_ignores_the_town_hall_and_instead_of(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                      transcription={"orig": "N° 14. Sont comparus en la maison commune, au lieu de signer ils ont "
                                             "fait leur marque, habitant du lieu de Goncelin, domiciliés au "
                                             "Bourg-d’Oisans. Il faut lire Marguerite au lieu de Marie, et le "
                                             "treize au lieu du douze mars, âgé de dix-neuf au lieu de dix-huit ans, "
                                             "lire neveu au lieu de fils, le neuf au lieu du huit"})
    apply_record_bundle(root, bundle)


def test_address_patterns_scan_the_original_text_only_for_tuned_adapters():
    from engine.core.extraction import address_mention
    from engine.core.ontology import load_ontology
    ont = load_ontology(("cz", "it", "fr"))
    # Czech and Italian patterns were written for summaries and translations, not for the original.
    assert address_mention("", ont, orig="zápis No 3; per via di matrimonio") is None
    assert address_mention("Narozen v čp. 81", ont) == "čp. 81"
    assert address_mention("", ont, orig="habitant au hameau de Ruche") == "hameau de Ruche"


@pytest.mark.parametrize("text", [
    "Petice č. 412345 u federálního soudu, naturalizace Jana Exempla",
    "Osvědčení č. 4521 vydáno 1941",
    "Zertifikat Nr. 88 ausgestellt",
    "certificate No. 5512 issued at the port",
    "Rok podle záhlaví na snímek č. 123",
    "frame No. 45 of the film",
    "image Nr. 12, scan č. 7",
    "Zapsáno 10/IV 22 dle úmrtního listu",
    "Zapsáno 10. dubna 1922 podle úmrtního listu",
    "Rok podle záhlaví „Anno 1739“ na snímku 85",
    "zapsáno dne Nr. 10/IV 1922",
])
def test_address_mention_skips_numbers_that_are_not_houses(text):
    from engine.core.extraction import address_mention
    from engine.core.ontology import load_ontology
    assert address_mention(text, load_ontology(("cz", "fr"))) is None


@pytest.mark.parametrize("text, mention", [
    ("Narozen v č. 12", "č. 12"),
    ("Narozen v čp. 81", "čp. 81"),
    ("living at No. 5 Main Street", "No. 5 Main Street"),
    ("wohnhaft Nr. 7", "Nr. 7"),
    ("geboren im Haus 3", "Haus 3"),
    ("Zemřel v čp. 47/8", "čp. 47/8"),
])
def test_address_mention_still_finds_house_numbers(text, mention):
    from engine.core.extraction import address_mention
    from engine.core.ontology import load_ontology
    assert address_mention(text, load_ontology(("cz", "fr"))) == mention


def test_record_apply_warns_when_the_text_names_a_registered_address_left_unlinked(tmp_path):
    root = _workspace(tmp_path)
    upsert_registry(root, "addresses", "addr_x_ruche", {"place_id": "pl_x", "kind": "hamlet", "label": "Ruche",
                                                         "aliases": ["Ruchet"], "lat": 45.3, "lon": 5.9})
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                      transcription={"orig": "fils de Pierre Roux habitant au Ruchet, hameau de cette paroisse"})
    bundle["events"][0]["address_unresolved"] = "Lieu non identifié."
    res = apply_record_bundle(root, bundle)
    assert any("addr_x_ruche" in w and "Ruchet" in w for w in res["warnings"]), res["warnings"]
    bundle["new_persons"] = []
    bundle["events"][0]["address_id"] = "addr_x_ruche"
    res = apply_record_bundle(root, bundle)
    assert not any("addr_x_ruche" in w for w in res["warnings"])


def test_record_apply_cross_place_shared_house_number_does_not_false_warn(tmp_path):
    root = _workspace(tmp_path)
    upsert_registry(root, "places", "pl_y", {"name": "Písek"})
    upsert_registry(root, "addresses", "addr_x_81", {"place_id": "pl_x", "kind": "house", "label": "čp. 81"})
    upsert_registry(root, "addresses", "addr_y_81", {"place_id": "pl_y", "kind": "house", "label": "čp. 81"})
    bundle = _baptism(
        "rec_shared_81",
        {"id": "P1", "full_name": "Růžena Vzorová", "sex": "F"},
        transcription={"lang": "cs", "orig": "Lhota čp. 81; poznámka: sňatek v Písku"},
    )
    bundle["new_persons"].append({"id": "P2", "full_name": "Josef Král", "sex": "M"})
    bundle["events"][0]["address_id"] = "addr_x_81"
    bundle["events"].append({
        "id": "ev_mar_1",
        "kind": "marriage",
        "date": "1795-06-12",
        "date_mismatch_note": "Marginal marriage note",
        "place_id": "pl_y",
        "participants": [
            {"person_id": "P2", "role": "groom"},
            {"person_id": "P1", "role": "bride"},
        ],
    })
    res = apply_record_bundle(root, bundle)
    assert not any("addr_y_81" in w for w in res["warnings"]), res["warnings"]
    # Writer auto-populates given_name/surname for unambiguous two-word names and normalizes transcription.lang -> orig_lang.
    saved_person = _person(root, "P1")
    assert saved_person["given_name"] == "Růžena"
    assert saved_person["surname"] == "Vzorová"
    store = CanonicalStore(root)
    saved_rec = read_json(store.record_shard_path("vol_x"))["rec_shared_81"]
    assert saved_rec["transcription"]["orig_lang"] == "cs"
    assert "lang" not in saved_rec["transcription"]


def test_record_apply_does_not_missplit_complex_names_or_keep_stray_lang(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism(
        "rec_complex_names",
        {"id": "P1", "full_name": "Josef Král ml.", "sex": "M"},
        transcription={"lang": "de", "orig_lang": "cs", "orig": "Test"},
    )
    bundle["new_persons"].extend([
        {"id": "P2", "full_name": "Anna roz. Nováková", "sex": "F"},
        {"id": "P3", "full_name": "P. František Novotný", "sex": "M"},
    ])
    apply_record_bundle(root, bundle)
    for pid in ("P1", "P2", "P3"):
        p = _person(root, pid)
        assert not p.get("given_name") and not p.get("surname"), p
    store = CanonicalStore(root)
    saved_rec = read_json(store.record_shard_path("vol_x"))["rec_complex_names"]
    assert saved_rec["transcription"]["orig_lang"] == "cs"
    assert "lang" not in saved_rec["transcription"]



def test_record_apply_skips_address_warnings_covered_by_an_exception(tmp_path):
    root = _workspace(tmp_path)
    upsert_registry(root, "addresses", "addr_x_mercier", {"place_id": "pl_x", "kind": "hamlet", "label": "le Mercier",
                                                           "lat": 45.3, "lon": 5.9})
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Jean Roux", "sex": "M"},
                      transcription={"orig": "parrain Pierre Mercier"})
    bundle["events"][0]["address_unresolved"] = "Lieu non identifié."
    bundle["exceptions"] = [{"id": "exc_rec_1_mercier", "rule_id": "address_not_linked",
                             "entity_ids": ["addr_x_mercier", "rec_1"], "reason": "Mercier is the godfather's surname."}]
    res = apply_record_bundle(root, bundle)
    assert not any("addr_x_mercier" in w for w in res["warnings"]), res["warnings"]
    # Stored in data/exceptions.json, so a later apply without it in the bundle stays quiet too.
    bundle["new_persons"] = []
    del bundle["exceptions"]
    res = apply_record_bundle(root, bundle)
    assert not any("addr_x_mercier" in w for w in res["warnings"]), res["warnings"]

def test_record_apply_reserves_legacy_ids_and_new_ids_for_slugs(tmp_path):
    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    store.upsert_sharded_dict(store.person_shard_path("OLD"), {"OLD": {
        "id": "OLD", "full_name": "Old", "legacy_ids": ["francois-bourne-1772"]}})
    apply_record_bundle(root, _baptism("rec_1", {"id": "P1", "full_name": "François Bourne", "sex": "M"}))
    # The merged-away slug still opens OLD on the web, so the new person gets another one.
    assert _person(root, "P1")["slug"] == "francois-bourne-1772-2"
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, _baptism("rec_2", {"id": "P2", "full_name": "X", "sex": "M",
                                                     "slug": "francois-bourne-1772"}))
    assert [e["code"] for e in exc.value.errors] == ["duplicate_slug"]
    bundle = _baptism("rec_3", {"id": "P3", "full_name": "Y", "sex": "M", "slug": "P4"})
    bundle["new_persons"].append({"id": "P4", "full_name": "Z", "sex": "M"})
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    assert "duplicate_slug" in [e["code"] for e in exc.value.errors]


def test_person_rename_id_moves_side_references(tmp_path, capsys):
    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    store.upsert_sharded_dict(store.person_shard_path("P_é"), {"P_é": {"id": "P_é", "full_name": "Anne"}})
    anchor = read_json(store.person_shard_path("I1"))["I1"]
    anchor["side_notes"] = [{"name": "Anne", "linked": ["P_é"], "matches": {"P_é": "vlastni"}}]
    store.upsert_sharded_dict(store.person_shard_path("I1"), {"I1": anchor})
    store.upsert_sharded_dict(store.person_shard_path("P_é"), {"P_é": {
        "id": "P_é", "full_name": "Anne", "side_text": [{"anchor_id": "I1", "name": "Anne"}]}})
    store.upsert_sharded_dict(store.person_shard_path("P_x"), {"P_x": {
        "id": "P_x", "full_name": "X", "side_text": [{"anchor_id": "P_é", "name": "X"}]}})
    assert main(["--root", root, "person", "rename-id", "P_é", "P_e"]) == 0, capsys.readouterr().err
    card = _person(root, "I1")["side_notes"][0]
    assert card["linked"] == ["P_e"] and card["matches"] == {"P_e": "vlastni"}
    assert _person(root, "P_x")["side_text"][0]["anchor_id"] == "P_e"


def test_record_apply_self_id_slug_still_checks_collisions(tmp_path):
    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_1", {"id": "P1", "full_name": "Anne", "sex": "F", "slug": "P2"}))
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, _baptism("rec_2", {"id": "P2", "full_name": "Marie", "sex": "F", "slug": "P2"}))
    assert "duplicate_slug" in [e["code"] for e in exc.value.errors]


def test_record_apply_normalizes_string_transcription(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism(
        "rec_str_tr",
        {"id": "P_str_tr", "full_name": "Jan Novak", "sex": "M"},
        transcription="Anno 1772 die 2 Martii baptizatus est Joannes",
    )
    res = apply_record_bundle(root, bundle)
    assert res["record_id"] == "rec_str_tr"
    store = CanonicalStore(root)
    stored_rec = read_json(store.record_shard_path("vol_x"), {})["rec_str_tr"]
    assert stored_rec["transcription"] == {"orig": "Anno 1772 die 2 Martii baptizatus est Joannes"}
    con = sqlite3.connect(default_db_path(root))
    try:
        row = con.execute("SELECT orig_text, translation_text FROM records WHERE id=?", ("rec_str_tr",)).fetchone()
    finally:
        con.close()
    assert row == ("Anno 1772 die 2 Martii baptizatus est Joannes", "")


def test_record_apply_rejects_invalid_transcription_before_writing(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism(
        "rec_bad_tr",
        {"id": "P_bad_tr", "full_name": "Petr Kral", "sex": "M"},
        transcription=["line 1", "line 2"],
    )
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    assert "invalid_transcription" in [e["code"] for e in exc.value.errors]
    assert _person(root, "P_bad_tr") is None
    store = CanonicalStore(root)
    assert "rec_bad_tr" not in read_json(store.record_shard_path("vol_x"), {})


def test_db_sync_handles_string_transcription_defensively(tmp_path):
    from engine.core.db import sync_db

    root = _workspace(tmp_path)
    store = CanonicalStore(root)
    store.upsert_sharded_dict(
        store.record_shard_path("vol_x"),
        {
            "rec_legacy_str": {
                "id": "rec_legacy_str",
                "volume_id": "vol_x",
                "kind": "baptism",
                "title": "Legacy string transcription",
                "transcription": "Raw string text",
            }
        },
    )
    sync_db(root)
    con = sqlite3.connect(default_db_path(root))
    try:
        row = con.execute("SELECT orig_text FROM records WHERE id=?", ("rec_legacy_str",)).fetchone()
    finally:
        con.close()
    assert row == ("Raw string text",)


def test_record_apply_rejects_unknown_top_level_bundle_keys_with_hint(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_bad_key", {"id": "P_bk", "full_name": "Anna Novak", "sex": "F"})
    bundle["persons"] = bundle.pop("new_persons")
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    errs = [e for e in exc.value.errors if e["code"] == "unknown_bundle_key"]
    assert errs, exc.value.errors
    assert "persons" in errs[0]["message"]
    assert "new_persons" in errs[0]["message"]


def test_record_apply_hints_on_unknown_event_kind_and_invalid_role(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_bad_kind", {"id": "P_kind", "full_name": "Jan Kral", "sex": "M"})
    bundle["events"][0]["kind"] = "christening"
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    kind_errs = [e for e in exc.value.errors if e["code"] == "unknown_event_kind"]
    assert kind_errs
    assert "baptism" in kind_errs[0]["message"]
    assert "Allowed kinds:" in kind_errs[0]["message"]

    bundle2 = _baptism("rec_bad_role", {"id": "P_role", "full_name": "Jan Kral", "sex": "M"})
    bundle2["events"][0]["participants"][0]["role"] = "child"
    with pytest.raises(ValidationError) as exc2:
        apply_record_bundle(root, bundle2)
    role_errs = [e for e in exc2.value.errors if e["code"] == "invalid_role"]
    assert role_errs
    assert "principal" in role_errs[0]["message"]
    assert "Allowed roles:" in role_errs[0]["message"]


def test_record_apply_preserves_and_validates_new_person_external_ids(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism(
        "rec_ext_ok",
        {"id": "P_ext1", "full_name": "Jan Dvorak", "sex": "M", "external_ids": {"familysearch": "ABCD-123"}},
    )
    apply_record_bundle(root, bundle)
    assert _person(root, "P_ext1")["external_ids"] == {"familysearch": "ABCD-123"}

    # Duplicate familysearch ID against existing person is rejected before writing
    bundle_dup = _baptism(
        "rec_ext_dup",
        {"id": "P_ext2", "full_name": "Petr Dvorak", "sex": "M", "external_ids": {"familysearch": "ABCD-123"}},
    )
    with pytest.raises(ValidationError) as exc_dup:
        apply_record_bundle(root, bundle_dup)
    assert "duplicate_fs_id" in [e["code"] for e in exc_dup.value.errors]
    assert _person(root, "P_ext2") is None

    # Invalid familysearch ID format is rejected
    bundle_bad = _baptism(
        "rec_ext_bad",
        {"id": "P_ext3", "full_name": "Josef Dvorak", "sex": "M", "external_ids": {"familysearch": "not-valid"}},
    )
    with pytest.raises(ValidationError) as exc_bad:
        apply_record_bundle(root, bundle_bad)
    assert "invalid_fs_id" in [e["code"] for e in exc_bad.value.errors]
    assert _person(root, "P_ext3") is None


def test_record_coverage_handles_string_transcription(tmp_path, capsys):
    import json

    root = _workspace(tmp_path)
    bundle = _baptism(
        "rec_cov_str",
        {"id": "P_cov_str", "full_name": "Jan Novak", "sex": "M"},
        transcription="Le deux mars mil sept cent soixante douze",
    )
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    assert main(["--root", root, "record", "coverage", str(bundle_path)]) == 0
    assert "rec_cov_str" in capsys.readouterr().out


def test_reapply_protects_review_metadata(tmp_path):
    root = _workspace(tmp_path)
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Anne Bourne", "sex": "F"})
    metadata = dict(reading_confidence="uncertain", reading_review="council", reading_note="Faint",
                    read_by="AB", cause_of_death={"status": "blank"}, boxes=[[0, 0, 1, 1]],
                    crop_status="ready", custom={"flag": False})
    apply_record_bundle(root, dict(bundle, record={**bundle["record"], **metadata}))
    bundle.pop("new_persons")
    path = Path(CanonicalStore(root).record_shard_path("vol_x"))
    before = path.read_bytes()
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    assert all(field in str(exc.value) for field in metadata)
    assert path.read_bytes() == before


def test_reapply_refuses_duplicate_volume_or_partial_metadata(tmp_path):
    root = _workspace(tmp_path)
    upsert_registry(root, "volumes", "vol_y", {"title": "Y"})
    bundle = _baptism("rec_1", {"id": "P1", "full_name": "Anne Bourne", "sex": "F"},
                      custom={"flag": False, "source": "index"})
    apply_record_bundle(root, bundle)
    bundle.pop("new_persons")
    with pytest.raises(ValidationError, match="vol_x.json"):
        apply_record_bundle(root, dict(bundle, record=dict(bundle["record"], volume_id="vol_y")))
    assert not Path(CanonicalStore(root).record_shard_path("vol_y")).exists()
    with pytest.raises(ValidationError, match="custom.flag"):
        apply_record_bundle(root, dict(bundle, record=dict(bundle["record"], custom={"source": "index"})))


def test_reapply_accepts_omitted_default_date(tmp_path):
    root = _workspace(tmp_path)
    bundle = {"record": {"id": "rec_1", "kind": "index", "volume_id": "vol_x"}}
    apply_record_bundle(root, bundle)
    assert apply_record_bundle(root, bundle)["record_id"] == "rec_1"


def test_record_apply_help_uses_iso_not_raw(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["record", "apply", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert '"iso":' in out
    assert '"raw":' not in out


def test_record_apply_rejects_unknown_date_keys_with_hint(tmp_path):
    from engine.core.db import connect_db, default_db_path

    root = _workspace(tmp_path)
    bundle = _baptism("rec_raw_ev", {"id": "P_raw1", "full_name": "Anna Novak", "sex": "F"})
    bundle["events"][0]["date"] = {"raw": "1850-05-12", "year": 1850, "precision": "exact"}
    with pytest.raises(ValidationError) as exc:
        apply_record_bundle(root, bundle)
    errs = [e for e in exc.value.errors if e["code"] == "unknown_date_key"]
    assert errs, exc.value.errors
    assert "raw" in errs[0]["message"] and "iso" in errs[0]["message"]

    bundle2 = _baptism("rec_raw_rec", {"id": "P_raw2", "full_name": "Jan Novak", "sex": "M"})
    bundle2["record"]["date"] = {"raw": "1850-05-12", "year": 1850}
    with pytest.raises(ValidationError) as exc2:
        apply_record_bundle(root, bundle2)
    errs2 = [e for e in exc2.value.errors if e["code"] == "unknown_date_key"]
    assert errs2, exc2.value.errors
    assert "raw" in errs2[0]["message"] and "iso" in errs2[0]["message"]

    bundle3 = _baptism("rec_iso_ok", {"id": "P_iso", "full_name": "Karel Novak", "sex": "M"})
    bundle3["record"]["date"] = {"iso": "1850-05-12", "year": 1850, "month": 5, "day": 12, "precision": "exact"}
    bundle3["events"][0]["date"] = {"iso": "1850-05-12", "year": 1850, "month": 5, "day": 12, "precision": "exact"}
    apply_record_bundle(root, bundle3)
    con = connect_db(default_db_path(root), read_only=True)
    try:
        assert con.execute("SELECT date_iso FROM records WHERE id='rec_iso_ok'").fetchone()[0] == "1850-05-12"
        assert con.execute("SELECT date_iso FROM events WHERE id='ev_rec_iso_ok'").fetchone()[0] == "1850-05-12"
    finally:
        con.close()


def test_correct_person_event_rejects_unknown_date_keys(tmp_path):
    from engine.core.edits import correct_person_event

    root = _workspace(tmp_path)
    apply_record_bundle(root, _baptism("rec_ce", {"id": "P_ce", "full_name": "Marie Novak", "sex": "F"}))
    with pytest.raises(ValueError, match="raw.*iso"):
        correct_person_event(
            root,
            "P_ce",
            "ev_rec_ce",
            {"date": {"raw": "1850-05-13", "year": 1850, "precision": "exact"}},
        )

