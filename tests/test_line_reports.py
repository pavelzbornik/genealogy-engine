"""`engine report weak-links`: the direct line's doubtful parent links. All people are invented."""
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
from engine.core.reports import format_weak_links, weak_links_report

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
    assert text == ('Ancestors reached through documented links only: 1 of 1\n\n'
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
