"""Tests for the reusable genealogy book HTML/PDF export and Design Adapters.

All people, places, stories, and records in this suite are synthetic.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.db import _init_schema, connect_db
from engine.core.export_book import build_book_html, export_book
from engine.core.book_model import build_book_model
from engine.core.book_themes import get_theme, list_themes


def _seed_book_workspace(tmp_path: Path, locale: str = "cs"):
    """Build a synthetic multi-generation workspace with stories, branches, surnames,
    archival crops, research items, and living + deceased persons."""
    root = tmp_path / "ws"
    root.mkdir()
    (root / "work").mkdir()
    crops = root / "crops"
    crops.mkdir()
    # Minimal valid 1x1 JPEG-like placeholder bytes (tests inspect HTML references, not magick)
    (crops / "rec_1750_bapt.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (crops / "rec_1780_marr.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    db_path = root / "work" / "engine.sqlite"
    con = connect_db(str(db_path))
    _init_schema(con)

    project_cfg = {
        "schema_version": 1,
        "id": "kovar-example",
        "locale": locale,
        "name": "Rod Kovářů z Horní Vsi",
        "root_person_id": "I1",
        "adapters": ["cz"],
        "living_policy": {"show_on_web": False, "presumed_dead_after_years": 100},
        "lineages": [
            {"slug": "kovar", "name": "Kovářové", "color": "#C86D51", "side": "paternal", "root_kekule": 8},
            {"slug": "novak", "name": "Novákovi", "color": "#6D9DC5", "side": "maternal", "root_kekule": 9},
        ],
    }
    con.execute("INSERT OR REPLACE INTO _meta (key, value) VALUES ('project_json', ?)", (json.dumps(project_cfg),))

    # Places
    con.executemany(
        "INSERT INTO places (id, name, source_file) VALUES (?, ?, 'places.json')",
        [
            ("PL1", "Horní Ves"),
            ("PL2", "Dolní Lhota"),
            ("PL3", "Stará Lhota"),
        ],
    )
    con.execute(
        "INSERT INTO addresses (id, place_id, house_number, source_file) VALUES ('A1', 'PL1', '14', 'places.json')"
    )

    # Persons: I1 (living proband), I2/I3 (living parents), I4..I7 (G3 deceased), I8..I11 (G4), I16 (G5), I100/I101 (branch descendants)
    persons_rows = [
        ("I1", "living-proband", "Karel", "Kovář", None, "Karel Kovář", "M", 1, 1, 1, "fam", 1995, None, None, None),
        ("I2", "living-father", "Petr", "Kovář", None, "Petr Kovář", "M", 1, 1, 2, "fam", 1968, None, None, None),
        ("I3", "living-mother", "Eva", "Nováková", "Nováková", "Eva Nováková", "F", 1, 1, 3, "fam", 1970, None, None, None),
        ("I4", "jan-kovar-1935", "Jan", "Kovář", None, "Jan Kovář", "M", 1, 0, 4, "doc", 1935, 2005, "PL1", "PL1"),
        ("I5", "marie-dvorakova-1938", "Marie", "Dvořáková", "Dvořáková", "Marie Dvořáková", "F", 1, 0, 5, "doc", 1938, 2010, "PL2", "PL1"),
        ("I6", "tomas-novak-1934", "Tomáš", "Novák", None, "Tomáš Novák", "M", 1, 0, 6, "doc", 1934, 2001, "PL3", "PL3"),
        ("I7", "anna-svobodova-1936", "Anna", "Svobodová", "Svobodová", "Anna Svobodová", "F", 1, 0, 7, "doc", 1936, 2008, "PL3", "PL3"),
        ("I8", "vaclav-kovar-1900", "Václav", "Kovář", None, "Václav Kovář", "M", 1, 0, 8, "doc", 1900, 1972, "PL1", "PL1"),
        ("I9", "bozena-horakova-1902", "Božena", "Horáková", "Horáková", "Božena Horáková", "F", 1, 0, 9, "doc", 1902, 1978, "PL2", "PL1"),
        ("I16", "matej-kovar-1865", "Matěj", "Kovář", None, "Matěj Kovář", "M", 1, 0, 16, "doc", 1865, 1931, "PL1", "PL1"),
        ("I32", "josef-kovar-1830", "Josef", "Kovář", None, "Josef Kovář", "M", 1, 0, 32, "prob", 1830, 1898, "PL1", "PL2"),
        # Side branch descendants of Matěj (I16)
        ("I100", "frantisek-kovar-1896", "František", "Kovář", None, "František Kovář", "M", 0, 0, None, "doc", 1896, 1962, "PL2", "PL2"),
        ("I101", "eliska-kovarova-1925", "Eliška", "Kovářová", "Kovářová", "Eliška Kovářová", "F", 0, 0, None, "doc", 1925, 1999, "PL2", "PL2"),
        ("I102", "living-cousin", "Lukáš", "Kovář", None, "Lukáš Kovář", "M", 0, 1, None, "fam", 2002, None, None, None),
        # Unlinked surname bearer
        ("I200", "jakub-kovar-1790", "Jakub", "Kovář", None, "Jakub Kovář", "M", 0, 0, None, "doc", 1790, 1848, "PL3", "PL3"),
    ]
    for (
        pid, slug, gn, sn, msn, fn, sex, is_dir, is_liv, k, st, by, dy, bpl, dpl
    ) in persons_rows:
        con.execute(
            "INSERT INTO persons (id, slug, given_name, surname, maiden_surname, full_name, sex, source_file) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'persons.json')",
            (pid, slug, gn, sn, msn, fn, sex),
        )
        con.execute(
            "INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, primary_kekule, "
            "all_kekules_json, is_living, derived_status, birth_year, death_year, birth_place_id, death_place_id) "
            "VALUES (?, 1, ?, ?, '[]', ?, ?, ?, ?, ?, ?)",
            (pid, is_dir, k, is_liv, st, by, dy, bpl, dpl),
        )

    # Relationships
    rels = [
        ("R1", "parent_child", "father", "I2", "I1"),
        ("R2", "parent_child", "mother", "I3", "I1"),
        ("R3", "parent_child", "father", "I4", "I2"),
        ("R4", "parent_child", "mother", "I5", "I2"),
        ("R5", "parent_child", "father", "I6", "I3"),
        ("R6", "parent_child", "mother", "I7", "I3"),
        ("R7", "parent_child", "father", "I8", "I4"),
        ("R8", "parent_child", "mother", "I9", "I4"),
        ("R9", "parent_child", "father", "I16", "I8"),
        ("R10", "parent_child", "father", "I32", "I16"),
        ("R11", "parent_child", "father", "I16", "I100"),
        ("R12", "parent_child", "father", "I100", "I101"),
        ("R13", "parent_child", "mother", "I101", "I102"),
        ("R14", "spouse", "spouse", "I8", "I9"),
    ]
    for rid, kind, role, frm, to in rels:
        con.execute(
            "INSERT INTO relationships (id, kind, role, from_person_id, to_person_id, status, source_file) "
            "VALUES (?, ?, ?, ?, ?, 'accepted', 'rels.json')",
            (rid, kind, role, frm, to),
        )

    # Branches
    con.execute(
        "INSERT INTO branches (id, line_slug, slug, name, founder_ids_json, relation_type, description, source_file) "
        "VALUES ('kovar-dolni-lhota', 'kovar', 'dolni-lhota', 'Větev Dolní Lhota', '[\"I100\"]', 'collateral', "
        "'Potomci Františka Kováře v Dolní Lhotě.', 'branches.json')"
    )

    # Surname stats
    sn_data = {
        "origin": {
            "meaning": "Řemeslník zpracovávající železo (kovář)",
            "category": "Povolání",
            "text": "Jedno z nejstarších řemeslných příjmení v českých zemích.",
            "sources": ["Kotík 1897"],
        },
        "stats": {
            "provider": "cz-mvcr",
            "total": 1284,
            "by_name": {"KOVÁŘ": 640, "KOVÁŘOVÁ": 644},
            "regions": {"3107": 48, "3112": 22},
            "decades": {"1950": 110, "1960": 135, "1970": 160, "1980": 120},
        },
    }
    con.execute(
        "INSERT INTO surnames (line_slug, data_json, source_file) VALUES ('kovar', ?, 'surnames.json')",
        (json.dumps(sn_data),),
    )

    # Volumes & Records (one public with crop, one private that must never appear)
    con.execute(
        "INSERT INTO volumes (id, title, archive, source_file) VALUES ('V1', 'Matrika Horní Ves N I', 'SOA Test', 'vol.json')"
    )
    con.execute(
        "INSERT INTO records (id, title, url, volume_id, year, date_iso, kind, summary, private, source_file) "
        "VALUES ('rec_1750_bapt', 'Křest Josefa Kováře', 'https://archive.example.org/scan/1', 'V1', 1830, '1830-05-12', "
        "'baptism', 'Zápis o křtu Josefa Kováře v Horní Vsi čp. 14.', 0, 'rec.json')"
    )
    con.execute(
        "INSERT INTO records (id, title, url, volume_id, year, date_iso, kind, summary, private, source_file) "
        "VALUES ('rec_1780_marr', 'Sňatek Václava Kováře', 'https://archive.example.org/scan/2', 'V1', 1924, '1924-10-08', "
        "'marriage', 'Sňatek Václava Kováře a Boženy Horákové.', 0, 'rec.json')"
    )
    con.execute(
        "INSERT INTO records (id, title, url, volume_id, year, date_iso, kind, summary, private, source_file) "
        "VALUES ('rec_private_living', 'Soukromý zápis Karla Kováře', 'https://archive.example.org/private/99', 'V1', 1995, '1995-01-01', "
        "'birth', 'Tajný soukromý údaj.', 1, 'rec.json')"
    )
    con.executemany(
        "INSERT INTO person_records (person_id, record_id, via, role) VALUES (?, ?, 'event', ?)",
        [
            ("I32", "rec_1750_bapt", "child"),
            ("I8", "rec_1780_marr", "groom"),
            ("I1", "rec_private_living", "child"),
        ],
    )

    # Stories (with book_skip_sections and internal /zdroj/ and /osoba/ links)
    story_main = (
        "---\n"
        "title: Příběh rodu Kovářů\n"
        "lead: Od Horní Vsi po Dolní Lhotu.\n"
        "book_skip_sections: Dnes\n"
        "---\n\n"
        "## Kořeny v Horní Vsi\n\n"
        "V [matrice z roku 1830](/zdroj/rec_1750_bapt) je zapsán [Josef Kovář](/osoba/josef-kovar-1830/).\n\n"
        "## Dnes\n\n"
        "Karel Kovář dnes bydlí v Praze.\n"
    )
    story_branch = (
        "---\n"
        "title: Kovářovi v Dolní Lhotě\n"
        "lead: Boční větev po Františkovi.\n"
        "---\n\n"
        "František Kovář se usadil v Dolní Lhotě a založil početnou rodinu.\n"
    )
    con.executemany(
        "INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)",
        [
            ("data/pribeh.md", "Příběh rodu Kovářů", story_main, "data/pribeh.md"),
            ("data/pribehy/kovar/dolni-lhota.md", "Kovářovi v Dolní Lhotě", story_branch, "data/pribehy/kovar/dolni-lhota.md"),
        ],
    )

    # Open research item (with public_title and public_remaining)
    con.execute(
        "INSERT INTO research_items (id, public_flag, status, title, public_title, next_step, extra_json, source_file) "
        "VALUES ('q-kovar-1800', 1, 'otevreno', 'Interní poznámka pro Karla', 'Původ Josefa Kováře před rokem 1830', "
        "'Private next step', ?, 'research.json')",
        (json.dumps({"public_remaining": "Ověřit starší farní matriky Horní Vsi."}),),
    )
    con.execute(
        "INSERT INTO research_item_persons (item_id, person_id, source_file) VALUES ('q-kovar-1800', 'I32', 'research.json')"
    )

    con.commit()
    con.close()
    return root, db_path


def test_theme_adapters_registry():
    names = list_themes()
    assert "heirloom" in names
    assert "nocturne" in names
    assert "atlas" in names
    t = get_theme("heirloom")
    assert t.name == "heirloom"
    assert t.css_vars["--paper"].startswith("#")


def test_family_scope_book_model_and_privacy(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    con = sqlite3.connect(str(db_path))
    try:
        model = build_book_model(con, root, scope="family")
        assert model.scope == "family"
        assert model.title
        assert len(model.pedigree_plates) >= 1
        # 4-generation plates have max 4 columns (depths 0..3 -> 1, 2, 4, 8 slots)
        assert len(model.pedigree_plates[0].columns) == 4
        assert len(model.pedigree_plates[0].columns[3]) == 8

        html = build_book_html(model, theme_name="heirloom", profile="print")
        # Privacy: living persons' names & private record must NEVER leak
        assert "Karel Kovář" not in html
        assert "Petr Kovář" not in html
        assert "Eva Nováková" not in html
        assert "Lukáš Kovář" not in html
        assert "Soukromý zápis" not in html
        assert "Tajný soukromý údaj" not in html
        assert "Interní poznámka pro Karla" not in html
        # Skipped section 'Dnes' omitted
        assert "bydlí v Praze" not in html
        # Real deceased ancestors, public research title, and external archive link present
        assert "Josef Kovář" in html
        assert "Původ Josefa Kováře před rokem 1830" in html
        assert "https://archive.example.org/scan/1" in html
        # WeasyPrint safety: zero SVG <text> elements
        assert "<text" not in html
        # CSS Paged Media navigation present
        assert "target-counter" in html
        assert "bookmark-level" in html
    finally:
        con.close()


def test_lineage_follows_both_parents_plus_one_step_and_keeps_each_person_once(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE persons SET surname='Old', full_name='Josef Old' WHERE id='I32'")
        con.execute("UPDATE person_computed SET primary_kekule=17, all_kekules_json='[17,33]' "
                    "WHERE person_id='I7'")
        con.execute("INSERT INTO relationships VALUES ('R15','parent_child','I7','I8','mother',"
                    "'accepted',NULL,'','test')")
        for edition in ("general", "personal"):
            model = build_book_model(con, root, scope="lineage", target="kovar", edition=edition)
            rows = [e for group in model.register_groups for e in group.entries]
            assert sorted(e.anchor_id for e in rows) == sorted(
                f"p-I{i}" for i in [8, 16, 32, 7, 9, 4, 100])
            by_id = {e.anchor_id: e for e in rows}
            assert by_id["p-I8"].kekule == 1
            assert by_id["p-I7"].kekule == 3 and "5" in by_id["p-I7"].implex_note
            assert by_id["p-I8"].is_direct == (edition == "personal")
            assert by_id["p-I100"].gen == by_id["p-I8"].gen
            html = build_book_html(model)
            sibling = html.split('id="p-I100"', 1)[1].split('class="bio-entry', 1)[0]
            assert 'href="#p-I16"' in sibling and "Matěj" in sibling
            assert 'href="#p-I7"' in html and "Josef Old" in html
            assert "Jakub Kovář" not in html and "Eliška Kovářová" not in html


def test_missing_anchor_never_selects_an_unrelated_pedigree_slot(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("""UPDATE _meta SET value=json_set(json_remove(value, '$.lineages[0].root_kekule'),
                       '$.lineages[0].anchor_person_id','missing') WHERE key='project_json'""")
        model = build_book_model(con, root, scope="lineage", target="kovar")
        rows = {e.anchor_id for g in model.register_groups for e in g.entries}
        assert "p-I200" in rows and "p-I9" not in rows


def test_lineage_hides_withheld_partners_parents_and_children(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE persons SET privacy='restricted' WHERE id IN ('I9','I16')")
        con.execute("UPDATE person_computed SET is_living=1 WHERE person_id='I4'")
        model = build_book_model(con, root, scope="lineage", target="kovar", rendition="shared")
        assert [e.anchor_id for g in model.register_groups for e in g.entries] == ["p-I8"]
        html = build_book_html(model)
        assert not any(f'p-I{i}"' in html for i in [9, 16, 32, 4, 100])
        assert "Božena Horáková" not in html


def test_surname_cover_uses_display_name_for_slug_only(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        by_slug = build_book_model(con, root, scope="surname", target="kovar")
        by_name = build_book_model(con, root, scope="surname", target="Kovář")
        literal = build_book_model(con, root, scope="surname", target="Svobodová")
    assert by_slug.title == "Kovářové"
    assert by_name.title == "Kovář"
    assert literal.title == "Svobodová"
    assert [e.anchor_id for g in by_slug.register_groups for e in g.entries] == [
        e.anchor_id for g in by_name.register_groups for e in g.entries]


def test_personal_surname_keeps_sibling_under_printed_parent_and_separates_namesakes(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        con.execute("DELETE FROM stories WHERE path LIKE '%dolni-lhota%'")
        def book(edition):
            return build_book_model(con, root, scope="surname", target="kovar", edition=edition)
        general, personal = book("general"), book("personal")
    def numbers(model):
        return {e.anchor_id: e.number for g in model.register_groups for e in g.entries}
    assert numbers(general) == numbers(personal)
    ids = numbers(personal)
    assert ids["p-I100"].rsplit(".", 1)[0] == ids["p-I16"]
    assert ids["p-I200"][0] != ids["p-I16"][0]
    assert personal.register_groups[-1].kind == "unlinked"


def test_lineage_keeps_public_story_citations_outside_register(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE person_records SET person_id='I200' WHERE person_id='I32'")
        model = build_book_model(con, root, scope="lineage", target="kovar")
        assert model.source_no_by_record == {"rec_1750_bapt": 1, "rec_1780_marr": 2}
        assert "p-I200" not in {e.anchor_id for g in model.register_groups for e in g.entries}
        con.execute("UPDATE persons SET privacy='restricted' WHERE id='I200'")
        model = build_book_model(con, root, scope="lineage", target="kovar")
        assert model.source_no_by_record == {"rec_1780_marr": 1}


def test_lineage_and_surname_scopes_include_descendants_and_choropleth(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    con = sqlite3.connect(str(db_path))
    try:
        model = build_book_model(con, root, scope="lineage", target="kovar")
        html = build_book_html(model, theme_name="nocturne", profile="print", duplex=True)
        assert "Kovářové" in html
        assert "Jakub Kovář" not in html and "Kekulé" in html
        html = build_book_html(build_book_model(con, root, scope="surname", target="kovar"),
                               theme_name="nocturne", profile="print", duplex=True)
        assert "A1.1" in html  # d'Aboville numbering present
        assert "Jakub Kovář" in html  # unlinked surname bearer included
        assert "Větev Dolní Lhota" in html
        assert "@page :left" in html  # duplex mirrored margins
        assert "<svg" in html and "<text" not in html

        # Arbitrary surname scope without explicit lineage slug also works
        model_sn = build_book_model(con, root, scope="surname", target="Novák")
        html_sn = build_book_html(model_sn, theme_name="atlas", profile="mobile")
        assert "Tomáš Novák" in html_sn
        assert "108mm 192mm" in html_sn  # mobile narrow page size
    finally:
        con.close()


def test_branch_scope_and_locales(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path, locale="fr")
    con = sqlite3.connect(str(db_path))
    try:
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
        html = build_book_html(model, theme_name="heirloom", profile="print")
        assert "František Kovář" in html
        assert "Eliška Kovářová" in html
        assert "Lukáš Kovář" not in html  # living descendant redacted
        assert "Table des matières" in html or "Sommaire" in html
    finally:
        con.close()


def test_export_book_writes_html(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    out_html = tmp_path / "book.html"
    con = sqlite3.connect(str(db_path))
    try:
        res = export_book(con, root, out_path=str(out_html), scope="family", theme="heirloom", profile="print")
        assert out_html.is_file()
        assert res["html_path"] == str(out_html)
        assert res["pdf_path"] is None
    finally:
        con.close()


def test_prose_generalization_url_unquote_and_ancestor_bands(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    con = sqlite3.connect(str(db_path))
    try:
        con.execute("UPDATE volumes SET title = '01%2C2%2C3-01' WHERE id = 'V1'")
        con.execute(
            "UPDATE stories SET body = ? WHERE path = 'data/pribeh.md'",
            (
                "---\n"
                "title: Příběh rodu\n"
                "lead: Deset generací po Karla.\n"
                "---\n\n"
                "Tvůj předek Josef Kovář žil v Horní Vsi.\n",
            ),
        )
        con.commit()
        model = build_book_model(con, root, scope="family")
        html = build_book_html(model, theme_name="heirloom", profile="print")
        assert "01,2,3-01" in html and "01%2C2%2C3-01" not in html
        assert "Přímý předek Josef Kovář" in html and "Tvůj předek" not in html
        assert "po Karla" not in html
        assert "K 4–5</span>Generace 3" in html
        assert "K 6–7</span>Generace 3" in html
        assert "background: #FBF9F5;" in html
    finally:
        con.close()


@pytest.mark.parametrize("profile", ["print", "mobile"])
def test_story_flow_keeps_prose_and_places_cited_scans_once(tmp_path, profile):
    root, db_path = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db_path)) as con:
        model = build_book_model(con, root, scope="family")
    chapter = model.chapters[0]
    story = chapter.stories[0]
    chapter.stories = [story]
    story.paragraphs = [
        ("h2", "The household (1830–1852)"),
        ("p", "First account [baptism](/record/rec_1750_bapt/)."),
        ("p", "Second account [same source](/zdroj/rec_1750_bapt)."),
        ("h2", "The move"),
        ("p", "Final account."),
    ]
    html = build_book_html(model, theme_name="heirloom", profile=profile)
    if profile == "mobile":
        assert "The household (1830–1852)" in html
    else:
        assert 'class="story-cue">1830–1852<' in html
    assert html.index("irst account") < html.index('alt="Křest Josefa Kováře"') < html.index("Second account")
    assert html.count('alt="Křest Josefa Kováře"') == 1
    assert html.index("Final account") < html.index('alt="Sňatek Václava Kováře"')
    assert "plates-grid" not in html
    assert "rec_private_living" not in html


def test_story_diagram_uses_only_linked_registered_relatives(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db_path)) as con:
        model = build_book_model(con, root, scope="family")
    story = model.chapters[0].stories[0]
    story.paragraphs = [
        ("p", "[Josef](/osoba/josef-kovar-1830) and [Matěj](/person/matej-kovar-1865/)."),
        ("p", "[Petr](/person/living-father)"),
    ]
    html = build_book_html(model, theme_name="heirloom")
    diagram = html.split('<div class="story-tree">')[1].split("</div>")[0]
    model.chapters[0].stories.append(story)
    repeated = build_book_html(model, theme_name="heirloom")
    assert repeated.count(diagram) == 1
    assert 'href="#p-I32"' in diagram and 'href="#p-I16"' in diagram
    assert "I2" not in diagram and "I8" not in diagram


def test_editions_keep_historical_names_and_filter_private_links(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE persons SET given_name='Karel Josef' WHERE id='I1'")
        con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'", (
            "---\ntitle: Rod\nlead: Od vsi po Karla.\npersonal_lead: Tvá rodina\n---\n\n"
            "## Cesta k Karlovi\n\nKarel z roku 1750.\n\n[Žijící](/person/living-father)",))
        for edition in ("general", "personal"):
            model = build_book_model(con, root, edition=edition)
            story = next(s for s in model.chapters[0].stories if s.title == "Rod")
            assert ("p", "Karel z roku 1750.") in story.paragraphs
            assert "living-father" not in repr(story)
            assert ("Cesta k Karlovi" in repr(story)) == (edition == "personal")
            assert story.lead == ("Tvá rodina" if edition == "personal" else "")


def test_opening_and_documented_geography(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    (root / "crops" / "village.jpg").write_bytes(b"map")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE places SET lat=48,lon=14,maps_json=? WHERE id='PL1'",
                    (json.dumps([{"img": "village", "popis": "Survey of 1820"}]),))
        con.execute("UPDATE places SET lat=49,lon=15 WHERE id='PL2'")
        con.execute("UPDATE person_computed SET death_place_id='PL2' WHERE person_id='I8'")
        config = {"origins": {"kovar": {"place_id": "PL1", "intro": "First household"}}}
        model = build_book_model(con, root, editorial=config)
        html = build_book_html(model)
        assert html.index("First household") < html.index("Survey of 1820") < html.index('class="decades"') < html.index('class="story-wrap"')
        assert 'class="locator"' in html and 'class="life-path"' in html
        assert 'class="decade-count">160<' in html
        assert html.count("Survey of 1820") == 1
        assert "living-father" not in html


def test_explicit_map_placement_and_general_research_wording(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    (root / "crops" / "survey.jpg").write_bytes(b"map")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE places SET maps_json=? WHERE id='PL2'",
                    (json.dumps([{"img": "survey", "popis": "Survey of 1800"}]),))
        settings = {"maps": {"data/pribeh.md": ["PL2"]},
                    "replacements": {"Původ Josefa": "Rodina Josefa"}}
        model = build_book_model(con, root, editorial=settings)
        html = build_book_html(model)
        assert model.research_questions[0].title.startswith("Rodina Josefa")
        assert "Survey of 1800" in html.split('class="story-wrap">')[1].split('class="plates-section"')[0]
        assert html.count("Survey of 1800") == 1


def test_reader_kinship_in_body_and_origin_branch_order(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE persons SET given_name='Karel Josef' WHERE id='I1'")
        con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'",
                    ("---\ntitle: Rod\n---\n\nPracoval tam i druhý Karlův děda Jan. Karel se narodil v roce 1750.",))
        config = {"origins": {"kovar": {"branch": "kovar-dolni-lhota"}}}
        model = build_book_model(con, root, scope="lineage", target="kovar", editorial=config)
        assert model.chapters[0].branch_id == "kovar-dolni-lhota"
        assert model.river_branches[0].href == "#" + model.chapters[0].chapter_id
        text = build_book_html(model)
        assert "Karlův děda" not in text
        assert "Karel se narodil" in text


def test_general_caption_and_source_follow_editorial_settings(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        settings = {"replacements": {"Křest Josefa": "Křestní zápis Josefa"}}
        general = build_book_model(con, root, editorial=settings)
        personal = build_book_model(con, root, edition="personal", editorial=settings)
        assert general.sources[0].title.startswith("Křestní zápis Josefa")
        assert general.chapters[0].archival_plates[0].title == general.sources[0].title
        assert personal.sources[0].title.startswith("Křest Josefa")


def test_named_line_uses_site_chain_and_keeps_affines_out_of_book(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE _meta SET value=json_set(value, '$.lineages[0].surname_line', json_array('josef-kovar-1830','matej-kovar-1865','living-proband')) WHERE key='project_json'")
        con.execute("UPDATE persons SET surname='Mlynář', full_name='František Mlynář' WHERE id='I100'")
        settings = {"origins": {"kovar": {"direct_title": "Horní Ves a Mlýny"}},
                    "omit_stories": ["data/pribehy/kovar/dolni-lhota.md"]}
        model = build_book_model(con, root, scope="surname", target="kovar", editorial=settings)
        assert model.chapters[0].person_ids == ["I32", "I16"]
        assert model.chapters[0].title == "Horní Ves a Mlýny"
        assert not any(c.branch_id for c in model.chapters)
        assert all(e.anchor_id != "p-I100" for group in model.register_groups for e in group.entries)
        family = build_book_model(con, root, editorial=settings)
        assert [s.title for s in family.chapters[0].stories] == ["Horní Ves a Mlýny"]
        assert con.execute("SELECT COUNT(*) FROM persons WHERE id='I100'").fetchone()[0] == 1


def test_fan_has_private_slots_and_named_ancestor_links(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        html = build_book_html(build_book_model(con, root))
    fan = html.split('id="sec-fan">')[1].split('class="fan-legend"')[0]
    assert "Jan Kovář" in fan and 'href="#p-I4"' in fan
    assert "Karel Kovář" not in fan and "Petr Kovář" not in fan
    assert "K 16" in fan and "1865" in fan


def test_static_map_projection_and_cached_image(tmp_path, monkeypatch):
    from engine.core import book_geography as geo
    points = [("a", "North", 51, 14), ("b", "South", 49, 13)]
    positions, scale, bbox = geo.project(points)
    assert positions["a"][1] < positions["b"][1] and scale > 0
    assert (bbox[2]-bbox[0]) / (bbox[3]-bbox[1]) == pytest.approx(5/3)
    calls = []
    def fetch(url):
        calls.append(url)
        return b"\xff\xd8\xffimage\xff\xd9"
    monkeypatch.setattr(geo, "_download_map", fetch)
    path = geo.static_map(bbox, tmp_path)
    assert geo.static_map(bbox, tmp_path) == path
    assert len(calls) == 1 and "North" not in calls[0] and "bboxSR=3857" in calls[0]


@pytest.mark.parametrize("edition", ["personal", "general"])
def test_shared_story_edits_and_record_exclusions(tmp_path, edition):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        settings = {"shared_replacements": {"je zapsán": "je uveden"},
                    "omit_records": ["rec_1750_bapt"]}
        model = build_book_model(con, root, editorial=settings, edition=edition)
        html = build_book_html(model)
        assert "je uveden" in html
        assert "Křest Josefa" not in html
        assert not any(s.record_id == "rec_1750_bapt" for s in model.sources)
        assert con.execute("SELECT id FROM records WHERE id='rec_1750_bapt'").fetchone()


def test_personal_direct_register_is_separate_from_unlinked_people(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar", edition="personal",
                                 editorial={"origins": {"kovar": {"direct_title": "Horní Ves"}}})
        group = model.register_groups[0]
        assert model.chapters[0].title == "Horní Ves"
        assert {e.anchor_id for e in group.entries if e.is_direct} == {
            "p-" + pid for pid in model.chapters[0].person_ids}
        assert not any(e.anchor_id == "p-I200" for e in group.entries)
        anchors = [e.anchor_id for g in model.register_groups for e in g.entries]
        assert len(anchors) == len(set(anchors)) and "p-I100" in anchors


def test_standalone_locator_uses_wide_map_and_supports_in_memory_export(tmp_path, monkeypatch):
    from engine.core import book_geography as geo
    root, db = _seed_book_workspace(tmp_path)
    monkeypatch.setattr(geo, "_download_map", lambda url: b"\xff\xd8image\xff\xd9")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE places SET lat=48,lon=14 WHERE id='PL1'")
        con.execute("UPDATE places SET lat=49,lon=15 WHERE id='PL2'")
        con.execute("UPDATE person_computed SET death_place_id='PL2' WHERE person_id='I8'")
        model = build_book_model(con, root, editorial={"origins": {"kovar": {"place_id": "PL1"}}})
        html = build_book_html(model, basemap=True)
        assert 'class="wide-origin"' in html
        assert 'src="data:image/jpeg;base64,' in html


def test_branch_titles_follow_privacy_and_lineage_numbers_survive_reordering(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        original = build_book_model(con, root)
        con.execute("UPDATE _meta SET value=json_set(value, '$.lineages', json_array(json_extract(value, '$.lineages[1]'), json_extract(value, '$.lineages[0]'))) WHERE key='project_json'")
        settings = {"branch_titles": {"kovar-dolni-lhota": "Karel Kovář"}}
        model = build_book_model(con, root, scope="lineage", target="kovar", editorial=settings)
        assert "Karel Kovář" not in build_book_html(model)
        family = build_book_model(con, root)
        assert family.fan_wedges[7].color == original.fan_wedges[7].color


def test_story_diagrams_follow_generations_with_prose_between_them(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    story = model.chapters[0].stories[0]
    story.paragraphs = [
        ("p", "[Josef](/osoba/josef-kovar-1830) raised [Matěj](/person/matej-kovar-1865/)."),
        ("p", "The family kept the mill."),
        ("h2", "The next generation"),
        ("p", "[Matěj](/person/matej-kovar-1865/) took over."),
        ("p", "His son [Václav](/relative/vaclav-kovar-1900/) moved away."),
        ("p", "[Jan](/person/jan-kovar-1935/) worked there too."),
    ]
    html = build_book_html(model)
    first, second = [m.start() for m in re.finditer('<div class="story-tree">', html)]
    assert first < html.index("family kept") < html.index("moved away") < second
    assert second < html.index("worked there")
    assert html.count('<div class="story-tree-block"><div class="story-tree">') == 2
    diagram = html[second:].split("</div>")[0]
    assert 'href="#p-I16"' in diagram and 'href="#p-I8"' in diagram
    assert 'href="#p-I4"' not in diagram


@pytest.mark.parametrize("scope", ["family", "lineage"])
def test_french_story_routes_use_register_and_protect_living_ids(tmp_path, scope):
    from engine.core.book_model import cited_records

    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE persons SET slug=NULL WHERE id IN ('I1', 'I32')")
        story = ("[Joseph](/personne/I32/) et [Mathieu](/parent/matej-kovar-1865/). "
                 "[Baptême](/acte/rec_1750_bapt/)\n\n"
                 "[Confidentiel](/personne/I1/)\n\n[Exemple public](/personne/I16/)")
        con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'", (story,))
        model = build_book_model(con, root, scope=scope, target="kovar")
    html = build_book_html(model)
    assert "Confidentiel" not in html and "Exemple public" in re.sub("<[^>]+>", "", html)
    assert 'href="#p-I32"><span class="dropcap">J</span>oseph</a>' in html
    assert 'href="#p-I16">Mathieu</a>' in html
    assert 'class="story-tree"' in html
    assert cited_records(story) == ["rec_1750_bapt"]
    assert 'Baptême<a class="sup-ref"' in html


def test_french_lineage_uses_local_counts_and_quotes(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar")
    model.epigraph_text = "Le moulin"
    html = build_book_html(model)
    assert " os." not in html and " pers." in html
    assert "«\u00a0Le moulin\u00a0»" in html


def test_sparse_surname_sections_flow_with_other_content(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE surnames SET data_json=?", (json.dumps({"names": ["Kovář"]}),))
        family = build_book_html(build_book_model(con, root))
        assert 'class="sn-head">Kovářové' not in family
        lineage = build_book_html(build_book_model(con, root, scope="lineage", target="kovar"))
        assert 'href="#sec-surname"' not in lineage and 'id="sec-surname"' not in lineage
        con.execute("UPDATE surnames SET data_json=?", (json.dumps({"origin": {"text": "From the valley"}}),))
        family = build_book_html(build_book_model(con, root))
        assert '<section class="surname-note">' in family
        assert family.index("From the valley") < family.index('class="story-wrap"')


def test_people_and_places_have_independent_index_pages(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    html = build_book_html(model)
    for key, title in [("persons", "Index des personnes"), ("places", "Index des lieux")]:
        assert f'href="#sec-index-{key}">{title}</a>' in html
        assert f'<section class="archive-sec" id="sec-index-{key}">' in html
    model.place_index = []
    assert 'sec-index-places' not in build_book_html(model)


@pytest.mark.parametrize("count", [1, 2])
def test_short_timeline_shares_the_locator_page(tmp_path, count):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar")
    assert len(model.river_branches) == 2
    model.river_branches = model.river_branches[:count]
    model.opening_geo.points = [("a", "Hill", 48, 14), ("b", "Valley", 49, 15)]
    html = build_book_html(model)
    assert html.index('id="sec-origin"') < html.index('id="sec-river"') < html.index('id="sec-surname"')
    assert 'class="compact-river"' in html


def test_branch_timeline_includes_last_recorded_death(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="surname", target="kovar")
    assert model.river_branches[-1].end_year == 1999
    assert model.chapters[-1].years_span.endswith("–1999")


@pytest.mark.parametrize("scope", ["family", "lineage"])
def test_linked_feature_follows_family_history_and_keeps_research_notes_local(tmp_path, scope):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'", (
            "---\ntitle: Histoire du village\n---\n\nEn 1900, voir [le moulin](/recits/kovar/moulin/).",))
        path = "data/stories/kovar/moulin.md"
        con.execute("INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)", (
            path, "Le moulin", "---\ntitle: Le moulin\n---\n\n## En 1700\n\nLe moulin ouvre.\n\n"
            "## Recherches\n\n- Chercher le nom du premier meunier dans les registres de la paroisse.", path))
        model = build_book_model(con, root, scope=scope, target="kovar")
    html = build_book_html(model)
    assert html.index("Histoire du village") < html.index('class="side-story"')
    assert html.count('class="side-story"') == 1
    assert "En marge du récit" in html
    assert html.count("Chercher le nom") == 1
    link = re.search(r'class="story-ref" href="#([^"]+)">le moulin</a>', html)
    assert link and html.count(f'id="{link[1]}"') == 1
    if scope == "family":
        chapter = html.split('id="chap-1">')[1].split('id="chap-2">')[0]
        assert chapter.index('class="plate-title"') < chapter.index('class="side-story"')
        assert 'class="closing-pedigree"' in chapter


def test_explicit_metadata_and_custom_routes(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(str(db)) as con:
        cfg = json.loads(con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()[0])
        cfg["url_policy"] = {"ancestor_prefix": "/tree/a/", "record_prefix": "/evidence/"}
        cfg["lineages"][0].update(main_story="history", anchor_person_id="I8", root_kekule=9,
                                  origin={"place_id": "PL1", "description": "Valley origin"})
        con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(cfg),))
        con.execute("DELETE FROM stories")
        for path, data in [
            ("data/stories/unrelated.md", "id: history\ntype: family_history\nlineage: kovar\ntitle: Main account\n---\n\n"
             "[Ancestor](/tree/a/josef-kovar-1830/) and [Evidence](/evidence/rec_1750_bapt/).\n\n"
             "<!-- personal: Your mill. -->\nThe mill.\n\n[Private](/tree/a/living-father/)"),
            ("data/stories/different.md", "id: craft\ntype: side_story\nparent_story: history\nlineage: kovar\ntitle: Craft\n---\n\nIn 1600."),
            ("data/stories/other.md", "id: notes\nlineage: kovar\ntype: research_note\npublication: web\n---\n\nWeb only.")]:
            con.execute("INSERT INTO stories VALUES (?,?,?,?)", (path, "Story", "---\n"+data, path))
        for scope in ("family", "lineage"):
            model = build_book_model(con, root, scope=scope, target="kovar")
            html = build_book_html(model)
            assert "Valley origin" in html and "Web only" not in html and "Private" not in html
            assert html.index("Main account") < html.index('class="side-story"')
            assert 'href="#p-I32"><span class="dropcap">A</span>ncestor' in html and 'Evidence<a class="sup-ref"' in html
            html = re.sub("<[^>]+>", "", html)
            assert "Your mill." not in html and "The mill." in html
            assert "I8" in model.chapters[0].person_ids
        html = build_book_html(build_book_model(con, root, edition="personal"))
        html = re.sub("<[^>]+>", "", html)
        assert "Your mill." in html and "The mill." not in html


def test_reject_invalid_publication_and_story_references(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        for field in ("publication: typo", "lineage: missing", "type: unknown",
                      "branch: missing", "type: side_story\nparent_story: missing"):
            con.execute("UPDATE stories SET body=? WHERE path='data/pribeh.md'",
                        ("---\nid: story\n" + field + "\n---\n\nTest.",))
            with pytest.raises(ValueError):
                build_book_model(con, root)


def test_sparse_project_keeps_story_without_lineages(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE _meta SET value=json_remove(value, '$.lineages') WHERE key='project_json'")
        html = build_book_html(build_book_model(con, root))
        assert "Kořeny v Horní Vsi" in html


def test_map_marker_and_parent_branch():
    from engine.core.book_metadata import validate_stories
    meta = validate_stories([
        {"path": "a", "body": "---\nid: a\nlineage: l\nbranch: b\n---\n\n## Town\n\n<!-- map: p -->"},
        {"path": "c", "body": "---\nid: c\nlineage: l\ntype: side_story\nparent_story: a\n---"}],
        {"l": {}}, {"b": "l"}, {"p"})
    assert meta["a"]["map_headings"] == {"p": "Town"}
    assert meta["c"]["branch"] == "b"


def test_unsynchronized_catalogue_does_not_render_empty_book(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("DELETE FROM _meta WHERE key='project_json'")
        with pytest.raises(ValueError, match="sync"):
            build_book_model(con, root)


def test_research_numbering_follows_catalogue_even_for_surname_scope(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("INSERT INTO research_items (id, public_flag, status, title, public_title, source_file) "
                    "VALUES ('a', 1, 'open', 'First', 'First', 'research.json')")
        con.execute("INSERT INTO research_item_persons VALUES ('a','I32','research.json')")
        model = build_book_model(con, root, scope="lineage", target="kovar")
        assert model.research_questions[0].title == "First"


def test_web_only_links_stay_out_of_both_book_editions():
    from engine.core.book_metadata import edition_text
    raw = ("<!-- personal: Your mill. -->\n"
           "The mill<!-- web --> ([map](/map/))<!-- /web -->.")
    assert edition_text(raw, "general", {}) == "The mill."
    assert edition_text(raw, "personal", {}) == "Your mill."


@pytest.mark.parametrize("profile", ["print", "mobile"])
def test_french_sosa_labels_and_ancestor_groups(tmp_path, profile):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE person_computed SET all_kekules_json='[8,10]' WHERE primary_kekule=8")
        model = build_book_model(con, root)
    html = build_book_html(model, profile=profile)
    assert not re.search(r"\bK\s+\d|numéros K\b", html)
    assert "Sosa 16" in html and "Sosa 10" in html
    assert "3ᵉ génération" in html
    register = html.split('id="reg-ancestors">')[1].split('</section>')[0]
    if profile == "print":
        assert "Côté paternel" in register
        assert 'class="family"' in register and "Kovářové" in register
        pair = register.split('class="kin"', 1)[1].split('class="kin"', 1)[0]
        assert 'id="p-I4"' in pair and 'id="p-I5"' in pair
    else:
        assert 'class="krcol' not in register
    for entry in model.register_groups[0].entries:
        assert register.count(f'id="{entry.anchor_id}"') == 1


def test_register_pagination_keeps_pairs_and_reuses_both_columns():
    from engine.core.book_register import paginate
    numbers = [4, 5, 6, 7, *range(48, 64)]
    pages = list(paginate(numbers, {k: 42 for k in numbers}, {}))
    assert pages[0][0] == (0, [4, 5])
    assert [side for side, keys in pages[-1]] == [1, 1]
    columns = [keys for page in pages for side, keys in page]
    assert sorted(k for keys in columns for k in keys) == numbers
    assert all(k ^ 1 in keys for keys in columns for k in keys)
    assert list(paginate([1], {1: 20}, {})) == [[(None, [1])]]


def test_deceased_root_precedes_both_sides(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE person_computed SET is_living=0 WHERE primary_kekule=1")
        html = build_book_html(build_book_model(con, root))
    register = html.split('id="reg-ancestors">')[1].split('</section>')[0]
    assert register.index('id="p-I1"') < register.index('class="duo"')
    assert register.count('id="p-I1"') == 1


def test_book_print_names_and_source_chronology(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE records SET year=NULL, title=id WHERE id='rec_1750_bapt'")
        con.execute("UPDATE persons SET full_name='? ?', given_name='?', surname='?' WHERE id='I4'")
        con.execute("UPDATE persons SET full_name='Jean MARTIN st.', given_name='Jean MARTIN', surname='st.' WHERE id='I5'")
        con.execute("UPDATE persons SET full_name='Alice (?)', given_name='Alice', surname='(?)' WHERE id='I6'")
        model = build_book_model(con, root)
    assert model.sources[0].year == 1830
    assert model.sources[0].portal == "Archives" and "_" not in model.sources[0].title
    html = build_book_html(model)
    assert "? ?" not in html and "Nom inconnu" in html
    assert 'id="p-I4"' in html
    assert not any(a == "p-I4" for _, _, a in model.person_index)
    assert model.person_index[0][1].startswith("Alice")
    assert any(label.startswith("Martin, Jean st.") for _, label, _ in model.person_index)


def test_book_place_pages_unique_before_limit():
    from engine.core.book_pdf import resolve_places
    anchors = {f"p-{i}": 5 if i < 7 else i for i in range(14)}
    markup = '<span class="place-pages">' + ", ".join(
        f'<a class="idx-pg" href="#{key}"></a>' for key in anchors) + '</span>'
    result = resolve_places(markup, anchors)
    assert re.findall('href="#(.*?)"', result) == ['p-0', 'p-7', 'p-8', 'p-9', 'p-10', 'p-11']


def test_book_typesetting_and_localization(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    sp = model.chapters[0].surname_profile
    sp.origin_sources = ["*A & B*"]
    model.chapters[0].stories[0].paragraphs = [
        ("h2", "Le village (1850–1860)"), ("p", "Voir [*Le livre*](https://example.org).")]
    html = build_book_html(model)
    assert "<em>A &amp; B</em>" in html and "<em>Le livre</em>" in html
    assert 'class="story-cue">1850–1860</span> Le village</h4>' in html
    assert ".src-tbl tr { break-inside: avoid;" in html
    assert "Archives\u00a0↗" in html and "Outlines:" not in html
    assert "text-overflow: ellipsis" not in html
    assert "#sec-deep-plates > .ped-plate { break-before: auto;" in html
    assert "height: 124mm" not in html


def test_story_opening_stays_with_its_heading_and_short_sections_flow(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    model.chapters[0].stories[0].paragraphs = [("h2", "Le village"), ("p", "Une famille.")]
    html = build_book_html(model)
    assert '<div class="story-opening"><h4 class="story-h4">Le village</h4><p' in html
    assert '.story-wrap > .ped-plate { break-before: auto;' in html
    assert '.archive-sec[id^="reg-"] + .archive-sec[id^="reg-"]' in html


def test_print_index_preserves_spelling_and_annotations():
    from engine.core.book_model import _index_name, _fmt_date

    def indexed(given, surname):
        return _index_name(dict(given_name=given, surname=surname, full_name=f"{given} {surname}"))

    assert indexed("Eva Šedivá", "Sedivá") == "Šedivá, Eva"
    assert indexed("Eva Sedivá", "Šedivá") == "Šedivá, Eva"
    assert indexed("Otec Jana Malého", "(?)") == "Otec Jana Malého (?)"
    assert indexed("Marie Dupré", "Dupre") == "Dupré, Marie"
    assert indexed("Marie Dupré", "Dupré (?)") == "Dupré (?), Marie"
    assert indexed("Marie Dupré", "(?)") == "Dupré, Marie (?)"
    assert indexed("Marie Dupré", "(Roux)") == "Dupré, Marie (Roux)"
    assert indexed("Marie Anne", "") == "Marie Anne"
    assert _fmt_date("1812-06", None, "cs") == "6/1812"
    assert _fmt_date("1812-06", None, "fr") == "06/1812"


def test_print_linked_opening_and_citation(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    ch = model.chapters[0]
    ch.surname_profile.origin_sources = ["[*Gazette*](https://example.org/a)"]
    ch.stories[0].paragraphs = [("p", "[Une](https://example.org) famille."), ("p", "Ensuite.")]
    html = build_book_html(model)
    assert 'href="https://example.org/a" target="_blank"><em>Gazette</em>' in html
    assert '<span class="dropcap">U</span>ne</a>' in html
    assert ' · <a class="ext-ref"' not in html.split('<table class="src-tbl">')[1].split('</table>')[0]
    assert '.src-tbl .ext-ref { white-space: nowrap; hyphens: none;' in html
    assert '.src-tbl tbody tr:nth-last-child(-n+5)' in html


@pytest.mark.parametrize("locale,heading,system", [
    ("cs", "Jak číst tuto knihu", "Kekulé"),
    ("fr", "Comment lire ce livre", "Sosa"),
    ("en", "How to read this book", "Ahnentafel"),
])
def test_book_reader_pages_follow_register(tmp_path, locale, heading, system):
    root, db = _seed_book_workspace(tmp_path, locale=locale)
    with sqlite3.connect(str(db)) as con:
        for scope in ("family", "lineage", "branch"):
            target = None if scope == "family" else "kovar"
            if scope == "branch":
                target = con.execute("SELECT id FROM branches LIMIT 1").fetchone()[0]
            model = build_book_model(con, root, scope=scope, target=target)
            html = build_book_html(model)
            assert html.index('class="front-matter"') < html.index('id="sec-guide"') < html.index('id="sec-glossary"') < html.index('id="sec-index-persons"')
            guide = html.split('id="sec-guide">')[1].split('</section>')[0]
            assert heading in guide and 'href="#sec-glossary"' in guide
            assert 'href="#sec-guide"' in html and 'href="#sec-glossary"' in html
            if scope in ("family", "lineage"):
                register_id = "reg-ancestors" if scope == "family" else "reg-lineage"
                assert system in guide and f'href="#{register_id}"' in guide
                assert "d’Aboville" not in guide
            else:
                assert "d’aboville" in guide.lower() and "A1.2.1" in guide and system not in guide
            assert set(re.findall('href="#([^"]+)"', guide)) <= set(re.findall(' id="([^"]+)"', html))


def test_book_glossary_public_terms_only(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        terms = {"Meunier": "Métier & <outil>", "Rivière": "Karel Kovář", "Absent": "Unused term"}
        con.execute("UPDATE _meta SET value=json_set(value, '$.site.glossary', json(?)) WHERE key='project_json'", (json.dumps(terms),))
        model = build_book_model(con, root)
    model.chapters[0].stories[0].paragraphs = [("p", "Un meunier près de la rivière.")]
    model.sources = []
    html = build_book_html(model, profile="mobile")
    glossary = html.split('id="sec-glossary">')[1].split('</section>')[0]
    assert "Métier &amp; &lt;outil&gt;" in glossary
    assert "Karel Kovář" not in html and "Unused term" not in glossary
    assert 'href="#sec-sources"' not in glossary
    assert 'href="#' + model.chapters[0].chapter_id + '"' in glossary


def test_reader_glossary_matches_archival_words_and_occupations(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="cs")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    model.chapters[0].stories[0].paragraphs = [("p", "V matrice je zápis o křtu chalupníka.")]
    glossary = build_book_html(model).split('id="sec-glossary">')[1].split('</section>')[0]
    assert all(f"<dt>{term}<" in glossary for term in ("Matrika", "Křest", "Chalupník"))
    assert "<dt>Sčítání lidu<" not in glossary


def test_reader_source_link_is_inline_inside_flex_item(tmp_path):
    # WeasyPrint drops the PDF annotation when an anchor is itself a flex item.
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root)
    guide = build_book_html(model).split('id="sec-guide">')[1].split('</section>')[0]
    assert '<div class="read-source"><span><a href="#src-1">' in guide


def test_insee_share_uses_connected_tree_across_editions(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE places SET country='FR', admin_code='42001' WHERE id='PL1'")
        stats = dict(provider="fr-insee", unit="births", period=[1891, 2000], total=400,
                     by_name={"KOVAR": 400}, regions={"42": 150})
        con.execute("UPDATE surnames SET data_json=?", (json.dumps({"stats": stats}),))
        model = build_book_model(con, root)
        html = build_book_html(model)
        assert "1,00 %" in html and "4 / 400" in html and "1891–2000" in html
        assert "Karel Kovář" not in html and 'id="p-I1"' not in html
        branch = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
        assert "4 / 400" in build_book_html(branch)
        con.execute("UPDATE person_computed SET in_main_component=0 WHERE person_id='I2'")
        assert "0,75 %" in build_book_html(build_book_model(con, root))
        con.execute("UPDATE person_computed SET death_year=1971 WHERE person_id='I8'")
        assert "0,50 %" in build_book_html(build_book_model(con, root))
        stats["by_name"]["OTHER"] = 0
        con.execute("UPDATE surnames SET data_json=?", (json.dumps({"stats": stats}),))
        assert 'class="sn-coverage"' not in build_book_html(build_book_model(con, root))


def test_czech_resident_snapshot_is_not_historical_surname_count(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="cs")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE surnames SET data_json=json_set(data_json,'$.stats.unit','residents','$.stats.period',json('[2017,2017]'))")
        con.execute("UPDATE places SET country='CZ' WHERE id='PL1'")
        con.execute("UPDATE person_computed SET death_year=2020 WHERE person_id='I4'")
        model = build_book_model(con, root)
        html = build_book_html(model)
        assert "4 / 1 284" in html and "0,31 %" in html
        con.execute("UPDATE persons SET surname='Kovar' WHERE id='I102'")
        con.execute("UPDATE person_computed SET birth_year=NULL, in_main_component=0 WHERE person_id='I102'")
        for scope in ("family", "lineage", "branch"):
            model = build_book_model(con, root, scope=scope, target="kovar-dolni-lhota" if scope == "branch" else "kovar")
            assert "4 / 1 284" in build_book_html(model)
        con.execute("UPDATE person_computed SET birth_year=2018 WHERE person_id='I102'")
        assert "3 / 1 284" in build_book_html(build_book_model(con, root))
        con.execute("INSERT INTO events(id,kind,year,month,precision,place_id,source_file) VALUES('home','residence',2017,1,'month','PL1','events.json')")
        for pid, role in [('I4','principal'), ('I4','resident'), ('I2','principal'), ('I8','mentioned')]:
            con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES('home',?,?, 'events.json')", (pid, role))
        html = build_book_html(build_book_model(con, root))
        assert "2 / 1 284" in html and "0,16 %" in html


def test_book_insee_locations_and_unknowns_match_site(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(str(db)) as con:
        stats = dict(provider="fr-insee", unit="births", period=[1891, 2000], total=200,
                     by_name={"KOVAR": 200}, regions={"42": 150})
        con.execute("UPDATE surnames SET data_json=?", (json.dumps({"stats": stats}),))
        def counts():
            result = build_book_model(con, root).chapters[0].surname_profile.coverage
            return result.count, result.unknown
        assert counts() == (4, 4)
        con.execute("UPDATE places SET country='FR', admin_code='97101' WHERE id='PL1'")
        con.execute("UPDATE person_computed SET death_year=1965 WHERE person_id='I8'")
        assert counts() == (4, 2)
        con.execute("UPDATE person_computed SET birth_year=1899 WHERE person_id='I8'")
        assert counts() == (3, 2)
        con.execute("UPDATE places SET country='BE' WHERE id='PL1'")
        assert counts() == (2, 2)


def test_snapshot_excludes_foreign_branch_and_contacts_without_changing_tree(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="cs")
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE surnames SET data_json=json_set(data_json,'$.stats.unit','residents','$.stats.period',json('[2017,2017]'))")
        con.execute("UPDATE person_computed SET death_year=2020 WHERE person_id='I4'")
        con.execute("UPDATE persons SET maiden_surname='Other' WHERE id='I4'")
        con.execute("UPDATE persons SET maiden_surname='Kovářová', surname='Other' WHERE id='I3'")
        con.execute("UPDATE branches SET extra_json=?", (json.dumps({"member_slugs": ["living-cousin"]}),))
        excluded = {"branches": ["kovar-dolni-lhota"], "people": ["I2"]}
        con.execute("UPDATE _meta SET value=json_set(value,'$.lineages[0].mvcr_exclude',json(?)) WHERE key='project_json'", (json.dumps(excluded),))
        def count():
            return build_book_model(con, root).chapters[0].surname_profile.coverage.count
        assert count() == 2
        con.execute("UPDATE places SET country='US' WHERE id='PL1'")
        con.execute("INSERT INTO events(id,kind,year,month,precision,place_id,source_file) VALUES('home','residence',2017,1,'month','PL1','events.json')")
        con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES('home','I4','principal','events.json')")
        assert count() == 1
        assert 'id="p-I4"' in build_book_html(build_book_model(con, root))


def test_czech_estimate_infers_married_name_once_and_respects_exclusions(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE surnames SET data_json=json_set(data_json,'$.stats.unit','residents','$.stats.period',json('[2017,2017]'))")
        def estimate():
            return build_book_model(con, root).chapters[0].surname_profile.coverage
        base = estimate().count
        con.execute("INSERT INTO relationships(id,kind,role,from_person_id,to_person_id,status,source_file) VALUES('m','couple','marriage','I3','I4','accepted','rels.json')")
        assert estimate().count == base + 1
        assert estimate().inferred == 1
        assert "Předpokládané příjmení po sňatku: 1" in build_book_html(build_book_model(con, root))
        con.execute("UPDATE persons SET surname='Other' WHERE id='I3'")
        assert estimate().count == base
        con.execute("UPDATE persons SET surname='Kovář' WHERE id='I3'")
        assert estimate().count == base + 1 and estimate().inferred == 0
        con.execute("UPDATE persons SET surname=maiden_surname WHERE id='I3'")
        con.execute("UPDATE _meta SET value=json_set(value,'$.lineages[0].mvcr_exclude.people',json('[\"I4\"]')) WHERE key='project_json'")
        assert estimate().count == base
        con.execute("UPDATE relationships SET to_person_id='I2' WHERE id='m'")
        con.execute("INSERT INTO events(id,kind,year,month,precision,source_file) VALUES('wed','marriage',2017,5,'month','events.json')")
        con.executemany("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES('wed',?,?,'events.json')", [('I2','groom'), ('I3','bride')])
        assert estimate().count == base
        con.execute("UPDATE events SET year=2010 WHERE id='wed'")
        assert estimate().count == base + 1


def test_general_lineage_uses_places_and_keeps_descendants_together(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    settings = {"origins": {"kovar": {"direct_title": "Horní Ves · přímá linie"}},
                "branch_titles": {"kovar-dolni-lhota": "Dolní Lhota · čp. 7 · pravděpodobná vazba"}}
    with sqlite3.connect(str(db)) as con:
        def book(edition):
            return build_book_model(con, root, scope="lineage", target="kovar",
                                    edition=edition, editorial=settings)
        general, personal = book("general"), book("personal")
        assert [c.title for c in general.chapters] == ["Horní Ves", "Dolní Lhota · čp. 7"]
        assert not any(b.is_direct for b in general.river_branches)
        assert not any(e.is_direct for g in general.register_groups for e in g.entries)
        assert sorted(e.anchor_id for g in general.register_groups for e in g.entries) == sorted(
            e.anchor_id for g in personal.register_groups for e in g.entries)
        html = build_book_html(general)
        assert "pravděpodobná vazba" not in html and "přímá linie" not in html
        assert "reg-direct" not in html
        assert "pravděpodobná vazba" in build_book_html(personal)


@pytest.mark.parametrize("edition", ["general", "personal"])
def test_descendant_references_are_unique_across_branches_and_founders(tmp_path, edition):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        con.execute("UPDATE persons SET surname='Kovář' WHERE id='I7'")
        con.execute("UPDATE branches SET founder_ids_json='[\"I100\",\"I100\",\"I200\"]'")
        model = build_book_model(con, root, scope="surname", target="kovar", edition=edition)
    groups = model.register_groups
    numbers = [e.number for g in model.register_groups for e in g.entries]
    assert len(set(numbers)) == len(numbers)
    assert groups[0].title.startswith("A · Rozrod (d’Aboville) · ")
    first = {e.anchor_id: e.number for e in groups[0].entries}
    assert first["p-I100"] == "A1" and first["p-I200"] == "A2"
    assert groups[1].entries[0].number == "B1"
    for group in groups:
        seen = set()
        for e in group.entries:
            assert e.gen == e.number.count(".") + 1
            if "." in e.number:
                assert e.number.rsplit(".", 1)[0] in seen
            seen.add(e.number)


def test_french_general_register_omits_relationship_label(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    settings = {"branch_titles": {"kovar-dolni-lhota": "Le Moulin · lien non établi"}}
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="surname", target="kovar", editorial=settings)
        assert model.register_groups[0].title.endswith(" · Le Moulin")
        assert "lien non établi" not in build_book_html(model)


def test_book_library_is_atomic_and_obeys_visibility(tmp_path, monkeypatch):
    from engine.core import book_library as library

    root, db = _seed_book_workspace(tmp_path)
    output = db.parent / "books"

    def render(job, press=None):
        _, _, dest, target, edition = job
        Path(dest).write_bytes(b"%PDF-")
        return {"slug": target, "edition": edition, "sources": []}

    monkeypatch.setattr(library, "_render", render)
    library.publish(root, db, jobs=1)
    manifest = output / "catalog.json"
    old = manifest.read_bytes()
    volumes = json.loads(old)["volumes"]
    assert not library.publish(root, db, jobs=1)
    stale = json.loads(old)
    stale["register_version"] = 3
    manifest.write_text(json.dumps(stale))
    assert library.publish(root, db, jobs=1)
    old = manifest.read_bytes()
    assert {v["slug"] for v in volumes} == {None, "kovar", "novak"}
    assert {v["edition"] for v in volumes} == {"general"}
    with sqlite3.connect(db) as con:
        con.execute("UPDATE _meta SET value=json_set(value,'$.living_policy.show_on_web',json('true')) WHERE key='project_json'")
    monkeypatch.setattr(library, "_render", lambda job, press=None: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        library.publish(root, db, jobs=1)
    assert manifest.read_bytes() == old
    monkeypatch.setattr(library, "_render", render)
    library.publish(root, db, jobs=1)
    assert len(json.loads(manifest.read_text())["volumes"]) == 6


def test_volumes_that_share_pictures_never_see_half_of_one(tmp_path, monkeypatch):
    """Two processes make the same picture or map at the same time in one folder."""
    from engine.core import book_geography, export_book as exporter

    source, cache = tmp_path / "scan.jpg", tmp_path / "cache"
    source.write_bytes(b"scan")
    seen = []

    def magick(command, **_options):
        Path(command[-1]).write_bytes(b"half")
        seen.extend(path.name for path in cache.iterdir())
        Path(command[-1]).write_bytes(b"complete")
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(exporter.shutil, "which", lambda name: name)
    monkeypatch.setattr(exporter.subprocess, "run", magick)
    uri = exporter._prepare_image_uri(str(source), str(cache))
    final = Path(uri.removeprefix("file://"))
    assert final.read_bytes() == b"complete" and len(seen) == 1 and final.name not in seen
    assert [path.name for path in cache.iterdir()] == [final.name]

    monkeypatch.setattr(book_geography, "_download_map", lambda url: b"\xff\xd8map\xff\xd9")
    real, moved = book_geography.os.replace, []
    monkeypatch.setattr(book_geography.os, "replace", lambda new, to: moved.append((Path(to).exists(), Path(new).read_bytes()))
                        or real(new, to))
    book_geography.static_map((0, 0, 1, 1), str(cache))
    assert moved == [(False, b"\xff\xd8map\xff\xd9")]


def test_cover_can_be_omitted_or_rendered_alone(tmp_path):
    """Print interiors exclude the cover; the cover is separate artwork (guided publishing: layout facts)."""
    root, db_path = _seed_book_workspace(tmp_path)
    con = sqlite3.connect(str(db_path))
    try:
        model = build_book_model(con, root, scope="family")
    finally:
        con.close()
    full = build_book_html(model, theme_name="heirloom", profile="print")
    interior = build_book_html(model, theme_name="heirloom", profile="print", cover="omit")
    cover = build_book_html(model, theme_name="heirloom", profile="print", cover="only")
    assert 'class="cover-page"' in full
    assert 'class="cover-page"' not in interior
    assert 'id="sec-guide"' in interior or "sec-guide" in interior
    assert 'class="cover-page"' in cover
    assert "sec-guide" not in cover and "register" not in cover.split("<body>", 1)[1]
    with pytest.raises(ValueError):
        build_book_html(model, theme_name="heirloom", profile="print", cover="sometimes")


def test_export_book_passes_the_cover_choice_and_reports_it(tmp_path):
    root, db_path = _seed_book_workspace(tmp_path)
    con = sqlite3.connect(str(db_path))
    try:
        res = export_book(con, root, out_path=str(tmp_path / "interior.html"), scope="family", cover="omit")
        cov = export_book(con, root, out_path=str(tmp_path / "cover.html"), scope="family", cover="only")
    finally:
        con.close()
    assert res["cover"] == "omit" and cov["cover"] == "only"
    assert 'class="cover-page"' not in (tmp_path / "interior.html").read_text(encoding="utf-8")
    assert 'class="cover-page"' in (tmp_path / "cover.html").read_text(encoding="utf-8")


def test_approved_photos_render_as_a_gallery(tmp_path):
    """Guided publishing passes owner-approved pictures; the book shows them with their captions."""
    root, db_path = _seed_book_workspace(tmp_path)
    photo = tmp_path / "mill.jpg"
    photo.write_bytes((Path(ROOT) / "tests" / "fixtures" / "publication" / "ashwell" / "media" / "tom-1950.jpg").read_bytes())
    con = sqlite3.connect(str(db_path))
    try:
        model = build_book_model(con, root, scope="family")
    finally:
        con.close()
    html = build_book_html(model, theme_name="heirloom", profile="print",
                           photos=[{"path": str(photo), "caption": "The mill, 1950"}])
    assert 'photos-section' in html and "The mill, 1950" in html and "Fotografie" in html
    assert 'photos-section' not in build_book_html(model, theme_name="heirloom", profile="print")


# --- photographs inside stories (guided publishing) ---------------------------------------------------------------

from engine.core.export_book import photo_layout  # noqa: E402


def test_photo_layout_keeps_aspect_and_aims_for_300_ppi():
    # A 741 x 1024 px portrait: at 300 ppi it is 86.7 mm tall, smaller than the single-photo cap.
    (single,) = photo_layout([{"width_px": 741, "height_px": 1024}])
    assert round(single["height_mm"], 1) == 86.7 and abs(single["width_mm"] / single["height_mm"] - 741 / 1024) < 0.002
    assert single["effective_ppi"] == 300 and single["low_resolution"] is False


def test_photo_layout_puts_a_pair_on_one_row_at_one_height():
    pair = photo_layout([{"width_px": 741, "height_px": 1024}, {"width_px": 1550, "height_px": 2400}])
    assert pair[0]["height_mm"] == pair[1]["height_mm"]
    assert pair[0]["width_mm"] + pair[1]["width_mm"] + 6 <= 140.01
    assert all(p["effective_ppi"] >= 300 for p in pair)


def test_photo_layout_never_prints_below_the_minimum_and_flags_low_resolution():
    (tiny,) = photo_layout([{"width_px": 200, "height_px": 300}])
    assert tiny["height_mm"] == 50 and tiny["low_resolution"] is True and tiny["effective_ppi"] < 200


def test_a_big_landscape_photo_stays_inside_the_column():
    (wide,) = photo_layout([{"width_px": 6000, "height_px": 2000}])
    assert wide["width_mm"] <= 140.01 and wide["effective_ppi"] >= 300


def test_photos_without_pixel_sizes_still_render():
    (unknown,) = photo_layout([{}])
    assert unknown["width_mm"] is None and unknown["effective_ppi"] is None


@pytest.mark.parametrize("scope,target", [
    ("family", None), ("lineage", "kovar"), ("surname", "kovar"), ("branch", "kovar-dolni-lhota"),
])
def test_print_tree_register_preserves_scope_and_links(tmp_path, monkeypatch, scope, target):
    root, db = _seed_book_workspace(tmp_path, locale="fr")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root, scope=scope, target=target)
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    html = build_book_html(model, measure_register=True)
    assert 'class="tree-sheet"' in html
    assert 'class="family-fork"' in html
    assert 'class="tree-sheet"' not in build_book_html(model, measure_register=True, profile="mobile")
    entries = [e for g in model.register_groups for e in g.entries]
    for e in entries:
        assert html.count(f'id="{e.anchor_id}"') == 1
        assert e.name in html
        cell = html.split(f'id="{e.anchor_id}"', 1)[1].split('</div>', 1)[0]
        if scope in ("family", "lineage"):
            assert f'<span class="ft-gen">G{e.gen}</span>' in cell
        else:
            sheet = next(s for s in html.split('class="tree-sheet"')[1:]
                         if f'id="{e.anchor_id}"' in s.split('</section>')[0])
            assert f'Génération {e.gen}' in sheet.split('</section>')[0]
    assert "G1" in html.split('class="ft-guide">')[1].split("</div>")[0]
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(re.findall(r' id="([^"]+)"', html))
    assert 'id="p-I102"' not in html and "Lukáš Kovář" not in html
    if scope == "lineage":
        assert "Matěj Kovář" in html and 'id="p-I100"' in html
        assert 'id="p-I101"' not in html
    if scope == "family":
        assert 'class="tree-route"' in html
        assert "Grands-parents" in html and "Actes par personne" in html
    if scope == "surname":
        assert 'id="reg-unlinked"' in html


def test_print_tree_uses_actual_parent_edges_and_hidden_roots(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE persons SET privacy='restricted' WHERE id='I9'")
        model = build_book_model(con, root, rendition="shared")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    html = build_book_html(model, measure_register=True)
    assert "Grandparents" in html
    assert 'id="p-I9"' not in html and "Božena Horáková" not in html
    assert 'id="p-I2"' not in html and "Petr Kovář" not in html
    assert 'id="p-I4"' in html and 'id="p-I8"' in html


def test_family_groups_preserve_single_parents_and_pedigree_collapse(tmp_path):
    from collections import defaultdict
    from engine.core.book_trees import families
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar")
    parents = defaultdict(list)
    for pid, children in model.registered_children.items():
        for child in children:
            parents[child].append(pid)
    group = model.register_groups[0]
    cards = families(group, parents)
    assert cards[0].focus == "p-I8"
    assert cards[0].sides == [("p-I16", ["p-I32"])]
    assert ("children", ["p-I16"], ["p-I100"]) in cards[0].relatives
    assert ("partner", ["p-I8"], ["p-I9"]) in cards[0].relatives
    parents["p-I8"].append("p-I32")
    cards = families(group, parents)
    assert cards[0].sides == [("p-I16", ["p-I32"]), ("p-I32", [])]
    assert len(cards) == 1


def test_print_tree_routes_distinguish_five_overlaps_and_keep_sixth_page_link():
    from engine.core.book_trees import Block, Cell, _routes
    origins = [Cell("grand", "<!--page-->", target=f"tree-{i}", y=i * 6) for i in range(6)]
    blocks = [Block("start", 40, origins, "")]
    for i in range(6):
        blocks.append(Block(str(i), 10, [Cell("focus", "")], "", y=50 + 15 * i))
    _, svg = _routes(blocks)
    assert svg.count('class="tree-route"') == 5
    assert len({c.tone for c in origins[:5]}) == 5
    assert len(set(re.findall(r'stroke-dasharray="([^"]+)"', svg))) == 4
    assert [b.cells[0].tone for b in blocks[1:]] == [c.tone for c in origins]
    assert 'href="#tree-5"' in origins[5].markup(set(), "p.")


def test_print_tree_marks_only_recorded_unions(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root)
        assert build_book_html(model, measure_register=True).count('class="tree-union"') == 1
        con.execute("DELETE FROM relationships WHERE kind='spouse'")
        model = build_book_model(con, root)
        assert 'class="tree-union"' not in build_book_html(model, measure_register=True)


def test_family_print_links_recorded_partners_without_showing_hidden_child(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO relationships VALUES ('union','spouse','I4','I5','spouse',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, rendition="shared")
    html = build_book_html(model, measure_register=True)
    register = html.split('id="reg-ancestors"')[1].split('id="tree-sources"')[0]
    assert 'Partner<br><a href="#p-I4">Jan Kovář</a>' in register
    assert 'href="#p-I5">Marie Dvořáková</a>' in register
    assert register.count('id="p-I5"') == 1
    assert 'p-I2"' not in register and "Petr Kovář" not in register
    assert 'Partner<br><a href="#p-I6">' not in register


def test_print_tree_pagination_and_oversize_fallback(tmp_path, monkeypatch):
    from engine.core.book_trees import Block, Cell, _blocks, _pages
    blocks = [Block(str(i), h, [], "") for i, h in enumerate([150, 100, 120])]
    assert [len(page) for page in _pages(blocks)] == [1, 2]
    peers = [(Cell("relation", "Children", height=5), [Cell("relative", "A", height=60)])] * 4
    assert len(list(_blocks("a", Cell("single", "B", height=5), [], peers))) == 2
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root)
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {"0": 300})
    html = build_book_html(model, measure_register=True)
    assert 'class="tree-sheet"' not in html and 'href="#tree-sources"' not in html
    assert all(html.count(f'id="{e.anchor_id}"') == 1 for g in model.register_groups for e in g.entries)


def test_branch_tree_keeps_only_outside_partners_in_extra_details(tmp_path):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE branches SET founder_ids_json = ?", (json.dumps(["I100", "I9"]),))
        for mate in ("I9", "I5", "I3"):
            con.execute("INSERT INTO relationships VALUES (?,'spouse','I100',?,'spouse',"
                        "'accepted',NULL,'','test')", ("union-" + mate, mate))
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
    entry = next(e for g in model.register_groups for e in g.entries if e.anchor_id == "p-I100")
    assert entry.partners == ["p-I9"]
    assert entry.tree_details and "Marie Dvořáková" in entry.tree_details
    assert "Božena Horáková" not in entry.tree_details and "Eva Nováková" not in entry.tree_details


def test_descendant_tree_groups_leaf_siblings_and_keeps_their_numbers(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO relationships VALUES ('sib','parent_child','I100','I200','father',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    register = build_book_html(model, measure_register=True).split('class="ft-chart"')[1].split("</section>")[0]
    assert register.count('id="tree-p-') == 1
    assert register.count('class="ft-cell ft-parent"') == 2  # both in the children column
    assert register.index('id="p-I100"') < register.index('id="p-I101"')
    for entry in model.register_groups[0].entries:
        assert f'id="{entry.anchor_id}"' in register and entry.number in register


def test_descendant_print_joins_a_parents_sibling_on_the_same_fork(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        # The shorter path comes first in the register. Both paths share a founder.
        con.execute("INSERT INTO relationships VALUES ('sib','parent_child','I100','I200','father',"
                    "'accepted',NULL,'','test')")
        con.execute("INSERT INTO relationships VALUES ('child','parent_child','I101','I6','mother',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    html = build_book_html(model, measure_register=True)
    register = html.split('class="tree-sheet"')[1].split("</section>")[0]
    assert register.count('id="tree-p-') == 1
    assert 'id="tree-p-I100"' in register
    assert 'class="ft-cell ft-parent" id="p-I200"' in register
    assert 'class="ft-cell ft-grand" id="p-I6"' in register
    assert register.index('id="p-I100"') < register.index('id="p-I101"') < register.index('id="p-I6"')
    assert 'class="ft-gen"' not in register
    for generation in (1, 2, 3):
        assert register.count(f'Generation {generation}') == 1
    assert register.count('class="family-fork"') == 2
    assert "Grandchildren" in register and "Grandparents" not in register
    assert "left to right" in register and "lines to the parents" not in register
    assert "founder in generation 1" in register and "G2" not in register


def test_print_descendants_continue_at_grandchildren_and_keep_other_parent(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        con.execute("INSERT INTO relationships VALUES ('other','parent_child','I100','I4','mother',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, scope="surname", target="kovar")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {"0": 15})
    register = build_book_html(model, measure_register=True).split('class="tree-sheet"')[1].split("</section>")[0]
    assert "Vnoučata" in register and "Prarodiče" not in register
    assert register.index('id="p-I32"') < register.index('id="p-I16"') < register.index('id="p-I8"')
    assert 'class="tree-route"' in register and 'id="tree-p-I100"' in register
    assert 'href="#p-I8"' in register.split('id="p-I4"')[1].split("</div>")[0]


def test_sibling_continuations_share_visible_parents_and_hide_estimate_floor(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {
        str(i): 10 for i in range(markup.count("data-tree-measure="))})
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        for child in ("I8", "I100"):
            con.execute("INSERT INTO relationships VALUES (?,'parent_child','I5',?,'mother',"
                        "'accepted',NULL,'','test')", ("mother-" + child, child))
        con.execute("UPDATE person_computed SET birth_year=NULL,est_birth_min=1801,est_birth_max=1905 "
                    "WHERE person_id='I100'")
        for privacy in ("public", "restricted"):
            if privacy == "restricted":
                con.execute("UPDATE persons SET privacy='restricted' WHERE id='I5'")
            model = build_book_model(con, root, scope="surname", target="kovar", rendition="shared")
            html = build_book_html(model, measure_register=True)
            register = html.split('id="reg-descendants"')[1].split('id="reg-unlinked"')[0]
            assert 'class="sibling-trunk"' in register
            head = register.split('class="ft-cell ft-household"')[1].split('</div>')[0]
            assert "Matěj Kovář" in head and 'href="#p-I16"' in head
            assert ("Marie Dvořáková" in head) == (privacy == "public")
            assert "3. generace" in register and "Sourozenci" in register
            assert "5. generace" not in register
            assert 'class="ft-next" href="#tree-p-I' in register
            assert "~1801" not in register
            assert 'id="p-I5"' not in register
            for entry in model.register_groups[0].entries:
                assert html.count(f'id="{entry.anchor_id}"') == 1
                if entry.anchor_id == "p-I100":
                    assert entry.tree_years.endswith("1962") and "1801" not in entry.tree_years


@pytest.mark.parametrize("continuation", [False, True])
def test_vertical_descendants_split_children_by_recorded_parent(tmp_path, monkeypatch, continuation):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        con.execute("DELETE FROM relationships WHERE id='R11'")
        if continuation:
            con.execute("UPDATE persons SET surname='Kovář' WHERE id IN ('I6', 'I100')")
            for parent, child in (("I100", "I6"), ("I6", "I32")):
                con.execute("INSERT INTO relationships VALUES (?,'parent_child',?,?,'father',"
                            "'accepted',NULL,'','test')", ("up-" + child, parent, child))
        con.execute("INSERT INTO relationships VALUES ('other','parent_child','I5','I16','mother',"
                    "'accepted',NULL,'','test')")
        con.execute("INSERT INTO relationships VALUES ('son','parent_child','I8','I200','father',"
                    "'accepted',NULL,'','test')")
        con.execute("INSERT INTO relationships VALUES ('mum','parent_child','I7','I200','mother',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, scope="surname", target="kovar")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {
        str(i): 9 for i in range(markup.count("data-tree-measure="))})
    html = build_book_html(model, measure_register=True)
    tree = html.split('id="reg-descendants"')[1].split('id="reg-unlinked"')[0]
    assert 'class="vertical-fork"' in tree
    assert "Marie Dvořáková" in tree.split('id="p-I16"')[0]
    if not continuation:
        assert "Other parent · Marie Dvořáková" in tree
        assert "Parents · Josef Kovář" not in tree
    assert "Generation 4" in tree
    assert "Anna Svobodová" in tree and "Božena Horáková" in tree
    assert tree.index("Anna Svobodová") < tree.index('id="p-I200"')
    assert tree.index("Božena Horáková") < tree.index('id="p-I4"')
    for entry in model.register_groups[0].entries:
        assert html.count(f'id="{entry.anchor_id}"') == 1
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(re.findall(r' id="([^"]+)"', html))


def test_sibling_heading_only_includes_the_shared_parent(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        for child, parent in (("I8", "I5"), ("I100", "I7")):
            con.execute("INSERT INTO relationships VALUES (?,'parent_child',?,?,'mother',"
                        "'accepted',NULL,'','test')", ("mother-" + child, parent, child))
        con.execute("UPDATE persons SET full_name='Václav Kovář' WHERE id='I100'")
        model = build_book_model(con, root, scope="surname", target="kovar")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {
        str(i): 10 for i in range(markup.count("data-tree-measure="))})
    html = build_book_html(model, measure_register=True)
    head = html.split('class="ft-cell ft-household"')[1].split('</div>')[0]
    assert "Matěj Kovář" in head
    assert "Marie Dvořáková" not in head and "Anna Svobodová" not in head
    note = html.split('class="ft-cell ft-notice"')[1].split("</div>")[0]
    assert 'href="#p-I8"' in note and 'href="#p-I100"' in note


def test_sibling_continuation_names_a_shared_second_parent_once(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM branches")
        con.execute("UPDATE persons SET surname='Kovář' WHERE id='I9'")
        con.execute("INSERT INTO relationships VALUES ('son','parent_child','I8','I200','father',"
                    "'accepted',NULL,'','test')")
        con.execute("INSERT INTO relationships VALUES ('mother','parent_child','I9','I200','mother',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root, scope="surname", target="kovar")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {
        str(i): 10 for i in range(markup.count("data-tree-measure="))})
    html = build_book_html(model, measure_register=True)
    chart = html.split('class="ft-cell ft-household"')[1].split('</section>')[0]
    assert 'class="ft-path"' in chart and "Josef Kovář" in chart
    assert chart.count('href="#p-I9"') == 1
    assert "Božena Horáková" in chart.split('href="#p-I9"')[1].split("</a>")[0]


def test_descendant_continuations_use_space_above_the_first_page_limit():
    from engine.core.book_trees import Cell, _descendant_blocks

    def blocks(first):
        focus = Cell("focus", "", height=10, repeat=Cell("focus", "", height=10))
        sides = [(Cell("parent", "", height=height), []) for height in (120, 120, 120, 120)]
        return [b.height for b in _descendant_blocks("a", focus, sides, first=first)]

    assert blocks(False) == [240, 240]
    assert blocks(True) == [120, 240, 120]


def test_small_descendant_tree_only_measures_printed_people(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
    measured = []

    def measure(markup):
        measured.append(markup.count("data-tree-measure="))
        return {}

    monkeypatch.setattr("engine.core.book_register._measure", measure)
    build_book_html(model, measure_register=True)
    assert sum(measured) == sum(len(g.entries) for g in model.register_groups)


def test_descendant_page_split_repeats_context_without_duplicate_biographies(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="en")
    with sqlite3.connect(db) as con:
        for pid in ("I6", "I7", "I200", "I5", "I9"):
            con.execute("INSERT INTO relationships VALUES (?,'parent_child','I101',?,'mother',"
                        "'accepted',NULL,'','test')", ("child-" + pid, pid))
        model = build_book_model(con, root, scope="branch", target="kovar-dolni-lhota")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {str(i): 90 for i in range(50)})
    html = build_book_html(model, measure_register=True)
    pages = html.split('class="tree-sheet"')[1:]
    assert len(pages) == 3
    assert 'href="#p-I100"' in pages[1] and 'href="#p-I101"' in pages[1]
    for entry in model.register_groups[0].entries:
        assert html.count(f'id="{entry.anchor_id}"') == 1


def test_repeated_parent_keeps_generation_and_years(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="cs")
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO relationships VALUES ('sib','parent_child','I8','I6','father',"
                    "'accepted',NULL,'','test')")
        model = build_book_model(con, root)
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    register = build_book_html(model, measure_register=True).split('id="reg-ancestors"')[1].split('id="tree-sources"')[0]
    repeated = register.split('href="#p-I8">Václav Kovář</a>')[1].split('</div>')[0]
    assert "1900–1972" in repeated
    assert register.count('class="ft-gen">G4<') >= 3


def test_lineage_labels_anchor_children_and_parents(tmp_path, monkeypatch):
    root, db = _seed_book_workspace(tmp_path, locale="cs")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar")
    monkeypatch.setattr("engine.core.book_register._measure", lambda markup: {})
    html = build_book_html(model, measure_register=True)
    for pid, generation in (("I4", 0), ("I8", 1), ("I16", 2)):
        cell = html.split(f'id="p-{pid}"')[1].split('</div>')[0]
        assert f'class="ft-gen">G{generation}<' in cell
    assert "G0" in html.split('class="ft-guide">')[1].split("</div>")[0]

@pytest.mark.parametrize("locale", ["cs", "fr", "en"])
def test_family_sheet(tmp_path, locale):
    root, db = _seed_book_workspace(tmp_path, locale)
    with sqlite3.connect(db) as con:
        editorial = {"family_sheet": {"child": "I4", "paragraphs": {"I8": "At <mill>.", "I9": "Karel Kovář"},
                                      "note": "Family recollection", "record": "rec_1780_marr"}}
        model = build_book_model(con, root, editorial=editorial)
        page = build_book_html(model).split('id="sec-household">')[1].split('</section>')[0]
        for pid in ("I4", "I8", "I9", "I16"):
            assert f'href="#p-{pid}"' in page
        assert 'At &lt;mill&gt;.' in page and "Karel Kovář" not in page
        assert "Family recollection" in page and "rec_1780_marr.jpg" in page
        assert 'href="#src-' in page and "1935" in page and "1900" in page
        assert 'sec-household' not in build_book_html(model, profile="mobile")
        con.execute("INSERT INTO person_records VALUES ('I1','rec_1780_marr','event','child','doc')")
        page = build_book_html(build_book_model(con, root, editorial=editorial)).split('id="sec-household">')[1].split('</section>')[0]
        assert "rec_1780_marr.jpg" not in page
        con.execute("UPDATE person_computed SET is_living=1 WHERE person_id='I9'")
        assert "sec-household" not in build_book_html(build_book_model(con, root, editorial=editorial))


def test_print_closing(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        for i in range(8):
            con.execute("INSERT INTO research_items (id,public_flag,status,title,public_title,source_file) VALUES (?,1,'open','X',?,'r')",
                        (str(i), f"Follow GEDCOM lead {i}?"))
        model = build_book_model(con, root)
        full = build_book_model(con, root, editorial={"full_research": True})
        custom = build_book_model(con, root, editorial={"memory_questions": [
            {"person": pid, "text": "Remember the mill?"} for pid in ("I1", "I8", "I9", "I4", "I16")]})
    printed = build_book_html(model)
    assert printed.count('class="memory-question"') == 3
    assert "Follow GEDCOM" not in printed and 'class="addenda-page"' not in printed
    assert build_book_html(full).count('class="q-item"') == 9
    assert build_book_html(model, profile="mobile").count('class="q-item"') == 9
    assert build_book_html(custom).count("Remember the mill?") == 3
    assert 'href="#p-I1"' not in build_book_html(custom)

def test_print_design(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    (root / "crops" / "old.jpg").write_bytes(b"map")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE places SET lat=48,lon=14,maps_json=? WHERE id='PL1'",
                    (json.dumps([{"img": "old", "popis": "Survey of 1820"}]),))
        con.execute("UPDATE places SET lat=49,lon=15 WHERE id='PL2'")
        model = build_book_model(con, root)
        archive = build_book_model(con, root, editorial={"cover_style": "archive"})
    model.person_index = [("", n, "p-I4") for n in ("Ila", "Chalupa", "Havel", "Černý", "Cibule")]
    printed = build_book_html(model)
    assert 'class="cover-fan"' in printed and 'class="cover-fan"' not in build_book_html(archive)
    assert 'class="map-detail"' in printed and 'class="map-label"' in printed
    assert "arcgisonline" not in printed and "<text" not in printed
    assert re.findall(r'class="index-letter">([^<]+)', printed) == ["C", "Č", "H", "Ch", "I"]
    mobile = build_book_html(model, profile="mobile")
    assert 'class="map-detail"' not in mobile and 'class="cover-fan"' not in mobile


def test_print_collation_and_prose():
    from engine.core.book_reading import index_key, prose
    assert sorted(["Ch", "Dz", "Dž", "E", "I", "H"], key=lambda n: index_key(n, "sk")) == [
        "Dz", "Dž", "E", "H", "Ch", "I"]
    assert index_key("dit Éloi", "fr")[0] == index_key("Eloi", "fr")[0]
    assert prose("V roce 1900 a v létě", "cs") == "V\xa0roce 1900 a\xa0v\xa0létě"
    assert prose("« Où ? »", "fr") == "«\xa0Où\xa0?\xa0»"

def test_proof_checks(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE stories SET body='## Mill' || char(10) || char(10) || 'TODO check GEDCOM at house 41.'")
        result = export_book(con, root, str(tmp_path / "out.html"))
    checks = result["proof_checks"]
    assert checks["references"]["status"] == "not_rendered"
    assert checks["research_language"] > 0 and "GEDCOM" not in repr(checks)


def test_reference_mismatch_and_missing():
    from engine.core.book_proof import check_numbers
    markup = ('<ul class="toc-list"><li><a href="#intro">Intro</a></li></ul>'
              '<a class="idx-pg" href="#p-a"></a><a class="idx-pg" href="#p-b"></a>')
    found = [(0, "intro", 3, 3), (2, "p-a", 2, 4)]
    result = check_numbers(markup, found, {"intro": 3, "p-a": 4})
    assert result == {"status": "failed", "checked": 2, "missing": 1, "incorrect": 1}
    found[1] = (2, "p-a", 4, 4)
    found.append((3, "p-b", 4, 4))
    assert check_numbers(markup, found, {"intro": 3, "p-a": 4, "p-b": 4})["status"] == "passed"


def test_pdf_index_links_survive_layout(tmp_path):
    pytest.importorskip("pymupdf")
    weasyprint = pytest.importorskip("weasyprint")
    from engine.core.book_proof import proof_checks
    from engine.core.book_reading import INDEX_CSS, person_index
    rows = [("", "Hill, Ada", "p-a"), ("", "Hill, Tom", "p-b")]
    markup = (f'<style>{INDEX_CSS}.idx-pg::after{{content:target-counter(attr(href url), page)}}</style>'
              '<div id="p-a">Ada</div><div id="p-b">Tom</div>'
              f'<section id="sec-index-persons"><div class="idx-cols">{person_index(rows, "en")}</div></section>')
    path = tmp_path / "print.html"
    path.write_text(markup, encoding="utf-8")
    pdf = tmp_path / "print.pdf"
    weasyprint.HTML(filename=str(path)).write_pdf(str(pdf))
    assert proof_checks(path, pdf)["references"] == {
        "status": "passed", "checked": 2, "incorrect": 0, "missing": 0}

def test_family_account_is_labelled_and_raw_tasks_stay_out(tmp_path):
    root, db = _seed_book_workspace(tmp_path, "en")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE person_computed SET derived_status='fam' WHERE person_id='I4'")
        con.execute("UPDATE research_items SET public_title='Find date (no. 14)?'")
        html = build_book_html(build_book_model(con, root))
    assert "Family account" in html.split('id="sec-household">')[1].split('</section>')[0]
    assert "Find date" not in html.split('id="sec-questions">')[1].split('</section>')[0]

def test_portrait_prefers_subjects_to_mentions(tmp_path):
    root, db = _seed_book_workspace(tmp_path, "en")
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO person_records (person_id, record_id, via, role) "
                    "VALUES ('I8','rec_1750_bapt','event','mentioned')")
        model = build_book_model(con, root, editorial={
            "memory_questions": [{"person": "I8", "text": "Remember the wedding?"}]})
    assert model.reading.evidence[0].endswith("rec_1780_marr.jpg")
    assert not model.reading.memory_image


def test_print_with_no_eligible_prompt_keeps_research_opt_in(tmp_path):
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE person_computed SET derived_status='mh'")
        con.execute("UPDATE research_items SET public_title='TODO check GEDCOM'")
        model = build_book_model(con, root)
    html = build_book_html(model)
    assert "TODO check GEDCOM" not in html
    assert 'class="addenda-page"' in html
    assert 'class="q-item"' in build_book_html(model, profile="mobile")
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(re.findall(r' id="([^"]+)"', html))


def test_reading_options_and_partial_dates(tmp_path):
    root, db = _seed_book_workspace(tmp_path, "en")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE person_computed SET birth_date='1900-05' WHERE person_id='I8'")
        for config in ({"family_sheet": None}, {"family_sheet": {"paragraphs": []}},
                       {"memory_questions": ["unlinked", {"person": [], "text": "invalid"}]}):
            page = build_book_html(build_book_model(con, root, editorial=config))
            assert 'id="sec-household"' in page and 'class="memory-question"' in page
            assert "born in 1900-05" not in page


def test_only_count_expected_numbers_and_handle_unreadable_pdf(tmp_path, monkeypatch):
    from engine.core.book_proof import check_numbers, proof_checks
    from types import SimpleNamespace
    report = check_numbers("", [(1, "extra", 3, 5)], {})
    assert report["checked"] == 0 and report["status"] == "passed"

    def broken(path):
        raise KeyError("private")

    monkeypatch.setitem(sys.modules, "pymupdf", SimpleNamespace(open=broken))
    page = tmp_path / "out.html"
    page.write_text("<p>House 41</p>", encoding="utf-8")
    assert proof_checks(page, "bad.pdf") == {"research_language": 0, "references": {"status": "unavailable"}}


def test_group_unusual_names_once_and_space_story_leads(tmp_path):
    from engine.core.book_reading import person_index
    rows = [("", n, "p-a") for n in ("123", "Łukasz", "Adams")]
    assert person_index(rows, "en").count('class="index-letter">#') == 1
    root, db = _seed_book_workspace(tmp_path, "fr")
    with sqlite3.connect(db) as con:
        model = build_book_model(con, root)
    model.chapters[0].stories[0].lead = "Qui ?"
    html = build_book_html(model)
    assert 'Qui\xa0?' in html and '4ᵉ génération' in html.split('id="sec-household">')[1].split('</section>')[0]


def test_book_pdf_checks_contents_and_both_indexes(tmp_path):
    pytest.importorskip("pymupdf")
    pytest.importorskip("weasyprint")
    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(db) as con:
        result = export_book(con, root, str(tmp_path / "proof.pdf"), duplex=True, cover="omit")
    refs = result["proof_checks"]["references"]
    assert refs["status"] == "passed" and refs["checked"] > result["persons"]
