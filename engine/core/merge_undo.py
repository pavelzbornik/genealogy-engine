"""Undo one merge or rename from its record: put the old entries back and leave everything else alone."""
import contextlib
import glob
import os
import re

from .merge import _write
from .merge_records import VERSION, data_problems, record_path, revert_changes, stamp
from .place_merge import _load, _locations, _log
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import _kind_for_rel, check_changes, refresh_reasoner


def _state(record):
    if record.get('undone'):
        return 'undone'
    if 'version' not in record:
        return 'old format'
    return 'can be undone' if record['version'] == VERSION else 'unknown format'


def list_merges(root, entity_id=None):
    """The recorded merges and renames, oldest first; with an id only those that kept or dropped it."""
    rows = []
    for path in glob.glob(os.path.join(CanonicalStore(root).data_dir, 'merges', '*.json')):
        record = read_json(path)
        if entity_id and entity_id not in (record.get('keep_id'), record.get('drop_id')):
            continue
        rows.append({'merge_id': os.path.basename(path)[:-len('.json')],
                     'kind': record.get('kind', 'person'), **({'renamed': True} if record.get('renamed') else {}),
                     **({'converted': True} if record.get('converted') else {}),
                     **{key: record.get(key) for key in ('keep_id', 'drop_id', 'timestamp', 'reason')},
                     'state': _state(record)})
    return sorted(rows, key=lambda row: (row['timestamp'] or '', row['merge_id']))


def _read_record(store, merge_id):
    path = record_path(store, merge_id)
    if not re.fullmatch(r'[\w-]+', merge_id) or not os.path.isfile(path):
        raise ValueError(f'Unknown merge: {merge_id} (`merge list` shows them)')
    record = read_json(path)
    state = _state(record)
    if state == 'undone':
        raise ValueError(f"Merge {merge_id} was already undone on {record['undone'].get('timestamp')}")
    if state == 'old format':
        raise ValueError(f'Merge {merge_id} was recorded by an older engine as whole files, without the values the '
                         'merge wrote, so it cannot be undone. Do not copy those files back: that would wipe every '
                         'later change in them.')
    if state == 'unknown format':
        raise ValueError(f"Merge {merge_id} has record version {record['version']}; this engine reads version {VERSION}")
    return record


def undo_merge(root, merge_id, reason='', dry_run=False, db_path=None, allow_soft=False):
    """Put back what one merge changed. Refuses, and writes nothing, when an entry was changed again since."""
    store = CanonicalStore(root)
    root = store.root
    with (contextlib.nullcontext() if dry_run else workspace_lock(root)):
        record = _read_record(store, merge_id)
        kind, keep, drop = record['kind'], record['keep_id'], record['drop_id']
        files = _load(store)
        reverted, conflicts, delete, removes = {}, [], set(), set()
        for rel, change in record['changes'].items():
            path = os.path.join(root, *rel.split('/'))
            reverted[path], bad = revert_changes(files.get(path), change)
            conflicts += [f'{rel}: {name}' for name in bad]
            if any('old' not in entry for entry in change['entries']):
                removes.add(path)
            if change.get('created') and not reverted[path]:
                delete.add(path)
        if conflicts:
            raise ValueError('Entries changed after the merge, nothing was undone: ' + '; '.join(conflicts))
        after = {**files, **reverted}
        if record.get('renamed'):
            uses = _locations(root, after, keep)
            if uses:
                raise ValueError(f'{keep} is still used, nothing was undone: ' + ', '.join(uses))
        resolved = record['resolved']
        note = (' This converted record has no exemptions for earlier consistency problems.'
                if record.get('converted') else '')
        problems = data_problems(store, after) - data_problems(store, files) - set(resolved['problems'])
        if problems:
            raise ValueError('The undo would leave the data inconsistent, nothing was undone: '
                             + '; '.join(sorted(problems)) + note)
        checked = {path: data for path, data in reverted.items()
                   if _kind_for_rel(os.path.relpath(path, root)) != 'story'}
        try:
            check_changes(root, checked, write_file=_write, db_path=db_path, allow_soft=allow_soft,
                          known=resolved['findings'])
        except ValueError as exc:
            if note:
                raise ValueError(str(exc) + note) from exc
            raise
        result = {'merge_id': merge_id, 'kind': kind, 'keep_id': keep, 'drop_id': drop, 'reason': reason,
                  'files': sorted(record['changes'])}
        if dry_run:
            return dict(result, dry_run=True)

        # The restored person or registry entry comes first and a renamed id goes last, so an interrupted
        # run leaves no reference without its target.
        registries = (os.path.join(store.data_dir, 'persons'), store.places_path(), store.addresses_path())
        order = sorted(reverted, key=lambda p: (p in removes, not p.startswith(registries), p))
        written = []
        try:
            for path in order:
                if path in delete:
                    os.unlink(path)
                else:
                    _write(path, reverted[path])
                written.append(path)
            write_json_atomic(record_path(store, merge_id), dict(record, undone=dict(stamp(), reason=reason)))
        except Exception:
            for path in reversed(written):
                if path in files:
                    _write(path, files[path])
                else:
                    os.unlink(path)
            raise
        if kind != 'person':   # their merges are in the research log too; the reason stays in the record
            result['log_id'] = _log(store, 'merge', f'Undid the merge of {kind} {drop} into {keep}.')
        try:
            result['sync'] = refresh_reasoner(root, db_path=db_path)
        except Exception as exc:
            result['sync_error'] = str(exc)
        return result
