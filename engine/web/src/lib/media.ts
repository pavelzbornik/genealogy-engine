import fs from 'node:fs';
import path from 'node:path';

/** Record id a media file belongs to: `vyrezy/<id>.jpg` and `zdroje/<id>.jpg` are named after the record. */
export function mediaRecordId(relPath: string): string {
  const base = path.posix.basename(String(relPath).replace(/\\/g, '/'));
  const ext = path.posix.extname(base);
  return ext ? base.slice(0, -ext.length) : base;
}

/**
 * Copy a media folder into the static output, leaving out files of hidden records (private family records)
 * and removing any copy of them an earlier build left behind. Unchanged files are skipped.
 */
export function copyMediaTree(src: string, dst: string, hiddenIds: Set<string>) {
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
      if (hiddenIds.has(mediaRecordId(entry.name))) continue;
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
    if (entry.isFile() && hiddenIds.has(mediaRecordId(entry.name))) {
      fs.rmSync(path.join(dst, entry.name));
      stats.removed += 1;
    }
  }
  return stats;
}
