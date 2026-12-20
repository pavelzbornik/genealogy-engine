"""Choosing who a publication is about: focus, generations, cycles (spec: Headless API, settings)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.core.import_gedcom import parse_gedcom  # noqa: E402
from engine.core.publication_select import filter_gedcom, select_people  # noqa: E402


def _ged(tmp_path, records):
    text = "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n" + "\n".join(records) + "\n0 TRLR\n"
    path = tmp_path / "t.ged"
    path.write_text(text, encoding="utf-8")
    return path, text


def _indi(pid, name, famc=None, fams=(), death=None):
    lines = [f"0 @{pid}@ INDI", f"1 NAME {name}"]
    if death:
        lines += ["1 DEAT", f"2 DATE {death}"]
    if famc:
        lines.append(f"1 FAMC @{famc}@")
    lines += [f"1 FAMS @{f}@" for f in fams]
    return "\n".join(lines)


def _fam(fid, husb=None, wife=None, children=()):
    lines = [f"0 @{fid}@ FAM"]
    if husb:
        lines.append(f"1 HUSB @{husb}@")
    if wife:
        lines.append(f"1 WIFE @{wife}@")
    lines += [f"1 CHIL @{c}@" for c in children]
    return "\n".join(lines)


def _three_generations(tmp_path):
    """Grandparents G1+G2 -> father P1 (+ mother P2) -> children C1 (died) and C2 (living)."""
    return _ged(tmp_path, [
        _indi("G1", "Abel /Stone/", fams=["F2"], death="1950"), _indi("G2", "Bess /Moor/", fams=["F2"], death="1960"),
        _indi("P1", "Carl /Stone/", famc="F2", fams=["F1"], death="1990"), _indi("P2", "Dora /Reed/", fams=["F1"], death="1995"),
        _indi("C1", "Eli /Stone/", famc="F1", death="2010"), _indi("C2", "Fay /Stone/", famc="F1"),
        _fam("F1", "P1", "P2", ["C1", "C2"]), _fam("F2", "G1", "G2", ["P1"]),
    ])


def test_a_family_focus_anchors_on_a_child_of_that_family(tmp_path):
    path, _ = _three_generations(tmp_path)
    chosen = select_people(parse_gedcom(str(path)), {"family": "@F1@"})
    assert chosen["refusals"] == []
    assert chosen["partners"] == ["P1", "P2"]
    assert chosen["anchor"] == "C1"           # the first child with a recorded death
    assert chosen["keep"] is None             # no generation limit: nothing is removed


def test_generations_keep_the_couple_and_their_parents_only(tmp_path):
    path, text = _three_generations(tmp_path)
    chosen = select_people(parse_gedcom(str(path)), {"family": "@F1@"}, generations=1)
    assert chosen["keep"] == {"P1", "P2", "C1", "C2"}
    chosen = select_people(parse_gedcom(str(path)), {"family": "@F1@"}, generations=2)
    assert chosen["keep"] == {"P1", "P2", "C1", "C2", "G1", "G2"}


def test_a_focus_child_keeps_both_parent_links_when_a_sibling_is_left_out(tmp_path):
    path, text = _three_generations(tmp_path)
    chosen = select_people(parse_gedcom(str(path)), {"person": "@C1@"}, generations=2)
    assert chosen["keep"] == {"C1", "P1", "P2"}
    out = tmp_path / "out.ged"
    out.write_text(filter_gedcom(text, chosen["keep"]), encoding="utf-8")
    parsed = parse_gedcom(str(out))
    assert set(parsed["individuals"]) == {"C1", "P1", "P2"}
    assert parsed["families"]["F1"]["husb"] == "P1" and parsed["families"]["F1"]["wife"] == "P2"
    assert parsed["families"]["F1"]["children"] == ["C1"]
    assert "F2" not in parsed["families"]
    assert "@C2@" not in filter_gedcom(text, chosen["keep"])


def test_the_chosen_family_is_never_swapped_for_another_union(tmp_path):
    path, _ = _ged(tmp_path, [
        _indi("H", "Hal /Grey/", fams=["F1", "F2"], death="1980"), _indi("W1", "Ivy /Ash/", fams=["F1"], death="1950"),
        _indi("W2", "Joy /Elm/", fams=["F2"], death="1990"), _indi("K1", "Kit /Grey/", famc="F1", death="2000"),
        _fam("F1", "H", "W1", ["K1"]), _fam("F2", "H", "W2", []),
    ])
    chosen = select_people(parse_gedcom(str(path)), {"family": "@F2@"})
    assert chosen["anchor"] is None
    assert chosen["refusals"][0]["reason"] == "focus_family_childless"
    assert chosen["partners"] == ["H", "W2"]


def test_cyclic_parentage_stops_with_a_diagnostic(tmp_path):
    path, _ = _ged(tmp_path, [
        _indi("A", "Ann /Loop/", famc="F2", fams=["F1"], death="1900"), _indi("B", "Ben /Loop/", famc="F1", fams=["F2"], death="1920"),
        _fam("F1", None, "A", ["B"]), _fam("F2", "B", None, ["A"]),
    ])
    chosen = select_people(parse_gedcom(str(path)), {"person": "@A@"})
    refusal = chosen["refusals"][0]
    assert refusal["reason"] == "parentage_cycle"
    assert "A" in refusal["message"] and "B" in refusal["message"]


def test_a_repeated_ancestor_is_not_a_cycle(tmp_path):
    """Cousins who marry share grandparents: the grandparents appear twice in the pedigree, legitimately."""
    path, _ = _ged(tmp_path, [
        _indi("GG", "Old /Root/", fams=["FG"], death="1850"), _indi("GM", "Old /Rose/", fams=["FG"], death="1855"),
        _indi("S1", "Sam /Root/", famc="FG", fams=["FA"], death="1900"), _indi("S2", "Sue /Root/", famc="FG", fams=["FB"], death="1910"),
        _indi("X", "Xan /Pine/", fams=["FA"], death="1905"), _indi("Y", "Yul /Fir/", fams=["FB"], death="1915"),
        _indi("M", "Max /Root/", famc="FA", fams=["FC"], death="1950"), _indi("N", "Nel /Fir/", famc="FB", fams=["FC"], death="1960"),
        _indi("Z", "Zoe /Root/", famc="FC", death="2000"),
        _fam("FG", "GG", "GM", ["S1", "S2"]), _fam("FA", "S1", "X", ["M"]), _fam("FB", "Y", "S2", ["N"]),
        _fam("FC", "M", "N", ["Z"]),
    ])
    chosen = select_people(parse_gedcom(str(path)), {"family": "@FC@"}, generations=3)
    assert chosen["refusals"] == []
    assert {"GG", "GM"} <= chosen["keep"]
    assert chosen["repeated_ancestors"] == ["GG", "GM"]


def test_an_unknown_focus_is_refused(tmp_path):
    path, _ = _three_generations(tmp_path)
    parsed = parse_gedcom(str(path))
    assert select_people(parsed, {"family": "@F9@"})["refusals"][0]["reason"] == "focus_unknown"
    assert select_people(parsed, {"person": "@Q9@"})["refusals"][0]["reason"] == "focus_unknown"


def test_lines_under_a_removed_link_go_with_it(tmp_path):
    path, text = _three_generations(tmp_path)
    text = text.replace("1 CHIL @C2@", "1 CHIL @C2@\n2 _FREL Natural\n2 _MREL Natural")
    out = filter_gedcom(text, {"C1", "P1", "P2"})
    assert "@C2@" not in out and "_FREL" not in out
    assert "1 CHIL @C1@" in out


def test_a_cycle_beyond_the_generation_limit_still_stops(tmp_path):
    """The focus family's child is also recorded as a parent of a focus partner."""
    path, _ = _ged(tmp_path, [
        _indi("H", "Hal /Loop/", famc="F2", fams=["F1"], death="1900"), _indi("W", "Wyn /Loop/", fams=["F1"], death="1905"),
        _indi("K", "Kip /Loop/", famc="F1", fams=["F2"], death="1950"),
        _fam("F1", "H", "W", ["K"]), _fam("F2", "K", None, ["H"]),
    ])
    chosen = select_people(parse_gedcom(str(path)), {"family": "@F1@"}, generations=1)
    assert chosen["refusals"][0]["reason"] == "parentage_cycle"
