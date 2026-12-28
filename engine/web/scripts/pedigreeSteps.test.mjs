// How well each step of a pedigree is known, as the profile shows it. All people are invented.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { hasSteps, pedigreeSteps, weakestStep } from '../src/lib/pedigreeSteps.ts';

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

test('every reason the sync can give has words in every language', async () => {
  const codes = fs.readFileSync(new URL('../../core/reports.py', import.meta.url), 'utf8').match(/def line_end_reasons[\s\S]*?return out/)[0].matchAll(/code = '(\w+)'/g);
  const found = new Set([...codes].map((m) => m[1]));
  assert.ok(found.size >= 7);
  for (const locale of ['en', 'cs', 'fr']) {
    const { steps } = Object.values(await import(`../src/i18n/${locale}.ts`))[0];
    for (const code of found) assert.ok(steps[code], `${locale}: ${code}`);
    for (const step of ['doc', 'known', 'prob', 'fam', 'mh', 'none']) assert.ok(steps[step], `${locale}: ${step}`);
  }
});
