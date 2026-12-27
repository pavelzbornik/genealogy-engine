"""The printed tree of a lineage's branches (`export chart branch-tree`). All people and places are invented."""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
from unittest import mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.core import branch_chart  # noqa: E402
from engine.core.branch_chart import drawable_lineages  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.db import connect_db, sync_db  # noqa: E402
from engine.core.publication_privacy import SharedEditionBlocked  # noqa: E402
from engine.core.storage import CanonicalStore, write_json_atomic  # noqa: E402
from test_branch_tables import LINE, save_entries, save_parent, save_person  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes  # noqa: E402


def grow(root, top, n, year, conf="doc"):
    """`n` descendants under `top`, up to three children each, the first on a link of confidence `conf`."""
    ids = [top]
    for i in range(n):
        pid, parent = f"{top}x{i + 1}", ids[i // 3]
        save_person(root, pid, year=year + 28 * (len(parent.split("x")) - 1 + (i // 3 > 0)))
        save_parent(root, parent, pid, conf if i == 0 else "doc")
        ids.append(pid)
    return ids


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    """L5 to L1 (living), the branches Aron (24, probable), Berta (14) and Cyril (3), the unlinked Dora (18) and two
    single people. Berta's last child is living and Cyril's child is restricted, with a child of their own."""
    root = str(tmp_path_factory.mktemp("chart"))
    store = CanonicalStore(root)
    store.save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test", "root_person_id": "L1",
                        "adapters": ["cz"], "lineages": [dict(LINE, legacy_k=2)]})
    write_json_atomic(store.places_path(), {"pl_lhota": {"name": "Lhota", "country": "CZ"}})
    write_json_atomic(store.exceptions_path(), [])
    above = None
    for n, pid in enumerate(("L5", "L4", "L3", "L2", "L1")):
        save_person(root, pid, year=1700 + 60 * n, living_override=pid == "L1")
        if above:
            save_parent(root, above, pid)
        above = pid
    for top, parent, n, year, conf in (("Aron", "L5", 23, 1735, "prob"), ("Berta", "L4", 13, 1790, "doc"),
                                       ("Cyril", "L3", 1, 1850, "doc"), ("Dora", None, 17, 1720, "doc")):
        save_person(root, top, year=year)
        if parent:
            save_parent(root, parent, top, conf)
        grow(root, top, n, year + 28)
    save_person(root, "Bertax13", year=1955, living_override=True, full_name="Hana Volková", given_name="Hana")
    save_person(root, "Cyrilx1", year=1878, privacy="restricted", full_name="Tajný Volek", given_name="Tajný")
    save_person(root, "Cyrilx1x1", year=1901)
    save_parent(root, "Cyrilx1", "Cyrilx1x1")
    save_person(root, "Eda", year=1801)
    save_person(root, "Fanda")
    save_entries(root, aronovi={"founder_ids": ["Aron"], "name": "Aron z Lhoty"})
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    yield root, db, con
    con.close()


def draw(family, out, **kw):
    root, _, con = family
    kw.setdefault("person", "vole")
    report = render_chart(con, root, str(out), kind="branch-tree", **kw)
    markup = out.read_text(encoding="utf-8") if out.exists() else ""
    return report, markup, " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", markup, flags=re.S))).split())


TRIM = {"poster": (700, 500, 16, 10), "page": (297, 210, 10, 7), "a3": (420, 297, 12, 8), "a2": (594, 420, 14, 9),
        "a1": (841, 594, 20, 10), "a0": (1189, 841, 26, 11)}
CASES = [(layout, audience, locale) for layout in ("poster", "page") for audience in ("private", "shared")
         for locale in ("en", "cs", "fr")] + [(layout, "private", "en") for layout in ("a3", "a2", "a1", "a0")]


def lay(family, layout, **kw):
    from engine.core.branch_chart import layout_branch_tree
    from engine.core.branches import load_inputs

    return layout_branch_tree(load_inputs(family[2]), "vole", layout, **kw)


def words(page):
    return " ".join(t.text for t in page.texts)


