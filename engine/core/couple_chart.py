"""Couple chart: both partners' ancestor lines around one union, with the children of that union.

`build_couple_chart` reads the synchronized database and returns a `CoupleChart`. It applies the publication
privacy rule (`publication_privacy`), so a withheld person keeps only a position and a label. `render_couple_chart`
lays the chart out as a poster or a two-page book spread and writes HTML or PDF (see couple_layout and
couple_render).

Numbers. When the couple are a father and mother in the workspace's ancestor numbering (K/Sosa/Ahnentafel 2m and
2m+1), every card shows the book's number, so a reader can look it up in the book's register. Otherwise the chart
numbers positions from the couple's children (1): the left partner is 2, the right partner 3, a person n has
parents 2n and 2n+1, and the numbers carry a different prefix.

A person reached on several paths (a shared ancestor or pedigree collapse) is drawn in full at the lowest number.
Other paths end in a repeat card naming that number.

Audience. A private draft (the default) follows the book: a withheld person keeps their position with a "living" or
"protected" label and nothing else. A shared rendition leaves no trace of withheld people: their cards and the
branches above them are omitted, unknown-parent slots are not drawn (so a gap looks the same whatever its cause),
continuation counts skip withheld branches, and other unions show the spouse without a child count. A couple with
a withheld partner has no shared rendition.
"""
from __future__ import annotations

import datetime
import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .publication_privacy import is_restricted, is_withheld, restricted_events
from .year_text import life_years, written_year

SUPPORTED_LAYOUTS = ("poster", "spread", "a3", "a2", "a1", "a0")
AUDIENCES = ("private", "shared")
# Bump when a report key changes meaning or disappears; callers check it.
REPORT_VERSION = 1

CHART_STRINGS: Dict[str, Dict[str, str]] = {
    "cs": {
        "kicker": "Předkové manželského páru",
        "title_pair": "{a} a {b}",
        "children": "Děti uvedené na tomto listu",
        "union": "sňatek {year}",
        "father_unknown": "otec neznámý",
        "mother_unknown": "matka neznámá",
        "father_unnamed": "otec neuveden",
        "mother_unnamed": "matka neuvedena",
        "chart_prefix": "č.",
        "also_married": "také × {name}",
        "other_parent_unrecorded": "druhý rodič nezaznamenán",
        "child_1": "{n} dítě", "child_2": "{n} děti", "child_5": "{n} dětí",
        "more": "+{n} dál",
        "repeat": "= {ref}",
        "repeat_other_page": "= {ref}, druhá strana",
        "generations": "{n} generací předků",
        "generations_of": "{n} z {total} zaznamenaných generací předků",
        "numbers_book": "Čísla {prefix} odpovídají vývodu v knize.",
        "numbers_chart": "Čísla počítají od dětí páru (1): otec dítěte 2, matka 3, rodiče osoby n jsou 2n a 2n+1.",
        "continued": "Linie se značkou +N pokračují za okraj listu: {refs}.",
        "repeat_note": "Osoba, ke které vede více linií, je zakreslena jednou; ostatní místa odkazují na její číslo.",
        "privacy": "Žijící a chráněné osoby jsou zakresleny bez jmen a dat.",
        "legend_doc": "doloženo", "legend_prob": "pravděpodobné", "legend_fam": "rodinná paměť",
        "legend_unverified": "neověřeno", "legend_repeat": "opakovaná osoba", "legend_unknown": "neznámý rodič",
        "legend_unnamed": "rodič v zápisu neuveden", "legend_withheld": "údaje neuvedeny",
        "legend_uncertain": "nejisté rodičovství",
        "side_left": "levá strana", "side_right": "pravá strana",
    },
    "fr": {
        "kicker": "Ascendance d\u2019un couple",
        "title_pair": "{a} et {b}",
        "children": "Enfants nommés sur ce tableau",
        "union": "mariage {year}",
        "father_unknown": "père inconnu",
        "mother_unknown": "mère inconnue",
        "father_unnamed": "père non nommé",
        "mother_unnamed": "mère non nommée",
        "chart_prefix": "n°",
        "also_married": "aussi × {name}",
        "other_parent_unrecorded": "autre parent non relevé",
        "child_1": "{n} enfant", "child_2": "{n} enfants", "child_5": "{n} enfants",
        "more": "+{n} au-delà",
        "repeat": "= {ref}",
        "repeat_other_page": "= {ref}, page en regard",
        "generations": "{n} générations d\u2019ancêtres",
        "generations_of": "{n} sur {total} générations d\u2019ancêtres relevées",
        "numbers_book": "Les numéros {prefix} renvoient à la table d\u2019ascendance du livre.",
        "numbers_chart": "Numéros comptés depuis les enfants du couple (1)\u00a0: père 2, mère 3, parents de n en 2n et 2n+1.",
        "continued": "Les lignes marquées +N continuent au-delà de la feuille\u00a0: {refs}.",
        "repeat_note": "Une personne atteinte par plusieurs lignes est dessinée une fois\u00a0; les autres places renvoient à son numéro.",
        "privacy": "Les personnes vivantes ou protégées figurent sans nom ni date.",
        "legend_doc": "documenté", "legend_prob": "probable", "legend_fam": "mémoire familiale",
        "legend_unverified": "à vérifier", "legend_repeat": "personne répétée", "legend_unknown": "parent inconnu",
        "legend_unnamed": "parent non nommé dans l\u2019acte", "legend_withheld": "données omises",
        "legend_uncertain": "filiation incertaine",
        "side_left": "page de gauche", "side_right": "page de droite",
    },
    "en": {
        "kicker": "A couple\u2019s ancestors",
        "title_pair": "{a} and {b}",
        "children": "Children named on this chart",
        "union": "married {year}",
        "father_unknown": "father unknown",
        "mother_unknown": "mother unknown",
        "father_unnamed": "father not named",
        "mother_unnamed": "mother not named",
        "chart_prefix": "no.",
        "also_married": "also × {name}",
        "other_parent_unrecorded": "other parent unrecorded",
        "child_1": "{n} child", "child_2": "{n} children", "child_5": "{n} children",
        "more": "+{n} beyond",
        "repeat": "= {ref}",
        "repeat_other_page": "= {ref}, facing page",
        "generations": "{n} generations of ancestors",
        "generations_of": "{n} of {total} recorded generations of ancestors",
        "numbers_book": "{prefix} numbers match the book\u2019s ancestor register.",
        "numbers_chart": "Numbers count from the couple\u2019s children (1): father 2, mother 3, and the parents of n are 2n and 2n+1.",
        "continued": "Lines marked +N continue beyond this sheet: {refs}.",
        "repeat_note": "A person reached on several lines is drawn once; the other places refer to their number.",
        "privacy": "Living and protected people appear without names or dates.",
        "legend_doc": "documented", "legend_prob": "probable", "legend_fam": "family memory",
        "legend_unverified": "unverified", "legend_repeat": "repeated person", "legend_unknown": "unknown parent",
        "legend_unnamed": "parent not named in the record", "legend_withheld": "details withheld",
        "legend_uncertain": "uncertain parentage",
        "side_left": "left page", "side_right": "right page",
    },
}

