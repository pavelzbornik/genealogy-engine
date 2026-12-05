import fs from 'node:fs';
import path from 'node:path';

/**
 * Record id a media file belongs to: `crops/<id>.jpg` and `sources/<id>.jpg` (`vyrezy/`, `zdroje/`) are named after the record.
 * The path is normalised first, and trailing dots and spaces dropped (Windows ignores them), so `<id>.jpg/.`
 * or `<id>.jpg.` give the same id as the file they open.
 */
export function mediaRecordId(relPath: string): string {
  const base = path.posix.basename(path.posix.normalize(String(relPath).replace(/\\/g, '/'))).replace(/[. ]+$/, '');
  const ext = path.posix.extname(base);
  return ext ? base.slice(0, -ext.length) : base;
}

/**
 * Copy a media folder into the static output, leaving out files of hidden records (private family records)
 * and removing any copy of them an earlier build left behind. Unchanged files are skipped.
 */
export function copyMediaTree(src: string, dst: string, hiddenIds: Set<string>) {
  // Case-insensitive, like the SSR check: a file saved as `<ID>.jpg` still belongs to the record.
  const hidden = new Set([...hiddenIds].map((id) => id.toLowerCase()));
  const isHidden = (name: string) => hidden.has(mediaRecordId(name).toLowerCase());
  const stats = { copied: 0, skipped: 0, removed: 0 };
  if (!fs.existsSync(src)) return stats;
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const sPath = path.join(src, entry.name);
    const dPath = path.join(dst, entry.name);
    if (entry.isDirectory()) {
      const sub = copyMediaTree(sPath, dPath, hiddenIds);
      stats.copied += sub.copied;
      stats.skipped += sub.skipped;
      stats.removed += sub.removed;
    } else if (entry.isFile()) {
      if (isHidden(entry.name)) continue;
      const sStat = fs.statSync(sPath);
      if (fs.existsSync(dPath)) {
        const dStat = fs.statSync(dPath);
        if (dStat.size === sStat.size && Math.abs(dStat.mtimeMs - sStat.mtimeMs) < 1000) {
          stats.skipped += 1;
          continue;
        }
      }
      fs.copyFileSync(sPath, dPath);
      fs.utimesSync(dPath, sStat.atime, sStat.mtime);
      stats.copied += 1;
    }
  }
  // A record that became private after an earlier build must not keep its old copy.
  for (const entry of fs.readdirSync(dst, { withFileTypes: true })) {
    if (entry.isFile() && isHidden(entry.name)) {
      fs.rmSync(path.join(dst, entry.name));
      stats.removed += 1;
    }
  }
  return stats;
}