@pytest.mark.parametrize("layout,audience,locale", CASES)
def test_every_text_is_legible_inside_the_safe_area_and_apart(family, layout, audience, locale):
    sheet = lay(family, layout, locale=locale, audience=audience)
    width, height, margin, floor = TRIM[layout]
    assert sheet.trim_mm == (width, height)
    assert sheet.min_pt == min(t.size_pt for page in sheet.pages for t in page.texts) >= floor
    for page in sheet.pages:
        for t in page.texts:
            assert margin - .01 <= t.x and t.x + t.w <= width - margin + .01, t
            assert margin - .01 <= t.y and t.y + t.h <= height - margin + .01, t
        for i, a in enumerate(page.texts):
            for b in page.texts[i + 1:]:
                assert (a.x + a.w <= b.x + .01 or b.x + b.w <= a.x + .01 or a.y + a.h <= b.y + .01
                        or b.y + b.h <= a.y + .01), (a, b)
            for x, y, r, _ in page.dots:
                assert not (a.x < x < a.x + a.w and a.y < y < a.y + a.h), (a, x, y)
        for x, y, r, _ in page.dots:
            assert margin <= x - r and x + r <= width - margin and margin <= y - r and y + r <= height - margin


@pytest.mark.parametrize("layout", ["page", "poster"])
def test_the_direct_line_and_the_forks_are_named_on_the_tree(family, layout):
    sheet = lay(family, layout)
    forks = {"L5", "L4", "L3", "L2", "Aron", "Aronx1", "Berta", "Bertax1", "Dora", "Dorax1"}
    assert forks <= set(sheet.named)
    assert not {"L1", "Bertax13", "Cyrilx1"} & set(sheet.named)


def test_the_list_has_every_parent_with_their_children_and_everyone_once(family):
    sheet = lay(family, "poster")
    listed = words(sheet.pages[1])
    assert "Who is who" in listed and "Smaller branches" in listed and "Smaller groups without a proven link" in listed
    for name in [f"Aronx{n}" for n in range(1, 24)] + [f"Dorax{n}" for n in range(1, 18)] + ["Eda", "Fanda", "Cyrilx1x1"]:
        assert re.search(rf"\b{name}\b", listed), name
    # Somebody without children stands in the list once, with their parent.
    assert len(re.findall(r"\bAronx23\b", listed)) == 1 and len(re.findall(r"\bEda\b", listed)) == 1


def test_larger_paper_says_more_about_people(family):
    small, large = lay(family, "page"), lay(family, "a0")
    assert len(large.named) >= len(small.named)
    assert "Aron 1735" in words(small.pages[0]) and "Lhota" not in words(small.pages[0]).replace("Berta Volek 1790, Lhota", "").replace(
        "Dora Volek 1720, Lhota", "").replace("Aron z Lhoty", "")
    assert "1735, Lhota" in words(large.pages[0])


def test_living_people_are_named_only_when_asked_and_protected_people_never(family, tmp_path):
    report, _, text = draw(family, tmp_path / "a.html", name_living=True)
    assert "L1 1940" in text and "Hana 1955" in text and "Living person" not in text
    assert "Tajný" not in text and "1878" not in text and "Protected person" in text
    assert "This sheet names living people. It is for the family only." in text
    assert report["living_named"] == 2 and any("2 living people" in w for w in report["warnings"])
    assert report["withheld"] == 1
    report, _, _ = draw(family, tmp_path / "b.html")
    assert report["living_named"] == 0 and report["warnings"] == []


def test_naming_living_people_is_refused_on_a_shared_sheet_and_on_other_charts(family, tmp_path):
    report, markup, _ = draw(family, tmp_path / "x.html", audience="shared", name_living=True)
    assert "--name-living" in report["unsupported"] and "--shared" in report["unsupported"] and not markup
    root, _, con = family
    other = render_chart(con, root, str(tmp_path / "y.html"), kind="descendants", person="L2", name_living=True)
    assert "--name-living" in other["unsupported"]
    other = render_chart(con, root, str(tmp_path / "y.html"), kind="fan", person="L2", layout="a0")
    assert "a0" in other["unsupported"]


