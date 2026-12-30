import { createHash } from 'node:crypto';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, parse } from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import { isDeepStrictEqual } from 'node:util';
import { resolveDbPath, resolveMediaRoot, withUnfilteredDb } from './db.ts';
import { restrictedKinds as expandedKinds } from './restricted.ts';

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
  facts: string[];
  pages: string[];
  research: Record<string, string>;
  images: {path: string; record: string | null; withheld: string[]}[];
  living_events: Record<string, string[]>;
  old_ids: Record<string, string[]>;
  unclear_ids: string[];
}

const strings = (value: unknown) => Array.isArray(value) && value.every(item => typeof item === 'string');
const lists = (value: unknown) => value !== null && typeof value === 'object' && !Array.isArray(value)
  && Object.values(value).every(strings);

function wellFormed(guard: any): guard is Guard {
  return guard?.version === 2 && Object.hasOwn(guard, 'living_policy')
    && [guard.people, guard.living, guard.records, guard.facts, guard.unclear_ids].every(strings)
    && [guard.restricted_events, guard.living_events, guard.old_ids].every(lists)
    && guard.research && typeof guard.research === 'object' && !Array.isArray(guard.research)
    && strings(guard.pages)
    && [...Object.values(guard.research), ...guard.pages].every(value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value))
    && Array.isArray(guard.images) && guard.images.every((image: any) => typeof image?.path === 'string'
      && strings(image.withheld) && (image.record === null || typeof image.record === 'string'));
}

