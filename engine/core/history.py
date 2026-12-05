"""Canonical research history fields and legacy migration helpers."""
import re
import unicodedata
from collections import defaultdict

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


def _stem(word):
    word = re.sub(r'ov[aá]$', '', _fold(word))
    if len(word) > 3 and word[-1] in 'aeiouy':
        word = word[:-1]
    if len(word) >= 4 and re.search(r'[^aeiouy]e[kclnr]$', word):
        return re.escape(word[:-2]) + 'e?' + word[-1]
    return re.escape(word)


def name_index(persons):
    result = defaultdict(list)
    for pid, name in persons:
        words = re.findall(r'[^\W\d_]+', re.sub(r'\(.*?\)', '', name or ''))
        if len(words) < 2:
            continue
        surnames = [words[-1]] + re.findall(r'\(([^\W\d_]{4,})\)', name)
        alternatives = '|'.join(_stem(s) for s in surnames if len(s) >= 4)
        if alternatives:
            pattern = re.compile(r'\b{}\w*\s+(?:\w+\s+)?(?:{})\w*'.format(_stem(words[0]), alternatives))
            result[pattern.pattern[2:4]].append((pid, pattern))
    return result


def name_mentions(text, index):
    text = _fold(text)
    found = set()
    for match in re.finditer(r'\w+', text):
        for pid, pattern in index.get(match.group()[:2], ()):
            if pattern.match(text, match.start()):
                found.add(pid)
    return found


# What a search actually covered. `checked` says how far the search got; `access` says how the source can be reached.
# Outcome `not_found` is a negative search of records, so it needs at least one index or register read.
COVERAGE_CHECKED = frozenset({'catalog', 'index', 'register'})
COVERAGE_ACCESS = frozenset({'script', 'browser', 'on_request', 'blocked'})
COVERAGE_FIELDS = ('repository', 'collection', 'ref', 'years', 'checked', 'access', 'url', 'note')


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
        if item.get('checked') not in COVERAGE_CHECKED:
            raise ValueError('coverage checked must be one of: ' + ', '.join(sorted(COVERAGE_CHECKED)))
        if item.get('access') not in COVERAGE_ACCESS:
            raise ValueError('coverage access must be one of: ' + ', '.join(sorted(COVERAGE_ACCESS)))
    if entry.get('outcome') == 'not_found' and not any(c['checked'] in ('index', 'register') for c in coverage):
        raise ValueError('outcome not_found needs a coverage item checked as index or register; '
                         'a catalog-only search is limited')


def log_coverage(root, access=None, person_id=None):
    """Coverage items from data/log/*.jsonl, oldest first, each with its log ID, date, outcome and searched persons."""
    import os
    from .storage import read_jsonl
    log_dir = os.path.join(root, 'data', 'log')
    rows = []
    names = sorted(n for n in os.listdir(log_dir) if n.endswith('.jsonl')) if os.path.isdir(log_dir) else []
    for name in names:
        for entry in read_jsonl(os.path.join(log_dir, name)):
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
