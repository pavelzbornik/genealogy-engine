import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, parse } from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import { isDeepStrictEqual } from 'node:util';
import { resolveDbPath, resolveMediaRoot, withDb } from './db.ts';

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

interface Guard {
  version: number;
  living_policy: unknown;
  people: string[];
  restricted_events: Record<string, string[]>;
  records: string[];
  images: {path: string; record: string | null; withheld: string[]}[];
}

/** True while the current database still allows all that an older set shows. Same rules as guard_problem in
 *  core/book_library.py; anything unknown hides the set. */
function allowed(db: DatabaseSync, guard: Guard | undefined, root: string) {
  if (guard?.version !== 1) return false;
  const project = JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key='project_json'").get()!.value));
  if (!isDeepStrictEqual(project.living_policy ?? null, guard.living_policy)) return false;

  const people = new Map<string, {withheld: boolean; kinds: string[]}>();
  for (const p of db.prepare(`SELECT p.id, p.privacy, p.extra_json, coalesce(c.is_living, 1) living
    FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id`).all()) {
    people.set(String(p.id), {
      withheld: !!p.living || (p.privacy || 'default') !== 'default',
      kinds: JSON.parse(String(p.extra_json || '{}')).restricted_events ?? [],
    });
  }
  const aliases = new Map(db.prepare('SELECT legacy_id, person_id FROM person_legacy_ids').all()
    .map(r => [String(r.legacy_id), String(r.person_id)]));
  for (const id of guard.people) {
    const person = people.get(id) ?? people.get(aliases.get(id) ?? '');
    if (!person || person.withheld) return false;
    if (person.kinds.some(kind => !guard.restricted_events[id]?.includes(kind))) return false;
  }

  const records = new Map(db.prepare('SELECT id, private FROM records').all().map(r => [String(r.id), !!r.private]));
  if (guard.records.some(id => records.get(id))) return false;
  const maps = new Set(db.prepare('SELECT maps_json FROM places').all()
    .flatMap(r => JSON.parse(String(r.maps_json || '[]')) ?? []).map(item => parse(item.img || '').name));
  const participants = db.prepare('SELECT person_id FROM person_records WHERE record_id=?');
  return guard.images.every(image => {
    if (!existsSync(join(root, image.path))) return false;
    if (image.record === null) return maps.has(parse(image.path).name);
    return records.has(image.record) && participants.all(image.record).every(({ person_id }) =>
      people.get(String(person_id))?.withheld === false || image.withheld.includes(String(person_id)));
  });
}

function load(dbPath: string, root: string) {
  const path = join(dirname(dbPath), 'books', 'catalog.json');
  if (!existsSync(path)) return;
  const data = JSON.parse(readFileSync(path, 'utf8'));
  if (!/^[a-f0-9]{32}$/.test(data.id)) return;
  if (!withDb(db => data.revision === revision(db) || allowed(db, data.guard, root), dbPath)) return;
  return data;
}

function listed(data: any): Volume[] {
  return data.volumes.map((v: Volume) => ({
    ...v, file: data.id + '/' + v.file, images: v.images.map(image => data.id + '/' + image),
  }));
}

/** The current set. It stays listed after a sync until the next set is ready, unless its guard forbids it. */
export function catalog(dbPath = resolveDbPath(), root = resolveMediaRoot()): Volume[] {
  const data = load(dbPath, root);
  return data ? listed(data) : [];
}

export function asset(key: string, dbPath = resolveDbPath(), root = resolveMediaRoot()) {
  const missing = () => new Response('Not found', { status: 404, headers: { 'Cache-Control': 'no-store' } });
  const parts = /^([a-f0-9]{32})\/(\d+)(\.pdf|-\d+\.jpg)$/.exec(key);
  const data = parts && load(dbPath, root);
  if (!data) return missing();
  const [, generation, number, suffix] = parts;
  if (generation !== data.id) {
    // A link from an earlier set leads to the same volume of the current one.
    const [slug, edition] = data.previous?.[generation]?.[number] ?? [];
    const index = data.volumes.findIndex((v: Volume) => v.slug === slug && v.edition === edition);
    if (index < 0) return missing();
    key = `${data.id}/${index}${suffix}`;
  }
  const volume = listed(data).find(v => v.file === key || v.images.includes(key));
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
