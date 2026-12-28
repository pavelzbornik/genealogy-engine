// "What we checked" on a profile: which searches count, how they are drawn, and what stays private.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getPersonProfile } from '../src/lib/db.ts';
import { groupSearches, likelyYears, yearSpans } from '../src/lib/personSearches.ts';

const facts = { birth: { from: 1867, to: 1870 }, marriage: null, death: { from: 1929, to: 1929 }, hidden: [] };
const item = (collection, years, checked, more = {}) => ({ repository: 'Marsh Record Office', collection, years, checked, purpose: ['birth'], ...more });
const entry = (outcome, ...coverage) => ({ outcome, coverage });

const shared = JSON.parse(fs.readFileSync(new URL('../../../tests/fixtures/year_spans.json', import.meta.url), 'utf8')).cases;
test('years are read as in the engine (core/year_spans.py), on the same examples', () => {
  assert.ok(shared.length > 30);
  for (const [text, spans] of shared) assert.deepEqual(yearSpans(text).map((s) => [s.from, s.to]), spans, text);
  assert.deepEqual(yearSpans(undefined), []);
  assert.deepEqual(yearSpans(`1900-31${' '.repeat(200_000)}X`), [{ from: 1900, to: 1931 }], 'and in no time');
});

test('ranges that overlap or follow each other are one bar and one text, those apart are not', () => {
  const years = (...all) => groupSearches(all.map((y) => entry('not_found', item('A', y, 'register'))), [], facts).groups[0].lines[0];
  assert.deepEqual(years('1665–1727, 1675–1705').spans, [{ from: 1665, to: 1727, reading: 'read' }]);
  assert.deepEqual(years('1861-1865', '1866-1870', '1880').spans.map((s) => [s.from, s.to]), [[1861, 1870], [1880, 1880]]);
  const line = groupSearches([entry('not_found', item('A', '1861-1865', 'register')), entry('limited', item('A', '1863-1879', 'register'))], [], facts).groups[0].lines[0];
  assert.deepEqual(line.years, [{ from: 1861, to: 1879 }], 'one range in the text, whatever way it was read');
  assert.deepEqual(line.spans.map((s) => [s.from, s.to, s.reading]), [[1863, 1879, 'partly'], [1861, 1865, 'read']]);
});

test('words without a year stand as they were written, without a bar', () => {
  for (const words of ['an X', 'an VI-an VII', 'toutes']) {
    const { axis, lines: [line] } = groupSearches([entry('not_found', item('A', words, 'register'))], [], facts).groups[0];
    assert.deepEqual([axis, line.spans, line.yearsText, line.readings], [null, [], [words], ['read']], words);
  }
});

test('a band says no more than the recorded date does', () => {
  const window = { from: 1860, to: 1866 };
  assert.deepEqual(likelyYears({ year: 1867, precision: 'exact' }, window), { from: 1867, to: 1867 });
  assert.deepEqual(likelyYears({ year: 1867, end: 1870, precision: 'range' }), { from: 1867, to: 1870 });
  assert.deepEqual(likelyYears({ year: 1867, end: null, precision: 'range' }, window), window);
  for (const precision of ['before', 'after']) assert.deepEqual([likelyYears({ year: 1867, precision }, window), likelyYears({ year: 1867, precision })], [window, null], precision);
  assert.deepEqual([likelyYears({ year: 1867, precision: 'approx' }, window), likelyYears({ year: 1867, precision: 'approx' })], [window, { from: 1857, to: 1877 }]);
  assert.deepEqual([likelyYears({ year: null }, window), likelyYears({ year: null })], [window, null]);
});

test('each way of reading has its own bar and its own words', () => {
  const { groups, total } = groupSearches([
    entry('not_found', item('Dunholt baptisms', '1861-1879', 'register')),
    entry('limited', item('Saltmere baptisms', '1865-1870', 'register', { gaps: 'Six pages' })),
    entry('not_found', item('Pellam baptisms', '1860-1875', 'index')),
    entry('limited', item('Notes of a neighbour', '1850-1900', 'compiled')),
    entry('limited', item('Holdings list', 'mid 19th century', 'catalog')),
    entry('found', item('Chapel births', '1868', 'register')),
  ], [], facts);
  assert.equal(total, 6);
  assert.deepEqual(groups.map((g) => g.kind), ['birth']);
  assert.deepEqual(groups[0].lines.map((l) => [l.source, l.readings.join(), l.result]), [
    ['Dunholt baptisms', 'read', 'notThere'], ['Saltmere baptisms', 'partly', 'unsure'], ['Pellam baptisms', 'index', 'notInIndex'],
    ['Notes of a neighbour', 'notes', 'compiled'], ['Holdings list', 'notes', 'catalog'], ['Chapel births', 'read', 'found']]);
  assert.deepEqual(groups[0].lines[4], { source: 'Holdings list', place: 'Marsh Record Office', spans: [], years: [], yearsText: ['mid 19th century'], readings: ['notes'], gaps: false, result: 'catalog', asked: '' });
  assert.deepEqual(groups[0].lines.map((l) => l.gaps), [false, true, false, false, false, false]);
  assert.deepEqual(groups[0].band, facts.birth);
  const { from, to, ticks } = groups[0].axis;
  assert.ok(from < 1850 && to > 1900 && ticks.length >= 3 && ticks.length <= 7 && ticks.every((y) => y >= from && y <= to));
});

