// A person's own restriction wins over the site's settings, whatever `living_policy.show_on_web` says.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { syncBuiltinESMExports } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { schema } from './fixtureSchema.mjs';
import { getPersonProfile, getPersonUrlsByIds, getPlacePage, hiddenRecordMediaIds, isPrivateRecordMedia, listStaticSlugs, searchFts, withDb, withUnfilteredDb } from '../src/lib/db.ts';
import { copyInUse } from '../src/lib/restricted.ts';

const LIBS = ['branchTree', 'db', 'familyMapData', 'familyTreeGraph', 'fanChart', 'insights', 'lineages', 'metroTimeline', 'mvcrCoverage', 'inseeCoverage', 'pedigreeSteps', 'scanMarks', 'personSearches', 'photoPage', 'views'];
const lib = Object.fromEntries(await Promise.all(LIBS.map(async (name) => [name, await import(`../src/lib/${name}.ts`)])));

// Made-up ids and addresses are random hex, which can hold a year by chance. Here they always do, so no check rests on luck:
// every `private-` id of this process holds 1947 and 1999, and `yearKey` does the same for the `person-` ids.
const randomBytes = crypto.randomBytes;
let madeUpCount = 0;
crypto.randomBytes = (size, ...rest) => (size === 6 ? Buffer.from([0x19, 0x47, 0x19, 0x99, madeUpCount >> 8, madeUpCount++ & 255]) : randomBytes(size, ...rest));
syncBuiltinESMExports();

/** A workspace key under which the new ids of quill_jon_1947 and quill_jon_1947-son both hold 1947. */
const yearKey = (file) => fs.writeFileSync(path.join(path.dirname(file), '.person-url-key'), 'made-up key 00000000000000364588', { mode: 0o600 });

// The hex of a made-up id or address says nothing about anyone. Its prefix and all the text around it are still checked.
const MADE_UP_HEX = /(?<![0-9a-z])(?:(private-)[0-9a-f]{12}|((?:person|family|b)-)[0-9a-f]{24})(?![0-9a-z])/g;
const withoutMadeUp = (text) => text.replace(MADE_UP_HEX, '$1$2');
const assertNoTrace = (text, pattern, message) => assert.doesNotMatch(withoutMadeUp(text), pattern, message);

// g8 in the log only looks similar and has to stay.
const plain = (value) => (JSON.stringify(value, (key, v) => (v instanceof Map ? [...v] : v instanceof Set ? [...v] : v)) ?? '').replaceAll('Zorkville and I770', '');

const project = { locale: 'en', name: 'T', root_person_id: 'I1', living_policy: { show_on_web: true }, lineages: [{ slug: 'l', root_person_id: 'zork' }],
  branch_redirects: { branches: {}, persons: { '/rod/l/old/zork-quill/': 'zork', '/rod/l/old/carl/': 'I3' } } };

/** zork (Zork Quill, id and page name "zork…") is the parent of I1; his own parent is I3. I2 is his wife. */
function makeDb(t, mark = "UPDATE persons SET privacy='restricted' WHERE id='zork'") {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-restricted-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'test.sqlite');
  const db = new DatabaseSync(file);
  db.exec('PRAGMA journal_mode=WAL; PRAGMA synchronous=OFF;' + schema);
  db.exec(`
    INSERT INTO persons(id,slug,given_name,surname,full_name,sex,notes) VALUES
      ('I1','anna','Anna','Quill','Anna Quill','F',''),('I2','bea','Bea','Moss','Bea Moss','F',''),('I3','carl','Carl','Quill','Carl Quill','M',''),
      ('zork','zork-quill','Zork','Quill','Zork Quill','M','Zork kept bees');
    INSERT INTO person_computed(person_id,in_main_component,is_direct_ancestor,primary_kekule,is_living,birth_year,birth_date,birth_place_id,death_year,death_date,death_place_id,est_birth_min,est_birth_max,profile_url) VALUES ('I1',1,1,1,1,1980,'1980-01-01','p1',NULL,NULL,NULL,NULL,NULL,'/person/anna/'),('I2',1,1,3,0,1950,NULL,'p1',2001,NULL,'p1',NULL,NULL,NULL),
      ('I3',1,1,4,0,1920,'1920-02-02','p1',1990,NULL,'p1',NULL,NULL,NULL),('zork',1,1,2,1,1947,'1947-07-07','p7',1999,NULL,'p7',1946,1948,'/person/zork-quill/');
    INSERT INTO person_legacy_ids(legacy_id,person_id) VALUES ('@I77@','zork'),('quill','zork'),('@I1@','I1');
    INSERT INTO relationships(id,kind,from_person_id,to_person_id,status,proof_json,notes) VALUES ('r1','parent_child','zork','I1','accepted','{"t":"Zork"}','Zork'),('r2','parent_child','I3','zork','accepted','{}',''),('r3','parent_child','I2','I1','accepted','{}','kept');
    INSERT INTO relationship_evidence(relationship_id,record_id,note) VALUES ('r1','rec_a','Zork'),('r3','rec_b','kept');
    INSERT INTO parent_steps VALUES ('I1','zork','prob'),('I1','I2','doc'),('zork','I3','doc'); INSERT INTO line_ends VALUES ('zork','mother','not_found','1947'),('I2','father,mother','not_found','1838–1846'),('I3','father,mother','no_search','');
    INSERT INTO events(id,kind,status,year,place_id,detail,conflict_note,extra_json) VALUES ('birth_z','birth','accepted',1947,'p7','Zork','','{}'),('wed','marriage','accepted',1975,'p1','Zork and Bea','x','{"zork":1}'),
      ('birth_a','birth','accepted',1980,'p1','kept','','{}'),('birth_c','birth','accepted',1920,'p1','kept','','{}');
    INSERT INTO event_participants(event_id,person_id,role,recorded_json) VALUES ('birth_z','zork','principal','{}'),('birth_z','I3','father','{"son":"Zork"}'),('wed','zork','groom','{}'),('wed','I2','bride','{"husband":"Zork"}'),('birth_a','I1','principal','{}'),('birth_a','zork','father','{}'),('birth_c','I3','principal','{}');
    INSERT INTO event_evidence(event_id,record_id,note) VALUES ('birth_z','rec_z','Zork'),('wed','rec_w','Zork'),('birth_a','rec_a','Zork'),('birth_c','rec_c','kept');
    INSERT INTO records(id,title,summary,orig_text,private) VALUES ('rec_z','Baptism of Zork','Zork','Zork',0),('rec_w','Wedding','Zork and Bea','Zork',0),('rec_a','Anna, daughter of Zork','Zork','Zork',0),('rec_b','Bea','kept','kept',0),('rec_c','Carl','kept','kept',0);
    INSERT INTO person_records(person_id,record_id) VALUES ('zork','rec_z'),('zork','rec_w'),('I2','rec_w'),('zork','rec_a'),('I1','rec_a'),('I2','rec_b'),('I3','rec_c');
    INSERT INTO events(id,kind,status,organization_id) VALUES ('m1','membership','accepted','o_zork_only'),('m2','membership','accepted','o_both'),('m3','membership','accepted','o_both');
    INSERT INTO event_participants(event_id,person_id,role,recorded_json) VALUES ('m1','zork','principal','{}'),('m2','zork','principal','{}'),('m3','I2','principal','{}');
    INSERT INTO organizations(id,name,sources_json) VALUES ('o_zork_only','Zork Ltd','[]'),('o_zork_source','Zork & Sons','["rec_z"]'),('o_both','Mill','["rec_z","rec_b"]'),('o_alone','Club','[]');
    INSERT INTO organization_names(organization_id,name) VALUES ('o_zork_only','Zork Ltd'),('o_both','Mill');
    INSERT INTO address_events(address_id,event_id,year) VALUES ('a1','birth_z',1947),('a1','birth_c',1920);
    INSERT INTO branches(id,founder_ids_json,extra_json) VALUES ('b1','["zork","I3"]','{"person_map":{"zork-quill-1947":"zork","carl":"I3"}}');
    INSERT INTO derived_branches(position,line_slug,slug,root_person_id,attach_person_id,name,auto_name,auto_slug,married_in_json) VALUES (1,'l','b-zork','zork','I3','Zork Quill 1947',1,'b-zork','["zork"]'),(2,'l','main','I3',NULL,'Carl',0,'main','[]');
    INSERT INTO derived_branch_members(line_slug,person_id,parent_id,year) VALUES ('l','zork','I3',1950),('l','I1','zork',1978);
    INSERT INTO branch_drawings(line_slug,data_json) VALUES ('l','{"wide":{"box":[0,0,10,10],"center":[5,5],"dots":[["zork",1,2,1,"b-zork"],["I3",3,4,1,"line"]],"curves":[["b-zork",1,0.5,[1,2,3,4]]],"rings":[],"names":[["zork","b-zork",1,2,"start","Zork 1947"],["I3","line",3,4,"start","Carl 1920"]]},"narrow":{"box":[0,0,10,10],"center":[5,5],"dots":[["zork",1,2,1,"b-zork"],["I3",3,4,1,"line"]],"curves":[["b-zork",1,0.5,[1,2,3,4]]],"rings":[],"names":[["zork","b-zork",1,2,"start","Zork 1947"],["I3","line",3,4,"start","Carl 1920"]]},"trees":[{"box":[0,0,10,10],"center":[5,5],"dots":[["zork",1,2,1,"b-zork"],["I3",3,4,1,"line"]],"curves":[["b-zork",1,0.5,[1,2,3,4]]],"rings":[],"names":[["zork","b-zork",1,2,"start","Zork 1947"],["I3","line",3,4,"start","Carl 1920"]]}],"clusters":[{"box":[0,0,10,10],"center":[5,5],"dots":[["zork",1,2,1,"b-zork"],["I3",3,4,1,"line"]],"curves":[["b-zork",1,0.5,[1,2,3,4]]],"rings":[],"names":[["zork","b-zork",1,2,"start","Zork 1947"],["I3","line",3,4,"start","Carl 1920"]]}],"groups":[{"key":"line","color":"#000","people":1,"branches":[]},{"key":"b-zork","color":"#111","people":1,"branches":["b-zork"]}],"families":[{"key":"b-zork","color":"#111","people":1}]}');
    INSERT INTO research_items(id,public_title) VALUES ('q1','Where was Zork born?'),('q2','Where did Carl live?');
    INSERT INTO research_item_persons(item_id,person_id) VALUES ('q1','zork'),('q2','I3');
    INSERT INTO research_events(id,public_text,item_ids_json) VALUES ('e1','Zork found','["q1"]'),('e2','Carl found','["q2"]');
    INSERT INTO search_log(id,person_ids_json,record_ids_json,text) VALUES ('g1','["zork"]','[]','Looked for Zork'),('g2','["I3"]','[]','Looked for Carl'),('g3','[]','["rec_z"]','Read about Zork'),('g4','[]','[]','Read about Zork too'),('g5','[]','[]','Compared @I77@ with others'),('g6','[]','[]','Zork Quill, once more'),('g7','[]','[]','zork: no such file'),('g8','[]','[]','Zorkville and I770'),('g9','[]','[]','All about a quill');
    INSERT INTO search_log(id,text,coverage_json) VALUES ('g10','Read the estates','[{"collection":"Estate of Zork Quill","pages":"1-4"}]'),
      ('g11','Read the estates','[{"collection":"Estates\\nZork Quill","pages":"1-4"}]'),('g12','Read the estates','[{"control":{"query":"\\tZork Quill","found":true}}]');
    INSERT INTO places(id,name,extra_json) VALUES ('p9','Hill','{"text":"Home of [Zork the elder](/osoba/zork-quill/) and [Carl](/osoba/carl/)"}');
    INSERT INTO visitor_fts VALUES ('story','data/news.md','News','zork the elder','See [him](/osoba/zork-quill/)','news');
    INSERT INTO stories(path,title,body) VALUES ('data/news.md','News','- [Zork the elder](/person/zork-quill/) met [Carl](/person/carl/), see [him](/osoba/zork/#life).');
    INSERT INTO search_log_persons(log_id,person_id) VALUES ('g1','zork'),('g2','I3'),('g4','zork');
    INSERT INTO documents(id,caption,person_ids_json) VALUES ('d1','Zork''s letter','["zork"]'),('d2','Carl''s letter','["I3"]');
    INSERT INTO document_persons(document_id,person_id) VALUES ('d1','zork'),('d2','I3');`);
  db.prepare('INSERT INTO _meta VALUES (?,?)').run('project_json', JSON.stringify(project));
  if (mark) db.exec(mark);
  db.close();
  return file;
}

const TABLES = ['_meta', 'persons', 'person_computed', 'person_legacy_ids', 'relationships', 'relationship_evidence', 'events', 'event_participants',
  'event_evidence', 'records', 'person_records', 'address_events', 'branches', 'derived_branches', 'derived_branch_members', 'branch_drawings',
  'organizations', 'organization_names', 'research_items', 'research_item_persons', 'research_events', 'search_log', 'search_log_persons', 'documents', 'document_persons'];
const dump = (file, open = withDb) => open((db) => Object.fromEntries(TABLES.map((t) => [t, db.prepare(`SELECT * FROM ${t}`).all().map((r) => ({ ...r }))])), file);

test('year checks skip the random hex of a made-up id or address, and nothing else', () => {
  const hex = '19471999abcd19471999abcd';
  for (const made of [`private-${hex.slice(0, 12)}`, `/osoba/person-${hex}/`, `family-${hex}`, `b-${hex}-2`, `b-private-${hex.slice(0, 12)}`]) assertNoTrace(made, /1947|1999/, made);
  for (const leak of ['zork-quill-1947', 'b-quill-jon-1947', '1947-07-07', 'person-1947', 'private-1947', `person-${hex}1947`, `person-${hex} born 1947`, `club-${hex}`, `xprivate-${hex.slice(0, 12)}`]) {
    assert.throws(() => assertNoTrace(leak, /1947/), { name: 'AssertionError' }, leak);
  }
});

test('without a mark every table reads as it is, from the database itself', (t) => {
  const file = makeDb(t, null);
  assert.deepEqual(dump(file), dump(file, withUnfilteredDb));
  assert.equal(withDb((db) => db.location(), file), withUnfilteredDb((db) => db.location(), file));
});

test('no table shows the id, name, page name, old id or dates of a marked person', (t) => {
  const file = makeDb(t);
  for (const [table, rows] of Object.entries(dump(file))) {
    assertNoTrace(JSON.stringify(rows).replace('Zorkville and I770', ''), /zork|1947|p7|I77|1999/i, table);
  }
});

test('the position in the tree stays, under a neutral name', (t) => {
  const file = makeDb(t);
  const { persons, person_computed: computed, relationships } = dump(file);
  assert.equal(persons.length, 4);
  const hidden = persons.find((p) => p.full_name === 'Private person');
  assert.deepEqual([hidden.slug, hidden.surname, hidden.sex, hidden.notes], [null, '', 'U', '']);
  assert.equal(computed.find((c) => c.person_id === hidden.id).primary_kekule, 2);
  assert.deepEqual(relationships.map((r) => [r.from_person_id, r.to_person_id]), [[hidden.id, 'I1'], ['I3', hidden.id], ['I2', 'I1']]);
  assert.deepEqual(relationships.map((r) => r.notes || ''), ['', '', 'kept']);
});

