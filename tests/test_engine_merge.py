"""Merging people preserves their references and rejects invalid family graphs."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engine.core.merge as merge_module
from engine.core import write_checks
from engine.core.calendars import parse_date
from engine.core.merge import merge_person, rename_person
from engine.core.storage import CanonicalStore, append_jsonl, read_json, read_jsonl, write_json_atomic
from engine.core.db import default_db_path


def command(root, *args):
    return subprocess.run([sys.executable, '-I', '-X', 'utf8', os.path.join(ROOT, 'cli.py'),
                           '--root', str(root), 'person', 'merge', *args],
                          capture_output=True, text=True, encoding='utf-8')


def make_workspace(root, persons, relationships=()):
    store = CanonicalStore(str(root))
    store.save_project({'id': 'test'})
    for pid, sex in persons.items():
        path = store.person_shard_path(pid)
        data = read_json(path, {})
        data[pid] = {'id': pid, 'sex': sex}
        write_json_atomic(path, data)
    for i, (kind, a, b, role) in enumerate(relationships):
        rid = 'r' + str(i)
        path = store.relationship_shard_path(rid)
        data = read_json(path, {})
        data[rid] = {'id': rid, 'kind': kind, 'from_person_id': a, 'to_person_id': b, 'role': role}
        write_json_atomic(path, data)
    return store


def test_merge_and_dry_run(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'keep', 'child', 'father'), ('parent_child', 'drop', 'child', 'father')])
    event = {'id': 'e1', 'participants': [{'person_id': 'drop', 'role': 'principal'}]}
    write_json_atomic(store.event_shard_path(event), {'e1': event})
    write_json_atomic(store.record_shard_path('v1'), {'r1': {'id': 'r1', 'participants': [{'person_id': 'drop'}]}})
    people = read_json(store.person_shard_path('drop'))
    people['drop']['external_ids'] = {'familysearch': 'ABCD-123'}
    write_json_atomic(store.person_shard_path('drop'), people)
    write_json_atomic(store.legacy_record_links_path(), [{'person_id': 'drop', 'record_id': 'r1'}])
    write_json_atomic(os.path.join(store.research_dir(), 'items.json'), {'i': {'id': 'i', 'person_ids': ['drop']}})
    before = {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result = command(tmp_path, 'keep', 'drop', '--dry-run')
    assert result.returncode == 0, result.stderr
    assert before == {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result = command(tmp_path, 'keep', 'drop', '--reason', 'duplicate')
    assert result.returncode == 0, result.stderr
    person = read_json(store.person_shard_path('keep'))['keep']
    assert 'drop' in person['legacy_ids']
    assert person['external_ids']['familysearch'] == 'ABCD-123'
    db = sqlite3.connect(default_db_path(str(tmp_path)))
    assert db.execute('SELECT person_id FROM person_legacy_ids WHERE legacy_id = ?', ('drop',)).fetchone() == ('keep',)
    db.close()
    assert read_json(store.event_shard_path(event))['e1']['participants'][0]['person_id'] == 'keep'
    assert read_json(store.record_shard_path('v1'))['r1']['participants'][0]['person_id'] == 'keep'
    assert read_json(store.legacy_record_links_path())[0]['person_id'] == 'keep'
    assert read_json(os.path.join(store.research_dir(), 'items.json'))['i']['person_ids'] == ['keep']
    rels = [r for p in (tmp_path / 'data' / 'relationships').glob('*.json') for r in read_json(str(p)).values()]
    assert len(rels) == 1 and rels[0]['from_person_id'] == 'keep'
    audit = list((tmp_path / 'data' / 'merges').glob('*.json'))
    assert len(audit) == 1 and read_json(str(audit[0]))['reason'] == 'duplicate'


def test_merge_restores_written_files_when_second_replace_fails(tmp_path, monkeypatch):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'drop', 'child', 'father')])
    event = {'id': 'e1', 'participants': [{'person_id': 'drop'}]}
    write_json_atomic(store.event_shard_path(event), {'e1': event})
    before = {p: p.read_bytes() for p in (tmp_path / 'data').rglob('*.json')}
    replace = os.replace
    writes = []

    def fail_second(source, destination):
        if str(destination).startswith(str(tmp_path)) and 'merges' not in str(destination):
            writes.append(destination)
            if len(writes) == 2:
                raise PermissionError('file locked')
        replace(source, destination)

    monkeypatch.setattr(os, 'replace', fail_second)
    with pytest.raises(PermissionError):
        merge_person(str(tmp_path), 'keep', 'drop')
    assert all(path.read_bytes() == contents for path, contents in before.items())
    assert os.path.dirname(writes[0]) != os.path.join(store.data_dir, 'persons')
    assert not list((tmp_path / 'data' / 'merges').glob('*.json'))


def test_merge_reports_original_write_error_if_audit_cleanup_fails(tmp_path, monkeypatch):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'drop', 'child', 'father')])
    event = {'id': 'e1', 'participants': [{'person_id': 'drop'}]}
    write_json_atomic(store.event_shard_path(event), {'e1': event})
    replace, unlink = os.replace, os.unlink
    writes = []
    def fail_write(source, destination):
        if str(destination).startswith(str(tmp_path)) and 'merges' not in str(destination):
            writes.append(destination)
            if len(writes) == 2:
                raise PermissionError('original write failure')
        return replace(source, destination)
    def fail_audit(path, *args, **kwargs):
        if 'merges' in str(path):
            raise PermissionError('audit cleanup failure')
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(os, 'replace', fail_write)
    monkeypatch.setattr(os, 'unlink', fail_audit)
    with pytest.raises(PermissionError, match='original write failure'):
        merge_person(str(tmp_path), 'keep', 'drop')


def test_merge_writes_all_person_shards_after_references(tmp_path, monkeypatch):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'drop', 'child', 'father')])
    writes = []
    replace = os.replace
    def track(source, destination):
        if 'merges' not in str(destination) and str(tmp_path) in str(destination):
            writes.append(str(destination))
        replace(source, destination)
    monkeypatch.setattr(os, 'replace', track)
    merge_person(str(tmp_path), 'keep', 'drop')
    person_indices = [i for i, path in enumerate(writes) if os.path.dirname(path) == os.path.join(store.data_dir, 'persons')]
    relationship_indices = [i for i, path in enumerate(writes) if os.path.dirname(path) == os.path.join(store.data_dir, 'relationships')]
    assert person_indices and relationship_indices and min(person_indices) > max(relationship_indices)


def test_merge_reports_sync_failure_after_writing(tmp_path, monkeypatch):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    def fail(*args, **kwargs):
        raise OSError('database locked')
    monkeypatch.setattr(merge_module, 'refresh_reasoner', fail)
    result = merge_person(str(tmp_path), 'keep', 'drop')
    assert 'database locked' in result['sync_error']
    assert 'drop' not in read_json(store.person_shard_path('drop'))


def test_merge_updates_founders_redirects_logs_and_exceptions(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    store.save_project({'id': 'test', 'branch_redirects': {'persons': {'old': 'drop'}}})
    write_json_atomic(store.branches_path(), {'b': {'founder_ids': ['drop'], 'extra': {'person_map': {'name': 'drop'}}}})
    write_json_atomic(store.exceptions_path(), {'x': {'id': 'x', 'rule_id': 'r', 'entity_ids': ['drop']}})
    append_jsonl(store.log_month_path('2026-01'), {'id': 'log1', 'person_ids': ['drop']})
    merge_person(str(tmp_path), 'keep', 'drop')
    assert store.load_project()['branch_redirects']['persons']['old'] == 'keep'
    branch = read_json(store.branches_path())['b']
    assert branch['founder_ids'] == ['keep'] and branch['extra']['person_map']['name'] == 'keep'
    assert read_json(store.exceptions_path())['x']['entity_ids'] == ['keep']
    assert read_jsonl(store.log_month_path('2026-01'))[0]['person_ids'] == ['keep']


def test_merge_repoints_and_deduplicates_structured_log_people(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    person = {'id': 'keep', 'role': 'searched', 'how': 'id'}
    append_jsonl(store.log_month_path('2026-01'), {'id': 'log1', 'same_attempt': 'drop',
        'persons': [person, {'id': 'drop', 'role': 'searched', 'how': 'id'}]})
    merge_person(str(tmp_path), 'keep', 'drop')
    row = read_jsonl(store.log_month_path('2026-01'))[0]
    assert row['persons'] == [person]
    assert row['same_attempt'] == 'drop'


def test_merge_refuses_unknown_reference(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    store.save_project({'id': 'test', 'unknown_reference': 'drop'})
    with pytest.raises(ValueError, match='Unresolved person references'):
        merge_person(str(tmp_path), 'keep', 'drop')


def test_merge_refuses_unknown_reference_in_key(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    store.save_project({'id': 'test', 'unknown_map': {'drop': 'value'}})
    with pytest.raises(ValueError, match='Unresolved person references'):
        merge_person(str(tmp_path), 'keep', 'drop')


def test_merge_preserves_name_and_notes(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    for pid, name, note in [('keep', 'Jan Novák', 'first note'), ('drop', 'Johann Novak', 'second note')]:
        path = store.person_shard_path(pid)
        people = read_json(path)
        people[pid].update(full_name=name, notes=note)
        write_json_atomic(path, people)
    merge_person(str(tmp_path), 'keep', 'drop')
    person = read_json(store.person_shard_path('keep'))['keep']
    assert {'name': 'Johann Novak'} in person['name_variants']
    assert 'first note' in person['notes'] and 'second note' in person['notes']


def test_merge_migrated_people_keeps_old_slug(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    for pid, slug, years in [('keep', 'jan-novak', '1834–1907'), ('drop', 'johann-novak', '* 1834')]:
        path = store.person_shard_path(pid)
        people = read_json(path)
        people[pid].update(slug=slug, years_text=years, privacy='default', living_override=False,
                           external_ids={}, full_name='Jan Novák')
        write_json_atomic(path, people)
    merge_person(str(tmp_path), 'keep', 'drop')
    person = read_json(store.person_shard_path('keep'))['keep']
    assert person['slug'] == 'jan-novak'
    assert 'johann-novak' in person['legacy_ids']


def test_merge_refuses_conflicting_person_fields(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    for pid, flag in [('keep', False), ('drop', True)]:
        path = store.person_shard_path(pid)
        people = read_json(path)
        people[pid]['living_override'] = flag
        write_json_atomic(path, people)
    with pytest.raises(ValueError, match='living_override'):
        merge_person(str(tmp_path), 'keep', 'drop')


@pytest.mark.parametrize('first', ['keep', 'drop'])
@pytest.mark.parametrize('reverse', [False, True])
def test_duplicate_relationship_keeps_the_existing_id_in_either_shard_order(tmp_path, monkeypatch, first, reverse):
    parents = [first, 'drop' if first == 'keep' else 'keep']
    make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'},
                   [('parent_child', pid, 'child', 'father') for pid in parents])
    glob = merge_module.glob.glob

    def ordered(pattern, *args, **kwargs):
        paths = glob(pattern, *args, **kwargs)
        return sorted(paths, reverse=reverse) if Path(pattern).parent.name == 'relationships' else paths

    monkeypatch.setattr(merge_module.glob, 'glob', ordered)
    merge_person(str(tmp_path), 'keep', 'drop')
    ids = [rid for path in (tmp_path / 'data' / 'relationships').glob('*.json') for rid in read_json(str(path))]
    assert ids == ['r' + str(parents.index('keep'))]


def test_merge_keeps_relationship_proof_and_notes(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'keep', 'child', 'father'), ('parent_child', 'drop', 'child', 'father')])
    for index, note in enumerate(['first', 'second']):
        path = store.relationship_shard_path('r' + str(index))
        relationships = read_json(path)
        relationships['r' + str(index)].update(notes=note, proof={'summary': 'same'})
        write_json_atomic(path, relationships)
    merge_person(str(tmp_path), 'keep', 'drop')
    rels = [r for p in (tmp_path / 'data' / 'relationships').glob('*.json') for r in read_json(str(p)).values()]
    assert len(rels) == 1 and rels[0]['proof'] == {'summary': 'same'}
    assert 'first' in rels[0]['notes'] and 'second' in rels[0]['notes']


def test_merge_refuses_new_hard_reasoner_violation(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    path = os.path.join(store.data_dir, 'events', 'unlinked', '0.json')
    events = {kind: {'id': kind, 'kind': kind, 'status': 'accepted', 'date': parse_date(date),
                     'participants': [{'person_id': pid, 'role': 'principal'}],
                     'evidence': [{'confidence': 'doc'}]}
              for kind, date, pid in [('birth', '1850', 'keep'), ('death', '1800', 'drop')]}
    write_json_atomic(path, events)
    with pytest.raises(ValueError, match='hard violations'):
        merge_person(str(tmp_path), 'keep', 'drop')
    assert read_json(path) == events


def test_unrelated_existing_graph_anomaly_does_not_block_merge(tmp_path):
    make_workspace(tmp_path, {'keep': 'U', 'drop': 'U', 'a': 'M', 'b': 'M', 'c': 'U'}, [
        ('parent_child', 'a', 'c', 'father'), ('parent_child', 'b', 'c', 'father')])
    merge_person(str(tmp_path), 'keep', 'drop')


def test_unrelated_existing_self_link_does_not_block_merge(tmp_path):
    make_workspace(tmp_path, {'keep': 'U', 'drop': 'U', 'a': 'U'}, [
        ('parent_child', 'a', 'a', '')])
    merge_person(str(tmp_path), 'keep', 'drop')


def test_existing_graph_error_on_dropped_person_is_not_new(tmp_path):
    make_workspace(tmp_path, {'keep': 'U', 'drop': 'U', 'a': 'M', 'b': 'M'}, [
        ('parent_child', 'a', 'drop', 'father'), ('parent_child', 'b', 'drop', 'father')])
    merge_person(str(tmp_path), 'keep', 'drop')


def test_existing_cycle_on_dropped_person_is_not_new(tmp_path):
    make_workspace(tmp_path, {'a': 'U', 'b': 'U', 'z': 'U'}, [
        ('parent_child', 'z', 'b', ''), ('parent_child', 'b', 'z', '')])
    merge_person(str(tmp_path), 'a', 'z')


def test_existing_reasoner_error_on_dropped_person_is_not_new(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    path = os.path.join(store.data_dir, 'events', 'unlinked', '0.json')
    events = {kind: {'id': kind, 'kind': kind, 'status': 'accepted', 'date': parse_date(date),
                     'participants': [{'person_id': 'drop', 'role': 'principal'}],
                     'evidence': [{'confidence': 'doc'}]}
              for kind, date in [('birth', '1850'), ('death', '1800')]}
    write_json_atomic(path, events)
    merge_person(str(tmp_path), 'keep', 'drop')


def test_reasoner_alias_collapses_duplicate_finding_ids(tmp_path, monkeypatch):
    store = make_workspace(tmp_path, {'keep': 'U', 'drop': 'U'})
    before = {'hard': [{'rule_id': 'r', 'entity_ids': ['drop', 'keep'], 'message': 'old'}], 'soft': []}
    after = {'hard': [{'rule_id': 'r', 'entity_ids': ['keep'], 'message': 'old'}], 'soft': []}
    results = iter([before, after])
    monkeypatch.setattr(write_checks, '_findings', lambda *args: next(results))
    monkeypatch.setattr(write_checks, 'sync_db', lambda *args, **kwargs: None)
    write_checks.check_changes(store.root, {}, person_aliases={'drop': 'keep'})


def test_merge_does_not_deduplicate_unrelated_relationships(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'U', 'drop': 'U', 'a': 'M', 'b': 'U'}, [
        ('parent_child', 'a', 'b', 'father'), ('parent_child', 'a', 'b', '')])
    merge_person(str(tmp_path), 'keep', 'drop')
    rels = [r for p in (tmp_path / 'data' / 'relationships').glob('*.json') for r in read_json(str(p)).values()]
    assert len(rels) == 2


def test_merge_refuses_opposing_parent_roles_even_when_sex_unknown(tmp_path):
    make_workspace(tmp_path, {'keep': 'U', 'drop': 'U', 'a': 'U', 'b': 'U'}, [
        ('parent_child', 'keep', 'a', 'father'), ('parent_child', 'drop', 'b', 'mother')])
    with pytest.raises(ValueError, match='Sex conflict'):
        merge_person(str(tmp_path), 'keep', 'drop')


def test_merge_deduplicates_roles_links_and_event_participants(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M', 'child': 'U'}, [
        ('parent_child', 'keep', 'child', 'father'), ('parent_child', 'drop', 'child', '')])
    event = {'id': 'e', 'participants': [{'person_id': 'keep', 'role': 'principal'},
                                         {'person_id': 'drop', 'role': 'principal'}]}
    write_json_atomic(store.event_shard_path(event), {'e': event})
    write_json_atomic(store.legacy_record_links_path(), [{'person_id': 'keep', 'record_id': 'r'},
                                                        {'person_id': 'drop', 'record_id': 'r'}])
    merge_person(str(tmp_path), 'keep', 'drop')
    rels = [r for p in (tmp_path / 'data' / 'relationships').glob('*.json') for r in read_json(str(p)).values()]
    assert len(rels) == 1 and rels[0]['role'] == 'father'
    assert len(read_json(store.event_shard_path(event))['e']['participants']) == 1
    assert len(read_json(store.legacy_record_links_path())) == 1


def test_merge_collapses_participations_that_differ_only_in_fields(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    event = {'id': 'e', 'participants': [
        {'person_id': 'drop', 'role': 'principal', 'name_as_recorded': 'Jon Smyth', 'age_text': '30'},
        {'person_id': 'keep', 'role': 'principal', 'age_text': '31'}]}
    other = {'id': 'f', 'participants': [{'person_id': 'keep', 'role': 'mentioned'},
                                         {'person_id': 'drop', 'role': 'witness', 'note': 'n'}]}
    both = {'id': 'g', 'participants': [{'person_id': 'keep', 'role': 'father'},
                                        {'person_id': 'drop', 'role': 'witness'}]}
    for item in (event, other, both):
        path = store.event_shard_path(item)
        data = read_json(path, {})
        data[item['id']] = item
        write_json_atomic(path, data)
    plan = merge_person(str(tmp_path), 'keep', 'drop', 'duplicate')
    events = read_json(store.event_shard_path(event))
    assert events['e']['participants'] == [
        {'person_id': 'keep', 'role': 'principal', 'age_text': '31', 'name_as_recorded': 'Jon Smyth'}]
    assert read_json(store.event_shard_path(other))['f']['participants'] == [
        {'person_id': 'keep', 'role': 'witness', 'note': 'n'}]
    assert read_json(store.event_shard_path(both))['g']['participants'] == [
        {'person_id': 'keep', 'role': 'father'}, {'person_id': 'keep', 'role': 'witness'}]
    assert plan['participant_conflicts'] == [
        {'id': 'e', 'role': 'principal', 'field': 'age_text', 'kept': '31', 'dropped': '30'}]


def test_merge_collapse_merges_recorded_subfields_and_skips_empty_values(tmp_path):
    store = make_workspace(tmp_path, {'keep': 'M', 'drop': 'M'})
    event = {'id': 'e', 'participants': [
        {'person_id': 'keep', 'role': 'principal', 'recorded': {'given': 'Jon', 'surname': 'Smyth'}},
        {'person_id': 'drop', 'role': 'principal', 'age_text': '', 'note': None,
         'recorded': {'given': 'John', 'surname': 'Smyth', 'house': '12'}}]}
    write_json_atomic(store.event_shard_path(event), {'e': event})
    write_json_atomic(store.record_shard_path('v1'), {'r1': {'id': 'r1', 'participants': [
        {'person_id': 'keep', 'role': 'mentioned'}, {'person_id': 'drop'}]}})
    plan = merge_person(str(tmp_path), 'keep', 'drop', 'duplicate')
    assert read_json(store.event_shard_path(event))['e']['participants'] == [
        {'person_id': 'keep', 'role': 'principal',
         'recorded': {'given': 'Jon', 'surname': 'Smyth', 'house': '12'}}]
    assert read_json(store.record_shard_path('v1'))['r1']['participants'] == [
        {'person_id': 'keep', 'role': 'mentioned'}]
    assert plan['participant_conflicts'] == [
        {'id': 'e', 'role': 'principal', 'field': 'recorded.given', 'kept': 'Jon', 'dropped': 'John'}]


@pytest.mark.parametrize('persons,relationships', [
    ({'keep': 'M', 'drop': 'F'}, []),
    ({'keep': 'U', 'drop': 'U', 'a': 'M', 'b': 'M'}, [('parent_child', 'a', 'keep', 'father'), ('parent_child', 'b', 'drop', 'father')]),
    ({'keep': 'U', 'drop': 'U', 'a': 'F', 'b': 'F'}, [('parent_child', 'a', 'keep', 'mother'), ('parent_child', 'b', 'drop', 'mother')]),
    ({'keep': 'U', 'drop': 'U'}, [('parent_child', 'keep', 'drop', 'father')]),
    ({'keep': 'U', 'drop': 'U'}, [('couple', 'keep', 'drop', '')]),
    ({'keep': 'U', 'drop': 'U', 'a': 'U'}, [('parent_child', 'keep', 'a', ''), ('parent_child', 'a', 'drop', '')]),
])
def test_merge_refuses_invalid_graph(tmp_path, persons, relationships):
    make_workspace(tmp_path, persons, relationships)
    before = {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result = command(tmp_path, 'keep', 'drop')
    assert result.returncode != 0
    assert 'invalid choice' not in result.stderr
    assert before == {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}


def _named(root, keep, drop):
    """keep and drop with these name fields and nothing else."""
    store = make_workspace(root, {'keep': 'M', 'drop': 'M'})
    for pid, names in (('keep', keep), ('drop', drop)):
        path = store.person_shard_path(pid)
        people = read_json(path)
        people[pid].update(names)
        write_json_atomic(path, people)
    return store


def _merged_names(root, store):
    merge_person(str(root), 'keep', 'drop')
    person = read_json(store.person_shard_path('keep'))['keep']
    db = sqlite3.connect(default_db_path(str(root)))
    shown = db.execute("SELECT full_name FROM persons WHERE id = 'keep'").fetchone()[0]
    db.close()
    return person, shown


OTHER = {'given_name': 'B.', 'surname': 'Orle', 'full_name': 'B. Orle'}


@pytest.mark.parametrize('keep,shown', [
    ({'given_name': 'B.', 'surname': 'Moss'}, 'B. Moss'),
    ({'given_name': 'B.', 'surname': 'Moss', 'full_name': ''}, 'B. Moss'),
    ({'surname': 'Moss'}, 'B. Moss'),
    ({'given_name': 'Bert'}, 'Bert Orle'),
])
def test_merge_never_takes_the_other_display_name_over_an_own_name(tmp_path, keep, shown):
    store = _named(tmp_path, keep, OTHER)
    person, name = _merged_names(tmp_path, store)
    assert name == shown and not person.get('full_name')
    assert person['name_variants'] == [{'name': 'B. Orle'}]


def test_merge_gives_a_nameless_person_the_whole_name_of_the_other(tmp_path):
    store = _named(tmp_path, {'surname': ''}, OTHER)
    person, name = _merged_names(tmp_path, store)
    assert name == 'B. Orle' and {k: person[k] for k in OTHER} == OTHER


@pytest.mark.parametrize('keep,expected', [
    ({'full_name': 'B. Orle'}, {'given_name': 'B.', 'surname': 'Orle'}),
    ({'full_name': 'B. Orle', 'given_name': 'B.'}, {'given_name': 'B.', 'surname': 'Orle'}),
    ({'full_name': 'Orle'}, {'surname': 'Orle'}),
    ({'full_name': 'Orle', 'surname': 'Orle'}, {'surname': 'Orle'}),
    ({'full_name': 'B. Moss'}, {}),
    ({'full_name': 'Bert Orle'}, {}),
    ({'full_name': 'Father B. Orle'}, {}),
])
def test_merge_fills_name_parts_only_when_they_spell_the_kept_full_name(tmp_path, keep, expected):
    store = _named(tmp_path, keep, OTHER)
    person, name = _merged_names(tmp_path, store)
    assert name == keep['full_name'] == person['full_name']
    assert {k: person[k] for k in ('given_name', 'surname') if person.get(k)} == expected


def test_rename_keeps_a_name_without_full_name(tmp_path):
    store = _named(tmp_path, {}, {'given_name': 'B.', 'surname': 'Orle'})
    rename_person(str(tmp_path), 'drop', 'renamed')
    person = read_json(store.person_shard_path('renamed'))['renamed']
    assert (person['given_name'], person['surname']) == ('B.', 'Orle')
    assert 'full_name' not in person and 'name_variants' not in person
