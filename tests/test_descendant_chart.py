"""Chart catalogue slice 1: the registry, descendant selection by union, the extended couple and the descendant
tree with continuation sheets. All people and places are invented."""
from __future__ import annotations

import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402
from engine.core.charts import CHART_KINDS, render_chart  # noqa: E402
from engine.core.couple_chart import ChartDoesNotFit, render_couple_chart  # noqa: E402
from engine.core.descendants import DCard, build_descendants  # noqa: E402
from engine.core.descendant_layout import layout_descendants, layout_extended_couple  # noqa: E402
from test_couple_chart import _can_render_pdf, _pdf_boxes, _sid, small  # noqa: E402,F401


@pytest.fixture(scope="module")
def fr(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("fr"), "fr", extended=True)
    yield root, con
    con.close()


@pytest.fixture(scope="module")
def cs(tmp_path_factory):
    root, con = fx.build_workspace(tmp_path_factory.mktemp("cs"), "cs", extended=True)
    yield root, con
    con.close()


def fid(con, key):
    return fx.person_id(con, "fr", key)


def unions(node):
    """[(partner name or None, [child names])] for a drawn person."""
    return [(u.partner.name if u.partner else None, [c.card.name for c in u.children]) for u in node.unions]


def child(node, name):
    found = [c for u in node.unions for c in u.children if c.card.name == name]
    assert len(found) == 1, (name, unions(node))
    return found[0]


def names(chart):
    return {c.name for c in chart.cards()}


# Selection by union -----------------------------------------------------------------------------------------


def test_small_proof_adam_and_bea_draw_exactly_their_union(small):
    chart = build_descendants(small, _sid(small, "Adam"), _sid(small, "Bea"))
    assert unions(chart.root) == [("Bea Test", ["Cara Test", "Dan Test"])]
    cara = child(chart.root, "Cara Test")
    assert unions(cara) == [("Pete Test", ["Quinn Test"])]
    below = names(chart) - {"Adam Test", "Bea Test"}
    assert below == {"Cara Test", "Dan Test", "Pete Test", "Quinn Test"}


def test_small_proof_adam_and_lena_draw_only_max(small):
    chart = build_descendants(small, _sid(small, "Adam"), _sid(small, "Lena"))
    assert unions(chart.root) == [("Lena Test", ["Max Test"])]
    assert names(chart) - {"Adam Test", "Lena Test"} == {"Max Test"}


def test_children_group_by_exact_union_ordered_by_visible_birth_then_name(fr):
    _, con = fr
    chart = build_descendants(con, fid(con, "A"), generations=3)
    assert chart.root.card.name == "Jean-Baptiste Lavergne"
    assert [c.card.name for c in chart.root.unions[0].children] == [
        "René Lavergne", "Hélène Lavergne", "Personne protégée", "Personne vivante"]
    rene = child(chart.root, "René Lavergne")
    # The 1947 marriage comes first. Monique's birth is restricted, so she sorts after the dated child, by name,
    # next to the protected child. The second union's partner is living, so its date is hidden and it comes last.
    # Pascal is restricted and living; like the couple chart, the label says living.
    assert unions(rene) == [("Colette Arnaud", ["Bernard Lavergne", "Monique Lavergne", "Personne vivante"]),
                            ("Personne vivante", ["Personne vivante"])]
    helene = child(chart.root, "Hélène Lavergne")
    assert unions(helene) == [("Marcel Vidal", ["Jacqueline Vidal", "Yves Vidal"]),
                              ("Lucien Garnier", ["Danielle Garnier"])]


def test_daboville_numbers_count_from_the_root_couple(fr):
    _, con = fr
    chart = build_descendants(con, fid(con, "A"), generations=3)
    rene = child(chart.root, "René Lavergne")
    helene = child(chart.root, "Hélène Lavergne")
    assert chart.root.card.number == "1"
    assert (rene.card.number, helene.card.number) == ("1.1", "1.2")
    bernard = child(rene, "Bernard Lavergne")
    assert bernard.card.number == "1.1.1"
    # Numbers run across a person's unions in drawing order.
    assert child(helene, "Danielle Garnier").card.number == "1.2.3"
    assert [c.card.number for c in bernard.unions[0].children] == ["1.1.1.1", "1.1.1.2", "1.1.1.3"]


def test_two_records_of_the_same_pair_are_one_union_and_reported(fr):
    _, con = fr
    chart = build_descendants(con, fid(con, "A"), generations=3)
    bernard = child(child(chart.root, "René Lavergne"), "Bernard Lavergne")
    assert unions(bernard) == [("Annick Le Gall", ["Olivier Lavergne", "Nathalie Lavergne", "Hugues Lavergne"])]
    assert sorted(chart.merged_unions[0]) == sorted([fid(con, "D11"), fid(con, "D11W")])


def test_one_person_across_all_unions(fr):
    _, con = fr
    chart = build_descendants(con, fid(con, "C2"), all_unions=True, generations=1)
    assert chart.root.card.name == "Hélène Lavergne"
    assert unions(chart.root) == [("Marcel Vidal", ["Jacqueline Vidal", "Yves Vidal"]),
                                  ("Lucien Garnier", ["Danielle Garnier"])]
    assert [c.card.number for u in chart.root.unions for c in u.children] == ["1.1", "1.2", "1.3"]


