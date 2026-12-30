import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { catalog, library, asset } from '../src/lib/bookLibrary.ts';

const SCHEMA = `CREATE TABLE _meta(key,value); INSERT INTO _meta VALUES('project_json','{"living_policy":{"show_on_web":true}}');
  CREATE TABLE persons(id,privacy,extra_json,notes); CREATE TABLE person_computed(person_id,is_living);
  CREATE TABLE person_legacy_ids(legacy_id,person_id);
  CREATE TABLE research_items(id,public_flag,public_title,extra_json);
  CREATE TABLE research_item_persons(item_id,person_id);
  CREATE TABLE events(id,kind); CREATE TABLE event_participants(event_id,person_id,role);
  CREATE TABLE event_evidence(event_id,record_id); CREATE TABLE relationships(id,kind,to_person_id);
  CREATE TABLE relationship_evidence(relationship_id,record_id);
  CREATE TABLE person_records(person_id,record_id); CREATE TABLE records(id,private,kind,url); CREATE TABLE places(id,maps_json);`;

const v2 = {version:2, research:{}, facts:[], pages:[], living_events:{}, old_ids:{}, unclear_ids:[]};

test('SSR exposes only current listed books and previews, never working files', async t => {
  const root = mkdtempSync(join(tmpdir(), 'book-test-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const path = join(root, 'test.sqlite');
  const db = new DatabaseSync(path);
  db.exec(SCHEMA);
  const id = 'a'.repeat(32);
  const dir = join(root,'books',id);
  mkdirSync(dir,{recursive:true});
  assert.deepEqual(catalog(path), []);
  const book = {slug:null,edition:'general',file:'0.pdf',images:['0-1.jpg']};
  writeFileSync(join(dir,'0.pdf'),'PDF');
  writeFileSync(join(dir,'0-1.jpg'),'JPEG');
  writeFileSync(join(dir,'0.html'),'hidden');
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,volumes:[book],
    guard:{...v2,living_policy:{show_on_web:true},people:[],living:[],restricted_events:{},records:[],images:[]}}));
  assert.equal(catalog(path).length,1);
  assert.equal(await asset(id+'/0.pdf',path).text(),'PDF');
  assert.equal(asset(id+'/0-1.jpg',path).status,200);
  assert.equal(asset(id+'/0.html',path).status,404);
  assert.equal(asset(id+'/../catalog.json',path).status,404);
  db.close();
});