_EVIDENCE = {"doc": "doc", "prob": "prob", "fam": "fam"}
_MAX_DEPTH = 40


class ChartDoesNotFit(ValueError):
    """The requested chart cannot be laid out at a legible size."""


def chart_strings(locale: str) -> Dict[str, str]:
    loc = (locale or "en").lower().split("-")[0]
    return CHART_STRINGS.get(loc, CHART_STRINGS["en"])


def generations_label(n: int, locale: str, of: Optional[str] = None) -> str:
    """"{n} generations" with the right singular and plural forms; with `of="ancestors"`, "{n} generations of
    ancestors"."""
    loc = (locale or "en").lower().split("-")[0]
    if loc == "cs":
        text = f"{n} generace" if 1 <= n <= 4 else f"{n} generací"
        return text + (" předků" if of == "ancestors" else "")
    if loc == "fr":
        text = f"{n} génération" if n == 1 else f"{n} générations"
        return text + (" d\u2019ancêtres" if of == "ancestors" else "")
    text = f"{n} generation" if n == 1 else f"{n} generations"
    return text + (" of ancestors" if of == "ancestors" else "")


def children_label(n: int, locale: str) -> str:
    s = chart_strings(locale)
    key = "child_1" if n == 1 else ("child_2" if 2 <= n <= 4 else "child_5")
    return s[key].format(n=n)


@dataclass
class Card:
    """One box on the chart. `pos` is the chart position (children 1, partners 2 and 3); `number` is what prints."""

    kind: str                      # partner | person | withheld | repeat | unknown | unnamed | child
    side: str                      # "a" (left), "b" (right) or "" for children
    gen: int                       # 0 partners and children, 1 parents, 2 grandparents ...
    pos: int = 0
    number: Optional[int] = None
    name: str = ""
    years: str = ""
    place: str = ""
    evidence: str = "unverified"
    person_id: Optional[str] = None
    repeat_of: Optional[int] = None
    paths: int = 1
    more: int = 0
    known_ancestors: int = 0
    uncertain_link: bool = False
    role: str = ""                 # father | mother, for ancestor cards


