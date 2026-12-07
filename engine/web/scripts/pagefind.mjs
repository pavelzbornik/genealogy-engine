// Pagefind step of the static build (scripts/build-static.mjs). The static /search page loads /pagefind/pagefind-ui.js,
// so a build that has the page but no index ships a search that cannot work: fail instead of warning.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

export const pagefindBinName = () => (process.platform === 'win32' ? 'pagefind.cmd' : 'pagefind');

// engine/web's own devDependency first, then a workspace's web/ folder (older layout). No npx: no surprise download.
export function findPagefind({ webDir, repoRoot }) {
  return [webDir, path.join(repoRoot, 'web')]
    .map((dir) => path.join(dir, 'node_modules', '.bin', pagefindBinName()))
    .find((p) => fs.existsSync(p));
}

const missing = (webDir) => `The static site has a search page but Pagefind is not installed. Run \`npm ci\` in ${webDir}.`;
// Both checks key on the source page, so a changed output format or route cannot skip the index unnoticed.
const hasSearchPage = (webDir) => fs.existsSync(path.join(webDir, 'src', 'pages', 'search.astro'));

// Checked before the long Astro build, like the invite gate: the source has a search page but no Pagefind is installed.
export function pagefindProblem({ webDir, repoRoot }) {
  if (!hasSearchPage(webDir)) return null;
  return findPagefind({ webDir, repoRoot }) ? null : missing(webDir);
}

export function indexSearch({ webDir, repoRoot, outDir, spawn = spawnSync, log = console.log }) {
  if (!hasSearchPage(webDir)) return { indexed: false };
  const bin = findPagefind({ webDir, repoRoot });
  if (!bin) {
    throw new Error(missing(webDir));
  }
  log(`[build-static] Running Pagefind index -> ${path.join(outDir, 'pagefind')}`);
  const res = spawn(bin, ['--site', outDir], { cwd: webDir, stdio: 'inherit' });
  if (res.error) throw new Error(`Pagefind could not start: ${res.error.message}`);
  if (res.status !== 0) throw new Error(`Pagefind exited with ${res.status}`);
  return { indexed: true, bin };
}