def test_the_sheet_names_the_line_the_branches_the_families_and_the_rest(family, tmp_path):
    report, markup, text = draw(family, tmp_path / "a.html")
    assert "The Volek family tree" in text and "66 people, 1700 to 1901" in text
    for part in ("Direct line", "L5 1700", "L2 1880", "Aron z Lhoty", "24 people, probable link", "Berta Volek 1790, Lhota",
                 "14 people", "3 people in smaller branches", "Families without a proven link", "Dora Volek 1720, Lhota",
                 "18 people", "and 2 people in smaller groups"):
        assert part in text, part
    # 5 + 24 + 14 + 3 + 18 + 2
    assert report["total"] == 66 and report["kind"] == "branch-tree" and report["report_version"] == 1
    assert report["print"] == {"trim_mm": [700, 500], "bleed_mm": 3, "pages": 2, "pdf": None}
    assert report["generations"] == report["requested_generations"] == 6
    assert report["privacy"] == {"withheld": 3, "restricted": 1, "living": 2, "unnamed_parents_hidden": 0}


def test_living_and_protected_people_are_dots_without_a_name_or_year(family, tmp_path):
    report, _, text = draw(family, tmp_path / "a.html")
    assert "Living person" in text and "L1" not in text and "1940" not in text
    assert "Hana" not in text and "Tajný" not in text
    assert "1955" not in text and "1878" not in text
    assert "Living and protected people appear without names or dates." in text
    assert report["people_shown"] == 64 - 3


def test_a_probable_link_is_dashed_and_only_that_one(family, tmp_path):
    from engine.core.branch_chart import layout_branch_tree
    from engine.core.branches import load_inputs

    page = layout_branch_tree(load_inputs(family[2]), "vole", "poster").pages[0]
    assert sum(line.dash is not None for line in page.lines) == 1


def test_the_shared_sheet_has_no_trace_of_withheld_people_and_says_so(family, tmp_path):
    report, markup, text = draw(family, tmp_path / "s.html", audience="shared")
    for clue in ("L1", "1940", "Hana", "1955", "Tajný", "1878", "1901", "Living person", "Protected person"):
        assert clue not in text, clue
    # Without the living two, the restricted one and that person's child.
    assert "62 people, 1700 to 1880" in text and report["total"] == 62 and "13 people" in text
    assert "Living and protected people and their descendants are not included." in text
    assert "L5 1700" in text and "L2 1880" in text        # the line ends before the living focus person
    assert report["clearance"] == [] and report["people_shown"] == 60


def test_a_hand_written_name_with_a_withheld_person_stops_the_shared_sheet(family, tmp_path):
    root, db, con = family
    from engine.core.branches import load_inputs
    from engine.core.branch_chart import render_branch_tree

    inputs = load_inputs(con)
    inputs.entries[0]["name"] = "Větev, kterou zná Hana Volková"
    out = tmp_path / "blocked.html"
    with pytest.raises(SharedEditionBlocked):
        render_branch_tree(con, str(out), "vole", "page", "shared", None, None, {}, inputs=inputs)
    assert not out.exists()


@pytest.mark.parametrize("withheld, name", [
    (dict(name="Ivo Srnka", surname="Srnka", living=True), "Větev Iva: Ivo Srnka"),     # of another surname
    (dict(name="Volkovi z Lhoty", surname="", restricted=True), None),                    # named like the lineage
])
def test_everyone_withheld_is_looked_for_on_the_shared_sheet(family, tmp_path, withheld, name):
    from engine.core.branches import Person, load_inputs
    from engine.core.branch_chart import render_branch_tree

    inputs = load_inputs(family[2])
    inputs.people["Q"] = Person("Q", **withheld)
    if name:
        inputs.entries[0]["name"] = name
    else:
        inputs.lineages[0]["name"] = withheld["name"]
    out = tmp_path / "blocked.html"
    with pytest.raises(SharedEditionBlocked):
        render_branch_tree(family[2], str(out), "vole", "page", "shared", None, None, {}, inputs=inputs)
    assert not out.exists()