test('names drawn next to the dots of a branch drawing are neutral too', (t) => {
  const drawing = JSON.parse(dump(makeDb(t)).branch_drawings[0].data_json);
  for (const d of [drawing.wide, drawing.narrow, drawing.trees[0], drawing.clusters[0]]) assert.deepEqual(d.names.map((n) => n[5]), ['Private person', 'Carl 1920']);
});

test('a link to the person in a story becomes plain text, other links stay', (t) => {
  assert.equal(withDb((db) => db.prepare('SELECT body FROM stories').get().body, makeDb(t)), '- Zork the elder met [Carl](/person/carl/), see him.');
});

test('links to the person are gone from the texts of every table and of the search', (t) => {
  withDb((db) => {
    assert.equal(JSON.parse(db.prepare("SELECT extra_json FROM places WHERE id = 'p9'").get().extra_json).text, 'Home of Zork the elder and [Carl](/osoba/carl/)');
    assert.equal(db.prepare("SELECT original FROM visitor_fts WHERE visitor_fts MATCH 'elder'").get().original, 'See him');
  }, makeDb(t));
});

test('old addresses of a marked person are forgotten, those of others stay', (t) => {
  const now = dump(makeDb(t));
  assert.deepEqual(JSON.parse(now._meta[0].value).branch_redirects.persons, { '/rod/l/old/carl/': 'I3' });
  assert.deepEqual(JSON.parse(now.branches[0].extra_json).person_map, { carl: 'I3' });
});

test('scans of a record or document that names the person are not served', (t) => {
  const file = makeDb(t);
  for (const name of ['rec_z.jpg', 'rec_w.jpg', 'REC_A.jpg', 'd1.jpg']) assert.equal(isPrivateRecordMedia(name, file), true, name);
  for (const name of ['rec_b.jpg', 'rec_c.jpg', 'd2.jpg']) assert.equal(isPrivateRecordMedia(name, file), false, name);
  assert.deepEqual([...hiddenRecordMediaIds(file)].sort(), ['d1', 'rec_a', 'rec_w', 'rec_z']);
  assert.deepEqual([...hiddenRecordMediaIds(makeDb(t, null))], []);
});

test('the person has no page under any address, no static page and no link', (t) => {
  const file = makeDb(t);
  const madeUpId = dump(file).persons.find((p) => p.full_name === 'Private person').id;
  for (const address of ['zork', 'zork-quill', '@I77@', 'I77', madeUpId]) assert.equal(getPersonProfile(address, file), null, address);
  const slugs = withDb((db) => db.prepare('SELECT count(*) n FROM persons').get().n, file) && listStaticSlugs(file);
  assert.deepEqual(slugs.ancestors.sort(), ['anna', 'bea', 'carl']);
  assert.deepEqual(getPersonUrlsByIds(['I1', madeUpId], file), { I1: '/osoba/anna/' });
});

test('the made-up id is stable for the running site, random, and not worked out from the real one', (t) => {
  const idOf = (file) => dump(file).persons.find((p) => p.full_name === 'Private person').id;
  const file = makeDb(t);
  assert.equal(idOf(file), idOf(file));
  const code = `const { withDb } = await import(${JSON.stringify(new URL('../src/lib/db.ts', import.meta.url).href)});
    console.log(withDb((db) => db.prepare("SELECT id FROM persons WHERE full_name = 'Private person'").get().id, process.argv[1]));`;
  const other = execFileSync(process.execPath, ['--input-type=module', '-e', code, file], { encoding: 'utf8' }).trim();
  assert.match(other, /^private-[0-9a-f]{12}$/);
  assert.notEqual(other, idOf(file));
});

test('what concerns only others stays as it is', (t) => {
  const file = makeDb(t);
  const now = dump(file), all = dump(file, withUnfilteredDb);
  assert.deepEqual(now.persons.filter((p) => /^I/.test(p.id)), all.persons.filter((p) => /^I/.test(p.id)));
  assert.deepEqual(now.records.map((r) => r.id), ['rec_b', 'rec_c']);
  assert.deepEqual(now.events.map((e) => e.id), ['wed', 'birth_a', 'birth_c', 'm3']);
  assert.deepEqual(now.organizations.map((o) => o.id), ['o_both', 'o_alone']);
  assert.deepEqual(now.organization_names.map((o) => o.name), ['Mill']);
  assert.deepEqual(now.events.find((e) => e.id === 'birth_c'), all.events.find((e) => e.id === 'birth_c'));
  assert.equal(now.event_participants.find((p) => p.event_id === 'wed').person_id, 'I2');
  assert.deepEqual(now.research_items.map((r) => r.id), ['q2']);
  assert.deepEqual(now.research_events.map((r) => r.id), ['e2']);
  assert.deepEqual(now.search_log.map((r) => r.id), ['g2', 'g8', 'g9']); // g8 only looks similar, and the old id "quill" of g9 is an ordinary word
  assert.deepEqual(now.documents.map((r) => r.id), ['d2']);
});

test('a private record that names the person too stays as private evidence of the events of others, without text', (t) => {
  const file = makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE records SET private=1 WHERE id='rec_w'`);
  const now = dump(file);
  const rec = now.records.find((r) => r.id === 'rec_w');
  assert.deepEqual([rec.private, rec.title, rec.summary, rec.orig_text || ''], [1, '', '', '']);
  assert.deepEqual(now.event_evidence.filter((e) => e.event_id === 'wed').map((e) => [e.record_id, e.note || '']), [['rec_w', '']]);
  assert.deepEqual(now.person_records.filter((r) => r.record_id === 'rec_w').map((r) => r.person_id), ['I2']);
});

test('a restricted event disappears with its date, a baptism with the birth, and the person stays', (t) => {
  const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["baptism"]}' WHERE id='zork'`);
  const now = dump(file);
  assert.equal(now.persons.find((p) => p.id === 'zork').full_name, 'Zork Quill');
  const c = now.person_computed.find((r) => r.person_id === 'zork');
  assert.deepEqual([c.birth_year, c.birth_date, c.birth_place_id, c.est_birth_min, c.death_year], [null, null, null, null, 1999]);
  assert.deepEqual(now.events.map((e) => e.id), ['wed', 'birth_a', 'birth_c', 'm1', 'm2', 'm3']);
  assert.ok(!now.records.some((r) => r.id === 'rec_z'));
  assert.ok(now.records.some((r) => r.id === 'rec_w'));
});


test('a mark that names nothing changes nothing', (t) => {
  for (const value of ['[]', 'null']) {
    const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":${value}}' WHERE id='zork'`);
    assert.deepEqual(dump(file), dump(file, withUnfilteredDb));
    assert.equal(withDb((db) => db.location(), file), withUnfilteredDb((db) => db.location(), file), 'no copy is made');
  }
});

test('a restricted birth can not be worked out from the page name, ages, or a record cited for the parents', (t) => {
  const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["birth"]}', slug='zork-quill-1947' WHERE id='zork';
    UPDATE event_participants SET age_text='28', recorded_json='{"age":28}' WHERE event_id='wed' AND person_id='zork';
    UPDATE event_participants SET age_text='25' WHERE event_id='wed' AND person_id='I2';
    INSERT INTO records(id,title,kind,private) VALUES ('rec_p','Baptism of a son','baptism',0),('rec_f','Baptism of his child','baptism',0);
    INSERT INTO relationship_evidence(relationship_id,record_id) VALUES ('r2','rec_p');
    INSERT INTO person_records(person_id,record_id,via) VALUES ('zork','rec_p','relationship'),('I3','rec_p','relationship'),('zork','rec_f','event');
    INSERT INTO event_evidence(event_id,record_id) VALUES ('birth_a','rec_f');
    INSERT INTO stories(path,title,body) VALUES ('data/s.md','S','[Zork](/osoba/zork-quill-1947/)')`);
  const now = dump(file);
  assert.equal(now.persons.find((p) => p.id === 'zork').slug, null);
  assert.equal(getPersonProfile('zork', file).person.full_name, 'Zork Quill');
  assert.equal(getPersonProfile('zork-quill-1947', file), null);
  const wed = now.event_participants.filter((p) => p.event_id === 'wed');
  assert.deepEqual(wed.map((p) => [p.person_id, p.age_text || '', p.recorded_json || '{}']), [['zork', '', '{}'], ['I2', '25', '{"husband":"Zork"}']]);
  assert.ok(!now.records.some((r) => r.id === 'rec_p'), 'the baptism cited for the parents');
  assert.ok(now.records.some((r) => r.id === 'rec_f'), 'the baptism of his child is not his');
  assert.equal(isPrivateRecordMedia('rec_p.jpg', file), true);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 'data/s.md'").get().body, file), 'Zork');
});

test('a restricted death takes the succession along, a restricted divorce goes for both', (t) => {
  const more = `INSERT INTO events(id,kind,status,year) VALUES ('estate','succession','accepted',2000),('split','divorce','accepted',1980),('mourns','death','accepted',2001);
    INSERT INTO event_participants(event_id,person_id,role) VALUES ('estate','zork','principal'),('split','zork','spouse'),('split','I2','spouse'),('mourns','I2','principal'),('mourns','zork','spouse');`;
  const ids = (mark) => dump(makeDb(t, `${more} UPDATE persons SET extra_json='{"restricted_events":["${mark}"]}' WHERE id='zork'`)).events.map((e) => e.id);
  assert.ok(!ids('death').includes('estate') && ids('death').includes('mourns'), 'the death of his wife stays');
  assert.ok(!ids('divorce').includes('split'));
});

test('the address of a branch keeps no id, whatever the id looks like', (t) => {
  for (const [id, slug] of [['jan_novak', 'b-jan-novak'], ['Šimon.K', 'b-simon-k'], ['@I77x@', 'b-i77x-2']]) {
    const file = makeDb(t, `PRAGMA foreign_keys=OFF; INSERT INTO persons(id,full_name,privacy) VALUES ('${id}','Hidden One','restricted');
      INSERT INTO derived_branches(line_slug,position,slug,root_person_id,name,auto_slug,parent_slug) VALUES ('l',9,'${slug}','${id}','x','${slug}','main'),('l',10,'child','I3','y','b-i3','${slug}')`);
    assert.doesNotMatch(JSON.stringify(dump(file).derived_branches), new RegExp(slug.slice(2).replace(/-2$/, '')), slug);
  }
});

test('the search shows nobody whom the site hides, also when the index was made by an older sync', (t) => {
  const file = makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork';
    INSERT INTO visitor_fts VALUES ('person','zork','Zork Quill','zork quill',NULL,'zork'),('person','I3','Carl Quill','carl quill',NULL,'carl'),('record','rec_z','Quill baptism','quill',NULL,'quill'),('organization','o_zork_only','Quill Ltd','quill',NULL,'quill')`);
  assert.deepEqual(searchFts('quill', undefined, 20, file).map((r) => r.entity_id ?? r.id).filter((x) => /zork|rec_z/i.test(x)), []);
  assert.match(plain(searchFts('quill', undefined, 20, file)), /Carl Quill/);
});

test('a real id or page name that looks like a made-up one keeps its page', (t) => {
  const file = makeDb(t, "UPDATE persons SET slug='private-ryan' WHERE id='I3'; INSERT INTO persons(id,full_name) VALUES ('private-abc','Real Person')");
  assert.equal(getPersonProfile('private-ryan', file).person.full_name, 'Carl Quill');
  assert.equal(getPersonProfile('private-abc', file).person.full_name, 'Real Person');
  assert.ok(listStaticSlugs(file).ancestors.includes('private-ryan'));
});

test('an old id that is an ordinary word takes only links to people away', (t) => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE stories SET body='[line](/rod/quill/) and [him](/osoba/quill/)'");
  assert.equal(withDb((db) => db.prepare('SELECT body FROM stories').get().body, file), '[line](/rod/quill/) and him');
});

test('a folder the site can not write to does not stop it', { skip: process.platform === 'win32' || process.getuid?.() === 0 }, (t) => {
  const file = makeDb(t);
  const setup = new DatabaseSync(file); setup.exec('PRAGMA journal_mode=DELETE'); setup.close();
  fs.chmodSync(path.dirname(file), 0o500);
  try { assert.equal(getPersonProfile('zork', file), null); assert.equal(getPersonProfile('carl', file).person.full_name, 'Carl Quill'); } finally { fs.chmodSync(path.dirname(file), 0o700); }
});

test('year texts and proofs of the parents hold no restricted birth or death', (t) => {
  const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["birth","death"],"years_text":"1947-1999","birth_year":1947,"side_text":[]}' WHERE id='zork';
    UPDATE relationships SET proof_json='{"summary":"Born 1947"}', notes='born 1947' WHERE id='r2'; UPDATE relationships SET proof_json='{"summary":"kept"}' WHERE id='r3';
    INSERT INTO relationship_evidence(relationship_id,record_id,note) VALUES ('r2','rec_c','born 1947')`);
  const now = dump(file);
  for (const table of ['persons', 'relationships', 'relationship_evidence', 'person_computed']) assertNoTrace(JSON.stringify(now[table]), /1947|1999/, table);
  assert.match(now.relationships.find((r) => r.id === 'r3').proof_json, /kept/);
  assertNoTrace(plain([getPersonProfile('zork-quill', file), lib.familyTreeGraph.buildFullFamilyGraph(file), lib.fanChart.renderFanChartSvg('web', file)]), /1947|1999/);
});

test('a private record counts as naming the person for organisations, the log and the search', (t) => {
  const file = makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE records SET private=1 WHERE id='rec_z';
    INSERT INTO visitor_fts VALUES ('record','rec_z','Blanktitle','blanktitle',NULL,'blanktitle')`);
  const now = dump(file);
  assert.ok(!now.organizations.some((o) => o.id === 'o_zork_source'));
  assert.ok(!now.search_log.some((r) => r.id === 'g3'));
  assert.equal(withDb((db) => db.prepare("SELECT count(*) n FROM visitor_fts WHERE visitor_fts MATCH 'blanktitle'").get().n, file), 0);
});

test('a restricted marriage stays restricted when the person is hidden as well', (t) => {
  const now = dump(makeDb(t, `UPDATE persons SET privacy='restricted', extra_json='{"restricted_events":["marriage"]}' WHERE id='zork'`));
  assert.ok(!now.events.some((e) => e.id === 'wed'));
});

test('a restricted death does not show as dead someone who could still live', (t) => {
  const year = new Date().getFullYear();
  const living = (birth) => dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["death"]}' WHERE id='zork'; UPDATE person_computed SET is_living=0, birth_year=${birth} WHERE person_id='zork'`)).person_computed.find((r) => r.person_id === 'zork').is_living;
  assert.equal(living(year - 60), 1);
  assert.equal(living(year - 180), 0);
});

