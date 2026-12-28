import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, parse } from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import { isDeepStrictEqual } from 'node:util';
import { resolveDbPath, resolveMediaRoot, withUnfilteredDb } from './db.ts';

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

interface Poster {
  slug: string;
  edition: 'general' | 'personal';
  size: 'a3' | 'a2' | 'a1' | 'a0';
  file: string;
  image: string;
  list: string;
  bytes: number;
}

interface Guard {
  version: number;
  living_policy: unknown;
  people: string[];
  living: string[];
  restricted_events: Record<string, string[]>;
  records: string[];
  images: {path: string; record: string | null; withheld: string[]}[];
  living_events?: Record<string, string[]>;
  old_ids?: Record<string, string[]>;
  unclear_ids?: string[];
}

const strings = (value: unknown) => Array.isArray(value) && value.every(item => typeof item === 'string');
const lists = (value: unknown) => value !== null && typeof value === 'object' && !Array.isArray(value)
  && Object.values(value).every(strings);

function wellFormed(guard: any): guard is Guard {
  return guard?.version === 1 && [guard.people, guard.living, guard.records].every(strings)
    && lists(guard.restricted_events) && (!('living_events' in guard) || lists(guard.living_events))
    && ((!('old_ids' in guard) && !('unclear_ids' in guard)) || (lists(guard.old_ids) && strings(guard.unclear_ids)))
    && Array.isArray(guard.images) && guard.images.every((image: any) => typeof image?.path === 'string'
      && strings(image.withheld) && (image.record === null || typeof image.record === 'string'));
}

function restrictedKinds(extra: unknown): string[] {
  if (!String(extra).includes('restricted_events')) return [];
  const kinds = JSON.parse(String(extra)).restricted_events ?? [];
  if (!strings(kinds) || kinds.some((kind: string) => !kind.trim())) throw new Error('Unreadable event restriction');
  return kinds;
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

/** The id that a person of the set has today, or null when that is not certain. Same as _current_id in
 *  core/book_library.py. */
function currentId(db: DatabaseSync, id: string, unclear: Set<string> = new Set()): string | null {
  const live = db.prepare('SELECT 1 FROM persons WHERE id = ?');
  if (unclear.has(id)) return live.get(id) !== undefined ? id : null;
  const seen = new Set<string>();
  while (!seen.has(id)) {
    seen.add(id);
    const alive = live.get(id) !== undefined;
    const targets = new Set(targetsOf(db, id));
    if (alive) targets.add(id);
    if (targets.size !== 1) return null;
    if (alive) return id;
    [id] = targets;
  }
  return null;
}

function targetsOf(db: DatabaseSync, old: string): string[] {
  return db.prepare('SELECT person_id id FROM person_legacy_ids WHERE legacy_id = ?').all(old).map(row => String(row.id));
}

/** Whom to judge besides the people of the set: {owner, id}, where the set shows `id` only as `owner`, because an old
 *  id of the owner went to someone else, for example when a merge was undone. Same as _restored in
 *  core/book_library.py; an id of null is unclear. */
function restoredPeople(db: DatabaseSync, oldIds: Record<string, string[]>): {owner: string; id: string | null}[] {
  const pairs = Object.entries(oldIds).flatMap(([owner, names]) => names.map(old => [old, owner]));
  // SQL picks the few old ids that may have changed.
  const changed = db.prepare(`SELECT g.value ->> 0 old, g.value ->> 1 owner FROM json_each(?) g
    WHERE EXISTS (SELECT 1 FROM persons p WHERE p.id = g.value ->> 0)
      OR NOT EXISTS (SELECT 1 FROM person_legacy_ids l WHERE l.legacy_id = g.value ->> 0)
      OR EXISTS (SELECT 1 FROM person_legacy_ids l WHERE l.legacy_id = g.value ->> 0 AND l.person_id <> g.value ->> 1)`)
    .all(JSON.stringify(pairs)).map(row => ({ old: String(row.old), owner: String(row.owner) }));
  if (!changed.length) return [];
  const owners = new Map<string, Set<string>>();
  for (const [old, owner] of pairs) owners.set(old, (owners.get(old) ?? new Set()).add(owner));
  const live = db.prepare('SELECT 1 FROM persons WHERE id = ?');
  const named = db.prepare('SELECT id FROM persons WHERE slug = ?');
  return changed.flatMap(({ old, owner }) => {
    const targets = targetsOf(db, old);
    const alive = live.get(old) !== undefined;
    if (!alive && targets.length && targets.every(id => owners.get(old)!.has(id))) return [];
    if (alive || targets.length) return [{ owner, id: currentId(db, old) }];
    const holders = named.all(old);
    return [{ owner, id: holders.length === 1 ? String(holders[0].id) : null }];
  });
}

/** True while the current database still allows all that the set shows. Same rules as guard_problem in
 *  core/book_library.py; a guard that is missing, damaged or from another version hides the set. */
function allowed(db: DatabaseSync, guard: unknown, root: string) {
  if (!wellFormed(guard)) return false;
  const project = JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key='project_json'").get()!.value));
  if (!livingPolicyAllowsGuard(project.living_policy ?? null, guard.living_policy)) return false;

  // SQLite looks up only the listed ids: this runs on every request.
  const any = (sql: string, ids: string[]) => db.prepare(sql + ' LIMIT 1').get(JSON.stringify(ids)) !== undefined;
  // Sets from before `old_ids` follow no old id.
  const follow = guard.old_ids !== undefined;
  const unclear = new Set(guard.unclear_ids);
  const now = (id: string) => (follow ? currentId(db, id, unclear) : null);
  // Ids that are no person any more, or that someone else has as an old id. All others are who they were.
  const moved = (ids: string[]) => (follow ? db.prepare(`SELECT g.value id FROM json_each(?) g
    LEFT JOIN persons p ON p.id = g.value WHERE p.id IS NULL
      OR EXISTS (SELECT 1 FROM person_legacy_ids l WHERE l.legacy_id = g.value AND l.person_id <> g.value)`)
    .all(JSON.stringify(ids)).map(row => String(row.id)) : []);
  const person = db.prepare(`SELECT p.extra_json, ${WITHHELD} withheld, ${RESTRICTED} restricted FROM persons p
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE p.id = ?`);
  const newKinds = (extra: unknown, known: string[]) => restrictedKinds(extra).some(kind => !known.includes(kind));

  const movedPeople = moved(guard.people);
  const movedLiving = moved(guard.living);
  const restored = follow ? restoredPeople(db, guard.old_ids!) : [];
  const shown = new Set(guard.people), living = new Set(guard.living);
  for (const { owner, id } of [...movedPeople.map(owner => ({ owner, id: now(owner) })),
    ...restored.filter(({ owner }) => shown.has(owner))]) {
    const row = id === null ? undefined : person.get(id);
    if (!row || row.withheld || newKinds(row.extra_json, guard.restricted_events[owner] ?? [])) return false;
  }
  for (const { owner, id } of [...movedLiving.map(owner => ({ owner, id: now(owner) })),
    ...restored.filter(({ owner }) => living.has(owner))]) {
    const row = id === null ? undefined : person.get(id);
    if (!row || row.restricted) return false;
    if ((id !== owner || guard.living_events) && newKinds(row.extra_json, guard.living_events?.[owner] ?? [])) return false;
  }
  const followed = new Set([...movedPeople, ...movedLiving]);
  const people = guard.people.filter(id => !followed.has(id));
  if (any(`SELECT 1 FROM json_each(?) g LEFT JOIN persons p ON p.id = g.value
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE ${WITHHELD}`, people)) return false;
  // A poster prints the birth year of a living person. A set from before the posters prints none.
  const unmoved = guard.living.filter(id => !followed.has(id));
  for (const [ids, known] of [[people, guard.restricted_events], [guard.living_events ? unmoved : [], guard.living_events ?? {}]] as const) {
    for (const p of db.prepare(`SELECT p.id, p.extra_json FROM json_each(?) g JOIN persons p ON p.id = g.value
      WHERE p.extra_json LIKE '%restricted_events%'`).all(JSON.stringify(ids))) {
      if (newKinds(p.extra_json, known[String(p.id)] ?? [])) return false;
    }
  }
  // A restricted person's records and lineage are left out, a living person's are not.
  if (any(`SELECT 1 FROM json_each(?) g LEFT JOIN persons p ON p.id = g.value WHERE p.id IS NULL OR ${RESTRICTED}`,
    unmoved)) return false;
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
      && withheld.all(image.record).every(({ id }) => image.withheld.includes(String(id))
        || image.withheld.some(known => now(known) === String(id)));
  });
}