def test_child_with_one_recorded_parent_sits_under_an_unrecorded_partner(small):
    con = small
    quinn, pete = _sid(con, "Quinn"), _sid(con, "Pete")
    rel = con.execute("SELECT id FROM relationships WHERE from_person_id = ? AND to_person_id = ?",
                      (pete, quinn)).fetchone()[0]
    con.execute("UPDATE relationships SET status = 'rejected' WHERE id = ?", (rel,))
    try:
        chart = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"))
        cara = child(chart.root, "Cara Test")
        # Pete stays as Cara's partner without children; Quinn hangs under an unrecorded partner.
        assert unions(cara) == [("Pete Test", []), ("other parent unrecorded", ["Quinn Test"])]
        shared = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"), audience="shared")
        assert unions(child(shared.root, "Cara Test")) == [("Pete Test", []), (None, ["Quinn Test"])]
    finally:
        con.execute("UPDATE relationships SET status = 'accepted' WHERE id = ?", (rel,))


def test_cycle_is_reported_drawn_as_a_repeat_and_terminates(tmp_path):
    root, con = fx.build_workspace(tmp_path, "fr", extended=True, cycle=True)
    chart = build_descendants(con, fx.person_id(con, "fr", "A"), generations=10)
    bernard, hugues = fx.person_id(con, "fr", "D11"), fx.person_id(con, "fr", "E113")
    assert chart.cycles == [[bernard, hugues, bernard]]
    hugues_node = child(child(child(chart.root, "René Lavergne"), "Bernard Lavergne"), "Hugues Lavergne")
    repeat = [c for u in hugues_node.unions for c in u.children]
    assert [(c.card.kind, c.card.repeat_of) for c in repeat] == [("repeat", "1.1.1")]
    assert repeat[0].unions == []
    report = render_chart(con, root, str(tmp_path / "c.html"), kind="descendants", person=fx.person_id(con, "fr", "A"))
    assert report["cycles"] == [[bernard, hugues, bernard]]
    con.close()


def test_person_reached_twice_is_drawn_once_and_referenced(small):
    """Quinn marries her uncle Dan in this test: Dan is drawn as a descendant and referenced as her partner."""
    con = small
    dan, quinn = _sid(con, "Dan"), _sid(con, "Quinn")
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES ('rel_test_dq', 'couple', ?, ?, 'marriage', 'accepted', 'test')", (dan, quinn))
    try:
        chart = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"))
        quinn_node = child(child(chart.root, "Cara Test"), "Quinn Test")
        partner = quinn_node.unions[0].partner
        assert (partner.kind, partner.name, partner.repeat_of) == ("repeat", "Dan Test", "1.2")
        dan_node = child(chart.root, "Dan Test")
        assert dan_node.card.show_number and dan_node.card.kind == "descendant"
        back = dan_node.unions[0].partner
        assert (back.kind, back.repeat_of) == ("repeat", "1.1.1")
    finally:
        con.execute("DELETE FROM relationships WHERE id = 'rel_test_dq'")


# Privacy ----------------------------------------------------------------------------------------------------


def test_private_draft_keeps_withheld_positions_and_stops_below_them(fr):
    _, con = fr
    bernard = fid(con, "D11")
    con.execute("UPDATE persons SET privacy = 'restricted' WHERE id = ?", (bernard,))
    try:
        chart = build_descendants(con, fid(con, "A"), generations=4)
        rene = child(chart.root, "René Lavergne")
        hidden = [c for c in rene.unions[0].children if c.card.name == "Personne protégée"]
        assert [(c.card.kind, c.card.years, c.card.person_id, c.unions) for c in hidden] == [
            ("withheld", "", None, [])]
        assert "Olivier Lavergne" not in names(chart)
    finally:
        con.execute("UPDATE persons SET privacy = 'default' WHERE id = ?", (bernard,))


def test_shared_rendition_leaves_no_trace_of_withheld_people(fr):
    _, con = fr
    chart = build_descendants(con, fid(con, "A"), generations=4, audience="shared")
    drawn = names(chart)
    for hidden in ("Odette Lavergne", "Gérard Lavergne", "Pascal Lavergne", "Thierry Lavergne", "Sylvie Rochas",
                   "Margaux Moreau", "Personne protégée", "Personne vivante"):
        assert hidden not in drawn, hidden
    assert [c.card.name for c in chart.root.unions[0].children] == ["René Lavergne", "Hélène Lavergne"]
    rene = child(chart.root, "René Lavergne")
    # The union with a living partner and its living child are gone; numbering leaves no gap.
    assert unions(rene) == [("Colette Arnaud", ["Bernard Lavergne", "Monique Lavergne"])]
    assert [c.card.number for c in rene.unions[0].children] == ["1.1.1", "1.1.2"]
    jacqueline = child(child(chart.root, "Hélène Lavergne"), "Jacqueline Vidal")
    assert unions(jacqueline) == [("Alain Moreau", ["Cécile Moreau"])]


def test_restricted_birth_reads_unknown_in_both_audiences(fr):
    _, con = fr
    for audience in ("private", "shared"):
        chart = build_descendants(con, fid(con, "A"), generations=2, audience=audience)
        monique = child(child(chart.root, "René Lavergne"), "Monique Lavergne")
        # No birth year, no estimate and no birth place; the death stays.
        assert monique.card.years == "+\u00a02019"
        assert monique.card.sort_year is None


def test_shared_refuses_a_withheld_root(fr):
    _, con = fr
    with pytest.raises(ValueError, match="withheld"):
        build_descendants(con, fid(con, "C4"), all_unions=True, audience="shared")


