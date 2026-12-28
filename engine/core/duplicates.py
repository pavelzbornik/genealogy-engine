"""Possible duplicate persons whose names are spelled differently (`Jacob` and `Jakub`, `Wrabetz` and `Vrabec`).

Names match by the adapters' folding rules in `consistency`. Those rules are loose, so a pair also needs a birth or
death year in common and nothing that tells the two apart: not their sex, their other year, or their parents' names.
"""
from __future__ import annotations

import functools
from collections import defaultdict
from typing import AbstractSet, Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .consistency import _reading_words, _similar, _word_fits, name_stems
from .edits import _is_placeholder_name_part
from .ontology import Ontology

YEAR_WINDOW = 3
_BOUNDS = ("before", "after", "range", "unknown")  # precisions whose year is not the year of the event
_CACHE_SIZE = 100_000


def _alike(a: AbstractSet[str], b: AbstractSet[str]) -> bool:
    """`_similar` in either order: difflib's ratio can depend on which text comes first."""
    return _similar(a, b) or _similar(b, a)


def _word_match(x: Tuple[Any, ...], y: Tuple[Any, ...]) -> bool:
    """Whether two words of given names are one name: by key, class or abbreviation, or spelled almost alike."""
    return _word_fits(x, y) or _word_fits(y, x) or _alike({x[0]}, {y[0]})


def _words_match(a: Tuple[Any, ...], b: Tuple[Any, ...]) -> bool:
    """Whether two readings of a given name have the same words in any order, each equal or similar. Comparing the
    whole name at once would match `Marie Louise` with `Anne Louise`."""
    if len(a) != len(b):
        return _alike({"".join(w[0] for w in a)}, {"".join(w[0] for w in b)})  # Marie Anne, Marianne
    return not a or any(_word_match(a[0], w) and _words_match(a[1:], b[:i] + b[i + 1:]) for i, w in enumerate(b))


class _Names:
    """Name comparisons for one run; the same few names meet many times."""

    def __init__(self, ont: Ontology) -> None:
        self.ont = ont
        self.given_match = functools.lru_cache(_CACHE_SIZE)(self._given_match)
        self.surname_match = functools.lru_cache(_CACHE_SIZE)(_alike)

    def surname(self, *values: Optional[str]) -> FrozenSet[str]:
        return frozenset().union(*(name_stems(v, "surname", self.ont) for v in values
                                   if v and not _is_placeholder_name_part(v)))

    def _given_match(self, a: str, b: str) -> bool:
        return any(_words_match(x, y) for x in _reading_words(a, "given", self.ont)
                   for y in _reading_words(b, "given", self.ont))

    def share_given_word(self, a: str, b: str) -> bool:
        return any(_word_match(x, y) for r in _reading_words(a, "given", self.ont)
                   for s in _reading_words(b, "given", self.ont) for x in r for y in s)


def _years_agree(a: Any, b: Any) -> bool:
    """One close year with no other year apart, or the same exact date of birth or death."""
    if any(a[k + "_date"] and len(a[k + "_date"]) == 10 and a[k + "_date"] == b[k + "_date"]
           and a[k + "_precision"] == b[k + "_precision"] == "exact" for k in ("birth", "death")):
        return True
    gaps = [abs(a[k] - b[k]) for k in ("birth_year", "death_year") if a[k] is not None and b[k] is not None]
    return bool(gaps) and max(gaps) <= YEAR_WINDOW


def _parents_differ(a: Dict[str, Set[str]], b: Dict[str, Set[str]], given: Dict[str, str], names: _Names) -> bool:
    """Whether both have a known father, or both a known mother, whose given names have no word in common."""
    for role in ("father", "mother"):
        known = [(p, q) for p in a.get(role, ()) for q in b.get(role, ()) if given[p] and given[q]]
        if known and not any(p == q or names.share_given_word(given[p], given[q]) for p, q in known):
            return True
    return False


def spelling_variants(con, ont: Ontology, allowed: Optional[AbstractSet[str]] = None,
                      skip: AbstractSet[FrozenSet[str]] = frozenset()) -> List[Tuple[str, str]]:
    """Pairs of person ids, in id order, that may be one person under two spellings. `allowed` limits the persons
    (None: all); pairs in `skip` are left out."""
    columns = ("id", "given", "surname", "maiden", "sex", "birth_year", "death_year", "birth_date", "death_date",
               "birth_precision", "death_precision")
    rows = [dict(zip(columns, r)) for r in con.execute(
        "SELECT p.id, p.given_name, p.surname, p.maiden_surname, p.sex, c.birth_year, c.death_year, c.birth_date, "
        "c.death_date, c.birth_precision, c.death_precision FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id ORDER BY p.id")]
    for r in rows:
        for kind in ("birth", "death"):
            if r[kind + "_precision"] in _BOUNDS:
                r[kind + "_year"] = None
    names = _Names(ont)
    given = {r["id"]: "" if _is_placeholder_name_part(r["given"]) else r["given"] for r in rows}
    parents: Dict[str, Dict[str, Set[str]]] = defaultdict(lambda: defaultdict(set))
    for parent, child, role in con.execute("SELECT from_person_id, to_person_id, role FROM relationships "
                                           "WHERE kind = 'parent_child' AND status = 'accepted'"):
        if parent in given:
            parents[child][role].add(parent)

    people = []
    by_year: Dict[Tuple[str, int], List[int]] = defaultdict(list)
    for r in rows:
        if (allowed is not None and r["id"] not in allowed) or not given[r["id"]]:
            continue
        r["stems"] = names.surname(r["surname"], r["maiden"])
        if not r["stems"]:
            continue
        for key in ("birth_year", "death_year"):
            if r[key] is not None:
                by_year[key, r[key]].append(len(people))
        people.append(r)

    pairs = []
    for i, a in enumerate(people):
        near = {j for key in ("birth_year", "death_year") if a[key] is not None
                for year in range(a[key] - YEAR_WINDOW, a[key] + YEAR_WINDOW + 1)
                for j in by_year.get((key, year), ()) if j > i}
        for j in sorted(near):
            b = people[j]
            if ({a["sex"], b["sex"]} != {"M", "F"} and _years_agree(a, b)
                    and names.surname_match(a["stems"], b["stems"])
                    and names.given_match(given[a["id"]], given[b["id"]])
                    and frozenset((a["id"], b["id"])) not in skip
                    and not _parents_differ(parents.get(a["id"], {}), parents.get(b["id"], {}), given, names)):
                pairs.append((a["id"], b["id"]))
    return pairs