test('posters come with the books, under the same guard and with names of their own', async t => {
  const root = mkdtempSync(join(tmpdir(), 'book-posters-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const path = join(root, 'test.sqlite');
  const db = new DatabaseSync(path);
  t.after(() => db.close());
  db.exec(SCHEMA + `INSERT INTO persons VALUES('L1','default','{}',''); INSERT INTO person_computed VALUES('L1',1);`);
  const id = 'a'.repeat(32), old = 'b'.repeat(32), dir = join(root,'books',id);
  mkdirSync(dir,{recursive:true});
  const poster = (n, size, edition) => ({slug:'kovar', size, edition, bytes:3, file:`p${n}.pdf`, image:`p${n}.jpg`, list:`p${n}-list.pdf`});
  const posters = [poster(0,'a3','general'), poster(5,'a2','personal')];
  for (const name of ['0.pdf', ...posters.flatMap(p => [p.file, p.image, p.list]), 'p0.html', 'p9.pdf']) writeFileSync(join(dir,name), name);
  const guard = {...v2,living_policy:{show_on_web:true},people:[],living:['L1'],restricted_events:{},living_events:{},records:[],images:[]};
  const write = extra => writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,
    volumes:[{slug:'kovar',edition:'general',file:'0.pdf',images:[]}], posters, guard,
    previous:{[old]:{0:['kovar','general'],p7:['kovar','a2-personal'],p8:['kovar','a0-personal']}}, ...extra}));
  write();
  assert.deepEqual(library(path,root).posters.map(p => [p.slug,p.size,p.edition,p.file,p.image,p.list]), [
    ['kovar','a3','general',id+'/p0.pdf',id+'/p0.jpg',id+'/p0-list.pdf'],
    ['kovar','a2','personal',id+'/p5.pdf',id+'/p5.jpg',id+'/p5-list.pdf']]);
  const get = key => asset(key,path,root);
  for (const [key, type, name] of [
    ['/p0.pdf','application/pdf','kovar-poster-a3-general.pdf'], ['/p0-list.pdf','application/pdf','kovar-people-a3-general.pdf'],
    ['/p0.jpg','image/jpeg',null], ['/p5.pdf','application/pdf','kovar-poster-a2-personal.pdf']]) {
    const res = get(id+key);
    assert.equal(await res.text(), key.slice(1));
    assert.equal(res.headers.get('Content-Type'), type);
    assert.equal(res.headers.get('Content-Disposition'), name && `attachment; filename="${name}"`);
    assert.equal(res.headers.get('Cache-Control'), 'private, no-store');
  }
  for (const key of ['/p0.html','/p9.pdf','/p0-1.jpg','/p0-list.jpg','/0-list.pdf','/0.jpg','/p1.pdf']) {
    assert.equal(get(id+key).status, 404, key);
  }
  // A link from an earlier set finds the same poster, never another size or edition.
  for (const [key, name] of [['/p7.pdf','p5.pdf'],['/p7-list.pdf','p5-list.pdf'],['/p7.jpg','p5.jpg'],['/0.pdf','0.pdf']]) {
    assert.equal(await get(old+key).text(), name, key);
  }
  for (const key of ['/p8.pdf','/p0.pdf','/7.pdf']) assert.equal(get(old+key).status, 404, key);
  write({posters:undefined});
  assert.equal(library(path,root).volumes.length, 1);
  assert.deepEqual(library(path,root).posters, []);
  assert.equal(get(id+'/p0.pdf').status, 404);
  assert.equal(get(id+'/0.pdf').status, 200);
  for (const bad of [{...guard,living_events:undefined}, {...guard,version:1}]) {
    write({guard:bad});
    assert.deepEqual(library(path,root), {volumes:[],posters:[]});
    assert.equal(get(id+'/p0.pdf').status, 404);
    assert.equal(get(id+'/0.pdf').status, 404);
  }
  write();
  db.exec(`UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='L1'`);
  assert.deepEqual(library(path,root), {volumes:[],posters:[]}, 'a living person got a private event');
  assert.equal(get(id+'/p5.pdf').status, 404);
  write({guard:{...guard,living_events:{L1:['birth']}}});
  assert.equal(library(path,root).posters.length, 2);
  t.mock.method(console, 'error', () => {});
  for (const bad of [7, null, [], {L1:'birth'}]) {
    write({guard:{...guard,living_events:bad}});
    assert.deepEqual(library(path,root).volumes, []);
  }
});

