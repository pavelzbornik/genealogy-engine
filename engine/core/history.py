"""Canonical research history fields and legacy migration helpers."""
import os
import re
import unicodedata
from collections import defaultdict

from .storage import read_jsonl

OUTCOME_MAP = {'bez_nalezu': 'not_found', 'nalezeno': 'found', 'nalezeno_jinde': 'found_elsewhere',
               'omezene': 'limited', 'smisene': 'mixed', 'neuvedeno': 'unspecified'}
OUTCOMES = frozenset(OUTCOME_MAP.values())


def migrate_history_rows(rows, links, gid_to_pid):
    by_id = defaultdict(set)
    for link in links:
        pid = gid_to_pid.get(link['gid'])
        if pid:
            role = 'searched' if link['role'] == 'hledana' else 'mentioned'
            how = 'name' if link['jak'] == 'jmeno' else 'id'
            by_id[link['id']].add((pid, role, how))
    result = []
    for row in rows:
        entry = {'id': row['id'], 'date': row.get('datum') or '', 'text': row.get('text') or '',
                 'source': '{}#{}'.format(row['soubor'], row['radek']),
                 'persons': [{'id': p, 'role': role, 'how': how} for p, role, how in sorted(by_id[row['id']])],
                 'outcome': OUTCOME_MAP.get(row['vysledek'], 'unspecified'), 'matches_complete': True}
        if row.get('stejny_pokus'):
            entry['same_attempt'] = row['stejny_pokus']
        result.append(entry)
    return result


def _fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text or '') if not unicodedata.combining(c)).lower()


def _stems(word):
    """Folded prefixes that match the inflected forms of a name; a name with a movable -e- has two."""
    word = re.sub(r'ov[aá]$', '', _fold(word))
    if len(word) > 3 and word[-1] in 'aeiouy':
        word = word[:-1]
    if len(word) >= 4 and re.search(r'[^aeiouy]e[kclnr]$', word):
        return word, word[:-2] + word[-1]
    return (word,)


def name_index(persons):
    """Given-name prefix -> surname prefix -> person IDs, so a text costs lookups per word, not per person."""
    result = {}
    for pid, name in persons:
        words = re.findall(r'[^\W\d_]+', re.sub(r'\(.*?\)', '', name or ''))
        if len(words) < 2:
            continue
        givens = _stems(words[0])
        if len(givens[0]) < 2:  # an initial would match almost any word
            continue
        surnames = [words[-1]] + re.findall(r'\(([^\W\d_]{4,})\)', name)
        for surname in {stem for s in surnames if len(s) >= 4 for stem in _stems(s)}:
            for given in givens:
                result.setdefault(given, {}).setdefault(surname, set()).add(pid)
    return result


def _by_prefix(word, table):
    return [table[word[:n]] for n in range(1, len(word) + 1) if word[:n] in table]


def name_mentions(text, index):
    """IDs of persons whose given name stands before their surname, with at most one word between them."""
    text = _fold(text)
    words = [(m.group(), m.start(), m.end()) for m in re.finditer(r'\w+', text)]
    found = set()
    for i, (word, _, end) in enumerate(words):
        for by_surname in _by_prefix(word, index):
            previous_end = end
            for following, start, following_end in words[i + 1:i + 3]:
                if not text[previous_end:start].isspace():
                    break
                found.update(*_by_prefix(following, by_surname))
                previous_end = following_end
    return found


# What a search actually covered. `checked` says what was read: the register's pages, an index, only a catalog, or only
# other researchers' notes and trees (`compiled`). `access` says how the source can be reached.
# Outcome `not_found` is a negative search of records, so it needs at least one index or register read.
COVERAGE_CHECKED = frozenset({'catalog', 'compiled', 'index', 'register'})
COVERAGE_ACCESS = frozenset({'script', 'browser', 'on_request', 'blocked'})
# What the search was for. A baptism counts as birth and a burial as death. Nothing fills this in from free text.
COVERAGE_PURPOSES = ('birth', 'marriage', 'death', 'parents', 'other')
# From `pages` on: what was read, and whether the search worked and was read to the end.
COVERAGE_FIELDS = ('repository', 'collection', 'ref', 'years', 'checked', 'access', 'url', 'note',
                   'purpose', 'pages', 'query', 'control', 'results', 'result_limit', 'rows_reviewed', 'gaps')
