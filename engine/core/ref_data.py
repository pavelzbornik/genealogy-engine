"""Read canonical reference data in the shapes used by older tools."""
from __future__ import annotations

import json
import os
from contextlib import closing

from .db import connect_db, default_db_path
from .edits import upsert_registry
from .storage import read_json


def is_engine_workspace(root):
    return (os.path.isfile(os.path.join(root, 'project.json')) and
            not os.path.exists(os.path.join(root, 'data', 'osoby.py')))


def _db(root, db_path):
    if db_path:
        return os.fspath(db_path)
    default = default_db_path(os.fspath(root))
    alternative = os.path.join(root, 'engine.sqlite')
    return os.fspath(default if os.path.isfile(default) or not os.path.isfile(alternative) else alternative)


def _registry(root, db_path, name):
    path = _db(root, db_path)
    if not os.path.isfile(path):
        return read_json(os.path.join(root, 'data', name + '.json'), {})
    with closing(connect_db(path, read_only=True)) as con:
        result = {}
        for row in con.execute('SELECT * FROM ' + name):
            item = dict(row)
            item.update(json.loads(item.pop('extra_json') or '{}'))
            for key in ('aliases', 'historical_names', 'maps'):
                if key + '_json' in item:
                    item[key] = json.loads(item.pop(key + '_json') or '[]')
            result[item.pop('id')] = item
        return result


def load_places_legacy_shape(root, db_path=None):
    result = {}
    for key, place in _registry(root, db_path, 'places').items():
        item = dict(place)
        name = item.pop('name', None) or key
        for legacy, canonical in (('re', 'declension_re'), ('pozn', 'note'),
                                  ('hist', 'history'), ('historicke', 'historical_names')):
            if canonical in item and item[canonical] is not None:
                item.setdefault(legacy, item[canonical])
        result[name] = item
    return result


def load_volumes_legacy_shape(root, db_path=None):
    result = {}
    for key, volume in _registry(root, db_path, 'volumes').items():
        item = dict(volume)
        for legacy, canonical in (('archiv', 'archive'), ('nazev', 'title'),
                                  ('popis', 'description'), ('odkaz', 'url')):
            if canonical in item:
                item[legacy] = item[canonical]
        if 'nazev' in item:
            item['svazek'] = item['nazev']
        result[key] = item
    return result


def load_records_legacy_shape(root, db_path=None):
    records, transcriptions = [], {}
    with closing(connect_db(_db(root, db_path), read_only=True)) as con:
        for row in con.execute('SELECT * FROM records ORDER BY id'):
            records.append(dict(klic=row['id'], svazek=row['volume_id'], snimek=row['scan'],
                                druh={'birth': 'N', 'baptism': 'N', 'marriage': 'O', 'death': 'Z', 'burial': 'Z', 'census': 'S'}.get(row['kind'], row['kind']),
                                datum=row['date_text'], nazev=row['title'], shrnuti=row['summary'], odkaz=row['url']))
            transcriptions[row['id']] = dict(orig=row['orig_text'], cs=row['translation_text'])
    return records, transcriptions


def load_persons_legacy_shape(root, db_path=None):
    result = {}
    with closing(connect_db(_db(root, db_path), read_only=True)) as con:
        for row in con.execute('''SELECT p.*, c.primary_kekule, c.derived_status, c.in_main_component, c.is_living,
                c.birth_date, c.birth_year, bp.name AS birth_place,
                c.death_date, c.death_year, dp.name AS death_place
                FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id
                LEFT JOIN places bp ON bp.id=c.birth_place_id
                LEFT JOIN places dp ON dp.id=c.death_place_id'''):
            result[row['id']] = dict(id=row['id'], name=row['full_name'], given=row['given_name'],
                surname=row['surname'], kekule=row['primary_kekule'], status=row['derived_status'],
                in_main_component=bool(row['in_main_component']), notes=row['notes'],
                is_living=bool(row['is_living']),
                birth_date=row['birth_date'], birth_year=row['birth_year'], birth_place=row['birth_place'],
                death_date=row['death_date'], death_year=row['death_year'], death_place=row['death_place'], events=[])
        for row in con.execute('''SELECT ep.person_id, ep.role AS participant_role, e.*, pl.name AS place_name FROM event_participants ep
                JOIN events e ON e.id=ep.event_id LEFT JOIN places pl ON pl.id=e.place_id'''):
            if row['person_id'] in result:
                result[row['person_id']]['events'].append(dict(row))
    return result


CZECH_LAYOUT_MARKERS = ("pracovni", "zdroje", "vyrezy", "dokumenty", os.path.join("data", "fary.json"),
                        os.path.join("data", "novinky.md"))


def is_unmigrated_workspace(root):
    """True while a workspace still has any of the Czech folder or file names (issue #17); `migrate` removes them."""
    return any(os.path.exists(os.path.join(root, name)) for name in CZECH_LAYOUT_MARKERS)


def upsert_volume_engine(root, vol_id, entry, db_path=None):
    keys = {'archiv': 'archive', 'nazev': 'title', 'svazek': 'title', 'popis': 'description', 'odkaz': 'url'}
    if not is_unmigrated_workspace(root):   # an unmigrated workspace keeps the snimku key its tools know
        keys['snimku'] = 'scans'
    return upsert_registry(root, 'volumes', vol_id, {keys.get(k, k): v for k, v in entry.items()}, db_path=db_path)


def legacy_ancestors(root, db_path=None):
    """Project numbered ancestors to the facts consumed by legacy reports."""
    result = {}
    for person in load_persons_legacy_shape(root, db_path).values():
        k = person['kekule']
        if not k:
            continue
        facts = []
        for event in person['events']:
            if event['status'] != 'accepted' or event['participant_role'] not in ('principal', 'groom', 'bride'):
                continue
            symbol = {'birth': '*', 'baptism': '*', 'marriage': '×', 'death': '†'}.get(event['kind'])
            if symbol:
                date = event['orig_date'] or event['date_iso'] or str(event['year'] or '')
                if event['date_iso'] and date == event['date_iso']:
                    parts = date.split('-')
                    if len(parts) == 3:
                        date = '%s. %s. %s' % (int(parts[2]), int(parts[1]), parts[0])
                facts.append(' '.join(x for x in (symbol, date, event['place_name'] or '', event['detail']) if x))
        for symbol, field in (('*', 'birth'), ('†', 'death')):
            if not any(f.startswith(symbol) for f in facts) and person[field + '_year']:
                facts.append('%s %s %s' % (symbol, person[field + '_year'], person[field + '_place'] or ''))
        note = person['notes']
        if person['is_living'] and 'Žijící' not in note:
            note = (note + ' Žijící').strip()
        result[k] = {'n': person['name'], 'f': [x.strip() for x in facts], 'st': person['status'], 'note': note}
    return result
