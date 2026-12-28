import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getPersonProfile } from '../src/lib/db.ts';
import { staticRedirects } from './redirects.mjs';

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'redirects-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const dbPath = join(root, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  t.after(() => db.close());
  db.exec(execFileSync('python3', ['-I', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from engine.core.db import SCHEMA_SQL; print(SCHEMA_SQL)',
    resolve(import.meta.dirname, '../../..')], { encoding: 'utf8' }));
  db.exec(`INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","root_person_id":"A","living_policy":{"show_on_web":true}}');
    INSERT INTO persons (id,slug,source_file) VALUES ('A','ada','x'),('B','bea','x');
    INSERT INTO person_computed (person_id,in_main_component,is_direct_ancestor) VALUES ('A',1,1),('B',1,0);`);
  function page(route) {
    mkdirSync(join(root, route), {recursive:true});
    writeFileSync(join(root, route, 'index.html'), 'page');
  }
  page('person/ada');
  page('relative/bea');
  return { db, dbPath, root, page };
}

test('former slugs and GEDCOM ids resolve like both SSR routes, before localized wildcards', t => {
  const { db, dbPath, root } = fixture(t);
  const old = Array.from({length:20}, (_, i) => 'former-' + i);
  for (const [i, key] of [...old, '@I7@', 'k:42'].entries()) {
    db.prepare("INSERT INTO person_legacy_ids VALUES (?,?,'x')").run(key, i % 2 ? 'A' : 'B');
  }
  const lines = staticRedirects(root, dbPath);
  for (const key of [...old, '@I7@', 'I7', 'k:42']) {
    const { id } = getPersonProfile(key, dbPath).person;
    const dest = id === 'A' ? '/person/ada/' : '/relative/bea/';
    for (const prefix of ['person','osoba','personne','relative','pribuzny','parent']) {
      const rule = `/${prefix}/${key} ${dest} 302`;
      assert.ok(lines.includes(rule), rule);
      assert.ok(lines.indexOf(rule) < lines.findIndex(line => line.includes('*') && line.startsWith('/osoba/')));
    }
  }
});

test('a hidden person still reserves their current and former addresses', t => {
  const { db, dbPath, root } = fixture(t);
  db.exec(`UPDATE persons SET privacy='restricted' WHERE id='B';
    INSERT INTO person_legacy_ids VALUES ('bea','A','x'),('old-bea','A','x'),('old-bea','B','x'),('old-ada','A','x');`);
  const rules = staticRedirects(root, dbPath).filter(line => / 30[12]$/.test(line));
  assert.ok(rules.includes('/person/old-ada /person/ada/ 302'));
  assert.deepEqual(rules.filter(line => line.includes('bea')), []);
});

test('a public relative gets no redirect from an id containing a restricted year', t => {
  const { db, dbPath, root, page } = fixture(t);
  db.exec(`INSERT INTO persons (id,slug,source_file,extra_json) VALUES
    ('I1947','father','x','{"restricted_events":["birth"]}'),('I1947-son','son','x','{}');
    INSERT INTO person_computed (person_id,in_main_component) VALUES ('I1947-son',1);
    INSERT INTO person_legacy_ids VALUES ('son-1947','I1947-son','x');`);
  page('relative/son');
  assert.deepEqual(staticRedirects(root, dbPath).filter(line => line.includes('1947')), []);
});

test('a damaged person cannot expose their JSON or block other redirects', t => {
  const { db, dbPath, root } = fixture(t);
  db.exec(`UPDATE persons SET extra_json='broken' WHERE id='B';
    INSERT INTO person_legacy_ids VALUES ('old-bea','B','x'),('old-ada','A','x');`);
  const rules = staticRedirects(root, dbPath);
  assert.ok(rules.includes('/person/old-ada /person/ada/ 302'));
  assert.ok(!rules.some(line => line.includes('old-bea')));
});

test('hidden and ambiguous addresses, missing pages, loops and rule syntax never enter the file', t => {
  const { db, dbPath, root, page } = fixture(t);
  for (const name of ['living','restricted','events','outside','absent']) {
    db.prepare("INSERT INTO persons (id,slug,source_file) VALUES (?,?,'x')").run(name, name);
    db.prepare("INSERT INTO person_computed (person_id,in_main_component) VALUES (?,1)").run(name);
    db.prepare("INSERT INTO person_legacy_ids VALUES (?,?,'x')").run('old-' + name, name);
    if (name !== 'absent') page('relative/' + name);
  }
  db.exec(`UPDATE person_computed SET is_living=1 WHERE person_id='living';
    UPDATE person_computed SET in_main_component=0 WHERE person_id='outside';
    UPDATE persons SET privacy='restricted' WHERE id='restricted';
    UPDATE persons SET extra_json='{"restricted_events":["birth"]}' WHERE id='events';
    INSERT INTO person_legacy_ids VALUES ('ada','A','x'),('bea','A','x'),('ada','B','x'),
      ('private','A','x'),('private','living','x'),('same','A','x'),('same','B','x'),
      ('loop1','loop2','x'),('loop2','loop1','x'),('old','older','x'),('older','A','x');`);
  for (const key of ['*', '../x', ':splat', 'a\n/foo /bar', '%2f', 'bad name']) {
    db.prepare("INSERT INTO person_legacy_ids VALUES (?,'A','x')").run(key);
  }
  const rules = staticRedirects(root, dbPath).filter(line => / 30[12]$/.test(line));
  assert.deepEqual(rules, []);
});

test('build logs counts without disclosing addresses', t => {
  const { db, dbPath, root } = fixture(t);
  db.exec(`INSERT INTO person_legacy_ids VALUES ('former','A','x'),('disputed','A','x'),('disputed','B','x')`);
  const messages = [];
  staticRedirects(root, dbPath, line => messages.push(line));
  assert.deepEqual(messages, ['[build-static] 6 person redirects. Skipped 1 ambiguous alias.']);
});
