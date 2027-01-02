"""Read the evidence for parent links and line ends for reports, charts and sync.

Charts can start anywhere. Line ends follow the project root and use either the
workspace's research questions or the projected questions supplied by Desk.
"""
from __future__ import annotations

import datetime
import re
import sqlite3
from collections import defaultdict
from enum import Enum
from typing import Any, Dict, List, Optional

from .ancestry_visibility import hidden_events, unnamed_visible
from .publication_privacy import is_restricted
from .query_values import _json, _log_date_key, _rows


_LINK_STRENGTH = {'doc': 0, 'prob': 1, 'fam': 2, 'mh': 3, 'none': 4}
_ADOPTIVE_ROLES = ('adoptive_father', 'adoptive_mother')


class DirectLine:
    """The root person's ancestors and the accepted links between them, walked upward from the root, or anyone's
    ancestors with `start`.

    `links` holds one entry per child and parent with the best confidence of its evidence (`none` without any).
    A link is `sound` when it is documented, or when child and parent are both living and only the family can vouch
    for it (`fam` or no evidence, `living_family`). It is `known` when it is sound, or when the family vouches (`fam`)
    for the root person's parents and grandparents; charts draw it solid. `disputed` maps (child, role) to the disputed parents."""

    def __init__(self, con: sqlite3.Connection, start: Optional[str] = None):
        row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
        self.root = (_json(row[0], {}) if row else {}).get('root_person_id')
        self.people = {p['id']: dict(p, kekules=_json(p['kekules'], [])) for p in _rows(
            con, "SELECT p.id, p.full_name, pc.all_kekules_json AS kekules, pc.is_living FROM persons p "
                 "JOIN person_computed pc ON pc.person_id=p.id" + ("" if start else " WHERE pc.is_direct_ancestor=1"))}
        self.start = start or self.root
        if self.start not in self.people:
            raise ValueError(f'Unknown person: {start}' if start else 'project.json needs a root_person_id that names a person in the tree')
        evidence: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for ev in _rows(con, 'SELECT relationship_id, record_id, confidence FROM relationship_evidence ORDER BY rowid'):
            evidence[ev['relationship_id']].append(ev)
        self.disputed: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
        best: Dict[tuple, Dict[str, Any]] = {}
        for r in _rows(con, "SELECT r.id, r.from_person_id AS parent, r.to_person_id AS child, r.role, r.status, "
                            "p.full_name FROM relationships r JOIN persons p ON p.id=r.from_person_id "
                            "WHERE r.kind='parent_child' AND r.status IN ('accepted', 'disputed') ORDER BY r.id"):
            child, parent = r['child'], r['parent']
            if child not in self.people or r['role'] in _ADOPTIVE_ROLES:
                continue
            if r['status'] == 'disputed':
                self.disputed[(child, r['role'])].append(
                    {'id': parent, 'full_name': r['full_name'], 'relationship_id': r['id']})
                continue
            if parent not in self.people:
                continue
            found = evidence[r['id']]
            confidence = min((ev['confidence'] if ev['confidence'] in _LINK_STRENGTH else 'none' for ev in found),
                             key=_LINK_STRENGTH.get, default='none')
            old = best.get((child, parent))
            if old and _LINK_STRENGTH[old['confidence']] <= _LINK_STRENGTH[confidence]:
                continue
            family = (confidence in ('fam', 'none') and bool(self.people[child]['is_living'])
                      and bool(self.people[parent]['is_living']))
            best[(child, parent)] = {
                'relationship_id': r['id'], 'child': child, 'parent': parent, 'role': r['role'],
                'confidence': confidence, 'living_family': family, 'sound': confidence == 'doc' or family,
                'record_ids': list(dict.fromkeys(ev['record_id'] for ev in found if ev['record_id']))}
        near = {self.root} | {link['parent'] for link in best.values() if link['child'] == self.root}
        for link in best.values():
            link['known'] = link['sound'] or link['confidence'] == 'fam' and link['child'] in near
        self.up: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for link in best.values():
            self.up[link['child']].append(link)
        reached = self.above(self.start) | {self.start}
        self.links = [link for link in best.values() if link['child'] in reached]

    def number(self, pid: str) -> float:
        return min(self.people[pid]['kekules'], default=float('inf'))

    def above(self, pid: str, only: Optional[str] = None, without: Any = ()) -> set:
        """`pid` and everyone above, without the person the walk starts from. `only` keeps to `sound` or `known` links,
        and the walk goes neither to nor past the people in `without`."""
        seen, stack = {pid}, [pid]
        while stack:
            for link in self.up.get(stack.pop(), ()):
                if link['parent'] not in seen and link['parent'] not in without and (only is None or link[only]):
                    seen.add(link['parent'])
                    stack.append(link['parent'])
        return seen - {self.start}

    def weakest(self) -> Dict[str, Optional[Dict[str, Any]]]:
        """For each person, the weakest link on the route to the root whose weakest link is strongest, or None when
        that route is sound. Of equally weak links the one nearest the root, which has more ancestors above it."""
        found: Dict[str, Optional[Dict[str, Any]]] = {}
        for allowed in range(len(_LINK_STRENGTH)):
            first: Dict[str, Optional[Dict[str, Any]]] = {self.start: None}
            queue = [self.start]
            for child in queue:
                for link in self.up.get(child, ()):
                    strength = 0 if link['sound'] else _LINK_STRENGTH[link['confidence']]
                    if strength <= allowed and link['parent'] not in first:
                        first[link['parent']] = first[child] or (link if strength and strength == allowed else None)
                        queue.append(link['parent'])
            for pid, link in first.items():
                found.setdefault(pid, link)
        return found

    def person(self, pid: str) -> Dict[str, Any]:
        return {k: self.people[pid][k] for k in ('id', 'full_name', 'kekules')}


