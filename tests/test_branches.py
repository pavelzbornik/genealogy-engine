"""Family branches derived from the relationships. All people and places are invented."""
from __future__ import annotations

import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.core.branch_layout import drawings  # noqa: E402
from engine.core.branches import Inputs, Link, Person, derive, surname_forms  # noqa: E402


class Tree:
    """A small builder: `add` a person under a father or mother, then `derive` the lineage `vole`."""

    def __init__(self, root="L1"):
        self.people, self.links, self.root = {}, [], root

    def add(self, pid, parent=None, year=None, surname="Volek", conf="doc", role="father", **kw):
        self.people[pid] = Person(id=pid, name=f"{pid} {surname}", surname=surname, year=year, **kw)
        if parent:
            self.link(parent, pid, conf, role)
        return pid

    def link(self, parent, child, conf="doc", role="father"):
        self.links.append(Link(id=f"R{len(self.links)}", parent=parent, child=child, role=role, confidence=conf))

    def inputs(self, entries=(), lineage=None):
        kekule, n, cur = {}, 1, self.root
        by_child = {(l.child, l.role): l.parent for l in self.links}
        stack = [(self.root, 1)]
        while stack:
            cur, n = stack.pop()
            if n > 1 << 40:
                continue
            kekule[n] = cur
            for role, k in (("father", 2 * n), ("mother", 2 * n + 1)):
                if (cur, role) in by_child:
                    stack.append((by_child[cur, role], k))
        return Inputs(lineages=[dict(slug="vole", legacy_k=1, forms=["Volek", "Volková"], **(lineage or {}))],
                      people=self.people, links=self.links, by_kekule=kekule, entries=list(entries))

    def derive(self, entries=(), lineage=None, **kw):
        return derive(self.inputs(entries, lineage), **kw)["vole"]


def line_tree():
    """L4 > L3 > L2 > L1 (the focus), with side branches at L4 (A) and L2 (B) and a lone child of L3 (T)."""
    t = Tree()
    t.add("L4", None, 1700)
    t.add("L3", "L4", 1730)
    t.add("L2", "L3", 1760)
    t.add("L1", "L2", 1790)
    t.add("A", "L4", 1735)
    t.add("A1", "A", 1765)
    t.add("A2", "A", 1768)
    t.add("A11", "A1", 1799)
    t.add("T", "L3", 1762)
    t.add("B", "L2", 1792)
    t.add("B1", "B", 1820)
    return t


def parts(d):
    return Counter(m.part for m in d.members.values())


def test_everyone_with_the_name_has_exactly_one_place():
    t = line_tree()
    t.add("U", None, 1750)
    t.add("U1", "U", 1780)
    t.add("X", None, 1801)
    t.add("W", None, 1700, surname="Srnka")
    d = t.derive()
    assert d.line == ["L4", "L3", "L2", "L1"]
    assert parts(d) == {"line": 4, "side": 6, "twig": 1, "rest": 3}
    assert sum(parts(d).values()) == d.total == 14
    assert "W" not in d.members
    assert {(b.root, b.attach, b.people) for b in d.branches} == {("A", "L4", 4), ("B", "L2", 2)}
    assert [b.kind for b in d.branches] == ["side", "side"]
    assert (d.branch("A").year_from, d.branch("A").year_to) == (1735, 1799)


def test_married_names_do_not_count_and_spelling_marks_do():
    t = line_tree()
    t.add("M", None, 1770, surname="Volková", maiden="Srnková")
    t.add("N", None, 1771, surname="Srnková", maiden="Volkova")
    t.add("O", None, 1772, surname="Volek (?)")
    d = t.derive()
    assert "M" not in d.members and {"N", "O"} <= set(d.members)


def test_surname_forms_prefer_the_recorded_spellings_then_the_root_person():
    line = {"slug": "vole", "forms": ["Wolek"]}
    root = Person(id="P", name="", surname="Srnková", maiden="Volková")
    assert surname_forms(line, {"names": {"VOLEK": 1}}, root) == {"volek", "wolek"}
    assert surname_forms({"slug": "vole"}, {"stats": {"by_name": {"Volek": 3}}}, root) == {"volek"}
    assert surname_forms({"slug": "vole"}, {}, root) == {"volkova"}
    assert surname_forms({"slug": "vole"}, {}, None) == {"vole"}