# Top-level fields a person may give a log entry. `log fix` changes only some of them.
LOG_FIELDS = frozenset({'id', 'kind', 'same_attempt', 'date', 'text', 'title', 'volume_id', 'scans', 'result', 'outcome',
                        'persons', 'person_ids', 'record_ids', 'coverage', 'census', 'matches_complete'})


def _check_search_details(item):
    if 'purpose' in item:
        purpose = item['purpose']
        if (not isinstance(purpose, list) or not purpose or not all(isinstance(p, str) for p in purpose)
                or not set(purpose) <= set(COVERAGE_PURPOSES) or len(set(purpose)) != len(purpose)):
            raise ValueError('coverage purpose must be a list with each of these at most once: ' + ', '.join(COVERAGE_PURPOSES))
    for key in ('pages', 'query', 'gaps'):
        if key in item and not (isinstance(item[key], str) and item[key].strip()):
            raise ValueError(f'coverage {key} must be nonblank text')
    if 'control' in item:
        control = item['control']
        if (not isinstance(control, dict) or set(control) != {'query', 'found'} or not isinstance(control['found'], bool)
                or not isinstance(control['query'], str) or not control['query'].strip()):
            raise ValueError('coverage control must be {"query": "...", "found": true or false}')
    for key, least in (('results', 0), ('result_limit', 1), ('rows_reviewed', 0)):
        if key in item and (type(item[key]) is not int or item[key] < least):
            raise ValueError(f'coverage {key} must be a whole number, {least} or more')
    for key in ('results', 'result_limit'):
        if key in item and item.get('rows_reviewed', 0) > item[key]:
            raise ValueError(f'coverage rows_reviewed is higher than {key}')


def _incomplete_search(item):
    """Why this item cannot support `not_found`, or None."""
    results, limit, rows = item.get('results'), item.get('result_limit'), item.get('rows_reviewed')
    if 'control' in item and not item['control']['found']:
        return f"the control search {item['control']['query']!r} did not find an entry known to be there"
    if results is not None:
        if rows is None and results:
            return f'{results} results, but rows_reviewed does not say how many were read'
        return f'{rows} of {results} results were reviewed' if results > (rows or 0) else None
    if limit is not None and rows is None:
        return f'result_limit is {limit}, but neither results nor rows_reviewed is given'
    if limit is not None and rows >= limit:
        return f'{rows} results were reviewed, which is the limit, so there may be more; add results if the site reports a total'
    return None


def search_detail_lines(item):
    """What was read, as text lines for `log coverage`. Older items give none."""
    read = [f'{key}: {item[key]}' for key in ('pages', 'gaps') if item.get(key)]
    search = [f"query: {item['query']}"] if item.get('query') else []
    if item.get('control'):
        search.append(f"control: {item['control']['query']} ({'found' if item['control']['found'] else 'not found'})")
    results, limit, rows = item.get('results'), item.get('result_limit'), item.get('rows_reviewed')
    counts = []
    if rows is not None:
        counts.append(f'reviewed {rows}' + (f' of {results}' if results is not None else ''))
    elif results is not None:
        counts.append(f'results {results}')
    if limit is not None:
        counts.append(f'limit {limit}')
    if counts:
        search.append(', '.join(counts))
    purpose = ['purpose: ' + ', '.join(item['purpose'])] if item.get('purpose') else []
    return ['; '.join(part) for part in (purpose, read, search) if part]


