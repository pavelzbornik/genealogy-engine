import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { staticRedirects } from './redirects.mjs';
import { hiddenRecordMediaIds, isUnmigratedWorkspace } from '../src/lib/db.ts';
import { copyMediaTree } from '../src/lib/media.ts';
import { gateProblem, writeGate } from './gate.mjs';
import { indexSearch, pagefindProblem } from './pagefind.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webDir = path.resolve(__dirname, '..');
const candidateRoots = [
  process.env.GENEALOGY_MEDIA_ROOT,
  path.resolve(webDir, '..', '..', '..', '..'),
  path.resolve(webDir, '..', '..'),
].filter(Boolean);
const repoRoot = candidateRoots.find((p) => fs.existsSync(path.join(p, 'project.json'))) || path.resolve(webDir, '..', '..');
const outDir = path.resolve(webDir, process.env.GENEALOGY_STATIC_OUT || 'dist-static');

// Fail before the long Astro build when a gated site has no invite (writeGate would throw afterwards) or the search
// page has no Pagefind to index it.
const problem = gateProblem(repoRoot) || pagefindProblem({ webDir, repoRoot });
if (problem) {
  console.error(`[build-static] ${problem}`);
  process.exit(1);
}

// A build that stops halfway must not leave the last good stamp behind for `deploy netlify`.
fs.rmSync(path.join(webDir, '.static-build.json'), { force: true });

const env = {
  ...process.env,
  GENEALOGY_MODE: 'static',
  GENEALOGY_STATIC_OUT: outDir,
};

console.log(`[build-static] Building Astro static bundle -> ${outDir}`);
const astroBin = process.platform === 'win32' ? 'npx.cmd' : 'npx';
const res = spawnSync(astroBin, ['astro', 'build'], {
  cwd: webDir,
  stdio: 'inherit',
  env,
});
if (res.status !== 0) {
  process.exit(res.status ?? 1);
}

// Private family records and hidden sensitive-org records keep their scans and photos off static builds.
const hiddenIds = hiddenRecordMediaIds();
// Media folders have an English and an older Czech spelling (engine/core/layout.py). Copy both, the workspace's own
// spelling last so it wins on a clash. Full scans go to /sources/; the _redirects rule below keeps /zdroje/ links working.
const unmigrated = isUnmigratedWorkspace(repoRoot);
const sumStats = (a, b) => ({ copied: a.copied + b.copied, skipped: a.skipped + b.skipped, removed: a.removed + b.removed });
const copyKind = (names, dest) => (unmigrated ? names : names.slice().reverse())
  .map((name) => copyMediaTree(path.join(repoRoot, name), path.join(outDir, dest), hiddenIds))
  .reduce(sumStats);
const imgStats = copyKind(['crops', 'vyrezy'], 'img');
const srcStats = copyKind(['sources', 'zdroje'], 'sources');
// Earlier builds copied full scans to dist-static/zdroje/. Netlify serves an existing file before the rewrite, so a
// scan of a record made private since then would stay public there: remove the old folder.
fs.rmSync(path.join(outDir, 'zdroje'), { recursive: true, force: true });
console.log(
  `[build-static] Media synced: img (+${imgStats.copied}, ${imgStats.skipped} unchanged, ${imgStats.removed} private removed), sources (+${srcStats.copied}, ${srcStats.skipped} unchanged, ${srcStats.removed} private removed), ${hiddenIds.size} private records left out`,
);

// Pagefind search index for the static /search page (scripts/pagefind.mjs).
try {
  indexSearch({ webDir, repoRoot, outDir });
} catch (err) {
  console.error(`[build-static] ${err.message}`);
  process.exit(1);
}

const redirectLines = staticRedirects(outDir);
fs.writeFileSync(path.join(outDir, '_redirects'), redirectLines.join('\n') + '\n', 'utf-8');
console.log(`[build-static] Wrote ${redirectLines.length} Netlify rewrite rules -> ${path.join(outDir, '_redirects')}`);

// Netlify Edge invite gate, regenerated from data/invites.json on every build (scripts/gate.mjs).
const gate = writeGate({ repoRoot, webDir, outDir });
console.log(gate.gated
  ? `[build-static] Wrote Netlify invite gate (${gate.invites} invites) -> ${path.join(webDir, 'netlify', 'edge-functions', 'gate.js')}`
  : '[build-static] No invite gate (project.json site.auth_mode is not "netlify-invites")');

console.log('[build-static] Static build complete.');
