import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getBranchPageData, retiredBranchPath } from '../src/lib/lineages.ts';
import { getLineagesAndBranches, listStaticBranchPaths } from '../src/lib/views.ts';

const DEEP = 12;   // generations in the branch "Pavel of Lhota"

function workspace(t, { derived = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-branches-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(file);
  db.exec(`
    BEGIN;
    CREATE TABLE _meta(key, value);
    CREATE TABLE persons(id TEXT PRIMARY KEY, slug, full_name, extra_json);
    CREATE TABLE person_computed(person_id, is_direct_ancestor, birth_precision, birth_year_end, death_precision, death_year_end, birth_year, death_year, is_living, primary_kekule, all_kekules_json, derived_status);
    CREATE TABLE relationships(kind, status, from_person_id, to_person_id);
    CREATE TABLE person_records(person_id, record_id);
    CREATE TABLE records(id, title, date_text, slug, extra_json);
    CREATE TABLE branches(id, line_slug, slug, name, founder_ids_json, relation_type, description, extra_json);
  `);
  db.prepare('INSERT INTO _meta VALUES(?,?)').run('project_json', JSON.stringify({
    locale: 'en', living_policy: { show_on_web: true }, url_policy: { line_prefix: '/lineage/', ancestor_prefix: '/person/', relative_prefix: '/relative/' },
    lineages: [{ slug: 'rybnicek', name: 'The Rybníčeks' }],
  }));
  const person = db.prepare('INSERT INTO persons VALUES(?,?,?,NULL)');
  const computed = db.prepare('INSERT INTO person_computed(person_id, birth_year) VALUES(?,?)');
  const kin = db.prepare("INSERT INTO relationships VALUES(?,'accepted',?,?)");
  for (let g = 1; g <= DEEP; g += 1) {
    person.run(`G${g}`, `g${g}`, `Rybníček ${g}`);
    computed.run(`G${g}`, 1600 + 25 * g);
    if (g > 1) kin.run('parent_child', `G${g - 1}`, `G${g}`);
  }
  for (const [id, name] of [['S1', 'Vít Rybníček'], ['S2', 'Ida Rybníčková'], ['W', 'Anna Horká'], ['X', 'Child Horký']]) {
    person.run(id, id.toLowerCase(), name);
    computed.run(id, null);
  }
  kin.run('couple', 'G1', 'W');
  kin.run('parent_child', 'G2', 'X');   // a daughter's child under another name
  kin.run('parent_child', 'S1', 'S2');
  const entry = db.prepare("INSERT INTO branches VALUES(?,'rybnicek',?,?,?,?,?,?)");
  entry.run('r/pavel', 'pavel', 'Pavel of Lhota', '["G1"]', 'unlinked', 'From Lhota.', JSON.stringify({
    people_count: 99, gens_count: 3, from_year: 1500, to_year: 1510, rel_text: 'typed in long ago', souvislost: 'Who was the father?',
    tree: { name: 'Frozen', years: '', records: [], children: [] } }));
  entry.run('r/koc', 'koc', 'The Koc family', '["K1"]', 'by_marriage', 'Kin of Anna.', '{"people_count":7}');
  entry.run('r/lost', 'lost', 'Lost entry', '[]', 'unlinked', '', '{"people_count":4,"from_year":1700,"to_year":1750}');
  if (derived) {
    db.exec(`
      CREATE TABLE derived_branches(line_slug, position, slug, kind, root_person_id, attach_person_id, people, probable, year_from,
        year_to, name, auto_name, entry_id, parent_slug, auto_slug, married_in_json);
      CREATE TABLE derived_branch_members(line_slug, person_id, parent_id, part, branch_slug, probable, year, estimated);
      CREATE TABLE branch_drawings(line_slug PRIMARY KEY, data_json);
      INSERT INTO derived_branches VALUES
        ('rybnicek',0,'pavel','side','G1','P1',${DEEP},1,1625,1900,'Pavel of Lhota',0,'r/pavel','','g1','["r/koc"]'),
        ('rybnicek',1,'s1','unlinked','S1',NULL,2,0,NULL,NULL,'Vít Rybníček',1,NULL,'','s1','[]'),
        ('rybnicek',2,'inner','part','G11',NULL,2,1,1875,1900,'Inner part',0,'r/inner','pavel','','[]');
    `);
    const member = db.prepare("INSERT INTO derived_branch_members VALUES('rybnicek',?,?,?,?,0,NULL,1)");
    for (let g = 1; g <= DEEP; g += 1) member.run(`G${g}`, g > 1 ? `G${g - 1}` : 'P1', 'side', 'pavel');
    member.run('S1', null, 'unlinked', 's1');
    member.run('S2', 'S1', 'unlinked', 's1');
  }
  db.exec('COMMIT');
  db.close();
  return file;
}

const walk = (nodes, depth = 1) => nodes.flatMap((n) => [[n.name, depth], ...walk(n.children, depth + 1)]);

test('a branch page draws every generation and counts the same people as the tree', (t) => {
  const b = getBranchPageData('rybnicek', 'pavel', workspace(t));
  const drawn = walk(b.roots);
  assert.equal(drawn.length, DEEP);
  assert.equal(Math.max(...drawn.map(([, d]) => d)), DEEP);
  assert.deepEqual([b.people, b.gens, b.from, b.to], [DEEP, DEEP, 1625, 1900]);
  assert.deepEqual([b.name, b.desc, b.souvislost], ['Pavel of Lhota', 'From Lhota.', 'Who was the father?']);
  assert.deepEqual([b.rel, b.relText], ['prob', 'probable link']);   // the tree decides, not the stored status
  assert.deepEqual(b.roots[0].spouses.map((s) => s.name), ['Anna Horká']);
});

test('a branch without an entry and a part of a branch have pages too', (t) => {
  const file = workspace(t);
  const auto = getBranchPageData('rybnicek', 's1', file);
  assert.deepEqual([auto.name, auto.people, auto.rel, walk(auto.roots).length], ['Vít Rybníček', 2, 'none', 2]);
  const part = getBranchPageData('rybnicek', 'inner', file);
  assert.deepEqual([part.name, part.people, part.rel, walk(part.roots).length], ['Inner part', 2, 'prob', 2]);
  assert.equal(getBranchPageData('rybnicek', 'nobody', file), null);
});

test('a family joined by marriage is linked from the branch it married into', (t) => {
  const b = getBranchPageData('rybnicek', 'pavel', workspace(t));
  assert.deepEqual(b.sub, [{ name: 'The Koc family', href: '/lineage/rybnicek/koc/', people: 7, desc: 'Kin of Anna.' }]);
});

test('an entry without a place in the tree keeps its stored page', (t) => {
  const b = getBranchPageData('rybnicek', 'lost', workspace(t));
  assert.deepEqual([b.people, b.from, b.to], [4, 1700, 1750]);
});

test('an address the engine gave a branch moves to the one its entry names', (t) => {
  const file = workspace(t);
  assert.equal(getBranchPageData('rybnicek', 'g1', file), null);
  assert.equal(retiredBranchPath('rybnicek', 'g1', file), '/lineage/rybnicek/pavel/');
  for (const slug of ['pavel', 's1', 'nobody', '']) assert.equal(retiredBranchPath('rybnicek', slug, file), null);
});

test('the lists count and build the branches of the tree', (t) => {
  const file = workspace(t);
  const slugs = listStaticBranchPaths(file).branches.map((b) => b.branch).sort();
  assert.deepEqual(slugs, ['g1', 'inner', 'koc', 'lost', 'pavel', 's1']);
  assert.equal(getLineagesAndBranches(file)[0].branch_count, 2);
});

test('a database without derived branches keeps the old pages and counts', (t) => {
  const file = workspace(t, { derived: false });
  const b = getBranchPageData('rybnicek', 'pavel', file);
  assert.deepEqual([b.people, b.relText, b.roots[0].name], [99, 'typed in long ago', 'Frozen']);
  assert.equal(retiredBranchPath('rybnicek', 'g1', file), null);
  assert.deepEqual(listStaticBranchPaths(file).branches.map((x) => x.branch).sort(), ['koc', 'lost', 'pavel']);
  assert.equal(getLineagesAndBranches(file)[0].branch_count, 3);
});