test('cards, old trees and lines of an older workspace tell nothing about the person', (t) => {
  const node = (name, slug, id) => ({ id, name, years: '1947-1999', birth: ['7. 7. 1947', 'p7'], death: ['1999', ''], href: `/osoba/${slug}/`, records: ['rec_z'], male: true, living: false, spouses: [], children: [] });
  const tree = [{ ...node('Carl Quill', 'carl', '@I3@'), years: '1920-1990', birth: ['1920', ''], death: ['1990', ''], records: ['rec_c'], spouses: [{ name: 'Zork Quill', href: '/osoba/zork-quill/', years: '1947' }], children: [node('Zork Quill', 'zork-quill', '@I77@')] }];
  const card = { kind: 'cluster', name: 'Zork Quill (1947)', text: 'about him', linked: ['zork'], matches: { zork: 'x' }, records: [] };
  const other = { kind: 'cluster', name: 'Other Quills', text: 'kept', linked: ['I2'], matches: {}, records: ['rec_b'] };
  const set = (mark) => makeDb(t, `UPDATE persons SET ${mark} WHERE id='zork';
    UPDATE persons SET extra_json='${JSON.stringify({ side_notes: [card, { ...card, linked: [], matches: {}, name: 'x', records: ['rec_z'] }, other], side_text: [{ anchor_id: 'zork', name: 'Children', records: [] }, { anchor_id: 'I2', name: 'kept too', records: [] }] })}' WHERE id='I3';
    UPDATE branches SET extra_json='${JSON.stringify({ person_map: {}, member_slugs: ['zork-quill', 'carl'], tree })}', line_slug='l', slug='old', name='Old';
    UPDATE _meta SET value=json_set(value, '$.lineages[0].surname_line', json('["carl","zork-quill","anna"]'))`);
  const now = dump(set("privacy='restricted'"));
  const carl = JSON.parse(now.persons.find((p) => p.id === 'I3').extra_json);
  assert.deepEqual(carl.side_notes.map((n) => n.name), ['Other Quills']);
  assert.deepEqual(carl.side_text.map((n) => n.name), ['kept too']);
  const branch = JSON.parse(now.branches[0].extra_json);
  assert.deepEqual(branch.member_slugs, ['carl']);
  assert.equal(branch.tree[0].name, 'Carl Quill');
  assert.equal(branch.tree[0].children[0].name, 'Private person');
  assertNoTrace(JSON.stringify([now.branches, now.persons, now._meta]), /zork|1947|1999|I77/i);
  assert.deepEqual(JSON.parse(now._meta[0].value).lineages[0].surname_line, ['carl', 'anna']);
  const birthOnly = JSON.stringify([dump(set(`extra_json='{"restricted_events":["birth"]}', slug='zork-quill-1947'`)).branches]);
  assert.match(birthOnly, /Zork Quill/);
  assertNoTrace(birthOnly, /1947/);
});

test('time windows worked out from the person are gone from undated relatives', (t) => {
  for (const mark of ["privacy='restricted'", `extra_json='{"restricted_events":["birth"]}'`]) {
    const now = dump(makeDb(t, `UPDATE persons SET ${mark} WHERE id='zork'; INSERT INTO persons(id,full_name) VALUES ('U1','Undated child'),('U2','Undated grandchild'),('U3','Far away');
      INSERT INTO person_computed(person_id,is_living,est_birth_min,est_birth_max) VALUES ('U1',0,1960,2000),('U2',0,1973,2030),('U3',0,1700,1750);
      INSERT INTO relationships(id,kind,from_person_id,to_person_id,status) VALUES ('u1','parent_child','zork','U1','accepted'),('u2','parent_child','U1','U2','accepted'),('u3','parent_child','I3','U3','accepted')`)).person_computed;
    const window = (id) => { const r = now.find((x) => x.person_id === id); return [r.est_birth_min, r.est_birth_max]; };
    assert.deepEqual([window('U1'), window('U2'), window('U3')], [[null, null], [null, null], [1700, 1750]], mark);
  }
});

test('an id that holds the restricted year of birth is replaced everywhere, and the page stays', (t) => {
  const file = makeDb(t, `INSERT INTO persons(id,full_name,extra_json) VALUES ('quill_jon_1947','Jon Quill','{"restricted_events":["birth"]}'); INSERT INTO person_computed(person_id,is_living,in_main_component,is_direct_ancestor) VALUES ('quill_jon_1947',0,1,0);
    INSERT INTO person_legacy_ids VALUES ('jon-1947','quill_jon_1947','x'); INSERT INTO relationships(id,kind,from_person_id,to_person_id,status) VALUES ('j1','parent_child','I3','quill_jon_1947','accepted');
    INSERT INTO event_participants(event_id,person_id,role) VALUES ('birth_c','quill_jon_1947','witness'); UPDATE persons SET notes='Born in 1947' WHERE id='quill_jon_1947'; UPDATE person_computed SET birth_year=1947 WHERE person_id='quill_jon_1947';
    INSERT INTO visitor_fts VALUES ('person','quill_jon_1947','Jon Quill','jon quill born in 1947','Jon Quill Born in 1947','jon quill');
    INSERT INTO stories(path,title,body) VALUES ('data/j.md','J','[Jon](/osoba/jon-1947/) and [again](/osoba/quill_jon_1947/)')`);
  yearKey(file);
  assert.doesNotMatch(JSON.stringify(dump(file)), /quill_jon|jon-1947/);
  const id = dump(file).persons.find((p) => p.full_name === 'Jon Quill').id;
  assert.equal(getPersonProfile(id, file).person.full_name, 'Jon Quill');
  assert.match(plain(searchFts('jon', undefined, 5, file)), new RegExp(id));
  assertNoTrace(plain(searchFts('jon', undefined, 5, file)), /1947/);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 'data/j.md'").get().body, file), 'Jon and again');
});

test('a public page and branch with a restricted year survive another worker and a restart', (t) => {
  const mark = `INSERT INTO persons(id,full_name,extra_json) VALUES ('quill_jon_1947','Jon Quill','{"restricted_events":["birth"]}');
    INSERT INTO person_computed(person_id,in_main_component) VALUES ('quill_jon_1947',1);
    UPDATE derived_branches SET root_person_id='quill_jon_1947', slug='b-quill-jon-1947', auto_slug='b-quill-jon-1947', name='Jon' WHERE slug='b-zork'`;
  const file = makeDb(t, mark);
  const code = `const { listStaticSlugs, getPersonProfile, withDb } = await import(${JSON.stringify(new URL('../src/lib/db.ts', import.meta.url).href)});
    const [, file, bookmark] = process.argv;
    const slug = listStaticSlugs(file).relatives[0];
    const branch = withDb(db => db.prepare("SELECT slug FROM derived_branches WHERE name='Jon'").get().slug, file);
    console.log(JSON.stringify({slug, branch, name: getPersonProfile(bookmark || slug, file)?.person.full_name}));`;
  const worker = (bookmark = '') => JSON.parse(execFileSync(process.execPath,
    ['--input-type=module', '-e', code, file, bookmark], { encoding: 'utf8' }));
  const first = worker();
  assert.equal(first.name, 'Jon Quill');
  assert.equal(first.branch, 'b-' + first.slug);
  assertNoTrace(first.slug, /quill|1947/);
  const key = fs.statSync(path.join(path.dirname(file), '.person-url-key'));
  if (process.platform !== 'win32') assert.equal(key.mode & 0o077, 0);
  assert.equal(getPersonProfile(first.slug, file)?.person.full_name, first.name);
  assert.deepEqual(worker(first.slug), first);
  assert.notEqual(listStaticSlugs(makeDb(t, mark)).relatives[0], first.slug, 'each workspace has its own key');
});

const familySetup = "UPDATE relationships SET role='mother' WHERE id='r3'; INSERT INTO relationships(id,kind,from_person_id,to_person_id,status) VALUES ('pair','couple','zork','I2','accepted');";

test('a family with a hidden parent has the same address in a static build and a live worker', t => {
  const file = makeDb(t, familySetup);
  const { listStaticFamilyIds, getFamilyPage } = lib.views;
  const original = listStaticFamilyIds(file);
  assert.ok(original.includes('zork-quill-a-bea'));
  const change = sql => {
    const db = new DatabaseSync(file);
    try { db.exec(sql); } finally { db.close(); }
  };
  change("UPDATE persons SET privacy='restricted' WHERE id='zork'");
  const code = `const { listStaticFamilyIds } = await import(${JSON.stringify(new URL('../src/lib/views.ts', import.meta.url).href)});
    console.log(JSON.stringify(listStaticFamilyIds(process.argv[1])));`;
  const built = () => JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', code, file],
    { encoding: 'utf8', env: { ...process.env, GENEALOGY_MODE: 'static' } }));
  const urls = built();
  assert.deepEqual(urls, listStaticFamilyIds(file));
  const families = urls.filter(id => id.startsWith('family-'));
  assert.equal(families.length, 1);
  const page = getFamilyPage(families[0], file);
  assert.equal(page.father.full_name, 'Private person');
  assert.equal(page.mother.full_name, 'Bea Moss');
  assert.deepEqual(page.children.map(c => c.full_name), ['Anna Quill']);
  assert.match(page.father.id, /^private-[0-9a-f]{12}$/);
  assert.equal(page.father.profile_url, undefined);
  assert.ok(!families[0].includes(page.father.id));
  assert.ok(!families[0].includes('zork'));
  assert.ok(!JSON.stringify(lib.familyTreeGraph.buildFullFamilyGraph(file)).includes(families[0]));
  assert.equal(getFamilyPage('zork-quill-a-bea', file), null);
  assert.equal(getFamilyPage('zork-a-bea', file), null);
  assert.equal(getFamilyPage(page.father.id + '-a-bea', file), null);
  assert.equal(getFamilyPage('bea-a-' + page.father.id, file), null);
  assert.equal(getFamilyPage(page.father.id + '-rodina', file), null);
  assert.equal(getFamilyPage('@I77@-a-bea', file), null);
  change("UPDATE persons SET privacy='default', slug='zork-quill-1947', extra_json='{\"restricted_events\":[\"birth\"]}' WHERE id='zork'");
  assert.deepEqual(built(), listStaticFamilyIds(file));
  assert.ok(built().includes('zork-a-bea'));
  assert.equal(getFamilyPage(families[0], file), null);
  change("UPDATE persons SET slug='zork-quill', extra_json='{}' WHERE id='zork'");
  assert.deepEqual(built(), original);
});

test('a childless couple keeps the visible partner on the right side when the first partner is hidden', t => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='I2'; " +
    "INSERT INTO relationships(id,kind,from_person_id,to_person_id,status) VALUES ('pair','couple','I2','I3','accepted')");
  // Two families here have a hidden parent, and their addresses sort by a random key.
  const page = lib.views.listStaticFamilyIds(file).filter(id => id.startsWith('family-'))
    .map(id => lib.views.getFamilyPage(id, file)).find(p => JSON.stringify(p).includes('Carl Quill'));
  assert.equal(page.father.full_name, 'Carl Quill');
  assert.equal(page.mother.full_name, 'Private person');
});

const unknownFamily = 'family-' + '0'.repeat(24);

test('a made-up family address does not scan an unmarked tree or rescan an empty result', t => {
  const plain = makeDb(t, null);
  const hidden = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='zork'; DELETE FROM relationships");
  const prepare = t.mock.method(DatabaseSync.prototype, 'prepare');
  const scans = () => prepare.mock.calls.filter(c => /SELECT from_person_id AS a, to_person_id AS b/.test(c.arguments[0])).length;
  assert.equal(lib.views.getFamilyPage(unknownFamily, plain), null);
  assert.equal(scans(), 0);
  assert.equal(lib.views.getFamilyPage(unknownFamily, hidden), null);
  assert.equal(lib.views.getFamilyPage(unknownFamily, hidden), null);
  assert.equal(scans(), 1);
});

const posixModes = { skip: process.platform === 'win32' || process.getuid?.() === 0 };

test('a branch with a hidden founder has the same address in a static build and a live worker', t => {
  const file = makeDb(t);
  const { listStaticBranchPaths } = lib.views;
  const code = `const { listStaticBranchPaths } = await import(${JSON.stringify(new URL('../src/lib/views.ts', import.meta.url).href)});
    console.log(JSON.stringify(listStaticBranchPaths(process.argv[1])));`;
  const built = JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', code, file],
    { encoding: 'utf8', env: { ...process.env, GENEALOGY_MODE: 'static' } }));
  assert.deepEqual(built, listStaticBranchPaths(file));
  const [branch] = built.branches.filter(b => b.branch.startsWith('b-'));
  assert.match(branch.branch, /^b-[0-9a-f]{24}$/);
  assert.ok(lib.lineages.getBranchPageData('l', branch.branch, file));
  assert.equal(lib.lineages.getBranchPageData('l', 'b-zork', file), null);
  const { alias } = withDb(db => db.prepare("SELECT alias FROM temp.hidden_person WHERE id = 'zork'").get(), file);
  assert.ok(!branch.branch.includes(alias.replace('private-', '')));
  const other = lib.views.listStaticBranchPaths(makeDb(t)).branches.find(b => b.branch.startsWith('b-'));
  assert.notEqual(other.branch, branch.branch, 'each workspace has its own key');
});