def test_when_both_parents_bear_the_name_the_line_wins_then_the_father_then_the_lower_id():
    t = line_tree()
    t.link("B1", "A2", role="mother")          # A2 already has a father who bears the name
    t.add("C", "A11", 1830, role="mother")
    t.link("L2", "C", role="father")           # a line parent wins
    t.add("E", "A2", 1801, role="guardian")
    t.link("A1", "E", role="guardian")
    d = t.derive()
    assert d.members["A2"].parent == "A"
    assert d.members["C"].parent == "L2" and d.members["C"].part == "twig"
    assert d.members["E"].parent == "A1"


def test_the_line_follows_a_mother_who_bears_the_name_only_when_the_father_does_not():
    t = Tree()
    t.add("M2", None, 1700)
    t.add("M1", "M2", 1730, sex="F")
    t.add("L1", "M1", 1760, role="mother")
    t.add("S", "M2", 1733)
    t.add("S1", "S", 1760)
    d = t.derive()
    assert d.line == ["M2", "M1", "L1"]
    assert d.branch("S").attach == "M2"


def test_adoptive_links_place_a_child_but_do_not_extend_the_line():
    t = line_tree()
    t.add("Z", None, 1670)
    t.link("Z", "L4", role="adoptive_father")
    t.add("Q", "B", 1822, role="adoptive_father")
    d = t.derive()
    assert d.line[0] == "L4" and d.members["Z"].part == "rest"
    assert d.members["Q"].parent == "B"


def test_a_cycle_ends_and_is_reported():
    t = line_tree()
    t.add("C1", None, 1800)
    t.add("C2", "C1", 1830)
    t.link("C2", "C1")
    d = t.derive()
    assert {"C1", "C2"} <= set(d.members) and d.total == sum(parts(d).values())
    assert [p.code for p in d.problems] == ["cycle"]
    assert set(d.problems[0].ids) <= {"C1", "C2"}


def test_a_cycle_on_the_direct_line_is_reported():
    t = line_tree()
    t.link("L2", "L4")
    d = t.derive()
    assert d.line == ["L4", "L3", "L2", "L1"] and d.total == 11
    assert [(p.code, p.ids) for p in d.problems] == [("cycle", ("L2", "L3", "L4"))]
    assert not t.derive(exclude={"L3"}).problems        # the people of the cycle are not all there


def test_a_probable_link_on_the_line_makes_only_the_branches_beyond_it_probable():
    t = line_tree()
    t.links = [l if l.child != "L3" else Link(l.id, l.parent, l.child, l.role, "prob") for l in t.links]
    d = t.derive()
    assert d.branch("A").probable and not d.branch("B").probable
    assert d.members["L3"].prob


def test_a_probable_first_link_makes_the_branch_probable_and_an_inner_one_does_not():
    t = line_tree()
    t.add("P", "L4", 1738, conf="prob")
    t.add("P1", "P", 1770)
    t.add("B2", "B", 1824, conf="prob")
    d = t.derive()
    assert d.branch("P").probable and not d.branch("B").probable
    assert d.members["B2"].prob


def test_missing_years_come_from_the_parent_then_the_child_then_the_median():
    t = line_tree()
    t.add("A21", "A2")
    t.add("U", None)
    t.add("U1", "U", 1801)
    t.add("U2", "U", 1790)
    t.add("X", None)
    d = t.derive()
    place = lambda pid: (d.members[pid].year, d.members[pid].estimated)
    assert place("A21") == (1798, True)
    assert place("U") == (1760, True)
    assert place("A2") == (1768, False)
    assert place("X")[1] is True and 1700 <= place("X")[0] <= 1830


def test_a_hidden_year_never_influences_any_place():
    def years(value):
        t = line_tree()
        t.people["A1"] = Person(id="A1", name="A1 Volek", surname="Volek", year=value)
        d = t.derive(hide_year={"A1"})
        return {pid: m.year for pid, m in d.members.items()}, d.branch("A").year_from, d.branch("A").year_to

    assert years(1765) == years(1790)
    assert years(1765)[0]["A1"] == 1765     # parent plus 30, by coincidence of the invented dates