function restrictedKinds(extra: unknown): string[] {
  if (!String(extra).includes('restricted_events')) return [];
  const data = JSON.parse(String(extra));
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Unreadable event restriction');
  const kinds = data.restricted_events ?? [];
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

/** Closing a question doesn't revoke the wording already printed. Withdrawal, edits and hidden links do. */
function researchAllowed(db: DatabaseSync, guard: Guard) {
  const ids = Object.keys(guard.research);
  if (!ids.length) return true;
  const keys = JSON.stringify(ids);
  const rows = db.prepare(`SELECT id, public_title, extra_json FROM research_items
    WHERE public_flag = 1 AND id IN (SELECT value FROM json_each(?))`).all(keys);
  if (rows.length !== ids.length) return false;
  for (const row of rows) {
    if (typeof row.public_title !== 'string' || !row.public_title.trim()) return false;
    const extra = JSON.parse(String(row.extra_json || '{}'));
    if (!extra || typeof extra !== 'object' || Array.isArray(extra)) return false;
    const detail = extra.public_remaining;
    const words = JSON.stringify([row.public_title, typeof detail === 'string' ? detail : '']);
    if (createHash('sha256').update(words).digest('hex') !== guard.research[String(row.id)]) return false;
  }
  const links = db.prepare(`SELECT p.extra_json, ${WITHHELD} withheld FROM research_item_persons ip
    LEFT JOIN persons p ON p.id = ip.person_id LEFT JOIN person_computed c ON c.person_id = p.id
    WHERE ip.item_id IN (SELECT value FROM json_each(?))`).all(keys);
  return links.every(row => !row.withheld &&
    (!String(row.extra_json).includes('restricted_events') || expandedKinds(row.extra_json) !== null));
}

/** Recheck the source marks used by restricted_evidence in core/restricted.py. The site's living
 *  setting cannot decide which records a book may print. */
function evidenceAllowed(db: DatabaseSync, guard: Guard) {
  const records = new Set(guard.records);
  for (const image of guard.images) if (image.record === null) records.add(parse(image.path).name);
  if (!records.size && !guard.facts.length && !guard.pages.length) return true;
  const hidden: string[] = [], marks: [string, string][] = [];
  for (const row of db.prepare(`SELECT id, extra_json, ${RESTRICTED} restricted FROM persons p
    WHERE ${RESTRICTED} OR instr(extra_json, 'restricted_events') > 0`).all()) {
    const kinds = expandedKinds(row.extra_json);
    if (row.restricted || kinds === null) hidden.push(String(row.id));
    for (const kind of kinds ?? []) marks.push([String(row.id), kind]);
  }
  if (!hidden.length && !marks.length) return true;
  const blocked = db.prepare(`WITH
    hidden(id) AS (SELECT value FROM json_each(?)),
    marks(id, kind) AS (SELECT json_extract(value,'$[0]'), json_extract(value,'$[1]') FROM json_each(?)),
    subjects(event_id, person_id, kind) AS (
      SELECT e.id, ep.person_id, e.kind FROM event_participants ep JOIN events e ON e.id = ep.event_id
      WHERE ep.role IN ('principal','bride','groom','resident','household_head')
        OR (ep.role = 'spouse' AND e.kind IN ('marriage','banns','divorce'))),
    excluded(event_id) AS (
      SELECT s.event_id FROM subjects s JOIN marks m ON s.person_id = m.id AND s.kind = m.kind
      UNION SELECT event_id FROM subjects GROUP BY event_id HAVING min(person_id IN (SELECT id FROM hidden))),
    links(person_id, record_id) AS (
      SELECT person_id, record_id FROM person_records
      UNION SELECT rel.to_person_id, re.record_id FROM relationship_evidence re JOIN relationships rel
        ON rel.id = re.relationship_id WHERE rel.kind = 'parent_child'),
    blocked_records(id) AS (
      SELECT record_id FROM person_records WHERE person_id IN (SELECT id FROM hidden)
      UNION SELECT record_id FROM event_evidence WHERE event_id IN (SELECT event_id FROM excluded) AND record_id IS NOT NULL
      UNION SELECT r.id FROM marks m JOIN links l ON l.person_id = m.id JOIN records r ON r.id = l.record_id AND r.kind = m.kind
        WHERE NOT EXISTS (SELECT 1 FROM event_evidence ee JOIN subjects s ON s.event_id = ee.event_id
          WHERE ee.record_id = r.id AND s.person_id <> m.id AND s.kind IN (SELECT kind FROM marks WHERE id = m.id))),
    dependent(event_id) AS (
      SELECT s.event_id FROM subjects s JOIN event_evidence ee ON ee.event_id = s.event_id
      WHERE s.person_id IN (SELECT id FROM marks) GROUP BY s.event_id
      HAVING min(coalesce(ee.record_id IN (SELECT id FROM blocked_records), 0)))
    SELECT b.id, r.url FROM blocked_records b LEFT JOIN records r ON r.id = b.id
    UNION ALL SELECT NULL, NULL FROM json_each(?) WHERE value IN (SELECT event_id FROM excluded UNION SELECT event_id FROM dependent)
    `).all(JSON.stringify(hidden), JSON.stringify(marks), JSON.stringify(guard.facts));
  const pages = new Set(guard.pages);
  return blocked.every(row => row.id !== null && !records.has(String(row.id))
    && (!row.url || !pages.has(createHash('sha256').update(String(row.url).trim()).digest('hex'))));
}

/** True while the current database still allows all that the set shows. Same rules as guard_problem in
 *  core/book_library.py; a guard that is missing, damaged or from another version hides the set. */
function allowed(db: DatabaseSync, guard: unknown, root: string) {
  if (!wellFormed(guard)) return false;
  const project = JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key='project_json'").get()!.value));
  if (!livingPolicyAllowsGuard(project.living_policy ?? null, guard.living_policy)) return false;

  // SQLite looks up only the listed ids: this runs on every request.
  const any = (sql: string, ids: string[]) => db.prepare(sql + ' LIMIT 1').get(JSON.stringify(ids)) !== undefined;
  const unclear = new Set(guard.unclear_ids);
  const now = (id: string) => currentId(db, id, unclear);
  // Ids that are no person any more, or that someone else has as an old id. All others are who they were.
  const moved = (ids: string[]) => db.prepare(`SELECT g.value id FROM json_each(?) g
    LEFT JOIN persons p ON p.id = g.value WHERE p.id IS NULL
      OR EXISTS (SELECT 1 FROM person_legacy_ids l WHERE l.legacy_id = g.value AND l.person_id <> g.value)`)
    .all(JSON.stringify(ids)).map(row => String(row.id));
  const person = db.prepare(`SELECT p.extra_json, ${WITHHELD} withheld, ${RESTRICTED} restricted FROM persons p
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE p.id = ?`);
  const newKinds = (extra: unknown, known: string[]) => restrictedKinds(extra).some(kind => !known.includes(kind));

  const movedPeople = moved(guard.people);
  const movedLiving = moved(guard.living);
  const restored = restoredPeople(db, guard.old_ids);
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
    if (newKinds(row.extra_json, guard.living_events[owner] ?? [])) return false;
  }
  const followed = new Set([...movedPeople, ...movedLiving]);
  const people = guard.people.filter(id => !followed.has(id));
  if (any(`SELECT 1 FROM json_each(?) g LEFT JOIN persons p ON p.id = g.value
    LEFT JOIN person_computed c ON c.person_id = p.id WHERE ${WITHHELD}`, people)) return false;
  // A poster prints the birth year of a living person.
  const unmoved = guard.living.filter(id => !followed.has(id));
  for (const [ids, known] of [[people, guard.restricted_events], [unmoved, guard.living_events]] as const) {
    for (const p of db.prepare(`SELECT p.id, p.extra_json FROM json_each(?) g JOIN persons p ON p.id = g.value
      WHERE p.extra_json LIKE '%restricted_events%'`).all(JSON.stringify(ids))) {
      if (newKinds(p.extra_json, known[String(p.id)] ?? [])) return false;
    }
  }
  // A restricted person's records and lineage are left out, a living person's are not.
  if (any(`SELECT 1 FROM json_each(?) g LEFT JOIN persons p ON p.id = g.value WHERE p.id IS NULL OR ${RESTRICTED}`,
    unmoved)) return false;
  if (any('SELECT 1 FROM json_each(?) g LEFT JOIN records r ON r.id = g.value WHERE r.id IS NULL OR r.private', guard.records)) return false;
  if (guard.facts.length && any(`SELECT 1 FROM json_each(?) g LEFT JOIN events e ON e.id = g.value
    AND e.status = 'accepted' AND (e.occupation <> '' OR e.address_id <> '') WHERE e.id IS NULL`, guard.facts)) return false;
  if (!researchAllowed(db, guard) || !evidenceAllowed(db, guard)) return false;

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
