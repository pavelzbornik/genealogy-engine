"""Link legacy SIDE cards ("Příbuzní mimo přímou linii") to persons already in the graph.

The rodokmen skill kept relatives outside the direct line as free-text cards (osoby.py SIDE) attached
to an ancestor. Most of those relatives now exist as persons in the graph, so the same person showed
twice on a profile. This pass marks each card with what it describes and which persons it covers:

- ``kind``: ``person`` (one named relative), ``siblings`` / ``children`` (a group card),
  ``cluster`` (relation to the line not proven) or ``other``;
- ``linked``: person ids the card was matched to (empty when no safe match exists).

Each linked person receives the card text in ``side_text`` so it shows on their own profile.
Links come first from databaze.sqlite ``side_osoby`` (the project's pairing). A single-person card it
left empty is matched conservatively: same first given name, same surname skeleton, compatible birth
year, inside the anchor's close family, and exactly one candidate. With nobody in the close family, a
person anywhere in the tree counts only when the card gives a birth year and exactly one person has that
name and year. Anything else stays unlinked and is an open research question.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .calendars import fold_ascii

_CLUSTER_RE = re.compile(r"nedolo|^dal[sš]i\b|– dal[sš]i|- dal[sš]i", re.I)
_SIBLING_HEADS = ("sourozenci", "bratri", "sestry")
_CHILD_HEADS = ("deti", "synove", "dcery")
_NAME_CUT_RE = re.compile(r"\(|,| – | - | roz\. | provdan", re.I)
_YEAR_RE = re.compile(r"\(\s*\*?\s*~?\s*(1[4-9]\d\d|20\d\d)")
_GID_RE = re.compile(r"@I(\d+)@(?:\s*[–-]\s*@I(\d+)@)?")
_MAX_DEPTH = 4
_YEAR_TOLERANCE = 1  # birth in December, baptism in January


def _tokens(name: str) -> List[str]:
    return [t for t in re.split(r"[^a-z]+", fold_ascii(name)) if t]


def _surname_key(token: str) -> str:
    """Consonant skeleton without the feminine -ová: Nováková, Novák, Novak → nvk."""
    t = token[:-3] if token.endswith("ova") and len(token) > 5 else token
    return re.sub(r"[aeiouy]", "", t)


def _card_kind(name: str) -> str:
    folded = fold_ascii(name).strip()
    if _CLUSTER_RE.search(name) or _CLUSTER_RE.search(folded):
        return "cluster"
    head = folded.split(" ", 1)[0]
    if head in _SIBLING_HEADS:
        return "siblings"
    if head in _CHILD_HEADS:
        return "children"
    if len(_tokens(_NAME_CUT_RE.split(name, 1)[0])) >= 2:
        return "person"
    return "other"


def explicit_person_gids(text: str) -> List[str]:
    """Person ids a card names itself ("Anna jako @I946011@", "@I946012@–@I946018@"), ranges expanded."""
    out: List[str] = []
    for m in _GID_RE.finditer(text or ""):
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else lo
        if hi - lo > 50:  # not a range a card would write out
            hi = lo
        out.extend(f"@I{n}@" for n in range(lo, hi + 1))
    return list(dict.fromkeys(out))


def _card_year(name: str) -> Optional[int]:
    m = _YEAR_RE.search(name)
    return int(m.group(1)) if m else None


def _distances(start: str, adj: Dict[str, Set[str]]) -> Dict[str, int]:
    dist = {start: 0}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        if dist[cur] >= _MAX_DEPTH:
            continue
        for nxt in adj.get(cur, ()):
            if nxt not in dist:
                dist[nxt] = dist[cur] + 1
                queue.append(nxt)
    return dist


def _names_match(card_tokens: List[str], person_name: str) -> bool:
    ptoks = _tokens(person_name)
    if len(card_tokens) < 2 or len(ptoks) < 2:
        return False
    return card_tokens[0] == ptoks[0] and _surname_key(card_tokens[-1]) == _surname_key(ptoks[-1])


def _match_person(
    card_name: str, anchor: str, persons: Dict[str, Dict[str, Any]],
    years: Dict[str, int], dist: Dict[str, int],
) -> Optional[str]:
    ctoks = _tokens(_NAME_CUT_RE.split(card_name, 1)[0])
    cyear = _card_year(card_name)
    cands: List[Tuple[str, bool]] = []
    for pid, d in dist.items():
        if pid == anchor or pid not in persons:
            continue
        if not _names_match(ctoks, persons[pid].get("full_name") or ""):
            continue
        pyear = years.get(pid)
        both = cyear is not None and pyear is not None
        if both and abs(cyear - pyear) > _YEAR_TOLERANCE:
            continue
        if d >= 3 and not both:
            continue  # far from the anchor: only with a birth year to confirm
        cands.append((pid, both and cyear == pyear))
    if len(cands) > 1:
        exact = [c for c in cands if c[1]]
        cands = exact
        return cands[0][0] if len(cands) == 1 else None
    if cands:
        return cands[0][0]
    # Nobody in the close family: SIDE relatives were often imported as separate families.
    # Accept a match anywhere only with the card's birth year and a single such person.
    if cyear is None:
        return None
    anywhere = [
        pid for pid, p in persons.items()
        if pid != anchor and years.get(pid) == cyear and _names_match(ctoks, p.get("full_name") or "")
    ]
    return anywhere[0] if len(anywhere) == 1 else None


def link_side_notes(
    persons: Dict[str, Dict[str, Any]],
    known_links: Dict[int, List[Tuple[str, str]]],
    birth_years: Dict[str, int],
    parent_child: Iterable[Tuple[str, str]],
    couples: Iterable[Tuple[str, str]],
) -> Dict[str, int]:
    """Annotate every SIDE card in ``persons[*]['side_notes']`` in place; return counts per outcome.

    ``known_links`` maps the card's ``poradi`` (index in osoby.py SIDE) to ``(person_id, jak)`` pairs from
    databaze.sqlite ``side_osoby``, the project's own pairing (Czech/German name groups, persons that
    side_strom.py creates). Those links win; the name matcher only fills single-person cards they left empty.
    """
    adj: Dict[str, Set[str]] = defaultdict(set)
    for par, ch in parent_child:
        adj[par].add(ch)
        adj[ch].add(par)
    for a, b in couples:
        adj[a].add(b)
        adj[b].add(a)

    stats = {"known": 0, "matched": 0, "person_unlinked": 0, "group_unlinked": 0, "cluster": 0}
    for anchor in sorted(persons):
        cards = persons[anchor].get("side_notes") or []
        if not cards:
            continue
        dist = _distances(anchor, adj)
        known = [
            [pid for pid, _ in known_links.get(c["poradi"], []) if pid in persons and pid != anchor]
            if c.get("poradi") is not None else []
            for c in cards
        ]
        hits = [
            _match_person(c.get("name") or "", anchor, persons, birth_years, dist)
            if not k and _card_kind(c.get("name") or "") == "person" else None
            for c, k in zip(cards, known)
        ]
        claimed = defaultdict(int)
        for h in hits:
            if h:
                claimed[h] += 1
        for card, k, hit in zip(cards, known, hits):
            kind = _card_kind(card.get("name") or "")
            if k:
                linked = list(dict.fromkeys(k))
                stats["known"] += 1
            else:
                # Two cards on one person means two different people with one name: link neither.
                linked = [hit] if hit and claimed[hit] == 1 else []
                if linked:
                    stats["matched"] += 1
                elif kind == "cluster":
                    stats["cluster"] += 1
                elif kind == "person":
                    stats["person_unlinked"] += 1
                else:
                    stats["group_unlinked"] += 1
            card["kind"] = kind
            card["linked"] = linked
            card["matches"] = {pid: ("vlastni" if how == "vytvoreno" else how)
                               for pid, how in known_links.get(card.get("poradi"), [])
                               if pid in linked and how in ("vlastni", "vytvoreno", "skupina", "own", "group")}
            name = card.get("name") or ""
            for pid in linked:
                persons[pid].setdefault("side_text", []).append({
                    "anchor_id": anchor,
                    "name": name,
                    "text": card.get("text") or "",
                    "st": card.get("st") or "doc",
                    "records": list(card.get("records") or []),
                    "kind": kind,
                })
    return stats
