"""The "Family branches" page of a printed book. All people and places are invented."""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.core.book_library import build_guard, guard_problem  # noqa: E402
from engine.core.book_model import build_book_model  # noqa: E402
from engine.core.db import connect_db, sync_db  # noqa: E402
from engine.core.export_book import build_book_html, export_book  # noqa: E402
from engine.core.storage import CanonicalStore  # noqa: E402
from test_branch_chart import family  # noqa: E402,F401
from test_branch_tables import save_person  # noqa: E402
from test_couple_chart import _can_render_pdf  # noqa: E402
from test_export_book import _seed_book_workspace  # noqa: E402


def book(family, scope="lineage", target="vole", profile="print", **kw):  # noqa: F811
    root, _, con = family
    model = build_book_model(con, root, scope=scope, target=target, **kw)
    return model, build_book_html(model, profile=profile)


def section(markup):
    found = re.search(r'<section class="overview-sec" id="sec-branches">.*?</section>', markup, re.S)
    return found.group(0) if found else ""


def plain(markup):
    return " ".join(re.sub(r"<[^>]+>", " ", markup).split())


@pytest.mark.parametrize("scope, target", [("lineage", "vole"), ("surname", "Volek"), ("family", None)])
def test_the_page_takes_the_place_of_the_river(family, scope, target):  # noqa: F811
    model, markup = book(family, scope, target)
    page = section(markup)
    assert page and 'id="sec-river"' not in markup and 'href="#sec-river"' not in markup
    assert '<a href="#sec-branches">Family branches</a>' in markup
    assert "Aron z Lhoty" in page and "Families without a proven link" in page
    assert "<text" not in page
    for target_id in re.findall(r'href="#([^"]+)"', page):
        assert f'id="{target_id}"' in markup, target_id


def test_a_named_branch_points_to_its_chapter_and_others_to_the_register(family):  # noqa: F811
    model, markup = book(family, "surname", "Volek")
    chapter = next(c for c in model.chapters if c.branch_id == "aronovi")
    page = section(markup)
    assert f'href="#{chapter.chapter_id}"' in page
    assert 'href="#p-Berta"' in page and 'href="#p-Dora"' in page


@pytest.mark.parametrize("rendition", ["proof", "shared"])
@pytest.mark.parametrize("edition", ["general", "personal"])
def test_withheld_people_and_their_descendants_are_not_counted(family, edition, rendition):  # noqa: F811
    model, markup = book(family, edition=edition, rendition=rendition)
    page, branches = section(markup), model.branch_page
    # L1 and Berta's last child are living, Cyril's child is restricted and has a child.
    assert branches.tree.total == 4 + 24 + 13 + 1 + 18 + 2
    drawn = branches.line_people + sum(r.people for r in branches.rows) + sum(f.people for f in branches.families)
    assert drawn + branches.rest == branches.tree.total
    assert f"{branches.tree.total} people in all" in plain(page)
    assert not {"L1", "Bertax13", "Cyrilx1", "Cyrilx1x1"} & set(branches.tree.members)
    assert "Living and protected people and their descendants are not included." in page
    assert "Volkov" not in page and "Tajn" not in page


def test_an_older_set_hides_when_anyone_on_the_page_becomes_private(family):  # noqa: F811
    """The page draws people who have no entry in the book; the guard of a published set must know them too."""
    root, _, con = family
    model, markup = book(family)
    page, members = plain(section(markup)), set(model.branch_page.tree.members)
    named = {pid for pid, name in con.execute("SELECT id, full_name FROM persons") if name and name in page}
    entries = {e.anchor_id[2:] for g in model.register_groups for e in g.entries}
    assert named and named <= members and members - entries
    db = sqlite3.connect(":memory:")  # the shared workspace is read-only
    con.backup(db)
    guard = build_guard(db, root, [])
    assert members <= set(guard["people"]) and guard_problem(db, root, guard) is None
    for pid in sorted(members):
        for change in ("UPDATE persons SET privacy='private' WHERE id=?",
                       "UPDATE person_computed SET is_living=1 WHERE person_id=?", "DELETE FROM persons WHERE id=?"):
            db.execute(change, (pid,))
            assert "living or private" in guard_problem(db, root, guard), (pid, change)
            db.rollback()
    assert guard_problem(db, root, guard) is None


def test_a_probable_link_is_dashed_and_said(family):  # noqa: F811
    page = section(book(family)[1])
    assert "stroke-dasharray" in page and "24 people, probable link" in plain(page)


@pytest.mark.parametrize("scope, target", [("lineage", "vole"), ("family", None)])
def test_a_general_book_does_not_speak_of_a_direct_line(family, scope, target):  # noqa: F811
    assert "irect line" not in section(book(family, scope, target)[1])
    assert "irect line" in section(book(family, scope, target, edition="personal")[1])


def test_the_shared_book_counts_everyone_on_the_page_as_published(family):  # noqa: F811
    model, _ = book(family, "family", None, rendition="shared")
    assert {p.name for p in model.branch_page.people.values()} <= model.published_names
    assert "Dorax5 Volek" in model.published_names and "Hana Volková" not in model.published_names