def validate_coverage(entry):
    coverage = entry.get('coverage')
    if coverage is None:
        return
    if not isinstance(coverage, list) or not all(isinstance(c, dict) for c in coverage):
        raise ValueError('coverage must be a list of objects')
    for item in coverage:
        unknown = set(item) - set(COVERAGE_FIELDS)
        if unknown:
            raise ValueError('unknown coverage field: ' + ', '.join(sorted(unknown)))
        if not str(item.get('repository') or '').strip():
            raise ValueError('coverage item needs a repository')
        if not isinstance(item.get('checked'), str) or item['checked'] not in COVERAGE_CHECKED:
            raise ValueError('coverage checked must be one of: ' + ', '.join(sorted(COVERAGE_CHECKED)))
        if not isinstance(item.get('access'), str) or item['access'] not in COVERAGE_ACCESS:
            raise ValueError('coverage access must be one of: ' + ', '.join(sorted(COVERAGE_ACCESS)))
        _check_search_details(item)
    if entry.get('outcome') == 'not_found' and not any(c['checked'] in ('index', 'register') for c in coverage):
        raise ValueError('outcome not_found needs a coverage item checked as index or register; '
                         'a search of catalogs or other researchers\' work alone is limited')
    for item in coverage if entry.get('outcome') == 'not_found' else ():
        problem = _incomplete_search(item)
        if problem:
            source = ', '.join(str(item[key]) for key in ('repository', 'collection') if item.get(key))
            raise ValueError(f'outcome not_found: {source}: {problem}. Use limited, or log this source in its own entry')


def apply_log_patch(entry, patch):
    updated = dict(entry)
    for key, value in patch.items():
        if value is None:
            updated.pop(key, None)
        else:
            updated[key] = value
    return updated


def log_history(root, selected=None):
    """Fold revisions by sequence, independent of month order (including backdated and legacy entries)."""
    directory = os.path.join(root, 'data', 'log')
    entries = {}
    changes = defaultdict(list)
    ids, duplicates = set(), set()
    for name in sorted(os.listdir(directory)) if os.path.isdir(directory) else ():
        if not name.endswith('.jsonl') or name.startswith('.tmp_'):
            continue
        for row in read_jsonl(os.path.join(directory, name)):
            lid = row['id']
            if lid in ids:
                duplicates.add(lid)
            ids.add(lid)
            if 'log_target' in row:
                if (not isinstance(row['log_target'], str) or type(row.get('revision')) is not int
                        or row.get('kind') not in ('log_fix', 'log_cancel')
                        or (row['kind'] == 'log_fix' and not isinstance(row.get('patch'), dict))):
                    raise ValueError(f'invalid log revision: {lid}')
                changes[row['log_target']].append(row)
            else:
                entries[lid] = dict(id=lid, file='data/log/' + name, original=row, current=row, history=[])
    # Preserve last-row wins for old imports, but never choose a correction target by file order.
    for lid in duplicates:
        if lid == selected or lid in changes:
            raise ValueError(f'ambiguous log ID: {lid}')
    for target, revisions in changes.items():
        if target not in entries:
            raise ValueError(f'unknown log target: {target}')
        entry = entries[target]
        for change in sorted(revisions, key=lambda r: r['revision']):
            if change['revision'] != len(entry['history']) + 1 or entry['current'] is None:
                raise ValueError(f'conflicting log revisions for {target}')
            entry['history'].append(change)
            entry['current'] = (None if change['kind'] == 'log_cancel'
                                else apply_log_patch(entry['current'], change['patch']))
    return entries, ids


def current_logs(root):
    entries, _ = log_history(root)
    for entry in entries.values():
        if entry['current'] is not None:
            yield entry['file'], entry['current']


def log_coverage(root, access=None, person_id=None):
    """Coverage items from data/log/*.jsonl, oldest first, each with its log ID, date, outcome and searched persons."""
    rows = []
    for _, entry in current_logs(root):
        pids = [p.get('id') for p in entry.get('persons') or [] if p.get('role') == 'searched']
        if person_id and person_id not in pids:
            continue
        for item in entry.get('coverage') or []:
            if access and item.get('access') != access:
                continue
            rows.append(dict(item, log_id=entry.get('id'), date=entry.get('date', ''),
                             outcome=entry.get('outcome', ''), person_ids=pids))
    rows.sort(key=lambda r: (r['date'], r['log_id'] or ''))
    return rows
