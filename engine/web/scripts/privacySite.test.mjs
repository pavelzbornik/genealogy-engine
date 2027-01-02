import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { privacySite } from './privacySite.mjs';

test('the copy of the site leaves Python bytecode out, which another test can replace while it is copied', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'privacy-copy-'));
  const here = process.cwd();
  t.after(() => {
    process.chdir(here);
    fs.rmSync(temp, { recursive: true, force: true });
  });
  // A small site of its own, so that no bytecode is planted in the working tree.
  const source = path.join(temp, 'source', 'web'), site = path.join(temp, 'site');
  for (const folder of ['src', 'gate', 'node_modules', 'scripts/fixtures/__pycache__', '../ontology']) fs.mkdirSync(path.join(source, folder), { recursive: true });
  for (const file of ['astro.config.mjs', 'package.json', 'tsconfig.json', 'scripts/fixtures/family.py', 'scripts/fixtures/__pycache__/family.cpython-313.pyc']) {
    fs.writeFileSync(path.join(source, file), '');
  }
  fs.mkdirSync(site);
  process.chdir(source);
  const { web } = privacySite(t, site, site, path.join(site, 'engine.sqlite'));
  assert.deepEqual(fs.readdirSync(path.join(web, 'scripts', 'fixtures')), ['family.py']);
});

test('parallel privacy sites replace their Astro and Vite caches independently', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'privacy-sites-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 }));
  const sites = ['off', 'on'].map(name => {
    const root = path.join(temp, name);
    fs.mkdirSync(root);
    const { out } = privacySite(t, root, root, path.join(root, 'engine.sqlite'));
    return path.dirname(out);
  });

  // Check every destination before writing, even when the checkout has no caches yet.
  const modules = sites.map(web => path.join(web, 'node_modules'));
  assert.deepEqual(modules.map(dir => fs.realpathSync(dir)),
    sites.map(web => path.join(fs.realpathSync(web), 'node_modules')));
  for (const dir of modules) {
    assert.deepEqual(fs.readdirSync(dir).filter(name => name.startsWith('.')), ['.bin']);
  }

  for (const cache of ['.astro/vite-sync', '.vite']) {
    const [off, on] = modules.map(dir => path.join(dir, cache));
    for (const dir of [off, on]) {
      fs.mkdirSync(path.join(dir, 'deps'), { recursive: true });
      fs.writeFileSync(path.join(dir, 'deps', 'marker'), dir);
    }
    fs.renameSync(path.join(off, 'deps'), path.join(off, 'deps_temp_old'));
    fs.mkdirSync(path.join(off, 'deps_temp_new'));
    fs.renameSync(path.join(off, 'deps_temp_new'), path.join(off, 'deps'));
    assert.equal(fs.readFileSync(path.join(off, 'deps_temp_old', 'marker'), 'utf8'), off);
    assert.deepEqual(fs.readdirSync(path.join(off, 'deps')), []);
  }

  fs.rmSync(sites[0], { recursive: true, maxRetries: 3 });
  for (const cache of ['.astro/vite-sync', '.vite']) {
    const dir = path.join(modules[1], cache);
    assert.equal(fs.readFileSync(path.join(dir, 'deps', 'marker'), 'utf8'), dir);
  }
  const require = createRequire(path.join(sites[1], 'package.json'));
  for (const name of ['astro', '@astrojs/node', 'leaflet']) {
    assert.equal(require.resolve(name), createRequire(import.meta.url).resolve(name));
  }
  for (const name of ['astro', 'pagefind']) {
    const bin = path.join('node_modules', '.bin', process.platform === 'win32' ? name + '.cmd' : name);
    assert.equal(fs.realpathSync(path.join(sites[1], bin)), fs.realpathSync(bin));
  }
});
