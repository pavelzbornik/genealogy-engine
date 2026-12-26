"""Descendant selection for the chart catalogue: who descends from a couple or a person, union by union.

`build_descendants` reads the synchronized database and returns a `DescendantChart`, a tree of `DNode`s. Each drawn
person carries their unions in marriage order, and each union carries exactly the children of that pair.

* Children of both recorded parents sit under that union, ordered by printable birth year and then by name. A
  person whose dates are withheld, restricted or unknown sorts after the dated people, by name. A child with one
  recorded parent sits under a union with an unrecorded partner. A union is identified by its two people, so
  several records of the same pair are drawn as one and listed in `merged_unions`.
* Numbers are d'Aboville numbers from the root (1, 1.1, 1.2, 1.1.1), counted in drawing order across a person's
  unions, and only over people the chart draws, so a shared rendition shows no gaps.
* A person reached twice is drawn once; later places hold a repeat card naming the first number. A partner who is
  also a drawn descendant is such a repeat. A cycle in the parentage (a person who is their own ancestor) ends at
  the second visit with a repeat card and is listed in `cycles`; it never counts as a shared ancestor.
* Privacy follows `publication_privacy`. A private draft keeps a withheld person's position with a label and does
  not traverse below them. A shared rendition omits withheld people and everyone below them, and their unions,
  without a trace. A union whose partner is withheld or unrecorded then looks the same: no partner card. Restricted
  events read as unknown in both audiences.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .couple_chart import _MARRYING_ROLES, AUDIENCES, _Tree, _choose_partner, _hidden_events, _years, chart_strings
from .publication_privacy import is_restricted, is_withheld, restricted_events
from .year_text import written_year

MAX_GENERATIONS = 40


@dataclass
class DCard:
    """One person on a descendant view. `number` is the d'Aboville number; it prints only when `show_number`."""

    kind: str                       # root | descendant | partner | withheld | repeat | unrecorded
    gen: int                        # 0 for the root row, 1 for its children ...
    branch: int = -1                # root child's index the card belongs to; -1 for people who married in
    number: Optional[str] = None
    name: str = ""
    years: str = ""
    place: str = ""
    surname: str = ""
    given: str = ""
    person_id: Optional[str] = None
    repeat_of: Optional[str] = None
    show_number: bool = False
    more: int = 0                   # publishable descendants beyond the drawn depth
    continued_on: Optional[int] = None
    continued_from: Optional[int] = None
    sort_year: Optional[int] = None


@dataclass
class DUnion:
    partner: Optional[DCard]        # None: unrecorded (shared) or omitted partner
    partner_id: Optional[str]
    year: Optional[int]
    children: List["DNode"] = field(default_factory=list)


@dataclass
class DNode:
    card: DCard
    unions: List[DUnion] = field(default_factory=list)
    hidden: int = 0                 # recorded publishable descendants not drawn because of the depth limit

    def walk(self) -> Iterator["DNode"]:
        yield self
        for u in self.unions:
            for c in u.children:
                yield from c.walk()

    def depth(self) -> int:
        """Generations drawn below this node."""
        return max((1 + c.depth() for u in self.unions for c in u.children), default=0)


