// A family photo with marked faces: who is named, what is said about them, and the drawing of the family.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getPersonProfile, getPhotoPage, listStaticSlugs } from '../src/lib/db.ts';
import { draw, storedFaces } from '../src/lib/photoPage.ts';

const at = (x, more) => ({ box: [x, 0.2, x + 0.05, 0.4], ...more });

test('faces are numbered from left to right and damaged ones are left out', () => {
  const stored = [at(0.6, { id: 'm1', unknown: true }), at(0.1, { id: 'm2', person_id: 'p' }), at(0.3, { id: 'm3' }), at(0.4, { id: 'm4', name: 'A', person_id: 'p' }), at(0.5, { id: 'm5', unknown: true, text: 1 }), at(0.7, { id: 'm6', unknown: true, deceased: true }), null, 7];
  assert.deepEqual(storedFaces(JSON.stringify(stored)).map((f) => f.id), ['m2', 'm1']);
  for (const broken of ['x', '{"id":"m1"}', null]) assert.deepEqual(storedFaces(broken), []);
});

test('three generations stand in rows, with a child under its parents', () => {
  const d = draw([{ parents: [4, 5], children: [6] }, { parents: [2, 6], children: [3] }], [[4, 5], [2, 6]]);
  const box = Object.fromEntries(d.boxes.map((b) => [b.n, b]));
  assert.deepEqual([box[4].y, box[6].y, box[3].y].map((y) => y === box[5].y ? 0 : y === box[2].y ? 1 : 2), [0, 1, 2]);
  assert.equal(box[6].x + 100, (box[4].x + box[5].x) / 2 + 100, 'under the middle of the parents');
  for (const a of d.boxes) for (const b of d.boxes) if (a.n < b.n && a.y === b.y) assert.ok(Math.abs(a.x - b.x) >= 240, `${a.n} and ${b.n} do not overlap`);
  for (const b of d.boxes) assert.ok(b.x >= 0 && b.x + 200 <= d.width && b.y + 56 <= d.height);
});

test('what a drawing cannot show well is left to sentences', () => {
  const chain = (n) => Array.from({ length: n }, (_, i) => ({ parents: [i + 1], children: [i + 2] }));
  assert.ok(draw(chain(2), []));
  assert.equal(draw(chain(3), []), null, 'four generations');
  assert.equal(draw([{ parents: [1], children: [2] }], [[1, 2]]), null, 'a knot');
  assert.ok(draw([], [[1, 2], [1, 3]]), 'two partners');
  assert.equal(draw([], [[1, 2], [1, 3], [1, 4]]), null, 'three partners');
  assert.equal(draw([{ parents: [1], children: [2, 3, 4, 5, 6, 7] }], []), null, 'too wide');
});

const schema = fs.readFileSync(new URL('../../core/db.py', import.meta.url), 'utf8').split('SCHEMA_SQL = """')[1].split('"""')[0].replace(/ (TEXT|INTEGER|REAL) NOT NULL(?! DEFAULT)/g, (m, type) => `${m} DEFAULT ${type === 'TEXT' ? "'x'" : '0'}`);
const FACES = [at(0.1, { id: 'm1', person_id: 'fred', uncertain: true }), at(0.2, { id: 'm2', person_id: 'ada' }), at(0.3, { id: 'm3', person_id: 'doro', note: 'With the doll' }), at(0.4, { id: 'm4', person_id: 'john' }), at(0.6, { id: 'm6', person_id: 'thom' }),
  at(0.7, { id: 'm7', name: 'Miss Orris, teacher', deceased: true }), at(0.75, { id: 'm8', name: 'Percy Secret', note: 'Secret neighbour' }), at(0.8, { id: 'm9', unknown: true, note: 'In the doorway' })];

function site(t, { show = false, faces = FACES, people = '', sql = '' } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-photo-'));
  const media = process.env.GENEALOGY_MEDIA_ROOT;
  fs.mkdirSync(path.join(dir, 'crops'));
  for (const id of ['d1', 'd2']) fs.writeFileSync(path.join(dir, 'crops', `${id}.jpg`), 'x');
  process.env.GENEALOGY_MEDIA_ROOT = dir;
  t.after(() => { if (media === undefined) delete process.env.GENEALOGY_MEDIA_ROOT; else process.env.GENEALOGY_MEDIA_ROOT = media; fs.rmSync(dir, { recursive: true, force: true }); });
  const file = path.join(dir, 'test.sqlite');
  const db = new DatabaseSync(file);
  db.exec(`PRAGMA synchronous=OFF;${schema}
    INSERT INTO persons(id,slug,given_name,surname,full_name,sex) VALUES ('thom','thomas','Thomas','Hollis','Thomas Hollis','M'),('ada','ada','Ada','Hollis','Ada Hollis','F'),('doro','dorothy','Dorothy','Hollis','Dorothy Hollis','F'),
      ('john','john','John','Hollis','John Hollis','M'),('fred','frederick','Frederick','Hollis','Frederick Hollis','M'),('liv','olive','Olive','Marsh','Olive Marsh','F');
    INSERT INTO person_computed(person_id,in_main_component,is_direct_ancestor,is_living,birth_year,death_year) VALUES ('thom',1,1,0,1897,1966),('ada',1,1,0,1901,1979),('doro',1,0,0,1925,2009),('john',1,1,0,1866,1931),('fred',1,0,0,1873,1938),('liv',1,0,1,1990,NULL);
    INSERT INTO relationships(id,kind,from_person_id,to_person_id,role,status) VALUES ('r1','parent_child','john','thom','father','accepted'),('r2','parent_child','thom','doro','father','accepted'),('r3','parent_child','ada','doro','mother','accepted'),
      ('r4','couple','thom','ada','','accepted'),('r5','parent_child','fred','ada','father','proposed'),('r6','parent_child','thom','liv','father','accepted');`);
  const add = db.prepare('INSERT INTO documents(id,caption,person_ids_json,marks_json) VALUES (?,?,?,?)');
  const link = db.prepare('INSERT INTO document_persons(document_id,person_id) VALUES (?,?)');
  for (const [id, marks] of [['d1', faces], ['d2', []]]) {
    const ids = [...new Set(['thom', ...marks.flatMap((m) => m.person_id ?? [])])];
    add.run(id, 'Outside the workshop', JSON.stringify(ids), JSON.stringify(marks));
    for (const pid of ids) link.run(id, pid);
  }
  db.prepare('INSERT INTO _meta VALUES (?,?)').run('project_json', JSON.stringify({ locale: 'en', name: 'T', root_person_id: 'thom', living_policy: { show_on_web: show } }));
  if (sql) db.exec(sql);
  db.close();
  return file;
}