def test_the_shared_note_does_not_depend_on_whether_someone_is_withheld(family):
    from dataclasses import replace

    from engine.core.branches import load_inputs
    from engine.core.branch_chart import layout_branch_tree

    inputs = load_inputs(family[2])
    inputs.people = {pid: replace(p, living=False, restricted=False) for pid, p in inputs.people.items()}
    sheet = layout_branch_tree(inputs, "vole", "page", audience="shared")
    assert not sheet.left_out and "Living and protected people and their descendants are not included." in words(sheet.pages[0])


def _with_list(family, tmp_path, audience="private", locale="en", layout="poster"):
    from engine.core.branch_chart import render_branch_tree

    report = render_branch_tree(family[2], str(tmp_path / "tree.html"), "vole", layout, audience, None, locale,
                                {}, list_path=str(tmp_path / "list.html"))
    text = [html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", (tmp_path / name).read_text(
        encoding="utf-8"), flags=re.S))) for name in ("tree.html", "list.html")]
    return report, " ".join(text[0].split()), " ".join(text[1].split())


@pytest.mark.parametrize("locale,title", [("en", "Who is who"), ("cs", "Kdo je kdo"), ("fr", "Qui est qui")])
def test_the_list_can_be_a_separate_a4_file(family, tmp_path, locale, title):
    report, tree, listed = _with_list(family, tmp_path, locale=locale)
    assert report["print"] == {"trim_mm": [700, 500], "bleed_mm": 3, "pages": 1, "pdf": None}
    assert report["list"] == {"path": str(tmp_path / "list.html"), "trim_mm": [210, 297], "pages": 1}
    assert title in listed and title not in tree
    for name in [f"Aronx{n}" for n in range(1, 24)] + ["Eda", "Fanda", "Cyrilx1x1"]:
        assert re.search(rf"\b{name}\b", listed), name


@pytest.mark.parametrize("audience", ["private", "shared"])
def test_the_separate_list_is_legible_inside_its_margins(family, audience):
    sheet = lay(family, "a0", audience=audience, separate_list=True)
    assert len(sheet.pages) == 1 and sheet.list_pages
    for page in sheet.list_pages:
        for t in page.texts:
            assert t.size_pt >= 7 and 10 - .01 <= t.x and t.x + t.w <= 200.01
            assert 10 - .01 <= t.y and t.y + t.h <= 287.01


@pytest.mark.parametrize("layout", ["poster", "a3"])
def test_a_sheet_with_its_own_list_names_at_least_as_many(family, layout):
    plain, thorough = lay(family, layout), lay(family, layout, separate_list=True)
    assert len(plain.named) <= len(thorough.named)


def test_only_a_sheet_with_its_own_list_places_names_thoroughly(family, monkeypatch):
    from engine.core import branch_names

    asked, place = {}, branch_names.place

    def spied(*args, **how):
        found = place(*args, **how)
        if how.get("branches"):
            found = found[9:]                       # tidier lines that cost names
        asked[how.get("retry", False), bool(how.get("branches"))] = len(found)
        return found
    monkeypatch.setattr(branch_names, "place", spied)
    lay(family, "poster")
    assert set(asked) == {(False, False)}
    asked.clear()
    full = lay(family, "poster", separate_list=True)
    assert set(asked) == {(True, False), (True, True)}
    assert len(full.named) == asked[True, False] > asked[True, True]


def test_the_separate_list_takes_as_many_pages_as_it_needs(family, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(branch_chart, "_LIST_PLATE", replace(branch_chart._LIST_PLATE, height=100))
    sheet = lay(family, "poster", separate_list=True)
    assert len(sheet.list_pages) > 1 and "2 of" in words(sheet.list_pages[1])


def test_a_private_tree_with_nobody_to_list_still_has_its_file(tmp_path):
    root = str(tmp_path / "ws")
    CanonicalStore(root).save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test",
                                       "root_person_id": "Z", "adapters": ["cz"], "lineages": [dict(LINE, legacy_k=1)]})
    save_person(root, "Z", year=1990, living_override=True)
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        report, _, listed = _with_list((root, db, con), tmp_path)
    finally:
        con.close()
    assert report["list"]["pages"] == 1 and "Who is who" in listed


