"""The undo record of a merge: which entries it changed, each with its old and its new value.

`data/merges/<merge_id>.json`, version 2:

    {"version": 2, "kind": "person", "keep_id": ..., "drop_id": ..., "timestamp": ..., "actor": ...,
     "changes": {"data/persons/a.json": {"type": "map", "entries": [{"id": "I1", "old": {...}, "new": {...}}]},
                 "data/log/1900-01.jsonl": {"type": "list", "entries": [{"id": "log_1", "index": 4, ...}]}},
     "resolved": {"findings": [...], "problems": [...]}}

An entry without `old` was added by the merge, one without `new` was removed. `equal` counts the rows that had the same
content as `new` right after the merge, when there were several. `created` marks a file the merge made.
`resolved` lists what was wrong before the merge and right after it; an undo may bring that back.
Records without a version hold whole files under `before` and can't be undone.
"""
import datetime
import difflib
import json
import os
import re
import uuid
from collections import Counter

from .storage import read_json, write_json_atomic

VERSION = 2
# Entities other entries refer to, and where they are kept under data/.
TARGETS = {'person': 'persons', 'place': 'places.json', 'address': 'addresses.json', 'record': 'records',
           'event': 'events', 'volume': 'volumes.json', 'organization': 'organizations.json'}
REFERENCE = re.compile(rf"(?:^|_)({'|'.join(TARGETS)})_id(s?)$")


def _key(value):
    """Equal for equal JSON only: unlike `==`, false is not 0."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _row_ids(rows):
    """The ids of a list's rows, or None when they can't tell the rows apart."""
    ids = [row.get('id') if isinstance(row, dict) else None for row in rows]
    return ids if all(isinstance(i, str) for i in ids) and len(set(ids)) == len(ids) else None


def entry_changes(old, new):
    """What turns `old` into `new`, entry by entry. Entries are told apart by id, list rows without one by content."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {'type': 'map', 'entries': [
            {'id': key, **({'old': old[key]} if key in old else {}), **({'new': new[key]} if key in new else {})}
            for key in sorted(old.keys() | new.keys())
            if key not in old or key not in new or old[key] != new[key]]}
    entries = []
    old_ids, new_ids = _row_ids(old), _row_ids(new)
    if old_ids is not None and new_ids is not None:
        after, known = dict(zip(new_ids, new)), set(old_ids)
        for index, (row_id, row) in enumerate(zip(old_ids, old)):
            if row_id not in after:
                entries.append({'id': row_id, 'index': index, 'old': row})
            elif after[row_id] != row:
                entries.append({'id': row_id, 'index': index, 'old': row, 'new': after[row_id]})
        entries += [{'id': row_id, 'index': index, 'new': row}
                    for index, (row_id, row) in enumerate(zip(new_ids, new)) if row_id not in known]
    elif len(old) == len(new):
        entries = [{'index': index, 'old': a, 'new': b} for index, (a, b) in enumerate(zip(old, new)) if a != b]
    else:
        matcher = difflib.SequenceMatcher(None, [_key(r) for r in old], [_key(r) for r in new], autojunk=False)
        for tag, a, a_end, b, b_end in matcher.get_opcodes():
            if tag != 'equal':
                entries += [{'index': index, 'old': old[index]} for index in range(a, a_end)]
                entries += [{'index': index, 'new': new[index]} for index in range(b, b_end)]
    counts = Counter(map(_key, new)) if entries else {}
    for entry in entries:
        if 'new' in entry and counts[_key(entry['new'])] > 1:
            entry['equal'] = counts[_key(entry['new'])]
    return {'type': 'list', 'entries': entries}


def revert_changes(current, change):
    """`current` with the changed entries put back, and the names of those that are no longer as the merge left them."""
    if change['type'] == 'map':
        return _revert_map(current, change['entries'])
    return _revert_list(current, change['entries'])


def _revert_map(current, entries):
    if not isinstance(current or {}, dict):
        return current, ['the whole file']
    result, conflicts = dict(current or {}), []
    for entry in entries:
        key = entry['id']
        if (key in result) != ('new' in entry) or ('new' in entry and _key(result[key]) != _key(entry['new'])):
            conflicts.append(key)
        elif 'old' in entry:
            result[key] = entry['old']
        else:
            del result[key]
    return result, conflicts


