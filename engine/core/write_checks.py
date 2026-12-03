"""Validate candidate canonical changes before applying them to a workspace."""
import os
import shutil
import tempfile

from .db import connect_db, sync_db
from .reasoner import run_reasoner
from .storage import CanonicalStore, write_json_atomic


def _findings(db_path, write_results=False):
    con = connect_db(db_path)
    try:
        return run_reasoner(con, write_results=write_results)
    finally:
        con.close()


def check_changes(root, changes, write_file=write_json_atomic, person_aliases=None):
    store = CanonicalStore(root)
    with tempfile.TemporaryDirectory(prefix='engine_check_') as temp:
        for relative, source, kind in store.iter_canonical_files():
            target = os.path.join(temp, *relative.split('/'))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)
        db_path = os.path.join(temp, 'db.sqlite')
        sync_db(temp, db_path=db_path)
        before = _findings(db_path)
        for path, data in changes.items():
            target = os.path.join(temp, os.path.relpath(path, root))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            write_file(target, data)
        sync_db(temp, db_path=db_path)
        after = _findings(db_path)
        aliases = person_aliases or {}
        base = {(f['rule_id'], tuple(sorted({aliases.get(entity, entity) for entity in f['entity_ids']})))
                for f in before['hard'] + before['soft']}
        new = [f for f in after['hard'] if (f['rule_id'], tuple(f['entity_ids'])) not in base]
        if new:
            raise ValueError('New hard violations: ' + '; '.join(f['message'] for f in new))


def refresh_reasoner(root, db_path=None):
    result = sync_db(root, db_path=db_path)
    _findings(result['db_path'], write_results=True)
    return result
