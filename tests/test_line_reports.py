"""`engine report weak-links` and `line-ends`: doubtful parent links and where each line stops. All people are invented."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main
from engine.core.backlog import build_backlog, diff_backlog
from engine.core.db import SCHEMA_SQL, _recompute_derived
from engine.core.ontology import load_ontology
from engine.core.reports import format_line_ends, format_weak_links, line_ends_report, weak_links_report

NAMES = {
    'p_nora': 'Nora Alder', 'p_paul': 'Paul Alder', 'p_jane': 'Jane Birch', 'p_karl': 'Karl Alder',
    'p_rosa': 'Rosa Cole', 'p_tom': 'Tom Birch', 'p_ida': 'Ida Dale', 'p_josef': 'Josef Alder', 'p_anna': 'Anna Elm',
    'p_adam': 'Adam Birch', 'p_marie': 'Marie Grove', 'p_matej': 'Matej Alder', 'p_eva': 'Eva Frost',
    'p_vit': 'Vit Alder', 'p_josef2': 'Josef Alder the younger',
}
LIVING = {'p_nora', 'p_paul', 'p_jane'}
# (child, parent, role, confidence of the evidence or None)
FAMILY = [
    ('p_nora', 'p_paul', 'father', 'fam'), ('p_nora', 'p_jane', 'mother', None),
    ('p_paul', 'p_karl', 'father', 'doc'), ('p_paul', 'p_rosa', 'mother', 'doc'),
    ('p_jane', 'p_tom', 'father', 'doc'), ('p_jane', 'p_ida', 'mother', 'fam'),
    ('p_karl', 'p_josef', 'father', 'prob'), ('p_karl', 'p_anna', 'mother', 'doc'),
    ('p_tom', 'p_adam', 'father', 'doc'), ('p_tom', 'p_marie', 'mother', None),
    ('p_josef', 'p_matej', 'father', 'doc'), ('p_josef', 'p_eva', 'mother', 'doc'),
    ('p_matej', 'p_vit', 'father', 'mh'),
]


def add_link(con, child, parent, role, confidence, status='accepted', rid=None):
    rid = rid or f"rel_{child.replace('p_', '')}_{parent.replace('p_', '')}"
    con.execute("INSERT INTO relationships(id, kind, from_person_id, to_person_id, role, status, source_file) "
                "VALUES (?, 'parent_child', ?, ?, ?, ?, 'test')", (rid, parent, child, role, status))
    if confidence:
        con.execute("INSERT INTO relationship_evidence(relationship_id, record_id, confidence, source_file) "
                    "VALUES (?, ?, ?, 'test')", (rid, 'r_' + rid, confidence))
    return rid


def build(links, living=(), root='p_nora', path=':memory:'):
    """A database holding `links`, with the ancestor numbers and living flags the real sync derives."""
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    people = {root} | {p for link in links for p in link[:2]}
    for pid in sorted(people):
        con.execute("INSERT INTO persons(id, full_name, living_override, source_file) VALUES (?, ?, ?, 'test')",
                    (pid, NAMES.get(pid, pid), int(pid in living)))
    con.execute("INSERT INTO _meta VALUES ('project_json', ?)", (json.dumps({'root_person_id': root}),))
    for link in links:
        add_link(con, *link)
    recompute(con)
    return con


def recompute(con):
    _recompute_derived(con, load_ontology(('cz', 'fr')))
    con.commit()


def add_dispute(con):
    con.execute("INSERT INTO persons(id, full_name, living_override, source_file) "
                "VALUES ('p_josef2', 'Josef Alder the younger', 0, 'test')")
    add_link(con, 'p_karl', 'p_josef2', 'father', 'prob', status='disputed')
    recompute(con)


@pytest.fixture
def family():
    con = build(FAMILY, LIVING)
    add_dispute(con)
    yield con
    con.close()


def ranked(report, key='links'):
    return [(x['child']['id'], x['parent']['id'], x['confidence'], x['ancestors_behind']) for x in report[key]]


def test_ranks_doubtful_links_by_the_ancestors_behind_them(family):
    report = weak_links_report(family)
    assert ranked(report) == [('p_karl', 'p_josef', 'prob', 4), ('p_jane', 'p_ida', 'fam', 1),
                              ('p_matej', 'p_vit', 'mh', 1)]
    assert ranked(report, 'no_evidence') == [('p_tom', 'p_marie', 'none', 1)]
    assert report['summary'] == {'ancestors': 13, 'documented_only': 7, 'weak': 3, 'no_evidence': 1,
                                 'living_family_knowledge': 2}


def test_a_link_carries_its_ids_numbers_records_and_dispute(family):
    link = weak_links_report(family)['links'][0]
    assert link['relationship_id'] == 'rel_karl_josef'
    assert link['child'] == {'id': 'p_karl', 'full_name': 'Karl Alder', 'kekules': [4]}
    assert link['parent'] == {'id': 'p_josef', 'full_name': 'Josef Alder', 'kekules': [8]}
    assert link['role'] == 'father'
    assert link['record_ids'] == ['r_rel_karl_josef']
    assert link['disputed'] == [{'id': 'p_josef2', 'full_name': 'Josef Alder the younger',
                                 'relationship_id': 'rel_karl_josef2'}]


def test_text_matches_the_approved_layout(family):
    assert format_weak_links(weak_links_report(family)) == '\n'.join([
        'Ancestors reached through documented links only: 7 of 13',
        '',
        'Doubtful links, most dependent ancestors first (3)',
        '  4 ancestors  prob  Karl Alder (K4, p_karl) -> father Josef Alder (K8, p_josef)',
        '                     disputed father: Josef Alder the younger (p_josef2)',
        '  1 ancestor   fam   Jane Birch (K3, p_jane) -> mother Ida Dale (K7, p_ida)',
        '  1 ancestor   mh    Matej Alder (K16, p_matej) -> father Vit Alder (K32, p_vit)',
        '',
        'Links with no evidence (1)',
        '  1 ancestor         Tom Birch (K6, p_tom) -> mother Marie Grove (K13, p_marie)',
        '',
        '2 links between living people rest on family knowledge and are not ranked.',
    ])


def test_limit_cuts_the_lists_and_keeps_the_totals(family):
    report = weak_links_report(family, limit=1)
    assert len(report['links']) == 1 and report['summary']['weak'] == 3
    assert '  ... and 2 more' in format_weak_links(report)
    with pytest.raises(ValueError, match='limit'):
        weak_links_report(family, limit=-1)


def test_repeated_ancestor_with_one_sound_route_depends_on_no_weak_link():
    con = build([('p_nora', 'f', 'father', 'doc'), ('p_nora', 'm', 'mother', 'doc'),
                 ('f', 'gf', 'father', 'prob'), ('m', 'gf', 'father', 'doc'), ('gf', 'ggf', 'father', 'doc')])
    report = weak_links_report(con)
    assert ranked(report) == [('f', 'gf', 'prob', 0)]
    assert report['links'][0]['parent']['kekules'] == [4, 6]
    assert (report['summary']['documented_only'], report['summary']['ancestors']) == (4, 4)


def test_repeated_ancestor_behind_two_weak_routes_counts_under_both_and_once_in_the_total():
    con = build([('p_nora', 'f', 'father', 'doc'), ('p_nora', 'm', 'mother', 'doc'),
                 ('f', 'gf', 'father', 'prob'), ('m', 'gf', 'father', 'mh'), ('gf', 'ggf', 'father', 'doc')])
    report = weak_links_report(con)
    assert ranked(report) == [('f', 'gf', 'prob', 2), ('m', 'gf', 'mh', 2)]
    assert (report['summary']['documented_only'], report['summary']['ancestors']) == (2, 4)


def test_adoptive_and_disputed_links_are_not_on_the_line():
    con = build([('p_nora', 'f', 'father', 'doc'), ('p_nora', 'adopter', 'adoptive_father', 'prob')])
    add_link(con, 'f', 'adopter', 'father', 'prob', status='disputed')
    recompute(con)
    report = weak_links_report(con)
    assert report['links'] == [] and report['no_evidence'] == []
    assert report['summary']['ancestors'] == 1


def test_among_the_living_only_family_knowledge_and_missing_evidence_are_sound():
    con = build([('p_nora', 'f', 'father', 'mh'), ('p_nora', 'm', 'mother', None), ('m', 'gm', 'mother', 'fam'),
                 ('m', 'dead', 'father', 'fam')], living={'p_nora', 'f', 'm', 'gm'})
    report = weak_links_report(con)
    assert ranked(report) == [('p_nora', 'f', 'mh', 1), ('m', 'dead', 'fam', 1)]
    assert report['summary']['living_family_knowledge'] == 2
    assert report['summary']['documented_only'] == 2


def test_the_best_evidence_of_a_link_and_of_its_duplicates_counts():
    con = build([('p_nora', 'f', 'father', 'prob')])
    con.execute("INSERT INTO relationship_evidence(relationship_id, record_id, confidence, source_file) "
                "VALUES ('rel_nora_f', 'r2', 'doc', 'test')")
    add_link(con, 'p_nora', 'f', 'father', 'mh', rid='rel_copy')
    assert weak_links_report(con)['links'] == []


def test_a_cycle_ends_the_walk():
    con = build([('p_nora', 'f', 'father', 'prob'), ('f', 'gf', 'father', 'doc'), ('gf', 'p_nora', 'father', 'doc')])
    report = weak_links_report(con)
    assert ranked(report) == [('p_nora', 'f', 'prob', 2)]
    assert report['summary']['ancestors'] == 2


def test_a_line_without_weak_links_says_so():
    text = format_weak_links(weak_links_report(build([('p_nora', 'f', 'father', 'doc')])))
    assert text == ('Ancestors reached through documented links only: 1 of 1. '
                    'No doubtful parent links on the direct line.')


@pytest.mark.parametrize('project', [{}, {'root_person_id': 'nobody'}])
def test_a_missing_root_is_named(project):
    con = build([('p_nora', 'f', 'father', 'prob')])
    con.execute("UPDATE _meta SET value=? WHERE key='project_json'", (json.dumps(project),))
    recompute(con)
    with pytest.raises(ValueError, match='root_person_id'):
        weak_links_report(con)


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / 'ws'
    (ws / 'data').mkdir(parents=True)
    (ws / 'work').mkdir()
    (ws / 'project.json').write_text(json.dumps({'name': 'Test', 'locale': 'en', 'root_person_id': 'p_nora'}),
                                     encoding='utf-8')
    con = build(FAMILY, LIVING, path=ws / 'work' / 'engine.sqlite')
    add_dispute(con)
    yield ws, con
    con.close()


def run(ws, *args):
    return main(['--root', str(ws), '--db', str(ws / 'work' / 'engine.sqlite'), 'report', *args, '--no-sync'])


def test_cli_weak_links(workspace, capsys):
    ws, con = workspace
    assert run(ws, 'weak-links') == 0
    assert capsys.readouterr().out == format_weak_links(weak_links_report(con)) + '\n'
    assert run(ws, 'weak-links', '--json', '--limit', '2') == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data['links']) == 2 and data['summary']['weak'] == 3
    assert run(ws, 'weak-links', '--limit', '-1') == 2
    assert 'limit' in capsys.readouterr().err


def test_text_shows_twenty_by_default_and_json_shows_all(workspace, capsys):
    ws, con = workspace
    child = 'p_vit'
    for n in range(25):
        parent = f'p_old{n:02}'
        con.execute("INSERT INTO persons(id, full_name, living_override, source_file) VALUES (?, ?, 0, 'test')",
                    (parent, f'Old Alder {n}'))
        add_link(con, child, parent, 'father' if n % 2 == 0 else 'mother', 'prob')
        if n % 2:
            child = f'p_old{n - 1:02}'
    recompute(con)
    assert run(ws, 'weak-links') == 0
    assert '... and 8 more' in capsys.readouterr().out
    assert run(ws, 'weak-links', '--json') == 0
    assert len(json.loads(capsys.readouterr().out)['links']) == 28


def test_backlog_lists_each_ranked_link_and_groups_those_without_evidence(workspace):
    ws, con = workspace
    data = build_backlog(con, str(ws), today='2026-12-28')
    items = [x for x in data['items'] if x['kind'] == 'weak_parent_link']
    assert [(x['tier'], x['key'], x['count']) for x in items] == [
        ('P1', 'weak_link:rel_karl_josef', 1), ('P1', 'weak_link:rel_jane_ida', 1),
        ('P1', 'weak_link:rel_matej_vit', 1), ('P2', 'weak_link:no_evidence', 1)]
    assert items[0]['summary'] == ('Weak parent link (prob), 4 ancestors depend on it: '
                                   'Karl Alder (K4, p_karl) -> father Josef Alder (K8, p_josef)')
    assert items[0]['refs'] == ['p_karl', 'p_josef', 'rel_karl_josef']
    assert items[3]['refs'] == ['rel_tom_marie']
    p1_kinds = [x['kind'] for x in data['items'] if x['tier'] == 'P1']
    assert p1_kinds[0] == 'weak_parent_link'

    con.execute("UPDATE relationship_evidence SET confidence='doc' WHERE relationship_id='rel_karl_josef'")
    after = build_backlog(con, str(ws), today='2026-12-28')
    assert 'weak_link:rel_karl_josef' in diff_backlog(data, after)['resolved_keys']


def test_backlog_without_a_root_leaves_the_kind_out(workspace):
    ws, con = workspace
    con.execute("UPDATE _meta SET value='{}' WHERE key='project_json'")
    assert not [x for x in build_backlog(con, str(ws), today='2026-12-28')['items'] if x['kind'] == 'weak_parent_link']


# report line-ends

ITEMS = {
    'Q3': {'id': 'Q3', 'title': 'Parents of Eva Frost', 'person_ids': ['p_eva']},
    'Q7': {'id': 'Q7', 'title': 'Baptism of Adam Birch', 'person_ids': ['p_adam', 'p_adam']},
}
ITEM_EVENTS = [
    {'id': 'e1', 'date': '2026-10-15', 'kind': 'uzavreni', 'reason': 'vycerpano', 'item_ids': ['Q3']},
    {'id': 'e2', 'date': '2026-11-01', 'kind': 'odeslani', 'request_id': 'rq', 'item_ids': ['Q7']},
    {'id': 'e3', 'date': '2026-11-02', 'kind': 'dalsi_krok', 'item_ids': ['Q7'],
     'next_step': 'read the Milltown register for 1801 to 1805'},
]


def write_research(ws, items, events):
    folder = ws / 'data' / 'research'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'items.json').write_text(json.dumps(items), encoding='utf-8')
    (folder / 'requests.json').write_text(json.dumps({'rq': {'source_id': 'milltown'}}), encoding='utf-8')
    (folder / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events), encoding='utf-8')


def add_log(con, lid, person, date, outcome='not_found', how='id', kind='', role='searched'):
    con.execute("INSERT INTO search_log(id, log_date, outcome, text, kind, source_file) VALUES (?, ?, ?, 'x', ?, 'test')",
                (lid, date, outcome, kind))
    con.execute("INSERT INTO search_log_persons VALUES (?, ?, ?, ?, 'test')", (lid, person, role, how))


def mark_unnamed(con, person, *roles):
    marks = {role: {'record_id': 'r_vit'} for role in roles}
    con.execute('UPDATE persons SET extra_json=? WHERE id=?', (json.dumps({'unnamed_parents': marks}), person))


@pytest.fixture
def ends(workspace):
    ws, con = workspace
    write_research(ws, ITEMS, ITEM_EVENTS)
    mark_unnamed(con, 'p_vit', 'father', 'mother')
    add_log(con, 'log_1', 'p_matej', '2026-10-01')
    add_log(con, 'log_2', 'p_matej', '2026-11-02')
    add_log(con, 'log_3', 'p_matej', '2026-12-05', how='name')
    add_log(con, 'log_4', 'p_adam', '2026-12-01', outcome='limited')
    add_log(con, 'log_5', 'p_rosa', '2026-12-20', kind='privacy', outcome='unspecified')
    con.commit()
    return line_ends_report(con, str(ws))


def end(report, pid):
    return next(x for x in report['ends'] if x['person']['id'] == pid)


def test_line_ends_come_in_four_groups_nearest_the_root_first(ends):
    assert [(x['group'], x['person']['id']) for x in ends['ends']] == [
        ('no_item', 'p_rosa'), ('no_item', 'p_ida'), ('no_item', 'p_anna'), ('no_item', 'p_marie'),
        ('no_item', 'p_matej'), ('open_item', 'p_adam'), ('closed_items', 'p_eva'), ('unnamed', 'p_vit')]
    assert ends['summary'] == {'ends': 8, 'no_item': 5, 'open_item': 1, 'closed_items': 1, 'unnamed': 1,
                               'living_without_parent': 0}


def test_a_line_end_says_which_parent_is_missing_and_whether_it_is_unnamed(ends):
    assert end(ends, 'p_matej')['missing'] == [{'role': 'mother', 'unnamed': None, 'disputed': []}]
    assert end(ends, 'p_vit')['missing'] == [
        {'role': 'father', 'unnamed': {'record_id': 'r_vit'}, 'disputed': []},
        {'role': 'mother', 'unnamed': {'record_id': 'r_vit'}, 'disputed': []}]


def test_items_carry_the_replayed_status_reason_and_next_step_once(ends):
    assert end(ends, 'p_adam')['items'] == [
        {'id': 'Q7', 'title': 'Baptism of Adam Birch', 'status': 'cekame', 'reason': None,
         'next_step': 'read the Milltown register for 1801 to 1805'}]
    assert end(ends, 'p_eva')['items'] == [
        {'id': 'Q3', 'title': 'Parents of Eva Frost', 'status': 'uzavreno', 'reason': 'vycerpano', 'next_step': None}]


def test_weakest_link_between_the_end_and_the_root(ends):
    link = end(ends, 'p_vit')['weakest_link']
    assert (link['child']['id'], link['parent']['id'], link['confidence']) == ('p_matej', 'p_vit', 'mh')
    link = end(ends, 'p_eva')['weakest_link']
    assert (link['child']['id'], link['parent']['id'], link['confidence']) == ('p_karl', 'p_josef', 'prob')
    assert end(ends, 'p_marie')['weakest_link']['confidence'] == 'none'
    assert end(ends, 'p_adam')['weakest_link'] is None   # only family knowledge among the living, then documented


def test_searches_split_confirmed_from_name_matches_and_leave_audit_entries_out(ends):
    searches = end(ends, 'p_matej')['searches']
    assert [s['id'] for s in searches['confirmed']] == ['log_1', 'log_2']
    assert [s['id'] for s in searches['possible']] == ['log_3']
    assert searches['confirmed'][1] == {'id': 'log_2', 'date': '2026-11-02', 'outcome': 'not_found', 'volume_id': None}
    assert end(ends, 'p_rosa')['searches'] == {'confirmed': [], 'possible': []}


def test_line_ends_text(ends):
    text = format_line_ends(ends)
    assert text.startswith('Line ends: 8 (5 without a research item, 1 open, 1 closed, 1 unnamed in the records)\n\n'
                           'No research item\n  Rosa Cole (K5, p_rosa): father and mother missing\n'
                           '    weakest link to the root: none, all documented\n    searches: none\n')
    assert '\n'.join([
        '  Matej Alder (K16, p_matej): mother missing',
        '    weakest link to the root: prob, Karl Alder -> father Josef Alder',
        '    searches: 2, latest 2026-11-02 not_found; 1 more by name only',
        '',
        'Open item',
        '  Adam Birch (K12, p_adam): father and mother missing',
        '    weakest link to the root: none, all documented',
        '    item Q7 (waiting for a reply): Baptism of Adam Birch',
        '      next: read the Milltown register for 1801 to 1805',
        '    searches: 1, latest 2026-12-01 limited',
        '',
        'Only closed items',
        '  Eva Frost (K17, p_eva): father and mother missing',
        '    weakest link to the root: prob, Karl Alder -> father Josef Alder',
        '    item Q3 (closed, sources exhausted): Parents of Eva Frost',
        '    searches: none',
        '',
        'Parent unnamed in the records',
        '  Vit Alder (K32, p_vit): father and mother missing, both marked as unnamed (record r_vit)',
        '    weakest link to the root: mh, Matej Alder -> father Vit Alder',
        '    searches: none',
    ]) in text
    assert '    weakest link to the root: no evidence, Tom Birch -> mother Marie Grove' in text
    assert text.endswith('0 living people on the direct line also lack a parent.')


def test_searches_that_only_match_the_name_still_show_the_latest(workspace):
    ws, con = workspace
    add_log(con, 'log_1', 'p_ida', '2026-11-30')
    add_log(con, 'log_2', 'p_ida', '2026-12-01', outcome='limited', how='name')
    con.execute("UPDATE search_log_persons SET how='name'")
    assert '    searches: 2 by name only, latest 2026-12-01 limited' in format_line_ends(line_ends_report(con, str(ws)))


def test_one_unnamed_parent_does_not_explain_the_other(workspace):
    ws, con = workspace
    mark_unnamed(con, 'p_vit', 'father')
    report = line_ends_report(con, str(ws))
    assert end(report, 'p_vit')['group'] == 'no_item'
    assert ('Vit Alder (K32, p_vit): father and mother missing, father marked as unnamed (record r_vit)'
            in format_line_ends(report))


def test_a_disputed_candidate_and_an_adoptive_parent_leave_the_place_open(tmp_path):
    con = build([('p_nora', 'f', 'father', 'doc'), ('f', 'adopter', 'adoptive_father', 'doc'),
                 ('f', 'gm', 'mother', 'doc')])
    con.execute("INSERT INTO persons(id, full_name, living_override, source_file) VALUES ('rival', 'Rival Oak', 0, 'test')")
    add_link(con, 'f', 'rival', 'father', 'prob', status='disputed', rid='rel_rival')
    recompute(con)
    found = end(line_ends_report(con, str(tmp_path)), 'f')
    assert found['missing'] == [{'role': 'father', 'unnamed': None, 'disputed': [
        {'id': 'rival', 'full_name': 'Rival Oak', 'relationship_id': 'rel_rival'}]}]
    assert '    disputed father: Rival Oak (rival)' in format_line_ends(line_ends_report(con, str(tmp_path)))


def test_a_repeated_ancestor_is_one_end_on_their_soundest_route(tmp_path):
    con = build([('p_nora', 'f', 'father', 'doc'), ('p_nora', 'm', 'mother', 'fam'),
                 ('f', 'gf', 'father', 'mh'), ('m', 'gf', 'father', 'prob')])
    found = [x for x in line_ends_report(con, str(tmp_path))['ends'] if x['person']['id'] == 'gf']
    assert len(found) == 1 and found[0]['person']['kekules'] == [4, 6]
    # Father's side has an mh link, the mother's side fam and prob: fam is the weakest there and sounder than mh.
    assert (found[0]['weakest_link']['child']['id'], found[0]['weakest_link']['confidence']) == ('p_nora', 'fam')


def test_equally_weak_links_name_the_one_nearest_the_root(tmp_path):
    con = build([('p_nora', 'f', 'father', 'prob'), ('f', 'gf', 'father', 'doc'), ('gf', 'ggf', 'father', 'prob')])
    assert end(line_ends_report(con, str(tmp_path)), 'ggf')['weakest_link']['parent']['id'] == 'f'


def test_living_people_without_parents_are_only_counted(tmp_path):
    con = build([('p_nora', 'f', 'father', 'fam'), ('p_nora', 'm', 'mother', 'fam')], living={'p_nora', 'f'})
    report = line_ends_report(con, str(tmp_path))
    assert [x['person']['id'] for x in report['ends']] == ['m']
    assert report['summary']['living_without_parent'] == 1
    assert format_line_ends(report).endswith('1 living person on the direct line also lacks a parent.')


def test_a_tree_without_line_ends_says_so_on_one_line(tmp_path):
    con = build([('p_nora', 'f', 'father', 'fam')], living={'p_nora', 'f'})
    assert format_line_ends(line_ends_report(con, str(tmp_path))) == (
        'No deceased person on the direct line lacks a parent. 2 living people on the direct line also lack a parent.')


def test_cli_line_ends(workspace, capsys):
    ws, con = workspace
    write_research(ws, ITEMS, ITEM_EVENTS)
    assert run(ws, 'line-ends') == 0
    assert capsys.readouterr().out == format_line_ends(line_ends_report(con, str(ws))) + '\n'
    assert run(ws, 'line-ends', '--json') == 0
    assert json.loads(capsys.readouterr().out) == line_ends_report(con, str(ws))