test('every place that names the branch of a hidden founder agrees on its address', t => {
  const file = makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork';
    INSERT INTO derived_branches(line_slug,position,slug,root_person_id,name,auto_slug,parent_slug) VALUES
      ('l',8,'b-zork-2','zork','x','b-zork-2','b-zork'),('l',9,'own','I3','y','b-zork','main');
    INSERT INTO derived_branch_members(line_slug,person_id,parent_id,branch_slug) VALUES ('l','I2','I3','b-zork');
    UPDATE _meta SET value=json_set(value, '$.branch_redirects', json('{"branches":{"l/old":"l/b-zork"}}')) WHERE key='project_json'`);
  const { branches, members, drawing, project } = withDb(db => ({
    branches: db.prepare('SELECT slug, auto_slug, parent_slug FROM derived_branches ORDER BY position').all(),
    members: db.prepare("SELECT branch_slug FROM derived_branch_members WHERE person_id='I2'").get(),
    drawing: db.prepare('SELECT data_json FROM branch_drawings').get().data_json,
    project: db.prepare("SELECT value FROM _meta WHERE key='project_json'").get().value,
  }), file);
  const address = branches[0].slug;
  assert.match(address, /^b-[0-9a-f]{24}$/);
  assert.deepEqual([branches.find(b => b.parent_slug === address).slug, branches.find(b => b.slug === 'own').auto_slug, members.branch_slug],
    [address + '-2', address, address]);
  for (const text of [drawing, project]) {
    assert.ok(text.includes(address));
    assert.doesNotMatch(text, /b-private-|b-zork/);
  }
});

test('a missing or damaged address key stops a build that needs the address of a branch', t => {
  const code = `const { listStaticBranchPaths } = await import(${JSON.stringify(new URL('../src/lib/views.ts', import.meta.url).href)});
    listStaticBranchPaths(process.argv[1]);`;
  const build = (file, env) => () => execFileSync(process.execPath, ['--input-type=module', '-e', code, file],
    { encoding: 'utf8', stdio: 'pipe', env: { ...process.env, GENEALOGY_MODE: 'static', ...env } });
  const file = makeDb(t), folder = path.dirname(file);
  assert.throws(build(file, { GENEALOGY_PERSON_URL_KEY_DIR: path.join(folder, 'gone') }), /ENOENT|build once with write access/i);
  assert.ok(!fs.existsSync(path.join(folder, '.person-url-key')));
  fs.writeFileSync(path.join(folder, '.person-url-key'), '', { mode: 0o600 });
  assert.throws(() => lib.views.listStaticBranchPaths(file), /address key/i);
});

test('a dangling link in place of the address key stops the live site too', posixModes, t => {
  const file = makeDb(t);
  fs.symlinkSync('nowhere', path.join(path.dirname(file), '.person-url-key'));
  assert.throws(() => lib.views.listStaticBranchPaths(file), /address key/i);
});

test('hiding someone who founded no branch creates no address key', t => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='I2'");
  assert.equal(getPersonProfile('bea', file), null);
  assert.ok(!fs.existsSync(path.join(path.dirname(file), '.person-url-key')));
});

test('a read-only site without an address key keeps running when a hidden person founded a branch', posixModes, t => {
  const file = makeDb(t);
  const db = new DatabaseSync(file); db.exec('PRAGMA journal_mode=DELETE'); db.close();
  const warn = t.mock.method(console, 'warn', () => {});
  const code = `const { listStaticBranchPaths } = await import(${JSON.stringify(new URL('../src/lib/views.ts', import.meta.url).href)});
    listStaticBranchPaths(process.argv[1]);`;
  fs.chmodSync(path.dirname(file), 0o500);
  try {
    const [branch] = lib.views.listStaticBranchPaths(file).branches.filter(b => b.branch.startsWith('b-'));
    assert.match(branch.branch, /^b-private-/);
    assert.equal(warn.mock.callCount(), 1);
    assert.throws(() => execFileSync(process.execPath, ['--input-type=module', '-e', code, file],
      { encoding: 'utf8', stdio: 'pipe', env: { ...process.env, GENEALOGY_MODE: 'static' } }), /build once with write access/i);
  } finally { fs.chmodSync(path.dirname(file), 0o700); }
});

test('a damaged key stops a hidden family lookup', t => {
  // I2 founded no branch, so only the family address needs the key here.
  const file = makeDb(t, familySetup + "UPDATE persons SET privacy='restricted' WHERE id='I2'");
  fs.writeFileSync(path.join(path.dirname(file), '.person-url-key'), '', { mode: 0o600 });
  assert.throws(() => lib.views.getFamilyPage(unknownFamily, file), /address key/i);
});

test('a family of hidden parents stays only for a public child', t => {
  const file = makeDb(t, familySetup + "UPDATE persons SET privacy='restricted' WHERE id IN ('zork','I2')");
  const { listStaticFamilyIds, getFamilyPage } = lib.views;
  const family = listStaticFamilyIds(file).find(id => id.startsWith('family-'));
  assert.ok(family);
  assert.equal(getFamilyPage(family, file).children[0].full_name, 'Anna Quill');
  const db = new DatabaseSync(file);
  db.exec("UPDATE persons SET privacy='restricted' WHERE id='I1'");
  db.close();
  assert.ok(!listStaticFamilyIds(file).includes(family));
  assert.equal(getFamilyPage(family, file), null);
});

test('a damaged address key stops the page instead of changing its address', (t) => {
  const file = makeDb(t, `INSERT INTO persons(id,full_name,extra_json) VALUES ('quill_jon_1947','Jon Quill','{"restricted_events":["birth"]}')`);
  fs.writeFileSync(path.join(path.dirname(file), '.person-url-key'), '', { mode: 0o600 });
  assert.throws(() => listStaticSlugs(file), /address key/i);
});

const datedMark = `INSERT INTO persons(id,full_name,extra_json) VALUES ('quill_jon_1947','Jon Quill','{"restricted_events":["birth"]}')`;

test('a missing key on a read-only site blocks hidden family addresses and leaves relatives readable', posixModes, t => {
  const file = makeDb(t, familySetup + "UPDATE persons SET privacy='restricted' WHERE id='zork'");
  const db = new DatabaseSync(file); db.exec('PRAGMA journal_mode=DELETE'); db.close();
  fs.chmodSync(path.dirname(file), 0o500);
  try {
    assert.throws(() => lib.views.listStaticFamilyIds(file), /build once with write access/i);
    assert.throws(() => lib.views.getFamilyPage(unknownFamily, file), /build once with write access/i);
    assert.equal(lib.views.getFamilyPage('zork-quill-a-bea', file), null);
    assert.equal(getPersonProfile('bea', file).person.full_name, 'Bea Moss');
  } finally { fs.chmodSync(path.dirname(file), 0o700); }
});

test('a read-only site without an address key explains how to prepare it', posixModes, t => {
  const file = makeDb(t, datedMark);
  const db = new DatabaseSync(file); db.exec('PRAGMA journal_mode=DELETE'); db.close();
  fs.chmodSync(path.dirname(file), 0o500);
  try { assert.throws(() => listStaticSlugs(file), /\.person-url-key.*build once with write access/i); }
  finally { fs.chmodSync(path.dirname(file), 0o700); }
});

test('repair the address key permissions once and refuse a mount that ignores chmod', posixModes, t => {
  const file = makeDb(t, datedMark);
  const key = path.join(path.dirname(file), '.person-url-key');
  fs.writeFileSync(key, Buffer.alloc(32), { mode: 0o600 });
  fs.chmodSync(key, 0o777);
  listStaticSlugs(file);
  assert.equal(fs.statSync(key).mode & 0o777, 0o600);
  const second = makeDb(t, datedMark);
  const other = path.join(path.dirname(second), '.person-url-key');
  fs.copyFileSync(key, other);
  fs.chmodSync(other, 0o777);
  const chmod = t.mock.method(fs, 'chmodSync', () => {});
  assert.throws(() => listStaticSlugs(second), /\.person-url-key.*0600/);
  assert.equal(chmod.mock.callCount(), 1);
});

test('abandoned temporary address keys are removed', t => {
  const file = makeDb(t, datedMark);
  const stale = path.join(path.dirname(file), '.person-url-key.2147483647.0123456789abcdef01234567');
  fs.writeFileSync(stale, '');
  listStaticSlugs(file);
  assert.equal(fs.existsSync(stale), false);
});

test('looking up a key outside the stage leaves filtered copies in that folder alone', t => {
  const file = makeDb(t, datedMark);
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-key-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const copy = path.join(work, '.filtered-2147483647-abcd.sqlite');
  fs.writeFileSync(copy, '');
  const previous = process.env.GENEALOGY_PERSON_URL_KEY_DIR;
  process.env.GENEALOGY_PERSON_URL_KEY_DIR = work;
  try { listStaticSlugs(file); } finally {
    if (previous === undefined) delete process.env.GENEALOGY_PERSON_URL_KEY_DIR;
    else process.env.GENEALOGY_PERSON_URL_KEY_DIR = previous;
  }
  assert.ok(fs.existsSync(copy));
});

test('a marked id inside another id respects digit and Unicode letter boundaries', t => {
  const kept = ['I19470', 'I194700', 'ÉI1947', '李I1947', 'é柯1947', 'ØÉté1947'];
  const renamed = ['I1947', 'I1947-son', 'child_I1947', '柯1947', '子-柯1947', 'Été1947', 'Été1947-fille'];
  const file = makeDb(t, null);
  const db = new DatabaseSync(file);
  for (const id of [...kept, ...renamed]) {
    const mark = ['I1947', '柯1947', 'Été1947'].includes(id) ? '{"restricted_events":["birth"]}' : '{}';
    db.prepare('INSERT INTO persons(id, slug, full_name, extra_json) VALUES (?,?,?,?)').run(id, id + '-page', 'Example', mark);
    db.prepare('INSERT INTO person_legacy_ids VALUES (?, ?, ?)').run('old-' + id, id, 'x');
  }
  db.close();
  const now = dump(file);
  for (const id of kept) {
    assert.ok(now.persons.some(p => p.id === id && p.slug === id + '-page'), id);
    assert.ok(now.person_legacy_ids.some(r => r.legacy_id === 'old-' + id), id);
  }
  for (const id of renamed) assert.ok(!now.persons.some(p => p.id === id), id);
});

test('the filtered copy erases deleted rows', (t) => {
  assert.equal(withDb(db => db.prepare('PRAGMA secure_delete').get().secure_delete, makeDb(t)), 1);
});

test('the branch of someone whose id holds a restricted year keeps working under a new address', (t) => {
  const drawing = (own) => ({ box: [0, 0, 9, 9], center: [1, 1], dots: [[own, 1, 2, 1, 'b-quill-jon-1947']], curves: [], rings: [], names: [] });
  const file = makeDb(t, `INSERT INTO persons(id,full_name,extra_json) VALUES ('quill_jon_1947','Jon Quill','{"restricted_events":["birth"]}'),('quill_jon_1947-son','Jon Son','{}'); INSERT INTO person_computed(person_id,is_living) VALUES ('quill_jon_1947',0);
    INSERT INTO persons(id,full_name) VALUES ('I4567','Other Person');
    UPDATE persons SET slug='quill-jon-1947-son' WHERE id='quill_jon_1947-son';
    INSERT INTO person_computed(person_id,in_main_component,is_living,profile_url) VALUES ('quill_jon_1947-son',1,0,'/relative/quill-jon-1947-son/');
    INSERT INTO person_legacy_ids VALUES ('son-1947','quill_jon_1947-son','x');
    UPDATE derived_branches SET root_person_id='quill_jon_1947', slug='b-quill-jon-1947', auto_slug='b-quill-jon-1947', name='Jon' WHERE slug='b-zork'; INSERT INTO derived_branch_members(line_slug,person_id,part,branch_slug) VALUES ('l','quill_jon_1947','side','b-quill-jon-1947');
    UPDATE branch_drawings SET data_json='${JSON.stringify({ wide: drawing('quill_jon_1947'), narrow: null, trees: [], clusters: [], groups: [{ key: 'b-quill-jon-1947', color: '#111', people: 1, branches: ['b-quill-jon-1947'] }], families: [{ key: 'b-quill-jon-1947', color: '#111', people: 1 }] })}';
    UPDATE stories SET body='[his branch](/rod/l/b-quill-jon-1947/)'`);
  yearKey(file);
  const now = dump(file);
  assertNoTrace(JSON.stringify([now.derived_branches, now.derived_branch_members, now.branch_drawings]), /1947/);
  assertNoTrace(withDb((db) => db.prepare('SELECT body FROM stories').get().body, file), /1947/);
  const slug = now.derived_branches.find((b) => b.name === 'Jon').slug;
  assert.ok(JSON.stringify(now.branch_drawings).includes(slug), 'the drawing and the branch agree');
  assertNoTrace(plain(CALLS.branchTree.branchTree(file)), /1947/);
  const son = now.persons.find((p) => p.full_name === 'Jon Son');
  assert.doesNotMatch(son.id, /quill_jon_1947/);
  assert.notEqual(son.id, now.persons.find((p) => p.full_name === 'Jon Quill').id);
  assert.equal(getPersonProfile(son.id, file).person.full_name, 'Jon Son');
  assert.doesNotMatch(plain([listStaticSlugs(file), now.person_legacy_ids, now.person_computed]), /son-1947|1947-son/);
  assert.ok(now.persons.some((p) => p.id === 'I4567'));
});

test('the finished map of an older branch goes when a marked person belongs to the branch', (t) => {
  const map = { points: [{ year: 1947, name: 'Town', lat: 50, lon: 14, label: 'Zork Quill (birth)' }], summary: 'From Town' };
  const of = (mark, members) => JSON.parse(dump(makeDb(t, `UPDATE persons SET ${mark} WHERE id='zork'; UPDATE branches SET extra_json='${JSON.stringify({ map, member_slugs: members })}'`)).branches[0].extra_json).map;
  assert.equal(of("privacy='restricted'", ['carl']), undefined, 'named in the map');
  assert.equal(of(`extra_json='{"restricted_events":["birth"]}'`, ['carl']), undefined, 'named with a restricted birth');
  map.points[0].label = '';
  assert.equal(of("privacy='restricted'", ['zork-quill']), undefined, 'a member');
  assert.deepEqual(of("privacy='restricted'", ['carl']), map, 'of others');
  assert.equal(of("privacy='restricted', slug='quill'", ['quill']), undefined, 'a member whose page name is an ordinary word');
});

test('time windows that come from a restricted marriage are gone for both', (t) => {
  const now = dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["marriage"]}' WHERE id='zork'; UPDATE person_computed SET birth_year=NULL, est_birth_min=1900, est_birth_max=1956 WHERE person_id IN ('zork','I2')`)).person_computed;
  for (const id of ['zork', 'I2']) assert.deepEqual([now.find((r) => r.person_id === id).est_birth_min, now.find((r) => r.person_id === id).est_birth_max], [null, null], id);
});

test('notes with the restricted year and events known only from the hidden record go, others stay', (t) => {
  const file = (notes) => makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["death"]}', notes='${notes}' WHERE id='zork';
    INSERT INTO records(id,title,kind,private) VALUES ('act','Death of Zork','death',0),('census','Census','census',0);
    INSERT INTO events(id,kind,status,year) VALUES ('dies','death','accepted',1999),('lived','residence','accepted',1999),('counted','residence','accepted',1990),('both','residence','accepted',1991),('declared','residence','accepted',1999);
    INSERT INTO event_participants(event_id,person_id,role) VALUES ('dies','zork','principal'),('lived','zork','household_head'),('counted','zork','household_head'),('both','zork','principal'),('declared','I2','principal');
    INSERT INTO event_evidence(event_id,record_id) VALUES ('dies','act'),('lived','act'),('counted','census'),('both','act'),('both','census'),('declared','act')`);
  const now = dump(file('Died in 1999 at home'));
  assert.equal(now.persons.find((p) => p.id === 'zork').notes, '');
  assert.equal(dump(file('Kept bees since 1970')).persons.find((p) => p.id === 'zork').notes, 'Kept bees since 1970');
  const found = (f, q) => plain(searchFts(q, undefined, 5, f));
  const indexed = file('Died in 1999 at home');
  const lagging = new DatabaseSync(indexed); lagging.exec("INSERT INTO visitor_fts VALUES ('person','zork','Zork Quill','zork quill died in 1999 at home','Zork Quill Died in 1999 at home','zork quill')"); lagging.close();
  assert.equal(found(indexed, '1999'), '[]');
  assert.match(found(indexed, 'zork'), /Zork Quill/);
  assertNoTrace(found(indexed, 'zork'), /1999/);
  const married = dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["marriage"]}', notes='Married in 1975' WHERE id='zork'`));
  assert.equal(married.persons.find((p) => p.id === 'zork').notes, '');
  const ids = now.events.map((e) => e.id);
  assert.deepEqual(['dies', 'lived', 'counted', 'both', 'declared'].filter((id) => ids.includes(id)), ['counted', 'both', 'declared']);
});

