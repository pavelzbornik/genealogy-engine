"""One person's ancestors, for the winged and horizontal kinds of the chart catalogue (bowtie, family bowtie and
pedigree).

`build_ancestry` reads the synchronized database and returns an `AncestorChart`: the focus person's card and their
ancestors by position, the father's line on side "a" and the mother's on side "b". It uses the couple chart's walk
(`couple_chart.walk_ancestors`), so repeats, unknown and unnamed parents, privacy and cycles follow the same rules:

* Positions count from the focus (1): father 2, mother 3, the parents of n are 2n and 2n+1. When the focus person
  has a number in the workspace's ancestor numbering, cards carry the book's numbers (K, Sosa or Ahnentafel);
  otherwise the chart's own numbers with a different prefix.
* A person reached on several lines is drawn in full at the lowest number; other places hold a repeat card. A
  person recorded as their own ancestor ends at the second visit and is listed in `cycles`.
* A private draft keeps a withheld person's place with a label. A shared rendition leaves a blank slot, the same as
  an unknown parent's; a restricted person's ancestors are left out and a living person's ancestors stay. A focus
  person who is withheld has no shared rendition. Restricted events read as unknown in both audiences.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Set

from .ancestry_visibility import hidden_events
from .book_model import LOCALE_STRINGS, _load_project_config, _print_name, strings_for
from .couple_chart import (_EVIDENCE, AUDIENCES, Card, _Tree, _years, chart_strings,
                           walk_ancestors)
from .publication_privacy import is_restricted, is_withheld

# Ancestor generations selected when the caller leaves the depth to the layout.
MAX_SELECTED = 10


@dataclass
class AncestorChart:
    locale: str
    prefix: str
    numbering: str                  # book | chart
    title: str                      # the focus person's name, or the project name for a withheld focus
    focus: Card
    ancestors: List[Card]
    generations: int                # ancestor generations selected above the focus
    recorded_generations: int
    privacy: Dict[str, int]
    audience: str = "private"
    project_name: str = ""
    given: str = ""                 # the focus person's first given name, for titles
    surname: str = ""
    line_surnames: Dict[str, str] = field(default_factory=dict)   # "a" father's, "b" mother's, when publishable
    partner_surname: str = ""       # the default partner's, for the plate's surname pair, when publishable
    cycles: List[List[str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    focus_id: str = field(default="", repr=False)
    withheld_people: List[Dict[str, Any]] = field(default_factory=list, repr=False)
    # Set by mark_steps, by chart position. `steps`: how well the link from pos // 2 to pos is known.
    steps: Dict[int, str] = field(default_factory=dict)
    uncertain: Set[int] = field(default_factory=set)
    ends: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    known_people: int = 0
    uncertain_people: int = 0

    @property
    def marked(self) -> bool:
        return bool(self.steps or self.ends)

    def cards(self) -> List[Card]:
        return [self.focus] + self.ancestors

    @property
    def continued(self) -> List[Dict[str, Any]]:
        return [{"number": c.number, "name": c.name, "more": c.more} for c in self.ancestors if c.more]

    def limited(self, generations: int) -> "AncestorChart":
        """The same chart cut to `generations` ancestor generations, with continuations at the new edge."""
        cards = []
        for c in self.ancestors:
            if c.gen > generations:
                continue
            more = c.known_ancestors if c.gen == generations and c.kind in ("person", "withheld") else 0
            cards.append(replace(c, more=more))
        return replace(self, ancestors=cards, generations=min(generations, self.generations))


def build_ancestry(con, person: str, generations: Optional[int] = None, locale: Optional[str] = None,
                   audience: str = "private") -> AncestorChart:
    """Select `person` and their ancestors up to `generations` above them (default: up to MAX_SELECTED, for a layout
    that keeps as many as fit)."""
    if generations is not None and generations < 1:
        raise ValueError("generations must be at least 1")
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {', '.join(AUDIENCES)}")
    shared = audience == "shared"
    cfg = _load_project_config(con)
    loc = (locale or str(cfg.get("locale") or "cs")).lower().split("-")[0]
    loc = loc if loc in LOCALE_STRINGS else "en"
    t, s = strings_for(loc), chart_strings(loc)
    tree = _Tree(con)
    row = tree.row(person)
    if row is None:
        raise ValueError(f"Unknown person {person!r}")
    if shared and is_withheld(row):
        raise ValueError("The focus person is withheld (living or restricted), so this chart has no shared "
                         "rendition.")
    k = row["primary_kekule"]
    book = k is not None and int(k) >= 1
    prefix = t["ancestor_prefix"] if book else s["chart_prefix"]

    def number(pos: int) -> int:
        if not book:
            return pos
        top = 1 << (pos.bit_length() - 1)
        return int(k) * top + (pos - top)

    privacy = {"withheld": 0, "restricted": 0, "living": 0, "unnamed_parents_hidden": 0}
    counted: set = set()
    withheld_people: List[Dict[str, Any]] = []

    def count(r: Dict[str, Any]) -> None:
        if r["id"] in counted or not is_withheld(r):
            return
        counted.add(r["id"])
        withheld_people.append({"id": r["id"], "full_name": r["full_name"]})
        privacy["withheld"] += 1
        privacy["restricted" if is_restricted(r) else "living"] += 1

    def person_card(r: Dict[str, Any], kind: str, side: str, gen: int, pos: int) -> Card:
        card = Card(kind=kind, side=side, gen=gen, pos=pos, number=number(pos) if pos else None)
        if is_withheld(r):
            count(r)
            card.kind = "withheld"
            card.name = t["living_person"] if r["is_living"] else t.get("restricted_person", t["living_privacy"])
            card.evidence = "withheld"
            return card
        card.person_id = r["id"]
        card.name = _print_name(r["full_name"]) or t["unknown_name"]
        card.years = _years(r, t)
        no_birth, no_death = hidden_events(r)
        card.place = str((None if no_birth else r["birth_place"]) or (None if no_death else r["death_place"]) or "")
        card.evidence = _EVIDENCE.get(r["derived_status"] or "", "unverified")
        return card

    focus = person_card(row, "focus", "", 0, 1)
    recorded = tree.depth(person, shared)
    limit = generations if generations is not None else max(1, min(recorded, MAX_SELECTED))
    ancestors, paths, cycles = walk_ancestors(tree, [(1, person, "")], limit, shared, number, person_card, count,
                                              privacy, t, s, datetime.date.today().year, drawn={person: focus})
    focus.paths = paths[person]
    lines: Dict[str, str] = {}
    for side, role in (("a", "father"), ("b", "mother")):
        parent = tree.parents.get(person, {}).get(role)
        prow = tree.row(parent)
        if prow is not None and not is_withheld(prow) and prow["surname"]:
            lines[side] = str(prow["surname"])
    withheld_focus = is_withheld(row)
    partner_surname = ""
    if not withheld_focus:
        from .descendants import choose_partner

        prow = tree.row(choose_partner(tree, person, shared))
        if prow is not None and not is_withheld(prow):
            partner_surname = str(prow["surname"] or "")
    return AncestorChart(
        locale=loc, prefix=prefix, numbering="book" if book else "chart",
        title=str(cfg.get("name") or "") if withheld_focus else focus.name, focus=focus, ancestors=ancestors,
        generations=limit, recorded_generations=recorded, privacy=privacy, audience=audience,
        project_name=str(cfg.get("name") or ""),
        given="" if withheld_focus else str(row["given_name"] or "").split(" ")[0],
        surname="" if withheld_focus else str(row["surname"] or ""), line_surnames=lines,
        partner_surname=partner_surname, cycles=cycles,
        warnings=["The focus person is withheld (living or restricted); the chart shows their place without name "
                  "or dates."] if withheld_focus else [],
        focus_id=person, withheld_people=withheld_people,
    )


def mark_steps(con, chart: AncestorChart, workspace_root: str) -> None:
    """Add to a chart how well each step is known, who stands behind an uncertain one, and why lines end.

    A step that touches a hidden person is `hidden` and claims nothing; so does an adoptive parent's. Ends stand at the
    person when both parents are missing, and at the empty place when one is. A shared chart gets none: a reason at one
    end and none at the next would point to a hidden parent."""
    from .ancestry_query import chart_steps, line_end_reasons

    tree = _Tree(con)
    # Everyone restricted, not only those this chart came across: a route can pass one further back.
    hidden = {pid for pid, privacy, extra in con.execute("SELECT id, privacy, extra_json FROM persons")
              if is_restricted({"privacy": privacy, "extra_json": extra})} if chart.audience == "shared" else ()
    found = chart_steps(con, chart.focus_id, hidden)
    cards = {c.pos: c for c in chart.cards()}
    people = {1: chart.focus_id}

    def named(pos: int) -> bool:   # a hidden person's second place is a repeat card too, so the kind is not enough
        return cards[pos].kind in ("focus", "person", "repeat") and not is_withheld(tree.row(people[pos]))

    for pos in sorted(cards)[1:]:
        child = people.get(pos // 2)
        people[pos] = pid = tree.parents.get(child, {}).get("father" if pos % 2 == 0 else "mother")
        shown = pos // 2 in cards and named(pos) and named(pos // 2)
        chart.steps[pos] = found["links"].get((child, pid), "hidden") if shown else "hidden"
        if named(pos) and pid in found["uncertain"]:
            chart.uncertain.add(pos)
    chart.known_people, chart.uncertain_people = found["ancestors"], len(found["uncertain"])
    if chart.audience == "shared":
        return
    try:
        reasons = line_end_reasons(con, workspace_root)
    except ValueError:   # no root person, so no direct line and no reasons
        reasons = {}
    for pos, card in cards.items():
        if not card.person_id or card.kind == "repeat":
            continue
        missing = [role for role in ("father", "mother") if role not in tree.parents.get(card.person_id, {})]
        slot = pos if len(missing) == 2 else 2 * pos + (missing == ["mother"])
        if missing and (slot == pos or slot in cards and cards[slot].kind in ("unknown", "unnamed")):
            why = reasons.get(card.person_id, {})
            chart.ends[slot] = {"missing": missing, "code": why.get("code"), "years": why.get("years", "")}