@dataclass
class CoupleChart:
    locale: str
    prefix: str
    numbering: str                 # book | chart
    title: str
    partner_a: Card
    partner_b: Card
    ancestors: List[Card]
    children: List[Card]
    children_withheld: Dict[str, int]
    other_unions: Dict[str, List[Tuple[str, Optional[int], int]]]
    union_year: Optional[int]
    union_place: str
    generations: int
    recorded_generations: Dict[str, int]
    privacy: Dict[str, int]
    warnings: List[str] = field(default_factory=list)
    project_name: str = ""
    audience: str = "private"
    # Withheld people the chart met ({id, full_name}); used only for the clearance check, never printed.
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)
    # The left and right partners' person ids, never printed (a withheld partner's card has no person_id).
    partner_ids: Tuple[str, str] = field(default=("", ""), repr=False)
    # Living people the chart may name (`name_living`), and those among the partners' other spouses.
    name_living: bool = False
    living: Set[str] = field(default_factory=set, repr=False)
    living_spouses: Set[str] = field(default_factory=set, repr=False)

    def cards(self) -> List[Card]:
        return [self.partner_a, self.partner_b] + self.ancestors + self.children

    @property
    def continued(self) -> List[Dict[str, Any]]:
        return [{"number": c.number, "name": c.name, "more": c.more} for c in self.ancestors if c.more]

    def limited(self, generations: int) -> "CoupleChart":
        """The same chart cut to `generations` ancestor generations per side, with continuations at the new edge."""
        cards = []
        for c in self.ancestors:
            if c.gen > generations:
                continue
            more = c.known_ancestors if c.gen == generations and c.kind in ("person", "withheld") else 0
            cards.append(replace(c, more=more))
        return replace(self, ancestors=cards, generations=min(generations, self.generations))


_BIRTH_EVENTS = frozenset({"birth", "baptism", "christening"})
_DEATH_EVENTS = frozenset({"death", "burial"})


def _hidden_events(p: Dict[str, Any]) -> Tuple[bool, bool]:
    """(birth hidden, death hidden) for events the source restricted. Such an event reads as unknown."""
    kinds = restricted_events(p)
    return bool(kinds & _BIRTH_EVENTS), bool(kinds & _DEATH_EVENTS)


def _years(p: Dict[str, Any], t: Dict[str, str]) -> str:
    """The recorded years. The earliest possible birth is not among them: in print it reads as the year of birth."""
    no_birth, no_death = _hidden_events(p)
    birth, death = ((p.get(f"{k}_year"), p.get(f"{k}_precision"), p.get(f"{k}_year_end")) for k in ("birth", "death"))
    return life_years(None if no_birth else birth, None if no_death else death, t.get("locale"), t["born"], t["died"])


