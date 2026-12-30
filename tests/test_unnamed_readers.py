"""Public descriptions are never name data."""
import pytest

from test_unnamed_people import family
from test_unnamed_parent import _person
from engine.core.book_model import build_book_model
from engine.core.branches import load_inputs
from engine.core.branch_names import first_name
from engine.core.db import connect_db, default_db_path
from engine.core.desk import Desk
from engine.core.descendants import build_descendants
from engine.core.edits import update_record
from engine.core.export_gedcom import export_gedcom
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace


def test_gedcom(family, tmp_path):
    with connect_db(default_db_path(family)) as con:
        ged = export_gedcom(con, privacy="full", only_main_component=False)
    father = ged.split("0 @Ipa@ INDI")[1].split("\n0 ")[0]
    assert "1 NAME" not in father and "1 FAMS" in father
    assert "1 HUSB @Ipa@" in ged and "1 CHIL @Ia@" in ged and "1 CHIL @Ib@" in ged
    assert ged.count("1 NAME /Reed/") == 2
    assert "never_named" not in ged and "stillborn" not in father
    target = str(tmp_path / "imported")
    init_workspace(target, project_id="ws", name="Tree", locale="en", root_name="Ann Brook", build_db=False)
    path = tmp_path / "tree.ged"
    path.write_text(ged, encoding="utf-8")
    import_gedcom_to_workspace(str(path), target)
    person = _person(target, "Ipa")
    assert person["name_status"] == {"kind": "unknown"}
    assert not person["given_name"] and not person["surname"]


@pytest.mark.parametrize("locale,missing,never,still", [
    ("en", "Given name unknown", "Never named", "Stillborn"),
    ("cs", "Křestní jméno neznámé", "Bez uděleného jména", "Mrtvě narozené dítě"),
    ("fr", "Prénom inconnu", "Aucun prénom donné", "Enfant mort-né"),
])
def test_labels(family, locale, missing, never, still):
    with connect_db(default_db_path(family)) as con:
        cards = build_descendants(con, "pa", all_unions=True, locale=locale).cards()
        assert any("Reed" in c.name and never in c.name and still in c.name for c in cards), cards
        assert any("Reed" in c.name and missing in c.name for c in cards)
        assert "Never named" in first_name(load_inputs(con).people["a"])
        book = build_book_model(con, family, scope="surname", target="Reed")
        assert "Never named" in str(book)
        assert "Reed" in book.published_names
        assert not any("Never named" in n for n in book.published_names)


def test_explorer_keeps_descriptions_out_of_name_search(family):
    desk = Desk(family, default_db_path(family))
    try:
        graph = desk(dict(op="tree", kind="graph", value="pa"))
        nodes = {p["id"]: p["name"] for p in graph["graph"]["nodes"]}
        assert nodes["pa"] == "Name unknown"
        assert graph["person"]["display_name"] == nodes["pa"]
        assert not graph["person"]["full_name"]
        assert nodes["a"] == "Reed (Never named) · Stillborn"
        assert nodes["b"] == "Reed (Given name unknown) · Born alive"
        assert not desk.tree.select({"search": "Stillborn"})
        assert "pa" in desk.tree.select({"search": "pa"})
        assert {"a", "b"} <= set(desk.tree.select({"search": "Reed"}))
    finally:
        desk.close()


def test_hidden_record(family):
    update_record(family, "rec_twins", {"private": True})
    with connect_db(default_db_path(family)) as con:
        names = [c.name for c in build_descendants(con, "pa", all_unions=True, locale="en").cards()]
        assert names.count("Reed (Given name unknown)") == 2
    desk = Desk(family, default_db_path(family))
    try:
        assert desk.tree.names["a"] == "Reed (Given name unknown)"
    finally:
        desk.close()