test('an older set stays up after ordinary edits and hides when something it shows becomes private', t => {
  const root = mkdtempSync(join(tmpdir(), 'book-guard-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const id = 'b'.repeat(32), old = 'c'.repeat(32);
  mkdirSync(join(root,'books',id),{recursive:true});
  mkdirSync(join(root,'crops'));
  writeFileSync(join(root,'crops','r1.jpg'),'JPEG');
  writeFileSync(join(root,'crops','survey.1840.jpg'),'JPEG');
  writeFileSync(join(root,'books',id,'0.pdf'),'NEW');
  writeFileSync(join(root,'books',id,'0-1.jpg'),'JPEG');
  const guard = {...v2, living_policy:{show_on_web:true}, people:['I1','I2'], living:['L1'],
    restricted_events:{}, records:['r1','r2'], images:[{path:'crops/r1.jpg', record:'r1', withheld:['L1']},
      {path:'crops/survey.1840.jpg', record:null, withheld:[]}]};
  const volumes = [{slug:'kovar',edition:'general',file:'0.pdf',images:['0-1.jpg']}];
  const previous = {[old]:{3:['kovar','general'],4:['kovar','personal']}};
  const cases = {
    'ordinary edit': [true, "UPDATE persons SET notes='x'"],
    'new living person': [true, "INSERT INTO persons VALUES('I9','default','{}',''); INSERT INTO person_computed VALUES('I9',1)"],
    'living': [false, "UPDATE person_computed SET is_living=1 WHERE person_id='I1'"],
    'restricted': [false, "UPDATE persons SET privacy='private' WHERE id='I1'"],
    'restricted event': [false, `UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='I1'`],
    'unreadable event mark': [false, `UPDATE persons SET extra_json='{"restricted_events":broken' WHERE id='I1'`],
    'deleted person': [false, "DELETE FROM persons WHERE id='I2'"],
    'merged person': [false, "DELETE FROM persons WHERE id='I2'"],
    'living person dies': [true, "UPDATE person_computed SET is_living=0 WHERE person_id='L1'"],
    'living person on a scan becomes restricted': [false, "UPDATE persons SET privacy='private' WHERE id='L1'"],
    'living person removed from the tree': [false, "DELETE FROM persons WHERE id='L1'; DELETE FROM person_records WHERE person_id='L1'"],
    'restricted person on a cited record': [false, "INSERT INTO persons VALUES('I9','private','{}',''); INSERT INTO person_records VALUES('I9','r2')"],
    'living person on a cited record': [true, "INSERT INTO persons VALUES('I9','default','{}',''); INSERT INTO person_computed VALUES('I9',1); INSERT INTO person_records VALUES('I9','r2')"],
    'broken extra field': [true, "UPDATE persons SET extra_json='null' WHERE id='I1'"],
    'withdrawn place map': [false, "UPDATE places SET maps_json='[]'"],
    'no computed facts': [false, "DELETE FROM person_computed WHERE person_id='I1'"],
    'private record': [false, "UPDATE records SET private=1 WHERE id='r2'"],
    'deleted scan record': [false, "DELETE FROM records WHERE id='r1'"],
    'living person on a printed scan': [false, "INSERT INTO persons VALUES('I9','default','{}',''); INSERT INTO person_computed VALUES('I9',1); INSERT INTO person_records VALUES('I9','r1')"],
    'personal edition switched off': [false, `UPDATE _meta SET value='{"living_policy":{"show_on_web":false}}'`],
    'living policy removed': [false, `UPDATE _meta SET value='{}'`],
    'sensitive orgs relaxed from default hide to show': [true, `UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"hide"}}}'`],
    'sensitive orgs party relaxed from default hide to show': [true, `UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"show"}}}'`],
  };
  for (const [name, [shown, sql]] of Object.entries(cases)) {
    const path = join(root, 'test.sqlite');
    rmSync(path, {force:true});
    const db = new DatabaseSync(path);
    db.exec(SCHEMA + `INSERT INTO persons VALUES('I1','default','{}',''),('I2','default','{}',''),('L1','default','{}','');
      INSERT INTO person_computed VALUES('I1',0),('I2',0),('L1',1); INSERT INTO records(id,private) VALUES('r1',0),('r2',0);
      INSERT INTO person_records VALUES('I1','r1'),('L1','r1'); INSERT INTO places VALUES('p','[{"img":"survey.1840"}]');`);
    writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,volumes,guard,previous}));
    assert.equal(catalog(path,root).length, 1, name + ' (before)');
    db.exec(sql);
    assert.equal(catalog(path,root).length, shown ? 1 : 0, name);
    for (const key of [id+'/0.pdf', id+'/0-1.jpg', old+'/3.pdf', old+'/3-1.jpg']) {
      assert.equal(asset(key,path,root).status, shown ? 200 : 404, name + ' ' + key);
    }
    db.close();
  }
  const path = join(root,'test.sqlite');
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,volumes,previous,guard}));
  const fresh = new DatabaseSync(path);
  fresh.exec(`UPDATE _meta SET value='{"living_policy":{"show_on_web":true}}'`);
  fresh.close();
  assert.equal(asset(old+'/3-1.jpg',path,root).status,200);
  assert.equal(asset(old+'/3-2.jpg',path,root).status,404);
  assert.equal(asset(old+'/4.pdf',path,root).status,404, 'never another edition');
  assert.equal(asset('d'.repeat(32)+'/3.pdf',path,root).status,404);
  rmSync(join(root,'crops','r1.jpg'));
  assert.deepEqual(catalog(path,root),[], 'withdrawn scan');
  writeFileSync(join(root,'crops','r1.jpg'),'JPEG');
  t.mock.method(console, 'error', () => {});
  const without = key => Object.fromEntries(Object.entries(guard).filter(([k]) => k !== key));
  for (const [name, bad] of Object.entries({
    missing: undefined, empty: {}, older: {...guard,version:1}, newer: {...guard,version:3}, text: 'x',
    ...Object.fromEntries(Object.keys(guard).map(key => ['no ' + key, without(key)])),
    'broken list': {...guard,people:7}, 'text for a list': {...guard,people:''}, 'broken events': {...guard,restricted_events:7},
    'folder for a scan': {...guard,images:[{path:'crops',record:'r1',withheld:[]}]},
  })) {
    writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,volumes,previous,guard:bad}));
    assert.deepEqual(catalog(path,root),[], name);
    for (const key of [id+'/0.pdf', id+'/0-1.jpg', old+'/3.pdf']) assert.equal(asset(key,path,root).status,404,name);
  }
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,volumes,previous,guard}));
  assert.equal(catalog(path,root).length,1);
  writeFileSync(join(root,'books','catalog.json'), '{"id":');
  assert.deepEqual(catalog(path,root),[], 'cut-off catalog');
});

