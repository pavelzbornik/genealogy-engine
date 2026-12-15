"""Merge duplicate places and addresses with reference checks and an audit trail."""
import contextlib
import copy
import datetime
import glob
import os
import uuid

from .merge import _unique, _write
from .storage import CanonicalStore, append_jsonl, read_json, read_jsonl, workspace_lock, write_json_atomic
from .write_checks import _kind_for_rel, check_changes, refresh_reasoner

# Fields that must agree when both places have them; a clash means the two are not the same place.
_STRICT = ('country', 'admin_code')
# Fields merged by their own rules below.
_SPECIAL = ('id', 'name', 'aliases', 'legacy_ids', 'slug', 'parent_place_id')


def _load(store):
    """Every canonical data file except the merge audit trail, by absolute path."""
    files = {store.project_path: store.load_project()}
    for path in sorted(glob.glob(os.path.join(store.data_dir, '**', '*.json*'), recursive=True)):
        rel = os.path.relpath(path, store.data_dir).replace('\\', '/')
        if rel.startswith('merges/') or not path.endswith(('.json', '.jsonl')):
            continue
        files[path] = read_jsonl(path) if path.endswith('.jsonl') else read_json(path)
    return files


def _repoint(obj, keep, drop, kind='place'):
    field = kind + '_id'
    if isinstance(obj, dict):
        for key, value in obj.items():
            if (key == field or key.endswith('_' + field)) and value == drop:
                obj[key] = keep
            elif (key in (field + 's', 'entity_ids') or key.endswith('_' + field + 's')) and (
                    isinstance(value, list) and drop in value):
                obj[key] = _unique([keep if item == drop else item for item in value])
            else:
                _repoint(value, keep, drop, kind)
    elif isinstance(obj, list):
        for value in obj:
            _repoint(value, keep, drop, kind)