class _Tree:
    """Relationships and person rows, read once. With `name_living` a living person's row reads as publishable, and
    `living` keeps their id; a restriction still withholds them."""

    def __init__(self, con: sqlite3.Connection, name_living: bool = False):
        self.con, self.name_living = con, name_living
        self.living: Set[str] = set()
        self.parents: Dict[str, Dict[str, str]] = defaultdict(dict)
        self.children: Dict[str, Set[str]] = defaultdict(set)
        self.partners: Dict[str, Set[str]] = defaultdict(set)
        rel_ids: Dict[Tuple[str, str], str] = {}
        for rid, kind, frm, to, role in con.execute(
                "SELECT id, kind, from_person_id, to_person_id, role FROM relationships WHERE status = 'accepted'"):
            if kind == "parent_child":
                slot = role if role in ("father", "mother") else ("father" if "father" not in self.parents[to]
                                                                  else "mother")
                self.parents[to].setdefault(slot, frm)
                self.children[frm].add(to)
                rel_ids[(frm, to)] = rid
            elif kind in ("couple", "spouse"):
                self.partners[frm].add(to)
                self.partners[to].add(frm)
        confs: Dict[str, Set[str]] = defaultdict(set)
        for rid, conf in con.execute("SELECT relationship_id, confidence FROM relationship_evidence"):
            confs[rid].add(conf or "unk")
        # Uncertain parentage is a researcher's claim: the best evidence is probable or family memory. An
        # unverified import (mh) or missing evidence makes no claim either way.
        rank = {"doc": 0, "prob": 1, "fam": 2}
        self.uncertain = {pair for pair, rid in rel_ids.items()
                          if confs.get(rid) and min(rank.get(c, 9) for c in confs[rid]) in (1, 2)}
        self._rows: Dict[str, Optional[Dict[str, Any]]] = {}

    def row(self, pid: Optional[str]) -> Optional[Dict[str, Any]]:
        if not pid:
            return None
        if pid not in self._rows:
            cur = self.con.execute("""
                SELECT p.id, p.full_name, p.given_name, p.surname, p.sex, p.privacy, p.extra_json,
                       pc.is_living, pc.derived_status, pc.primary_kekule, pc.birth_year, pc.death_year,
                       pc.birth_precision, pc.birth_year_end, pc.death_precision, pc.death_year_end,
                       pc.est_birth_min, bp.name AS birth_place, dp.name AS death_place
                FROM persons p JOIN person_computed pc ON pc.person_id = p.id
                LEFT JOIN places bp ON bp.id = pc.birth_place_id
                LEFT JOIN places dp ON dp.id = pc.death_place_id
                WHERE p.id = ?""", (pid,))
            cols = [d[0] for d in cur.description]
            r = cur.fetchone()
            row = dict(zip(cols, tuple(r))) if r else None
            if self.name_living and row is not None and row["is_living"]:
                row["is_living"] = 0
                if not is_restricted(row):
                    self.living.add(pid)
            self._rows[pid] = row
        return self._rows[pid]

    def ancestors(self, pid: str, skip_withheld: bool = False) -> Set[str]:
        """Distinct recorded ancestors. With `skip_withheld` (shared renditions), a restricted person and everyone
        above them are left out, and a living person is passed through without being counted."""
        seen: Set[str] = set()
        frontier = [pid]
        for _ in range(_MAX_DEPTH):
            nxt = []
            for p in frontier:
                for parent in self.parents.get(p, {}).values():
                    prow = self.row(parent) or {}
                    if skip_withheld and is_restricted(prow):
                        continue
                    if parent not in seen:
                        seen.add(parent)
                        nxt.append(parent)
            if not nxt:
                break
            frontier = nxt
        if skip_withheld:
            seen = {p for p in seen if not is_withheld(self.row(p) or {})}
        return seen

    def depth(self, pid: str, skip_withheld: bool = False) -> int:
        """Generations of recorded ancestors. With `skip_withheld`, restricted branches are left out and a generation
        counts only when it holds someone publishable, so living people at the top add no depth."""
        level, deepest, frontier, seen = 0, 0, {pid}, {pid}
        while frontier and level < _MAX_DEPTH:
            frontier = {q for p in frontier for q in self.parents.get(p, {}).values() if q not in seen
                        and not (skip_withheld and is_restricted(self.row(q) or {}))}
            seen |= frontier
            if frontier:
                level += 1
                if not skip_withheld or any(not is_withheld(self.row(q) or {}) for q in frontier):
                    deepest = level
        return deepest


def _ancestor_depth(con: sqlite3.Connection, pid: str, limit: int = _MAX_DEPTH) -> int:
    """Generations of recorded ancestors above `pid` (used by tests to pick a deep line)."""
    return min(_Tree(con).depth(pid), limit)


def _choose_partner(tree: _Tree, a: str) -> Optional[str]:
    """The recorded partner sharing the most publishable children with `a`. Withheld children neither count nor
    make someone a candidate, so the choice does not depend on hidden people."""
    public = {c for c in tree.children.get(a, ()) if not is_withheld(tree.row(c) or {})}
    candidates = set(tree.partners.get(a, ()))
    for child in public:
        candidates |= {p for p in tree.parents.get(child, {}).values() if p != a}

    def shared(b: str) -> int:
        return len(public & tree.children.get(b, set()))

    return max(sorted(candidates), key=shared) if candidates else None


# Roles of the two people marrying, as book_coverage reads weddings. Witnesses and parents at someone else's
# wedding are not that wedding's couple.
_MARRYING_ROLES = "('bride', 'groom', 'principal')"


def _union(con: sqlite3.Connection, a: str, b: str, locale: Optional[str] = None) -> Tuple[Optional[int], str]:
    """Year and place of the marriage of `a` and `b`. A spouse whose source restricts marriage events (GEDCOM
    RESN on MARR) makes it read as unknown, with no year or place."""
    for pid in (a, b):
        row = con.execute("SELECT extra_json FROM persons WHERE id = ?", (pid,)).fetchone()
        if row and "marriage" in restricted_events({"extra_json": row[0]}):
            return None, ""
    row = con.execute("""
        SELECT e.year, pl.name, e.precision, e.year_end FROM events e
        JOIN event_participants x ON x.event_id = e.id AND x.person_id = ? AND x.role IN {roles}
        JOIN event_participants y ON y.event_id = e.id AND y.person_id = ? AND y.role IN {roles}
        LEFT JOIN places pl ON pl.id = e.place_id
        WHERE e.kind = 'marriage' AND e.status = 'accepted' ORDER BY e.year LIMIT 1""".format(roles=_MARRYING_ROLES),
                      (a, b)).fetchone()
    return (written_year(row[0], row[2], row[3], locale), row[1] or "") if row else (None, "")


