/**
 * Data-driven HTTP smoke test for the Astro SSR standalone server against engine.sqlite.
 * Spawns dist/server/entry.mjs on a free local port, dynamically discovers real entities
 * from SQLite, verifies rendered HTML across all major routes, then exits cleanly.
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import {
  getPersonProfile,
  getProjectConfig,
  listStaticSlugs,
  resolveDbPath,
  resolveMediaRoot,
} from '../src/lib/db.ts';
import { listStaticBranchPaths, listStaticFamilyIds } from '../src/lib/views.ts';

const dbPath = process.env.GENEALOGY_ENGINE_DB || resolveDbPath();
if (!fs.existsSync(dbPath)) {
  console.error(`Missing SQLite DB at ${dbPath}`);
  process.exit(1);
}

const port = Number(process.env.SMOKE_PORT || 4399);
const entry = path.resolve(process.cwd(), 'dist', 'server', 'entry.mjs');
const child = spawn(process.execPath, [entry], {
  env: {
    ...process.env,
    HOST: '127.0.0.1',
    PORT: String(port),
    GENEALOGY_ENGINE_DB: dbPath,
  },
  stdio: ['ignore', 'pipe', 'pipe'],
});

let stderr = '';
child.stderr.on('data', (d) => { stderr += d.toString(); });

async function waitForServer(url, timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const r = await fetch(url);
      if (r.status === 200) return;
    } catch {}
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`SSR server did not respond on ${url} within ${timeoutMs}ms\n${stderr}`);
}

try {
  const base = `http://127.0.0.1:${port}`;
  await waitForServer(`${base}/`);

  const cfg = getProjectConfig(dbPath);
  const slugs = listStaticSlugs(dbPath);
  const branchPaths = listStaticBranchPaths(dbPath);
  const familyIds = listStaticFamilyIds(dbPath);

  const checks = [
    ['/', cfg.name || '<html'],
    ['/mapa/', 'fmap-legend'],
    ['/vejir/', 'fan-stage'],
    ['/plakat-vejir.svg', '<svg'],
    ['/rody/', '<main'],
    ['/velka-rodina/', 'vt-stage'],
    ['/velka-rodina.json', '{'],
    ['/pribehy/', '<main'],
    ['/zajimavosti/', '<main'],
    ['/prehled/', '<main'],
    ['/predci/', '<main'],
    ['/kniha/', '<main'],
    ['/denik/', '<main'],
    ['/denik-index.json', 'entries'],
    ['/rodokmen.ged', '0 HEAD'],
    ['/novinky/', '<main'],
    ['/hledame/', '<main'],
    ['/domy/', '<main'],
    ['/obce/', '<main'],
    ['/zapisy/', '<main'],
  ];

  const ancPref = cfg.url_policy?.ancestor_prefix || '/osoba/';
  const relPref = cfg.url_policy?.relative_prefix || '/pribuzny/';
  const linePref = cfg.url_policy?.line_prefix || '/rod/';
  const recPref = cfg.url_policy?.record_prefix || '/zdroj/';
  const housePref = cfg.url_policy?.house_prefix || '/dum/';
  const placePref = cfg.url_policy?.place_prefix || '/obec/';

  if (slugs.ancestors.length > 0) {
    const aSlug = slugs.ancestors[0];
    const prof = getPersonProfile(aSlug, dbPath);
    checks.push([`${ancPref}${aSlug}/`, prof?.person.full_name || '<h1']);
    if (prof?.person.surname) {
      checks.push([`/hledat/?q=${encodeURIComponent(prof.person.surname)}`, prof.person.surname]);
    }
  }
  if (slugs.relatives.length > 0) {
    checks.push([`${relPref}${slugs.relatives[0]}/`, '<h1']);
  }
  if (familyIds.length > 0) {
    checks.push([`/rodina/${familyIds[0]}/`, '<h1']);
  }
  if (branchPaths.lineages.length > 0) {
    checks.push([`${linePref}${branchPaths.lineages[0]}/`, '<h1']);
  }
  if (branchPaths.branches.length > 0) {
    const b = branchPaths.branches[0];
    checks.push([`${linePref}${b.slug}/${b.vetev}/`, '<h1']);
  }
  if (slugs.records.length > 0) {
    checks.push([`${recPref}${slugs.records[0]}/`, '<h1']);
  }
  if (slugs.addresses.length > 0) {
    checks.push([`${housePref}${slugs.addresses[0]}/`, '<h1']);
  }
  if (slugs.places.length > 0) {
    checks.push([`${placePref}${slugs.places[0]}/`, '<h1']);
  }

  for (const [route, expected] of checks) {
    const t0 = Date.now();
    const res = await fetch(`${base}${route}`);
    const html = await res.text();
    const ms = Date.now() - t0;
    assert.equal(res.status, 200, `${route} returned ${res.status}`);
    assert.ok(html.includes(expected), `${route} missing expected text "${expected}"`);
    assert.ok(!html.includes('legacy_link:'), `${route} leaked internal legacy_link text!`);
    console.log(`OK ${route} (${res.status}, ${html.length} bytes, ${ms} ms)`);
  }

  // Dynamically test first available JPEG image in vyrezy/ if present
  const vyrezyDir = path.join(resolveMediaRoot(), 'vyrezy');
  if (fs.existsSync(vyrezyDir)) {
    const firstJpg = fs.readdirSync(vyrezyDir).find((f) => f.toLowerCase().endsWith('.jpg'));
    if (firstJpg) {
      const imgRes = await fetch(`${base}/img/${encodeURIComponent(firstJpg)}`);
      assert.equal(imgRes.status, 200, `/img/${firstJpg} returned ${imgRes.status}`);
      assert.ok((imgRes.headers.get('content-type') || '').includes('image/jpeg'));
      const imgBuf = await imgRes.arrayBuffer();
      assert.ok(imgBuf.byteLength > 1000, 'Expected real JPEG image');
      console.log(`OK /img/${firstJpg} (200, ${imgBuf.byteLength} bytes)`);
    }
  }
  console.log('ALL SSR SMOKE CHECKS PASSED');
} finally {
  child.kill();
}