def test_only_the_largest_of_several_earliest_ancestors_is_the_family():
    t = line_tree()
    t.add("U", None, 1700)
    for i in range(16):
        t.add(f"U{i}", "U", 1730 + i)
    t.add("V", None, 1702)
    t.add("V1", "V", 1731, sex="F")
    t.add("W", "U1", 1760)
    t.link("V1", "W", role="mother")
    d = t.derive()
    fam = [b for b in d.branches if b.kind == "unlinked"]
    assert [(b.root, b.people) for b in fam] == [("U", 18)]
    assert d.members["V"].part == d.members["V1"].part == "rest"


def test_a_family_of_fourteen_gets_no_branch_of_its_own():
    t = line_tree()
    t.add("U", None, 1700)
    for i in range(13):
        t.add(f"U{i}", "U", 1730 + i)
    assert [b.root for b in t.derive().branches] == ["A", "B"]


def test_excluded_people_take_their_descendants_out_of_the_drawing_and_every_count():
    t = line_tree()
    d = t.derive(exclude={"A1"})
    assert not {"A1", "A11"} & set(d.members)
    assert d.branch("A").people == 2 and d.total == 9


def test_leaving_out_the_person_the_line_ends_with_keeps_the_rest_of_the_line():
    d = line_tree().derive(exclude=["L1"])
    assert d.line == ["L4", "L3", "L2"] and "L1" not in d.members
    assert {(b.root, b.attach) for b in d.branches} == {("A", "L4"), ("B", "L2")}


def test_a_branch_twelve_generations_deep_is_complete():
    t = line_tree()
    last = "B1"
    for i in range(12):
        last = t.add(f"D{i}", last, 1850 + i * 10)
    d = t.derive()
    assert d.branch("B").people == 14 and d.members[last].branch == d.branch("B").slug


def test_a_book_page_needs_two_side_branches_or_one_large_family():
    t = Tree()
    t.add("L2", None, 1760)
    t.add("L1", "L2", 1790)
    t.add("B", "L2", 1792)
    t.add("B1", "B", 1820)
    assert t.derive().fills_a_page is False
    for i in range(13):
        t.add(f"B1{i}", "B1", 1850 + i)
    assert t.derive().fills_a_page is True
    assert line_tree().derive().fills_a_page is True


def test_a_direct_line_alone_has_a_drawing():
    t = Tree()
    t.add("L2", None, 1760)
    t.add("L1", "L2", 1790)
    data = drawings(t.derive())
    assert [g["key"] for g in data["groups"]] == ["line"]
    assert {d[0] for d in data["wide"]["dots"]} == {d[0] for d in data["narrow"]["dots"]} == {"L1", "L2"}
    assert data["families"] == data["clusters"] == []


def test_a_lineage_without_a_known_anchor_puts_everyone_beside_the_line():
    t = line_tree()
    d = derive(Inputs(lineages=[dict(slug="vole", legacy_k=9, forms=["Volek"])], people=t.people, links=t.links,
                      by_kekule={}, entries=[]))["vole"]
    assert d.line == [] and d.total == 11 and parts(d) == {"rest": 11}


def entry(eid, *founders, **kw):
    return dict(dict(id=eid, line_slug="vole", slug=eid, name=eid.title(), founder_ids=list(founders),
                     relation_type="", extra={}), **kw)


def codes(d):
    return [(p.code, p.ids) for p in d.problems]


def test_the_entry_nearest_the_root_names_the_branch_and_a_deeper_one_is_a_part_of_it():
    d = line_tree().derive([entry("deep", "A11", "A1"), entry("top", "A2", "A", relation_type="collateral")])
    branch = d.branch("A")
    assert (branch.entry, branch.slug, branch.name, branch.auto_name, branch.auto_slug) == (
        "top", "top", "Top", False, "b-a")
    part = next(b for b in d.branches if b.kind == "part")
    assert (part.entry, part.slug, part.root, part.parent_slug, part.people, part.attach) == (
        "deep", "deep", "A1", "top", 2, None)
    assert {d.members[i].branch for i in ("A", "A1", "A11", "A2")} == {"top"}
    assert d.branches[-1] is part and d.problems == [] and d.unplaced == []


def test_a_lone_deep_founder_still_names_the_whole_branch_and_stored_figures_are_ignored():
    d = line_tree().derive([entry("e", "A11", extra={"member_count": 99}, relation_type="bocni")])
    assert (d.branch("A").entry, d.branch("A").people) == ("e", 4)