def test_a_branch_book_has_no_such_page(family):  # noqa: F811
    model, markup = book(family, "branch", "aronovi")
    assert model.branch_page is None and "sec-branches" not in markup


def test_a_lineage_left_out_of_the_shared_book_has_no_such_page(family, tmp_path):  # noqa: F811
    root = str(tmp_path / "ws")
    shutil.copytree(family[0], root)
    store = CanonicalStore(root)
    store.save_project(dict(store.load_project(), book={"primary_lineage": "vole"}))
    save_person(root, "L2", year=1880, privacy="restricted")
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        assert book((root, db, con), "family", None)[0].branch_page
        model, markup = book((root, db, con), "family", None, rendition="shared")
    finally:
        con.close()
    assert model.branch_page is None and "sec-branches" not in markup


def test_a_restricted_baptism_hides_the_birth_year_on_the_page(family, tmp_path):  # noqa: F811
    root = str(tmp_path / "ws")
    shutil.copytree(family[0], root)
    save_person(root, "Aron", year=1735, restricted_events=["baptism"])
    db = os.path.join(root, "pracovni", "engine.sqlite")
    sync_db(root, db)
    con = connect_db(db, read_only=True)
    try:
        page = section(book((root, db, con), rendition="shared")[1])
    finally:
        con.close()
    assert "Aron" in page and "1735" not in page
    assert "1735" in section(book(family, rendition="shared")[1])


def test_a_small_lineage_keeps_the_river(tmp_path):
    import sqlite3

    root, db = _seed_book_workspace(tmp_path)
    with sqlite3.connect(str(db)) as con:
        model = build_book_model(con, root, scope="lineage", target="kovar")
        assert model.branch_page is None and model.river_branches
        assert "sec-branches" not in build_book_html(model)


def test_the_labels_stay_inside_the_drawing_and_apart(family):  # noqa: F811
    for profile, width in (("print", 174), ("mobile", 88)):
        page = section(book(family, profile=profile)[1])
        high = float(re.search(r'class="br-tree" style="width:[\d.]+mm;height:([\d.]+)mm', page).group(1))
        boxes = [tuple(map(float, b)) for b in re.findall(
            r'class="br-label" style="left:([\d.]+)mm;top:([\d.]+)mm;width:([\d.]+)mm;height:([\d.]+)mm', page)]
        assert boxes or profile == "mobile"
        for n, (x, y, w, h) in enumerate(boxes):
            assert x >= 0 and y >= 0 and x + w <= width + .1 and y + h <= high + .1
            for a, b, c, d in boxes[:n]:
                assert x >= a + c or a >= x + w or y >= b + d or b >= y + h


@pytest.mark.skipif(not _can_render_pdf(), reason="needs WeasyPrint")
def test_the_page_fits_one_sheet_and_its_references_resolve(family, tmp_path):  # noqa: F811
    fitz = pytest.importorskip("fitz")
    root, _, con = family
    export_book(con, root, str(tmp_path / "b.pdf"), scope="surname", target="Volek")
    doc = fitz.open(str(tmp_path / "b.pdf"))
    texts = [" ".join(p.get_text().split()) for p in doc]
    found = [n for n, text in enumerate(texts) if "Each dot is one person" in text]
    assert len(found) == 1
    assert "Living and protected people" in texts[found[0]]
    pages = [int(n) for n in re.findall(r"p\. (\d+)", texts[found[0]])]
    assert pages and all(found[0] < n <= len(doc) for n in pages)


def who(markup):
    found = re.search(r'<section class="overview-sec" id="sec-who">.*?</section>', markup, re.S)
    return found.group(0) if found else ""


def test_the_line_and_the_forks_are_named_on_the_tree(family):  # noqa: F811
    names = re.findall(r'class="br-name"[^>]*>([^<]+)<', section(book(family)[1]))
    for name in ("L5 1700", "L4 1760", "L3 1820", "L2 1880", "Aron 1735", "Berta 1790"):
        assert name in names, name


@pytest.mark.parametrize("rendition", ["proof", "shared"])
@pytest.mark.parametrize("scope, target", [("lineage", "vole"), ("surname", "Volek"), ("family", None)])
def test_who_is_who_lists_everyone_on_the_tree_and_links_to_their_entry(family, scope, target, rendition):  # noqa: F811
    model, markup = book(family, scope, target, rendition=rendition)
    listed = who(markup)
    for pid in model.branch_page.tree.members:
        assert re.search(rf"\b{pid}\b", plain(listed)), pid
    assert not re.search(r"\b(L1|Hana|Tajný|Cyrilx1|Cyrilx1x1|1955|1878)\b", plain(listed))
    links = re.findall(r'href="#([^"]+)"', listed)
    assert links or scope == "family"
    for target_id in links:
        assert f'id="{target_id}"' in markup, target_id


