import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webDir = path.resolve(__dirname, '..');
const repoRoot = path.resolve(process.env.GENEALOGY_MEDIA_ROOT || path.resolve(webDir, '..', '..'));
const outDir = path.resolve(webDir, process.env.GENEALOGY_STATIC_OUT || 'dist-static');

function copyTreeIncremental(src, dst) {
  if (!fs.existsSync(src)) return { copied: 0, skipped: 0 };
  fs.mkdirSync(dst, { recursive: true });
  let copied = 0;
  let skipped = 0;
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const sPath = path.join(src, entry.name);
    const dPath = path.join(dst, entry.name);
    if (entry.isDirectory()) {
      const sub = copyTreeIncremental(sPath, dPath);
      copied += sub.copied;
      skipped += sub.skipped;
    } else if (entry.isFile()) {
      const sStat = fs.statSync(sPath);
      if (fs.existsSync(dPath)) {
        const dStat = fs.statSync(dPath);
        if (dStat.size === sStat.size && Math.abs(dStat.mtimeMs - sStat.mtimeMs) < 1000) {
          skipped += 1;
          continue;
        }
      }
      fs.copyFileSync(sPath, dPath);
      fs.utimesSync(dPath, sStat.atime, sStat.mtime);
      copied += 1;
    }
  }
  return { copied, skipped };
}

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

const imgStats = copyTreeIncremental(path.join(repoRoot, 'vyrezy'), path.join(outDir, 'img'));
const srcStats = copyTreeIncremental(path.join(repoRoot, 'zdroje'), path.join(outDir, 'zdroje'));
console.log(
  `[build-static] Media synced: img (+${imgStats.copied}, ${imgStats.skipped} unchanged), zdroje (+${srcStats.copied}, ${srcStats.skipped} unchanged)`,
);

// Optional Pagefind indexing (uses local binary if present, no surprise network download)
const pagefindCandidates = [
  path.join(webDir, 'node_modules', '.bin', process.platform === 'win32' ? 'pagefind.cmd' : 'pagefind'),
  path.join(repoRoot, 'web', 'node_modules', '.bin', process.platform === 'win32' ? 'pagefind.cmd' : 'pagefind'),
];
const pagefindBin = pagefindCandidates.find((p) => fs.existsSync(p));
if (pagefindBin) {
  console.log(`[build-static] Running Pagefind index -> ${path.join(outDir, 'pagefind')}`);
  const pf = spawnSync(pagefindBin, ['--site', outDir], { cwd: webDir, stdio: 'inherit' });
  if (pf.status !== 0) {
    console.warn(`[build-static] Pagefind exited with ${pf.status}`);
  }
} else {
  console.log('[build-static] Pagefind binary not found locally (skipping search index; install pagefind or build from web/node_modules).');
}

// Mirror Netlify Edge invites gate if present in workspace
const edgeSrc = path.join(repoRoot, 'web', 'netlify', 'edge-functions', 'brana.js');
if (fs.existsSync(edgeSrc)) {
  const edgeDstDir = path.join(webDir, 'netlify', 'edge-functions');
  fs.mkdirSync(edgeDstDir, { recursive: true });
  fs.copyFileSync(edgeSrc, path.join(edgeDstDir, 'brana.js'));
  console.log(`[build-static] Mirrored Netlify edge gate -> ${path.join(edgeDstDir, 'brana.js')}`);
}

console.log('[build-static] Static build complete.');