@dataclass
class DescendantChart:
    locale: str
    title: str
    root: DNode
    root_partner: Optional[DCard]   # the couple's other partner; None for one person across their unions
    union_year: Optional[int]
    union_place: str
    generations: int                # generations selected below the root
    recorded_generations: int
    privacy: Dict[str, int]
    audience: str = "private"
    project_name: str = ""
    cycles: List[List[str]] = field(default_factory=list)
    merged_unions: List[List[str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)
    living: Set[str] = field(default_factory=set, repr=False)      # living people a `name_living` chart may name

    def cards(self) -> List[DCard]:
        out = []
        for node in self.root.walk():
            out.append(node.card)
            for u in node.unions:
                if u.partner is not None:
                    out.append(u.partner)
        return out


def _sort_key(card: DCard) -> Tuple[int, int, str]:
    return (0, card.sort_year, card.name) if card.sort_year is not None else (1, 0, card.name)


def _marriages(con: sqlite3.Connection, locale: Optional[str] = None) -> Dict[frozenset, List[Tuple[Optional[int], str]]]:
    """Accepted marriage events by the two people marrying, earliest first. Witnesses, parents and other
    participants are not the couple: a wedding keeps its date when they are recorded, and a wedding two people
    only witnessed is not theirs."""
    events: Dict[str, Tuple[Optional[int], str, Set[str]]] = {}
    for eid, year, place, pid, precision, year_end in con.execute(f"""
            SELECT e.id, e.year, pl.name, x.person_id, e.precision, e.year_end FROM events e
            JOIN event_participants x ON x.event_id = e.id AND x.role IN {_MARRYING_ROLES}
            LEFT JOIN places pl ON pl.id = e.place_id
            WHERE e.kind = 'marriage' AND e.status = 'accepted'"""):
        events.setdefault(eid, (written_year(year, precision, year_end, locale), place or "", set()))[2].add(pid)
    pairs: Dict[frozenset, List[Tuple[Optional[int], str]]] = defaultdict(list)
    for year, place, people in events.values():
        if len(people) == 2:
            pairs[frozenset(people)].append((year, place))
    for value in pairs.values():
        value.sort(key=lambda r: (r[0] is None, r[0] or 0))
    return pairs


def build_descendants(con: sqlite3.Connection, person: str, partner: Optional[str] = None,
                      generations: Optional[int] = None, locale: Optional[str] = None, audience: str = "private",
                      all_unions: bool = False, keep_order: bool = False,
                      measure: bool = True, name_living: bool = False) -> DescendantChart:
    """Select the descendants of `person` and `partner` (default: the partner with the most shared children), or of
    `person` across all their unions with `all_unions`. `generations` limits the depth below the root (default:
    everything recorded). `keep_order` keeps `person` as the left partner, as the couple chart chose them.
    Without `measure`, `recorded_generations` goes no deeper than `generations`: finding the recorded depth walks
    the whole tree."""
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    limit = MAX_GENERATIONS if generations is None else generations
    if limit < 1:
        raise ValueError("generations must be at least 1")
    shared = audience == "shared"
    if shared and name_living:
        raise ValueError("A shared chart never names living people.")
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, s = strings_for(loc), chart_strings(loc)
    tree = _Tree(con, name_living)
    if tree.row(person) is None:
        raise ValueError(f"Unknown person {person!r}")
    if not all_unions:
        if partner is None:
            partner = choose_partner(tree, person, shared)
            if partner is None:
                all_unions = True
        elif tree.row(partner) is None:
            raise ValueError(f"Unknown person {partner!r}")
    roots = [person] + ([] if all_unions else [partner])
    rows = [tree.row(p) for p in roots]
    if shared and any(is_withheld(r) for r in rows):
        raise ValueError("A root person is withheld (living or restricted), so this chart has no shared rendition.")
    if not all_unions and not keep_order and rows[0]["sex"] == "F" and rows[1]["sex"] == "M":
        person, partner = partner, person
        rows.reverse()

    marriages = _marriages(con, locale)
    couple_rels: Counter = Counter(frozenset(pair) for pair in con.execute(
        "SELECT from_person_id, to_person_id FROM relationships WHERE kind IN ('couple', 'spouse') "
        "AND status = 'accepted'"))
    all_parents: Dict[str, Set[str]] = defaultdict(set)
    for parent, kids in tree.children.items():
        for kid in kids:
            all_parents[kid].add(parent)
    privacy = {"withheld": 0, "restricted": 0, "living": 0, "unnamed_parents_hidden": 0}
    counted: Set[str] = set()
    withheld_people: List[Dict[str, Any]] = []
    cycles: List[List[str]] = []
    merged: List[List[str]] = []

    def count(row: Dict[str, Any]) -> None:
        if row["id"] in counted or not is_withheld(row):
            return
        counted.add(row["id"])
        withheld_people.append({"id": row["id"], "full_name": row["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(row) else "living"] += 1

    def label(row: Dict[str, Any]) -> str:
        return t["living_person"] if row["is_living"] else t.get("restricted_person", t["living_privacy"])

    def card_for(row: Dict[str, Any], kind: str, gen: int, branch: int) -> DCard:
        if is_withheld(row):
            count(row)
            return DCard(kind="withheld", gen=gen, branch=branch, name=label(row))
        no_birth, no_death = _hidden_events(row)
        birth = None if no_birth else (row["birth_year"] or row["est_birth_min"])
        return DCard(kind=kind, gen=gen, branch=branch, person_id=row["id"],
                     name=_print_name(row["full_name"]) or t["unknown_name"], years=_years(row, t),
                     place=str((None if no_birth else row["birth_place"]) or (None if no_death else row["death_place"])
                               or ""),
                     surname=str(row["surname"] or ""), given=str(row["given_name"] or ""),
                     sort_year=int(birth) if birth else None)

    def marriage(a: str, b: Optional[str]) -> Tuple[Optional[int], str]:
        if b is None:
            return None, ""
        found = marriages.get(frozenset((a, b))) or []
        if len(found) > 1 or couple_rels.get(frozenset((a, b)), 0) > 1:
            pair = sorted((a, b))
            if pair not in merged:
                merged.append(pair)
        if any(is_withheld(tree.row(p) or {}) or "marriage" in restricted_events(tree.row(p) or {}) for p in (a, b)):
            return None, ""   # a marriage date belongs to both spouses; a restricted marriage reads as unknown
        return found[0] if found else (None, "")

    def visible(pid: str) -> bool:
        """Whether a shared rendition may draw this person (a private draft draws everyone's position)."""
        return not (shared and is_withheld(tree.row(pid) or {}))

    def unions_of(pid: str, only: Optional[str]) -> List[Tuple[Optional[str], List[str]]]:
        groups: Dict[Optional[str], List[str]] = defaultdict(list)
        for kid in tree.children.get(pid, set()):
            if not visible(kid):
                count(tree.row(kid) or {})
                continue   # a hidden child never makes its other parent a partner, nor holds a union open
            co = sorted(all_parents[kid] - {pid})
            if len(co) > 1:
                # More parents than a union holds (a data error or a cycle): keep the one married to `pid`.
                co = [p for p in co if p in tree.partners.get(pid, set())][:1]
            other = co[0] if co else None
            if only is not None and other != only:
                continue
            if shared and other is not None and not visible(other):
                count(tree.row(other) or {})
                other = None   # an omitted partner looks like an unrecorded one
            groups[other].append(kid)
        if only is not None:
            groups.setdefault(only, [])
        else:
            for p in tree.partners.get(pid, set()):
                if visible(p):
                    groups.setdefault(p, [])
                else:
                    count(tree.row(p) or {})
        return list(groups.items())

    drawn: Dict[str, str] = {}            # person id -> number of the full card
    full_cards: Dict[str, DCard] = {}
    referenced: Set[str] = set()
    pending_partners: List[Tuple[DUnion, Dict[str, Any], int]] = []

    def expand(pid: str, card: DCard, gen: int, path: List[str], only: Optional[str] = None) -> DNode:
        node = DNode(card)
        drawn[pid] = card.number or ""
        full_cards[pid] = card
        groups = unions_of(pid, only)
        edge = gen >= limit
        if edge:
            # The last generation drawn keeps its partners; their children are counted, not drawn.
            node.hidden = len(_descendants(tree, pid, shared))
            card.more = node.hidden
        prepared = []
        for other, kids in groups:
            prow = tree.row(other) if other else None
            if edge:
                if prow is None:
                    continue
                kids = []
            year, _ = marriage(pid, other)
            kid_cards = []
            for kid in kids:
                krow = tree.row(kid) or {}
                if shared and is_withheld(krow):
                    count(krow)
                    continue
                kid_cards.append((kid, card_for(krow, "descendant", gen + 1, card.branch)))
            kid_cards.sort(key=lambda kc: _sort_key(kc[1]))
            pcard_name = (_print_name(prow["full_name"]) if prow and not is_withheld(prow) else "") or ""
            prepared.append((other, prow, year, kid_cards, pcard_name))
        prepared.sort(key=lambda u: (u[2] is None, u[2] or 0,
                                     min((_sort_key(c) for _, c in u[3]), default=(2, 0, "")), u[4]))
        k = 0
        for other, prow, year, kid_cards, _ in prepared:
            union = DUnion(partner=None, partner_id=other, year=year)
            if prow is not None:
                pending_partners.append((union, prow, gen))
            elif not shared:
                union.partner = DCard(kind="unrecorded", gen=gen, name=s["other_parent_unrecorded"])
            for kid, kcard in kid_cards:
                if gen == 0:
                    kcard.branch = k
                k += 1
                kcard.number = f"{card.number}.{k}"
                if kid in path:
                    cycle = path[path.index(kid):] + [kid]
                    if cycle not in cycles:
                        cycles.append(cycle)
                if kid in drawn or kid in path:
                    referenced.add(kid)
                    ref = full_cards.get(kid)
                    union.children.append(DNode(DCard(kind="repeat", gen=gen + 1, branch=kcard.branch,
                                                      number=kcard.number, name=ref.name if ref else kcard.name,
                                                      years=ref.years if ref else "", person_id=None,
                                                      repeat_of=drawn.get(kid))))
                    continue
                if kcard.kind == "withheld":
                    union.children.append(DNode(kcard))   # a withheld person's descendants are not traversed
                    continue
                union.children.append(expand(kid, kcard, gen + 1, path + [kid]))
            node.unions.append(union)
        return node

    root_card = card_for(rows[0], "root", 0, 0)
    root_card.number = "1"
    root_partner = None
    if not all_unions:
        root_partner = card_for(rows[1], "root", 0, 1)
    root = expand(person, root_card, 0, [person], only=None if all_unions else partner)
    if root_partner is not None:
        drawn.setdefault(partner, "1")
        full_cards.setdefault(partner, root_partner)
        if root.unions:
            root.unions[0].partner = root_partner
            pending_partners = [p for p in pending_partners if p[0] is not root.unions[0]]
        else:
            root.unions.append(DUnion(partner=root_partner, partner_id=partner, year=None))

    # Partners, now that every drawn descendant is known: a partner drawn elsewhere is a repeat.
    for union, prow, gen in pending_partners:
        pid = prow["id"]
        if pid in drawn and drawn[pid] != "1":
            referenced.add(pid)
            ref = full_cards[pid]
            union.partner = DCard(kind="repeat", gen=gen, name=ref.name, years=ref.years, repeat_of=drawn[pid])
        else:
            union.partner = card_for(prow, "partner", gen, -1)
    for pid in referenced:
        if pid in full_cards and drawn.get(pid) not in (None, "1"):
            full_cards[pid].show_number = True

    union_year, union_place = (None, "")
    if not all_unions:
        union_year, union_place = marriage(person, partner)
    if any(is_withheld(r) for r in rows):
        title = str(cfg.get("name") or "")
    elif all_unions:
        title = root_card.name
    else:
        title = s["title_pair"].format(a=root_card.name, b=root_partner.name if root_partner else "")
    # Depth is the selected tree's: where branches converge, a full card sits where the drawing order put it,
    # which can be deeper than the shortest path. Below a depth limit, an unlimited selection gives the recorded
    # depth.
    drawn_depth = root.depth()
    recorded = drawn_depth
    if measure and limit < MAX_GENERATIONS and any(n.hidden for n in root.walk()):
        recorded = build_descendants(con, person, None if all_unions else partner, locale=loc, audience=audience,
                                     all_unions=all_unions, keep_order=True,
                                     name_living=name_living).recorded_generations
    return DescendantChart(
        locale=loc, title=title, root=root, root_partner=root_partner, union_year=union_year,
        union_place=union_place, generations=drawn_depth, recorded_generations=recorded,
        privacy=privacy, audience=audience, project_name=str(cfg.get("name") or ""), cycles=cycles,
        merged_unions=merged, withheld_people=withheld_people, living=tree.living,
    )


def choose_partner(tree: _Tree, person: str, shared: bool) -> Optional[str]:
    """The partner with the most shared children. A shared rendition counts only publishable partners and
    children, so withheld people never decide whose family is printed."""
    if not shared:
        return _choose_partner(tree, person)
    candidates = {p for p in tree.partners.get(person, ()) if not is_withheld(tree.row(p) or {})}
    for kid in tree.children.get(person, ()):
        if is_withheld(tree.row(kid) or {}):
            continue   # a hidden child never makes its other parent a candidate
        candidates |= {p for p in tree.parents.get(kid, {}).values()
                       if p != person and not is_withheld(tree.row(p) or {})}

    def shown(b: str) -> int:
        return sum(1 for k in tree.children.get(person, set()) & tree.children.get(b, set())
                   if not is_withheld(tree.row(k) or {}))

    return max(sorted(candidates), key=shown) if candidates else None


def _descendants(tree: _Tree, pid: str, shared: bool) -> Set[str]:
    """Distinct recorded descendants a chart could draw: no withheld person, and nobody below one."""
    seen: Set[str] = set()
    stack = [pid]
    while stack:
        p = stack.pop()
        for kid in tree.children.get(p, set()):
            if kid in seen or kid == pid or is_withheld(tree.row(kid) or {}):
                continue
            seen.add(kid)
            stack.append(kid)
    return seen
