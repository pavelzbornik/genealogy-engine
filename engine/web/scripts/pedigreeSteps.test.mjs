// How well each step of a pedigree is known, as the profile shows it. All people are invented.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { getDictionary } from '../src/i18n/index.ts';
import { isRestrictedId, releaseCopy, withFilteredCopy } from '../src/lib/restricted.ts';
import { hasSteps, pedigreeSteps, publicStep, weakestStep } from '../src/lib/pedigreeSteps.ts';

const make = (rows, ends = []) => {
  const db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE parent_steps(child_id, parent_id, step); CREATE TABLE line_ends(person_id, missing, code, years)');
  for (const r of rows) db.prepare('INSERT INTO parent_steps VALUES (?,?,?)').run(...r);
  for (const r of ends) db.prepare('INSERT INTO line_ends VALUES (?,?,?,?)').run(...r);
  return db;
};
// walt - josi/harr; josi's parents are probable; one of ruth's comes from another tree
const FAMILY = [['walt', 'josi', 'doc'], ['walt', 'harr', 'doc'], ['josi', 'amos', 'prob'], ['josi', 'ruth', 'prob'], ['amos', 'dani', 'doc'],
  ['ruth', 'john', 'mh'], ['dani', 'edmu', 'doc'], ['harr', 'jaco', 'doc'], ['above', 'walt', 'none']];
const role = (child, parent) => (['josi', 'amos', 'dani', 'john', 'jaco', 'edmu'].includes(parent) ? 'father' : 'mother');

test('everyone behind an uncertain step is uncertain, whoever the page starts from', () => {
  const db = make(FAMILY);
  assert.deepEqual([...pedigreeSteps(db, 'walt').uncertain].sort(), ['amos', 'dani', 'edmu', 'john', 'ruth']);
  assert.equal(pedigreeSteps(db, 'walt').ancestors.size, 8);
  assert.deepEqual([...pedigreeSteps(db, 'amos').uncertain], []);
});

test('a second certain route makes a repeated ancestor certain, and a loop ends', () => {
  const db = make([['a', 'f', 'doc'], ['a', 'm', 'known'], ['f', 'g', 'prob'], ['m', 'g', 'doc'], ['g', 'a', 'doc']]);
  const steps = pedigreeSteps(db, 'a');
  assert.deepEqual([[...steps.uncertain], steps.ancestors.size], [[], 3]);
});

test('a hidden step claims nothing, but a weak one still counts for those behind it', () => {
  const strong = pedigreeSteps(make([['a', 'private-1', 'hidden'], ['private-1', 'g', 'hidden']]), 'a');
  const weak = pedigreeSteps(make([['a', 'private-1', 'hidden-weak'], ['private-1', 'g', 'hidden']]), 'a');
  assert.deepEqual([[...strong.uncertain], [...weak.uncertain]], [[], ['private-1', 'g']]);
  assert.equal(weakestStep(weak, 'a', role), null);
});

test('the weakest step is the one with the most people behind it, both parents together', () => {
  const db = make([...FAMILY, ['harr', 'mart', 'fam']]);
  const weak = weakestStep(pedigreeSteps(db, 'walt'), 'walt', role);
  assert.deepEqual([weak.child, weak.roles, weak.step, weak.behind.size], ['josi', ['father', 'mother'], 'prob', 5]);
  assert.equal(weakestStep(pedigreeSteps(db, 'amos'), 'amos', role), null);
});

test('parents of different strength are separate steps', () => {
  const weak = weakestStep(pedigreeSteps(make([['a', 'josi', 'prob'], ['a', 'ruth', 'mh'], ['ruth', 'john', 'doc']]), 'a'), 'a', role);
  assert.deepEqual([weak.roles, weak.step, weak.behind.size], [['mother'], 'mh', 2]);
});

test('line ends keep their code and years, and an older database gives nothing', () => {
  const steps = pedigreeSteps(make(FAMILY, [['jaco', 'father,mother', 'not_found', '1838–1846']]), 'walt');
  assert.deepEqual(steps.ends.get('jaco'), { missing: ['father', 'mother'], code: 'not_found', years: '1838–1846' });
  const old = pedigreeSteps(new DatabaseSync(':memory:'), 'walt');
  assert.deepEqual([old.ancestors.size, old.ends.size], [0, 0]);
});

test('a person whose own line stops has something to show, one without ancestors or an end has not', () => {
  const end = { missing: ['father', 'mother'], code: 'no_search', years: '' };
  assert.deepEqual([hasSteps({ 1: { end } }), hasSteps({ 1: { end: null } }), hasSteps({ 1: { end: null }, 2: { end: null } }), hasSteps({}), hasSteps(undefined)],
    [true, false, true, false, false]);
});

test('the site reads the synced pedigree and can word every step and reason', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-pedigree-'));
  t.after(() => {
    releaseCopy();
    fs.rmSync(root, { recursive: true, force: true });
  });
  const codes = execFileSync('python3', ['-m', 'engine.web.scripts.fixtures.pedigree', root],
    { cwd: new URL('../../../', import.meta.url), encoding: 'utf8' });
  const expected = JSON.parse(fs.readFileSync(new URL('../../../tests/fixtures/pedigree.json', import.meta.url), 'utf8'));
  const file = path.join(root, 'engine.sqlite');
  const db = new DatabaseSync(file, { readOnly: true });
  const { up, ends } = pedigreeSteps(db, 'lea');
  db.close();
  const links = [...up].flatMap(([child, parents]) => parents.map(({ parent, step }) => [child, parent, step]));
  assert.deepEqual(links.sort(), expected.parent_steps.sort());
  assert.deepEqual(ends, new Map(expected.line_ends.map(([id, missing, code, years]) => [id, { missing: missing.split(','), code, years }])));

  const reasons = new Set([...ends.values()].map(({ code }) => code).filter(Boolean));
  assert.deepEqual(reasons, new Set(JSON.parse(codes)), 'the synced family must exercise every reason');
  const keys = new Set([...reasons, ...links.map(([, , step]) => step)]);
  for (const locale of ['en', 'cs', 'fr']) {
    const { steps } = getDictionary(locale);
    for (const key of [...keys, 'unnamedFather', 'unnamedMother', 'docShort', 'probShort', 'mhShort']) {
      assert.ok(steps[key]?.trim(), `${locale}: ${key}`);
    }
    assert.ok(steps.not_found_years?.includes('{years}'), `${locale}: not_found_years`);
  }

  withFilteredCopy(file, () => ({ private: 'Private', living: 'Living' }), (filtered) => {
    const visible = pedigreeSteps(filtered, 'lea');
    assert.deepEqual(visible.ends, ends);
    assert.ok(!visible.uncertain.has('dean')); // a second, certain route
    assert.ok(!visible.ancestors.has('iris'));
    const hidden = visible.up.get('ben').find(({ parent }) => isRestrictedId(parent));
    assert.equal(publicStep(hidden.step), 'hidden');
    assert.ok(visible.uncertain.has('jill')); // behind the hidden weak step
  });
});