test('a sync that commits during the check cannot mix two states', t => {
  const root = mkdtempSync(join(tmpdir(), 'book-state-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const path = join(root,'test.sqlite');
  mkdirSync(join(root,'books'));
  const db = new DatabaseSync(path);
  db.exec('PRAGMA journal_mode=WAL;' + SCHEMA + `INSERT INTO persons VALUES('I1','default','{}','');
    INSERT INTO person_computed VALUES('I1',0); INSERT INTO records(id,private) VALUES('r1',0);`);
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id:'a'.repeat(32), volumes:[{file:'0.pdf',images:[]}],
    guard:{...v2, living_policy:{show_on_web:true}, people:['I1'], living:[], restricted_events:{}, records:['r1'], images:[]}}));
  const real = DatabaseSync.prototype.prepare;
  let seen = 0;
  const states = new Set();
  t.mock.method(DatabaseSync.prototype, 'prepare', function (sql) {
    if (this !== db) {
      states.add(real.call(this, 'SELECT count(*) n FROM persons').get().n);
      db.exec(`INSERT INTO persons VALUES('N${seen++}','default','{}','')`);
    }
    return real.call(this, sql);
  });
  assert.equal(catalog(path,root).length, 1);
  assert.ok(seen > 4);
  assert.equal(states.size, 1, 'every query saw the same state');
  t.mock.restoreAll();
  db.exec("UPDATE persons SET privacy='private' WHERE id='I1'");
  assert.equal(catalog(path,root).length, 0, 'the next request sees the change');
  db.close();
});

test('only an invite-only deployment can replace the static print view', async () => {
  const { printOnly } = await import('../src/lib/bookLibrary.ts');
  assert.equal(printOnly(false, undefined, undefined), false);
  assert.equal(printOnly(true, undefined, '1'), true);
  assert.equal(printOnly(true, 'netlify-invites', undefined), true);
  assert.equal(printOnly(true, 'netlify-invites', '1'), false);
});

test('tightening sensitive_organizations from show to hide invalidates an existing book guard', t => {
  const root = mkdtempSync(join(tmpdir(), 'book-sens-tighten-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const id = 'e'.repeat(32);
  mkdirSync(join(root, 'books', id), {recursive:true});
  writeFileSync(join(root, 'books', id, '0.pdf'), 'PDF');
  const path = join(root, 'test.sqlite');
  const db = new DatabaseSync(path);
  db.exec(SCHEMA);
  db.exec(`UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"hide"}}}'`);
  writeFileSync(join(root, 'books', 'catalog.json'), JSON.stringify({
    id,
    volumes: [{slug: null, edition: 'general', file: '0.pdf', images: []}],
    guard: {
      ...v2,
      living_policy: {show_on_web: true, sensitive_organizations: {health: 'show', religion: 'show', union: 'show', party: 'hide'}},
      people: [], living: [], restricted_events: {}, records: [], images: [],
    },
  }));
  assert.equal(catalog(path, root).length, 1);
  db.exec(`UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"hide","religion":"show","union":"show","party":"hide"}}}'`);
  assert.equal(catalog(path, root).length, 0);

  // Tightening party from show to hide also invalidates an existing book guard
  db.exec(`UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"show"}}}'`);
  writeFileSync(join(root, 'books', 'catalog.json'), JSON.stringify({
    id,
    volumes: [{slug: null, edition: 'general', file: '0.pdf', images: []}],
    guard: {
      ...v2,
      living_policy: {show_on_web: true, sensitive_organizations: {health: 'show', religion: 'show', union: 'show', party: 'show'}},
      people: [], living: [], restricted_events: {}, records: [], images: [],
    },
  }));
  assert.equal(catalog(path, root).length, 1);
  db.exec(`UPDATE _meta SET value='{"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"hide"}}}'`);
  assert.equal(catalog(path, root).length, 0);
  db.close();
});