test('searches of the same source share a line, and different ways of reading it do not', () => {
  const { groups } = groupSearches([
    entry('not_found', item('Dunholt', '1861-1865', 'register')), entry('not_found', item('Dunholt', '1866-1870', 'register')),
    entry('limited', item('Dunholt', '1871-1872', 'register')), entry('not_found', item('Dunholt', '1861-1880', 'index')),
  ], [], facts);
  assert.deepEqual(groups[0].lines.map((l) => [l.readings, l.spans.map((s) => `${s.from}-${s.to} ${s.reading}`), l.result]), [
    [['read', 'partly'], ['1871-1872 partly', '1861-1870 read'], 'seeLog'], [['index'], ['1861-1880 index'], 'notInIndex']]);
});

test('years read in full are drawn over the same years read in part', () => {
  const { groups } = groupSearches([entry('not_found', item('A', '1861-1865', 'register')), entry('limited', item('A', '1861-1879', 'register'))], [], facts);
  assert.deepEqual(groups[0].lines[0].spans.map((s) => s.reading), ['partly', 'read']);
});

test('a year label at the end of the axis would stick out, so it is left out', () => {
  const { from, to, ticks } = groupSearches([entry('not_found', item('A', '1852-1877', 'register'))], [], facts).groups[0].axis;
  assert.deepEqual([from, to, ticks], [1850, 1880, [1855, 1860, 1865, 1870, 1875]]);
});

test('an open request alone makes a section without any search', () => {
  assert.equal(groupSearches([], [{ source: 'Chapel archive', asked: '' }], facts).total, 0);
});

test('an entry with several sources says which had it only when none did', () => {
  const two = [item('A', '1860', 'register'), item('B', '1861', 'index')];
  assert.deepEqual(groupSearches([entry('found', ...two)], [], facts).groups[0].lines.map((l) => l.result), ['seeLog', 'seeLog']);
  assert.deepEqual(groupSearches([entry('not_found', ...two)], [], facts).groups[0].lines.map((l) => l.result), ['notThere', 'notInIndex']);
  assert.equal(groupSearches([entry('found_elsewhere', two[0])], [], facts).groups[0].lines[0].result, 'seeLog');
});

test('old entries stand under other searches without a band, and one without coverage only counts', () => {
  const old = item('Dunholt', '1861-1879', 'register', { purpose: undefined });
  const found = groupSearches([entry('not_found', old), entry('not_found')], [], facts);
  assert.equal(found.total, 2);
  assert.deepEqual(found.groups.map((g) => [g.kind, g.band, g.lines.length]), [['other', null, 1]]);
  assert.equal(groupSearches([entry('not_found')], [], facts), null);
});

test('groups in order, parents with the birth years, marriage without a year without a band', () => {
  const { groups } = groupSearches([entry('not_found', item('A', '1860-1869', 'register', { purpose: ['parents', 'death', 'marriage', 'birth'] }))], [{ source: 'Chapel archive', asked: '2026-11-15' }], facts);
  assert.deepEqual(groups.map((g) => [g.kind, g.band]), [['birth', facts.birth], ['marriage', null], ['death', facts.death], ['parents', facts.birth], ['other', null]]);
  assert.deepEqual(groups[4].lines.map((l) => [l.source, l.result, l.asked, l.spans]), [['Chapel archive', 'waiting', '2026-11-15', []]]);
});

test('a hidden birth takes its groups, its band and the searches without a purpose', () => {
  const entries = [entry('not_found', item('A', '1860', 'register')), entry('not_found', item('B', '1861', 'register', { purpose: ['parents'] })),
    entry('not_found', item('C', '1862', 'register', { purpose: undefined })), entry('not_found', item('D', '1929', 'register', { purpose: ['death'] })), entry('not_found')];
  const found = groupSearches(entries, [{ source: 'E', asked: '' }], { ...facts, birth: null, hidden: ['birth', 'baptism'] });
  assert.deepEqual([found.total, found.groups.map((g) => g.kind), found.groups[0].lines.map((l) => l.source)], [1, ['death'], ['D']]);
});