@pytest.mark.parametrize("profile", ["print", "mobile"])
def test_the_names_stay_inside_the_drawing(family, profile):  # noqa: F811
    page = section(book(family, profile=profile)[1])
    width, high = map(float, re.search(r'class="br-tree" style="width:([\d.]+)mm;height:([\d.]+)mm', page).groups())
    found = [tuple(map(float, b)) for b in re.findall(r'class="br-name" style="left:([\d.-]+)mm;top:([\d.-]+)mm', page)]
    assert found and all(0 <= x < width and 0 <= y < high for x, y in found)


def crowded_page():
    """Six side branches, younger siblings near the last dot and four unlinked families."""
    from engine.core import book_branches
    from engine.core.branches import Branch, LineageBranches, Member, Person

    line = ["Andrew", "Dominic", "Jonathan", "Theodore", "Cornelius", "Christopher"]
    tree = LineageBranches("brook", line, {}, [], {})
    people = {}

    def add(pid, parent, year, part, branch=""):
        people[pid] = Person(pid, pid + " Brook", "Brook", year=year)
        tree.members[pid] = Member(pid, parent, part, branch, year=year)
        if parent:
            tree.children.setdefault(parent, []).append(pid)

    for i, pid in enumerate(line):
        add(pid, line[i - 1] if i else None, 1700 + 30 * i, "line")
    for i in range(10):
        top = f"Family{i}"
        parent = line[i // 2] if i < 6 else None
        kind = "side" if parent else "unlinked"
        tree.branches.append(Branch(top, kind, top, parent, 16, name=top))
        add(top, parent, 1730 + 30 * (i // 2), kind, top)
        for j in range(15):
            add(f"{top}x{j}", top if j < 5 else f"{top}x{j // 3}", 1760 + 30 * (i // 2) + (30 if j >= 5 else 0) + j, kind, top)
    for i, ancestor in enumerate(line[:-1]):
        for j in range(4):
            parent = ancestor
            for generation in range(i, 5):
                child = f"Cousin{i}_{j}_{generation}"
                add(child, parent, 1720 + 30 * generation + 2 * j, "twig")
                parent = child
    add("Sylvia", "Family5x14", 1885, "side", "Family5")
    add("Ellen", "Sylvia", 1920, "side", "Family5")
    tree.branches[5].people += 2
    rows = [book_branches.BranchRow(g.key, g.color, g.key, g.people, "1730–1850") for g in book_branches.groups(tree)]
    families = [book_branches.BranchRow(b.root, color, b.name, b.people)
                for b, color in zip(tree.branches[6:], book_branches.FAMILY_COLORS)]
    return book_branches.BranchPage(tree, rows[0], rows[1:], families, 2, True, people)


def test_all_main_line_names_fit_on_a_crowded_tree():
    from engine.core.book_branches import render
    page = crowded_page()
    names = re.findall(r'class="br-name"[^>]*>([^<]+)<', section(render(page, {}, "en", False)))
    assert set(page.tree.line) <= {name.split()[0] for name in names}


def test_side_leaders_stay_clear_of_main_line_names(monkeypatch):
    from engine.core import book_branches, branch_names

    placed = []
    monkeypatch.setattr(book_branches, "_names", lambda names, *_: placed.extend(names) or "")
    book_branches.render(crowded_page(), {}, "en", False)
    side = [n for n in placed if n.ask.rank and n.leader]
    main = [n for n in placed if not n.ask.rank]
    assert side and main
    for name in side:
        start = (name.ask.x, name.ask.y)
        for trunk in main:
            b = trunk.box
            corners = [(b.x, b.y), (b.right, b.y), (b.right, b.bottom), (b.x, b.bottom)]
            edges = list(zip(corners, corners[1:] + corners[:1]))
            if trunk.leader:
                edges.append(((trunk.ask.x, trunk.ask.y), trunk.leader))
            assert not any(branch_names._cross(start, name.leader, p, q) for p, q in edges), (name.ask.id, trunk.ask.id)


def test_an_ordinary_page_keeps_its_tree_and_family_sizes(family):  # noqa: F811
    from engine.core import book_branches

    model, markup = book(family)
    page = model.branch_page
    assert len(page.families) == 1
    # One row of family miniatures at their original 150:92 aspect ratio.
    height = 54 * 92 / 150
    room = 255 - 44 - 6.4 * (1 + len(page.rows)) - 14 - (height + 13)
    drawing = book_branches._drawing(page, 174, min(142, room))
    expected = drawing.box[3] * 174 / drawing.box[2]
    assert f'width:174.00mm;height:{expected:.2f}mm' in section(markup)
    assert f'width:54.00mm;height:{height:.2f}mm' in section(markup)


@pytest.mark.parametrize("locale", ["en", "cs", "fr"])
def test_the_closing_note_fits_on_a_crowded_tree_page(family, locale):  # noqa: F811
    weasyprint = pytest.importorskip("weasyprint")
    model, _ = book(family)
    model.locale = locale
    model.branch_page = crowded_page()
    markup = build_book_html(model, profile="print")
    css = re.search(r"<style.*?</style>", markup, re.S).group()
    doc = weasyprint.HTML(string=css + section(markup)).render()
    assert len(doc.pages) == 1
