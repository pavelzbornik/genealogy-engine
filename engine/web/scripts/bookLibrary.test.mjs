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

test('only an invite-only deployment can replace the static print view', async () => {
  const { printOnly } = await import('../src/lib/bookLibrary.ts');
  assert.equal(printOnly(false, undefined, undefined), false);
  assert.equal(printOnly(true, undefined, '1'), true);
  assert.equal(printOnly(true, 'netlify-invites', undefined), true);
  assert.equal(printOnly(true, 'netlify-invites', '1'), false);
});