def _unnamed_visible(row: Dict[str, Any], role: str, today: int) -> Optional[bool]:
    """None when the person carries no unnamed-parent flag for `role`, else whether the flag may be shown."""
    try:
        flags = json.loads(row.get("extra_json") or "{}").get("unnamed_parents") or {}
    except ValueError:
        return None
    flag = flags.get(role)
    if not isinstance(flag, dict):
        return None
    if flag.get("public") is True:
        return True
    if row.get("is_living"):
        return False
    born = None if _hidden_events(row)[0] else row.get("birth_year")   # a restricted birth reads as unknown
    if born:
        return int(born) <= today - 100
    return int(row.get("primary_kekule") or 0) >= 16


def _parent_path(tree: _Tree, start: str, goal: str) -> Optional[List[str]]:
    """The recorded parentage from `start` up to `goal` ([start, ..., goal]), or None when `goal` is not an ancestor
    of `start` (or `start` itself). A repeat whose person lies below the place it repeats at closes a cycle."""
    if start == goal:
        return [start]
    came: Dict[str, str] = {start: ""}
    frontier = [start]
    for _ in range(_MAX_DEPTH):
        nxt = []
        for p in frontier:
            for q in tree.parents.get(p, {}).values():
                if q in came:
                    continue
                came[q] = p
                if q == goal:
                    path = [q]
                    while came[path[-1]]:
                        path.append(came[path[-1]])
                    return path[::-1]
                nxt.append(q)
        if not nxt:
            break
        frontier = nxt
    return None


def walk_ancestors(tree: _Tree, seeds: Sequence[Tuple[int, str, str]], generations: int, shared: bool, number,
                   person_card, count, privacy: Dict[str, int], t: Dict[str, str], s: Dict[str, str], today: int,
                   drawn: Optional[Dict[str, Card]] = None) -> Tuple[List[Card], Dict[str, int], List[List[str]]]:
    """Ancestor cards above `seeds` [(position, person, side)], up to `generations` above each seed, breadth first
    by position so the lowest number of a repeated person is drawn in full and other paths hold a repeat card.

    A seed with side "" (one focus person) gives its father's line side "a" and its mother's side "b". `drawn` maps
    people already drawn (the focus) to their cards, so a path back to them is a repeat. A parent who is already on
    the path below (a person recorded as their own ancestor) is a cycle: it ends there with a repeat card and is
    listed, from the earlier place upward, as person ids. Returns (cards, paths per person, cycles)."""
    ancestors: List[Card] = []
    first_pos: Dict[str, int] = {}
    paths: Dict[str, int] = defaultdict(int)
    cycles: List[List[str]] = []
    queue: List[Tuple[int, str, str, int]] = []   # (pos, person, side, gen)
    for pos, pid, side in seeds:
        first_pos[pid] = pos
        paths[pid] += 1
        queue.append((pos, pid, side, 0))
    full_cards: Dict[str, Card] = dict(drawn or {})
    head = 0
    while head < len(queue):
        pos, pid, side, gen = queue[head]
        head += 1
        if gen >= generations:
            continue
        row = tree.row(pid)
        known = tree.parents.get(pid, {})
        for offset, role in ((0, "father"), (1, "mother")):
            ppos, parent = 2 * pos + offset, known.get(role)
            pside = side or ("a" if role == "father" else "b")
            if parent is None:
                visible = _unnamed_visible(row, role, today) if row else None
                if shared and not visible:
                    if visible is False:
                        privacy["unnamed_parents_hidden"] += 1
                    if known:
                        # Same blank slot as a living or restricted parent, so the reader cannot tell them apart.
                        ancestors.append(Card(kind="blank", side=pside, gen=gen + 1, pos=ppos, role=role,
                                              evidence="none"))
                    continue
                if visible:
                    ancestors.append(Card(kind="unnamed", side=pside, gen=gen + 1, pos=ppos, number=number(ppos),
                                          name=s[f"{role}_unnamed"], role=role, evidence="none"))
                    continue
                if visible is False:
                    privacy["unnamed_parents_hidden"] += 1
                if known:
                    ancestors.append(Card(kind="unknown", side=pside, gen=gen + 1, pos=ppos, number=number(ppos),
                                          name=s[f"{role}_unknown"], role=role, evidence="none"))
                continue
            prow = tree.row(parent)
            blank = False
            if shared and is_withheld(prow):
                count(prow)
                if is_restricted(prow):
                    # A blank slot like an unknown parent's; the restricted person's ancestors are left out.
                    ancestors.append(Card(kind="blank", side=pside, gen=gen + 1, pos=ppos, role=role,
                                          evidence="none"))
                    continue
                blank = True   # a living person's slot looks unknown; their ancestors stay
            paths[parent] += 1
            if parent in first_pos:
                cycle = _parent_path(tree, parent, pid)
                if cycle is not None:
                    cycle.append(parent)
                    if cycle not in cycles:
                        cycles.append(cycle)
            if blank:
                ancestors.append(Card(kind="blank", side=pside, gen=gen + 1, pos=ppos, role=role, evidence="none"))
                if parent not in first_pos:
                    first_pos[parent] = ppos
                    queue.append((ppos, parent, pside, gen + 1))
                continue
            if parent in first_pos:
                ref = full_cards.get(parent)
                card = Card(kind="repeat", side=pside, gen=gen + 1, pos=ppos, number=number(ppos), role=role,
                            repeat_of=number(first_pos[parent]),
                            name=ref.name if ref else (t["living_person"] if prow["is_living"] else
                                                       t.get("restricted_person", "")),
                            evidence="repeat",
                            uncertain_link=(parent, pid) in tree.uncertain)
                ancestors.append(card)
                continue
            first_pos[parent] = ppos
            card = person_card(prow, "person", pside, gen + 1, ppos)
            card.role = role
            card.uncertain_link = (parent, pid) in tree.uncertain
            ancestors.append(card)
            full_cards[parent] = card
            queue.append((ppos, parent, pside, gen + 1))
    at_pos = {q: p for p, q in first_pos.items()}
    for card in ancestors:
        if card.kind in ("person", "withheld"):
            pid = at_pos.get(card.pos)
            if pid:
                card.paths = paths[pid]
                card.known_ancestors = len(tree.ancestors(pid, skip_withheld=shared))
                if card.gen == generations:
                    card.more = card.known_ancestors
    return ancestors, paths, cycles


