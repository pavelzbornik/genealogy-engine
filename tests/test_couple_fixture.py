"""The invented test families themselves: the large synthetic tree must be a real family tree."""
from __future__ import annotations

import os
import sys
from collections import Counter
from typing import Dict, List

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if path not in sys.path:
        sys.path.insert(0, path)

import couple_fixture as fx  # noqa: E402


def _parents(gedcom: str) -> Dict[str, List[str]]:
    """Each person's recorded parents, from the FAMC and FAM records."""
    famc: Dict[str, str] = {}
    spouses: Dict[str, List[str]] = {}
    current, kind = "", ""
    for line in gedcom.splitlines():
        parts = line.split(" ", 2)
        if parts[0] == "0":
            current, kind = (parts[1], parts[2]) if len(parts) == 3 else ("", "")
        elif kind == "INDI" and parts[1] == "FAMC":
            famc.setdefault(current, parts[2])
        elif kind == "FAM" and parts[1] in ("HUSB", "WIFE"):
            spouses.setdefault(current, []).append(parts[2])
    return {person: spouses.get(fam, []) for person, fam in famc.items()}


def _ancestors(parents: Dict[str, List[str]], person: str) -> Counter:
    """How many paths lead from `person` up to each ancestor (stops at a person met on its own path)."""
    seen: Counter = Counter()
    stack = [(p, (person,)) for p in parents.get(person, [])]
    while stack:
        p, path = stack.pop()
        seen[p] += 1
        if p in path:
            continue
        stack += [(q, path + (p,)) for q in parents.get(p, [])]
    return seen


@pytest.mark.parametrize("people", [300, 600, 1000, 3000])
def test_large_tree_has_no_parentage_cycle(people):
    parents = _parents(fx.large_gedcom_text(people))
    looped = [p for p in parents if _ancestors(parents, p)[p]]
    assert not looped, looped[:5]


def test_large_tree_still_repeats_ancestors():
    """The pedigree collapse stays: some ancestor of the root couple is reached on more than one line."""
    parents = _parents(fx.large_gedcom_text(3000))
    paths = _ancestors(parents, "@P1@") + _ancestors(parents, "@P2@")
    assert any(n > 1 for n in paths.values())