def test_two_entries_at_the_same_depth_are_reported_and_the_second_keeps_a_page():
    d = line_tree().derive([entry("two", "A"), entry("one", "A")])
    assert d.branch("A").entry == "one"
    assert [(b.entry, b.kind, b.people) for b in d.branches if b.kind == "part"] == [("two", "part", 4)]
    assert codes(d) == [("two_entries", ("one", "two"))]


def test_entries_that_have_no_place_in_the_drawing_are_listed_with_the_reason():
    t = line_tree()
    t.add("X", None, 1801)
    d = t.derive([entry("none"), entry("line", "L3"), entry("twig", "T"), entry("gone", "NOBODY"), entry("rest", "X")])
    assert d.unplaced == ["gone", "line", "none", "rest", "twig"]
    assert codes(d) == [("no_founders", ("gone",)), ("founder_on_line", ("line",)), ("no_founders", ("none",)),
                        ("founder_alone", ("rest",)), ("founder_alone", ("twig",))]


def test_a_stored_status_that_contradicts_the_tree_is_reported():
    t = line_tree()
    t.add("P", "L4", 1738, conf="prob")
    t.add("P1", "P", 1770)
    d = t.derive([entry("a", "A", relation_type="unlinked"), entry("b", "B", relation_type="bocni"),
                  entry("p", "P", relation_type="collateral")])
    assert codes(d) == [("status_conflict", ("a",)), ("status_conflict", ("p",))]
    assert d.branch("A").kind == "side"


def test_a_small_unlinked_family_with_an_entry_gets_a_page():
    t = line_tree()
    t.add("U", None, 1750)
    t.add("U1", "U", 1780)
    d = t.derive([entry("u", "U1", relation_type="unlinked")])
    assert (d.branch("U").kind, d.branch("U").entry, d.branch("U").people) == ("unlinked", "u", 2)
    assert d.problems == []


def test_a_large_branch_without_an_entry_is_reported():
    t = line_tree()
    for i in range(10):
        t.add(f"B2{i}", "B", 1825 + i)
    assert codes(t.derive()) == [("large_unnamed", ("B",))]
    assert t.derive([entry("b", "B")]).problems == []


def test_a_family_of_another_name_is_linked_from_the_branch_it_married_into():
    t = line_tree()
    t.add("S", None, 1740, surname="Srnka")
    t.add("S1", "S", 1770, surname="Srnková", sex="F")
    t.add("K", None, 1740, surname="Krtek")
    t.add("K1", "K", 1770, surname="Krtková", sex="F")
    t.link("K1", "B1", role="mother")
    t.add("O", None, 1740, surname="Osika")
    data = t.inputs([entry("srnkovi", "S", relation_type="by_marriage"), entry("krtkovi", "K"), entry("osikovi", "O")])
    data.couples = [("A1", "S1")]
    d = derive(data)["vole"]
    assert d.branch("A").married_in == ["srnkovi"] and d.branch("B").married_in == ["krtkovi"]
    assert d.unplaced == ["osikovi"] and d.problems == []


def test_an_automatic_slug_never_takes_the_slug_of_an_entry():
    d = line_tree().derive([entry("other", "B", slug="b-a")])
    assert d.branch("B").slug == "b-a" and d.branch("A").slug == "b-a-2"
    t = line_tree()
    t.add("a", "L4", 1740)
    t.add("a_1", "a", 1770)
    slugs = [b.slug for b in t.derive().branches]
    assert len(slugs) == len(set(slugs))


def test_relationships_the_engine_ignores_are_reported_when_they_touch_the_name():
    data = line_tree().inputs()
    data.skipped = [("R9", "A", "W", "spouse", "accepted"), ("R8", "W", "Q", "spouse", "accepted")]
    assert codes(derive(data)["vole"]) == [("skipped_relationship", ("R9",))]


def test_a_parent_who_descends_from_the_line_wins_over_a_father_who_took_the_name():
    t = line_tree()
    t.add("H", None, 1764)                     # came from another family and is recorded under the house name
    t.add("C", "H", 1801)
    t.link("A1", "C", role="mother")
    t.add("C1", "C", 1830)
    d = t.derive()
    assert d.members["C"].parent == "A1" and d.branch("A").people == 6
    assert d.members["H"].part == "rest"
