// Pagefind step of the static build (scripts/build-static.mjs). The static /search page loads /pagefind/pagefind-ui.js,
// so a build that has the page but no index ships a search that cannot work: fail instead of warning.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { gunzipSync } from 'node:zlib';
import path from 'node:path';
import { searchWords, spellingKey } from '../src/lib/searchLetters.js';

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
  const bundle = path.join(outDir, 'pagefind');
  fs.rmSync(bundle, { recursive: true, force: true });
  // Keep one document per fragment even on sites above Pagefind's grouping threshold.
  const res = spawn(bin, ['--site', outDir, '--max-fragments', '4294967295'], { cwd: webDir, stdio: 'inherit' });
  if (res.error) throw new Error(`Pagefind could not start: ${res.error.message}`);
  if (res.status !== 0) throw new Error(`Pagefind exited with ${res.status}`);
  addSearchSpellings(bundle);
  return { indexed: true, bin };
}

// Derive aliases only from text that Pagefind itself made searchable, never
// from scripts, ignored markup, workspace files or a previous build.
function addSearchSpellings(bundle) {
  const aliases = new Map();
  const pages = [];
  const initials = new Map();
  const fragments = path.join(bundle, 'fragment');
  for (const file of fs.readdirSync(fragments)) {
    if (!file.endsWith('.pf_fragment')) continue;
    const raw = gunzipSync(fs.readFileSync(path.join(fragments, file))).toString();
    // Pagefind 1.6 stores one signed JSON document per unbundled fragment.
    if (!raw.startsWith('pagefind_dcd{')) throw new Error('Unexpected Pagefind fragment format');
    const { content } = JSON.parse(raw.slice('pagefind_dcd'.length));
    const page = pages.length;
    pages.push(path.basename(file, '.pf_fragment'));
    for (const word of searchWords(content, true)) {
      const initial = word.codePointAt(0);
      if (!initials.has(initial)) initials.set(initial, new Map());
      const words = initials.get(initial);
      if (!words.has(word)) words.set(word, []);
      words.get(word).push(page);
    }
    for (const [word] of content.matchAll(/[\p{L}\p{M}]+/gu)) {
      if (!/[łøß]/iu.test(word)) continue;
      const key = spellingKey(word);
      if (!aliases.has(key)) aliases.set(key, new Set());
      aliases.get(key).add(word.toLowerCase());
    }
  }
  // Check prefixes without fetching every result page. Load just the initials
  // used in the query, with numeric references into Pagefind's fragment IDs.
  for (const [initial, words] of initials) {
    fs.writeFileSync(path.join(bundle, `words-${initial}.js`), `export default ${JSON.stringify([...words])};\n`);
  }
  fs.writeFileSync(path.join(bundle, 'pages.js'),
    `export const pages = ${JSON.stringify(pages)};\nexport const initials = new Set(${JSON.stringify([...initials.keys()])});\n`);
  const data = [...aliases].map(([key, words]) => [key, [...words].sort()]).sort();
  fs.writeFileSync(path.join(bundle, 'spellings.js'), `export const spellings = new Map(${JSON.stringify(data)});\n`);
  fs.copyFileSync(new URL('../src/lib/searchLetters.js', import.meta.url), path.join(bundle, 'searchLetters.js'));
  // Keep the pagefind.js prefix so the native module can discover its own base path.
  fs.renameSync(path.join(bundle, 'pagefind.js'), path.join(bundle, 'pagefind.js.native.js'));
  fs.copyFileSync(new URL('./pagefind-search.js', import.meta.url), path.join(bundle, 'pagefind.js'));
}