function load(dbPath: string, root: string) {
  const path = join(dirname(dbPath), 'books', 'catalog.json');
  if (!existsSync(path)) return;
  try {
    const data = JSON.parse(readFileSync(path, 'utf8'));
    if (!/^[a-f0-9]{32}$/.test(data.id)) return;
    if (!withUnfilteredDb(db => allowed(db, data.guard, root), dbPath)) return;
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

/** Posters may name living people, so they need a guard that watches the events of the living. */
function posters(data: any): Poster[] {
  if (!data.guard.living_events) return [];
  return (data.posters ?? []).map((p: Poster) => ({
    ...p, file: data.id + '/' + p.file, image: data.id + '/' + p.image, list: data.id + '/' + p.list,
  }));
}

/** The current set. It stays listed after a sync until the next set is ready, unless its guard forbids it. */
export function library(dbPath = resolveDbPath(), root = resolveMediaRoot()): {volumes: Volume[]; posters: Poster[]} {
  const data = load(dbPath, root);
  return data ? { volumes: listed(data), posters: posters(data) } : { volumes: [], posters: [] };
}

export const catalog = (dbPath?: string, root?: string) => library(dbPath, root).volumes;

export function asset(key: string, dbPath = resolveDbPath(), root = resolveMediaRoot()) {
  const missing = () => new Response('Not found', { status: 404, headers: { 'Cache-Control': 'no-store' } });
  const parts = /^([a-f0-9]{32})\/(p?\d+)(\.pdf|\.jpg|-list\.pdf|-\d+\.jpg)$/.exec(key);
  const data = parts && load(dbPath, root);
  if (!data) return missing();
  const [, generation, number, suffix] = parts;
  if (generation !== data.id) {
    // A link from an earlier set leads to the same volume or poster of the current one.
    const [slug, edition] = data.previous?.[generation]?.[number] ?? [];
    const same = number.startsWith('p') ? posters(data).find(p => p.slug === slug && `${p.size}-${p.edition}` === edition)
      : listed(data).find(v => v.slug === slug && v.edition === edition);
    if (!same) return missing();
    key = same.file.replace(/\.pdf$/, suffix);
  }
  const volume = listed(data).find(v => v.file === key || v.images.includes(key));
  const poster = posters(data).find(p => [p.file, p.image, p.list].includes(key));
  const found = volume ?? poster;
  if (!found) return missing();
  const headers = new Headers({'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'});
  if (key.endsWith('.pdf')) {
    const slug = (found.slug || 'family').replace(/[^a-z0-9_-]/gi, '_');
    const what = poster ? `${key === poster.list ? 'people' : 'poster'}-${poster.size}-` : '';
    headers.set('Content-Type', 'application/pdf');
    headers.set('Content-Disposition', `attachment; filename="${slug}-${what}${found.edition}.pdf"`);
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
