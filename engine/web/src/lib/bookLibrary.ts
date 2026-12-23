import { existsSync, readFileSync, statSync } from 'node:fs';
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

interface Guard {
  version: number;
  living_policy: unknown;
  people: string[];
  living: string[];
  restricted_events: Record<string, string[]>;
  records: string[];
  images: {path: string; record: string | null; withheld: string[]}[];
}

const strings = (value: unknown) => Array.isArray(value) && value.every(item => typeof item === 'string');

function wellFormed(guard: any): guard is Guard {
  return guard?.version === 1 && [guard.people, guard.living, guard.records].every(strings)
    && guard.restricted_events !== null && typeof guard.restricted_events === 'object'
    && !Array.isArray(guard.restricted_events) && Object.values(guard.restricted_events).every(strings)
    && Array.isArray(guard.images) && guard.images.every((image: any) => typeof image?.path === 'string'
      && strings(image.withheld) && (image.record === null || typeof image.record === 'string'));
}

function restrictedKinds(extra: unknown): string[] {
  try {
    return JSON.parse(String(extra || '{}')).restricted_events ?? [];
  } catch {
    return [];
  }
}

/** True while the current database still allows all that the set shows. Together with `present` these are the rules
 *  of guard_problem in core/book_library.py; a guard that is missing, damaged or from another version hides the set. */
function allowed(db: DatabaseSync, guard: unknown) {
  if (!wellFormed(guard)) return false;
  const project = JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key='project_json'").get()!.value));
  if (!isDeepStrictEqual(project.living_policy ?? null, guard.living_policy)) return false;

  const people = new Map<string, {withheld: boolean; restricted: boolean; kinds: string[]}>();
  for (const p of db.prepare(`SELECT p.id, p.privacy, p.extra_json, coalesce(c.is_living, 1) living
    FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id`).all()) {
    const restricted = (p.privacy || 'default') !== 'default';
    people.set(String(p.id), { restricted, withheld: !!p.living || restricted, kinds: restrictedKinds(p.extra_json) });
  }
  for (const id of guard.people) {
    const person = people.get(id);
    if (!person || person.withheld) return false;
    if (person.kinds.some(kind => !guard.restricted_events[id]?.includes(kind))) return false;
  }
  // A restricted person's records and lineage are left out, a living person's are not.
  if (guard.living.some(id => people.get(id)?.restricted)) return false;

  const records = new Map(db.prepare('SELECT id, private FROM records').all().map(r => [String(r.id), !!r.private]));
  const participants = new Map<string, string[]>();
  for (const { record_id, person_id } of db.prepare('SELECT record_id, person_id FROM person_records').all()) {
    const list = participants.get(String(record_id));
    if (list) list.push(String(person_id));
    else participants.set(String(record_id), [String(person_id)]);
  }
  if (guard.records.some(id => records.get(id) || participants.get(id)?.some(p => people.get(p)?.restricted))) return false;
  const maps = new Set(db.prepare('SELECT maps_json FROM places').all()
    .flatMap(r => JSON.parse(String(r.maps_json || '[]')) ?? []).map(item => item.img));
  return guard.images.every(image => {
    if (image.record === null) return maps.has(parse(image.path).name);
    return records.has(image.record) && (participants.get(image.record) ?? []).every(id =>
      people.get(id)?.withheld === false || image.withheld.includes(id));
  });
}

const present = (guard: Guard, root: string) =>
  guard.images.every(image => statSync(join(root, image.path), { throwIfNoEntry: false })?.isFile());

// One page asks for several files, so the answer of `allowed` is kept while the database and the catalog do not change.
const kept = new Map<string, {state: string; ok: boolean}>();
const SETTLED = 2000;

function allowedNow(dbPath: string, catalogPath: string, guard: unknown) {
  const files = [dbPath, dbPath + '-wal', catalogPath].map(f => statSync(f, { bigint: true, throwIfNoEntry: false }));
  const state = files.map(f => f ? `${f.ino}:${f.size}:${f.mtimeNs}` : '-').join();
  const last = kept.get(dbPath);
  if (last?.state === state) return last.ok;
  const ok = withDb(db => allowed(db, guard), dbPath);
  // A file written just now could change again without a new time stamp, so its answer is not kept.
  const newest = Math.max(...files.map(f => f ? Number(f.mtimeNs / 1000000n) : 0));
  if (Date.now() - newest > SETTLED) kept.set(dbPath, { state, ok });
  return ok;
}

function load(dbPath: string, root: string) {
  const path = join(dirname(dbPath), 'books', 'catalog.json');
  if (!existsSync(path)) return;
  try {
    const data = JSON.parse(readFileSync(path, 'utf8'));
    if (!/^[a-f0-9]{32}$/.test(data.id)) return;
    if (!allowedNow(dbPath, path, data.guard) || !present(data.guard, root)) return;
    return data;
  } catch (error) {
    // A damaged catalog or guard hides the books and leaves the rest of the site alone.
    console.error('Book library hidden:', error);
  }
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
