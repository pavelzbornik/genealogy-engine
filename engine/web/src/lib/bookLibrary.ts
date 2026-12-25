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

const RESTRICTED = "coalesce(nullif(p.privacy, ''), 'default') <> 'default'";
const WITHHELD = `(p.id IS NULL OR coalesce(c.is_living, 1) OR ${RESTRICTED})`;

const SENSITIVE_ORG_CATS = ['health', 'religion', 'union', 'party'] as const;

function normalizeSensitivePolicy(lp: any): Record<string, 'show' | 'hide'> {
  const raw = lp && typeof lp === 'object' && lp.sensitive_organizations && typeof lp.sensitive_organizations === 'object'
    ? lp.sensitive_organizations : {};
  const out: Record<string, 'show' | 'hide'> = {};
  for (const cat of SENSITIVE_ORG_CATS) {
    let v = raw[cat];
    if (v === undefined && cat === 'union') v = raw.trade_union;
    if (v === undefined && cat === 'party') v = raw.political_party;
    out[cat] = typeof v === 'string' && v.trim().toLowerCase() === 'show' ? 'show' : 'hide';
  }
  return out;
}

function livingPolicyAllowsGuard(current: unknown, guardPolicy: unknown): boolean {
  if (isDeepStrictEqual(current, guardPolicy)) return true;
  if (!current || typeof current !== 'object' || Array.isArray(current)) return false;
  if (!guardPolicy || typeof guardPolicy !== 'object' || Array.isArray(guardPolicy)) return false;
  const curRest = Object.fromEntries(Object.entries(current as Record<string, unknown>).filter(([k]) => k !== 'sensitive_organizations'));
  const grdRest = Object.fromEntries(Object.entries(guardPolicy as Record<string, unknown>).filter(([k]) => k !== 'sensitive_organizations'));
  if (!isDeepStrictEqual(curRest, grdRest)) return false;
  const curSens = normalizeSensitivePolicy(current);
  const grdSens = normalizeSensitivePolicy(guardPolicy);
  return SENSITIVE_ORG_CATS.every((cat) => grdSens[cat] !== 'show' || curSens[cat] === 'show');
}

/** True while the current database still allows all that the set shows. Same rules as guard_problem in
 *  core/book_library.py; a guard that is missing, damaged or from another version hides the set. */
function allowed(db: DatabaseSync, guard: unknown, root: string) {
  if (!wellFormed(guard)) return false;
  const project = JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key='project_json'").get()!.value));
  if (!livingPolicyAllowsGuard(project.living_policy ?? null, guard.living_policy)) return false;

  // SQLite looks up only the listed ids: this runs on every request.
  const any = (sql: string, ids: string[]) => db.prepare(sql + ' LIMIT 1').get(JSON.stringify(ids)) !== undefined;
  if (any(`SELECT 1 FROM json_each(?) g LEFT JOIN persons p ON p.id = g.value
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE ${WITHHELD}`, guard.people)) return false;
  for (const p of db.prepare(`SELECT p.id, p.extra_json FROM json_each(?) g JOIN persons p ON p.id = g.value
    WHERE p.extra_json LIKE '%restricted_events%'`).all(JSON.stringify(guard.people))) {
    const known = guard.restricted_events[String(p.id)] ?? [];
    if (restrictedKinds(p.extra_json).some(kind => !known.includes(kind))) return false;
  }
  // A restricted person's records and lineage are left out, a living person's are not.
  if (any(`SELECT 1 FROM json_each(?) g JOIN persons p ON p.id = g.value WHERE ${RESTRICTED}`, guard.living)) return false;
  if (any('SELECT 1 FROM json_each(?) g JOIN records r ON r.id = g.value WHERE r.private', guard.records)) return false;
  if (any(`SELECT 1 FROM json_each(?) g JOIN person_records pr ON pr.record_id = g.value
    JOIN persons p ON p.id = pr.person_id WHERE ${RESTRICTED}`, guard.records)) return false;

  const maps = new Set(db.prepare("SELECT maps_json FROM places WHERE maps_json LIKE '%img%'").all()
    .flatMap(r => JSON.parse(String(r.maps_json)) ?? []).map(item => item.img));
  const record = db.prepare('SELECT 1 FROM records WHERE id = ?');
  const withheld = db.prepare(`SELECT pr.person_id id FROM person_records pr LEFT JOIN persons p ON p.id = pr.person_id
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE pr.record_id = ? AND ${WITHHELD}`);
  return guard.images.every(image => {
    if (!statSync(join(root, image.path), { throwIfNoEntry: false })?.isFile()) return false;
    if (image.record === null) return maps.has(parse(image.path).name);
    return record.get(image.record) !== undefined
      && withheld.all(image.record).every(({ id }) => image.withheld.includes(String(id)));
  });
}

/** All queries of `allowed` see the same state of the database, even when a sync commits meanwhile. */
function allowedNow(db: DatabaseSync, guard: unknown, root: string) {
  db.exec('BEGIN');
  try {
    return allowed(db, guard, root);
  } finally {
    db.exec('ROLLBACK');
  }
}

function load(dbPath: string, root: string) {
  const path = join(dirname(dbPath), 'books', 'catalog.json');
  if (!existsSync(path)) return;
  try {
    const data = JSON.parse(readFileSync(path, 'utf8'));
    if (!/^[a-f0-9]{32}$/.test(data.id)) return;
    if (!withDb(db => allowedNow(db, data.guard, root), dbPath)) return;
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