def test_shared_output_does_not_change_when_a_restricted_birth_year_moves(fr, tmp_path):
    root, con = fr
    monique = fid(con, "D12")
    outputs = []
    for year in (1950, 1961):
        con.execute("UPDATE person_computed SET birth_year = ? WHERE person_id = ?", (year, monique))
        run = []
        for kind, extra in (("descendants", {}), ("couple", {"descendants": 2})):
            for layout in ("poster", "page"):
                out = tmp_path / f"{kind}-{layout}-{year}.html"
                render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout=layout,
                             audience="shared", **extra)
                run.append(out.read_text(encoding="utf-8"))
        outputs.append(run)
    con.execute("UPDATE person_computed SET birth_year = NULL WHERE person_id = ?", (monique,))
    assert outputs[0] == outputs[1]


def test_shared_html_passes_clearance(fr, tmp_path):
    root, con = fr
    out = tmp_path / "shared.html"
    report = render_chart(con, root, str(out), kind="descendants", person=fid(con, "A"), layout="page",
                          audience="shared")
    assert report["clearance"] == []
    html = out.read_text(encoding="utf-8")
    for clue in ("Odette", "Gérard", "Pascal", "Thierry", "Sylvie", "Margaux", "Personne", "non relevé", "omises"):
        assert clue not in html, clue


# Layout -----------------------------------------------------------------------------------------------------


def _assert_clean(sheet, min_pt):
    texts = [t for page in sheet.pages for t in page.texts]
    assert texts
    assert min(t.size_pt for t in texts) >= min_pt
    for page in sheet.pages:
        for t in page.texts:
            assert page.safe.contains(t.box), (t.text, t.box, page.safe)
        boxes = [t.box for t in page.texts]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                assert not a.overlaps(b), (a, b)
        for card in page.cards:
            for other in page.cards:
                if card is not other:
                    assert not card.box.overlaps(other.box), (card.box, other.box)
            inside = [t for t in page.texts if card.box.contains(t.box)]
            for t in page.texts:
                if card.box.overlaps(t.box):
                    assert t in inside, (t.text, card.box)


@pytest.mark.parametrize("layout,min_pt,trim", [("poster", 10, (700, 500)), ("page", 7, (297, 210))])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_descendant_tree_fits_with_legible_type(fr, layout, min_pt, trim, audience):
    _, con = fr
    chart = build_descendants(con, fid(con, "A"), audience=audience)
    sheet = layout_descendants(chart, layout)
    assert sheet.trim_mm == trim and sheet.bleed_mm == 3
    _assert_clean(sheet, min_pt)
    texts = [t.text for p in sheet.pages for t in p.texts]
    assert "BRANCHE DE RENÉ" in texts and "Famille Lavergne" in texts
    assert "LAVERGNE / MOREL" in texts


def joined(sheet):
    """Every text on the sheet in drawing order, so a name wrapped onto two lines still reads as one."""
    return " ".join(t.text for p in sheet.pages for t in p.texts)


@pytest.mark.parametrize("layout,min_pt", [("poster", 10), ("page", 7)])
@pytest.mark.parametrize("audience", ["private", "shared"])
def test_extended_couple_fits_with_legible_type(fr, layout, min_pt, audience):
    _, con = fr
    sheet = layout_extended_couple(con, fid(con, "A"), None, layout, descendants=2, audience=audience)
    _assert_clean(sheet, min_pt)
    texts = joined(sheet)
    for name in ("François Lavergne", "Joséphine Faure", "Aimé Morel", "Mélanie Bérard", "René Lavergne",
                 "Bernard Lavergne"):
        assert name in texts, name
    assert "Olivier" not in texts   # a third descendant generation is not asked for


def test_extended_couple_small_proof_draws_exactly_the_union(small, tmp_path):
    for partner, expected in (("Bea", {"Cara Test", "Dan Test", "Pete Test", "Quinn Test"}),
                              ("Lena", {"Max Test"})):
        sheet = layout_extended_couple(small, _sid(small, "Adam"), _sid(small, partner), "page", descendants=2)
        assert below(sheet) == expected
        tree = layout_descendants(build_descendants(small, _sid(small, "Adam"), _sid(small, partner)), "page")
        assert below(tree) == expected


def below(sheet):
    """Names on the cards below the couple: descendant cards and their partners."""
    return {s.card.name for p in sheet.pages for s in p.cards if isinstance(s.card, DCard) and s.card.gen >= 1}


def test_extended_couple_keeps_fewer_generations_when_they_do_not_fit(tmp_path):
    _, con = _wide(tmp_path, width=4, depth=3)
    sheet = layout_extended_couple(con, "W1", "W2", "page", descendants=3)
    assert sheet.descendant_generations < 3
    assert any("descendants" in w for w in sheet.warnings)
    texts = " ".join(t.text for p in sheet.pages for t in p.texts)
    assert "descendant chart" in texts