def test_a_withheld_person_in_the_list_stops_both_files(family, tmp_path, monkeypatch):
    from engine.core import branch_names

    who = branch_names.full_line
    # Only the list says where a parent was from.
    monkeypatch.setattr(branch_names, "full_line", lambda p, hidden: who(p, hidden) + " Hana Volková")
    with pytest.raises(SharedEditionBlocked):
        _with_list(family, tmp_path, audience="shared")
    assert not list(tmp_path.iterdir())


def test_an_unknown_lineage_and_unused_options_are_refused(family, tmp_path):
    report, _, _ = draw(family, tmp_path / "x.html", person="srnky")
    assert "srnky" in report["unsupported"] and "vole" in report["unsupported"] and report["path"] is None
    assert report["reason"] == "unknown_lineage"
    for option, flag in (({"partner": "L2"}, "--with"), ({"descendants": 2}, "--descendants"),
                         ({"variant": "rect"}, "--variant"), ({"continue_sheets": True}, "--continue"),
                         ({"scope": "ancestors"}, "--scope"), ({"generations": 3}, "--generations"),
                         ({"layout": "spread"}, "spread")):
        report, markup, _ = draw(family, tmp_path / "x.html", **option)
        assert flag in report["unsupported"] and not markup
    assert CHART_KINDS["branch-tree"]["layouts"] == ("poster", "page", "a3", "a2", "a1", "a0")


def test_a_lineage_nobody_descends_from_is_drawn_beside_the_line_or_refused(tmp_path):
    root = str(tmp_path)
    store = CanonicalStore(root)
    store.save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test", "root_person_id": "Z",
                        "adapters": ["cz"], "lineages": [LINE, dict(LINE, slug="srnky", name="Srnka", forms=["Srnka"])]})
    write_json_atomic(store.places_path(), {"pl_lhota": {"name": "Lhota", "country": "CZ"}})
    write_json_atomic(store.exceptions_path(), [])
    save_person(root, "Z", surname="Zajíc", year=1900)
    save_person(root, "Dora", year=1700)
    grow(root, "Dora", 17, 1728)
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        report, _, text = draw((root, db, con), tmp_path / "f.html", layout="page")
        assert report["unsupported"] is None and "18 people" in text and "Direct line" not in text
        report, _, _ = draw((root, db, con), tmp_path / "g.html", person="srnky")
        assert "srnky" in report["unsupported"] and report["reason"] == "nothing_to_draw"
    finally:
        con.close()


def test_a_lineage_that_does_not_fit_is_reported_not_raised(family, tmp_path, monkeypatch):
    monkeypatch.setattr(branch_chart, "_Sheet", mock.Mock(side_effect=branch_chart.Fit))
    report, _, _ = draw(family, tmp_path / "x.html")
    assert report["reason"] == "does_not_fit" and "Volek" in report["unsupported"] and report["path"] is None
    # `lineages` is what a caller offers to its reader, so it must say the same as the chart itself.
    root, _, con = family
    assert [x["reason"] for x in drawable_lineages(con, layout="poster")] == ["does_not_fit"]


@pytest.mark.parametrize("audience", ["private", "shared"])
def test_the_list_of_lineages_counts_as_the_chart_does(family, tmp_path, audience):
    root, _, con = family
    found = drawable_lineages(con, audience=audience, layout="poster")
    report, _, text = draw(family, tmp_path / "x.html", audience=audience)
    assert found == [{"slug": "vole", "name": "Volek", "people": report["total"], "side_branches": 3 if audience == "private" else 2,
                      "unlinked_families": 1, "reason": None}]
    assert f"{report['total']} people" in text


def test_the_list_of_lineages_names_the_ones_that_cannot_be_drawn(tmp_path):
    root = str(tmp_path)
    CanonicalStore(root).save_project({"schema_version": 1, "id": "t", "locale": "en", "name": "Test",
                                       "root_person_id": "Z", "adapters": ["cz"], "lineages": [LINE]})
    save_person(root, "Z", surname="Jiný", full_name="Jan Jiný", living_override=True)
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        assert drawable_lineages(con) == [{"slug": "vole", "name": "Volek", "people": 0, "side_branches": 0,
                                           "unlinked_families": 0, "reason": "nothing_to_draw"}]
        with pytest.raises(ValueError):
            drawable_lineages(con, audience="public")
    finally:
        con.close()