def _revert_list(current, entries):
    if not isinstance(current or [], list):
        return current, ['the whole file']
    result, conflicts = list(current or []), []
    by_content, by_id = {}, {}
    for index, row in enumerate(result):
        by_content.setdefault(_key(row), []).append(index)
        if isinstance(row, dict):
            by_id.setdefault(str(row.get('id')), []).append(index)
    counts = {key: len(places) for key, places in by_content.items()}
    removed = set()
    for entry in entries:
        if 'new' not in entry:
            if 'id' in entry and entry['id'] in by_id:
                conflicts.append(entry['id'])
            continue
        # Fewer or more equal rows than the merge left: one was edited or added, and nothing tells which is which.
        places = by_content.get(_key(entry['new']), [])
        if counts.get(_key(entry['new']), 0) != entry.get('equal', 1) or ('id' in entry and len(by_id[entry['id']]) > 1):
            conflicts.append(entry.get('id') or 'row ' + _key(entry['new'])[:160])
            continue
        index = min(places, key=lambda place: abs(place - entry['index']))   # equal rows: the nearest one
        places.remove(index)
        if 'old' in entry:
            result[index] = entry['old']
        else:
            removed.add(index)
    result = [row for index, row in enumerate(result) if index not in removed]
    for entry in sorted((e for e in entries if 'new' not in e), key=lambda e: e['index']):
        result.insert(entry['index'], entry['old'])
    return result, conflicts


def _references(obj):
    """(kind, id) for every field that names another entry."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            match = REFERENCE.search(key)
            kind = match.group(1) if match else 'person' if key == 'founder_ids' else None
            if kind and isinstance(value, str) and value:
                yield kind, value
            elif kind and isinstance(value, list):
                yield from ((kind, item) for item in value if isinstance(item, str))
            elif isinstance(value, (dict, list)):
                yield from _references(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _references(value)


def data_problems(store, files, referrers=None):
    """What is wrong across the files, as text: family graph, dangling references, places, and shared page names.

    References are looked up only in the `referrers` paths, by default in every file.
    """
    from .merge import _graph_errors

    folders = {}
    for path, data in files.items():
        if isinstance(data, dict):
            folders.setdefault(os.path.relpath(path, store.data_dir).replace('\\', '/').split('/')[0], {}).update(data)
    problems = {f"family graph: {error[0]} {' '.join(map(str, error[1:]))}"
                for error in _graph_errors(folders.get('relationships', {}).values())}
    # A person merge doesn't load the registries it leaves alone. A target without any file has no entries.
    known = {kind: folders.get(name) or (read_json(os.path.join(store.data_dir, name)) if '.' in name else None) or {}
             for kind, name in TARGETS.items()}
    for path in files if referrers is None else referrers:
        rel, data = os.path.relpath(path, store.root).replace('\\', '/'), files[path]
        rows = data.items() if isinstance(data, dict) else (
            (row.get('id', '') if isinstance(row, dict) else '', row) for row in data or [])
        for key, row in rows:
            problems.update(f'{rel} {key} names the missing {kind} {target}'
                            for kind, target in _references(row) if target not in known[kind])
    places, addresses = known['place'], known['address']
    for event_id, event in folders.get('events', {}).items():
        place = (addresses.get(event.get('address_id')) or {}).get('place_id')
        if place and event.get('place_id') and event['place_id'] != place:
            problems.add(f"event {event_id} is in {event['place_id']}, but its address is in {place}")
    for place_id in places:
        seen, current = set(), place_id
        while current in places and current not in seen:
            seen.add(current)
            current = places[current].get('parent_place_id')
        if current == place_id and seen:
            problems.add(f'place {place_id} is inside itself')
    slugs = {}
    for person_id, person in known['person'].items():
        if person.get('slug'):
            slugs.setdefault(person['slug'], []).append(person_id)
    problems.update(f"the persons {', '.join(sorted(ids))} share the page name {slug}"
                    for slug, ids in slugs.items() if len(ids) > 1)
    return problems


def stamp():
    return {'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'actor': os.environ.get('USERNAME') or os.environ.get('USER') or 'unknown'}


def record_path(store, merge_id):
    return os.path.join(store.data_dir, 'merges', merge_id + '.json')


def write_record(store, kind, plan, original, files, changed, findings):
    """Save the undo record before the merge writes its files. Returns the merge id."""
    changes = {}
    for path in sorted(changed):
        change = entry_changes(original[path], changed[path])
        if not os.path.exists(path):
            change['created'] = True
        changes[os.path.relpath(path, store.root).replace('\\', '/')] = change
    problems = data_problems(store, original, changed) - data_problems(store, files, changed)
    merge_id = uuid.uuid4().hex
    write_json_atomic(record_path(store, merge_id), dict(
        plan, version=VERSION, kind=kind, **stamp(), changes=changes,
        resolved={'findings': findings or [], 'problems': sorted(problems)}))
    return merge_id
