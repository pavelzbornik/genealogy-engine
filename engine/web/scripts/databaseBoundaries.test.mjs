import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import { registerHooks } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';

// Follow the imports Node actually resolves, including those in helpers outside database/.
const imports = new Map();
const hook = registerHooks({
  resolve(specifier, context, next) {
    const result = next(specifier, context);
    if (!imports.has(context.parentURL)) imports.set(context.parentURL, new Set());
    imports.get(context.parentURL).add(result.url);
    return result;
  },
});
const db = await import('../src/lib/db.ts').finally(() => hook.deregister());
const { copyInUse, releaseCopy } = await import('../src/lib/restricted.ts');

test('the facade delegates to independent queries and only access opens SQLite', () => {
  const facade = new URL('../src/lib/db.ts', import.meta.url).href;
  const access = new URL('./database/access.ts', facade).href;
  const queries = ['people', 'places', 'records', 'organizations', 'search', 'listings']
    .map((name) => new URL(`./database/${name}.ts`, facade).href);
  const visited = new Set();
  function visit(file, parents) {
    assert.ok(!parents.includes(file), [...parents, file].join(' -> '));
    if (visited.has(file)) return;
    visited.add(file);
    for (const dep of imports.get(file) ?? []) {
      if (dep === 'node:sqlite') assert.ok(file === access || file.endsWith('/lib/restricted.ts'), file);
      if (queries.includes(dep)) assert.equal(file, facade, dep);
      visit(dep, [...parents, file]);
    }
  }
  visit(facade, []);
  for (const query of queries) {
    assert.ok(imports.get(facade).has(query), query);
    assert.ok(imports.get(query).has(access), query);
  }
});

function workspace(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'database-boundaries-'));
  t.after(() => {
    releaseCopy();
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 3 });
  });
  return root;
}

test('a private read between visitor queries neither uses nor replaces their filtered copy', (t) => {
  const root = workspace(t);
  const file = path.join(root, 'work', 'engine.sqlite');
  execFileSync('python3', ['-B', '-m', 'engine.web.scripts.fixtures.living_family', root, 'en', 'true'], {
    cwd: path.resolve(import.meta.dirname, '../../..'), timeout: 15000,
    env: { ...process.env, GENEALOGY_ENGINE_DB: file },
  });
  const name = (con) => con.prepare("SELECT full_name FROM persons WHERE id='I11'").get()?.full_name;
  db.withDb((filtered) => {
    assert.ok(copyInUse());
    assert.equal(name(filtered), undefined);
    assert.equal(db.withUnfilteredDb(name, file), 'Cassius Vale');
    assert.equal(db.withDb((again) => again, file), filtered);
    assert.deepEqual(db.searchFts('Cassius', 'person', 10, file), []);
    assert.deepEqual(db.getPersonUrlsByIds(['I2', 'I11'], file), { I2: '/person/barnaby-vale-1959/' });
  }, file);
});

test('older databases without organizations or search still return links and project defaults', (t) => {
  const file = path.join(workspace(t), 'old.sqlite');
  const con = new DatabaseSync(file);
  try {
    con.exec(`
      CREATE TABLE _meta (key, value);
      CREATE TABLE persons (id, slug);
      INSERT INTO persons VALUES ('I1', 'ivy');
      CREATE TABLE person_computed (person_id, is_living, is_direct_ancestor);
      INSERT INTO person_computed VALUES ('I1', 0, 1);
    `);
  } finally {
    con.close();
  }
  assert.equal(db.getProjectConfig(file).locale, 'cs');
  assert.deepEqual(db.getPersonUrlsByIds(['I1'], file), { I1: '/osoba/ivy/' });
  assert.equal(db.areOrganizationsEnabled(file), false);
  assert.deepEqual(db.searchFts('ivy', 'person', 10, file), []);
});
