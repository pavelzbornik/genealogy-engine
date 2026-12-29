"""Read-only reports over canonical data and the SQLite projection."""
from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from .calendars import fold_ascii


def _rows(con: sqlite3.Connection, sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    cursor = con.execute(sql, args)
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _json(value: str, default: Any) -> Any:
    try:
        return json.loads(value or '')
    except (ValueError, TypeError):
        return default


def _fold(value: Any) -> str:
    return fold_ascii(str(value or '')).lower()


def show_event(root, event_id):
    """Return the full event even when its status excludes it from person reports."""
    from .edits import _graph_entry
    from .storage import CanonicalStore, workspace_lock

    with workspace_lock(root):
        _, _, event = _graph_entry(CanonicalStore(root), "event", event_id)
        return dict(event, id=event_id, status=event.get("status", "accepted"),
                    participants=event.get("participants", []), evidence=event.get("evidence", []))


def find_persons(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    q = str(query).strip()
    people = _rows(con, 'SELECT p.*, pc.* FROM persons p LEFT JOIN person_computed pc ON pc.person_id=p.id')
    aliases = defaultdict(list)
    for row in _rows(con, 'SELECT legacy_id, person_id FROM person_legacy_ids'):
        aliases[row['person_id']].append(row['legacy_id'])
    exact = []
    for p in people:
        ids = [p['id'], p['slug'], p['familysearch_id']] + aliases[p['id']]
        kekules = _json(p['all_kekules_json'], []) if p['all_kekules_json'] else []
        if p['primary_kekule'] is not None:
            kekules.append(p['primary_kekule'])
        if q.isdigit():
            ids += [str(k) for k in kekules] + [x[2:] for x in aliases[p['id']] if x.startswith('k:')]
        if any(_fold(q) == _fold(i) for i in ids if i is not None):
            exact.append(p)
    if exact:
        return exact
    return [p for p in people if _fold(q) in _fold(p['full_name'] + ' ' + p['name_variants_json'])]


def person_summary(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    """Concise person lookup exposing identifiers, vital years, notes, and parsed external_ids."""
    people = find_persons(con, query)
    out: List[Dict[str, Any]] = []
    for p in people:
        pid = p['id']
        legacy_ids = [
            r['legacy_id']
            for r in _rows(con, 'SELECT legacy_id FROM person_legacy_ids WHERE person_id=? ORDER BY legacy_id', (pid,))
        ]
        out.append({
            'id': pid,
            'slug': p.get('slug'),
            'full_name': p.get('full_name') or '',
            'given_name': p.get('given_name') or '',
            'surname': p.get('surname') or '',
            'maiden_surname': p.get('maiden_surname'),
            'sex': p.get('sex') or 'U',
            'birth_year': p.get('birth_year'),
            'death_year': p.get('death_year'),
            'primary_kekule': p.get('primary_kekule'),
            'familysearch_id': p.get('familysearch_id'),
            'external_ids': _json(p.get('external_ids_json') or '{}', {}),
            'legacy_ids': legacy_ids,
            'name_variants': _json(p.get('name_variants_json') or '[]', []),
            'notes': p.get('notes') or '',
            'profile_url': p.get('profile_url'),
            'recorded_forms': recorded_forms(con, pid),
        })
    return out


def recorded_forms(con: sqlite3.Connection, person_id: str) -> List[Dict[str, Any]]:
    """What each record says about the person (`recorded` on their participations), oldest first."""
    rows = _rows(con, """SELECT e.id AS event_id, e.year, ep.role, ep.recorded_json,
                              (SELECT MIN(ev.record_id) FROM event_evidence ev WHERE ev.event_id = e.id) AS record_id
                       FROM event_participants ep JOIN events e ON e.id = ep.event_id
                       WHERE ep.person_id = ? AND ep.recorded_json IS NOT NULL
                       ORDER BY e.year, e.date_iso, e.id""", (person_id,))
    return [{'record_id': r['record_id'] or r['event_id'], 'event_id': r['event_id'], 'year': r['year'],
             'role': r['role'], 'recorded': _json(r['recorded_json'], {})} for r in rows]


def person_report(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    people = find_persons(con, query)
    if len(people) > 12:
        return [
            {
                **{k: p[k] for k in ('id', 'full_name', 'birth_year', 'death_year', 'primary_kekule', 'familysearch_id')},
                'external_ids': _json(p['external_ids_json'], {}),
            }
            for p in people
        ]
    conflicts = date_conflicts_report(con)
    for p in people:
        pid = p['id']
        p['external_ids'] = _json(p['external_ids_json'], {})
        p['legacy_ids'] = [r['legacy_id'] for r in _rows(con, 'SELECT legacy_id FROM person_legacy_ids WHERE person_id=? ORDER BY legacy_id', (pid,))]
        p['side_notes'] = _json(p['extra_json'], {}).get('side_notes', [])
        p['parents'] = _rows(con, "SELECT p.*, r.role FROM relationships r JOIN persons p ON p.id=r.from_person_id WHERE r.kind='parent_child' AND r.status='accepted' AND r.to_person_id=?", (pid,))
        for parent in p['parents']:
            parent['external_ids'] = _json(parent.get('external_ids_json') or '{}', {})
        p['relationships'] = _rows(con, "SELECT * FROM relationships WHERE status='accepted' AND (from_person_id=? OR to_person_id=?)", (pid, pid))
        p['families'] = []
        for rel in p['relationships']:
            if rel['kind'] != 'couple':
                continue
            spouse_id = rel['to_person_id'] if rel['from_person_id'] == pid else rel['from_person_id']
            spouses = _rows(con, 'SELECT id, full_name FROM persons WHERE id=?', (spouse_id,))
            marriages = _rows(con, "SELECT e.*, pl.name AS place FROM events e JOIN event_participants a ON a.event_id=e.id JOIN event_participants b ON b.event_id=e.id LEFT JOIN places pl ON pl.id=e.place_id WHERE e.kind='marriage' AND e.status='accepted' AND a.person_id=? AND b.person_id=? AND a.role IN ('principal','groom','bride') AND b.role IN ('principal','groom','bride')", (pid, spouse_id))
            children = _rows(con, "SELECT DISTINCT p.id, p.full_name FROM persons p JOIN relationships a ON a.to_person_id=p.id JOIN relationships b ON b.to_person_id=p.id WHERE a.kind='parent_child' AND b.kind='parent_child' AND a.status='accepted' AND b.status='accepted' AND a.from_person_id=? AND b.from_person_id=?", (pid, spouse_id))
            p['families'].append({'spouse': spouses[0] if spouses else {'id': spouse_id}, 'marriages': marriages, 'children': children})
        p['events'] = _rows(con, "SELECT e.*, ep.role FROM events e JOIN event_participants ep ON ep.event_id=e.id WHERE ep.person_id=? AND e.status='accepted' ORDER BY e.year, e.date_iso", (pid,))
        for event in p['events']:
            event['evidence'] = _rows(con, 'SELECT * FROM event_evidence WHERE event_id=?', (event['id'],))
        p['records'] = _rows(con, 'SELECT DISTINCT r.* FROM records r JOIN person_records pr ON pr.record_id=r.id WHERE pr.person_id=?', (pid,))
        private_ids = {row[0] for row in con.execute("SELECT record_id FROM private_record_texts WHERE orig_text != '' OR translation_text != ''")}
        for rec in p['records']:
            rec['transcription_missing'] = not (rec['orig_text'].strip() or rec['translation_text'].strip() or rec['id'] in private_ids)
        history = _rows(con, 'SELECT l.*, lp.how, lp.role FROM search_log l JOIN search_log_persons lp ON lp.log_id=l.id WHERE lp.person_id=? ORDER BY l.log_date, l.id', (pid,))
        p['history'] = {'confirmed': [h for h in history if h['how'] == 'id'], 'possible': [h for h in history if h['how'] == 'name']}
        p['date_conflicts'] = [c for c in conflicts if c['person_id'] == pid]
    return people


def record_report(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    records = _rows(con, 'SELECT r.*, v.title AS volume_title, v.archive AS volume_archive FROM records r LEFT JOIN volumes v ON v.id=r.volume_id WHERE r.id=?', (query,))
    if not records:
        records = [r for r in _rows(con, 'SELECT r.*, v.title AS volume_title, v.archive AS volume_archive FROM records r LEFT JOIN volumes v ON v.id=r.volume_id') if _fold(query) in _fold(r['id'])]
    for r in records:
        private = _rows(con, 'SELECT summary, orig_text, translation_text, title, date_iso, year, date_text '
                             'FROM private_record_texts WHERE record_id=?', (r['id'],))
        if private:
            # A withheld title or date (an unreviewed imported reference) comes back for the author too.
            r.update({k: v for k, v in private[0].items() if v is not None}, private_family_text=True)
    if len(records) > 5:
        return [{k: r[k] for k in ('id', 'title', 'date_iso')} for r in records]
    for r in records:
        r['transcription_missing'] = not (r['orig_text'].strip() or r['translation_text'].strip())
        r['persons'] = _rows(con, 'SELECT DISTINCT p.id, p.full_name FROM persons p JOIN person_records pr ON pr.person_id=p.id WHERE pr.record_id=?', (r['id'],))
        r['history'] = [l for l in _rows(con, 'SELECT * FROM search_log ORDER BY source_file, rowid') if r['id'] in l['text'] or r['id'] in _json(l['record_ids_json'], [])]
    return records


_SCAN_MENTION = re.compile(r'(?i)(?:\bsn\.|\bscans?)\s*(\d+)(?:\s*[-–—]\s*(\d+))?')
_SCAN_RANGE = re.compile(r'(\d+)(?:\s*[-–—]\s*(\d+))?')


def _in_ranges(matches: List[tuple], n: int) -> bool:
    return any(int(a) <= n <= int(b or a) for a, b in matches)


def _same_scan(value: str, scan: str) -> bool:
    """A record's scan "57 (p. 62)" is scan 57; "570" is not."""
    if scan.isdigit():
        m = re.match(r'\s*(\d+)(?!\d)', value or '')
        return bool(m) and int(m.group(1)) == int(scan)
    return (value or '').strip() == scan


def _scan_files(root: str, volume_id: str, scan: str) -> List[str]:
    """Working files under pracovni/ named after the volume and the scan, such as pracovni/<volume>/0057.jpg or
    pracovni/<volume>_57.png: the first number after the volume id is the scan, so a crop of scan 58 named
    <volume>/0058_crop_57.jpg is not scan 57. Hidden folders (download caches) are skipped."""
    base = os.path.join(root, 'pracovni')
    tokens = {volume_id.lower()}
    tail = volume_id.split('_', 1)[-1].lower()
    if len(tail) >= 6:
        tokens.add(tail)   # tools name files after the archive's own id, e.g. the first 8 characters of an ARON apu_id
    found = []
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for name in files:
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, '/')
            low = rel.lower()
            for token in tokens:
                m = re.search(re.escape(token) + r'(?![0-9a-z])(.*)', low)
                if not m:
                    continue
                if scan.isdigit():
                    first = re.search(r'\d+', m.group(1))
                    hit = bool(first) and int(first.group()) == int(scan)
                else:
                    hit = re.search(rf'(?<![\w]){re.escape(scan.lower())}(?![\w])', m.group(1)) is not None
                if hit:
                    found.append(rel)
                    break
    return sorted(found)


def _covers_scan(entry: Dict[str, Any], scan: str) -> bool:
    if not scan.isdigit():
        return (entry.get('scans') or '').strip() == scan
    n = int(scan)
    return (_in_ranges(_SCAN_RANGE.findall(entry.get('scans') or ''), n)
            or _in_ranges(_SCAN_MENTION.findall((entry.get('text') or '') + ' ' + (entry.get('result') or '')), n))


def _scan_check(volume: Dict[str, Any], logs: List[Dict[str, Any]], scan: str, root: Optional[str]) -> Dict[str, Any]:
    """`log` holds entries linked to a record on the scan or tied to this volume by `volume_id` and covering the
    scan; they count for `already_read`. `log_to_check` holds entries that name the volume only in their text and
    mention the scan: the scan number may belong to another volume in the same entry, so they do not count."""
    records = [r for r in volume['records'] if _same_scan(r['scan'], scan)]
    record_ids = {r['id'] for r in records}
    text_matched = {entry['id'] for entry in volume['history'] if entry['volume_id'] in (None, '')}
    fields = ('id', 'log_date', 'scans', 'outcome', 'text')
    log, to_check = [], []
    for entry in logs:
        if record_ids & set(_json(entry.get('record_ids_json'), [])):
            log.append({k: entry[k] for k in fields})
        elif _covers_scan(entry, scan):
            if entry['volume_id'] == volume['id']:
                log.append({k: entry[k] for k in fields})
            elif entry['id'] in text_matched:
                to_check.append({k: entry[k] for k in fields})
    files = _scan_files(root, volume['id'], scan) if root else []
    return {'scan': scan, 'already_read': bool(records or log or files),
            'records': [{k: r[k] for k in ('id', 'scan', 'kind', 'date_text', 'title')} for r in records],
            'log': log, 'log_to_check': to_check, 'files': files}


def volume_report(con: sqlite3.Connection, query: str, scan: Optional[str] = None,
                  root: Optional[str] = None) -> List[Dict[str, Any]]:
    """With `scan`, each volume also gets `scan_check`: the records, log entries and working files for that scan, so
    an agent can tell offline whether the scan was already read before it downloads it again."""
    volumes = _rows(con, 'SELECT * FROM volumes WHERE id=?', (query,))
    if not volumes:
        volumes = [v for v in _rows(con, 'SELECT * FROM volumes') if _fold(query) in _fold(v['id'] + ' ' + v['title'])]
    if len(volumes) > 8:
        return [{k: v[k] for k in ('id', 'title', 'archive')} for v in volumes]
    logs = _rows(con, 'SELECT * FROM search_log ORDER BY source_file, rowid')
    for v in volumes:
        records = _rows(con, 'SELECT * FROM records WHERE volume_id=?', (v['id'],))
        def scan_key(r: Dict[str, Any]) -> tuple:
            m = re.search(r'\d+', r['scan'])
            return (int(m.group()) if m else float('inf'), r['scan'])
        v['records'] = sorted(records, key=scan_key)
        suffix = re.search(r'(\d+)$', v['id'])
        terms = [v['id'], v['title'][:30], v['url']]
        if suffix:
            terms.extend(['id ' + suffix.group(1), suffix.group(1) + '/'])
        v['history'] = []
        for log in logs:
            text = log['text'] + ' ' + log['result']
            if log['volume_id'] == v['id'] or any(t and _fold(t) in _fold(text) for t in terms):
                entry = dict(log)
                entry['scan_ranges'] = re.findall(r'(?i)sn\.\s*\d+(?:\s*[-–—]\s*\d+)?', text)
                entry['verification_note'] = 'Rozsah snímků je nutné ověřit v kontextu.'
                v['history'].append(entry)
        if scan is not None:
            v['scan_check'] = _scan_check(v, logs, str(scan).strip(), root)
    return volumes


def _log_date_key(value: Any) -> str:
    raw = str(value or '').strip()
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', raw)
    if m:
        return raw
    m = re.fullmatch(r'(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})', raw)
    if m:
        return f'{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}'
    return raw


def log_report(con: sqlite3.Connection, refs: Optional[List[str]] = None, last: Optional[int] = None, full: bool = False) -> List[Dict[str, Any]]:
    logs = _rows(con, 'SELECT * FROM search_log ORDER BY log_date, id')
    logs.sort(key=lambda log: (_log_date_key(log.get('log_date')), str(log.get('id') or '')))
    if refs:
        selected = []
        sections = sorted((log for log in logs if log['id'].startswith('rlog_') and log['text'].startswith('## ') and any(not line.startswith('|') and line.strip() for line in log['text'].splitlines()[1:])), key=lambda log: log['id'])
        section_numbers = {log['id']: index for index, log in enumerate(sections, 1)}
        for log in logs:
            for ref in refs:
                match = re.fullmatch(r'§?(\d+)(?:[-–](\d+))?', ref)
                matched = log['id'] == ref
                if match:
                    start, end = int(match.group(1)), int(match.group(2) or match.group(1))
                    if ref.startswith('§'):
                        matched = start <= section_numbers.get(log['id'], -1) <= end
                    else:
                        matched = any(start <= int(n) <= end for n in re.findall(r'(?m)^\|\s*(\d+)[a-z]?\s*\|', log['text']))
                if matched:
                    selected.append(log)
                    break
        logs = selected
    else:
        non_legacy = [log for log in logs if log.get('source_file') != 'data/log/legacy.jsonl']
        if non_legacy:
            logs = non_legacy
    if last is not None:
        logs = logs[-last:] if last > 0 else []
    if not full:
        for log in logs:
            if len(log['text']) > 1200:
                log['text'] = log['text'][:1200] + '…'
    return logs


def place_report(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    places = [p for p in _rows(con, 'SELECT * FROM places') if _fold(query) in _fold(' '.join([p['id'], p['name'], p['aliases_json'], p['historical_names_json']]))]
    for p in places:
        pid = p['id']
        p['jurisdictions'] = _rows(con, 'SELECT * FROM place_jurisdictions WHERE place_id=?', (pid,))
        p['address_count'] = con.execute('SELECT count(*) FROM addresses WHERE place_id=?', (pid,)).fetchone()[0]
        p['events'] = _rows(con, 'SELECT e.*, ep.person_id, pe.full_name, pc.primary_kekule FROM events e LEFT JOIN event_participants ep ON ep.event_id=e.id LEFT JOIN persons pe ON pe.id=ep.person_id LEFT JOIN person_computed pc ON pc.person_id=pe.id WHERE e.place_id=?', (pid,))
        p['records'] = _rows(con, 'SELECT DISTINCT r.* FROM records r JOIN event_evidence ee ON ee.record_id=r.id JOIN events e ON e.id=ee.event_id WHERE e.place_id=?', (pid,))
    return places


def line_report(con: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
    project = _json(row[0], {}) if row else {}
    result = []
    for line in project.get('lineages', []):
        if str(query) not in (str(line.get('legacy_k')), line.get('slug')):
            continue
        item = dict(line)
        k = int(line['legacy_k'])
        ancestors = []
        for p in _rows(con, 'SELECT p.id, p.full_name, pc.* FROM persons p JOIN person_computed pc ON pc.person_id=p.id WHERE pc.is_direct_ancestor=1'):
            ks = _json(p['all_kekules_json'], [])
            if p['primary_kekule'] is not None:
                ks.append(p['primary_kekule'])
            for n in sorted(set(ks)):
                if n >= k and n >> (n.bit_length() - k.bit_length()) == k:
                    person = dict(p, kekule=n, generation=n.bit_length() - 1)
                    person['record_count'] = con.execute('SELECT count(DISTINCT record_id) FROM person_records WHERE person_id=?', (p['id'],)).fetchone()[0]
                    ancestors.append(person)
        item['ancestors'] = sorted(ancestors, key=lambda a: a['kekule'])
        item['branches'] = _rows(con, 'SELECT * FROM branches WHERE line_slug=?', (line['slug'],))
        item['hypotheses'] = [h for h in project.get('hypotheses', []) if h.get('line_k') == k]
        result.append(item)
    return result


def branches_report(con: sqlite3.Connection, slug: Optional[str] = None) -> List[Dict[str, Any]]:
    """Each lineage's derived branches, the entries that name them, and what does not fit."""
    from .branches import derive, load_inputs, protected_years

    inputs = load_inputs(con)
    trees = derive(inputs, hide_year=protected_years(inputs))
    if slug is not None and slug not in trees:
        raise ValueError(f"Unknown lineage: {slug}")
    names = {line.get('slug'): line.get('name') for line in inputs.lineages}
    links = {'unlinked': 'none'}
    return [{
        'lineage': key, 'name': names.get(key) or key, 'people': tree.total, 'on_the_line': len(tree.line),
        'branches': [{
            'slug': b.slug, 'name': b.name, 'people': b.people, 'year_from': b.year_from, 'year_to': b.year_to,
            'link': links.get(b.kind) or ('probable' if b.probable else 'documented'), 'founder': b.root,
            'entry': b.entry, 'part_of': b.parent_slug or None, 'married_in': b.married_in} for b in tree.branches],
        'without_a_place': tree.unplaced,
        'problems': [{'code': p.code, 'message': p.message, 'ids': list(p.ids)} for p in tree.problems],
    } for key, tree in trees.items() if slug in (None, key)]


def format_branches(report: List[Dict[str, Any]]) -> str:
    out: List[str] = []
    for line in report:
        out.append(f"{line['name']} ({line['lineage']}): {line['people']} people with the name, "
                   f"{line['on_the_line']} on the direct line")
        for b in line['branches']:
            years = f"{b['year_from']}–{b['year_to']}" if b['year_from'] else 'no years'
            link = {'none': 'no link to the line'}.get(b['link'], b['link'] + ' link')
            if b['part_of']:
                link = f"part of {b['part_of']}"
            note = '' if b['entry'] else ' (no entry)'
            out.append(f"  {b['slug']}: {b['people']} people, {years}, {link}, {b['name']}{note}")
            out.extend("    engine " + shlex.join(q) for q in b.get("next_queries", []))
        if line['without_a_place']:
            out.append(f"  Entries without a place in the drawing: {', '.join(line['without_a_place'])}")
        out.extend(f"  ! {p['message']} [{', '.join(p['ids'])}]" for p in line['problems'])
    return '\n'.join(out)


def missing_report(con: sqlite3.Connection) -> Dict[str, Any]:
    return {
        'without_transcription': _rows(con, "SELECT id, title FROM records WHERE trim(orig_text)='' AND trim(translation_text)='' "
                                            "AND id NOT IN (SELECT record_id FROM private_record_texts WHERE orig_text != '' OR translation_text != '')"),
        'unlinked_records': _rows(con, "SELECT id, title FROM records WHERE kind <> 'page_text' "
                                       "AND NOT EXISTS (SELECT 1 FROM person_records WHERE record_id=records.id)"),
        'unlinked_logs': _rows(con, 'SELECT id, text FROM search_log WHERE NOT EXISTS (SELECT 1 FROM search_log_persons WHERE log_id=search_log.id) ORDER BY source_file, rowid'),
        'documented_ancestors_without_records': _rows(con, "SELECT p.id, p.full_name FROM persons p JOIN person_computed pc ON pc.person_id=p.id WHERE pc.is_direct_ancestor=1 AND pc.derived_status='doc' AND NOT EXISTS (SELECT 1 FROM person_records pr WHERE pr.person_id=p.id)"),
    }


def status_report(con: sqlite3.Connection) -> Dict[str, int]:
    tables = ('persons', 'person_legacy_ids', 'relationships', 'events', 'records', 'volumes', 'places', 'addresses', 'branches', 'research_items', 'search_log', 'reasoner_findings')
    result = {t: con.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in tables}
    for name, condition in [('main_component', 'in_main_component=1'), ('living', 'is_living=1'), ('outside', 'in_main_component=0'), ('direct_ancestors', 'is_direct_ancestor=1')]:
        result[name] = con.execute('SELECT count(*) FROM person_computed WHERE ' + condition).fetchone()[0]
    return result


IN_PROGRESS_STATUSES = ('probiha', 'cekame')  # research item statuses: in progress, waiting for a reply


def handoff_report(con: sqlite3.Connection, root: str, today: Optional[str] = None) -> Dict[str, Any]:
    """What the next session needs: open research threads, overdue requests, recent log, content warnings."""
    from .audit import run_audit
    from .research import status as research_status

    research = research_status(root, today=today)
    in_progress = [
        {'id': key, 'title': item.get('title') or key, 'status': item.get('status'), 'next_step': item.get('next_step')}
        for key, item in sorted(research['items'].items())
        if item.get('status') in IN_PROGRESS_STATUSES or (item.get('status') != 'uzavreno' and item.get('next_step'))
    ]
    overdue = [
        {'id': key, 'source_id': research['requests'][key].get('source_id'),
         'sent_date': research['requests'][key].get('sent_date'), 'item_ids': research['requests'][key].get('item_ids') or []}
        for key in research['overdue_requests']
    ]
    recent_log = [{'id': log['id'], 'date': log['log_date'], 'outcome': log['outcome'],
                   'text': (log['text'] or '').strip().splitlines()[0] if (log['text'] or '').strip() else ''}
                  for log in log_report(con, last=3)]
    findings = run_audit(con, root, sections=['content'])['findings']
    warnings = [{'code': f['code'], 'message': f['message']} for f in findings if f['severity'] in ('warning', 'error')]
    ready = [{'id': key, 'source_id': research['requests'][key].get('source_id'),
              'item_ids': research['requests'][key].get('item_ids') or []}
             for key in research['request_plan']['send_now']]
    from .desk_queue import DeskQueue
    desk = DeskQueue.peek(root)
    return {'desk': desk, 'in_progress': in_progress, 'overdue_requests': overdue, 'ready_requests': ready,
            'request_warnings': research['request_warnings'], 'recent_log': recent_log,
            'content_warnings': warnings}


def format_handoff(report: Dict[str, Any]) -> str:
    out = []
    desk = report.get("desk", {})
    if desk.get("warning"):
        out.append(desk["warning"])
    tasks = desk.get("tasks", [])
    if tasks:
        out.append("## Next session")
        for position, task in enumerate(tasks, 1):
            out.append(f"{position}. {task['item_id']} [{task['status']}] {task['source']} · {task['instruction']}")
        out.append("")
    out.append('## In progress')
    out += [f"- {i['id']} ({i['status']}): {i['title']}" + (f" -> next: {i['next_step']}" if i['next_step'] else '')
            for i in report['in_progress']] or ['- nothing open']
    out += ['', '## Overdue requests (sent more than 30 days ago, no reply)']
    out += [f"- {r['id']} to {r['source_id']}, sent {r['sent_date']} (items: {', '.join(r['item_ids'])})"
            for r in report['overdue_requests']] or ['- none']
    out += ['', '## Requests ready to send (drafted or planned, nothing to wait for)']
    out += [f"- {r['id']} to {r['source_id']} (items: {', '.join(r['item_ids'])})"
            for r in report.get('ready_requests', [])] or ['- none']
    if report.get('request_warnings'):
        out += ['', '## Request warnings']
        out += [f"- {w}" for w in report['request_warnings']]
    out += ['', '## Recent log']
    out += [f"- {log['date']} [{log['outcome']}] {log['text']}" for log in report['recent_log']] or ['- empty']
    out += ['', '## Content warnings']
    out += [f"- {w['code']}: {w['message']}" for w in report['content_warnings']] or ['- none']
    out.extend("engine " + shlex.join(q) for q in report.get("next_queries", []))
    return '\n'.join(out) + '\n'


def date_conflicts_report(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = _rows(
        con,
        "SELECT ep.person_id, p.full_name, e.kind, e.date_iso, e.id, e.status, e.source_file "
        "FROM events e JOIN event_participants ep ON ep.event_id=e.id "
        "JOIN persons p ON p.id=ep.person_id "
        "WHERE ep.role IN ('principal', 'subject', 'child') "
        "AND e.kind IN ('birth','baptism','death','burial')",
    )
    groups = defaultdict(list)
    for row in rows:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', row['date_iso'] or ''):
            groups[(row['person_id'], 'birth' if row['kind'] in ('birth', 'baptism') else 'death')].append(row)
    return [{'person_id': pid, 'kind': kind, 'events': events} for (pid, kind), events in groups.items() if len({e['date_iso'] for e in events}) > 1]


_PARENT_CUE = re.compile(r'\b(?:dcera|syn|dite|daughter of|son of|tochter (?:des|der)|sohn (?:des|der)|otcem|matkou|rodici (?:byli|jsou))\b|\b(?:otec|matka|rodice|father|mother|parents?|vater|mutter)\s*:|\[(?:otec|matka|rodice|father|mother|parents|vater|mutter)\]')


def missing_parents_report(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    people = _rows(con, "SELECT p.id, p.full_name, pc.in_main_component, (SELECT count(DISTINCT from_person_id) FROM relationships WHERE kind='parent_child' AND status='accepted' AND to_person_id=p.id) AS parent_count FROM persons p JOIN person_computed pc ON pc.person_id=p.id WHERE pc.is_living=0")
    result = []
    for p in people:
        if p['parent_count'] >= 2:
            continue
        sources = []
        for r in _rows(con, 'SELECT DISTINCT r.* FROM records r JOIN person_records pr ON pr.record_id=r.id WHERE pr.person_id=?', (p['id'],)):
            best = None
            for text in (r['orig_text'], r['translation_text'], r['summary']):
                for part in re.split(r'[\n|]+', text or ''):
                    excerpt = ' '.join(part.split())
                    normalized = _fold(excerpt)
                    for m in _PARENT_CUE.finditer(normalized):
                        name = _fold(re.sub(r'\s*\([^)]*\)', '', p['full_name'])).strip()
                        named = len(name.split()) >= 2 and not m.group().endswith((':', ']')) and name in normalized[max(0, m.start()-120):m.start()]
                        if best is None or (named and not best['named_near_cue']):
                            best = {'record_id': r['id'], 'title': r['title'], 'url': r['url'], 'excerpt': excerpt[max(0, m.start()-120):m.end()+220], 'named_near_cue': named}
            if best:
                sources.append(best)
        if sources:
            p['sources'] = sorted(sources, key=lambda s: (not s['named_near_cue'], s['record_id']))
            p['named_near_cue'] = p['sources'][0]['named_near_cue']
            result.append(p)
    return sorted(result, key=lambda p: (not p['named_near_cue'], not p['in_main_component'], p['parent_count'], _fold(p['full_name']), p['id']))


_LINK_STRENGTH = {'doc': 0, 'prob': 1, 'fam': 2, 'mh': 3, 'none': 4}
_ADOPTIVE_ROLES = ('adoptive_father', 'adoptive_mother')


class _DirectLine:
    """The root person's ancestors and the accepted links between them, walked upward from the root, or anyone's
    ancestors with `start`.

    `links` holds one entry per child and parent with the best confidence of its evidence (`none` without any).
    A link is `sound` when it is documented, or when child and parent are both living and only the family can vouch
    for it (`fam` or no evidence, `living_family`). It is `known` when it is sound, or when the family vouches (`fam`)
    for the root person's parents and grandparents; charts draw it solid. `disputed` maps (child, role) to the disputed parents."""

    def __init__(self, con: sqlite3.Connection, start: Optional[str] = None):
        row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
        self.root = (_json(row[0], {}) if row else {}).get('root_person_id')
        self.people = {p['id']: dict(p, kekules=_json(p['kekules'], [])) for p in _rows(
            con, "SELECT p.id, p.full_name, pc.all_kekules_json AS kekules, pc.is_living FROM persons p "
                 "JOIN person_computed pc ON pc.person_id=p.id" + ("" if start else " WHERE pc.is_direct_ancestor=1"))}
        self.start = start or self.root
        if self.start not in self.people:
            raise ValueError(f'Unknown person: {start}' if start else 'project.json needs a root_person_id that names a person in the tree')
        evidence: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for ev in _rows(con, 'SELECT relationship_id, record_id, confidence FROM relationship_evidence ORDER BY rowid'):
            evidence[ev['relationship_id']].append(ev)
        self.disputed: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
        best: Dict[tuple, Dict[str, Any]] = {}
        for r in _rows(con, "SELECT r.id, r.from_person_id AS parent, r.to_person_id AS child, r.role, r.status, "
                            "p.full_name FROM relationships r JOIN persons p ON p.id=r.from_person_id "
                            "WHERE r.kind='parent_child' AND r.status IN ('accepted', 'disputed') ORDER BY r.id"):
            child, parent = r['child'], r['parent']
            if child not in self.people or r['role'] in _ADOPTIVE_ROLES:
                continue
            if r['status'] == 'disputed':
                self.disputed[(child, r['role'])].append(
                    {'id': parent, 'full_name': r['full_name'], 'relationship_id': r['id']})
                continue
            if parent not in self.people:
                continue
            found = evidence[r['id']]
            confidence = min((ev['confidence'] if ev['confidence'] in _LINK_STRENGTH else 'none' for ev in found),
                             key=_LINK_STRENGTH.get, default='none')
            old = best.get((child, parent))
            if old and _LINK_STRENGTH[old['confidence']] <= _LINK_STRENGTH[confidence]:
                continue
            family = (confidence in ('fam', 'none') and bool(self.people[child]['is_living'])
                      and bool(self.people[parent]['is_living']))
            best[(child, parent)] = {
                'relationship_id': r['id'], 'child': child, 'parent': parent, 'role': r['role'],
                'confidence': confidence, 'living_family': family, 'sound': confidence == 'doc' or family,
                'record_ids': list(dict.fromkeys(ev['record_id'] for ev in found if ev['record_id']))}
        near = {self.root} | {link['parent'] for link in best.values() if link['child'] == self.root}
        for link in best.values():
            link['known'] = link['sound'] or link['confidence'] == 'fam' and link['child'] in near
        self.up: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for link in best.values():
            self.up[link['child']].append(link)
        reached = self.above(self.start) | {self.start}
        self.links = [link for link in best.values() if link['child'] in reached]

    def number(self, pid: str) -> float:
        return min(self.people[pid]['kekules'], default=float('inf'))

    def above(self, pid: str, only: Optional[str] = None, without: Any = ()) -> set:
        """`pid` and everyone above, without the person the walk starts from. `only` keeps to `sound` or `known` links,
        and the walk goes neither to nor past the people in `without`."""
        seen, stack = {pid}, [pid]
        while stack:
            for link in self.up.get(stack.pop(), ()):
                if link['parent'] not in seen and link['parent'] not in without and (only is None or link[only]):
                    seen.add(link['parent'])
                    stack.append(link['parent'])
        return seen - {self.start}

    def weakest(self) -> Dict[str, Optional[Dict[str, Any]]]:
        """For each person, the weakest link on the route to the root whose weakest link is strongest, or None when
        that route is sound. Of equally weak links the one nearest the root, which has more ancestors above it."""
        found: Dict[str, Optional[Dict[str, Any]]] = {}
        for allowed in range(len(_LINK_STRENGTH)):
            first: Dict[str, Optional[Dict[str, Any]]] = {self.start: None}
            queue = [self.start]
            for child in queue:
                for link in self.up.get(child, ()):
                    strength = 0 if link['sound'] else _LINK_STRENGTH[link['confidence']]
                    if strength <= allowed and link['parent'] not in first:
                        first[link['parent']] = first[child] or (link if strength and strength == allowed else None)
                        queue.append(link['parent'])
            for pid, link in first.items():
                found.setdefault(pid, link)
        return found

    def person(self, pid: str) -> Dict[str, Any]:
        return {k: self.people[pid][k] for k in ('id', 'full_name', 'kekules')}


def weak_links_report(con: sqlite3.Connection, limit: Optional[int] = None) -> Dict[str, Any]:
    """Doubtful child-to-parent links on the direct line, those with the most ancestors depending on them first.

    An ancestor depends on a link when it lies above the link and no route of sound links reaches it. Links without
    evidence are listed apart. `limit` cuts both lists; the summary always covers everything."""
    if limit is not None and limit < 0:
        raise ValueError('--limit must be 0 or more')
    line = _DirectLine(con)
    documented = line.above(line.start, only='sound')
    ranked, no_evidence = [], []
    for link in line.links:
        if link['sound']:
            continue
        (no_evidence if link['confidence'] == 'none' else ranked).append({
            'relationship_id': link['relationship_id'],
            'child': line.person(link['child']), 'parent': line.person(link['parent']), 'role': link['role'],
            'confidence': link['confidence'], 'ancestors_behind': len(line.above(link['parent']) - documented),
            'record_ids': link['record_ids'],
            'disputed': [d for d in line.disputed[(link['child'], link['role'])] if d['id'] != link['parent']]})
    for links in (ranked, no_evidence):
        links.sort(key=lambda x: (-x['ancestors_behind'], line.number(x['child']['id']),
                                  line.number(x['parent']['id']), x['relationship_id']))
    return {
        'summary': {'ancestors': len(line.above(line.start)), 'documented_only': len(documented),
                    'weak': len(ranked), 'no_evidence': len(no_evidence),
                    'living_family_knowledge': sum(link['living_family'] for link in line.links)},
        'links': ranked[:limit], 'no_evidence': no_evidence[:limit]}


def _count(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def _with_number(person: Dict[str, Any]) -> str:
    return f"{person['full_name']} ({', '.join([f'K{k}' for k in person['kekules']] + [person['id']])})"


def link_text(link: Dict[str, Any]) -> str:
    return f"{_with_number(link['child'])} -> {link['role']} {_with_number(link['parent'])}"


def format_weak_links(report: Dict[str, Any]) -> str:
    summary = report['summary']
    out = [f"Ancestors reached through documented links only: {summary['documented_only']} of {summary['ancestors']}"]
    counts = [_count(x['ancestors_behind'], 'ancestor', 'ancestors') for x in report['links'] + report['no_evidence']]
    width = max(map(len, counts), default=0)
    for key, total, title in (('links', summary['weak'], 'Doubtful links, most dependent ancestors first'),
                              ('no_evidence', summary['no_evidence'], 'Links with no evidence')):
        if not total:
            continue
        out += ['', f'{title} ({total})']
        for x in report[key]:
            confidence = '' if x['confidence'] == 'none' else x['confidence']
            start = f"  {_count(x['ancestors_behind'], 'ancestor', 'ancestors'):<{width}}  {confidence:<4}  "
            out.append(start + link_text(x))
            out += [' ' * len(start) + f"disputed {x['role']}: {d['full_name']} ({d['id']})" for d in x['disputed']]
        if total > len(report[key]):
            out.append(f'  ... and {total - len(report[key])} more')
    if not summary['weak'] and not summary['no_evidence']:
        out[0] += '. No doubtful parent links on the direct line.'
    living = summary['living_family_knowledge']
    if living:
        out += ['', _count(living, 'link between living people rests on family knowledge and is not ranked.',
                           'links between living people rest on family knowledge and are not ranked.')]
    return '\n'.join(out)


_END_GROUPS = {'no_item': 'No research item', 'open_item': 'Open item', 'closed_items': 'Only closed items',
               'unnamed': 'Parent unnamed in the records'}
_ITEM_STATUS = {'k_provereni': 'to check', 'probiha': 'in progress', 'cekame': 'waiting for a reply',
                'uzavreno': 'closed'}
_CLOSING_REASON = {'vyreseno': 'solved', 'vyloucena': 'ruled out', 'vycerpano': 'sources exhausted',
                   'odlozeno': 'postponed'}


def _searches(con: sqlite3.Connection) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Logged searches per person, oldest first: `confirmed` names them by id, `possible` only matches the name."""
    from .db import _INTERNAL_LOG_KINDS

    rows = _rows(con, "SELECT lp.person_id, l.id, l.log_date AS date, l.outcome, l.volume_id, l.kind, "
                      "max(lp.how = 'id') AS by_id FROM search_log l JOIN search_log_persons lp ON lp.log_id=l.id "
                      "GROUP BY lp.person_id, l.id")
    out: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: {'confirmed': [], 'possible': []})
    for r in sorted(rows, key=lambda r: (_log_date_key(r['date']), r['id'])):
        if r['kind'] not in _INTERNAL_LOG_KINDS:
            out[r['person_id']]['confirmed' if r['by_id'] else 'possible'].append(
                {k: r[k] for k in ('id', 'date', 'outcome', 'volume_id')})
    return out


def line_ends_report(con: sqlite3.Connection, root: str) -> Dict[str, Any]:
    """Deceased people on the direct line without an accepted father or mother, those without a research item first.

    An end whose missing parents are all marked as unnamed in the records is explained, so it comes last."""
    from .research import status as research_status

    return line_ends_for_items(con, research_status(root)['items'])


def line_ends_for_items(con, questions):
    """Use the same line-end definitions for canonical and projected questions."""
    line = _DirectLine(con)
    weakest, searches = line.weakest(), _searches(con)
    items: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for key, item in sorted(questions.items()):
        closed = item.get('status') == 'uzavreno'
        for pid in dict.fromkeys(item.get('person_ids') or []):
            items[pid].append({'id': key, 'title': item.get('title') or key, 'status': item.get('status') or '',
                               'reason': item.get('reason') if closed else None, 'next_step': item.get('next_step')})
    extras = dict(con.execute('SELECT id, extra_json FROM persons'))
    ends, living = [], 0
    for pid in weakest:
        roles = {link['role'] for link in line.up.get(pid, ())}
        missing = [role for role in ('father', 'mother') if role not in roles]
        if not missing:
            continue
        if line.people[pid]['is_living']:
            living += 1
            continue
        marks = _json(extras[pid], {}).get('unnamed_parents') or {}
        linked = sorted(items[pid], key=lambda i: i['status'] == 'uzavreno')
        if all(marks.get(role) for role in missing):
            group = 'unnamed'
        elif not linked:
            group = 'no_item'
        else:
            group = 'closed_items' if linked[0]['status'] == 'uzavreno' else 'open_item'
        link = weakest[pid]
        ends.append({
            'person': line.person(pid), 'group': group,
            'missing': [{'role': role, 'unnamed': marks.get(role), 'disputed': line.disputed[(pid, role)]}
                        for role in missing],
            'weakest_link': link and {'relationship_id': link['relationship_id'], 'child': line.person(link['child']),
                                      'parent': line.person(link['parent']), 'role': link['role'],
                                      'confidence': link['confidence']},
            'items': linked, 'searches': searches[pid]})
    order = list(_END_GROUPS)
    ends.sort(key=lambda e: (order.index(e['group']), line.number(e['person']['id']), e['person']['id']))
    return {'summary': {'ends': len(ends), **{g: sum(e['group'] == g for e in ends) for g in order},
                        'living_without_parent': living}, 'ends': ends}


def chart_steps(con: sqlite3.Connection, start: str, without: Any = ()) -> Dict[str, Any]:
    """What an ancestor chart from `start` shows of its links: `links` maps (child, parent) to `doc`, `known`, `prob`,
    `fam`, `mh` or `none`, and `uncertain` holds the ancestors whom no route of `doc` and `known` links reaches. A shared chart leaves out some people with
    everyone above them (`without`); a route through them must not show in how the others are drawn."""
    line = _DirectLine(con, start)
    everyone = line.above(start, without=without)
    return {'links': {(x['child'], x['parent']): 'doc' if x['confidence'] == 'doc' else 'known' if x['known']
                      else x['confidence'] for x in line.links},
            'uncertain': everyone - line.above(start, only='known', without=without), 'ancestors': len(everyone)}


_YEARS_RE = re.compile(r'(\d{4})(?:\s*[-\u2013]\s*(\d{4}))?')


def _years_read(coverage: Any) -> str:
    """The years of a search as at most two ranges, or nothing when they are not all plain years."""
    spans = []
    for source in coverage if isinstance(coverage, list) else ():
        found = _YEARS_RE.fullmatch(str((source.get('years') if isinstance(source, dict) else None) or '').strip())
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (1, 0)
        if first > last:
            return ''
        spans.append((first, last))
    merged: List[List[int]] = []
    for first, last in sorted(spans):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return '' if len(merged) > 2 else ', '.join(str(a) if a == b else f'{a}\u2013{b}' for a, b in merged)


def line_end_reasons(con: sqlite3.Connection, root: str, quiet_logs: Any = (), quiet_items: Any = ()
                     ) -> Dict[str, Dict[str, Any]]:
    """For each person `line_ends_report` lists: the missing parents and why the line stops, as a code that a page or a
    chart words for its readers. No title, note or log text is in it, because those can name people.

    `code` is `unnamed`, `waiting`, `in_progress`, `exhausted`, `not_found` (with the `years` of the latest search),
    `searched`, `to_check` or `no_search`, and None when nothing certain can be said or it must not be shown. Nobody
    knows whether an item or a search was about the parents. Restricted people are left out. The searches and items in
    `quiet_logs` and `quiet_items` give no reason, and nobody is said to have none because of them."""
    import datetime

    from .ancestry_visibility import hidden_events, unnamed_visible
    from .publication_privacy import is_restricted

    today = datetime.date.today().year
    out: Dict[str, Dict[str, Any]] = {}
    for end in line_ends_report(con, root)['ends']:
        pid, missing = end['person']['id'], [m['role'] for m in end['missing']]
        row = _rows(con, 'SELECT p.privacy, p.extra_json, pc.is_living, pc.birth_year, pc.primary_kekule FROM persons p '
                         'JOIN person_computed pc ON pc.person_id=p.id WHERE p.id=?', (pid,))[0]
        if is_restricted(row):
            continue
        items = [i for i in end['items'] if i['id'] not in quiet_items]
        searches = {how: [x for x in found if x['id'] not in quiet_logs] for how, found in end['searches'].items()}
        silent = any(len(searches[how]) < len(found) for how, found in end['searches'].items())
        states = {i['status'] for i in items}
        latest = searches['confirmed'][-1] if searches['confirmed'] else None
        code, years = None, ''
        if hidden_events(row)[0]:
            pass    # the years of a search would give the restricted birth away
        elif end['group'] == 'unnamed':
            code = 'unnamed' if all(unnamed_visible(row, role, today) for role in missing) else None
        elif 'cekame' in states:
            code = 'waiting'
        elif 'probiha' in states:
            code = 'in_progress'
        elif any(i['reason'] == 'vycerpano' for i in items):
            code = 'exhausted'
        elif latest and latest['outcome'] == 'not_found':
            code = 'not_found'
            years = _years_read(_json(con.execute('SELECT coverage_json FROM search_log WHERE id=?', (latest['id'],)).fetchone()[0], []))
        elif latest:
            code = 'searched'
        elif 'k_provereni' in states:
            code = 'to_check'
        elif not searches['possible'] and not silent:
            code = 'no_search'
        out[pid] = {'missing': missing, 'code': code, 'years': years}
    return out


def _end_lines(end: Dict[str, Any]) -> List[str]:
    missing = end['missing']
    marked = [m for m in missing if m['unnamed']]
    text = f"  {_with_number(end['person'])}: {' and '.join(m['role'] for m in missing)} missing"
    if marked:
        records = list(dict.fromkeys(m['unnamed'].get('record_id') or '?' for m in marked))
        who = 'both ' if len(marked) == 2 else f"{marked[0]['role']} " if len(missing) == 2 else ''
        text += f", {who}marked as unnamed ({'record' if len(records) == 1 else 'records'} {', '.join(records)})"
    out = [text]
    out += [f"    disputed {m['role']}: {d['full_name']} ({d['id']})" for m in missing for d in m['disputed']]
    link = end['weakest_link']
    if link:
        confidence = 'no evidence' if link['confidence'] == 'none' else link['confidence']
        out.append(f"    weakest link to the root: {confidence}, {link['child']['full_name']} -> {link['role']} "
                   f"{link['parent']['full_name']}")
    else:
        out.append('    weakest link to the root: none, all documented')
    for item in end['items']:
        state = _ITEM_STATUS.get(item['status'], item['status'] or 'no status')
        if item['reason']:
            state += ', ' + _CLOSING_REASON.get(item['reason'], item['reason'])
        out.append(f"    item {item['id']} ({state}): {item['title']}")
        if item['next_step']:
            out.append(f"      next: {item['next_step']}")
    confirmed, possible = end['searches']['confirmed'], end['searches']['possible']
    last = (confirmed or possible)[-1:]
    latest = ''.join(f", latest {x['date']} {x['outcome']}".rstrip() for x in last)
    found = [f'{len(confirmed)}{latest}'] if confirmed else []
    if possible:
        found.append(f'{len(possible)} more by name only' if confirmed else f'{len(possible)} by name only{latest}')
    out.append('    searches: ' + ('; '.join(found) or 'none'))
    return out


def format_line_ends(report: Dict[str, Any]) -> str:
    summary = report['summary']
    if summary['ends']:
        out = [f"Line ends: {summary['ends']} ({summary['no_item']} without a research item, {summary['open_item']} open, "
               f"{summary['closed_items']} closed, {summary['unnamed']} unnamed in the records)"]
    else:
        out = ['No deceased person on the direct line lacks a parent.']
    for group, title in _END_GROUPS.items():
        ends = [end for end in report['ends'] if end['group'] == group]
        if ends:
            out += ['', title]
            for end in ends:
                out += _end_lines(end)
    living = _count(summary['living_without_parent'], 'living person on the direct line also lacks a parent.',
                    'living people on the direct line also lack a parent.')
    if summary['ends']:
        out += ['', living]
    elif summary['living_without_parent']:
        out[0] += ' ' + living
    return '\n'.join(out)


_UNCERTAIN_TEXT_RE = re.compile(
    r'(nečitel|necitel|nejist|sporn|špatně čitel|těžko čitel|illegible|uncertain)',
    re.IGNORECASE,
)


def uncertain_readings_report(
    con: sqlite3.Connection,
    review: Optional[str] = None,
    confidence: Optional[str] = None,
    direct_only: bool = False,
    detect: bool = False,
) -> List[Dict[str, Any]]:
    """List records flagged with uncertain/illegible readings or pending review, prioritized by direct lineage."""
    rows = _rows(
        con,
        "SELECT r.id, r.year, r.title, r.volume_id, r.scan, r.summary, r.orig_text, r.translation_text, "
        "r.reading_confidence, r.reading_review, r.reading_note, r.read_by "
        "FROM records r",
    )
    direct_recs = {
        r[0]
        for r in con.execute(
            "SELECT DISTINCT pr.record_id FROM person_records pr "
            "JOIN person_computed pc ON pc.person_id = pr.person_id "
            "WHERE pc.is_direct_ancestor = 1 OR pc.primary_kekule IS NOT NULL"
        )
    }
    rec_persons: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in _rows(
        con,
        "SELECT DISTINCT pr.record_id, p.id, p.full_name "
        "FROM person_records pr JOIN persons p ON p.id = pr.person_id",
    ):
        rec_persons[row['record_id']].append({'id': row['id'], 'full_name': row['full_name']})

    items: List[Dict[str, Any]] = []
    for r in rows:
        rc = r['reading_confidence'] or ''
        rr = r['reading_review'] or ''
        flagged = rc in ('uncertain', 'illegible') or rr in ('needs_review', 'council')
        detected = False
        if detect and not flagged and rc != 'clear' and rr != 'reviewed':
            blob = f"{r['title']}\n{r['summary']}\n{r['orig_text']}\n{r['translation_text']}"
            detected = bool(_UNCERTAIN_TEXT_RE.search(blob))
        if not flagged and not detected:
            continue
        if review and rr != review:
            continue
        if confidence and rc != confidence:
            continue
        is_direct = r['id'] in direct_recs
        if direct_only and not is_direct:
            continue
        items.append({
            'id': r['id'],
            'year': r['year'],
            'title': r['title'],
            'volume_id': r['volume_id'],
            'scan': r['scan'],
            'is_direct': is_direct,
            'reading_confidence': rc or ('detected' if detected else ''),
            'reading_review': rr,
            'reading_note': r['reading_note'] or '',
            'read_by': r['read_by'] or '',
            'persons': rec_persons.get(r['id'], []),
        })

    review_rank = {'council': 0, 'needs_review': 1, '': 2, 'none': 3, 'reviewed': 4}
    conf_rank = {'illegible': 0, 'uncertain': 1, 'detected': 2, '': 3, 'clear': 4}
    return sorted(
        items,
        key=lambda x: (
            not x['is_direct'],
            review_rank.get(x['reading_review'], 9),
            conf_rank.get(x['reading_confidence'], 9),
            x['year'] if x['year'] is not None else 9999,
            x['id'],
        ),
    )


def run_readonly_sql(db_path: str, sql: str) -> Dict[str, Any]:
    uri = 'file:' + quote(os.path.abspath(db_path).replace('\\', '/'), safe='/:') + '?mode=ro'
    con = sqlite3.connect(uri, uri=True)
    try:
        con.execute('PRAGMA query_only = ON')
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
        def authorize(action: int, arg1: Optional[str], arg2: Optional[str], database: Optional[str], source: Optional[str]) -> int:
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
        con.set_authorizer(authorize)
        cursor = con.execute(sql)
        return {'columns': [c[0] for c in cursor.description] if cursor.description else [], 'rows': cursor.fetchall()}
    finally:
        con.close()


# Text report labels for workspaces that are not Czech.
_LABELS_EN = {
    'id': 'ID', 'full_name': 'Name', 'primary_kekule': 'Kekulé', 'birth_year': 'Birth year',
    'death_year': 'Death year', 'derived_status': 'Evidence status', 'in_main_component': 'Main family',
    'familysearch_id': 'FamilySearch', 'external_ids': 'External IDs', 'profile_url': 'Profile', 'legacy_ids': 'Older ids',
    'parents': 'Parents', 'families': 'Families', 'spouse': 'Spouse', 'marriages': 'Marriages',
    'children': 'Children', 'events': 'Events', 'evidence': 'Sources', 'records': 'Records',
    'history': 'Research history', 'confirmed': 'Confirmed mentions',
    'possible': 'Possible mentions (unverified lead)', 'side_notes': 'SIDE notes',
    'date_conflicts': 'Date conflicts', 'title': 'Title', 'summary': 'Summary',
    'orig_text': 'Transcription', 'translation_text': 'Translation', 'volume_id': 'Volume',
    'volume_title': 'Volume title', 'volume_archive': 'Archive', 'scan': 'Scan',
    'text': 'Text', 'date_iso': 'Date', 'kind': 'Kind', 'url': 'Link',
    'persons': 'Persons', 'source_file': 'Source file', 'scan_ranges': 'Scan ranges',
    'verification_note': 'Verification note', 'jurisdictions': 'Jurisdictions',
    'address_count': 'Addresses', 'ancestors': 'Ancestors', 'branches': 'Branches',
    'hypotheses': 'Hypotheses', 'without_transcription': 'Records without transcription',
    'unlinked_records': 'Records without persons', 'unlinked_logs': 'Log entries without persons',
    'documented_ancestors_without_records': 'Documented ancestors without records',
    'reading_confidence': 'Reading confidence', 'reading_review': 'Reading review',
    'reading_note': 'Reading note', 'read_by': 'Read by', 'is_direct': 'Direct line',
}


def format_report(report: Any, locale: str = 'cs') -> str:
    """Format structured results for reading, retaining all evidence and caveats. Labels are Czech only for `cs`."""
    czech = (locale or 'cs').lower().startswith('cs')
    labels = {'id': 'ID', 'full_name': 'Jméno', 'primary_kekule': 'Kekulé', 'birth_year': 'Rok narození',
              'death_year': 'Rok úmrtí', 'derived_status': 'Stav doložení', 'in_main_component': 'Velká rodina',
              'familysearch_id': 'FamilySearch', 'external_ids': 'Externí identifikátory', 'profile_url': 'Profil', 'legacy_ids': 'Starší identifikátory',
              'parents': 'Rodiče', 'families': 'Rodiny', 'spouse': 'Partner', 'marriages': 'Sňatky',
              'children': 'Děti', 'events': 'Události', 'evidence': 'Prameny', 'records': 'Zápisy',
              'history': 'Historie bádání', 'confirmed': 'Potvrzené zmínky',
              'possible': 'Možné zmínky (neověřená stopa)', 'side_notes': 'Poznámky SIDE',
              'date_conflicts': 'Rozpory v datech', 'recorded_forms': 'Jak ho píší zápisy', 'title': 'Název', 'summary': 'Shrnutí',
              'orig_text': 'Původní přepis', 'translation_text': 'Překlad', 'volume_id': 'Svazek',
              'volume_title': 'Název svazku', 'volume_archive': 'Archiv', 'scan': 'Snímek',
              'text': 'Text', 'date_iso': 'Datum', 'kind': 'Druh', 'url': 'Odkaz',
              'persons': 'Osoby', 'source_file': 'Zdroj', 'scan_ranges': 'Rozsahy snímků',
              'verification_note': 'Poznámka k ověření', 'jurisdictions': 'Příslušnost',
              'address_count': 'Počet adres', 'ancestors': 'Předkové', 'branches': 'Větve',
              'hypotheses': 'Hypotézy', 'without_transcription': 'Zápisy bez přepisu',
              'unlinked_records': 'Zápisy bez osob', 'unlinked_logs': 'Deník bez osob',
              'documented_ancestors_without_records': 'Doložení předkové bez zápisu',
              'reading_confidence': 'Jistota čtení', 'reading_review': 'Stav přezkoumání',
              'reading_note': 'Poznámka ke čtení', 'read_by': 'Přečetl',
              'is_direct': 'Přímá linie'} if czech else _LABELS_EN
    no_transcription = '[BEZ PŘEPISU]' if czech else '[NO TRANSCRIPTION]'
    def render(value: Any, indent: int = 0) -> List[str]:
        lines = []
        if isinstance(value, dict):
            for key, item in value.items():
                label = labels.get(key, key)
                if key == 'next_queries':
                    lines.extend(' ' * indent + 'engine ' + shlex.join(q) for q in item)
                elif key == 'transcription_missing' and item:
                    lines.append(' ' * indent + no_transcription)
                elif key == 'transcription_missing':
                    continue
                elif isinstance(item, (list, dict)):
                    lines.append(' ' * indent + label + ':')
                    lines.extend(render(item, indent + 2))
                elif item is not None and item != '':
                    lines.append(' ' * indent + label + ': ' + str(item))
        elif isinstance(value, list):
            for item in value:
                lines.extend(render(item, indent))
                lines.append('')
        else:
            lines.append(' ' * indent + str(value))
        return lines
    return '\n'.join(render(report)).strip() or ('Nenalezeno.' if czech else 'Not found.')