test('a source searched for something hidden as well stays out whole, and any restriction takes the unclear searches', () => {
  const both = entry('not_found', item('A', '1868-1929', 'register', { purpose: ['birth', 'death'] }));
  assert.equal(groupSearches([both], [], { ...facts, birth: null, hidden: ['birth'] }), null);
  const mixed = { outcome: 'not_found', coverage: [...both.coverage, item('B', '1929', 'register', { purpose: ['death'] })] };
  const found = groupSearches([both, mixed], [], { ...facts, hidden: ['birth'] });
  assert.deepEqual([found.total, found.groups.map((g) => [g.kind, g.lines.map((l) => l.source)])], [1, [['death', ['B']]]]);
  for (const kind of ['residence', 'something new']) {
    assert.equal(groupSearches([entry('not_found', item('A', '1890', 'register', { purpose: undefined })), entry('not_found')], [{ source: 'E', asked: '' }], { ...facts, hidden: [kind] }), null, kind);
  }
  assert.equal(groupSearches([entry('not_found', item('A', '1895', 'register', { purpose: ['marriage'] }))], [], { ...facts, hidden: ['divorce'] }), null);
});

test('what is hidden about someone else in the search counts for that search', () => {
  const search = (hidden) => ({ ...entry('not_found', item('A', '1899', 'register')), hidden });
  assert.equal(groupSearches([search(['birth'])], [], facts), null);
  assert.equal(groupSearches([search(['birth']), search([])], [], facts).total, 1);
});

const schema = fs.readFileSync(new URL('../../core/db.py', import.meta.url), 'utf8').split('SCHEMA_SQL = """')[1].split('"""')[0].replace(/ (TEXT|INTEGER|REAL) NOT NULL(?! DEFAULT)/g, (m, type) => `${m} DEFAULT ${type === 'TEXT' ? "'x'" : '0'}`);

function site(t, { show = false, sql = '' } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-checked-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'test.sqlite');
  const db = new DatabaseSync(file);
  db.exec(`PRAGMA synchronous=OFF;${schema}
    INSERT INTO persons(id,slug,full_name) VALUES ('jo','josiah','Josiah Fenn'),('al','petra','Petra Moss'),('un','otto','Otto Reed'),('wa','walter','Walter Fenn');
    INSERT INTO person_computed(person_id,in_main_component,is_direct_ancestor,is_living,birth_year,death_year) VALUES ('jo',1,1,0,1868,1929),('al',1,0,1,1990,NULL),('wa',1,1,0,1899,1961);
    INSERT INTO research_sources(id,name) VALUES ('s1','Chapel archive'),('s2','Private cellar');
    INSERT INTO research_items(id,title,public_title,public_flag,status,extra_json) VALUES ('q1','x','Where was he born?',1,'ceka','{"sources":[{"id":"s1"}]}'),('q2','x',NULL,0,'ceka','{"sources":[{"id":"s1"}]}');
    INSERT INTO research_item_persons(item_id,person_id) VALUES ('q1','jo'),('q2','jo');
    INSERT INTO research_requests(id,source_id) VALUES ('r1','s1'),('r2','s2'),('r3','s1'),('r4','s1');
    INSERT INTO research_events(id,kind,event_date,request_id,text,item_ids_json) VALUES ('e1','odeslani','2026-11-15','r1','Secret wording','["q1"]'),('e2','odeslani','2026-11-16','r2','x','["q1"]'),
      ('e3','odeslani','2026-11-17','r3','x','["q1"]'),('e4','odpoved','2026-11-20','r3','x','["q1"]'),('e5','odeslani','2026-11-18','r4','x','["q2"]');`);
  const log = (id, people, coverage, more = {}) => {
    db.prepare('INSERT INTO search_log(id,log_date,outcome,text,coverage_json,kind) VALUES (?,?,?,?,?,?)').run(id, '2026-01-01', 'not_found', 'Secret wording', JSON.stringify(coverage), more.kind ?? '');
    for (const [pid, role, how] of people) db.prepare('INSERT INTO search_log_persons(log_id,person_id,role,how) VALUES (?,?,?,?)').run(id, pid, role, how);
  };
  const one = (collection) => [{ ...item(collection, '1861-1879', 'register'), query: 'Secret query', control: { query: 'Secret control', found: true }, gaps: undefined, note: 'Secret note', pages: '1-9' }];
  log('l1', [['jo', 'searched', 'id'], ['wa', 'mentioned', 'id']], one('Dunholt baptisms'));
  log('l2', [['jo', 'searched', 'name']], one('By name only'));
  log('l3', [['jo', 'mentioned', 'id']], one('Only mentioned'));
  log('l4', [['jo', 'searched', 'id'], ['al', 'mentioned', 'id']], one('With someone living'));
  log('l5', [['jo', 'searched', 'id'], ['un', 'mentioned', 'name']], one('With someone unknown'));
  log('l8', [['jo', 'searched', 'id']], one('Papers of Petra Moss'));
  log('l6', [['jo', 'searched', 'id']], one('A merge'), { kind: 'merge' });
  log('l7', [['al', 'searched', 'id']], one('About someone living'));
  db.prepare('INSERT INTO _meta VALUES (?,?)').run('project_json', JSON.stringify({ locale: 'en', name: 'T', root_person_id: 'jo', living_policy: { show_on_web: show } }));
  if (sql) db.exec(sql);
  db.close();
  return file;
}