def _wide(tmp_path, width, depth):
    """An invented couple with `width` children per union for `depth` generations, every child married."""
    from engine.core.db import connect_db, default_db_path
    from engine.core.import_gedcom import import_gedcom_to_workspace
    from engine.core.scaffold import init_workspace

    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8"]
    people, fams = [], []
    counter = [0]

    def person(sex, born, famc=None):
        counter[0] += 1
        pid = f"@W{counter[0]}@"
        people.append((pid, sex, born, famc))
        return pid

    def family(h, w, gen, born):
        fam = f"@G{len(fams) + 1}@"
        kids = []
        fams.append((fam, h, w, kids))
        if gen >= depth:
            return
        for i in range(width):
            kid = person("M" if i % 2 == 0 else "F", born + 25 + i, fam)
            kids.append(kid)
            spouse = person("F" if i % 2 == 0 else "M", born + 25 + i)
            family(kid if i % 2 == 0 else spouse, spouse if i % 2 == 0 else kid, gen + 1, born + 25 + i)

    a, b = person("M", 1800), person("F", 1802)
    family(a, b, 0, 1800)
    given = ["Ada", "Ben", "Cyd", "Dot", "Eve", "Fox", "Gus", "Hal"]
    for n, (pid, sex, born, famc) in enumerate(people):
        lines += [f"0 {pid} INDI", f"1 NAME {given[n % 8]} /Wide{n}/", f"1 SEX {sex}", "1 BIRT",
                  f"2 DATE {born}", "1 DEAT", f"2 DATE {min(born + 60, 2010)}"]
        lines += [f"1 FAMS {f}" for f, h, w, _ in fams if pid in (h, w)]
        if famc:
            lines.append(f"1 FAMC {famc}")
    for fam, h, w, kids in fams:
        lines += [f"0 {fam} FAM", f"1 HUSB {h}", f"1 WIFE {w}"] + [f"1 CHIL {k}" for k in kids]
    lines.append("0 TRLR")
    root = tmp_path / "wide"
    init_workspace(str(root), project_id="wide", name="Wide", locale="en")
    (tmp_path / "w.ged").write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_gedcom_to_workspace(str(tmp_path / "w.ged"), str(root), root_person=None)
    return root, connect_db(default_db_path(str(root)))   # the import keeps the GEDCOM ids: W1, W2 ...


def test_descendant_tree_without_continue_shows_what_fits_and_lists_cut_points(tmp_path):
    root, con = _wide(tmp_path, width=4, depth=3)
    report = render_chart(con, root, str(tmp_path / "w.html"), kind="descendants", person="W1", partner="W2",
                          layout="page")
    assert report["unsupported"] is None
    assert report["print"]["pages"] == 1
    assert report["generations"] < 3
    assert report["continued"] and all(c["more"] > 0 and c["number"].startswith("1.") for c in report["continued"])
    assert report["min_pt"] >= 7


def test_descendant_tree_with_continue_cuts_at_a_generation_and_keeps_numbers(tmp_path):
    root, con = _wide(tmp_path, width=4, depth=3)
    report = render_chart(con, root, str(tmp_path / "w.html"), kind="descendants", person="W1", partner="W2",
                          layout="page", continue_sheets=True)
    assert report["print"]["pages"] > 1
    assert report["generations"] == 3
    assert report["continued"] == []
    html = (tmp_path / "w.html").read_text(encoding="utf-8")
    assert html.count('class="sheet-page') == report["print"]["pages"]
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())   # a mark may wrap onto two lines
    assert "continued on sheet 2" in text and "continued from sheet 1" in text
    assert report["min_pt"] >= 7
    sheets = report["sheets"]
    first_cut = sheets[1]["roots"][0]
    assert first_cut.startswith("1.") and first_cut.count(".") >= 1


def test_explicit_descendant_depth_that_does_not_fit_is_refused(tmp_path):
    root, con = _wide(tmp_path, width=4, depth=3)
    with pytest.raises(ChartDoesNotFit, match="--continue"):
        render_chart(con, root, str(tmp_path / "w.html"), kind="descendants", person="W1", partner="W2",
                     layout="page", generations=3)


# Registry, report and CLI -----------------------------------------------------------------------------------


def test_registry_lists_the_slice_one_kinds():
    assert {"couple", "descendants"} <= set(CHART_KINDS)
    assert CHART_KINDS["couple"]["layouts"] == ("poster", "spread", "page", "a3", "a2", "a1", "a0")
    assert CHART_KINDS["descendants"]["layouts"] == ("poster", "page")


def test_couple_kind_without_descendants_is_the_couple_chart(fr, tmp_path):
    root, con = fr
    a = tmp_path / "a.html"
    b = tmp_path / "b.html"
    old = render_couple_chart(con, root, str(a), partner_a=fid(con, "A"), layout="spread", generations=2)
    new = render_chart(con, root, str(b), kind="couple", person=fid(con, "A"), layout="spread", generations=2)
    assert a.read_text(encoding="utf-8") == b.read_text(encoding="utf-8")
    assert new.pop("kind") == "couple"
    for key in ("path", "html_path", "pdf_path"):
        new.pop(key), old.pop(key)
    # render_chart adds one sentence naming the cut points; everything else is the couple chart's report.
    from engine.core.charts import continuation_warning

    expected = old["warnings"] + ([continuation_warning(old["continued"])] if old["continued"] else [])
    assert new.pop("warnings") == expected
    old.pop("warnings")
    assert new == old


@pytest.mark.parametrize("kwargs,needle", [
    ({"kind": "no-such-kind"}, "couple"),
    ({"kind": "couple", "layout": "page"}, "--descendants"),
    ({"kind": "couple", "layout": "spread", "descendants": 2}, "poster"),
    ({"kind": "descendants", "layout": "spread"}, "poster"),
    ({"kind": "couple", "continue_sheets": True}, "descendants"),
    ({"kind": "descendants", "descendants": 2}, "couple"),
    ({"kind": "couple", "descendants": 5}, "1 to 4"),
    ({"kind": "couple", "variant": "curved"}, "variant"),
])
def test_unavailable_options_are_reported_not_raised(fr, tmp_path, kwargs, needle):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "x.html"), person=fid(con, "A"), **kwargs)
    assert report["unsupported"] and needle in report["unsupported"]
    assert report["report_version"] == 1 and report["kind"] == kwargs["kind"]
    assert not (tmp_path / "x.html").exists()