def _references(obj, place_id, location=''):
    """Paths where the place id still appears as a key or an exact value (``legacy_ids`` excepted)."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == place_id:
                yield location + '/' + str(key)
            if key != 'legacy_ids':
                yield from _references(value, place_id, location + '/' + str(key))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from _references(value, place_id, location + '/' + str(index))
    elif obj == place_id:
        yield location


def _locations(root, files, entity_id):
    out = []
    for path, data in files.items():
        rel = os.path.relpath(path, root).replace('\\', '/')
        out.extend(rel + loc for loc in _references(data, entity_id))
    return out


def _merge_fields(kept, other, keep, drop):
    strict = [key for key in _STRICT if kept.get(key) not in (None, '') and other.get(key) not in (None, '')
              and kept[key] != other[key]]
    if strict:
        raise ValueError('Conflicting place fields: ' + ', '.join(strict))
    if kept.get('parent_place_id') == drop:
        raise ValueError(f'Place {keep} would become its own parent')
    conflicts = []
    for key, value in other.items():
        if key in _SPECIAL or value in (None, '', [], {}):
            continue
        old = kept.get(key)
        if old in (None, '', [], {}):
            kept[key] = copy.deepcopy(value)
        elif isinstance(old, list) and isinstance(value, list):
            kept[key] = _unique(old + copy.deepcopy(value))
        elif isinstance(old, dict) and isinstance(value, dict):
            for subkey, subvalue in value.items():
                if subvalue in (None, '', [], {}):
                    continue
                if old.get(subkey) in (None, '', [], {}):
                    old[subkey] = copy.deepcopy(subvalue)
                elif old[subkey] != subvalue:
                    conflicts.append({'field': key + '.' + subkey, 'kept': old[subkey], 'dropped': subvalue})
        elif old != value:
            conflicts.append({'field': key, 'kept': old, 'dropped': value})
    parent = other.get('parent_place_id')
    if not kept.get('parent_place_id') and parent and parent != keep:
        kept['parent_place_id'] = parent
    elif parent and parent not in (keep, kept.get('parent_place_id')):
        conflicts.append({'field': 'parent_place_id', 'kept': kept.get('parent_place_id'), 'dropped': parent})
    names = [other.get('name')] + list(other.get('aliases') or [])
    aliases = _unique([a for a in list(kept.get('aliases') or []) + names if a and a != kept.get('name')])
    if aliases:
        kept['aliases'] = aliases
    slug = other.get('slug')
    kept['legacy_ids'] = _unique(list(kept.get('legacy_ids') or []) + [drop]
                                 + ([slug] if slug and slug != kept.get('slug') else [])
                                 + list(other.get('legacy_ids') or []))
    return conflicts


def _duplicate_addresses(addresses, keep, drop):
    def house(addr):
        return (addr.get('kind'), str(addr.get('house_number') or addr.get('label') or '').strip().casefold())

    kept = {house(a): aid for aid, a in sorted(addresses.items()) if a.get('place_id') == keep and house(a)[1]}
    return [[kept[house(a)], aid] for aid, a in sorted(addresses.items())
            if a.get('place_id') == drop and house(a) in kept]


def _log(store, kind, text):
    now = datetime.datetime.now(datetime.timezone.utc)
    row = {'id': f"log_{now.strftime('%Y%m%dT%H%M%S%f')}", 'date': datetime.date.today().isoformat(),
           'kind': kind, 'persons': [], 'outcome': 'unspecified', 'text': text}
    append_jsonl(store.log_month_path(row['date'][:7]), row)
    return row['id']


def merge_place(root, keep, drop, reason='', dry_run=False, db_path=None, allow_soft=False):
    """Fold place ``drop`` into ``keep``: move every reference, keep the old name as an alias, delete ``drop``.

    Refuses when the two disagree on country or admin code, when ``keep`` would become its own parent,
    or when ``drop`` still appears somewhere this merge does not know how to move.
    """
    store = CanonicalStore(root)
    places_path = store.places_path()
    with workspace_lock(root):
        files = _load(store)
        places = files.get(places_path) or {}
        if keep == drop or keep not in places or drop not in places:
            raise ValueError('Two distinct existing places are required')
        original = copy.deepcopy(files)
        addresses = files.get(store.addresses_path()) or {}
        duplicates = _duplicate_addresses(addresses, keep, drop)
        conflicts = _merge_fields(places[keep], places[drop], keep, drop)
        del places[drop]
        for data in files.values():
            _repoint(data, keep, drop)
        seen, current = set(), places[keep].get('parent_place_id')
        while current in places and current not in seen:
            if current == keep:
                raise ValueError(f'Merging would put {keep} in a parent cycle')
            seen.add(current)
            current = places[current].get('parent_place_id')
        return _finish_merge(store, files, original, places_path, 'place', keep, drop, reason, dry_run, db_path,
                             allow_soft, field_conflicts=conflicts, duplicate_addresses=duplicates)


def _combine_address(kept, other, prefix=''):
    for key, value in other.items():
        field = prefix + key
        if field == 'id':
            continue
        if key not in kept or kept[key] in (None, '', [], {}):
            kept[key] = value
        elif value in (None, '', [], {}):
            continue
        elif isinstance(kept[key], dict) and isinstance(value, dict):
            _combine_address(kept[key], value, field + '.')
        elif isinstance(kept[key], list) and isinstance(value, list):
            kept[key] = _unique(kept[key] + value)
        elif type(kept[key]) is not type(value) or kept[key] != value:
            raise ValueError(f'Conflicting address field: {field}')


def merge_address(root, keep, drop, reason='', dry_run=False, db_path=None, allow_soft=False):
    from .edits import _registry_entries, _validate_registry_entry

    store = CanonicalStore(root)
    path = store.addresses_path()
    with workspace_lock(root):
        files = _load(store)
        addresses = _registry_entries('addresses', files.get(path, {}))
        if keep == drop or keep not in addresses or drop not in addresses:
            raise ValueError('Two distinct existing addresses are required')
        original = copy.deepcopy(files)
        kept = addresses[keep]
        _combine_address(kept, addresses.pop(drop))
        kept['id'] = keep
        legacy = kept.get('legacy_ids') or []
        if not isinstance(legacy, list):
            raise ValueError('Expected a list of legacy_ids')
        kept['legacy_ids'] = _unique(legacy + [drop])
        event_ids = []
        for source, data in files.items():
            if source.endswith('.jsonl'):
                continue  # Historical references block the merge below.
            _repoint(data, keep, drop, 'address')
            if _kind_for_rel(os.path.relpath(source, root)) == 'events':
                for eid, event in data.items():
                    if event != original[source][eid]:
                        event_ids.append(eid)
                        if (event.get('address_id') == keep and event.get('place_id')
                                and event['place_id'] != kept.get('place_id')):
                            raise ValueError(f'Address {keep} would disagree with the place of event {eid}')
        _validate_registry_entry(store, 'addresses', addresses, keep)
        return _finish_merge(store, files, original, path, 'address', keep, drop, reason, dry_run, db_path,
                             allow_soft, event_ids=sorted(event_ids))


def _finish_merge(store, files, original, registry_path, kind, keep, drop, reason, dry_run, db_path,
                  allow_soft, **details):
    root = store.root
    remaining = _locations(root, files, drop)
    if remaining:
        raise ValueError(f'Unresolved {kind} references: ' + ', '.join(remaining))
    changed = {path: data for path, data in files.items() if data != original[path]}
    checked = {path: data for path, data in changed.items()
               if _kind_for_rel(os.path.relpath(path, root)) != 'story'}
    check_changes(root, checked, write_file=_write, db_path=db_path, allow_soft=allow_soft)
    plan = {'keep_id': keep, 'drop_id': drop, 'reason': reason,
            'files': [os.path.relpath(path, root).replace('\\', '/') for path in sorted(changed)],
            **details}
    if dry_run:
        return dict(plan, dry_run=True, log_id=None)
    audit = dict(plan, kind=kind, timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 actor=os.environ.get('USERNAME') or os.environ.get('USER') or 'unknown',
                 before={os.path.relpath(path, root).replace('\\', '/'): original[path] for path in changed})
    audit_path = os.path.join(store.data_dir, 'merges', uuid.uuid4().hex + '.json')
    write_json_atomic(audit_path, audit)
    written = []
    try:
        # Referrers first, the registry last: an interrupted run leaves both entries intact.
        for path in sorted(changed, key=lambda p: (p == registry_path, p)):
            _write(path, changed[path])
            written.append(path)
    except Exception:
        for path in reversed(written):
            _write(path, original[path])
        with contextlib.suppress(OSError):
            os.unlink(audit_path)
        raise
    text = f'Merged {kind} {drop} into {keep}.' + (f' {reason.strip()}' if (reason or '').strip() else '')
    plan['log_id'] = _log(store, 'merge', text)
    try:
        plan['sync'] = refresh_reasoner(root, db_path=db_path)
    except Exception as exc:
        plan['sync_error'] = str(exc)
    return plan


def remove_place(root, place_id, reason=None, dry_run=False, db_path=None):
    from .edits import remove_registry

    return remove_registry(root, "places", place_id, reason, dry_run, db_path)
