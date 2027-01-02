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
  privateRecordIds,
  resolveDbPath,
  resolveMediaRoot,
} from '../src/lib/db.ts';
import { mediaRecordId } from '../src/lib/media.ts';
import { listStaticBranchPaths, listStaticFamilyIds } from '../src/lib/views.ts';
import { getRoutes } from '../src/i18n/routes.ts';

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

  const r = getRoutes(cfg.locale);
  const checks = [
    ['/', cfg.name || '<html'],
    [r.map, 'fmap-legend'],
    [r.fan, 'fan-stage'],
    [r.fanPosterSvg, '<svg'],
    [r.lineages, '<main'],
    [r.familyTree, 'vt-stage'],
    [r.familyTreeJson, '{'],
    [r.stories, '<main'],
    [r.highlights, '<main'],
    [r.overview, '<main'],
    [r.ancestors, '<main'],
    [r.book, '<main'],
    [r.log, '<main'],
    [r.logIndexJson, 'entries'],
    [r.gedcom, '0 HEAD'],
    [r.news, '<main'],
    [r.research, '<main'],
    [r.houses, '<main'],
    [r.places, '<main'],
    [r.records, '<main'],
    // Also verify canonical English routes work alongside locale routes
    ['/family-tree/', 'vt-stage'],
    ['/ancestors/', '<main'],
  ];

  const ancPref = cfg.url_policy?.ancestor_prefix || '/person/';
  const relPref = cfg.url_policy?.relative_prefix || '/relative/';
  const linePref = cfg.url_policy?.line_prefix || '/lineage/';
  const recPref = cfg.url_policy?.record_prefix || '/record/';
  const housePref = cfg.url_policy?.house_prefix || '/house/';
  const placePref = cfg.url_policy?.place_prefix || '/place/';

  if (slugs.ancestors.length > 0) {
    const aSlug = slugs.ancestors[0];
    const prof = getPersonProfile(aSlug, dbPath);
    checks.push([`${ancPref}${aSlug}/`, prof?.person.full_name || '<h1']);
    if (prof?.person.surname) {
      checks.push([`${r.search}?q=${encodeURIComponent(prof.person.surname)}`, prof.person.surname]);
    }
  }
  if (slugs.relatives.length > 0) {
    checks.push([`${relPref}${slugs.relatives[0]}/`, '<h1']);
  }
  if (familyIds.length > 0) {
    checks.push([`${r.familyPrefix}${familyIds[0]}/`, '<h1']);
  }
  if (branchPaths.lineages.length > 0) {
    checks.push([`${linePref}${branchPaths.lineages[0]}/`, '<h1']);
  }
  if (branchPaths.branches.length > 0) {
    // The first branch and the last: entries come first, branches only the tree knows come last.
    for (const b of new Set([branchPaths.branches[0], branchPaths.branches.at(-1)])) {
      checks.push([`${linePref}${b.slug}/${b.branch}/`, '<h1']);
    }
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

  // The "What we're missing" box: a profile with gaps shows it with the research link, a living person never does.
  const gapPages = [];
  for (const [pref, list] of [[ancPref, slugs.ancestors], [relPref, slugs.relatives]]) {
    for (const slug of list.slice(0, 300)) {
      if (gapPages.length === 2) break;
      const prof = getPersonProfile(slug, dbPath);
      if (!gapPages.some((g) => g.kind === 'gaps') && prof?.gaps.length > 0) gapPages.push({ kind: 'gaps', route: `${pref}${slug}/` });
      if (!gapPages.some((g) => g.kind === 'living') && prof?.person.is_living) gapPages.push({ kind: 'living', route: `${pref}${slug}/` });
    }
  }
  for (const kind of ['gaps', 'living']) {
    if (!gapPages.some((g) => g.kind === kind)) console.log(`SKIP gaps box check: no ${kind === 'gaps' ? 'profile with gaps' : 'living person'} in the first 300 profiles`);
  }
  for (const { kind, route } of gapPages) {
    const html = await (await fetch(`${base}${route}`)).text();
    const box = html.match(/<section class="gaps"[\s\S]*?<\/section>/)?.[0];
    if (kind === 'gaps') {
      assert.ok(box, `${route} has gaps but no gaps box`);
      assert.ok(box.includes(`href="${r.research}"`), `${route} gaps box lacks the research link`);
    } else {
      assert.ok(!box, `${route} is a living person but shows a gaps box`);
    }
    console.log(`OK ${route} (${kind === 'gaps' ? 'gaps box' : 'living, no gaps box'})`);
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

  const bookPage = await (await fetch(`${base}${r.book}`)).text();
  for (const [file, type] of [[/[a-f0-9]{32}\/p\d+\.pdf/, 'application/pdf'], [/[a-f0-9]{32}\/p\d+-list\.pdf/, 'application/pdf'], [/[a-f0-9]{32}\/p\d+\.jpg/, 'image/jpeg']]) {
    const poster = file.exec(bookPage)?.[0];
    if (!poster) continue; // a set of books from before the posters
    const res = await fetch(`${base}/books/${poster}`);
    assert.equal(res.status, 200, `/books/${poster} returned ${res.status}`);
    assert.equal(res.headers.get('content-type'), type);
    assert.ok((await res.arrayBuffer()).byteLength > 1000, 'Expected a real poster file');
    console.log(`OK /books/${poster}`);
  }

  for (const route of ['/books/', '/books/none.pdf', '/books/none/none.pdf']) {
    const res = await fetch(`${base}${route}`);
    await res.arrayBuffer();
    assert.equal(res.status, 404, `${route} returned ${res.status}`);
  }

  // Dynamically test first available JPEG image in crops/ (vyrezy/ in an older workspace) if present
  const hidden = privateRecordIds(dbPath);
  const vyrezyDir = ['crops', 'vyrezy'].map((n) => path.join(resolveMediaRoot(), n)).find((d) => fs.existsSync(d)) || '';
  if (fs.existsSync(vyrezyDir)) {
    const firstJpg = fs.readdirSync(vyrezyDir).find((f) => f.toLowerCase().endsWith('.jpg') && !hidden.has(mediaRecordId(f)));
    if (firstJpg) {
      const imgRes = await fetch(`${base}/img/${encodeURIComponent(firstJpg)}`);
      assert.equal(imgRes.status, 200, `/img/${firstJpg} returned ${imgRes.status}`);
      assert.ok((imgRes.headers.get('content-type') || '').includes('image/jpeg'));
      // A shared cache must not keep serving an image after its family volume turns private.
      assert.ok((imgRes.headers.get('cache-control') || '').startsWith('private'), 'media must not be publicly cacheable');
      const imgBuf = await imgRes.arrayBuffer();
      assert.ok(imgBuf.byteLength > 1000, 'Expected real JPEG image');
      console.log(`OK /img/${firstJpg} (200, ${imgBuf.byteLength} bytes)`);
    }
  }

  // Private family records: the page shows the title, but no image is linked or served.
  for (const id of [...hidden].slice(0, 5)) {
    const page = await fetch(`${base}${recPref}${encodeURIComponent(id)}/`);
    const html = await page.text();
    assert.equal(page.status, 200, `${recPref}${id}/ returned ${page.status}`);
    assert.ok(!html.includes(`/img/${id}.jpg`) && !html.includes(`/zdroje/${id}.jpg`) && !html.includes(`/sources/${id}.jpg`),
      `${recPref}${id}/ links private media`);
    const routes = [`/img/${id}.jpg`, `/zdroje/${id}.jpg`, `/sources/${id}.jpg`, `/img/${id}.jpg%2F.`,
      `/zdroje/${id}.jpg%2F.`, `/sources/${id}.jpg%2F.`, `/img/${id.toUpperCase()}.jpg`];
    for (const route of routes) {
      const res = await fetch(`${base}${route}`);
      await res.arrayBuffer();
      assert.ok([400, 404].includes(res.status), `${route} returned ${res.status} for a private record`);
    }
    console.log(`OK private record ${id}: page without media, media routes 404`);
  }
  console.log('ALL SSR SMOKE CHECKS PASSED');
} finally {
  child.kill();
}