@pytest.mark.parametrize("kind,extra", [("descendants", {}), ("couple", {"descendants": 2})])
def test_report_contract_version_1_with_kind(fr, tmp_path, kind, extra):
    root, con = fr
    report = render_chart(con, root, str(tmp_path / "c.html"), kind=kind, person=fid(con, "A"), layout="page",
                          audience="shared", **extra)
    assert report["report_version"] == 1 and report["kind"] == kind
    assert {"layout", "unsupported", "path", "html_path", "pdf_path", "generations", "recorded_generations",
            "numbering", "audience", "people_shown", "continued", "withheld", "privacy", "warnings", "min_pt",
            "print"} <= report.keys()
    assert set(report["print"]) == {"trim_mm", "bleed_mm", "pages", "pdf"}
    assert set(report["privacy"]) == {"withheld", "restricted", "living", "unnamed_parents_hidden"}
    assert report["print"]["trim_mm"] == [297, 210] and report["print"]["bleed_mm"] == 3
    assert report["numbering"] == ("daboville" if kind == "descendants" else report["numbering"])
    assert report["clearance"] == []


def test_czech_descendant_tree_renders(cs, tmp_path):
    root, con = cs
    report = render_chart(con, root, str(tmp_path / "cs.html"), kind="descendants",
                          person=fx.person_id(con, "cs", "A"), layout="poster")
    assert report["unsupported"] is None and report["min_pt"] >= 10
    html = (tmp_path / "cs.html").read_text(encoding="utf-8")
    assert ">Bedřich" in html and "ŘEZNÍČEK / ŠŤASTNÁ" in html


