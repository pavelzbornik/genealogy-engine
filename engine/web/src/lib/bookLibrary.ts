import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import { resolveDbPath, withDb } from './db.ts';

export function printOnly(prerendered: boolean, authMode?: string, enabled = process.env.GENEALOGY_STATIC_BOOKS) {
  return prerendered && !(authMode === 'netlify-invites' && enabled === '1');
}

interface Volume {
  slug: string | null;
  edition: 'general' | 'personal';
  file: string;
  images: string[];
  years: string;
  pages: number;
  size: number;
  direct: boolean;
}

// Same ordered projection as core/book_library.py. Sync updates the manifest in one transaction.
export function revision(db: DatabaseSync) {
  const row = db.prepare(`
    SELECT (SELECT value FROM _meta WHERE key='project_json') project,
           coalesce(group_concat(path || ':' || sha1, char(10)), '') files
    FROM (SELECT path,sha1 FROM _file_manifest ORDER BY path)
  `).get()!;
  return createHash('sha256').update(row.project + '\n' + row.files).digest('hex');
}

export function catalog(dbPath = resolveDbPath()): Volume[] {
  const path = join(dirname(dbPath), 'books', 'catalog.json');
  if (!existsSync(path)) return [];
  const data = JSON.parse(readFileSync(path, 'utf8'));
  if (!/^[a-f0-9]{32}$/.test(data.id) || data.revision !== withDb(revision, dbPath)) return [];
  return data.volumes.map((v: Volume) => ({
    ...v, file: data.id + '/' + v.file, images: v.images.map(image => data.id + '/' + image),
  }));
}

export function asset(key: string, dbPath = resolveDbPath()) {
  const missing = () => new Response('Not found', { status: 404, headers: { 'Cache-Control': 'no-store' } });
  if (!/^[a-f0-9]{32}\/\d+(?:\.pdf|-\d+\.jpg)$/.test(key)) return missing();
  const volume = catalog(dbPath).find(v => v.file === key || v.images.includes(key));
  if (!volume) return missing();
  const headers = new Headers({'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'});
  if (key === volume.file) {
    const slug = (volume.slug || 'family').replace(/[^a-z0-9_-]/gi, '_');
    headers.set('Content-Type', 'application/pdf');
    headers.set('Content-Disposition', `attachment; filename="${slug}-${volume.edition}.pdf"`);
  } else {
    headers.set('Content-Type', 'image/jpeg');
  }
  try {
    return new Response(readFileSync(join(dirname(dbPath), 'books', key)), { headers });
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return missing();
    throw error;
  }
}
