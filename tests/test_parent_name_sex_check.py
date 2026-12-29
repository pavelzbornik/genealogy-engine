"""Tests for swapped-parent given-name vs sex check in reasoner (ported from rodokmen-skill #256)."""
from __future__ import annotations

import json
import sys
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core.db import sync_db  # noqa: E402
from engine.core.reasoner import _inferred_given_name_sex, run_reasoner  # noqa: E402
from engine.core.scaffold import init_workspace  # noqa: E402
from engine.core.storage import CanonicalStore, write_json_atomic  # noqa: E402


def _setup_family(
    tmp_path: Path, father_name: str, mother_name: str, exceptions=None, subdir: str = "fam",
    locale: str = "cs", adapters=None,
):
    ws = tmp_path / subdir
    init_workspace(
        str(ws), project_id="fam", name="Fam", locale=locale, root_name="Petr Novák", root_sex="M",
        adapters=adapters,
    )
    store = CanonicalStore(str(ws))
    persons_path = Path(store.data_dir) / "persons" / "p_test.json"
    persons = {
        "p_child": {"id": "p_child", "given_name": "Karel", "surname": "Novák", "full_name": "Karel Novák", "sex": "M"},
        "p_father": {"id": "p_father", "given_name": father_name, "surname": "Novák", "full_name": f"{father_name} Novák", "sex": "M"},
        "p_mother": {"id": "p_mother", "given_name": mother_name, "surname": "Nováková", "full_name": f"{mother_name} Nováková", "sex": "F"},
    }
    write_json_atomic(str(persons_path), persons)
    rels_path = Path(store.data_dir) / "relationships" / "r_test.json"
    rels = {
        "r_f": {"id": "r_f", "kind": "parent_child", "status": "accepted", "role": "father", "from_person_id": "p_father", "to_person_id": "p_child"},
        "r_m": {"id": "r_m", "kind": "parent_child", "status": "accepted", "role": "mother", "from_person_id": "p_mother", "to_person_id": "p_child"},
    }
    write_json_atomic(str(rels_path), rels)
    if exceptions is not None:
        write_json_atomic(store.exceptions_path(), exceptions)
    sync_db(str(ws))
    con = sqlite3.connect(str(ws / "work" / "engine.sqlite"))
    con.row_factory = sqlite3.Row
    return con


def test_swapped_parent_names_trigger_soft_finding(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="Anna", mother_name="Jan")
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert len(hits) == 2
    assert all(f["severity"] == "soft" for f in hits)
    assert {f["entity_ids"][0] for f in hits} == {"p_father", "p_mother"}


