"""Merge two canonical people, retaining an undo record of the changed entries."""
import copy
import contextlib
import glob
import os
import json
import tempfile
from collections import defaultdict

from .db import sync_db
from .merge_records import record_path, write_record
from .storage import CanonicalStore, read_json, read_jsonl, workspace_lock, write_json_atomic
from .write_checks import check_changes, refresh_reasoner


def _write(path, data):
    if not path.endswith('.jsonl'):
        return write_json_atomic(path, data)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.tmp_', suffix='.jsonl')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            for row in data:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
        os.replace(temporary, path)
    except Exception:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def _unique(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _collapse_participants(participants, keep, drop, owner_id, conflicts):
    """Fold the dropped person's entries into the kept person's entries on one event or record.

    A same-role entry, or an unspecific entry (``mentioned`` or no role) next to a specific role,
    becomes one entry that takes the other's missing fields; where both hold a value, the kept
    person's value wins and the pair is reported in ``conflicts``. Entries with two different
    specific roles stay apart.
    """
    kept = [p for p in participants if isinstance(p, dict) and p.get('person_id') == keep]
    if not kept:
        return participants

    def unspecific(entry):
        return entry.get('role') in (None, '', 'mentioned')

    result = []
    for item in participants:
        if not isinstance(item, dict) or item.get('person_id') != drop:
            result.append(item)
            continue
        role = item.get('role')
        target = next((p for p in kept if p.get('role') == role), None)
        if target is None and unspecific(item):
            target = kept[0]
        if target is None:
            target = next((p for p in kept if unspecific(p)), None)
            if target is not None:
                target['role'] = role
        if target is None:
            result.append(item)
            continue
        _fill_fields(target, item, owner_id, target.get('role'), '', conflicts)
    return result


def _fill_fields(target, source, owner_id, role, prefix, conflicts):
    """Copy fields the target lacks; nested dicts merge key by key, clashes go to ``conflicts``."""
    for key, value in source.items():
        if (not prefix and key in ('person_id', 'role')) or value in (None, '', [], {}):
            continue
        if target.get(key) in (None, '', [], {}):
            target[key] = value
        elif isinstance(target[key], dict) and isinstance(value, dict):
            _fill_fields(target[key], value, owner_id, role, prefix + key + '.', conflicts)
        elif target[key] != value:
            conflicts.append({'id': owner_id, 'role': role, 'field': prefix + key,
                              'kept': target[key], 'dropped': value})


def _shown_name(person):
    return person.get('full_name') or ' '.join(filter(None, (person.get('given_name'), person.get('surname'))))


def _merge_name_status(person, other):
    """Resolve missing names before the general field merge sees either surname as a full name."""
    from .unnamed import name_error

    for p in (person, other):
        if 'name_status' in p and name_error(p):
            raise ValueError("Correct invalid name_status before merging")
    left, right = person.get('name_status'), other.get('name_status')
    if not (left or right):
        return
    if person.get('surname') and other.get('surname') and person['surname'] != other['surname']:
        raise ValueError("Reconcile surnames before merging a person with name_status")
    if left and right:
        if left['kind'] == right['kind'] == 'never_named' and left != right:
            raise ValueError("Reconcile never_named citations before merging")
        if right['kind'] == 'never_named':
            person['name_status'] = right
        if not person.get('surname') and other.get('surname'):
            person['full_name'] = person['surname'] = other['surname']
    else:
        from .writer import _normalize_person_names
        named = _normalize_person_names(other if left else person)
        surname = person.get('surname') or other.get('surname')
        if surname and named.get('surname') and surname != named['surname']:
            raise ValueError("Reconcile surnames before merging a person with name_status")
        surname = surname or named.get('surname')
        if named.get('given_name') or (named.get('full_name') and named['full_name'] != named.get('surname')):
            if (left or right)['kind'] == 'never_named':
                raise ValueError("Correct never_named before merging with a named person")
            if surname and not named.get('surname') and not named.get('given_name'):
                raise ValueError("Set the known name parts before merging with a surname")
            person.pop('name_status', None)
            person['given_name'] = named.get('given_name', '')
            person['surname'] = surname or ''
            person['full_name'] = (_shown_name(named) if named.get('surname') or not surname
                                   else f"{named['given_name']} {surname}")
        else:
            person['name_status'] = left or right
            person['full_name'] = person['surname'] = surname or ''
    # Keep the original in the undo record. The other entry contributes no extra spelling.
    for key in ('name_status', 'given_name', 'surname', 'full_name'):
        other.pop(key, None)


def _name_fields_to_fill(person, other):
    """The name fields the kept person may take from the other one.

    A person with a name of their own never takes `full_name`, which is the name shown. Next to a stored `full_name`,
    a missing part is taken only when the parts then spell exactly that name.
    """
    own = {key: (person.get(key) or '').strip() for key in ('given_name', 'surname', 'full_name')}
    if not any(own.values()):
        return set(own)
    missing = [key for key in ('given_name', 'surname') if not own[key] and other.get(key)]
    if not own['full_name']:
        return set(missing)
    for fill in (missing, ['surname'], ['given_name']):
        if fill and set(fill) <= set(missing):
            parts = [other[key] if key in fill else own[key] for key in ('given_name', 'surname')]
            if ' '.join(' '.join(parts).split()) == ' '.join(own['full_name'].split()):
                return set(fill)
    return set()


def _graph_errors(relationships):
    parents, graph = defaultdict(set), defaultdict(set)
    for rel in relationships:
        if rel.get('kind', 'parent_child') != 'parent_child' or rel.get('status', 'accepted') != 'accepted':
            continue
        a, b, role = rel['from_person_id'], rel['to_person_id'], rel.get('role', '')
        graph[a].add(b)
        if role in ('father', 'mother'):
            parents[b, role].add(a)
    errors = {('parents', child, role) for (child, role), values in parents.items() if len(values) > 1}
    colors = {}
    for node in sorted(graph):
        if colors.get(node):
            continue
        colors[node] = 1
        stack = [(node, iter(sorted(graph[node])))]
        while stack:
            current, children = stack[-1]
            child = next(children, None)
            if child is None:
                colors[current] = 2
                stack.pop()
            elif colors.get(child) == 1:
                cycle_start = next(i for i, (member, _) in enumerate(stack) if member == child)
                errors.add(('cycle', tuple(sorted(member for member, _ in stack[cycle_start:]))))
            elif not colors.get(child):
                colors[child] = 1
                stack.append((child, iter(sorted(graph[child]))))
    return errors


def rename_person(root, old_id, new_id, reason='', dry_run=False, db_path=None):
    """Give a person a new id and move every reference to it. The old id stays in `legacy_ids`."""
    from .writer import id_error
    err = id_error('Person', new_id)
    if err:
        raise ValueError(err['message'])
    return merge_person(root, new_id, old_id, reason, dry_run, db_path, _rename=True)


def merge_person(root, keep, drop, reason='', dry_run=False, db_path=None, _rename=False, allow_soft=False):
    store = CanonicalStore(root)
    with (contextlib.nullcontext() if dry_run else workspace_lock(root)):
        files = {}
        patterns = ('persons/*.json', 'relationships/*.json', 'records/*.json',
                    'events/*/*.json', 'research/items.json', 'legacy_record_links.json',
                    'documents.json', 'branches.json', 'exceptions.json', 'log/*.jsonl')
        for pattern in patterns:
            for path in glob.glob(os.path.join(store.data_dir, *pattern.split('/'))):
                files[path] = read_jsonl(path) if path.endswith('.jsonl') else read_json(path)
        if os.path.isfile(store.project_path):
            files[store.project_path] = read_json(store.project_path)
        kp, dp = store.person_shard_path(keep), store.person_shard_path(drop)
        if _rename:
            if drop not in files.get(dp, {}):
                raise ValueError('Unknown person: ' + drop)
            if any(keep in data for path, data in files.items()
                   if os.path.basename(os.path.dirname(path)) == 'persons'):
                raise ValueError(f'Person {keep} already exists; use person merge to join the two')
            files.setdefault(kp, {})
        original = copy.deepcopy(files)
        if _rename:
            files[kp][keep] = dict(copy.deepcopy(files[dp][drop]), id=keep)
        if keep == drop or keep not in files.get(kp, {}) or drop not in files.get(dp, {}):
            raise ValueError('Two distinct existing persons are required')
        person, other = files[kp][keep], files[dp][drop]
        sex1, sex2 = person.get('sex', 'U'), other.get('sex', 'U')
        if sex1 in ('M', 'F') and sex2 in ('M', 'F') and sex1 != sex2:
            raise ValueError('Sex conflict')
        fs1 = (person.get('external_ids') or {}).get('familysearch')
        fs2 = (other.get('external_ids') or {}).get('familysearch')
        if fs1 and fs2 and fs1 != fs2:
            raise ValueError('Conflicting FamilySearch IDs')
        if not _rename:
            _merge_name_status(person, other)
        conflicts = []
        # A restriction on either side stays. Lifting it is a decision of its own (`person privacy`).
        marks = [p.get('privacy') for p in (person, other) if (p.get('privacy') or 'default') != 'default']
        if marks:
            person['privacy'] = marks[0]
        for key, value in other.items():
            old = person.get(key)
            if key == 'privacy':
                continue
            if key in ('id', 'legacy_ids', 'given_name', 'surname', 'full_name', 'notes', 'name_variants',
                       'slug', 'years_text'):
                continue
            if old is None or value is None or old == '' or value == '' or old == value:
                continue
            if key == 'sex' and 'U' in (old, value):
                continue
            if isinstance(old, list) and isinstance(value, list):
                continue
            if isinstance(old, dict) and isinstance(value, dict):
                conflicts.extend(key + '.' + subkey for subkey in old.keys() & value.keys()
                                 if old[subkey] is not None and value[subkey] is not None
                                 and old[subkey] != value[subkey])
            else:
                conflicts.append(key)
        if conflicts:
            raise ValueError('Conflicting person fields: ' + ', '.join(sorted(conflicts)))
        fill_names = _name_fields_to_fill(person, other)
        other_name = _shown_name(other)
        if other_name and other_name != _shown_name(person):
            person['name_variants'] = _unique((person.get('name_variants') or []) + [{'name': other_name}])
        notes = _unique([note for note in (person.get('notes'), other.get('notes')) if note])
        if notes:
            person['notes'] = '\n\n'.join(notes)
        if _rename:
            # The slug moves with the person, so only the old id becomes a legacy id.
            person['legacy_ids'] = _unique((other.get('legacy_ids') or []) + [drop])
        else:
            person['legacy_ids'] = _unique((person.get('legacy_ids') or []) + [drop]
                                           + ([other['slug']] if other.get('slug') else [])
                                           + (other.get('legacy_ids') or []))
        for key, value in other.items():
            if key in ('id', 'legacy_ids', 'notes'):
                continue
            if key in ('given_name', 'surname', 'full_name') and key not in fill_names:
                continue
            if person.get(key) is None or person.get(key) == '' or (key == 'sex' and person[key] == 'U'):
                person[key] = copy.deepcopy(value)
            elif isinstance(value, list) and isinstance(person[key], list):
                person[key] = _unique(person[key] + value)
            elif isinstance(value, dict) and isinstance(person[key], dict):
                for subkey, subvalue in value.items():
                    person[key].setdefault(subkey, subvalue)
        del files[dp][drop]

        participant_conflicts = []

        def repoint(obj):
            if isinstance(obj, dict):
                for key, val in obj.items():
                    if (key == 'person_id' or key.endswith('_person_id')) and val == drop:
                        obj[key] = keep
                    elif key in ('person_ids', 'founder_ids', 'entity_ids') and isinstance(val, list):
                        obj[key] = _unique([keep if x == drop else x for x in val])
                    elif key == 'persons' and isinstance(val, list) and all(isinstance(p, dict) for p in val):
                        for item in val:
                            if item.get('id') == drop:
                                item['id'] = keep
                            repoint(item)
                        obj[key] = _unique(val)
                    elif key in ('person_map',) and isinstance(val, dict):
                        obj[key] = {k: keep if v == drop else v for k, v in val.items()}
                    elif key == 'branch_redirects' and isinstance(val, dict):
                        redirects = val.get('persons', {})
                        for k, v in redirects.items():
                            if v == drop:
                                redirects[k] = keep
                        repoint(val)
                    elif key == 'participants' and isinstance(val, list):
                        val = _collapse_participants(val, keep, drop, obj.get('id'), participant_conflicts)
                        repoint(val)
                        obj[key] = _unique(val)
                    # SIDE cards: side_notes[].linked and .matches, side_text[].anchor_id
                    elif key == 'anchor_id' and val == drop:
                        obj[key] = keep
                    elif key == 'linked' and isinstance(val, list):
                        obj[key] = _unique([keep if x == drop else x for x in val])
                    elif key == 'matches' and isinstance(val, dict) and drop in val:
                        moved = val.pop(drop)
                        val.setdefault(keep, moved)
                    else:
                        repoint(val)
            elif isinstance(obj, list):
                for val in obj:
                    repoint(val)

        for data in files.values():
            repoint(data)
        links_path = store.legacy_record_links_path()
        if links_path in files and isinstance(files[links_path], list):
            files[links_path] = _unique(files[links_path])

        def leftovers(obj, location=''):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if key == drop:
                        yield location + '/' + str(key)
                    if key not in ('legacy_ids', 'same_attempt'):
                        yield from leftovers(value, location + '/' + str(key))
            elif isinstance(obj, list):
                for index, value in enumerate(obj):
                    yield from leftovers(value, location + '/' + str(index))
            elif obj == drop:
                yield location

        remaining = [os.path.relpath(path, root) + loc for path, data in files.items()
                     for loc in leftovers(data)]
        if remaining:
            raise ValueError('Unresolved person references: ' + ', '.join(remaining))
        rels = []
        for path, data in files.items():
            if os.path.basename(os.path.dirname(path)) == 'relationships':
                rels.extend((path, rid, rel) for rid, rel in data.items())

        def relationship_order(item):
            # The first copy survives. Prefer the link already on the kept person
            # over one moved from the dropped person, regardless of shard order.
            path, rid, _ = item
            before = original[path][rid]
            return drop in (before['from_person_id'], before['to_person_id']), rid

        seen = {}
        for path, rid, rel in sorted(rels, key=relationship_order):
            kind = rel.get('kind', 'parent_child')
            a, b = rel['from_person_id'], rel['to_person_id']
            if a == drop: a = rel['from_person_id'] = keep
            if b == drop: b = rel['to_person_id'] = keep
            previous_rel = original[path][rid]
            if (a == b and kind in ('parent_child', 'couple')
                    and previous_rel['from_person_id'] != previous_rel['to_person_id']):
                raise ValueError('Person cannot be their own parent or partner')
            pair = tuple(sorted((a, b))) if kind == 'couple' else (a, b)
            key = (kind, pair, rel.get('status', 'accepted')) if keep in pair else ('unrelated', path, rid)
            if key in seen:
                existing = seen[key]
                roles = {existing.get('role') or '', rel.get('role') or ''} - {''}
                if len(roles) > 1:
                    raise ValueError('Conflicting relationship roles')
                if roles:
                    existing['role'] = roles.pop()
                conflicts = [field for field in ('proof', 'confidence')
                             if existing.get(field) is not None and rel.get(field) is not None
                             and existing[field] != rel[field]]
                if conflicts:
                    raise ValueError('Conflicting relationship fields: ' + ', '.join(conflicts))
                for field in ('proof', 'confidence'):
                    if existing.get(field) is None and rel.get(field) is not None:
                        existing[field] = copy.deepcopy(rel[field])
                notes = _unique([note for note in (existing.get('notes'), rel.get('notes')) if note])
                if notes:
                    existing['notes'] = '\n\n'.join(notes)
                existing['evidence'] = _unique((existing.get('evidence') or []) + (rel.get('evidence') or []))
                del files[path][rid]
            else:
                seen[key] = rel
        keep_roles = set()
        for rel in seen.values():
            if rel.get('kind', 'parent_child') != 'parent_child' or rel.get('status', 'accepted') != 'accepted':
                continue
            a, b, role = rel['from_person_id'], rel['to_person_id'], rel.get('role', '')
            if role in ('father', 'mother'):
                if a == keep:
                    keep_roles.add(role)
                if a == keep and person.get('sex') == ('F' if role == 'father' else 'M'):
                    raise ValueError('Sex conflict with parent role')
        if len(keep_roles) > 1:
            raise ValueError('Sex conflict with parent roles')
        old_rels = [rel for path, data in original.items()
                    if os.path.basename(os.path.dirname(path)) == 'relationships' for rel in data.values()]
        before_errors = set()
        for error in _graph_errors(old_rels):
            if error[0] == 'parents':
                before_errors.add((error[0], keep if error[1] == drop else error[1], error[2]))
            else:
                before_errors.add(('cycle', tuple(sorted({keep if value == drop else value for value in error[1]}))))
        graph_errors = _graph_errors(seen.values()) - before_errors
        if graph_errors:
            raise ValueError('New invalid family graph: ' + str(sorted(graph_errors)))
        changed = {path: data for path, data in files.items() if data != original[path]}
        resolved = check_changes(root, changed, write_file=_write, person_aliases={drop: keep}, db_path=db_path, allow_soft=allow_soft)
        plan = {'keep_id': keep, 'drop_id': drop, 'reason': reason, **({'renamed': True} if _rename else {}),
                'files': [os.path.relpath(path, root).replace('\\', '/') for path in sorted(changed)],
                **({'participant_conflicts': participant_conflicts} if participant_conflicts else {})}
        if dry_run:
            return plan
        merge_id = write_record(store, 'person', plan, original, files, changed, resolved)
        plan['merge_id'] = merge_id
        written = []
        try:
            for path in sorted(changed, key=lambda p: (os.path.dirname(p) == os.path.join(store.data_dir, 'persons'), p == dp, p)):
                _write(path, changed[path])
                written.append(path)
        except Exception:
            for path in reversed(written):
                _write(path, original[path])
            with contextlib.suppress(OSError):
                os.unlink(record_path(store, merge_id))
            raise
        try:
            plan['sync'] = refresh_reasoner(root, db_path=db_path)
        except Exception as exc:
            plan['sync_error'] = str(exc)
        return plan
