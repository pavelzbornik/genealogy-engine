"""Family branches derived from the relationships. All people and places are invented."""
from __future__ import annotations

import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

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


def test_a_branch_twelve_generations_deep_is_complete():
    t = line_tree()
    last = "B1"
    for i in range(12):
        last = t.add(f"D{i}", last, 1850 + i * 10)
    d = t.derive()
    assert d.branch("B").people == 14 and d.members[last].branch == d.branch("B").slug


def test_the_section_shows_from_two_side_branches_or_one_large_family():
    t = Tree()
    t.add("L2", None, 1760)
    t.add("L1", "L2", 1790)
    t.add("B", "L2", 1792)
    t.add("B1", "B", 1820)
    assert t.derive().shown is False
    for i in range(13):
        t.add(f"B1{i}", "B1", 1850 + i)
    assert t.derive().shown is True
    assert line_tree().derive().shown is True


def test_a_lineage_without_a_known_anchor_puts_everyone_beside_the_line():
    t = line_tree()
    d = derive(Inputs(lineages=[dict(slug="vole", legacy_k=9, forms=["Volek"])], people=t.people, links=t.links,
                      by_kekule={}, entries=[]))["vole"]
    assert d.line == [] and d.total == 11 and parts(d) == {"rest": 11}