def test_normal_and_exception_parent_names_do_not_trigger(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="Nikola", mother_name="Elisabeth")
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert hits == []

    ws2 = _setup_family(tmp_path, father_name="Jan", mother_name="Marie", subdir="fam2")
    report2 = run_reasoner(ws2)
    assert [f for f in report2["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []

    ws3 = _setup_family(tmp_path, father_name="Paul", mother_name="Mary", subdir="fam3")
    report3 = run_reasoner(ws3)
    assert [f for f in report3["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []


def test_unknown_and_initial_parent_names_do_not_trigger(tmp_path: Path):
    ws = _setup_family(tmp_path, father_name="N. N.", mother_name="A.")
    report = run_reasoner(ws)
    assert [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"] == []


def test_swapped_parent_finding_is_suppressible_via_exceptions(tmp_path: Path):
    ws = _setup_family(
        tmp_path,
        father_name="Anna",
        mother_name="Marie",
        exceptions=[{"id": "ex1", "rule_id": "parent_name_sex_mismatch", "entity_ids": ["p_father"], "reason": "Verified"}],
    )
    report = run_reasoner(ws)
    hits = [f for f in report["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert hits == []


def _name_sex_hits(report):
    return [f for f in report["soft"] if f["rule_id"] in ("parent_name_sex_mismatch", "role_sex_mismatch")]


def test_french_jean_is_a_male_name(tmp_path: Path):
    for i, father in enumerate(("Jean", "Jean Pierre", "Jean-Baptiste")):
        ws = _setup_family(tmp_path, father_name=father, mother_name="Marie", subdir=f"fr{i}",
                           locale="fr", adapters=["fr"])
        assert _name_sex_hits(run_reasoner(ws)) == [], father
    # A mother named Jean is the swapped case in a French project.
    ws = _setup_family(tmp_path, father_name="Pierre", mother_name="Jean", subdir="fr_swap",
                       locale="fr", adapters=["fr"])
    hits = [f for f in run_reasoner(ws)["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert [f["entity_ids"][0] for f in hits] == ["p_mother"]


def test_jean_is_a_female_name_in_an_english_tree(tmp_path: Path):
    # The tree's language decides: English and Scottish Jean is mostly a woman's name.
    ws = _setup_family(tmp_path, father_name="Paul", mother_name="Jean", subdir="en_ok",
                       locale="en", adapters=["global"])
    assert _name_sex_hits(run_reasoner(ws)) == []
    ws = _setup_family(tmp_path, father_name="Jean", mother_name="Mary", subdir="en_swap",
                       locale="en", adapters=["global"])
    hits = [f for f in run_reasoner(ws)["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert [f["entity_ids"][0] for f in hits] == ["p_father"]


def test_name_of_a_language_the_tree_does_not_use_gets_no_guess(tmp_path: Path):
    # A Czech tree without the Italian adapter does not use the Italian list (Dante: male).
    ws = _setup_family(tmp_path, father_name="Dante", mother_name="Marie", subdir="cs_it",
                       adapters=["cz"])
    assert _name_sex_hits(run_reasoner(ws)) == []


def test_adapter_language_judges_names_the_locale_does_not_list(tmp_path: Path):
    # Gertrud is only in the German list. A Czech tree reads German registers through the cz adapter.
    ws = _setup_family(tmp_path, father_name="Gertrud", mother_name="Marie", subdir="cs_de")
    hits = [f for f in run_reasoner(ws)["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
    assert [f["entity_ids"][0] for f in hits] == ["p_father"]


def test_french_unisex_names_get_no_guess(tmp_path: Path):
    for i, name in enumerate(("Camille", "Dominique", "Maxime", "Claude")):
        for parent in ("father", "mother"):
            names = {"father_name": "Pierre", "mother_name": "Marie", f"{parent}_name": name}
            ws = _setup_family(tmp_path, subdir=f"fr_{i}_{parent}", locale="fr", adapters=["fr"], **names)
            assert _name_sex_hits(run_reasoner(ws)) == [], (name, parent)
    # A Czech tree without the French list also leaves Camille alone.
    ws = _setup_family(tmp_path, father_name="Camille", mother_name="Marie", subdir="cs_camille", adapters=["cz"])
    assert _name_sex_hits(run_reasoner(ws)) == []


def test_parent_names_need_agreement_across_all_parts(tmp_path):
    for i, (father, mother) in enumerate((
        ("Jesse", "Máří Anna"), ("Josef-Marie", "Jan Anna"), ("Jesse Josef", "Jan Qzx"),
    )):
        ws = _setup_family(tmp_path, father, mother, subdir=f"mixed{i}")
        assert _name_sex_hits(run_reasoner(ws)) == []
    ws = _setup_family(tmp_path, "Máří Anna", "Josef")
    assert {f["entity_ids"][0] for f in _name_sex_hits(run_reasoner(ws))} == {"p_father", "p_mother"}


def test_parent_full_name_fallback_omits_only_the_known_surname(tmp_path):
    ws = _setup_family(tmp_path, "Anna Josef", "Josef")
    ws.execute("UPDATE persons SET given_name = ''")
    assert [f["entity_ids"] for f in _name_sex_hits(run_reasoner(ws))] == [["p_mother"]]


# German and Austrian women's names that the Czech ending rule takes for men's names.
GERMAN_WOMEN = (
    "Gertraud Gertraut Gerdraut Gertrudis Waltraud Waltraut Edeltraud Irmtraud Ehrentraud Hiltrud Ermentrud "
    "Mechthild Mechtild Mathild Brunhild Kriemhild Gerhild Reinhild Klothild Irmgard Irmengard Luitgard "
    "Adelgund Hildegund Cunigund Kunegund Radegund Rosamund Walburg Waldburg Walpurg Walpurgis Notburg Gerburg "
    "Ingeborg Ingeburg Kreszenz Crescenz Emerenz Elsbeth Elspeth Lisbeth Elisabet Elisabethe Margaret Margret "
    "Margreth Margarethe Magdalen Theres Dorothee Agathe Käthe Grethe Kathrin Katrin Karin Kerstin Gudrun "
    "Sigrun Heidrun Rosalind Gerlind Sieglind Adelhaid Adelheit Gretchen Gretel Liesel Rahel Salome Almut"
).split()


def test_german_womens_names_read_as_female():
    languages = ["cs", "la", "de"]
    wrong = [n for n in GERMAN_WOMEN if _inferred_given_name_sex(n, languages) != "F"]
    assert wrong == []


def test_german_names_also_used_for_men_are_not_listed_as_female():
    female = json.loads((ROOT / "engine/ontology/coverage/de.json").read_text(encoding="utf-8"))["given_name_sex"]["female"]
    assert not set(female) & {"christel", "eleonor", "friedel", "gustel", "inge", "helge", "gerd", "gert", "eike", "toni", "sepp"}
    assert female == sorted(set(female))


def test_gertraud_as_mother_and_as_father(tmp_path: Path):
    for i, name in enumerate(("Gertraud", "Maria Gertraud", "Mechthild", "Walburg")):
        ws = _setup_family(tmp_path, father_name="Jan", mother_name=name, subdir=f"de_ok{i}")
        assert _name_sex_hits(run_reasoner(ws)) == [], name
    for i, name in enumerate(("Gertraud", "Mechthild", "Walburg")):
        ws = _setup_family(tmp_path, father_name=name, mother_name="Marie", subdir=f"de_swap{i}")
        hits = [f for f in run_reasoner(ws)["soft"] if f["rule_id"] == "parent_name_sex_mismatch"]
        assert [f["entity_ids"][0] for f in hits] == ["p_father"], name


def test_english_womens_names_in_a_czech_family(tmp_path: Path):
    for name in ("Kathryn", "Frances", "Mildred", "Ethel", "Gladys", "Dolores"):
        ws = _setup_family(tmp_path, father_name=name, mother_name=name, subdir=name,
                           adapters=["cz", "global"])
        try:
            hits = _name_sex_hits(run_reasoner(ws))
            assert [f["entity_ids"] for f in hits] == [["p_father"]], name
        finally:
            ws.close()


def test_english_womens_names_exclude_common_mens_names():
    female = json.loads((ROOT / "engine/ontology/coverage/en.json").read_text(encoding="utf-8"))["given_name_sex"]["female"]
    assert not set(female) & {"francis", "jan", "kim", "lee", "lynn", "marian", "pat", "robin", "toni"}
    assert female == sorted(set(female))