def build_couple_chart(con: sqlite3.Connection, partner_a: str, partner_b: Optional[str] = None,
                       generations: int = 6, locale: Optional[str] = None, audience: str = "private",
                       name_living: bool = False) -> CoupleChart:
    """Select the couple, their ancestors up to `generations` per side, and the children of their union."""
    if name_living and audience == "shared":
        raise ValueError("A shared chart never names living people.")
    if generations < 1:
        raise ValueError("generations must be at least 1")
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    shared = audience == "shared"
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, s = strings_for(loc), chart_strings(loc)
    tree = _Tree(con, name_living)
    if tree.row(partner_a) is None:
        raise ValueError(f"Unknown person {partner_a!r}")
    if partner_b is None:
        partner_b = _choose_partner(tree, partner_a)
        if partner_b is None:
            raise ValueError(f"{partner_a} has no recorded partner. Pass the partner explicitly.")
    elif tree.row(partner_b) is None:
        raise ValueError(f"Unknown person {partner_b!r}")
    rows = {"a": tree.row(partner_a), "b": tree.row(partner_b)}
    if shared and any(is_withheld(r) for r in rows.values()):
        raise ValueError("A partner is withheld (living or restricted), so this couple has no shared chart.")

    # Left partner: the even book number, else the man of a man-and-woman couple, else as given.
    ka, kb = rows["a"]["primary_kekule"], rows["b"]["primary_kekule"]
    book_pair = ka is not None and kb is not None and {ka, kb} == {ka - ka % 2, ka - ka % 2 + 1}
    swap = (ka % 2 == 1) if book_pair else (rows["a"]["sex"] == "F" and rows["b"]["sex"] == "M")
    if swap:
        partner_a, partner_b = partner_b, partner_a
        rows = {"a": rows["b"], "b": rows["a"]}
    m = min(ka, kb) // 2 if book_pair else 0
    prefix = t["ancestor_prefix"] if book_pair else s["chart_prefix"]

    def number(pos: int) -> int:
        if not book_pair:
            return pos
        top = 1 << (pos.bit_length() - 1)
        return m * top + (pos - top)

    privacy = {"withheld": 0, "restricted": 0, "living": 0, "unnamed_parents_hidden": 0}
    counted: Set[str] = set()
    today = datetime.date.today().year

    withheld_people: List[Dict[str, Any]] = []

    def count(row: Dict[str, Any]) -> None:
        if row["id"] in counted or not is_withheld(row):
            return
        counted.add(row["id"])
        withheld_people.append({"id": row["id"], "full_name": row["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(row) else "living"] += 1

    def person_card(row: Dict[str, Any], kind: str, side: str, gen: int, pos: int) -> Card:
        card = Card(kind=kind, side=side, gen=gen, pos=pos, number=number(pos) if pos else None)
        if is_withheld(row):
            count(row)
            card.kind = "withheld"
            card.name = t["living_person"] if row["is_living"] else t.get("restricted_person", t["living_privacy"])
            card.evidence = "withheld"
            return card
        card.person_id = row["id"]
        card.name = _print_name(row["full_name"]) or t["unknown_name"]
        card.years = _years(row, t)
        no_birth, no_death = _hidden_events(row)
        card.place = str((None if no_birth else row["birth_place"]) or (None if no_death else row["death_place"])
                         or "")
        card.evidence = _EVIDENCE.get(row["derived_status"] or "", "unverified")
        return card

    partner_cards = {}
    for side, pos in (("a", 2), ("b", 3)):
        partner_cards[side] = person_card(rows[side], "partner", side, 0, pos)
    warnings: List[str] = []
    if any(is_withheld(r) for r in rows.values()):
        warnings.append("A partner is withheld (living or restricted); the chart shows their place without "
                        "name or dates.")

    ancestors, paths, _ = walk_ancestors(
        tree, [(2, partner_a, "a"), (3, partner_b, "b")], generations, shared, number, person_card, count, privacy,
        t, s, today)
    for side, pid in (("a", partner_a), ("b", partner_b)):
        partner_cards[side].paths = paths[pid]

    # Children of this union, and the partners' other unions.
    union_kids = tree.children.get(partner_a, set()) & tree.children.get(partner_b, set())
    kid_rows = sorted((tree.row(k) for k in union_kids),
                      key=lambda r: ((None if _hidden_events(r)[0] else r["birth_year"]) or 9999,
                                     str(r["full_name"] or "")))   # a restricted birth sorts as unknown
    children, kids_withheld = [], {"living": 0, "restricted": 0}
    for r in kid_rows:
        if is_withheld(r):
            count(r)
            kids_withheld["living" if r["is_living"] else "restricted"] += 1
            continue
        children.append(person_card(r, "child", "", 0, 0))
    other_unions: Dict[str, List[Tuple[str, Optional[int], int]]] = {"a": [], "b": []}
    living_spouses: Set[str] = set()
    for side, pid, other in (("a", partner_a, partner_b), ("b", partner_b, partner_a)):
        groups: Dict[Optional[str], int] = defaultdict(int)
        for kid in tree.children.get(pid, set()) - union_kids:
            if is_withheld(tree.row(kid) or {}):
                continue   # never counted, and never the reason a union is listed
            co = [p for p in tree.parents.get(kid, {}).values() if p != pid]
            groups[co[0] if co else None] += 1
        for partner in tree.partners.get(pid, set()) - {other}:
            groups.setdefault(partner, 0)
        entries = []
        for partner, n in groups.items():
            prow = tree.row(partner)
            if shared:
                if prow is not None and is_withheld(prow):
                    count(prow)
                # Only a public spouse, and no count that could include a withheld child.
                if prow is not None and not is_withheld(prow):
                    entries.append((_print_name(prow["full_name"]) or t["unknown_name"],
                                    _union(con, pid, partner, loc)[0], 0))
                continue
            if prow is None:
                entries.append((s["other_parent_unrecorded"], None, n))
                continue
            count(prow)
            living_spouses |= {prow["id"]} & tree.living
            hidden = is_withheld(prow) or is_withheld(rows[side])
            label = (t["living_person"] if prow["is_living"] else t.get("restricted_person", "")) \
                if is_withheld(prow) else (_print_name(prow["full_name"]) or t["unknown_name"])
            # A marriage date belongs to both spouses, so it is left out when either is withheld.
            entries.append((label, None if hidden else _union(con, pid, partner, loc)[0], n))
        other_unions[side] = sorted(entries, key=lambda e: (e[1] or 9999, e[0]))

    union_year, union_place = _union(con, partner_a, partner_b, loc)
    if any(is_withheld(r) for r in rows.values()):
        union_year, union_place = None, ""
        title = str(cfg.get("name") or "")
    else:
        title = s["title_pair"].format(a=partner_cards["a"].name, b=partner_cards["b"].name)

    return CoupleChart(
        locale=loc, prefix=prefix, numbering="book" if book_pair else "chart", title=title,
        partner_a=partner_cards["a"], partner_b=partner_cards["b"], ancestors=ancestors, children=children,
        children_withheld=kids_withheld, other_unions=other_unions, union_year=union_year,
        union_place=union_place, generations=generations,
        recorded_generations={"a": tree.depth(partner_a, shared), "b": tree.depth(partner_b, shared)},
        privacy=privacy, warnings=warnings, project_name=str(cfg.get("name") or ""), audience=audience,
        withheld_people=withheld_people, partner_ids=(partner_a, partner_b), name_living=name_living,
        living=tree.living, living_spouses=living_spouses,
    )


def render_couple_chart(con: sqlite3.Connection, workspace_root: Any, out_path: str, partner_a: str,
                        partner_b: Optional[str] = None, layout: str = "poster", generations: Optional[int] = None,
                        theme: Optional[str] = None, locale: Optional[str] = None,
                        audience: str = "private", name_living: bool = False) -> Dict[str, Any]:
    """Build, lay out and write a couple chart. `out_path` ending in .pdf renders through WeasyPrint; anything
    else writes the HTML only. Returns a report for the author; an unsupported layout is reported, not raised."""
    report: Dict[str, Any] = {"report_version": REPORT_VERSION, "layout": layout, "unsupported": None, "path": None,
                              "warnings": []}
    if layout not in SUPPORTED_LAYOUTS:
        report["unsupported"] = (f"The {layout!r} chart layout is not available yet. "
                                 f"Supported couple chart layouts: {', '.join(SUPPORTED_LAYOUTS)}.")
        return report
    from .couple_layout import layout_chart
    from .couple_render import write_chart

    requested = generations or {"spread": 4, "a1": 7, "a0": 7}.get(layout, 6)
    chart = build_couple_chart(con, partner_a, partner_b, generations=requested, locale=locale, audience=audience,
                               name_living=name_living)
    sheet = layout_chart(chart, layout, theme=theme, auto=generations is None)
    shown = sheet.chart
    check = None
    if audience == "shared":
        check = _clearance(shown, loc_strings=(strings_for(shown.locale), chart_strings(shown.locale)))
    paths = write_chart(sheet, out_path, theme=theme, check=check)
    report.update({
        "path": paths["pdf"] or paths["html"],
        "html_path": paths["html"],
        "pdf_path": paths["pdf"],
        "generations": sheet.generations,
        "requested_generations": requested,
        "spacing": sheet.spacing,
        "recorded_generations": shown.recorded_generations,
        "numbering": shown.numbering,
        "audience": shown.audience,
        "clearance": [] if audience == "shared" else None,
        "people_shown": sum(1 for c in shown.cards() if c.kind in ("partner", "person", "child")
                            and c.person_id),
        "continued": shown.continued,
        "withheld": shown.privacy["withheld"],
        "privacy": dict(shown.privacy),
        "warnings": shown.warnings + sheet.warnings,
        "min_pt": sheet.min_pt,
        "print": {"trim_mm": list(sheet.trim_mm), "bleed_mm": sheet.bleed_mm, "pages": len(sheet.pages),
                  "pdf": paths["pdf"]},
    })
    if name_living:
        report_living(report, living_shown(shown, shown.cards()) | shown.living_spouses)
    return report


def living_shown(chart: Any, cards: Iterable[Any]) -> Set[str]:
    """The living people among `cards` whom a `name_living` chart names."""
    return {c.person_id for c in cards if c is not None and c.person_id} & chart.living


def report_living(report: Dict[str, Any], people: Set[str]) -> None:
    report["living_named"] = n = len(people)
    if n:
        report["warnings"] = [*report["warnings"], f"The sheet names {n} living {'person' if n == 1 else 'people'}. "
                                                   "Share it with the family only."]


def privacy_notes(locale: str, withheld: bool, name_living: bool, living: bool) -> List[str]:
    """What the footer of a private chart says about people without a name and about living people with one."""
    from .branch_chart import strings as branch_strings

    t = branch_strings(locale)
    notes = [t["protected"] if name_living else chart_strings(locale)["privacy"]] if withheld else []
    return notes + ([t["living"]] if living else [])


def _clearance(chart: CoupleChart, loc_strings):
    """A check for the shared HTML: raise SharedEditionBlocked before anything is written if a withheld person's
    name, anchor or a proof-only label is in it."""
    from .publication_privacy import SharedEditionBlocked, clearance_problems

    t, s = loc_strings
    published = {c.name for c in chart.cards() if c.person_id}
    labels = [t["living_person"], t.get("restricted_person", ""), s["legend_withheld"], s["privacy"]]

    def check(markup: str) -> None:
        problems = clearance_problems(markup, chart.withheld_people, published, labels)
        if problems:
            raise SharedEditionBlocked(problems)

    return check


def iter_text(chart: CoupleChart) -> Iterable[str]:
    """Every string the chart can print, for privacy checks."""
    for c in chart.cards():
        yield from (c.name, c.years, c.place)