def test_cli_exports_descendants_and_the_extended_couple(fr, tmp_path, capsys):
    from engine.__main__ import main

    root, con = fr
    out = tmp_path / "d.html"
    code = main(["--root", str(root), "export", "chart", "descendants", fid(con, "A"), "--layout", "page",
                 "--continue", "-o", str(out)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["kind"], report["layout"]) == ("descendants", "page")
    assert out.exists()
    out = tmp_path / "e.html"
    code = main(["--root", str(root), "export", "chart", "couple", fid(con, "A"), "--descendants", "2", "--layout",
                 "page", "--shared", "-o", str(out)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["kind"], report["descendant_generations"]) == ("couple", 2)
    code = main(["--root", str(root), "export", "chart", "couple", fid(con, "A"), "--continue", "-o",
                 str(tmp_path / "x.html")])
    assert code == 2
    assert "descendants" in json.loads(capsys.readouterr().out)["unsupported"]


@pytest.mark.skipif(not _can_render_pdf(), reason="WeasyPrint is not available")
@pytest.mark.parametrize("kind,extra", [("descendants", {}), ("couple", {"descendants": 2})])
def test_page_pdf_trim_box_is_a4_landscape_with_bleed(fr, tmp_path, kind, extra):
    root, con = fr
    out = tmp_path / f"{kind}.pdf"
    report = render_chart(con, root, str(out), kind=kind, person=fid(con, "A"), layout="page", **extra)
    boxes = _pdf_boxes(out)
    assert len(boxes["TrimBox"]) == len(boxes["MediaBox"]) == report["print"]["pages"]
    for (tx0, ty0, tx1, ty1), (mx0, my0, mx1, my1) in zip(boxes["TrimBox"], boxes["MediaBox"]):
        assert (round(tx1 - tx0, 1), round(ty1 - ty0, 1)) == (297, 210)
        assert [round(v, 1) for v in (tx0 - mx0, ty0 - my0, mx1 - tx1, my1 - ty1)] == [3.0] * 4


# Review round 1 -------------------------------------------------------------------------------------------------


def test_restricted_marriage_reads_unknown_in_both_audiences(fr, tmp_path):
    root, con = fr
    colette, bride = fid(con, "D1W"), fid(con, "B")
    old = {p: con.execute("SELECT extra_json FROM persons WHERE id = ?", (p,)).fetchone()[0] for p in (colette, bride)}
    marker = json.dumps({"restricted_events": ["marriage"]})
    con.execute("UPDATE persons SET extra_json = ? WHERE id IN (?, ?)", (marker, colette, bride))
    try:
        for audience in ("private", "shared"):
            chart = build_descendants(con, fid(con, "A"), generations=2, audience=audience)
            assert (chart.union_year, chart.union_place) == (None, "")
            assert child(chart.root, "René Lavergne").unions[0].year is None
            control = tmp_path / f"c-{audience}.html"
            if audience == "private":
                con.execute("UPDATE persons SET extra_json = ? WHERE id IN (?, ?)", (old[colette], colette, bride))
                render_chart(con, root, str(control), kind="couple", person=fid(con, "A"), descendants=1,
                             layout="page")
                assert "mariage 1921" in control.read_text(encoding="utf-8")
                con.execute("UPDATE persons SET extra_json = ? WHERE id IN (?, ?)", (marker, colette, bride))
            out = tmp_path / f"e-{audience}.html"
            render_chart(con, root, str(out), kind="couple", person=fid(con, "A"), descendants=1, layout="page",
                         audience=audience)
            assert "mariage 1921" not in out.read_text(encoding="utf-8")   # Marcel Vidal was born in 1921
    finally:
        for p, value in old.items():
            con.execute("UPDATE persons SET extra_json = ? WHERE id = ?", (value, p))


def test_shared_default_partner_counts_only_publishable_children(small, tmp_path):
    con = small
    adam, kids = _sid(con, "Adam"), [_sid(con, "Cara"), _sid(con, "Dan")]
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id IN (?, ?)", kids)
    try:
        # Both audiences ignore withheld children when choosing, so neither prints a hidden family.
        assert build_descendants(con, adam).root_partner.name == "Lena Test"
        assert build_descendants(con, adam, audience="shared").root_partner.name == "Lena Test"
        sheet = layout_extended_couple(con, adam, None, "page", descendants=1, audience="shared")
        assert "Lena Test" in joined(sheet) and "Bea Test" not in joined(sheet)
    finally:
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id IN (?, ?)", kids)


def test_partners_stay_beside_the_last_generation_drawn(small):
    chart = build_descendants(small, _sid(small, "Adam"), _sid(small, "Bea"), generations=1)
    cara = child(chart.root, "Cara Test")
    assert unions(cara) == [("Pete Test", [])]
    assert cara.card.more == 1
    sheet = layout_extended_couple(small, _sid(small, "Adam"), _sid(small, "Bea"), "page", descendants=1)
    assert below(sheet) == {"Cara Test", "Dan Test", "Pete Test"}


def test_continuation_report_keeps_cut_points_without_a_sheet(tmp_path):
    root, con = _wide(tmp_path, width=4, depth=3)
    report = render_chart(con, root, str(tmp_path / "w.html"), kind="descendants", person="W1", partner="W2",
                          layout="page", generations=1, continue_sheets=True)
    assert report["print"]["pages"] == 1
    assert [c["number"] for c in report["continued"]] == ["1.1", "1.2", "1.3", "1.4"]


def test_shared_partner_known_only_through_a_withheld_child_leaves_no_trace(small):
    """Pete is Cara's partner only through their child Quinn. When Quinn is withheld, a shared chart must look
    as if Quinn were never recorded, at the depth limit and below it."""
    con = small
    cara, pete, quinn = _sid(con, "Cara"), _sid(con, "Pete"), _sid(con, "Quinn")
    couple = con.execute("SELECT id FROM relationships WHERE kind = 'couple' AND ? IN (from_person_id, to_person_id) "
                         "AND ? IN (from_person_id, to_person_id)", (cara, pete)).fetchone()[0]
    parent = con.execute("SELECT id FROM relationships WHERE from_person_id = ? AND to_person_id = ?",
                         (pete, quinn)).fetchone()[0]
    con.execute("UPDATE relationships SET status = 'rejected' WHERE id = ?", (couple,))
    con.execute("UPDATE person_computed SET is_living = 1 WHERE person_id = ?", (quinn,))
    try:
        for generations in (1, 2):
            hidden = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"), generations=generations,
                                       audience="shared")
            assert unions(child(hidden.root, "Cara Test")) == []
        con.execute("UPDATE relationships SET status = 'rejected' WHERE id = ?", (parent,))
        con.execute("UPDATE relationships SET status = 'rejected' WHERE from_person_id = ? AND to_person_id = ?",
                    (cara, quinn))
        absent = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"), audience="shared")
        assert unions(child(absent.root, "Cara Test")) == []
    finally:
        con.execute("UPDATE relationships SET status = 'accepted' WHERE id = ? OR to_person_id = ?", (couple, quinn))
        con.execute("UPDATE person_computed SET is_living = 0 WHERE person_id = ?", (quinn,))


# Review threads on #183 -----------------------------------------------------------------------------------------


def _rel(con, rid, kind, frm, to, role):
    con.execute("INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES (?, ?, ?, ?, ?, 'accepted', 'test')", (rid, kind, frm, to, role))


def test_depth_follows_the_selected_tree_where_branches_converge(small):
    """Max becomes the child of Dan (generation 1) and Quinn (generation 2). The tree draws Max in full under
    Quinn, at generation 3, so the chart has three generations, not the shortest path's two."""
    con = small
    mx, dan, quinn = _sid(con, "Max"), _sid(con, "Dan"), _sid(con, "Quinn")
    old = [r[0] for r in con.execute("SELECT id FROM relationships WHERE to_person_id = ? AND status = 'accepted'",
                                     (mx,))]
    con.execute("UPDATE relationships SET status = 'rejected' WHERE to_person_id = ?", (mx,))
    _rel(con, "rel_t_dm", "parent_child", dan, mx, "father")
    _rel(con, "rel_t_qm", "parent_child", quinn, mx, "mother")
    try:
        for generations in (None, 3):
            chart = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"), generations=generations)
            assert (chart.generations, chart.recorded_generations) == (3, 3)
            sheet = layout_descendants(chart, "poster", auto=generations is None)
            full = [s.card for p in sheet.pages for s in p.cards if isinstance(s.card, DCard)
                    and s.card.name == "Max Test" and s.card.kind == "descendant"]
            assert [c.gen for c in full] == [3]
    finally:
        con.execute("DELETE FROM relationships WHERE id IN ('rel_t_dm', 'rel_t_qm')")
        con.execute("UPDATE relationships SET status = 'accepted' WHERE id IN (%s)" % ",".join("?" * len(old)), old)


def test_repeat_cards_point_to_a_card_on_the_sheet(tmp_path):
    """The second root child marries the first child's child. When the page keeps one generation, that partner's
    full card is off the sheet, so the partner card must be the full one."""
    root, con = _wide(tmp_path, width=4, depth=3)
    full = build_descendants(con, "W1", "W2")
    first, second = full.root.unions[0].children[:2]
    grandchild = first.unions[0].children[0].card.person_id
    _rel(con, "rel_t_cousin", "couple", second.card.person_id, grandchild, "marriage")
    report = render_chart(con, root, str(tmp_path / "r.html"), kind="descendants", person="W1", partner="W2",
                          layout="page")
    assert report["generations"] < 2
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    texts = re.findall(r">([^<>]+)</span>", html)
    refs = [t[2:] for t in texts if t.startswith("= ")]
    numbers = set(texts)
    assert all(ref in numbers for ref in refs), (refs, sorted(n for n in numbers if n[:1].isdigit()))


def _links(page):
    """Partner links on a page: for each card, the set of other cards a dashed union line (through its "×") joins
    it to."""
    eps = 0.05
    dashed = [ln for ln in page.lines if ln.dashed]
    marks = [t.box for t in page.texts if t.text == "\u00d7"]
    parent = list(range(len(dashed)))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i

    def near(pt, box, pad):
        return box.x - pad <= pt[0] <= box.right + pad and box.y - pad <= pt[1] <= box.bottom + pad

    for m in marks:
        touching = [i for i, ln in enumerate(dashed) if any(near(p, m, m.h) for p in (ln.points[0], ln.points[-1]))]
        for i in touching[1:]:
            parent[find(i)] = find(touching[0])
    groups = {}
    for i, ln in enumerate(dashed):
        for s in page.cards:
            if any(near(p, s.box, eps) for p in (ln.points[0], ln.points[-1])):
                groups.setdefault(find(i), set()).add(id(s))
    return list(groups.values())


def test_three_marriages_link_each_partner_to_the_person(small):
    con = small
    cara = _sid(con, "Cara")
    _rel(con, "rel_t_c2", "couple", _sid(con, "Jon"), cara, "marriage")
    _rel(con, "rel_t_c3", "couple", _sid(con, "Hugo"), cara, "marriage")
    try:
        chart = build_descendants(con, _sid(con, "Adam"), _sid(con, "Bea"))
        cara_node = child(chart.root, "Cara Test")
        assert len(cara_node.unions) == 3
        for layout in ("page", "poster"):
            sheet = layout_descendants(chart, layout)
            _assert_clean(sheet, 7 if layout == "page" else 10)
            page = sheet.pages[0]
            by_card = {id(s): s for s in page.cards}
            cara_shape = next(s for s in page.cards if s.card is cara_node.card)
            partners = {id(s) for s in page.cards for u in cara_node.unions if s.card is u.partner}
            assert len(partners) == 3
            links = _links(page)
            for pid in partners:
                joined_to = [g for g in links if pid in g]
                assert joined_to and all(g == {pid, id(cara_shape)} for g in joined_to), \
                    (by_card[pid].card.name, [[by_card[i].card.name for i in g] for g in joined_to])
    finally:
        con.execute("DELETE FROM relationships WHERE id IN ('rel_t_c2', 'rel_t_c3')")


def test_branch_and_family_labels_read_correctly(fr):
    from engine.core.descendant_layout import branch_text, family_text

    _, con = fr
    sheet = layout_descendants(build_descendants(con, fid(con, "A"), audience="shared"), "page")
    texts = [t.text for p in sheet.pages for t in p.texts]
    assert "BRANCHE D\u2019HÉLÈNE" in texts and "BRANCHE DE RENÉ" in texts
    assert "Familles Vidal et Garnier" in texts and "Famille Lavergne" in texts
    assert [branch_text(n, "fr") for n in ("Émile", "Yves", "Hugues", "René")] == [
        "Branche d\u2019Émile", "Branche d\u2019Yves", "Branche d\u2019Hugues", "Branche de René"]
    assert branch_text("Oldřich", "cs") == "Větev \u2013 Oldřich" and branch_text("Ada", "en") == "Branch of Ada"
    assert family_text(["Vidal"], "fr") == "Famille Vidal"
    assert family_text(["Vidal", "Garnier"], "en") == "The Vidal and Garnier families"
    assert family_text(["Kosová", "Kos", "Hrubá"], "cs") == "Rodiny Kos a Hrubá"
    assert family_text(["A", "B", "C"], "fr") is None


def test_marriages_count_only_the_marrying_couple(fr):
    """A wedding that also records witnesses keeps its year and place; a wedding two people only witnessed is not
    their marriage."""
    _, con = fr
    bernard, annick, olivier, nathalie = (fid(con, k) for k in ("D11", "D11W", "E111", "E112"))
    rene, colette = fid(con, "C1"), fid(con, "D1W")
    wedding = con.execute("""SELECT e.id FROM events e JOIN event_participants x ON x.event_id = e.id
                             WHERE e.kind = 'marriage' AND e.year = 1971 AND x.person_id = ?""", (bernard,)).fetchone()[0]
    roles = dict(con.execute("SELECT person_id, role FROM event_participants WHERE event_id = ?", (wedding,)))
    con.execute("UPDATE event_participants SET role = 'groom' WHERE event_id = ? AND person_id = ?", (wedding, bernard))
    con.execute("UPDATE event_participants SET role = 'bride' WHERE event_id = ? AND person_id = ?", (wedding, annick))
    for pid in (olivier, nathalie):
        con.execute("INSERT INTO event_participants (event_id, person_id, role, source_file) "
                    "VALUES (?, ?, 'witness', 'test')", (wedding, pid))
    con.execute("INSERT INTO events (id, kind, status, year, source_file) "
                "VALUES ('ev_t_witnessed', 'marriage', 'accepted', 1940, 'test')")
    for pid in (rene, colette):
        con.execute("INSERT INTO event_participants (event_id, person_id, role, source_file) "
                    "VALUES ('ev_t_witnessed', ?, 'witness', 'test')", (pid,))
    try:
        chart = build_descendants(con, fid(con, "A"), generations=3)
        rene_node = child(chart.root, "René Lavergne")
        assert rene_node.unions[0].year == 1947
        bernard_node = child(rene_node, "Bernard Lavergne")
        assert bernard_node.unions[0].year == 1971
    finally:
        con.execute("DELETE FROM event_participants WHERE event_id = 'ev_t_witnessed' OR role = 'witness'")
        con.execute("DELETE FROM events WHERE id = 'ev_t_witnessed'")
        for pid, role in roles.items():
            con.execute("UPDATE event_participants SET role = ? WHERE event_id = ? AND person_id = ?",
                        (role, wedding, pid))


# Small trees ----------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    root, con, ids = fx.build_tiny_workspace(tmp_path_factory.mktemp("tiny"))
    yield root, con, ids
    con.close()


def _body_share(page):
    """The figure's share of the body between the header and footer rules: (width, height)."""
    ys = sorted(r.points[0][1] for r in page.rules if len(r.points) == 2 and abs(r.points[0][1] - r.points[1][1]) < 1e-6
                and abs(r.points[1][0] - r.points[0][0]) > page.safe.w * 0.5)
    top, bottom = ys[0], ys[-1]
    xs = [v for c in page.cards for v in (c.box.x, c.box.x + c.box.w)]
    yy = [v for c in page.cards for v in (c.box.y, c.box.y + c.box.h)]
    return (max(xs) - min(xs)) / page.safe.w, (max(yy) - min(yy)) / (bottom - top)


@pytest.mark.parametrize("kind,extra", [("descendants", {}), ("couple", {"descendants": 2})])
def test_small_tree_states_its_depth_and_grows(tiny, kind, extra):
    """A one-generation family: the report and the caption give the generations drawn and the depth asked for,
    and the poster's type grows well past the largest size a full tree uses."""
    from engine.core import couple_render
    from engine.core.chart_plate import PLATE_FORMATS
    from engine.core.couple_chart import generations_label

    root, con, ids = tiny
    seen = {}
    original = couple_render.write_chart

    def spy(sheet, *a, **k):
        seen["sheet"] = sheet
        return original(sheet, *a, **k)

    couple_render.write_chart = spy
    try:
        for generations in (None, 3):
            report = render_chart(con, root, str(root / f"{kind}-{generations}.html"), kind=kind, person=ids["Jean"],
                                  layout="poster", audience="shared", generations=generations, **extra)
            assert report["unsupported"] is None
            if kind == "descendants":
                assert report["generations"] == 1
                assert report["requested_generations"] == (generations or 1)
            else:
                assert report["generations"] == 1 and report["descendant_generations"] == 1
                assert report["requested_generations"] == (generations or 1)
            html = (root / f"{kind}-{generations}.html").read_text(encoding="utf-8")
            assert generations_label(4, "fr") not in html
    finally:
        couple_render.write_chart = original
    page = seen["sheet"].pages[0]
    names = [t.size_pt for t in page.texts if t.font == "serif" and t.style == "bold"]
    assert max(names) >= 3.5 * PLATE_FORMATS["poster"].min_pt, names
    width, height = _body_share(page)
    assert max(width, height) >= 0.5, (width, height)


def test_a_poster_the_tree_barely_fills_says_so(tiny):
    root, con, ids = tiny
    report = render_chart(con, root, str(root / "luc.html"), kind="descendants", person=ids["Luc"], layout="poster",
                          audience="shared")
    assert report["unsupported"] is None
    assert any("small part of the poster" in w for w in report["warnings"]), report["warnings"]


@pytest.mark.parametrize("kind,layout,extra", [("couple", "spread", {}), ("couple", "page", {"descendants": 2})])
def test_cut_points_are_named_in_the_warnings(fr, kind, layout, extra):
    """Where lines continue beyond the sheet, the report's warnings say so in a plain sentence naming each person,
    and the sentence is not printed on the sheet."""
    root, con = fr
    out = root / f"cut-{kind}-{layout}.html"
    report = render_chart(con, root, str(out), kind=kind, person=fx.person_id(con, "fr", "A"), layout=layout,
                          audience="shared", **extra)
    assert report["continued"], report
    notes = [w for w in report["warnings"] if "beyond the sheet" in w]
    assert len(notes) == 1, report["warnings"]
    for item in report["continued"]:
        assert item["name"] in notes[0]
    assert notes[0] not in out.read_text(encoding="utf-8")


def test_extended_couple_without_children_says_no_generation_of_descendants(tiny):
    """Review M1: a childless union's extended couple named one generation of descendants."""
    root, con, ids = tiny
    rows = con.execute("SELECT * FROM relationships WHERE kind = 'parent_child' AND to_person_id = ?",
                       (ids["Luc"],)).fetchall()
    con.execute("DELETE FROM relationships WHERE kind = 'parent_child' AND to_person_id = ?", (ids["Luc"],))
    try:
        out = root / "childless.html"
        report = render_chart(con, root, str(out), kind="couple", person=ids["Jean"], partner=ids["Marie"],
                              layout="page", descendants=2, audience="shared")
        assert report["unsupported"] is None and report["descendant_generations"] == 0
        page = out.read_text(encoding="utf-8")
        assert "génération de descendants" not in page and "générations de descendants" not in page
        assert "Les parents de chaque époux" in page
    finally:
        for row in rows:
            con.execute(f"INSERT INTO relationships ({', '.join(row.keys())}) VALUES ({', '.join('?' * len(row))})",
                        tuple(row))
