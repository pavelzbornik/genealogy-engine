// Tests for the Pagefind step of the static build (scripts/pagefind.mjs).
// Run: node --test scripts/pagefind.test.mjs
import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { gzipSync } from 'node:zlib';
import os from 'node:os';
import path from 'node:path';
import { indexSearch, pagefindBinName, pagefindProblem } from './pagefind.mjs';

function setup({ searchPage = true, bin = null } = {}) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pagefind-test-'));
  after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  const webDir = path.join(tmp, 'engine', 'web');
  const repoRoot = tmp;
  const outDir = path.join(webDir, 'dist-static');
  fs.mkdirSync(outDir, { recursive: true });
  if (searchPage) {
    fs.mkdirSync(path.join(webDir, 'src', 'pages'), { recursive: true });
    fs.writeFileSync(path.join(webDir, 'src', 'pages', 'search.astro'), '---\n---\n');
  }
  if (bin) {
    const binDir = path.join(bin === 'workspace' ? path.join(repoRoot, 'web') : webDir, 'node_modules', '.bin');
    fs.mkdirSync(binDir, { recursive: true });
    fs.writeFileSync(path.join(binDir, pagefindBinName()), '');
  }
  return { webDir, repoRoot, outDir };
}

const quiet = () => {};

function recorder(status) {
  const calls = [];
  const spawn = (cmd, args, opts) => {
    calls.push({ cmd, args, opts });
    if (status === 0) {
      const bundle = path.join(args[1], 'pagefind');
      fs.mkdirSync(path.join(bundle, 'fragment'), { recursive: true });
      fs.writeFileSync(path.join(bundle, 'pagefind.js'), 'export const search = () => {};');
      fs.writeFileSync(path.join(bundle, 'fragment', 'demo.pf_fragment'),
        gzipSync('pagefind_dcd' + JSON.stringify({ content: 'Łódź Großheim', meta: { title: 'Søren' } })));
    }
    return { status };
  };
  return { calls, spawn };
}

test('search page without Pagefind: the build fails', () => {
  const dirs = setup();
  const { calls, spawn } = recorder(0);
  assert.throws(() => indexSearch({ ...dirs, spawn, log: quiet }), /Pagefind.*npm ci/s);
  assert.equal(calls.length, 0);
});

test('search page with Pagefind in engine/web: indexes the output folder', () => {
  const dirs = setup({ bin: 'web' });
  const { calls, spawn } = recorder(0);
  const res = indexSearch({ ...dirs, spawn, log: quiet });
  assert.equal(res.indexed, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].cmd, path.join(dirs.webDir, 'node_modules', '.bin', pagefindBinName()));
  assert.deepEqual(calls[0].args.slice(0, 2), ['--site', dirs.outDir]);
  const aliases = fs.readFileSync(path.join(dirs.outDir, 'pagefind', 'spellings.js'), 'utf8');
  assert.match(aliases, /"lodz",\["łódź"\]/);
  assert.match(aliases, /"grossheim",\["großheim"\]/);
  assert.doesNotMatch(aliases, /søren/);
});

test('Pagefind from the workspace web/ folder is used when engine/web has none', () => {
  const dirs = setup({ bin: 'workspace' });
  const { calls, spawn } = recorder(0);
  assert.equal(indexSearch({ ...dirs, spawn, log: quiet }).indexed, true);
  assert.equal(calls[0].cmd, path.join(dirs.repoRoot, 'web', 'node_modules', '.bin', pagefindBinName()));
});

test('Pagefind exits with an error: the build fails', () => {
  const dirs = setup({ bin: 'web' });
  const { spawn } = recorder(2);
  assert.throws(() => indexSearch({ ...dirs, spawn, log: quiet }), /Pagefind exited with 2/);
});

test('Pagefind cannot start: the build fails', () => {
  const dirs = setup({ bin: 'web' });
  const spawn = () => ({ status: null, error: new Error('spawn EACCES') });
  assert.throws(() => indexSearch({ ...dirs, spawn, log: quiet }), /EACCES/);
});

test('no search page: nothing to index, no Pagefind needed', () => {
  const dirs = setup({ searchPage: false });
  const { calls, spawn } = recorder(0);
  assert.deepEqual(indexSearch({ ...dirs, spawn, log: quiet }), { indexed: false });
  assert.equal(calls.length, 0);
});

test('before the build: search page in the source and no Pagefind is a problem', () => {
  assert.match(pagefindProblem(setup()), /Pagefind is not installed.*npm ci/s);
});

test('before the build: no problem with Pagefind installed or without a search page', () => {
  assert.equal(pagefindProblem(setup({ bin: 'web' })), null);
  assert.equal(pagefindProblem(setup({ bin: 'workspace' })), null);
  assert.equal(pagefindProblem(setup({ searchPage: false })), null);
});

test('engine/web lists Pagefind as an exact-pinned devDependency', () => {
  const pkg = JSON.parse(fs.readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
  assert.match(pkg.devDependencies?.pagefind ?? '', /^\d+\.\d+\.\d+$/);
});