test('the page names the dead, and says how certain people are related', (t) => {
  const file = site(t);
  const page = getPhotoPage('d1', file);
  assert.deepEqual(page.faces.map((f) => [f.n, f.state, f.name, f.uncertain]), [[1, 'person', 'Frederick Hollis', true], [2, 'person', 'Ada Hollis', false], [3, 'person', 'Dorothy Hollis', false], [4, 'person', 'John Hollis', false],
    [5, 'person', 'Thomas Hollis', false], [6, 'named', 'Miss Orris, teacher', false], [7, 'unnamed', '', false], [8, 'unknown', '', false]]);
  assert.deepEqual({ ...page.relations.m6 }, { m4: 'father', m2: 'wife', m3: 'daughter' });
  assert.deepEqual([{ ...page.relations.m3 }, page.relations.m1], [{ m6: 'father', m2: 'mother' }, undefined]);
  assert.deepEqual(page.family.parents, [{ parents: [4], children: [5] }, { parents: [2, 5], children: [3] }]);
  assert.ok(page.family.drawing);
  assert.doesNotMatch(JSON.stringify(page), /Percy|Secret|Olive|"thom"|"john"/);
  assert.deepEqual(listStaticSlugs(file).photos, ['d1']);
  const docs = getPersonProfile('thomas', file).documents;
  assert.deepEqual(docs.map((d) => [d.id, d.page, d.face?.length]), [['d1', '/photo/d1/#m6', 4], ['d2', null, undefined]]);
  assert.equal(getPersonProfile('frederick', file).documents[0].face, null, 'an uncertain face is not cut out');
});

test('a mark ID that the engine never gives is damage, and nothing reaches the shared object prototype', (t) => {
  const before = Object.getOwnPropertyNames(Object.prototype).sort();
  const own = new Map(before.map((k) => [k, Object.getOwnPropertyDescriptor(Object.prototype, k).value]));
  t.after(() => { for (const k of Object.getOwnPropertyNames(Object.prototype)) if (!before.includes(k)) delete Object.prototype[k]; });
  const faces = [at(0.1, { id: '__proto__', person_id: 'thom' }), at(0.3, { id: 'unknown', person_id: 'ada' }), at(0.5, { id: 'constructor', person_id: 'john' }), at(0.7, { id: 'm4', person_id: 'doro' })];
  let page;
  try { page = getPhotoPage('d1', site(t, { faces })); } catch (error) { page = error; }
  assert.deepEqual(Object.getOwnPropertyNames(Object.prototype).sort(), before);
  for (const [k, v] of own) assert.equal(Object.getOwnPropertyDescriptor(Object.prototype, k).value, v, k);
  assert.deepEqual(page.faces?.map((f) => f.mark), ['m4']);
});

const living = [...FACES, at(0.9, { id: 'm10', person_id: 'liv', note: 'Olive on her birthday', uncertain: true })];

test('someone living is a number and a label on a site that shows living people', (t) => {
  const page = getPhotoPage('d1', site(t, { show: true, faces: living }));
  assert.deepEqual(page.faces.at(-1), { n: 9, mark: 'm10', box: [0.9, 0.2, 0.9500000000000001, 0.4], state: 'living', name: '', short: '', years: '', url: null, uncertain: false, note: '' });
  assert.equal(page.relations.m10, undefined);
  assert.doesNotMatch(JSON.stringify(page), /Olive|Marsh|1990|"liv"/);
});

test('the photo is gone when living people are hidden or someone on it is restricted', (t) => {
  const hidden = site(t, { faces: living });
  assert.equal(getPhotoPage('d1', hidden), null);
  assert.deepEqual(listStaticSlugs(hidden).photos, []);
  assert.equal(getPhotoPage('d1', site(t, { sql: "UPDATE persons SET privacy = 'restricted' WHERE id = 'ada'" })), null);
});

test('a photo without faces, without a picture or unknown has no page', (t) => {
  const file = site(t);
  assert.deepEqual([getPhotoPage('d2', file), getPhotoPage('nope', file)], [null, null]);
  fs.rmSync(path.join(process.env.GENEALOGY_MEDIA_ROOT, 'crops', 'd1.jpg'));
  assert.equal(getPhotoPage('d1', file), null);
});