for (const show of [false, true]) {
  test(`a profile shows only searches for this person, without texts of the log or a living person (show_on_web ${show})`, (t) => {
    const file = site(t, { show });
    const { searches } = getPersonProfile('josiah', file);
    assert.deepEqual([searches.total, searches.ids], [1, ['l1']], 'the link leads to the searches it counts');
    assert.deepEqual(searches.groups.map((g) => [g.kind, g.lines.map((l) => l.source)]), [['birth', ['Dunholt baptisms']], ['other', ['Chapel archive']]]);
    assert.deepEqual(searches.groups[0].band, { from: 1868, to: 1868 });
    assert.equal(searches.groups[1].lines[0].asked, '2026-11-15');
    assert.doesNotMatch(JSON.stringify(searches), /Secret|living|unknown|cellar/i);
    assert.equal(getPersonProfile('petra', file)?.searches ?? null, null);
    assert.equal(getPersonProfile('otto', file)?.searches ?? null, null);
  });
}

test('a source with the name of someone living stays out however it is written', (t) => {
  for (const name of ['Petra\nMoss', 'PETRA  MOSS', 'Petra "Peta" Moss']) {
    const file = site(t, { show: true });
    const db = new DatabaseSync(file);
    if (name.includes('"')) db.prepare("UPDATE persons SET full_name = ? WHERE id = 'al'").run(name);
    db.prepare("UPDATE search_log SET coverage_json = ? WHERE id = 'l1'").run(JSON.stringify([item(`Papers of ${name}`, '1861', 'register')]));
    db.prepare("DELETE FROM search_log WHERE id = 'l8'").run();
    db.close();
    assert.deepEqual(getPersonProfile('josiah', file).searches.groups.map((g) => g.kind), ['other'], name);
  }
});

test('entries of the old log count only while the log page shows them', (t) => {
  const old = "UPDATE search_log SET source_file = 'data/log/legacy.jsonl'";
  assert.equal(getPersonProfile('josiah', site(t, { sql: old })).searches.total, 1);
  assert.equal(getPersonProfile('josiah', site(t, { sql: `${old} WHERE id = 'l1'` })).searches.total, 0, 'only the request is left');
});

test('the profile hands on how exact the recorded dates are', (t) => {
  const band = (sql) => getPersonProfile('josiah', site(t, { sql })).searches.groups[0].band;
  assert.deepEqual(band("UPDATE person_computed SET birth_year = 1867, birth_year_end = 1870, birth_precision = 'range' WHERE person_id = 'jo'"), { from: 1867, to: 1870 });
  assert.equal(band("UPDATE person_computed SET birth_year = 1867, birth_precision = 'before' WHERE person_id = 'jo'"), null);
  assert.deepEqual(band("UPDATE person_computed SET birth_precision = 'before', est_birth_min = 1860, est_birth_max = 1866 WHERE person_id = 'jo'"), { from: 1860, to: 1866 });
});

test('a restricted birth of someone else in the search', (t) => {
  const file = site(t, { sql: `UPDATE persons SET extra_json = '{"restricted_events":["birth"]}' WHERE id = 'wa'` });
  assert.deepEqual(getPersonProfile('josiah', file).searches.groups.map((g) => g.kind), ['other'], 'only the request is left');
});

test('a restricted birth, a restricted person and a search that names one', (t) => {
  const birth = getPersonProfile('josiah', site(t, { sql: `UPDATE persons SET extra_json = '{"restricted_events":["baptism"]}' WHERE id = 'jo'` }));
  assert.equal(birth.searches, null);
  const named = getPersonProfile('josiah', site(t, { sql: "UPDATE persons SET privacy = 'restricted' WHERE id = 'wa'" }));
  assert.deepEqual(named.searches.groups.map((g) => g.kind), ['other']);
});