def test_the_command_takes_a_lineage_slug(family, tmp_path):
    root, db, _ = family
    run = lambda slug: subprocess.run(  # noqa: E731
        [sys.executable, "-m", "engine", "--root", root, "export", "chart", "branch-tree", slug, "--layout", "page",
         "--no-sync", "-o", str(tmp_path / "c.html")], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    done = run("vole")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["min_pt"] >= 7
    assert run("srnky").returncode == 2


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("layout", ["poster", "page"])
def test_every_pdf_page_has_the_trim_inside_the_bleed(family, tmp_path, layout):
    root, _, con = family
    out = tmp_path / f"{layout}.pdf"
    report = render_chart(con, root, str(out), kind="branch-tree", person="vole", layout=layout)
    assert report["print"]["pdf"] == str(out)
    boxes = _pdf_boxes(out)
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == report["print"]["pages"] == 2
    for (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) in zip(boxes["TrimBox"], boxes["MediaBox"]):
        assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == TRIM[layout][:2]
        assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4


def test_the_drawn_dots_are_the_people_reported(family):
    from engine.core.branch_chart import layout_branch_tree
    from engine.core.branches import load_inputs

    sheet = layout_branch_tree(load_inputs(family[2]), "vole", "page")
    assert sum(color != "paper" for *_, color in sheet.pages[0].dots) == len(sheet.drawn) == len(set(sheet.drawn)) == 64


@pytest.mark.parametrize("locale, note", [
    ("cs", "Na listu chybí roky, počet lidí: 1"),
    ("fr", "Années absentes de la feuille, personnes : 1"),
    ("en", "Years missing on this sheet, people: 1"),
])
def test_missing_years_count_each_named_person_once_and_only_on_the_tree(family, locale, note):
    from dataclasses import replace
    from engine.core.branches import load_inputs

    inputs = load_inputs(family[2])
    inputs.people["L2"] = replace(inputs.people["L2"], death=1933)
    inputs.people["L3"] = replace(inputs.people["L3"], death=1901, hidden_events=frozenset({"death"}))
    inputs.people["Cyrilx1"] = replace(inputs.people["Cyrilx1"], death=1910)
    small = branch_chart.layout_branch_tree(inputs, "vole", "page", locale=locale)
    assert note in words(small.pages[0]) and small.years_left_out == 1
    assert all(note not in words(p) for p in small.pages[1:])
    large = branch_chart.layout_branch_tree(inputs, "vole", "a0", locale=locale)
    assert "1933" in words(large.pages[0]) and large.years_left_out == 0
    assert note not in words(large.pages[0])


@pytest.mark.parametrize("second", ["too_small", "zero", "another_line"])
def test_missing_years_footer_uses_the_final_layout(family, monkeypatch, second):
    from engine.core.year_text import left_out_note

    finish = branch_chart._Sheet.finish
    passes = []

    def finish_with_years(sheet, *args, **kwargs):
        finish(sheet, *args, **kwargs)
        passes.append(sheet)
        if len(passes) == 1:
            sheet.missing_years = {"L2"}
        elif second == "too_small":
            raise branch_chart.Fit()
        else:
            sheet.missing_years = set() if second == "zero" else {"L2", "L3"}

    footer = branch_chart.Plate.footer

    def reordered(plate, *args):
        bottom = footer(plate, *args)
        if second == "another_line":
            plate.texts.reverse()
        return bottom

    monkeypatch.setattr(branch_chart._Sheet, "finish", finish_with_years)
    monkeypatch.setattr(branch_chart.Plate, "footer", reordered)
    sheet = lay(family, "page")
    assert len(passes) == 2
    lines = [text.text for text in sheet.pages[0].texts]
    if second == "too_small":
        assert sheet.years_left_out == 1
        assert "The footer has no room to explain the signs and missing years." in sheet.warnings
    elif second == "zero":
        assert sheet.years_left_out == 0 and "" not in lines and left_out_note(1, "en") not in lines
    else:
        assert sheet.years_left_out == 2 and left_out_note(2, "en") in lines
