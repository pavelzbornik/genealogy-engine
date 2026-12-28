// The readings on a record's scan: what the page may show, and when they replace the transcription.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getRecordPage, withDb } from '../src/lib/db.ts';
import { marksCover, scanMarks } from '../src/lib/scanMarks.ts';

const mark = (id, text, more = {}) => ({ id, box: [0.1, 0.2, 0.3, 0.4], text, ...more });
const nobody = () => assert.fail('no mark here names a person');

test('damaged marks are left out and the rest keep their order', () => {
  assert.deepEqual(scanMarks('not json', nobody), []);
  assert.deepEqual(scanMarks('{"id":"m1"}', nobody), []);
  const stored = JSON.stringify([mark('m2', ' late Thorne '), mark('m3', ' '), { id: 'm4', text: 'no box' }, { ...mark('m5', 'x'), box: [0, 0, 1, 'a'] }, null, mark('m1', 'Lisle', { uncertain: true, note: 'Or Liste' })]);
  assert.deepEqual(scanMarks(stored, nobody).map((m) => [m.id, m.text, m.uncertain, m.note, m.person]), [['m2', 'late Thorne', false, '', null], ['m1', 'Lisle', true, 'Or Liste', null]]);
});

test('the readings replace the transcription only when they hold all of its words', () => {
  const marks = scanMarks(JSON.stringify([mark('m1', 'April 11th'), mark('m2', 'Thomas'), mark('m3', 'Thomas Élan')]), nobody);
  assert.equal(marksCover(marks, 'APRIL 11th — Thomas, Thomas E\u0301lan.'), true, 'case, punctuation, line breaks and composed letters do not matter');
  assert.equal(marksCover(marks, 'April 11th Thomas Thomas Thomas'), false, 'a word written three times is read three times');
  assert.equal(marksCover(marks, 'April 11th Thomas, wheelwright'), false);
});

test('a passage nobody could read, or an uncertain word, keeps the transcription unless the readings say so too', () => {
  const read = (...marks) => scanMarks(JSON.stringify(marks), nobody);
  const plain = read(mark('m1', 'Thomas'), mark('m2', 'Hollis'));
  for (const text of ['Thomas […] Hollis', 'Thomas [...] Hollis', 'Thomas … Hollis', 'Thomas Hollis (?)']) assert.equal(marksCover(plain, text), false, text);
  assert.equal(marksCover(read(mark('m1', 'Thomas [...]'), mark('m2', 'Hollis', { uncertain: true })), 'Thomas […] Hollis (?)'), true);
});

const schema = fs.readFileSync(new URL('../../core/db.py', import.meta.url), 'utf8').split('SCHEMA_SQL = """')[1].split('"""')[0].replace(/ (TEXT|INTEGER|REAL) NOT NULL(?! DEFAULT)/g, (m, type) => `${m} DEFAULT ${type === 'TEXT' ? "'x'" : '0'}`);

function record(t, { show = false, sql = '' } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-marks-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'test.sqlite');
  const db = new DatabaseSync(file);
  const marks = JSON.stringify([mark('m1', 'Thomas', { person_id: 'dead', note: 'The child' }), mark('m2', 'Petra', { person_id: 'alive', note: 'Petra Moss, the godchild' }), mark('m3', 'Otto', { person_id: 'unknown', note: 'Not worked out' }), mark('m4', 'Vicar', { person_id: 'gone' })]);
  db.exec(`PRAGMA synchronous=OFF;${schema}
    INSERT INTO persons(id,slug,full_name) VALUES ('dead','thomas','Thomas Hollis'),('alive','petra','Petra Moss'),('unknown','otto','Otto Reed');
    INSERT INTO person_computed(person_id,in_main_component,is_direct_ancestor,is_living,birth_year,death_year) VALUES ('dead',1,1,0,1897,1966),('alive',1,0,1,1990,NULL);
    INSERT INTO person_records(person_id,record_id) VALUES ('dead','r');
    INSERT INTO records(id,title,orig_text,private) VALUES ('r','Baptism','Thomas',0),('plain','Burial','kept',0);`);
  db.prepare("UPDATE records SET marks_json = ? WHERE id = 'r'").run(marks);
  db.prepare('INSERT INTO private_record_marks(record_id, marks_json) VALUES (?, ?)').run('r', marks);
  db.prepare('INSERT INTO _meta VALUES (?,?)').run('project_json', JSON.stringify({ locale: 'en', name: 'T', root_person_id: 'dead', living_policy: { show_on_web: show } }));
  if (sql) db.exec(sql);
  db.close();
  return file;
}

for (const show of [false, true]) {
  test(`someone living, not known to be dead or not found is a label without years, link or note (show_on_web ${show})`, (t) => {
    const file = record(t, { show });
    const { marks } = getRecordPage('r', file).record;
    assert.deepEqual(marks.map((m) => [m.text, m.note]), [['Thomas', 'The child'], ['Petra', ''], ['Otto', ''], ['Vicar', '']]);
    assert.equal(marks[0].person.name, 'Thomas Hollis');
    assert.match(marks[0].person.years, /1897.*1966/);
    assert.match(marks[0].person.url, /thomas/);
    for (const m of marks.slice(1)) assert.deepEqual(m.person, { name: 'Living person', years: '', url: null });
    assert.doesNotMatch(JSON.stringify(marks), /Moss|Reed|1990|petra\b|alive|unknown/);
  });
}

test('a record without marks has none, and a private one shows none', (t) => {
  assert.deepEqual(getRecordPage('plain', record(t)).record.marks, []);
  const file = record(t, { sql: 'UPDATE records SET private = 1' });
  assert.deepEqual(getRecordPage('r', file)?.record.marks ?? [], []);
});

test('the copy made for a restricted person holds none of the private marks', (t) => {
  const file = record(t, { sql: "UPDATE persons SET privacy = 'restricted' WHERE id = 'alive'; INSERT INTO person_records(person_id,record_id) VALUES ('alive','r')" });
  assert.equal(withDb((db) => db.prepare('SELECT count(*) n FROM private_record_marks').get().n, file), 0);
  assert.equal(getRecordPage('r', file), null, 'a mark links its person to the record, so the record goes');
  assert.equal(getRecordPage('plain', file).record.id, 'plain');
});