_END_GROUPS = {'no_item': 'No research item', 'open_item': 'Open item', 'closed_items': 'Only closed items',
               'unnamed': 'Parent unnamed in the records'}


def _searches(con: sqlite3.Connection) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Logged searches per person, oldest first: `confirmed` names them by id, `possible` only matches the name."""
    from .db import _INTERNAL_LOG_KINDS

    rows = _rows(con, "SELECT lp.person_id, l.id, l.log_date AS date, l.outcome, l.volume_id, l.kind, "
                      "max(lp.how = 'id') AS by_id FROM search_log l JOIN search_log_persons lp ON lp.log_id=l.id "
                      "GROUP BY lp.person_id, l.id")
    out: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: {'confirmed': [], 'possible': []})
    for r in sorted(rows, key=lambda r: (_log_date_key(r['date']), r['id'])):
        if r['kind'] not in _INTERNAL_LOG_KINDS:
            out[r['person_id']]['confirmed' if r['by_id'] else 'possible'].append(
                {k: r[k] for k in ('id', 'date', 'outcome', 'volume_id')})
    return out


def line_ends_report(con: sqlite3.Connection, root: str) -> Dict[str, Any]:
    """Deceased people on the direct line without an accepted father or mother, those without a research item first.

    An end whose missing parents are all marked as unnamed in the records is explained, so it comes last."""
    from .research import status as research_status

    return line_ends_for_items(con, research_status(root)['items'])


from .vocab import canonical_closure_reason, canonical_research_status, is_closed_research_status

def line_ends_for_items(con, questions):
    """Use the same line-end definitions for canonical and projected questions."""
    line = DirectLine(con)
    weakest, searches = line.weakest(), _searches(con)
    items: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for key, item in sorted(questions.items()):
        closed = is_closed_research_status(item.get('status'))
        for pid in dict.fromkeys(item.get('person_ids') or []):
            items[pid].append({'id': key, 'title': item.get('title') or key, 'status': item.get('status') or '',
                               'reason': item.get('reason') if closed else None, 'next_step': item.get('next_step')})
    extras = dict(con.execute('SELECT id, extra_json FROM persons'))
    ends, living = [], 0
    for pid in weakest:
        roles = {link['role'] for link in line.up.get(pid, ())}
        missing = [role for role in ('father', 'mother') if role not in roles]
        if not missing:
            continue
        if line.people[pid]['is_living']:
            living += 1
            continue
        marks = _json(extras[pid], {}).get('unnamed_parents') or {}
        linked = sorted(items[pid], key=lambda i: is_closed_research_status(i['status']))
        if all(marks.get(role) for role in missing):
            group = 'unnamed'
        elif not linked:
            group = 'no_item'
        else:
            group = 'closed_items' if is_closed_research_status(linked[0]['status']) else 'open_item'
        link = weakest[pid]
        ends.append({
            'person': line.person(pid), 'group': group,
            'missing': [{'role': role, 'unnamed': marks.get(role), 'disputed': line.disputed[(pid, role)]}
                        for role in missing],
            'weakest_link': link and {'relationship_id': link['relationship_id'], 'child': line.person(link['child']),
                                      'parent': line.person(link['parent']), 'role': link['role'],
                                      'confidence': link['confidence']},
            'items': linked, 'searches': searches[pid]})
    order = list(_END_GROUPS)
    ends.sort(key=lambda e: (order.index(e['group']), line.number(e['person']['id']), e['person']['id']))
    return {'summary': {'ends': len(ends), **{g: sum(e['group'] == g for e in ends) for g in order},
                        'living_without_parent': living}, 'ends': ends}


def chart_steps(con: sqlite3.Connection, start: str, without: Any = ()) -> Dict[str, Any]:
    """What an ancestor chart from `start` shows of its links: `links` maps (child, parent) to `doc`, `known`, `prob`,
    `fam`, `mh` or `none`, and `uncertain` holds the ancestors whom no route of `doc` and `known` links reaches. A shared chart leaves out some people with
    everyone above them (`without`); a route through them must not show in how the others are drawn."""
    line = DirectLine(con, start)
    everyone = line.above(start, without=without)
    return {'links': {(x['child'], x['parent']): 'doc' if x['confidence'] == 'doc' else 'known' if x['known']
                      else x['confidence'] for x in line.links},
            'uncertain': everyone - line.above(start, only='known', without=without), 'ancestors': len(everyone)}


_YEARS_RE = re.compile(r'(\d{4})(?:\s*[-\u2013]\s*(\d{4}))?')


def _years_read(coverage: Any) -> str:
    """The years of a search as at most two ranges, or nothing when they are not all plain years."""
    spans = []
    for source in coverage if isinstance(coverage, list) else ():
        found = _YEARS_RE.fullmatch(str((source.get('years') if isinstance(source, dict) else None) or '').strip())
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (1, 0)
        if first > last:
            return ''
        spans.append((first, last))
    merged: List[List[int]] = []
    for first, last in sorted(spans):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return '' if len(merged) > 2 else ', '.join(str(a) if a == b else f'{a}\u2013{b}' for a, b in merged)


class LineEndCode(Enum):
    UNNAMED = 'unnamed'
    WAITING = 'waiting'
    IN_PROGRESS = 'in_progress'
    EXHAUSTED = 'exhausted'
    NOT_FOUND = 'not_found'
    SEARCHED = 'searched'
    TO_CHECK = 'to_check'
    NO_SEARCH = 'no_search'


def line_end_reasons(con: sqlite3.Connection, root: str, quiet_logs: Any = (), quiet_items: Any = ()
                     ) -> Dict[str, Dict[str, Any]]:
    """For each person `line_ends_report` lists: the missing parents and why the line stops, as a code that a page or a
    chart words for its readers. No title, note or log text is in it, because those can name people.

    `code` is `unnamed`, `waiting`, `in_progress`, `exhausted`, `not_found` (with the `years` of the latest search),
    `searched`, `to_check` or `no_search`, and None when nothing certain can be said or it must not be shown. Nobody
    knows whether an item or a search was about the parents. Restricted people are left out. The searches and items in
    `quiet_logs` and `quiet_items` give no reason, and nobody is said to have none because of them."""
    today = datetime.date.today().year
    out: Dict[str, Dict[str, Any]] = {}
    for end in line_ends_report(con, root)['ends']:
        pid, missing = end['person']['id'], [m['role'] for m in end['missing']]
        row = _rows(con, 'SELECT p.privacy, p.extra_json, pc.is_living, pc.birth_year, pc.primary_kekule FROM persons p '
                         'JOIN person_computed pc ON pc.person_id=p.id WHERE p.id=?', (pid,))[0]
        if is_restricted(row):
            continue
        items = [i for i in end['items'] if i['id'] not in quiet_items]
        searches = {how: [x for x in found if x['id'] not in quiet_logs] for how, found in end['searches'].items()}
        silent = any(len(searches[how]) < len(found) for how, found in end['searches'].items())
        states = {canonical_research_status(i['status']) for i in items}
        latest = searches['confirmed'][-1] if searches['confirmed'] else None
        code, years = None, ''
        if hidden_events(row)[0]:
            pass    # the years of a search would give the restricted birth away
        elif end['group'] == 'unnamed':
            code = LineEndCode.UNNAMED if all(unnamed_visible(row, role, today) for role in missing) else None
        elif 'cekame' in states:
            code = LineEndCode.WAITING
        elif 'probiha' in states:
            code = LineEndCode.IN_PROGRESS
        elif any(canonical_closure_reason(i['reason']) == 'vycerpano' for i in items):
            code = LineEndCode.EXHAUSTED
        elif latest and latest['outcome'] == 'not_found':
            code = LineEndCode.NOT_FOUND
            years = _years_read(_json(con.execute('SELECT coverage_json FROM search_log WHERE id=?', (latest['id'],)).fetchone()[0], []))
        elif latest:
            code = LineEndCode.SEARCHED
        elif 'k_provereni' in states or 'otevreno' in states:
            code = LineEndCode.TO_CHECK
        elif not searches['possible'] and not silent:
            code = LineEndCode.NO_SEARCH
        out[pid] = {'missing': missing, 'code': code.value if code else None, 'years': years}
    return out
