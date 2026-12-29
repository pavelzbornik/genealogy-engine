import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { getPersonProfile, isPrivateRecordMedia, searchFts, withDb, withUnfilteredDb } from '../src/lib/db.ts';
import { copyInUse, releaseCopy } from '../src/lib/restricted.ts';

const setup = `
import sys
from engine.core import db
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
root = sys.argv[1]
store = CanonicalStore(root)
`;
const restrict = `
shard = store.person_shard_path('I2')
people = read_json(shard)
people['I2']['privacy'] = 'restricted'
write_json_atomic(shard, people)
`;

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rebuild-'));
  t.after(() => {
    releaseCopy();
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 3 });
  });
  const file = path.join(root, 'work', 'engine.sqlite');
  const options = { cwd: '../..', env: { ...process.env, GENEALOGY_ENGINE_DB: file } };
  const python = (code) => execFileSync('python3', ['-c', setup + code, root], { ...options, timeout: 15000 });
  python('from engine.web.scripts.fixtures.living_family import populate\npopulate(store, "en", True)\ndb.sync_db(root)');
  return { root, file, options, python };
}

const visible = (file) => getPersonProfile('I2', file)?.person.full_name;

async function duringRebuild({ root, options }, before, check, crash = false) {
  const writer = spawn('python3', ['-u', '-c', setup + before + `
original = db._recompute_derived
def pause(con, ont):
    input("loading\\n")
    if ${crash ? "True" : "False"}:
        import os
        os._exit(9)
    original(con, ont)
db._recompute_derived = pause
db.sync_db(root, force=True)
`, root], { ...options, timeout: 15000, stdio: ['pipe', 'pipe', 'inherit'] });
  const exit = once(writer, 'exit');
  try {
    const lines = createInterface({ input: writer.stdout });
    assert.equal((await lines[Symbol.asyncIterator]().next()).value, 'loading');
    check();
  } finally {
    writer.stdin.end('\n');
    assert.equal((await exit)[0], crash ? 9 : 0);
  }
}

test('a fresh website reader sees the last complete projection during a forced sync', async (t) => {
  const family = fixture(t);
  const { file } = family;
  await duringRebuild(family, '', () => {
    assert.equal(visible(file), 'Barnaby Vale');
    assert.ok(searchFts('Barnaby', 'person', 10, file).length);
  });
  assert.equal(visible(file), 'Barnaby Vale');
});

test('a stale schema and a new restriction stay closed across a writer crash', async (t) => {
  const family = fixture(t);
  const { file, python } = family;
  assert.equal(visible(file), 'Barnaby Vale');
  await duringRebuild(family, restrict + `
with db.connect_db(db.default_db_path(root)) as con:
    con.execute("UPDATE _meta SET value='old' WHERE key='schema_version'")
con.close()
`, () => {
    assert.throws(() => visible(file), /sync/i);
    assert.throws(() => searchFts('Barnaby', 'person', 10, file), /sync/i);
  }, true);
  assert.throws(() => visible(file), /sync/i);
  python('db.sync_db(root)');
  assert.equal(visible(file), undefined);
});

test('failed restriction keeps private recovery data but blocks website reads until retry', (t) => {
  const { file, python } = fixture(t);
  assert.equal(visible(file), 'Barnaby Vale');
  python(restrict + `
def fail(*args):
    raise RuntimeError("interrupted")
db._load_file_into_db = fail
try:
    db.sync_db(root, force=True)
except RuntimeError as err:
    assert str(err) == "interrupted"
else:
    raise AssertionError("sync should have failed")
with db.connect_db(db.default_db_path(root), read_only=True) as con:
    assert con.execute("SELECT full_name FROM persons WHERE id='I2'").fetchone()[0] == "Barnaby Vale"
`);
  for (const read of [withDb, withUnfilteredDb]) {
    assert.throws(() => read(() => assert.fail('visitor callback ran'), file), /sync/i);
  }
  assert.throws(() => isPrivateRecordMedia('rec_barnaby.jpg', file), /sync/i);
  python('db.sync_db(root)');
  assert.equal(visible(file), undefined);
  assert.deepEqual(searchFts('Barnaby', 'person', 10, file), []);
  assert.ok(isPrivateRecordMedia('rec_barnaby.jpg', file));
});

test('a restrictive commit invalidates a warm filtered copy even with identical file stats', (t) => {
  const { file, python } = fixture(t);
  const stat = fs.statSync;
  const frozen = new Map([file, file + '-wal'].map(f => [f, stat(f, { bigint: true, throwIfNoEntry: false })]));
  t.mock.method(fs, 'statSync', (f, options) => options?.bigint && frozen.has(f) ? frozen.get(f) : stat(f, options));
  assert.equal(visible(file), 'Barnaby Vale');
  python(restrict + 'db.sync_db(root)');
  assert.equal(visible(file), undefined);
});

test('a sync warning committed before VACUUM prevents use of the copy', (t) => {
  const { file } = fixture(t);
  const write = fs.writeFileSync;
  t.mock.method(fs, 'writeFileSync', (target, ...args) => {
    write(target, ...args);
    if (!path.basename(target).startsWith('.filtered-')) return;
    // The outer read transaction already checked the previous generation.
    const writer = new DatabaseSync(file);
    try { writer.exec('PRAGMA user_version = -1'); } finally { writer.close(); }
  });
  assert.throws(() => visible(file), /sync/i);
  assert.equal(copyInUse(), false);
  assert.deepEqual(fs.readdirSync(path.dirname(file)).filter(f => f.startsWith('.filtered-')), []);
});
