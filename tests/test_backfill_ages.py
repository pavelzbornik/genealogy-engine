"""backfill-ages fills a participant's stated age from the act's transcription when only one reading fits."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.backfill_ages import age_phrases, backfill_ages
from engine.core.consistency import age_birth_range
from engine.core.edits import upsert_registry
from engine.core.ontology import load_ontology
from engine.core.scaffold import init_workspace
from engine.core.storage import read_json
from engine.core.writer import apply_record_bundle

ONT = load_ontology(("cz", "fr"))


def _phrases(text):
    return [(phrase, pairs) for phrase, pairs in age_phrases(text, ONT)]


@pytest.mark.parametrize("text, expected", [
    ("Jean Dupont âgé de vingt-trois ans et Marie Roux âgée de vingt ans",
     [[(23, "year")], [(20, "year")]]),
    ("décédé âgé de 81 ans 10 mois", [[(81, "year"), (10, "month")]]),
    ("zemřel ve stáří 80 let", [[(80, "year")]]),
    ("ženich 23 let, nevěsta 20 a 3 měsíce", [[(23, "year")], [(20, "year"), (3, "month")]]),
    ("dítě, stáří 3 měsíce", [[(3, "month")]]),
    ("dům č. 5 3 měsíce", [[(3, "month")]]),
    ("baptisé le douze mars", []),
])
def test_age_phrases(text, expected):
    assert [pairs for _, pairs in _phrases(text)] == expected


def _workspace(tmp_path, locale="fr"):
    ws = tmp_path / "ws"
    init_workspace(str(ws), project_id="ws", name="WS", locale=locale, root_name="Jean Dupont",
                   root_sex="M", root_birth_year=1780)
    root = str(ws)
    upsert_registry(root, "volumes", "vol_x", {"archive": "AD38", "portal": "iiif", "title": "X", "url": ""})
    upsert_registry(root, "places", "pl_x", {"name": "X", "country": "FR", "jurisdictions": []})
    return root


def _act(root, rec_id, kind, date, orig, events, new_persons=()):
    bundle = {
        "record": {"id": rec_id, "volume_id": "vol_x", "kind": kind, "date": date, "title": rec_id,
                   "summary": rec_id},
        "new_persons": list(new_persons),
        "events": events,
    }
    if orig is not None:
        bundle["record"]["transcription"] = {"orig": orig}
    apply_record_bundle(root, bundle)


def _death(ev_id, pid, date):
    return {"id": ev_id, "kind": "death", "date": date, "place_id": "pl_x",
            "participants": [{"person_id": pid, "role": "principal"}]}


def _event(root, event_id):
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            data = read_json(os.path.join(dirpath, name), {})
            if event_id in data:
                return data[event_id]
    return None


def _age(root, event_id, pid):
    return next(p for p in _event(root, event_id)["participants"] if p["person_id"] == pid).get("age_text")


def _shards(root):
    out = {}
    for dirpath, _, files in os.walk(os.path.join(root, "data", "events")):
        for name in files:
            out[os.path.join(dirpath, name)] = Path(dirpath, name).read_text(encoding="utf-8")
    return out


@pytest.fixture
def root(tmp_path):
    root = _workspace(tmp_path)
    people = [{"id": pid, "full_name": name, "sex": sex} for pid, name, sex in (
        ("P_bride", "Marie Roux", "F"), ("P_a", "Anne Morel", "F"), ("P_b", "Paul Blanc", "M"),
        ("P_c", "Luc Martin", "M"), ("P_d", "Rose Martin", "F"), ("P_e", "Louis Faure", "M"))]
    _act(root, "rec_m", "marriage", "1803-02-01",
         "Jean Dupont âgé de vingt-trois ans et Marie Roux âgée de vingt ans",
         [{"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
           "participants": [{"person_id": "I1", "role": "groom"}, {"person_id": "P_bride", "role": "bride"}]}],
         new_persons=people)
    _act(root, "rec_d1", "death", "1848-05-01", "est décédé Jean Dupont, âgé de quatre-vingts ans",
         [_death("ev_d1", "I1", "1848-05-01")])
    _act(root, "rec_d2", "death", "1850-05-01",
         "Anne Morel âgée de 60 ans, déclarants Paul âgé de 40 ans et Luc âgé de 35 ans",
         [_death("ev_d2", "P_a", "1850-05-01")])
    _act(root, "rec_d3", "death", "1851-05-01", "Rose Martin décédée âgée de trois mois",
         [_death("ev_d3", "P_d", "1851-05-01")])
    _act(root, "rec_d4", "death", "1852-05-01", "Paul Blanc âgé de 50 ans et Luc Martin âgé de 50 ans",
         [_death("ev_d4a", "P_b", "1852-05-01"), _death("ev_d4b", "P_c", "1852-05-01")])
    _act(root, "rec_d5", "death", "1853-05-01", None, [_death("ev_d5", "P_e", "1853-05-01")])
    return root


def _by_event(rows):
    return {(r["event_id"], r["person_id"]): r for r in rows}


def test_dry_run_lists_what_it_would_fill_and_writes_nothing(root):
    before = _shards(root)
    res = backfill_ages(root)
    assert res["dry_run"] is True
    filled = _by_event(res["filled"])
    assert {k: v["age_text"] for k, v in filled.items()} == {
        ("ev_m", "I1"): "23", ("ev_m", "P_bride"): "20", ("ev_d1", "I1"): "80"}
    assert filled[("ev_m", "I1")]["record_id"] == "rec_m"
    assert filled[("ev_m", "I1")]["phrase"] == "âgé de vingt-trois ans"
    skipped = {k: v["reason"] for k, v in _by_event(res["skipped"]).items()}
    assert skipped == {("ev_d2", "P_a"): "ages_ambiguous", ("ev_d3", "P_d"): "infant_age",
                       ("ev_d4a", "P_b"): "shared_record", ("ev_d4b", "P_c"): "shared_record"}
    assert res["counts"]["no_transcription"] == 1
    assert _shards(root) == before


def test_apply_writes_ages_and_a_second_run_changes_nothing(root):
    res = backfill_ages(root, dry_run=False)
    assert len(res["filled"]) == 3
    assert _age(root, "ev_m", "I1") == "23" and _age(root, "ev_m", "P_bride") == "20"
    assert _age(root, "ev_d1", "I1") == "80"
    assert _age(root, "ev_d2", "P_a") is None
    before = _shards(root)
    again = backfill_ages(root, dry_run=False)
    assert again["filled"] == [] and again["counts"]["has_age"] == 3
    assert _shards(root) == before


def test_filled_ages_expose_the_disagreement(root):
    backfill_ages(root, dry_run=False)
    married = age_birth_range(_age(root, "ev_m", "I1"), 1803, ONT)
    died = age_birth_range(_age(root, "ev_d1", "I1"), 1848, ONT)
    assert married[:2] == (1779, 1780) and died[:2] == (1767, 1768)
    assert married[1] - died[1] == 12


def test_kind_filter_and_existing_age_is_kept(root):
    from engine.core.edits import set_participant_age
    set_participant_age(root, "ev_d1", "I1", "79")
    res = backfill_ages(root, kinds=["death"], dry_run=False)
    assert {(r["event_id"], r["person_id"]) for r in res["filled"]} == set()
    assert _age(root, "ev_d1", "I1") == "79"
    assert _age(root, "ev_m", "I1") is None


def test_several_doc_records_and_non_doc_evidence(tmp_path):
    root = _workspace(tmp_path)
    _act(root, "rec_a", "death", "1850-05-01", "Jean Dupont décédé âgé de 70 ans", [_death("ev_x", "I1", "1850-05-01")])
    _act(root, "rec_b", "burial", "1850-05-03", "inhumé âgé de 70 ans",
         [{"id": "ev_res", "kind": "residence", "date": "1850-05-03", "place_id": "pl_x",
           "participants": [{"person_id": "I1", "role": "principal"}]}])
    shard = next(p for p in _shards(root) if "ev_x" in read_json(p, {}))
    data = read_json(shard, {})
    data["ev_x"]["evidence"].append({"record_id": "rec_b", "confidence": "doc"})
    Path(shard).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert _by_event(backfill_ages(root)["skipped"])[("ev_x", "I1")]["reason"] == "several_doc_records"
    data["ev_x"]["evidence"] = [{"record_id": "rec_a", "confidence": "prob"}]
    Path(shard).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    res = backfill_ages(root)
    assert res["filled"] == [] and res["counts"]["no_doc_record"] == 1


def test_cli(root, capsys):
    assert main(["--root", root, "backfill-ages"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True and len(out["filled"]) == 3
    assert _age(root, "ev_m", "I1") is None
    assert main(["--root", root, "backfill-ages", "--apply", "--kind", "marriage"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["filled"]) == 2
    assert _age(root, "ev_m", "I1") == "23" and _age(root, "ev_d1", "I1") is None


def _marriage(tmp_path, orig, extra_parts=(), extra_people=()):
    root = _workspace(tmp_path)
    _act(root, "rec_m", "marriage", "1803-02-01", orig,
         [{"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
           "participants": [{"person_id": "I1", "role": "groom"}, {"person_id": "P_bride", "role": "bride"}]
           + list(extra_parts)}],
         new_persons=[{"id": "P_bride", "full_name": "Marie Roux", "sex": "F"}] + list(extra_people))
    return root


@pytest.mark.parametrize("orig, extra_parts, extra_people", [
    # The father is a participant: his given name comes last before the first age.
    ("Jean Dupont, majeur, et Pierre Dupont son père âgé de 60 ans, et Marie Roux âgée de 20 ans",
     [{"person_id": "P_dad", "role": "father"}], [{"id": "P_dad", "full_name": "Pierre Dupont", "sex": "M"}]),
    # The father is not a participant: a kinship word sits between the groom's name and the age.
    ("Jean Dupont, majeur, fils de Pierre Dupont âgé de 60 ans, et Marie Roux âgée de 20 ans", [], []),
    # A namesake father, as a participant or not.
    ("Jean Dupont, majeur, fils de Jean Dupont âgé de 60 ans, et Marie Roux âgée de 20 ans", [], []),
    ("Jean Dupont, majeur, et Jean Dupont son père âgé de 60 ans, et Marie Roux âgée de 20 ans",
     [{"person_id": "P_dad", "role": "father"}], [{"id": "P_dad", "full_name": "Jean Dupont", "sex": "M"}]),
    # A namesake witness: no kinship word, but the last given name is not the groom's alone.
    ("Jean Dupont, majeur, et Jean Dupont, témoin, âgé de 60 ans, et Marie Roux âgée de 20 ans",
     [{"person_id": "P_wit", "role": "witness"}], [{"id": "P_wit", "full_name": "Jean Dupont", "sex": "M"}]),
])
def test_a_relatives_age_is_never_placed_on_the_couple(tmp_path, orig, extra_parts, extra_people):
    root = _marriage(tmp_path, orig, extra_parts, extra_people)
    res = backfill_ages(root, dry_run=False)
    assert ("ev_m", "I1") not in _by_event(res["filled"])
    assert _by_event(res["skipped"])[("ev_m", "I1")]["reason"] == "name_not_before_age"
    assert _age(root, "ev_m", "I1") is None


def test_marriage_without_a_bride_is_participants_unclear(tmp_path):
    root = _marriage(tmp_path, "Jean Dupont âgé de 23 ans et Marie Roux âgée de 20 ans")
    shard = next(p for p in _shards(root) if "ev_m" in read_json(p, {}))
    data = read_json(shard, {})
    data["ev_m"]["participants"] = [p for p in data["ev_m"]["participants"] if p["role"] != "bride"]
    Path(shard).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert _by_event(backfill_ages(root)["skipped"])[("ev_m", "I1")]["reason"] == "participants_unclear"


@pytest.mark.parametrize("orig, age", [
    ("č. 12 | syn Václava, sedláka | katol. | muž. | [Věk] 80 let", "80"),
    ("č. 12 | syn Václava, sedláka | katol. | muž. | stáří 80 let", "80"),
    ("dítě, otec Václav Kos ve stáří 30 let", None),
])
def test_only_a_death_register_age_column_needs_no_name(tmp_path, orig, age):
    root = _workspace(tmp_path, locale="cs")
    _act(root, "rec_d", "death", "1848-05-01", orig, [_death("ev_d", "I1", "1848-05-01")])
    backfill_ages(root, dry_run=False)
    assert _age(root, "ev_d", "I1") == age


@pytest.mark.parametrize("orig", [
    "Paul Martin, âgé de 40 ans, cultivateur, a déclaré que Jean Dupont est décédé ce jour",
    "Witness Paul Martin, age 40, declared that Jean Dupont died this day",
])
def test_a_declarants_prose_age_is_not_a_register_column(tmp_path, orig):
    root = _workspace(tmp_path)
    _act(root, "rec_d", "death", "1848-05-01", orig, [_death("ev_d", "I1", "1848-05-01")])
    res = backfill_ages(root, dry_run=False)
    assert _by_event(res["skipped"])[("ev_d", "I1")]["reason"] == "name_not_before_age"
    assert _age(root, "ev_d", "I1") is None


@pytest.mark.parametrize("locale, orig, mum", [
    ("fr", "Jean Dupont, fils de Paul Dupont, âgé de 23 ans, et Marie Roux, fille de Pierre Roux et de Anne Morel, "
           "âgée de 20 ans", {"full_name": "Anne Morel"}),
    ("cs", "[Bräutigam] Jean Dupont, ein Sohn des Paul Dupont, 23 Jahre [Braut] Marie Roux, eine Tochter des "
           "Pierre Roux und der Anne geb. Morel, 20 Jahre", {"full_name": "Anne Morel"}),
    # a mother whose only name is stored as her surname
    ("cs", "Jan Kos, syn Josefa Kose, 25 let | Marie, dcera Petra Roux a manželky Rosalie, 20 let",
     {"full_name": "Rosalie", "given_name": "", "surname": "Rosalie"}),
    # ... and shares it with her daughter, the bride
    ("cs", "Jan Kos, syn Josefa Kose, 25 let | Rosalie, dcera Petra Roux a manželky Rosalie, 20 let",
     {"full_name": "Rosalie", "given_name": "", "surname": "Rosalie"}),
    ("cs", "Jan Kos, syn Josefa Kose, 25 let | Marie, dczera Petra Roux a manželky Rosalie, 20 let",
     {"full_name": "Rosalie", "given_name": "", "surname": "Rosalie"}),
    ("fr", "Copulavit Joannem Dupont, filium Pauli, 25 annorum, cum Maria, filiam Pierre Roux et Anne Morel, "
           "20 annorum", {"full_name": "Anne Morel"}),
])
def test_the_couples_ages_are_never_placed_on_a_couple_named_as_parents(tmp_path, locale, orig, mum):
    # The child's marriage act is evidence for the parents' marriage: the parents are its groom and bride.
    root = _workspace(tmp_path, locale=locale)
    _act(root, "rec_m", "marriage", "1803-02-01", orig,
         [{"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
           "participants": [{"person_id": "P_dad", "role": "groom"}, {"person_id": "P_mum", "role": "bride"}]}],
         new_persons=[{"id": "P_dad", "full_name": "Pierre Roux", "sex": "M"},
                      dict(mum, id="P_mum", sex="F")])
    res = backfill_ages(root, dry_run=False)
    assert not res["filled"]
    assert _by_event(res["skipped"])[("ev_m", "P_mum")]["reason"] == "named_as_parent"
    assert _age(root, "ev_m", "P_mum") is None


@pytest.mark.parametrize("locale, orig", [
    ("fr", "Jean Dupont, âgé de 23 ans, fils de Paul Dupont et de Louise Blanc, et Marie Roux, âgée de 20 ans, "
           "fille de Pierre Roux et de Anne Morel"),
    ("cs", "Jean Dupont, 23 let, syn Pavla Duponta, a Marie Roux, 20 let, dcera Petra Roux"),
])
def test_the_grooms_parents_named_after_his_age_do_not_skip_the_bride(tmp_path, locale, orig):
    root = _workspace(tmp_path, locale=locale)
    _act(root, "rec_m", "marriage", "1803-02-01", orig,
         [{"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
           "participants": [{"person_id": "I1", "role": "groom"}, {"person_id": "P_bride", "role": "bride"}]}],
         new_persons=[{"id": "P_bride", "full_name": "Marie Roux", "sex": "F"}])
    backfill_ages(root, dry_run=False)
    assert (_age(root, "ev_m", "I1"), _age(root, "ev_m", "P_bride")) == ("23", "20")


@pytest.mark.parametrize("locale, orig, dad, mum, wrong", [
    # only the father is named in the groom's part, which holds the son's age
    ("fr", "Jean Dupont, fils de Paul Dupont, âgé de 23 ans, et Marie Roux, âgée de 20 ans",
     "Paul Dupont", "Louise Blanc", "P_dad"),
    # the father's name is inflected: "Pavla" for Pavel
    ("cs", "Jan Kos, syn Josefa Kose, 25 let | Marie, dcera Pavla Roux a manželky Barbory Roux, 20 let",
     "Pavel Roux", "Barbora Roux", "P_mum"),
    # the groom's parents after his age, cited for their own marriage
    ("fr", "Jean Dupont, âgé de 23 ans, fils de Paul Dupont et de Louise Blanc, et Marie Roux, âgée de 20 ans",
     "Paul Dupont", "Louise Blanc", "P_mum"),
])
def test_a_childs_age_is_never_placed_on_one_parent(tmp_path, locale, orig, dad, mum, wrong):
    root = _workspace(tmp_path, locale=locale)
    _act(root, "rec_m", "marriage", "1803-02-01", orig,
         [{"id": "ev_m", "kind": "marriage", "date": "1803-02-01", "place_id": "pl_x",
           "participants": [{"person_id": "P_dad", "role": "groom"}, {"person_id": "P_mum", "role": "bride"}]}],
         new_persons=[{"id": "P_dad", "full_name": dad, "sex": "M"}, {"id": "P_mum", "full_name": mum, "sex": "F"}])
    res = backfill_ages(root, dry_run=False)
    assert not res["filled"]
    assert _by_event(res["skipped"])[("ev_m", wrong)]["reason"] == "named_as_parent"


def test_a_groom_named_after_his_father_skips_the_bride_when_his_parents_follow_his_age(tmp_path):
    # "fils de Jean ..., et Marie" reads like the groom's parents cited for their own marriage: a skip, never a
    # wrong age.
    root = _marriage(tmp_path, "Jean Dupont, âgé de 23 ans, fils de Jean Dupont et de Louise Blanc, et Marie Roux, "
                               "âgée de 20 ans")
    res = backfill_ages(root, dry_run=False)
    assert _age(root, "ev_m", "I1") == "23"
    assert _by_event(res["skipped"])[("ev_m", "P_bride")]["reason"] == "named_as_parent"
