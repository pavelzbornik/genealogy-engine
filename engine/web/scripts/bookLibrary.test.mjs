import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { catalog, asset, revision } from '../src/lib/bookLibrary.ts';

test('SSR exposes only current listed books and previews, never working files', async t => {
  const root = mkdtempSync(join(tmpdir(), 'book-test-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const path = join(root, 'test.sqlite');
  const db = new DatabaseSync(path);
  db.exec("CREATE TABLE _file_manifest(path,sha1); CREATE TABLE _meta(key,value); INSERT INTO _meta VALUES('project_json','{}')");
  const id = 'a'.repeat(32);
  const dir = join(root,'books',id);
  mkdirSync(dir,{recursive:true});
  assert.deepEqual(catalog(path), []);
  const book = {slug:null,edition:'general',file:'0.pdf',images:['0-1.jpg']};
  writeFileSync(join(dir,'0.pdf'),'PDF');
  writeFileSync(join(dir,'0-1.jpg'),'JPEG');
  writeFileSync(join(dir,'0.html'),'hidden');
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,revision:revision(db),volumes:[book]}));
  assert.equal(catalog(path).length,1);
  assert.equal(await asset(id+'/0.pdf',path).text(),'PDF');
  assert.equal(asset(id+'/0-1.jpg',path).status,200);
  assert.equal(asset(id+'/0.html',path).status,404);
  assert.equal(asset(id+'/../catalog.json',path).status,404);
  db.exec("INSERT INTO _file_manifest VALUES('records','updated')");
  assert.deepEqual(catalog(path),[]);
  assert.equal(asset(id+'/0.pdf',path).status,404);
  db.close();
});

test('an older set stays up after ordinary edits and hides when something it shows becomes private', t => {
  const root = mkdtempSync(join(tmpdir(), 'book-guard-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const id = 'b'.repeat(32), old = 'c'.repeat(32);
  mkdirSync(join(root,'books',id),{recursive:true});
  mkdirSync(join(root,'crops'));
  writeFileSync(join(root,'crops','r1.jpg'),'JPEG');
  writeFileSync(join(root,'books',id,'0.pdf'),'NEW');
  writeFileSync(join(root,'books',id,'0-1.jpg'),'JPEG');
  const guard = {version:1, living_policy:{show_on_web:true}, people:['I1','I2'], restricted_events:{}, records:['r1','r2'],
    images:[{path:'crops/r1.jpg', record:'r1', withheld:[]}]};
  const volumes = [{slug:'kovar',edition:'general',file:'0.pdf',images:['0-1.jpg']}];
  const previous = {[old]:{3:['kovar','general'],4:['kovar','personal']}};
  const cases = {
    'ordinary edit': [true, "UPDATE persons SET notes='x'"],
    'new living person': [true, "INSERT INTO persons VALUES('I9','default','{}',''); INSERT INTO person_computed VALUES('I9',1)"],
    'living': [false, "UPDATE person_computed SET is_living=1 WHERE person_id='I1'"],
    'restricted': [false, "UPDATE persons SET privacy='private' WHERE id='I1'"],
    'restricted event': [false, `UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='I1'`],
    'deleted person': [false, "DELETE FROM persons WHERE id='I2'"],
    'merged person': [false, "DELETE FROM persons WHERE id='I2'; INSERT INTO person_legacy_ids VALUES('I2','I1')"],
    'no computed facts': [false, "DELETE FROM person_computed WHERE person_id='I1'"],
    'private record': [false, "UPDATE records SET private=1 WHERE id='r2'"],
    'deleted scan record': [false, "DELETE FROM records WHERE id='r1'"],
    'living person on a printed scan': [false, "INSERT INTO persons VALUES('I9','default','{}',''); INSERT INTO person_computed VALUES('I9',1); INSERT INTO person_records VALUES('I9','r1')"],
    'personal edition switched off': [false, `UPDATE _meta SET value='{"living_policy":{"show_on_web":false}}'`],
    'living policy removed': [false, `UPDATE _meta SET value='{}'`],
  };
  for (const [name, [shown, sql]] of Object.entries(cases)) {
    const path = join(root, 'test.sqlite');
    rmSync(path, {force:true});
    const db = new DatabaseSync(path);
    db.exec(`CREATE TABLE _file_manifest(path,sha1); CREATE TABLE _meta(key,value); INSERT INTO _meta VALUES('project_json','{"living_policy":{"show_on_web":true}}');
      CREATE TABLE persons(id,privacy,extra_json,notes); CREATE TABLE person_computed(person_id,is_living);
      CREATE TABLE person_legacy_ids(legacy_id,person_id); CREATE TABLE person_records(person_id,record_id);
      CREATE TABLE records(id,private); CREATE TABLE places(id,maps_json);
      INSERT INTO persons VALUES('I1','default','{}',''),('I2','default','{}',''); INSERT INTO person_computed VALUES('I1',0),('I2',0);
      INSERT INTO records VALUES('r1',0),('r2',0); INSERT INTO _file_manifest VALUES('later','edit');`);
    writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,revision:'older',volumes,guard,previous}));
    assert.equal(catalog(path,root).length, 1, name + ' (before)');
    db.exec(sql);
    assert.equal(catalog(path,root).length, shown ? 1 : 0, name);
    for (const key of [id+'/0.pdf', id+'/0-1.jpg', old+'/3.pdf', old+'/3-1.jpg']) {
      assert.equal(asset(key,path,root).status, shown ? 200 : 404, name + ' ' + key);
    }
    db.close();
  }
  const path = join(root,'test.sqlite');
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,revision:'older',volumes,previous,guard}));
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
  const { people, ...noPeople } = guard, { images, ...noImages } = guard;
  for (const [name, bad] of Object.entries({
    missing: undefined, empty: {}, older: {...guard,version:0}, newer: {...guard,version:2}, text: 'x',
    noPeople, noImages, 'broken list': {...guard,people:7},
  })) {
    writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,revision:'older',volumes,previous,guard:bad}));
    assert.deepEqual(catalog(path,root),[], name);
    for (const key of [id+'/0.pdf', id+'/0-1.jpg', old+'/3.pdf']) assert.equal(asset(key,path,root).status,404,name);
  }
  writeFileSync(join(root,'books','catalog.json'), JSON.stringify({id,revision:'older',volumes,previous,guard}));
  assert.equal(catalog(path,root).length,1);
  writeFileSync(join(root,'books','catalog.json'), '{"id":');
  assert.deepEqual(catalog(path,root),[], 'cut-off catalog');
});

test('only an invite-only deployment can replace the static print view', async () => {
  const { printOnly } = await import('../src/lib/bookLibrary.ts');
  assert.equal(printOnly(false, undefined, undefined), false);
  assert.equal(printOnly(true, undefined, '1'), true);
  assert.equal(printOnly(true, 'netlify-invites', undefined), true);
  assert.equal(printOnly(true, 'netlify-invites', '1'), false);
});