test('a blanked JSON field stays readable JSON', (t) => {
  for (const mark of ["privacy='restricted'", `extra_json='{"restricted_events":["birth","death","marriage"]}'`]) {
    const file = makeDb(t, `UPDATE persons SET ${mark} WHERE id='zork'; UPDATE records SET private=1 WHERE id='rec_w'`);
    const before = dump(file, withUnfilteredDb);
    for (const [table, rows] of Object.entries(dump(file))) {
      for (const row of rows) for (const [column, value] of Object.entries(row)) {
        if (!column.endsWith('_json') || value === null || before[table].some((r) => r[column] === value)) continue; // as the sync stored it
        assert.doesNotThrow(() => JSON.parse(value), `${table}.${column} = ${JSON.stringify(value)}`);
      }
    }
  }
});

test('taking a link out of a list in a JSON field leaves the field readable, and every place page works', (t) => {
  const file = makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork';
    INSERT INTO places(id,name,extra_json) VALUES ('pl_list','Listed','${JSON.stringify({ rows: [{ text: 'Home of [Zork](/osoba/zork-quill/) [sic]' }, ['[Zork](/osoba/zork/)', '[Carl](/osoba/carl/)']] })}')`);
  const extra = withDb((db) => db.prepare("SELECT extra_json FROM places WHERE id = 'pl_list'").get().extra_json, file);
  assert.deepEqual(JSON.parse(extra), { rows: [{ text: 'Home of Zork [sic]' }, ['Zork', '[Carl](/osoba/carl/)']] });
  assert.ok(getPlacePage('p1', file) || getPlacePage('pl_list', file));
});

test('small remains: stored address, undated restricted death, namesakes in old trees', (t) => {
  const stored = dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["birth"]}', slug='zork-quill-1947' WHERE id='zork'; UPDATE person_computed SET profile_url='/osoba/zork-quill-1947/' WHERE person_id='zork'`));
  assertNoTrace(JSON.stringify(stored.person_computed), /1947/);
  const undated = (living) => dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["death"]}' WHERE id='zork'; UPDATE person_computed SET is_living=0, birth_year=NULL, est_birth_max=NULL WHERE person_id='zork'; UPDATE person_computed SET is_living=${living} WHERE person_id='I1'`)).person_computed.find((r) => r.person_id === 'zork').is_living;
  assert.deepEqual([undated(1), undated(0)], [1, 0], 'with and without a living child');
  const tree = [{ id: '@N1@', name: 'Zork Quill', slug: 'zork-quill-1820', href: '/osoba/zork-quill-1820/', years: '1820', spouses: [], children: [{ name: 'Zork Quill', slug: 'zork-quill-1947', href: '', years: '1947', spouses: [], children: [] }] }];
  const byOldId = [{ id: '@N9@', name: 'Zork Quill', years: '1820', spouses: [], children: [] }];
  assert.equal(JSON.parse(dump(makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; INSERT INTO persons(id,full_name) VALUES ('N1','Zork Quill'); INSERT INTO person_legacy_ids VALUES ('@N9@','N1','x'); UPDATE branches SET extra_json='${JSON.stringify({ tree: byOldId })}'`)).branches[0].extra_json).tree[0].name, 'Zork Quill');
  const old = JSON.parse(dump(makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; INSERT INTO persons(id,slug,full_name) VALUES ('N1','zork-quill-1820','Zork Quill'); UPDATE branches SET extra_json='${JSON.stringify({ tree })}'`)).branches[0].extra_json).tree;
  assert.deepEqual([old[0].name, old[0].children[0].name], ['Zork Quill', 'Private person']);
  const kept = JSON.stringify(dump(makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='zork'; UPDATE branches SET extra_json='${JSON.stringify({ tree: tree[0].children })}'`)).branches);
  assertNoTrace(kept, /1947/);
});

test('a link to the branch of the person goes, and lineage pages do not link to them', (t) => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE stories SET body='[his branch](/rod/l/b-zork/) and [the line](/rod/l/)'");
  assert.equal(withDb((db) => db.prepare('SELECT body FROM stories').get().body, file), 'his branch and [the line](/rod/l/)');
  assert.doesNotMatch(plain(lib.lineages.getLineagePageData('l', file)), /\/private-/);
});

test('when the last mark is lifted the copy is let go', (t) => {
  const file = makeDb(t);
  withDb(() => 0, file);
  assert.equal(copyInUse(), true);
  const db = new DatabaseSync(file); db.exec("UPDATE persons SET privacy='default'"); db.close();
  withDb(() => 0, file);
  assert.equal(copyInUse(), false);
});

test('an unknown privacy value and a damaged event mark hide rather than show', (t) => {
  const unknown = makeDb(t, "UPDATE persons SET privacy='Whatever' WHERE id='zork'");
  assert.doesNotMatch(JSON.stringify(dump(unknown).persons), /zork/i);
  const damaged = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events": broken' WHERE id='zork'`);
  assert.doesNotMatch(JSON.stringify(dump(damaged).persons), /zork/i);
});

test('one connection sees one state, also when a sync marks someone meanwhile', (t) => {
  const file = makeDb(t, null);
  const writer = new DatabaseSync(file);
  withDb((db) => {
    assert.equal(db.prepare('SELECT count(*) n FROM events').get().n, 7);
    writer.exec("UPDATE persons SET privacy='restricted' WHERE id='zork'; DELETE FROM events");
    assert.equal(db.prepare('SELECT count(*) n FROM events').get().n, 7);
  }, file);
  writer.close();
  assert.doesNotMatch(JSON.stringify(dump(file).persons), /zork/i);
});

// Everything that feeds a page or data file. A new exported function with a database must be added here.
const viaDb = (fn) => (file) => withDb(fn, file);
const CALLS = {
  pedigreeSteps: { pedigreeSteps: (f) => withDb((db) => lib.pedigreeSteps.pedigreeSteps(db, 'I1'), f) },
  branchTree: { derivedBranches: viaDb((db, m) => lib.branchTree.derivedBranches(db)), branchTree: viaDb((db) => lib.branchTree.branchTree(db, 'l', { name: 'L', locale: 'en', base: '/lineage/l/', focus: '' })), hasDerivedBranches: viaDb((db) => lib.branchTree.hasDerivedBranches(db)) },
  db: {
    privateRecordIds: null, hiddenRecordMediaIds: null, isPrivateRecordMedia: null, withDb: null, withUnfilteredDb: null, // no output for visitors
    isRecordHiddenBySensitiveOrg: null, isOrganizationSlugHidden: null, formatRecordTitleAndSummary: null, // helpers of the functions below
    vitalRegisterDocIds: null,
    areOrganizationsEnabled: (f) => lib.db.areOrganizationsEnabled(f), getProjectConfig: (f) => lib.db.getProjectConfig(f),
    getPersonUrlsByIds: (f) => lib.db.getPersonUrlsByIds(['I1', 'I2', 'I3', 'zork'], f), getStats: (f) => lib.db.getStats(f),
    getPersonProfile: (f) => ['anna', 'bea', 'carl', 'zork-quill', 'zork'].map((s) => lib.db.getPersonProfile(s, f)),
    getAddressPage: (f) => lib.db.getAddressPage('a1', f), getPlacePage: (f) => ['p1', 'p7'].map((id) => { const page = lib.db.getPlacePage(id, f); if (page) delete page.place; return page; }),
    getPhotoPage: null, // photoPage below, and scripts/photoPage.test.mjs
    getRecordPage: (f) => ['rec_a', 'rec_b', 'rec_c', 'rec_w', 'rec_z'].map((r) => lib.db.getRecordPage(r, f)),
    listOrganizations: (f) => lib.db.listOrganizations(f), getOrganizationPage: (f) => ['o_both', 'o_zork_only', 'o_zork_source'].map((o) => lib.db.getOrganizationPage(o, f)),
    listAddresses: (f) => lib.db.listAddresses(50, f), listPlaces: (f) => lib.db.listPlaces(f).map((p) => ({ ...p, id: 0, slug: 0, page_url: 0, url: 0 })), listRecords: (f) => lib.db.listRecords(50, 0, f),
    listVisibleRecordsForPage: (f) => lib.db.listVisibleRecordsForPage(f), searchFts: null, // the index: tests/test_restricted_search.py
    listSheetSlugs: (f) => lib.db.listSheetSlugs(f), isHiddenPerson: null,
    listStaticSlugs: (f) => { const s = lib.db.listStaticSlugs(f); delete s.places; return s; },
  },
  familyMapData: { getFamilyMapPayload: (f) => lib.familyMapData.getFamilyMapPayload(false, f) },
  familyTreeGraph: { buildFullFamilyGraph: (f) => lib.familyTreeGraph.buildFullFamilyGraph(f) },
  fanChart: { renderFanChartSvg: (f) => [lib.fanChart.renderFanChartSvg('web', f), lib.fanChart.renderFanChartSvg('poster', f), lib.fanChart.renderFanChartSvg('web', f, 'zork-quill')] },
  insights: { getOverviewInsights: (f) => lib.insights.getOverviewInsights(f), getPlaceTimeline: null },
  lineages: { getLineagePageData: (f) => lib.lineages.getLineagePageData('l', f), getBranchPageData: (f) => ['b-zork', 'main'].map((b) => lib.lineages.getBranchPageData('l', b, f)), retiredBranchPath: (f) => lib.lineages.retiredBranchPath('l', 'old', f) },
  metroTimeline: { getMetroTimeline: (f) => lib.metroTimeline.getMetroTimeline(f), getLineageHistoricalMaps: (f) => lib.metroTimeline.getLineageHistoricalMaps(null, f) },
  fanPoster: { finishedPoster: null }, // its own test below
  mvcrCoverage: { mvcrCoverage: null }, inseeCoverage: { inseeCoverage: null }, // shares in per cent only
  scanMarks: { marksOfRecord: viaDb((db) => lib.scanMarks.marksOfRecord(db, JSON.stringify(['zork', 'I3'].map((id) => ({ id: 'm', box: [0, 0, 1, 1], text: 'kept', person_id: id }))), 'Living person', (r) => ({ name: r.full_name, years: String(r.birth_year), url: r.slug, living: false }))) },


  logCoverage: { shownLogEntries: null }, // a condition for a query, no data
  photoPage: { photoRows: (f) => withDb((db) => lib.photoPage.photoRows(db), f), photoFaces: viaDb((db) => lib.photoPage.photoFaces(db, JSON.stringify(['zork', 'I3', 'I2'].map((id, i) => ({ id: `m${i}`, box: [i / 9, 0, 1, 1], person_id: id }))), (id) => { const p = db.prepare('SELECT * FROM persons WHERE id = ?').get(id); return p ? { name: p.full_name, short: p.given_name, years: '', url: p.slug, sex: p.sex } : null; })) },
  personSearches: { personSearches: (f) => withDb((db) => ['I1', 'I2', 'I3', 'zork'].map((id) => lib.personSearches.personSearches(db, id, { birth: null, marriage: null, death: null }, '1')), f) },
  views: {
    getMapData: (f) => { const m = lib.views.getMapData(f); return { ...m, places: 0 }; }, getFanChartNodes: (f) => lib.views.getFanChartNodes(6, f), getLineagesAndBranches: (f) => lib.views.getLineagesAndBranches(f),
    getBranchDetail: (f) => ['old', 'b-zork', 'main'].map((b) => lib.views.getBranchDetail('l', b, f)), getFullFamilyList: (f) => [lib.views.getFullFamilyList('', '', 200, f), lib.views.getFullFamilyList('zork', '', 200, f)],
    listStories: null, getLineageStoryGroups: null, getMainStory: null, getStoryBySlug: null, getNews: null, getStructuredNews: null, getCuriosities: null, // free text, listed by `person privacy`
    getResearchPageData: (f) => lib.views.getResearchPageData(f), getResearchTracker: (f) => lib.views.getResearchTracker('open', '', f), getGenerationCoverage: (f) => lib.views.getGenerationCoverage(f),
    listAncestorsByGeneration: (f) => lib.views.listAncestorsByGeneration(f), getRecordsByIds: (f) => lib.views.getRecordsByIds(['rec_a', 'rec_b', 'rec_z'], f),
    getFamilyPage: (f) => lib.views.listStaticFamilyIds(f).map((id) => lib.views.getFamilyPage(id, f)), listResearchLog: (f) => lib.views.listResearchLog(50, f), listAllDocuments: (f) => lib.views.listAllDocuments(f),
    exportGedcom551: (f) => lib.views.exportGedcom551(f), listStaticFamilyIds: (f) => lib.views.listStaticFamilyIds(f), listStaticBranchPaths: (f) => lib.views.listStaticBranchPaths(f),
  },
};

test('a site that shows living people gives them no large-print sheet, and no photo with them to others', (t) => {
  // Bea (I2) lives. d8 shows Carl alone, d9 Carl with her; only a site that hides her drops d9 altogether.
  const file = makeDb(t, "UPDATE person_computed SET is_living = (person_id = 'I2'); DELETE FROM documents; DELETE FROM document_persons; INSERT INTO documents(id,caption,person_ids_json) VALUES ('d8','Carl','[\"I3\"]'),('d9','Carl and Bea','[\"I3\",\"I2\"]'); INSERT INTO document_persons(document_id,person_id) VALUES ('d8','I3'),('d9','I3'),('d9','I2')");
  const slugs = JSON.stringify(lib.db.listSheetSlugs(file));
  assert.ok(slugs.includes('anna') && slugs.includes('carl') && !slugs.includes('bea'), slugs);
  assert.ok(JSON.stringify(listStaticSlugs(file)).includes('bea'), 'her profile stays');
  assert.deepEqual(getPersonProfile('I3', file).documents.map((d) => [d.id, d.with_living]), [['d8', false], ['d9', true]]);
});

test('someone without computed data counts as living for the large-print sheet, also on a site that shows living people', (t) => {
  const file = makeDb(t, "DELETE FROM person_computed WHERE person_id = 'I2'");
  assert.equal(getPersonProfile('I2', file).person.is_living, true);                                     // so the page answers 404
  assert.equal(getPersonProfile('I1', file).parents.find((x) => x.person.id === 'I2').person.is_living, true);
  assert.ok(!JSON.stringify(lib.db.listSheetSlugs(file)).includes('bea'));
  assert.equal(getPersonProfile('I3', file).person.is_living, false);
});

for (const [who, label, change] of [
  ['restricted', 'Private person', "UPDATE persons SET privacy='restricted' WHERE id='zork'"],
  ['living, with the setting off', 'Living person', "UPDATE person_computed SET is_living = (person_id = 'zork'); UPDATE _meta SET value = replace(value, '\"show_on_web\":true', '\"show_on_web\":false') WHERE key = 'project_json'"]]) {
  test(`the pedigree claims nothing about a parent who is ${who}`, (t) => {
    const file = makeDb(t, `${change}; UPDATE person_computed SET all_kekules_json = json_array(primary_kekule)`);
    const { pedigree, pedigreeSummary } = getPersonProfile('I1', file);
    // zork's own link is only probable, his line stops and he has a logged search: none of it may show.
    assert.deepEqual([pedigree[2].full_name, pedigree[2].years, pedigree[2].step, pedigree[2].end], [label, '', 'hidden', null]);
    assert.equal(pedigree[2].uncertain, false);
    assert.equal(pedigree[2].url || null, null);
    assert.deepEqual([pedigree[3].full_name, pedigree[3].step], ['Bea Moss', 'doc']);
    assert.deepEqual([pedigree[4].full_name, pedigree[4].step, pedigree[4].uncertain], ['Carl Quill', 'hidden', true]);
    // Bea and Carl. Carl stands behind the hidden step, the hidden parent is not counted at all.
    assert.deepEqual(pedigreeSummary, { ancestors: 2, uncertain: 1, weakest: null });
    assertNoTrace(plain({ pedigree, pedigreeSummary }), /zork|1947|I77|prob|weak"/i);
  });
}

test('the page of someone whose own line stops says why', (t) => {
  const file = makeDb(t, 'UPDATE person_computed SET all_kekules_json = json_array(primary_kekule)');
  const { pedigree } = getPersonProfile('I2', file);
  assert.deepEqual([Object.keys(pedigree), pedigree[1].end], [['1'], { missing: ['father', 'mother'], code: 'not_found', years: '1838–1846' }]);
});

test('every function that reads the database for the site is listed here', () => {
  const dir = new URL('../src/lib/', import.meta.url);
  const reading = {};
  for (const file of fs.readdirSync(dir).filter((f) => f.endsWith('.ts') && !['bookLibrary.ts', 'restricted.ts'].includes(f))) {
    const source = fs.readFileSync(new URL(file, dir), 'utf8');
    for (const m of source.matchAll(/^export (?:async )?function (\w+)(?:<[^>]*>)?\(([\s\S]*?)\)(?:: [^\n]*)? \{$/gm)) if (/dbPath|DatabaseSync/.test(m[2])) (reading[file.slice(0, -3)] ??= []).push(m[1]);
  }
  for (const [name, functions] of Object.entries(reading)) assert.deepEqual(functions.filter((f) => !(f in (CALLS[name] ?? {}))), [], name);
});

const TELLS = /zork|1947|I77/i;
for (const [name, functions] of Object.entries(CALLS)) {
  test(`${name}: no output tells anything about a marked person`, (t) => {
    const marked = makeDb(t), unmarked = makeDb(t, null);
    let told = 0;
    for (const [fn, call] of Object.entries(functions)) {
      if (!call) continue;
      const text = withoutMadeUp(plain(call(marked)));
      assert.doesNotMatch(text, TELLS, `${name}.${fn}: ${text.match(new RegExp(`.{0,120}(?:${TELLS.source}).{0,60}`, 'i'))?.[0]}`);
      if (TELLS.test(plain(call(unmarked)))) told += 1;
    }
    t.diagnostic(`${told} of ${Object.values(functions).filter(Boolean).length} functions name the person when nobody is marked`);
  });
}

test('a finished fan poster in the workspace is served only while nobody is marked, and a mark ends the kept copy', async (t) => {
  const { finishedPoster } = await import('../src/lib/fanPoster.ts');
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-poster-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.writeFileSync(path.join(root, 'plakat-vejir.png'), 'FINISHED');
  let drawn = 0;
  const poster = (file) => String(finishedPoster(root, () => Buffer.from(`DRAWN ${++drawn}`), file));
  const marked = makeDb(t), unmarked = makeDb(t, null);
  assert.equal(poster(unmarked), 'FINISHED');
  assert.equal(poster(marked), 'DRAWN 1');
  assert.equal(poster(marked), 'DRAWN 1'); // kept for a while
  fs.rmSync(path.join(root, 'plakat-vejir.png'));
  assert.equal(poster(unmarked), 'DRAWN 2'); // never the copy from before a change of marks
  assert.equal(poster(marked), 'DRAWN 3');
});

test('a restriction on someone already hidden as living ends the kept poster', async (t) => {
  const { finishedPoster } = await import('../src/lib/fanPoster.ts');
  const file = makeDb(t, LIVING_OFF);
  let drawn = 0;
  const poster = () => String(finishedPoster(path.dirname(file), () => Buffer.from(`DRAWN ${++drawn}`), file));
  const first = poster();
  assert.equal(poster(), first);
  const db = new DatabaseSync(file);
  db.exec("UPDATE persons SET privacy = 'restricted' WHERE id = 'zork'");
  db.close();
  assert.notEqual(poster(), first);
});

test('the marked person as the start person of the site gives a neutral tree, no error and no name', (t) => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='I1'");
  for (const [name, functions] of Object.entries(CALLS)) {
    for (const [fn, call] of Object.entries(functions)) if (call) assertNoTrace(plain(call(file)), /\bAnna\b|"I1"|1980/, `${name}.${fn}`);
  }
  assert.match(lib.fanChart.renderFanChartSvg('web', file).svg, /Private person/);
});

test('pages stay fast in a large tree with a marked person, and a change of the data is seen at once', (t) => {
  const file = makeDb(t);
  const db = new DatabaseSync(file);
  db.exec(`WITH RECURSIVE n(i) AS (SELECT 100 UNION ALL SELECT i + 1 FROM n WHERE i < 12000)
    INSERT INTO persons(id, slug, full_name, sex, source_file) SELECT 'P' || i, 'p-' || i, 'Person ' || i, 'F', 'x' FROM n;
    INSERT INTO person_computed(person_id, in_main_component, is_direct_ancestor, is_living) SELECT id, 1, 0, 0 FROM persons WHERE id LIKE 'P%';
    INSERT INTO relationships(id, kind, from_person_id, to_person_id, status) SELECT 'x' || id, 'parent_child', id, 'P' || (substr(id, 2) + 1), 'accepted' FROM persons WHERE id LIKE 'P%';
    INSERT INTO events(id, kind, status) SELECT 'ev' || id, 'birth', 'accepted' FROM persons WHERE id LIKE 'P%';
    INSERT INTO event_participants(event_id, person_id, role) SELECT 'ev' || id, id, 'principal' FROM persons WHERE id LIKE 'P%';`);
  getPersonProfile('p-500', file); // the first call may prepare something
  const start = performance.now();
  for (let i = 0; i < 20; i++) assert.equal(getPersonProfile(`p-${600 + i}`, file).person.id, `P${600 + i}`);
  const each = (performance.now() - start) / 20;
  assert.ok(each < 60, `${each.toFixed(0)} ms for one person`);
  // These join all people at once.
  for (const [name, whole] of Object.entries({ fan: () => lib.fanChart.renderFanChartSvg('web', file), tree: () => lib.familyTreeGraph.buildFullFamilyGraph(file) })) {
    const from = performance.now();
    whole();
    assert.ok(performance.now() - from < 1500, `${(performance.now() - from).toFixed(0)} ms for the ${name}`);
  }
  db.exec("UPDATE persons SET privacy = 'restricted' WHERE id = 'P700'");
  assert.equal(getPersonProfile('p-700', file), null, 'a new mark');
  db.exec("UPDATE persons SET privacy = 'default', full_name = 'Changed' WHERE id = 'P700'");
  assert.equal(getPersonProfile('p-700', file).person.full_name, 'Changed', 'a lifted mark');
  db.exec("UPDATE persons SET privacy = 'default'");
  assert.equal(getPersonProfile('zork-quill', file).person.full_name, 'Zork Quill', 'the last mark lifted');
  db.close();
  // The address key stays on purpose. A hidden founder of a branch needs it.
  assert.deepEqual(fs.readdirSync(path.dirname(file)).filter((f) => !/^(test\.sqlite(-wal|-shm)?|\.person-url-key)$/.test(f)), [], 'no file is left behind');
});

test('a page that is being made keeps its copy when the data changes meanwhile', (t) => {
  const file = makeDb(t);
  withDb((outer) => {
    const db = new DatabaseSync(file);
    db.exec("UPDATE persons SET full_name = 'Anna New' WHERE id = 'I1'");
    db.close();
    assert.equal(withDb((inner) => inner.prepare("SELECT full_name FROM persons WHERE id = 'I1'").get().full_name, file), 'Anna New');
    assert.equal(outer.prepare("SELECT full_name FROM persons WHERE id = 'I1'").get().full_name, 'Anna Quill');
  }, file);
});

test('a page waits for a short lock instead of failing', (t) => {
  const file = makeDb(t);
  const code = `const { DatabaseSync } = require('node:sqlite'); const db = new DatabaseSync(process.argv[1]);
    db.exec('PRAGMA locking_mode=EXCLUSIVE; BEGIN EXCLUSIVE; UPDATE persons SET sex = sex'); console.log('locked'); setTimeout(() => { db.exec('COMMIT'); db.close(); }, 400);`;
  const child = spawn(process.execPath, ['-e', code, file], { stdio: ['ignore', 'pipe', 'inherit'] });
  return new Promise((resolve, reject) => {
    child.on('error', reject);
    child.stdout.once('data', () => { try { assert.equal(withDb((db) => db.prepare('SELECT count(*) n FROM persons').get().n, file), 4); resolve(); } catch (e) { reject(e); } });
  });
});

test('nothing else on the site opens the database or reads around the filter', () => {
  const src = path.resolve(import.meta.dirname, '../src');
  const files = fs.readdirSync(src, { recursive: true }).filter((f) => /\.(ts|js|astro)$/.test(f)).map((f) => f.split(path.sep).join('/'));
  const found = (re) => files.filter((f) => re.test(fs.readFileSync(path.join(src, f), 'utf8')));
  assert.deepEqual(found(/new DatabaseSync/).sort(), ['lib/database/access.ts', 'lib/restricted.ts']);
  assert.deepEqual(found(/withUnfilteredDb/).sort(), ['lib/bookLibrary.ts', 'lib/database/access.ts']);
  assert.deepEqual(found(/\b(FROM|JOIN|INTO)\s+(main|temp)\s*\./i), ['lib/restricted.ts']);
  assert.deepEqual(found(/\bATTACH\b|loadExtension|node:child_process.*sqlite/), []);
  assert.deepEqual(found(/['"`/]data\/(persons|events|records|relationships|log)|project\.json/).sort(), ['lib/database/access.ts', 'lib/logCoverage.ts']); // the folder layout, and a file name inside a query
});

test('restricted ranges and rough years disappear from the profile and stored year text', (t) => {
  const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["birth","death"],"years_text":"1947-1951 to about 1999"}' WHERE id='zork';
    UPDATE person_computed SET birth_year_end=1951, birth_precision='range', death_year_end=2003, death_precision='approx' WHERE person_id='zork';`);
  const row = dump(file).person_computed.find((p) => p.person_id === 'zork');
  for (const kind of ['birth', 'death']) {
    for (const field of ['year', 'year_end', 'precision']) assert.equal(row[`${kind}_${field}`], null);
  }
  assertNoTrace(plain(getPersonProfile('zork', file)), /1947|1951|1999|2003/);
});

test('the end of a restricted range stays out of notes and a rough birth can still mean living', (t) => {
  const cutoff = new Date().getFullYear() - 100;
  const file = makeDb(t, `UPDATE persons SET extra_json='{"restricted_events":["death"]}', notes='Until 2003' WHERE id='zork';
    UPDATE person_computed SET birth_year=${cutoff - 3}, birth_precision='approx', death_year_end=2003, death_precision='range', is_living=0 WHERE person_id='zork';`);
  const data = dump(file);
  assert.equal(data.persons.find((p) => p.id === 'zork').notes, '');
  assert.equal(data.person_computed.find((p) => p.person_id === 'zork').is_living, 1);
});

test('a damaged schema cannot make a marked person public', (t) => {
  const file = makeDb(t, "UPDATE persons SET privacy='restricted' WHERE id='zork'; DROP INDEX idx_persons_restricted_events; ALTER TABLE persons DROP COLUMN extra_json");
  assert.throws(() => withDb((db) => db.prepare('SELECT full_name FROM persons').all(), file), /restriction/i);
});

// `living_policy.show_on_web` off: everyone living is hidden the same way, under a label of their own.
const setPolicy = (value) => `UPDATE _meta SET value = json_set(value, '$.living_policy', json('${JSON.stringify(value)}')) WHERE key = 'project_json';`;
const LIVING_OFF = `UPDATE person_computed SET is_living = 0 WHERE person_id = 'I1'; UPDATE derived_branch_members SET estimated = 1 WHERE person_id = 'zork'; ${setPolicy({ show_on_web: false })}`; // of the family only zork lives

test('a lineage drawing from before the setting counted, with real years, is not shown', (t) => {
  const file = makeDb(t, `${LIVING_OFF} UPDATE derived_branches SET year_from = 1920, year_to = 1950; UPDATE derived_branch_members SET estimated = 0;`);
  const data = dump(file);
  assert.deepEqual(data.branch_drawings, []);
  assert.deepEqual(data.derived_branches.map((b) => [b.year_from, b.year_to]), [[null, null], [null, null]]);
  assert.deepEqual(Object.fromEntries(data.derived_branch_members.map((m) => [m.person_id === 'I1', m.year])), { true: 1978, false: 0 });
  assert.equal(dump(makeDb(t, null)).branch_drawings.length, 1);
  const tree = withDb((db) => lib.branchTree.branchTree(db, 'l', { name: 'L', locale: 'en', base: '/lineage/l/', focus: '' }), makeDb(t, LIVING_OFF));
  assert.ok(tree.shown);
  assert.deepEqual(Object.values(tree.people).filter((p) => p.name === 'Living person'), [{ name: 'Living person', tip: 'Living person' }]);
});

test('with living people off no table shows a living person, and their place stays under "Living person"', (t) => {
  const file = makeDb(t, LIVING_OFF);
  const data = dump(file);
  for (const [table, rows] of Object.entries(data)) assertNoTrace(JSON.stringify(rows).replace('Zorkville and I770', ''), /zork|1947|p7|I77|1999/i, table);
  const hidden = data.persons.find((p) => p.full_name === 'Living person');
  assert.deepEqual([data.persons.length, hidden.slug, hidden.surname, hidden.sex, hidden.notes], [4, null, '', 'U', '']);
  assert.equal(data.person_computed.find((c) => c.person_id === hidden.id).primary_kekule, 2);
  assert.deepEqual(data.relationships.map((r) => [r.from_person_id, r.to_person_id]), [[hidden.id, 'I1'], ['I3', hidden.id], ['I2', 'I1']]);
  assert.deepEqual(JSON.parse(data.branch_drawings[0].data_json).wide.names.map((n) => n[5]), ['Living person', 'Carl 1920']);
  for (const name of ['zork', 'zork-quill', '@I77@', hidden.id]) assert.equal(getPersonProfile(name, file), null, name);
  assert.equal(isPrivateRecordMedia('rec_z.jpg', file), true);
  assert.equal(getPersonProfile('carl', file).person.full_name, 'Carl Quill');
});

for (const [name, functions] of Object.entries(CALLS)) {
  test(`${name}: no output tells anything about a living person while the setting is off`, (t) => {
    const file = makeDb(t, LIVING_OFF);
    for (const [fn, call] of Object.entries(functions)) if (call) assertNoTrace(plain(call(file)), TELLS, `${name}.${fn}`);
  });
}

test('only show_on_web true shows living people', (t) => {
  for (const policy of [{ show_on_web: false }, {}, { show_on_web: null }, { show_on_web: 'true' }, { presumed_dead_after_years: 100 }]) {
    assert.equal(getPersonProfile('zork-quill', makeDb(t, setPolicy(policy))), null, JSON.stringify(policy));
  }
  assert.equal(getPersonProfile('zork-quill', makeDb(t, "UPDATE _meta SET value = json_remove(value, '$.living_policy')")), null, 'no policy');
  const file = makeDb(t, null);
  assert.equal(getPersonProfile('zork-quill', file).person.full_name, 'Zork Quill');
  assert.equal(withDb((db) => db.location(), file), withUnfilteredDb((db) => db.location(), file), 'no copy');
});

test('a mode changes nothing about who is hidden', (t) => {
  const on = makeDb(t, null), off = makeDb(t, LIVING_OFF);
  const before = process.env.GENEALOGY_MODE;
  t.after(() => { if (before === undefined) delete process.env.GENEALOGY_MODE; else process.env.GENEALOGY_MODE = before; });
  process.env.GENEALOGY_MODE = 'static';
  assert.equal(getPersonProfile('zork-quill', on).person.full_name, 'Zork Quill');
  assert.equal(getPersonProfile('zork-quill', off), null);
});

test('a site without living people reads the database itself, and turning the setting on brings them back', (t) => {
  const none = makeDb(t, `UPDATE person_computed SET is_living = 0; ${setPolicy({ show_on_web: false })}`);
  assert.equal(withDb((db) => db.location(), none), withUnfilteredDb((db) => db.location(), none));
  const file = makeDb(t, LIVING_OFF);
  assert.equal(getPersonProfile('zork-quill', file), null);
  const db = new DatabaseSync(file);
  db.exec(setPolicy({ show_on_web: true }));
  db.close();
  assert.equal(getPersonProfile('zork-quill', file).person.full_name, 'Zork Quill');
});

test('someone without computed data counts as living, as in the books', (t) => {
  const file = makeDb(t, `${LIVING_OFF} DELETE FROM person_computed WHERE person_id = 'zork';`);
  assert.doesNotMatch(JSON.stringify(dump(file).persons), /zork/i);
});

test('a restricted person keeps the private label whether they live or not, in every language', (t) => {
  for (const [locale, living, hiddenLabel] of [['en', 'Living person', 'Private person'], ['cs', 'Žijící osoba', 'Soukromá osoba'], ['fr', 'Personne vivante', 'Personne privée']]) {
    const file = makeDb(t, `UPDATE persons SET privacy = 'restricted' WHERE id = 'zork'; ${setPolicy({ show_on_web: false })}
      UPDATE _meta SET value = json_set(value, '$.locale', '${locale}') WHERE key = 'project_json'`);
    const data = dump(file);
    const byPosition = Object.fromEntries(data.person_computed.map((c) => [c.primary_kekule, [data.persons.find((p) => p.id === c.person_id).full_name, c.is_living]]));
    assert.deepEqual(byPosition, { 1: [living, 1], 2: [hiddenLabel, 0], 3: ['Bea Moss', 0], 4: ['Carl Quill', 0] });
    const gedcom = lib.views.exportGedcom551(file);
    assert.match(gedcom, new RegExp(`1 NAME ${living}\\n`));
    assert.match(gedcom, new RegExp(`1 NAME ${hiddenLabel}`));
  }
});

test('an id that holds the id of a living person does not name them', (t) => {
  // zork-son died young and has no page name, so his id would be his address.
  const more = `INSERT INTO persons(id, slug, full_name, sex) VALUES ('zork_quill', 'tom', 'Tom Quill', 'M'), ('zork_quill-son', NULL, 'Ned Moss', 'M'), ('zork_quill_1850', 'old-1850', 'Old Moss', 'M');
    INSERT INTO person_computed(person_id, in_main_component, is_direct_ancestor, is_living) VALUES ('zork_quill', 1, 0, 1), ('zork_quill-son', 1, 0, 0), ('zork_quill_1850', 1, 0, 0);
    INSERT INTO relationships(id, kind, from_person_id, to_person_id, status) VALUES ('r9', 'parent_child', 'zork_quill', 'zork_quill-son', 'accepted');`;
  const file = makeDb(t, more + LIVING_OFF);
  const { persons } = dump(file);
  assert.doesNotMatch(JSON.stringify([persons, lib.views.exportGedcom551(file), lib.familyTreeGraph.buildFullFamilyGraph(file)]), /zork/i);
  const son = persons.find((p) => p.full_name === 'Ned Moss');
  assert.equal(getPersonProfile(son.id, file).person.full_name, 'Ned Moss');
  assert.equal(persons.find((p) => p.full_name === 'Old Moss').slug, 'old-1850', 'a page name stays');
});

test('a house or place known only through living people goes, one shared with others stays', (t) => {
  const more = `INSERT INTO places(id, name) VALUES ('p1', 'Moss'), ('p7', 'Zorktown'), ('p8', 'Upper Moss');
    INSERT INTO addresses(id, place_id, label) VALUES ('home', 'p7', '12'), ('mill', 'p1', '3'), ('empty', 'p8', '4');
    INSERT INTO events(id, kind, status, place_id, address_id) VALUES ('live_z', 'residence', 'accepted', 'p7', 'home'), ('mill_z', 'residence', 'accepted', 'p1', 'mill'), ('mill_c', 'residence', 'accepted', 'p1', 'mill');
    INSERT INTO event_participants(event_id, person_id, role, recorded_json) VALUES ('live_z', 'zork', 'resident', '{}'), ('mill_z', 'zork', 'resident', '{}'), ('mill_c', 'I3', 'resident', '{}');
    INSERT INTO address_events(address_id, event_id) VALUES ('home', 'live_z'), ('mill', 'mill_z'), ('mill', 'mill_c');`;
  const left = (file) => withDb((db) => ['places', 'addresses'].map((table) => db.prepare(`SELECT id FROM ${table} ORDER BY id`).all().map((r) => r.id)), file);
  assert.deepEqual(left(makeDb(t, more + LIVING_OFF)), [['p1', 'p8', 'p9'], ['empty', 'mill']]);
  assert.deepEqual(left(makeDb(t, more)), [['p1', 'p7', 'p8', 'p9'], ['empty', 'home', 'mill']]);
  assert.deepEqual(left(makeDb(t, `${more} ${LIVING_OFF} UPDATE persons SET privacy = 'restricted' WHERE id = 'zork'`)), [['p1', 'p8', 'p9'], ['empty', 'mill']], 'living and restricted');
  // A restriction alone keeps the list of places, as before.
  assert.deepEqual(left(makeDb(t, `${more} UPDATE persons SET privacy = 'restricted' WHERE id = 'zork'`)), [['p1', 'p7', 'p8', 'p9'], ['empty', 'home', 'mill']]);
});

test('a page name or old address that holds the id or dated page name of a living person goes, a namesake keeps theirs', (t) => {
  const file = makeDb(t, `INSERT INTO persons(id, slug, full_name, sex) VALUES ('eva_brook', 'eva-brook-1990', 'Eva Brook', 'F'), ('C1', 'eva_brook-son', 'Ned Moss', 'M'), ('C2', 'eva-brook-1990-son', 'Tim Moss', 'M'), ('C3', 'eva-brook', 'Eva Brook', 'F');
    INSERT INTO person_computed(person_id, in_main_component, is_direct_ancestor, is_living) VALUES ('eva_brook', 1, 0, 1), ('C1', 1, 0, 0), ('C2', 1, 0, 0), ('C3', 1, 0, 0);
    UPDATE person_computed SET profile_url = '/relative/eva_brook-son/' WHERE person_id = 'C1';
    INSERT INTO person_legacy_ids(legacy_id, person_id) VALUES ('eva_brook-child', 'C1'), ('ned', 'C1');
    INSERT INTO stories(path, title, body) VALUES ('s', 'S', '[Ned](/person/eva_brook-son/) and [Eva](/person/eva-brook/)');
    UPDATE branches SET extra_json = '{"person_map":{"eva_brook-son":"C1","eva-brook":"C3"},"member_slugs":["eva_brook-son","eva-brook"],"tree":{"id":"C1","name":"Ned Moss","href":"/person/eva_brook-son/"}}';
    ${LIVING_OFF}`);
  const data = dump(file);
  assert.doesNotMatch(JSON.stringify(data), /eva_brook|eva-brook-1990/);
  const slugs = Object.fromEntries(data.persons.map((p) => [p.id, p.slug]));
  assert.deepEqual([slugs.C1, slugs.C2, slugs.C3], [null, null, 'eva-brook']);
  assert.equal(getPersonProfile('C1', file).person.full_name, 'Ned Moss');
  assert.equal(getPersonProfile('ned', file).person.full_name, 'Ned Moss');
  assert.equal(getPersonProfile('eva_brook-son', file), null);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 's'").get().body, file), 'Ned and [Eva](/person/eva-brook/)');
  assert.deepEqual(JSON.parse(data.branches[0].extra_json).person_map, { 'eva-brook': 'C3' });
});

test('another spelling of the id or page name of a living person counts too, unless it is the own name of the other', (t) => {
  const people = [['eva_brook', 'eva-brook', 'Eva Brook', 1], ['D1', 'eva-brook-son', 'Ned Moss', 0], ['D2', 'syn-evy-Eva_Brook', 'Tim Moss', 0], ['D3', 'eva-brook-1850', 'Eva Brook', 0],
    ['D4', 'eva-brookner', 'Eva Brookner', 0], ['eva_brook_1801', 'old-eva', 'Eva Brook', 0], ['D5', 'maria-moss', 'Maria Moss', 0], ['L2', 'maria', 'Maria', 1],
    ['L3', 'eva-brook-1990', 'Eva Brook', 1], ['D6', 'eva-brook-1990-aunt', 'Eva Brook', 0]];
  const file = makeDb(t, people.map(([id, slug, name, living]) => `INSERT INTO persons(id, slug, full_name) VALUES ('${id}', '${slug}', '${name}'); INSERT INTO person_computed(person_id, in_main_component, is_living) VALUES ('${id}', 1, ${living});`).join('')
    + `INSERT INTO person_legacy_ids(legacy_id, person_id) VALUES ('eva-brook-jr', 'D1'); ${LIVING_OFF}`);
  const { persons, person_legacy_ids: old } = dump(file);
  const slugs = Object.fromEntries(persons.map((p) => [p.id, p.slug]));
  assert.deepEqual([slugs.D1, slugs.D2, slugs.D3, slugs.D4, slugs.eva_brook_1801, slugs.D5, slugs.D6], [null, null, 'eva-brook-1850', 'eva-brookner', 'old-eva', 'maria-moss', null]);
  assert.ok(!old.some((r) => r.legacy_id === 'eva-brook-jr'));
  assert.ok(!lib.db.listStaticSlugs(file).relatives.some((s) => /eva-brook-son|syn-evy/.test(s)));
});

test('an old address that only a map, tree, list or link still holds is checked too', (t) => {
  const node = (id, name, page) => `{"id":"${id}","name":"${name}","href":"/person/${page}/","slug":"${page}"}`;
  const file = makeDb(t, `INSERT INTO persons(id, slug, full_name) VALUES ('eva_brook', 'eva-brook', 'Eva Brook'), ('C1', 'ned-moss', 'Ned Moss'), ('C3', 'eva-brook-1850', 'Eva Brook');
    INSERT INTO person_computed(person_id, in_main_component, is_living, profile_url) VALUES ('eva_brook', 1, 1, NULL), ('C1', 1, 0, '/person/eva-brook-kid/'), ('C3', 1, 0, NULL);
    INSERT INTO stories(path, title, body) VALUES ('s', 'S', '[Ned](/person/eva-brook-son/), [Ned](/lineage/l/main/eva-brook-son/), [Eva](/person/eva-brook-1850/), [Hill](/place/eva-brook-hill/)');
    UPDATE branches SET extra_json = '{"person_map":{"eva-brook-son":"C1","eva-brook-old":"C3"},"member_slugs":["eva-brook-son","eva-brook-1850","ned-moss"],"tree":[${node('x1', 'Ned Moss', 'eva-brook-son')},${node('C3', 'Eva Brook', 'eva-brook-1850')}]}';
    ${LIVING_OFF}`);
  const data = dump(file);
  const extra = JSON.parse(data.branches[0].extra_json);
  assert.deepEqual(extra.member_slugs, ['eva-brook-1850', 'ned-moss']);
  assert.deepEqual(extra.tree.map((p) => [p.name, p.href, p.slug]), [['Ned Moss', null, undefined], ['Eva Brook', '/person/eva-brook-1850/', 'eva-brook-1850']]);
  assert.equal(data.person_computed.find((c) => c.person_id === 'C1').profile_url, null);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 's'").get().body, file), 'Ned, Ned, [Eva](/person/eva-brook-1850/), [Hill](/place/eva-brook-hill/)');
});

test('an address written with percent signs is read like any other', (t) => {
  const file = makeDb(t, `INSERT INTO persons(id, slug, full_name) VALUES ('I50', 'eva-brook-1990', 'Éva Brook'), ('I51', 'ned-moss', 'Ned Moss');
    INSERT INTO person_computed(person_id, in_main_component, is_living, profile_url) VALUES ('I50', 1, 1, NULL), ('I51', 1, 0, '/person/%C3%89va-brook-kid/');
    INSERT INTO stories(path, title, body) VALUES ('s', 'S', '[Ned](/person/%65va-brook-son/)');
    UPDATE branches SET extra_json = '{"person_map":{"%C3%89va-brook-son":"I51","100%-ned":"I51"},"member_slugs":["%65va-brook-son","ned-moss"],"tree":[{"id":"x1","name":"Ned Moss","href":"/person/%C3%89va-brook-son/","slug":"%65va-brook-son"},{"id":"x2","name":"Someone","href":"/person/%65va-brook-1990/"}]}';
    ${LIVING_OFF}`);
  const data = dump(file);
  const extra = JSON.parse(data.branches[0].extra_json);
  assert.deepEqual([extra.person_map, extra.member_slugs], [{ '100%-ned': 'I51' }, ['ned-moss']]);
  assert.deepEqual(extra.tree.map((p) => [p.name, p.href, p.slug]), [['Ned Moss', null, undefined], ['Living person', null, undefined]]);
  assert.equal(data.person_computed.find((c) => c.person_id === 'I51').profile_url, null);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 's'").get().body, file), 'Ned');
});

test('broken or repeated percent signs hide no name, not in an id either', (t) => {
  const odd = ['%65va-brook-son%', '%65va-brook-son%zz', '%FF%65va-brook-son', '%2565va-brook-son', 'eva%2Dbrook%2dson', '%C3-eva-brook-son'];
  const file = makeDb(t, `INSERT INTO persons(id, slug, full_name) VALUES ('I50', 'eva-brook-1990', 'Eva Brook'), ('%65va-brook-son', NULL, 'Ned Moss'), ('I52', 'tim%-moss', 'Tim Moss');
    INSERT INTO person_computed(person_id, in_main_component, is_living) VALUES ('I50', 1, 1), ('%65va-brook-son', 1, 0), ('I52', 1, 0);
    INSERT INTO stories(path, title, body) VALUES ('s', 'S', '${odd.map((page) => `[Ned](/person/${page}/)`).join('')}[Tim](/person/tim%-moss/)');
    UPDATE branches SET extra_json = '${JSON.stringify({ person_map: Object.fromEntries(odd.map((page) => [page, 'I52'])), member_slugs: [...odd, 'tim%-moss'], tree: odd.map((page) => ({ name: 'Ned Moss', href: `/person/${page}/` })) })}';
    ${LIVING_OFF}`);
  const data = dump(file);
  const extra = JSON.parse(data.branches[0].extra_json);
  assert.deepEqual([extra.person_map, extra.member_slugs, extra.tree.map((p) => p.href)], [{}, ['tim%-moss'], odd.map(() => null)]);
  assert.equal(withDb((db) => db.prepare("SELECT body FROM stories WHERE path = 's'").get().body, file), `${'Ned'.repeat(odd.length)}[Tim](/person/tim%-moss/)`);
  assert.match(data.persons.find((p) => p.full_name === 'Ned Moss').id, /^person-[0-9a-f]{24}$/);
  assert.doesNotMatch(plain([lib.familyTreeGraph.buildFullFamilyGraph(file), lib.db.listStaticSlugs(file)]), /65va|eva-brook/);
});

test('the full name of a living person in an address counts, also when id and page name are different', (t) => {
  const people = [['I50', 'eva-brook-1990', 'Eva Brook', 1], ['I51', 'eva-brook-son', 'Ned Moss', 0], ['I52', 'brook-eva-aunt', 'Tilda Moss', 0], ['I53', 'eva-brook-1850', 'Eva Brook', 0], ['I54', 'eva-moss', 'Eva Moss', 0], ['I55', 'eva-brook-1990b', 'Eva Brook', 0], ['I56', 'eva-brook-19901', 'Eva Brook', 0]];
  const file = makeDb(t, people.map(([id, slug, name, living]) => `INSERT INTO persons(id, slug, given_name, surname, full_name) VALUES ('${id}', '${slug}', '${name.split(' ')[0]}', '${name.split(' ')[1]}', '${name}'); INSERT INTO person_computed(person_id, in_main_component, is_living) VALUES ('${id}', 1, ${living});`).join('') + LIVING_OFF);
  const slugs = Object.fromEntries(dump(file).persons.map((p) => [p.id, p.slug]));
  assert.deepEqual([slugs.I51, slugs.I52, slugs.I53, slugs.I54, slugs.I55, slugs.I56], [null, null, 'eva-brook-1850', 'eva-moss', null, 'eva-brook-19901']);
});

test('places that are their own parish seat or refer to each other can go too', (t) => {
  const file = makeDb(t, `INSERT INTO places(id, name, parent_place_id) VALUES ('own', 'Own', NULL), ('above', 'Above', NULL), ('below', 'Below', 'above'), ('unused', 'Unused', NULL), ('kept', 'Kept', NULL), ('keeper', 'Keeper', 'kept');
    INSERT INTO place_jurisdictions(place_id, kind, name, seat_place_id) VALUES ('own', 'parish', 'P', 'own'), ('above', 'parish', 'P', 'below'), ('unused', 'parish', 'P', 'unused'), ('keeper', 'parish', 'P', 'keeper');
    INSERT INTO events(id, kind, status, place_id) VALUES ('b1', 'birth', 'accepted', 'own'), ('b2', 'residence', 'accepted', 'below'), ('b3', 'residence', 'accepted', 'kept'), ('b4', 'residence', 'accepted', 'keeper');
    INSERT INTO event_participants(event_id, person_id, role, recorded_json) VALUES ('b1', 'zork', 'principal', '{}'), ('b2', 'zork', 'resident', '{}'), ('b3', 'zork', 'resident', '{}'), ('b4', 'I3', 'resident', '{}'); ${LIVING_OFF}`);
  assert.deepEqual(withDb((db) => db.prepare('SELECT id FROM places ORDER BY id').all().map((r) => r.id), file), ['keeper', 'kept', 'p9', 'unused']);
});

test('the seat of a hidden organisation and a town above hidden places go too', (t) => {
  const more = `INSERT INTO places(id, name, parent_place_id) VALUES ('county', 'County', NULL), ('town', 'Town', 'county'), ('quarter', 'Quarter', 'town'), ('seat', 'Seat', NULL), ('shire', 'Shire', NULL), ('vale', 'Vale', 'shire'), ('hill', 'Hill', 'shire');
    INSERT INTO events(id, kind, status, place_id) VALUES ('b1', 'birth', 'accepted', 'town'), ('b2', 'residence', 'accepted', 'quarter'), ('b3', 'residence', 'accepted', 'vale');
    INSERT INTO event_participants(event_id, person_id, role, recorded_json) VALUES ('b1', 'zork', 'principal', '{}'), ('b2', 'zork', 'resident', '{}'), ('b3', 'zork', 'resident', '{}');
    INSERT INTO addresses(id, place_id, label) VALUES ('office', 'seat', '1'), ('club', 'seat2', '2');
    UPDATE organizations SET seat_address_id = 'office', seat_place_id = 'seat' WHERE id = 'o_zork_only'; UPDATE organizations SET seat_address_id = 'club' WHERE id = 'o_alone';`;
  const left = (file) => withDb((db) => ['places', 'addresses'].map((table) => db.prepare(`SELECT id FROM ${table} ORDER BY id`).all().map((r) => r.id)), file);
  assert.deepEqual(left(makeDb(t, more + LIVING_OFF)), [['hill', 'p9', 'shire'], ['club']]);
  assert.equal(left(makeDb(t, more))[0].length, 8);
});

test('a log entry that names a living person in any field leaves the log, one about others stays', (t) => {
  const coverage = [{ collection: 'Estate of Zork Quill', pages: '1-4' }, { repository: 'Papers of Zork Quill', pages: '1' }, { ref: 'Zork Quill 12', pages: '1' }, { collection: 'Estates', pages: '4, Zork Quill' },
    { query: 'Zork Quill 1947' }, { control: { query: 'Zork Quill', found: true } }, { gaps: 'the page of Zork Quill' }, { collection: 'Estates\nZork Quill', pages: '2' }];
  const rows = [...coverage.map((item) => ({ coverage_json: JSON.stringify([{ collection: 'First', pages: '9' }, item]) })), { text: 'About Zork Quill' }, { result: 'Found Zork Quill' }, { scans: 'Zork Quill, 3' }];
  const quote = (s) => `'${s.replaceAll("'", "''")}'`;
  const more = rows.map((row, i) => `INSERT INTO search_log(id, ${Object.keys(row).join()}) VALUES ('n${i}', ${Object.values(row).map(quote).join()});`).join('')
    + `INSERT INTO search_log(id, text, result, scans, coverage_json) VALUES ('ok', 'Read the estates', 'Nothing', '3', '[{"collection":"Estates of Zorkville","pages":"1-4","query":"Carl Quill"}]');`;
  const source = `INSERT INTO volumes(id, title) VALUES ('v1', 'Papers of Zork Quill'), ('zork-quill', 'Papers'), ('v2', 'Papers of Zorkville');
    INSERT INTO search_log(id, volume_id) VALUES ('n90', 'v1'), ('n91', 'zork-quill'), ('n92', 'letters of zork-quill'), ('ok2', 'v2'), ('zork-quill', NULL);`;
  const shown = (file) => withDb((db) => db.prepare("SELECT id FROM search_log WHERE id GLOB 'ok*' OR id GLOB 'n[0-9]*' OR id = 'zork-quill' ORDER BY id").all().map((r) => r.id), file);
  assert.deepEqual(shown(makeDb(t, more + source + LIVING_OFF)), ['ok', 'ok2']);
  assert.equal(shown(makeDb(t, more + source)).length, rows.length + 6);
});

const SPELLINGS = JSON.parse(fs.readFileSync(new URL('../../../tests/fixtures/name_spellings.json', import.meta.url), 'utf8'));
const text = (value) => (value === null ? 'NULL' : `'${String(value).replaceAll("'", "''")}'`);
const spelledPeople = SPELLINGS.people.map((p) => `INSERT INTO persons(id, slug, full_name, privacy) VALUES (${[p.id, p.slug, p.full_name].map(text).join()}, 'restricted');`).join('');

test('every spelling of a name takes a log entry, a side card and a finished map out, as in tests/test_restricted_search.py', (t) => {
  const all = ['hidden', 'shown'].flatMap((group) => SPELLINGS[group].map(([what, words], i) => ({ group, what, words, id: `${group}_${i}` })));
  const sql = all.map(({ id, words }) => `INSERT INTO search_log(id, text) VALUES ('${id}', ${text(words)}); INSERT INTO search_log(id, text, coverage_json) VALUES ('${id}_c', 'Read', ${text(JSON.stringify([{ collection: words }]))});
    INSERT INTO persons(id, full_name, extra_json) VALUES ('of_${id}', 'Someone Else', ${text(JSON.stringify({ side_notes: [{ name: 'Card', text: words }] }))});
    INSERT INTO branches(id, extra_json) VALUES ('${id}', ${text(JSON.stringify({ map: { summary: 'Map', points: [{ label: words }] } }))});`).join('');
  const seen = withDb((db) => Object.fromEntries(all.map(({ id }) => [id, {
    log: db.prepare('SELECT 1 FROM search_log WHERE id = ?').get(id) !== undefined, coverage: db.prepare('SELECT 1 FROM search_log WHERE id = ?').get(`${id}_c`) !== undefined,
    card: JSON.parse(db.prepare('SELECT extra_json FROM persons WHERE id = ?').get(`of_${id}`).extra_json).side_notes.length === 1,
    map: 'map' in JSON.parse(db.prepare('SELECT extra_json FROM branches WHERE id = ?').get(id).extra_json) }])), makeDb(t, spelledPeople + sql));
  const wrong = all.flatMap(({ id, group, what }) => Object.entries(seen[id]).filter(([, stays]) => stays === (group === 'hidden')).map(([where]) => `${group}, ${what}, in the ${where}`));
  assert.deepEqual(wrong, []);
});

test('a name at the start of a line or in quotes takes the side card and the finished map out', (t) => {
  for (const words of ['Heirs:\nZork Quill', 'Heirs:\r\n\tZork Quill', 'the "Zork Quill" mill', '\u00a0Zork Quill']) {
    const extra = { side_notes: [{ name: 'Mill', text: words }, { name: 'Song', text: 'Carl sang.' }] };
    const now = dump(makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE persons SET extra_json=${text(JSON.stringify(extra))} WHERE id='I2'; UPDATE branches SET extra_json=${text(JSON.stringify({ map: { points: [], summary: words } }))}`));
    assert.deepEqual(JSON.parse(now.persons.find((p) => p.id === 'I2').extra_json).side_notes.map((c) => c.name), ['Song'], words);
    assert.equal(JSON.parse(now.branches[0].extra_json).map, undefined, words);
  }
});

test('an old tree finds a marked person by name however it is spelled', (t) => {
  const tree = [{ name: 'ZORK\u00a0 QUILL', years: '1947', spouses: [], children: [{ name: 'Zork Quillson', years: '1980', spouses: [], children: [] }] }];
  const [node] = JSON.parse(dump(makeDb(t, `UPDATE persons SET privacy='restricted' WHERE id='zork'; UPDATE branches SET extra_json=${text(JSON.stringify({ tree }))}`)).branches[0].extra_json).tree;
  assert.deepEqual([node.name, node.years, node.children[0].name], ['Private person', '', 'Zork Quillson']);
});

test('the living start person gives a neutral tree, no page and no first name on the buttons', (t) => {
  const file = makeDb(t, setPolicy({ show_on_web: false }));
  for (const [name, functions] of Object.entries(CALLS)) {
    for (const [fn, call] of Object.entries(functions)) if (call) assertNoTrace(plain(call(file)), /\bAnna\b|"I1"|1980|zork-|Zork Quill/, `${name}.${fn}`);
  }
  assert.match(lib.fanChart.renderFanChartSvg('web', file).svg, /Living person/);
  assert.equal(getPersonProfile('anna', file), null);
});

test('pages stay fast in a large tree with many living people', (t) => {
  const file = makeDb(t, LIVING_OFF);
  const db = new DatabaseSync(file);
  db.exec(`WITH RECURSIVE n(i) AS (SELECT 100 UNION ALL SELECT i + 1 FROM n WHERE i < 12000)
    INSERT INTO persons(id, slug, full_name, sex, source_file) SELECT 'P' || i, 'p-' || i, 'Person ' || i, 'F', 'x' FROM n;
    INSERT INTO person_computed(person_id, in_main_component, is_direct_ancestor, is_living) SELECT id, 1, 0, CAST(substr(id, 2) AS INTEGER) % 8 = 0 FROM persons WHERE id LIKE 'P%';
    INSERT INTO relationships(id, kind, from_person_id, to_person_id, status) SELECT 'x' || id, 'parent_child', id, 'P' || (substr(id, 2) + 1), 'accepted' FROM persons WHERE id LIKE 'P%';
    INSERT INTO events(id, kind, status) SELECT 'ev' || id, 'birth', 'accepted' FROM persons WHERE id LIKE 'P%';
    INSERT INTO event_participants(event_id, person_id, role) SELECT 'ev' || id, id, 'principal' FROM persons WHERE id LIKE 'P%';
    INSERT INTO search_log(id, text) SELECT 'log' || id, 'Read the register of a town, page ' || id || ', and found nobody of the name' FROM persons WHERE id LIKE 'P%';`);
  db.close();
  const first = performance.now();
  getPersonProfile('p-501', file);
  const made = performance.now() - first;
  t.diagnostic(`${made.toFixed(0)} ms for the copy`);
  assert.ok(made < 15000, `${made.toFixed(0)} ms for the copy`);
  const start = performance.now();
  for (let i = 0; i < 20; i++) assert.equal(getPersonProfile(`p-${601 + i * 2}`, file).person.id, `P${601 + i * 2}`);
  const each = (performance.now() - start) / 20;
  assert.ok(each < 60, `${each.toFixed(0)} ms for one person`);
});
