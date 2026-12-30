/** Who stays off the site: people with a restriction of their own (`privacy`, `restricted_events`), which wins over
 *  every setting, and everyone living unless `living_policy.show_on_web` is true.
 *
 *  When someone is hidden, `withDb` answers from a copy of the database that holds only what is left, so all queries
 *  of the site are covered, also those written later. The copy is made once after each change of the data. Filtering on
 *  every query instead was far too slow for the fan and the family tree. With nobody hidden the database itself is read.
 *
 *  The person stays as a position in the tree: a neutral label under a made-up id, because real ids can hold names.
 *  Records that name them are left out like in the books (core/publication_privacy.py, core/book_model.py).
 *  Sync filters the search index (visitor_fts in database/indexing.py). Free text by others is outside this filter. */
import { createHmac, randomBytes } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { foldName, nameFinder, textsIn } from './nameSpelling.ts';

// Random and kept for the running process, so links between two queries agree and nobody can work out the real id.
const madeUp = new Map<string, string>();
const PREFIX = 'private-';

const given = new Set<string>(); // a real id may look the same, so only ids handed out here count

export const isRestrictedId = (id: unknown): boolean => given.has(String(id ?? ''));

function madeUpId(id: string): string {
  let value = madeUp.get(id);
  if (!value) {
    madeUp.set(id, value = PREFIX + randomBytes(6).toString('hex'));
    given.add(value);
  }
  return value;
}

// Invite builds use a temporary database. All builds and workers share only the workspace's private key.
const keyFolder = (source: string) => process.env.GENEALOGY_PERSON_URL_KEY_DIR || path.dirname(source);
function addressKey(source: string): Buffer {
  const folder = keyFolder(source);
  const file = path.join(folder, '.person-url-key');
  removeAbandoned(folder, /^\.person-url-key\.(\d+)\.[0-9a-f]{24}$/);
  if (!fs.existsSync(file)) {
    // Install a complete key atomically. Concurrent workers all read the winner's file.
    const temporary = `${file}.${process.pid}.${randomBytes(12).toString('hex')}`;
    try {
      fs.writeFileSync(temporary, randomBytes(32), { flag: 'wx', mode: 0o600, flush: true });
      fs.linkSync(temporary, file);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EEXIST') {
        throw new Error(`Cannot create ${file}. Build once with write access to the private work folder.`, { cause: error });
      }
    } finally {
      fs.rmSync(temporary, { force: true });
    }
  }
  const stat = fs.lstatSync(file);
  if (!stat.isFile() || stat.size !== 32) throw new Error(`Invalid person address key: ${file}`);
  if (process.platform !== 'win32' && (stat.mode & 0o077)) {
    try { fs.chmodSync(file, 0o600); } catch { /* check the actual mode below, also on mounts that ignore chmod */ }
    if (fs.statSync(file).mode & 0o077) {
      throw new Error(`Cannot protect ${file}. Use a private filesystem that supports mode 0600.`);
    }
  }
  return fs.readFileSync(file);
}

export function hasHiddenPeople(db: DatabaseSync): boolean {
  return !!db.prepare("SELECT 1 FROM sqlite_temp_master WHERE name = 'hidden_person'").get()
    && !!db.prepare('SELECT 1 FROM temp.hidden_person LIMIT 1').get();
}

/** A family can have a public page even when a parent has no page. Only the family gets a stable address. */
export function familyAddress(db: DatabaseSync, source: string) {
  const key = createHmac('sha256', addressKey(source)).update('family:').digest();
  const originals = new Map(db.prepare('SELECT alias, id FROM temp.hidden_person').all().map(r => [String(r.alias), String(r.id)]));
  return (parents: string[]) => {
    const ids = parents.map(id => originals.get(id) ?? id).sort();
    return 'family-' + createHmac('sha256', key).update(JSON.stringify(ids)).digest('hex').slice(0, 24);
  };
}

/** The page of a derived branch is named after its founder, so a hidden founder needs a stable address too. */
function branchAddress(source: string) {
  let key: Buffer | null | undefined;
  return (id: string) => {
    if (key === undefined) {
      try {
        key = createHmac('sha256', addressKey(source)).update('branch:').digest();
      } catch (error) {
        // Only a read-only live server without any key keeps running, with the placeholder. A build must not publish that.
        const code = ((error as Error).cause as NodeJS.ErrnoException | undefined)?.code ?? '';
        const file = path.join(keyFolder(source), '.person-url-key');
        if (process.env.GENEALOGY_MODE === 'static' || !['EACCES', 'EPERM', 'EROFS'].includes(code) || fs.lstatSync(file, { throwIfNoEntry: false })) throw error;
        console.warn('No person address key: branch pages of hidden founders change their address with every restart. Build once with write access.');
        key = null;
      }
    }
    return key && createHmac('sha256', key).update(id).digest('hex').slice(0, 24);
  };
}

/** The person whose event it is. A parent, godparent or witness only takes part in it. */
const isSubject = (ep: string, e: string) => `(${ep}.role IN ('principal', 'bride', 'groom', 'resident', 'household_head') OR (${ep}.role = 'spouse' AND ${e}.kind IN ('marriage', 'banns', 'divorce')))`;
const EVENTS_OF: Record<string, string[]> = { birth: ['birth', 'baptism'], baptism: ['birth', 'baptism'], death: ['death', 'burial', 'succession'], burial: ['death', 'burial', 'succession'] };

/** `restricted_events` of a person, or null when the field can't be read. */
export function restrictedKinds(extra: unknown): string[] | null {
  try {
    const data = JSON.parse(String(extra));
    if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
    const kinds = data.restricted_events ?? [];
    if (!Array.isArray(kinds) || !kinds.every((k) => typeof k === 'string' && k.trim())) return null;
    return [...new Set(kinds.flatMap((k) => Object.hasOwn(EVENTS_OF, k) ? EVENTS_OF[k] : [k]))];
  } catch {
    return null;
  }
}

/** A page name often holds the year of birth. */
const YEAR = /\d{4}/;

/** The page name of a derived branch without its "b-", as auto_slug in core/branches.py makes it. */
const branchSlug = (id: string) => id.normalize('NFKD').replace(/[^\x00-\x7f]/g, '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'x';

/** Answers about the marked people, for texts that name them by id, page name or old id. */
interface Who {
  /** What stands for a hidden person, by any of their names. */
  label: (name: unknown) => string;
  /** The made-up id of a hidden person, by any of their names. */
  is: (name: unknown) => string | undefined;
  /** The restricted kinds of someone who stays, by any of their names. */
  kinds: (name: unknown) => Set<string> | undefined;
  noYear: (name: unknown) => boolean;
  /** Whether an id or address gives a hidden living person away. `ownName` is its owner's name, for one that is out of use. */
  exposes: (name: unknown, ownName?: unknown) => boolean;
  /** The full name of someone, by id. */
  nameOf: (id: unknown) => unknown;
  /** A name as it is stored for a marked person, when it is theirs in another spelling. */
  stored: (name: unknown) => unknown;
  record: (id: unknown) => boolean;
  /** Whether a decoded JSON value names a hidden person. */
  tells: (value: unknown) => boolean;
  /** Whether a decoded JSON value names a hidden person or one with a restricted birth or death. */
  concerns: (value: unknown) => boolean;
  /** An id, page name or old id that belongs to someone else. */
  isOther: (name: unknown) => boolean;
}

/** An address without its percent signs, however often it was encoded. In a broken sequence the plain letters still count. */
function decoded(text: string): string {
  const once = text.replace(/(?:%[0-9a-f]{2})+/gi, (run) => {
    try { return decodeURIComponent(run); } catch {
      return run.replace(/%(..)/g, (_, hex) => (parseInt(hex, 16) < 128 ? String.fromCharCode(parseInt(hex, 16)) : '-'));
    }
  });
  return once === text ? text : decoded(once); // shorter each time
}
const lastPart = (url: unknown) => decoded(String(url ?? '').replace(/[?#].*$/, '').split('/').filter(Boolean).at(-1) ?? '');

/** A finished tree of an older workspace: nodes with name, years, birth, death, href, spouses and children. */
function withoutPeople(value: any, who: Who): any {
  if (Array.isArray(value)) return value.map((v) => withoutPeople(v, who));
  if (!value || typeof value !== 'object') return value;
  const names = [value.id, lastPart(value.href), value.slug];
  // An old tree can hold an outdated page name. The full name decides only when nothing else says who it is.
  if (value.name && !names.some(who.isOther)) names.push(who.stored(value.name));
  const name = names.find(who.is);
  if (name !== undefined) {
    return { id: who.is(name), name: who.label(name), years: '', birth: ['', ''], death: ['', ''], href: null, records: [], living: false,
      spouses: withoutPeople(value.spouses ?? [], who), children: withoutPeople(value.children ?? [], who) };
  }
  const kept = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, withoutPeople(v, who)]));
  if (who.exposes(lastPart(kept.href), value.name)) kept.href = null;
  for (const key of ['id', 'slug']) if (who.exposes(kept[key], value.name)) delete kept[key];
  if (Array.isArray(kept.records)) kept.records = kept.records.filter((id: unknown) => !who.record(id));
  const kinds = names.map(who.kinds).find(Boolean);
  if (kinds && (kinds.has('birth') || kinds.has('death'))) {
    kept.years = '';
    for (const kind of ['birth', 'death']) if (kinds.has(kind)) kept[kind] = ['', ''];
    if (YEAR.test(String(kept.href ?? ''))) kept.href = null;
    for (const key of ['id', 'slug']) if (YEAR.test(String(kept[key] ?? ''))) delete kept[key];
  }
  return kept;
}

/** The free fields of a person who stays: their own year texts when a year is restricted, and cards about hidden people. */
function withoutFacts(raw: unknown, id: unknown, who: Who): unknown {
  if (typeof raw !== 'string') return raw;
  let data: any;
  try { data = JSON.parse(raw); } catch { return '{}'; }
  if (!data || typeof data !== 'object') return raw;
  const kinds = who.kinds(id);
  if (kinds && (kinds.has('birth') || kinds.has('death'))) for (const key of Object.keys(data)) if (/^(years_text|living|birth|death)/.test(key)) delete data[key];
  for (const key of ['side_notes', 'side_text']) {
    if (!Array.isArray(data[key])) continue;
    data[key] = data[key].filter((card: any) => ![card?.anchor_id, ...(card?.linked ?? []), ...Object.keys(card?.matches ?? {})].some(who.is)
      && !(card?.records ?? []).some(who.record) && !who.tells(card));
  }
  return JSON.stringify(data);
}

/** Old addresses hold the page names people had: drop those of marked people from a branch's `person_map` and from
 *  `branch_redirects.persons` of the project, both {address: person id}. */
function withoutRoutes(raw: unknown, hidden: Set<string>, noYear: Set<string>, who: Who): unknown {
  if (typeof raw !== 'string') return raw;
  let data: any;
  try { data = JSON.parse(raw); } catch { return '{}'; }
  // Older workspaces keep page names, and whole trees with names and years, beside the ids.
  const others = (list: unknown) => (Array.isArray(list) ? list.filter((slug) => !who.is(slug) && !who.noYear(slug) && !who.exposes(slug)) : list);
  // A finished map gives names, years and places in words, so it goes with any marked person of the branch.
  const marked = (name: unknown) => who.is(name) !== undefined || ['birth', 'death'].some((kind) => who.kinds(name)?.has(kind));
  const members = [...(Array.isArray(data?.member_slugs) ? data.member_slugs : []), ...Object.entries(data?.person_map ?? {}).flat()];
  if (data?.map && (members.some(marked) || who.concerns([data.map, data.tree]))) delete data.map;
  if (data?.member_slugs) data.member_slugs = others(data.member_slugs);
  if (Array.isArray(data?.lineages)) for (const line of data.lineages) if (line?.surname_line) line.surname_line = others(line.surname_line);
  if (data?.tree) data.tree = withoutPeople(data.tree, who);
  if (Array.isArray(data?.record_ids)) data.record_ids = data.record_ids.filter((id: unknown) => !who.record(id));
  for (const map of [data?.person_map, data?.branch_redirects?.persons]) {
    if (map && typeof map === 'object') for (const [address, id] of Object.entries(map)) if (hidden.has(String(id)) || (noYear.has(String(id)) && YEAR.test(address)) || who.exposes(lastPart(address), who.nameOf(id))) delete map[address];
  }
  return JSON.stringify(data);
}

/** A branch drawing holds the names beside its dots as finished text: [person, group, x, y, anchor, text, …]. */
function withoutDrawnNames(raw: unknown, hidden: Set<string>, labelFor: (id: string) => string): unknown {
  if (typeof raw !== 'string') return raw;
  let data: any;
  try { data = JSON.parse(raw); } catch { return '{}'; }
  for (const drawing of [data?.wide, data?.narrow, ...(data?.trees ?? []), ...(data?.clusters ?? [])]) {
    for (const name of drawing?.names ?? []) if (hidden.has(String(name[0]))) name[5] = labelFor(String(name[0]));
  }
  return JSON.stringify(data);
}

/** Ids of records and documents that name a marked person. Their files under crops/ and sources/ stay off the site. */
export function restrictedMediaIds(db: DatabaseSync): string[] {
  if (!db.prepare("SELECT 1 FROM sqlite_temp_master WHERE name = 'hidden_media'").get()) return [];
  return db.prepare('SELECT id FROM hidden_media').all().map((r) => String(r.id));
}

/** Changes whenever someone is marked or a mark is lifted; '' while nobody is marked. For copies kept in memory. */
export function restrictionState(db: DatabaseSync): string {
  if (!db.prepare("SELECT 1 FROM sqlite_temp_master WHERE name = 'hidden_person'").get()) return '';
  return JSON.stringify([db.prepare('SELECT alias, label FROM hidden_person ORDER BY alias').all(), db.prepare('SELECT * FROM hidden_kind ORDER BY id, kind').all()]);
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const quote = (s: string) => `'${s.replace(/'/g, "''")}'`;

/** Whether the site shows living people. Only a clear yes counts, as in the books and the search index. */
export const showsLiving = (policy: { show_on_web?: unknown } | null | undefined): boolean => policy?.show_on_web === true;

// Check the principal's name and birth claims before the copy clears shared event metadata.
// The profile and record readers use the same rule when the site reads the database directly.
export const DEATH_AGE_NEEDS_PUBLIC_EVIDENCE_SQL = `(e.kind='death' AND (
  instr(p.extra_json, '"name_status"') OR instr(e.extra_json, '"birth_outcome"') OR EXISTS (
    SELECT 1 FROM main.event_participants ep JOIN main.events claim ON claim.id=ep.event_id
    WHERE ep.person_id=p.id AND ep.role='principal' AND claim.status='accepted'
      AND instr(claim.extra_json, '"birth_outcome"')
  )
))`;

function livingHidden(db: DatabaseSync): boolean {
  try {
    return !showsLiving(JSON.parse(String(db.prepare("SELECT value FROM _meta WHERE key = 'project_json'").get()?.value)).living_policy);
  } catch {
    return true;
  }
}

// `is_living` is the engine's one answer (database/derived.py). Someone it says nothing about counts as living, as in the books.
const LIVING_PEOPLE = 'SELECT p.id FROM persons p LEFT JOIN person_computed c ON c.person_id = p.id WHERE coalesce(c.is_living, 1) <> 0';

/** Whether anyone is hidden: marked, or living on a site that does not show living people. */
export function anyHidden(db: DatabaseSync): boolean {
  return anyRestricted(db) || (livingHidden(db) && db.prepare(`${LIVING_PEOPLE} LIMIT 1`).get() !== undefined);
}

/** Whether anyone is marked. Both conditions have a partial index (database/schema.py), so the usual no costs nothing. */
export function anyRestricted(db: DatabaseSync): boolean {
  const has = db.prepare("SELECT count(*) AS n FROM pragma_table_xinfo('persons') WHERE name IN ('privacy', 'extra_json')").get() as { n: number };
  if (has.n !== 2) {
    const column = db.prepare("SELECT name FROM pragma_table_xinfo('persons') WHERE name IN ('privacy', 'extra_json')").get()?.name;
    if (column === 'privacy' && db.prepare("SELECT 1 FROM persons WHERE privacy <> 'default' AND privacy <> '' LIMIT 1").get()
      || column === 'extra_json' && db.prepare("SELECT 1 FROM persons WHERE instr(extra_json, 'restricted_events') > 0 LIMIT 1").get()) {
      throw new Error('Incomplete restriction schema');
    }
    return false;
  }
  if (db.prepare("SELECT 1 FROM persons WHERE privacy <> 'default' AND privacy <> '' LIMIT 1").get()) return true;
  // An empty list marks nothing.
  return db.prepare("SELECT extra_json FROM persons WHERE instr(extra_json, 'restricted_events') > 0").all().some((r) => restrictedKinds(r.extra_json)?.length !== 0);
}

/** Sync commits a negative user_version before replacing potentially public data.
 * The old projection remains usable for private recovery until sync succeeds. */
export function readGeneration(db: DatabaseSync): number {
  const generation = Number(db.prepare('PRAGMA user_version').get()!.user_version);
  if (generation < 0) throw new Error('Website data unavailable until database sync succeeds.');
  return generation;
}

type Copy = { of: string; generation: number; db: DatabaseSync; file: string };
let copy: Copy | null = null;
let running = 0; // calls that read a copy right now; one can start another
const replaced: Copy[] = [];

/** Let the copy go when nobody is marked any more. */
export function releaseCopy(): void {
  if (!copy) return;
  replaced.push(copy);
  copy = null;
  closeReplaced();
}

export const copyInUse = (): boolean => copy !== null;

/** Clean up only the kind of temporary file this operation owns. */
function removeAbandoned(folder: string, pattern: RegExp) {
  for (const name of fs.readdirSync(folder)) {
    const pid = pattern.exec(name)?.[1];
    if (!pid || Number(pid) === process.pid) continue;
    try { process.kill(Number(pid), 0); } catch (e) {
      if ((e as NodeJS.ErrnoException).code !== 'ESRCH') continue;
      try { fs.rmSync(path.join(folder, name), { force: true }); } catch { /* the file of another user */ }
    }
  }
}

/** What the state of a database file is known by. A sync writes the file or its log. */
const stateOf = (file: string) => [file, `${file}-wal`].map((f) => { const s = fs.statSync(f, { bigint: true, throwIfNoEntry: false }); return s ? `${f}:${s.ino}:${s.size}:${s.mtimeNs}` : ''; }).join('|');

/** Replaced copies are closed when nobody reads them any more. */
function closeReplaced() {
  if (running) return;
  for (const old of replaced.splice(0)) {
    old.db.close();
    fs.rmSync(old.file, { force: true });
  }
}

/** What stands in the place of a hidden person. A restriction wins, so nobody learns whether that person lives. */
export interface Labels { private: string; living: string }

/** Run `fn` on a copy of the database without the hidden people. */
export function withFilteredCopy<T>(source: string, labelOf: (db: DatabaseSync) => Labels, fn: (db: DatabaseSync) => T, generation?: number): T {
  running += 1;
  try {
    return fn(filteredCopy(source, labelOf, generation));
  } finally {
    running -= 1;
    closeReplaced();
  }
}

/** A read-only connection to the copy, kept until the database changes. */
function filteredCopy(source: string, labelOf: (db: DatabaseSync) => Labels, generation?: number): DatabaseSync {
  const state = stateOf(source); // before copying: a change in between makes the next call copy again
  if (copy?.of === state && copy.generation === generation) return copy.db;
  if (copy) replaced.push(copy);
  copy = null;
  // Beside the database if possible, readable by the owner only. It holds less than the database does.
  let folder = path.dirname(source);
  try { fs.accessSync(folder, fs.constants.W_OK); } catch { folder = os.tmpdir(); }
  removeAbandoned(folder, /^\.filtered-(\d+)-[0-9a-f]+\.sqlite$/);
  const file = path.join(folder, `.filtered-${process.pid}-${randomBytes(4).toString('hex')}.sqlite`);
  fs.writeFileSync(file, '', { mode: 0o600 });
  try {
    const from = new DatabaseSync(source, { readOnly: true, timeout: 5000 });
    try { from.exec(`VACUUM INTO ${quote(file)}`); } finally { from.close(); }
    const db = new DatabaseSync(file);
    copy = { of: state, generation: 0, db, file };
    // VACUUM uses a second connection. A sync may have committed between
    // snapshots. Check the copy before use and cache its actual generation.
    copy.generation = readGeneration(db);
    db.exec('PRAGMA journal_mode = MEMORY; PRAGMA synchronous = OFF; PRAGMA secure_delete = ON; BEGIN');
    const views = hideRestricted(db, source, () => labelOf(db));
    // Work out every table from the untouched data first, then put the results in place of the tables.
    for (const { table } of views) db.exec(`CREATE TEMP TABLE left_${table} AS SELECT * FROM temp.${table}`);
    for (const { table, columns } of views) {
      db.exec(`DROP VIEW temp.${table}; DELETE FROM main.${table}; INSERT INTO main.${table}(${columns}) SELECT ${columns} FROM left_${table}; DROP TABLE left_${table}`);
    }
    // Links to the person can stand in any text: stories, places, the log, the search.
    // Without the notes the name is left to search for. Before the ids change below.
    if (views.length && db.prepare("SELECT 1 FROM main.sqlite_master WHERE name = 'visitor_fts'").get()) {
      db.exec("UPDATE main.visitor_fts SET body = title_terms, original = NULL WHERE entity_type = 'person' AND entity_id IN (SELECT id FROM quiet_person)");
    }
    const renamed = views.length ? db.prepare('SELECT id FROM renamed_person').all() as Array<{ id: string }> : [];
    if (views.length) for (const { name } of db.prepare("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND (name = 'visitor_fts' OR name NOT LIKE '%\\_fts%' ESCAPE '\\')").all() as Array<{ name: string }>) {
      for (const c of db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(name)}, 'main') WHERE hidden = 0 AND (type = 'TEXT' OR type = '')`).all()) {
        db.exec(`UPDATE main.${name} SET "${c.name}" = without_links("${c.name}") WHERE instr("${c.name}", '](') > 0`);
        // An id that holds a restricted year stands in many tables, always as a whole.
        for (const { id } of renamed) {
          db.exec(`UPDATE main.${name} SET "${c.name}" = with_new_ids("${c.name}")
            WHERE instr("${c.name}", ${quote(id)}) > 0 OR instr("${c.name}", ${quote(`b-${branchSlug(id)}`)}) > 0`);
        }
      }
    }
    // The sync filters the search index. Should it lag behind, for example after an update, nothing hidden shows here either.
    const has = (name: string) => db.prepare('SELECT 1 FROM main.sqlite_master WHERE name = ?').get(name) !== undefined;
    if (views.length && has('visitor_fts')) {
      for (const [type, table] of [['person', 'persons'], ['record', 'records'], ['organization', 'organizations'], ['research', 'research_items'], ['log', 'search_log']]) {
        if (has(table)) db.exec(`DELETE FROM main.visitor_fts WHERE entity_type = '${type}' AND entity_id NOT IN (SELECT id FROM main.${table})`);
      }
      db.exec("DELETE FROM main.visitor_fts WHERE entity_type = 'record' AND entity_id IN (SELECT id FROM blank_record)");
    }
    if (has('_meta')) db.exec("DELETE FROM main._meta WHERE key = 'restricted_log'");
    // The site never reads these. They hold the texts of private records and of everyone.
    for (const table of ['search_fts', 'private_record_texts', 'private_record_marks', 'legacy_record_links', 'reasoner_findings', 'exceptions']) {
      if (db.prepare("SELECT 1 FROM main.sqlite_master WHERE name = ?").get(table)) db.exec(`DELETE FROM main.${table}`);
    }
    db.exec('COMMIT; PRAGMA query_only = ON');
    // The open connection keeps the file alive; without a name nothing is left behind, not even after a crash.
    try { fs.rmSync(file); } catch { /* Windows keeps an open file; closeReplaced removes it */ }
    return db;
  } catch (error) {
    if (copy) replaced.push(copy);
    copy = null;
    try { fs.rmSync(file, { force: true }); } catch { /* Windows: closeReplaced removes it once it is closed */ }
    throw error; // no page rather than an unfiltered one
  }
}

/** Puts temporary views that leave hidden people out over the tables, and returns which. */
function hideRestricted(db: DatabaseSync, source: string, labelOf: () => Labels): Array<{ table: string; columns: string }> {
  // table_xinfo, because table_info leaves out calculated columns.
  const columns = (table: string) => db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE hidden <> 1`).all().map((r) => String(r.name));
  const personColumns = columns('persons');
  if (!personColumns.includes('privacy') || !personColumns.includes('extra_json')) throw new Error('Incomplete restriction schema');

  const hidden = new Set(db.prepare("SELECT id FROM main.persons WHERE privacy <> 'default' AND privacy <> ''").all().map((r) => String(r.id)));
  const kinds: Array<[string, string]> = [];
  for (const r of db.prepare("SELECT id, extra_json FROM main.persons WHERE instr(extra_json, 'restricted_events') > 0").all()) {
    const found = restrictedKinds(r.extra_json);
    if (!found) hidden.add(String(r.id));
    else for (const kind of found) kinds.push([String(r.id), kind]); // also of someone hidden: a shared event stays restricted
  }
  const living = new Set<string>(); // hidden only because they live
  const everyLiving = livingHidden(db) ? db.prepare(LIVING_PEOPLE).all().map((r) => String(r.id)) : []; // with a restriction or not
  for (const id of everyLiving) if (!hidden.has(id)) living.add(id);
  for (const id of living) hidden.add(id);
  if (!hidden.size && !kinds.length) return [];

  const labels = labelOf();
  const labelFor = (id: string) => (living.has(id) ? labels.living : labels.private);
  const alias = new Map([...hidden].map((id) => [id, madeUpId(id)]));
  // An id also stands inside JSON and in the page name of a derived branch, which may end in a number ("b-…-2").
  const oneOf = (names: Iterable<string>) => [...names].sort((a, b) => b.length - a.length).map(escape).join('|');
  const replacer = (ids: Map<string, string>, address?: (id: string) => string | null) => {
    if (!ids.size) return (text: unknown) => text;
    const branches = new Map([...ids.keys()].map((id) => [`b-${branchSlug(id)}`, id]));
    const branchOf = (id: string) => `b-${address?.(id) ?? ids.get(id)}`;
    const inText = new RegExp(`(?<![\\p{L}\\p{N}_@-])(?:(${oneOf(ids.keys())})|(${oneOf(branches.keys())})(-\\d+)?)(?![\\p{L}\\p{N}_@-])`, 'gu');
    return (text: unknown) => (typeof text !== 'string' ? text
      : text.replace(inText, (m, id, branch, number) => (id ? ids.get(id)! : `${branchOf(branches.get(branch)!)}${number ?? ''}`)));
  };
  db.function('without_ids', { deterministic: true }, replacer(alias, branchAddress(source)) as (text: unknown) => string);

  // What a text can call them by: id, page name, old ids and full name. A bare number says too little, and an old id
  // or page name that is one ordinary word stands for much else.
  const calls = new Set<string>();
  const pages = new Set<string>();
  const words = new Set<string>(); // of these, the ones that are an ordinary word
  const noYear = new Set(kinds.filter(([id, kind]) => !hidden.has(id) && (kind === 'birth' || kind === 'death')).map(([id]) => id));
  // A relative's id can contain the whole marked id, for example brook_1947-son.
  const dated = [...noYear, ...hidden].filter(id => YEAR.test(id));
  if (dated.length) {
    // Keep in step with export_gedcom.py. I1947-son embeds I1947, but I19470 and ÉI1947 do not.
    const embeds = new RegExp(`(?<![\\p{L}\\p{N}])(?:${oneOf(dated)})(?!\\p{Nd})`, 'u');
    for (const { id } of db.prepare("SELECT id FROM main.persons WHERE id GLOB '*[0-9][0-9][0-9][0-9]*'").all()) {
      if (!hidden.has(String(id)) && embeds.test(String(id))) noYear.add(String(id));
    }
  }
  const known = new Map<string, string>(); // any name of a marked person -> id
  // Ids and page names count as they are, because folded they could be anybody's first name. A full name counts in any spelling.
  const fullNames = new Map<string, string>(); // of marked people, folded -> as it is stored
  const oldIds = db.prepare("SELECT 1 FROM main.sqlite_master WHERE name = 'person_legacy_ids'").get() ? db.prepare('SELECT legacy_id FROM main.person_legacy_ids WHERE person_id = ?') : null;
  for (const id of hidden) {
    const p = db.prepare('SELECT slug, full_name FROM main.persons WHERE id = ?').get(id) as { slug: string | null; full_name: string | null };
    const own = [id, p.slug, ...(oldIds?.all(id).map((r) => String(r.legacy_id)) ?? [])].filter((x): x is string => Boolean(x));
    pages.add(`b-${branchSlug(id)}`);
    for (const name of own) {
      known.set(name, id);
      pages.add(name);
      if (name === id || !/^(\p{L}+|\d+)$/u.test(name)) calls.add(name);
      else words.add(name);
    }
    const folded = foldName(p.full_name ?? '');
    if (p.full_name && folded.includes(' ')) {
      calls.add(p.full_name); // also as it is written, so that folding never finds less
      known.set(p.full_name, id);
      fullNames.set(folded, p.full_name);
    }
  }
  const calledNames = nameFinder(fullNames.keys());
  for (const id of noYear) {
    const { slug, full_name: fullName } = db.prepare('SELECT slug, full_name FROM main.persons WHERE id = ?').get(id) as { slug: string | null; full_name: string | null };
    if (fullName && !known.has(fullName)) known.set(fullName, id);
    const folded = foldName(fullName ?? '');
    if (fullName && folded.includes(' ') && !fullNames.has(folded)) fullNames.set(folded, fullName);
    for (const name of [id, slug, ...(oldIds?.all(id).map((r) => String(r.legacy_id)) ?? [])]) {
      if (!name) continue;
      known.set(name, id);
      if (YEAR.test(name)) pages.add(name);
    }
  }
  const concernedNames = nameFinder(fullNames.keys());
  const kindsOf = new Map<string, Set<string>>();
  for (const [id, kind] of kinds) kindsOf.set(id, (kindsOf.get(id) ?? new Set()).add(kind));
  // An id that holds a restricted year gets a new one everywhere. The person keeps their page.
  const newIds = new Map<string, string>();
  const telling = new Set([...noYear].filter((id) => YEAR.test(id)));
  // So does an id, page name or old id of a relative that holds that of a living person, for example eva_brook-son or
  // eva-brook-son. Numbers name nobody, and a namesake's address may hold their own name.
  const wordsOf = (name: unknown) => decoded(String(name ?? '')).normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const naming = new Set<string>();
  const nameOf = db.prepare(`SELECT ${['slug', 'full_name', 'given_name', 'surname', 'maiden_surname'].filter((c) => personColumns.includes(c)).join(', ')} FROM main.persons WHERE id = ?`);
  for (const id of everyLiving) {
    if (id.length >= 5 && !/^\p{L}{0,2}\d+$/u.test(id)) naming.add(wordsOf(id).join('-'));
    const p = nameOf.get(id)!;
    const surnames = [p.surname, p.maiden_surname].filter(Boolean);
    for (const name of [p.slug, p.full_name, ...(p.given_name ? surnames.flatMap((surname) => [`${p.given_name} ${surname}`, `${surname} ${p.given_name}`]) : [])]) {
      const parts = wordsOf(name); // one word without a year is too common
      if (parts.length > 1 || YEAR.test(parts[0] ?? '')) naming.add(parts.join('-'));
    }
  }
  naming.delete('');
  // By first word: one pattern of thousands of names is slow. A name that ends in a year may be followed by letters.
  const byFirst = new Map<string, string[][]>();
  for (const parts of [...naming].map((name) => name.split('-'))) byFirst.set(parts[0], [...(byFirst.get(parts[0]) ?? []), parts]);
  const singles = [...naming].filter((name) => !name.includes('-') && /\p{Nd}$/u.test(name));
  const same = (word: string | undefined, part: string, last: boolean) => word === part || Boolean(last && word && /\p{Nd}$/u.test(part) && word.startsWith(part) && !/^\p{Nd}/u.test(word.slice(part.length)));
  const exposes = (name: unknown, ownName: unknown) => {
    const found = wordsOf(name);
    let own: Set<string> | undefined;
    return found.some((word, i) => [...(byFirst.get(word) ?? []), ...singles.filter((single) => word.startsWith(single)).map((single) => [single])]
      .some((parts) => parts.every((part, j) => same(found[i + j], part, j === parts.length - 1)) && !parts.every((part) => (own ??= new Set(wordsOf(ownName))).has(part))));
  };
  const exposing = new Set<string>(); // ids, page names and old ids
  const inUse = new Set<string>(); // the others, already judged with their owner's name
  if (naming.size) {
    for (const r of db.prepare(`SELECT id, slug, full_name FROM main.persons${oldIds ? ' UNION ALL SELECT l.person_id, l.legacy_id, p.full_name FROM main.person_legacy_ids l JOIN main.persons p ON p.id = l.person_id' : ''}`).all()) {
      if (hidden.has(String(r.id))) continue;
      for (const name of [r.id, r.slug]) if (name) (exposes(name, r.full_name) ? exposing : inUse).add(String(name));
      if (exposing.has(String(r.id))) telling.add(String(r.id));
    }
  }
  // Old maps, trees and texts also hold addresses that nobody has any more.
  const givesAway = (name: unknown, ownName?: unknown) => {
    const keys = [String(name ?? ''), decoded(String(name ?? ''))];
    return keys.some((key) => exposing.has(key)) || (!keys.some((key) => inUse.has(key)) && exposes(name, ownName));
  };
  db.function('exposes_living', { deterministic: true }, (name) => (givesAway(lastPart(name)) ? 1 : 0));
  if (telling.size) {
    const key = addressKey(source);
    for (const id of telling) newIds.set(id, 'person-' + createHmac('sha256', key).update(id).digest('hex').slice(0, 24));
  }
  db.function('with_new_ids', { deterministic: true }, replacer(newIds) as (text: unknown) => string);
  const everyone = new Set<string>();
  const plainId = (name: unknown) => String(name ?? '').replace(/^@|@$/g, '');
  for (const r of db.prepare(`SELECT id, slug FROM main.persons${oldIds ? ' UNION ALL SELECT legacy_id, NULL FROM main.person_legacy_ids' : ''}`).all()) {
    for (const name of [r.id, r.slug]) if (name) everyone.add(plainId(name));
  }
  const concerned = known.size ? new RegExp(`(?<![\\p{L}\\p{N}_-])(?:${oneOf([...known].filter(([name, id]) => (hidden.has(id) || noYear.has(id)) && !words.has(name)).map(([name]) => name))})(?![\\p{L}\\p{N}_-])`, 'u') : null;
  const namedRecords = new Set<string>();
  const idOf = (name: unknown) => known.get(String(name ?? '')) ?? known.get(String(name ?? '').replace(/^@|@$/g, ''));
  const who: Who = {
    label: (name) => labelFor(idOf(name)!),
    is: (name) => { const id = idOf(name); return id === undefined ? undefined : alias.get(id); },
    kinds: (name) => { const id = idOf(name); return id === undefined || hidden.has(id) ? undefined : kindsOf.get(id); },
    noYear: (name) => { const id = idOf(name); return id !== undefined && noYear.has(id) && YEAR.test(String(name)); },
    exposes: givesAway,
    nameOf: (id) => nameOf.get(String(id ?? ''))?.full_name,
    stored: (name) => (known.has(String(name)) ? name : fullNames.get(foldName(String(name))) ?? name),
    record: (id) => namedRecords.has(String(id)),
    tells: (value) => [...textsIn(value)].some(callsThem),
    concerns: (value) => [...textsIn(value)].some((text) => Boolean(concerned?.test(text)) || concernedNames(foldName(text))),
    isOther: (name) => { const key = plainId(name); return key !== '' && everyone.has(key) && idOf(name) === undefined; },
  };
  db.function('without_facts', (extra, id) => withoutFacts(extra, id, who) as string);
  let policy: Record<string, unknown> = {};
  let presumedYears = 100;
  try {
    const project = JSON.parse(String(db.prepare("SELECT value FROM main._meta WHERE key = 'project_json'").get()?.value ?? '{}'));
    policy = project.url_policy ?? {};
    presumedYears = Number(project.living_policy?.presumed_dead_after_years) || 100;
  } catch { /* the defaults */ }
  const toPeople = [policy.ancestor_prefix, policy.relative_prefix, '/osoba/', '/pribuzny/', '/personne/', '/parent/', '/person/', '/relative/'].filter((p): p is string => typeof p === 'string' && p.length > 1);
  const toFamily = [...toPeople, policy.line_prefix, '/rod/', '/lignee/', '/lineage/'].filter((p): p is string => typeof p === 'string' && p.length > 1); // a branch can have pages of its people
  const called = calls.size ? new RegExp(`(?<![\\p{L}\\p{N}_-])(?:${[...calls].map(escape).join('|')})(?![\\p{L}\\p{N}_-])`, 'u') : null;
  const callsThem = (text: string) => Boolean(called?.test(text)) || calledNames(foldName(text));
  db.function('names_hidden', { deterministic: true }, (text) => (typeof text === 'string' && callsThem(text) ? 1 : 0));
  // The decoded values of a JSON field: in its text, the "n" of an escaped line break would join the name after it.
  const callsIn = (value: unknown): boolean => (typeof value === 'string' ? callsThem(value)
    : value !== null && typeof value === 'object' && Object.values(value).some(callsIn));
  db.function('names_hidden_in', { deterministic: true }, (json) => (callsIn(JSON.parse(String(json || '[]'))) ? 1 : 0));
  // [text](/person/page-name/) becomes its text. No "[" inside, or a list in a JSON field would lose its bracket.
  db.function('without_links', { deterministic: true }, (text) => (typeof text !== 'string' ? text : text.replace(/\[([^[\]]*)\]\(([^)\s]*)\)/g, (all, label, url) => {
    const page = lastPart(url);
    return pages.has(page) && (!words.has(page) || toPeople.some((prefix) => url.includes(prefix))) || (toFamily.some((prefix) => url.includes(prefix)) && givesAway(page)) ? label : all;
  })));
  db.function('without_routes', (text) => withoutRoutes(text, hidden, noYear, who) as string);

  db.function('without_drawn_names', { deterministic: true }, (text) => withoutDrawnNames(text, hidden, labelFor) as string);
  db.exec(`CREATE TEMP TABLE hidden_person(id TEXT PRIMARY KEY, alias TEXT NOT NULL, label TEXT NOT NULL, living INTEGER NOT NULL) WITHOUT ROWID;
    CREATE TEMP TABLE renamed_person(id TEXT PRIMARY KEY, dated INTEGER NOT NULL) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_kind(id TEXT, kind TEXT, PRIMARY KEY (id, kind)) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_event(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_record(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_item(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_organization(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_address(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_place(id TEXT PRIMARY KEY) WITHOUT ROWID;`);
  const addPerson = db.prepare('INSERT INTO hidden_person VALUES (?, ?, ?, ?)');
  for (const [id, madeUp] of alias) addPerson.run(id, madeUp, labelFor(id), living.has(id) ? 1 : 0);
  const addRenamed = db.prepare('INSERT INTO renamed_person VALUES (?, ?)');
  for (const id of newIds.keys()) addRenamed.run(id, noYear.has(id) ? 1 : 0);
  const addKind = db.prepare('INSERT INTO hidden_kind VALUES (?, ?)');
  for (const pair of kinds) addKind.run(...pair);

  const has = (table: string) => columns(table).length > 0;
  if (has('event_participants')) {
    db.exec(`INSERT OR IGNORE INTO hidden_event SELECT ep.event_id FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id JOIN main.events e ON e.id = ep.event_id
        WHERE ${isSubject('ep', 'e')} AND NOT EXISTS (SELECT 1 FROM main.event_participants o WHERE o.event_id = ep.event_id
          AND ${isSubject('o', 'e')} AND o.person_id NOT IN (SELECT id FROM hidden_person));
      INSERT OR IGNORE INTO hidden_event SELECT ep.event_id FROM hidden_kind k JOIN main.event_participants ep ON ep.person_id = k.id
        JOIN main.events e ON e.id = ep.event_id WHERE ${isSubject('ep', 'e')} AND e.kind = k.kind;`);
  }
  if (has('person_records')) db.exec('INSERT OR IGNORE INTO hidden_record SELECT pr.record_id FROM main.person_records pr JOIN hidden_person h ON h.id = pr.person_id');
  if (has('event_evidence')) db.exec('INSERT OR IGNORE INTO hidden_record SELECT ee.record_id FROM main.event_evidence ee JOIN hidden_event h ON h.id = ee.event_id WHERE ee.record_id IS NOT NULL');
  // The record of a hidden kind can also be cited for the parents or linked by hand, without an event of its own.
  if (kinds.length && has('person_records') && has('relationship_evidence') && has('event_evidence') && columns('records').includes('kind')) {
    db.exec(`INSERT OR IGNORE INTO hidden_record SELECT r.id FROM hidden_kind k JOIN (
        SELECT person_id, record_id FROM main.person_records UNION
        SELECT rel.to_person_id, re.record_id FROM main.relationship_evidence re JOIN main.relationships rel ON rel.id = re.relationship_id WHERE rel.kind = 'parent_child'
      ) l ON l.person_id = k.id JOIN main.records r ON r.id = l.record_id AND r.kind = k.kind
      WHERE NOT EXISTS (SELECT 1 FROM main.event_evidence ee JOIN main.events e ON e.id = ee.event_id JOIN main.event_participants ep ON ep.event_id = e.id
        WHERE ee.record_id = r.id AND ep.person_id <> k.id AND ${isSubject('ep', 'e')} AND e.kind IN (SELECT kind FROM hidden_kind WHERE id = k.id))`);
  }
  // An event of theirs that only a hidden record proves, such as the residence in a death certificate, has its date.
  if (kinds.length && has('event_participants') && has('event_evidence')) {
    db.exec(`INSERT OR IGNORE INTO hidden_event SELECT e.id FROM hidden_kind k JOIN main.event_participants ep ON ep.person_id = k.id JOIN main.events e ON e.id = ep.event_id
      WHERE ${isSubject('ep', 'e')} AND EXISTS (SELECT 1 FROM main.event_evidence ee WHERE ee.event_id = e.id)
        AND NOT EXISTS (SELECT 1 FROM main.event_evidence ee WHERE ee.event_id = e.id AND coalesce(ee.record_id, '') NOT IN (SELECT id FROM hidden_record))`);
  }
  if (has('research_item_persons')) db.exec('INSERT OR IGNORE INTO hidden_item SELECT rp.item_id FROM main.research_item_persons rp JOIN hidden_person h ON h.id = rp.person_id');

  // Someone's notes go when they give the year of anything restricted about them.
  db.exec('CREATE TEMP TABLE quiet_person(id TEXT PRIMARY KEY) WITHOUT ROWID;');
  if (kinds.length && personColumns.includes('notes') && has('person_computed') && has('event_participants')) {
    db.exec(`INSERT OR IGNORE INTO quiet_person SELECT p.id FROM main.persons p JOIN (
        SELECT k.id, pc.birth_year AS year FROM hidden_kind k JOIN main.person_computed pc ON pc.person_id = k.id WHERE k.kind = 'birth'
        UNION SELECT k.id, pc.birth_year_end FROM hidden_kind k JOIN main.person_computed pc ON pc.person_id = k.id WHERE k.kind = 'birth'
        UNION SELECT k.id, pc.death_year FROM hidden_kind k JOIN main.person_computed pc ON pc.person_id = k.id WHERE k.kind = 'death'
        UNION SELECT k.id, pc.death_year_end FROM hidden_kind k JOIN main.person_computed pc ON pc.person_id = k.id WHERE k.kind = 'death'
        UNION SELECT k.id, e.year FROM hidden_kind k JOIN main.event_participants ep ON ep.person_id = k.id JOIN hidden_event h ON h.id = ep.event_id JOIN main.events e ON e.id = h.id
        UNION SELECT k.id, e.year_end FROM hidden_kind k JOIN main.event_participants ep ON ep.person_id = k.id JOIN hidden_event h ON h.id = ep.event_id JOIN main.events e ON e.id = h.id
      ) y ON y.id = p.id WHERE y.year IS NOT NULL AND instr(p.notes, y.year) > 0`);
  }

  // A record that is private anyway stays as such, without its text: it is what keeps the events of others private.
  db.exec('CREATE TEMP TABLE blank_record(id TEXT PRIMARY KEY) WITHOUT ROWID;');
  if (columns('records').includes('private')) {
    db.exec(`INSERT INTO blank_record SELECT r.id FROM main.records r JOIN hidden_record h ON h.id = r.id WHERE r.private <> 0;
      DELETE FROM hidden_record WHERE id IN (SELECT id FROM blank_record);`);
  }
  db.exec('CREATE TEMP TABLE named_record(id TEXT PRIMARY KEY) WITHOUT ROWID; INSERT INTO named_record SELECT id FROM hidden_record UNION SELECT id FROM blank_record; CREATE TEMP TABLE hidden_media AS SELECT id FROM named_record;');
  for (const r of db.prepare('SELECT id FROM named_record').all()) namedRecords.add(String(r.id));
  // The time windows of undated relatives are worked out from the person's years, and so on through undated people.
  db.exec('CREATE TEMP TABLE near_person(id TEXT PRIMARY KEY) WITHOUT ROWID;');
  if (has('relationships') && has('person_computed')) {
    db.exec(`WITH RECURSIVE near(id, onward) AS (
        SELECT id, 1 FROM hidden_person UNION SELECT id, 1 FROM hidden_kind
        ${has('event_participants') ? `UNION SELECT ep.person_id, pc.birth_year IS NULL FROM main.event_participants ep JOIN hidden_event h ON h.id = ep.event_id JOIN main.person_computed pc ON pc.person_id = ep.person_id` : ''}
        UNION SELECT pc.person_id, pc.birth_year IS NULL FROM near JOIN (SELECT from_person_id a, to_person_id b FROM main.relationships UNION ALL SELECT to_person_id, from_person_id FROM main.relationships) r
          ON r.a = near.id JOIN main.person_computed pc ON pc.person_id = r.b WHERE near.onward
      ) INSERT OR IGNORE INTO near_person SELECT id FROM near`);
  }
  if (has('document_persons')) db.exec('INSERT INTO hidden_media SELECT d.document_id FROM main.document_persons d JOIN hidden_person h ON h.id = d.person_id');
  // An event of nobody the site shows.
  const gone = `(e.id IN (SELECT id FROM hidden_event) OR EXISTS (SELECT 1 FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id WHERE ep.event_id = e.id)
    AND NOT EXISTS (SELECT 1 FROM main.event_participants ep WHERE ep.event_id = e.id AND ep.person_id NOT IN (SELECT id FROM hidden_person)))`;
  // An organisation known only through the person goes too: its page would say that someone was left out.
  if (has('organizations') && columns('events').includes('organization_id') && has('event_participants')) {
    const sources = "json_each(CASE WHEN json_valid(o.sources_json) THEN o.sources_json ELSE '[]' END) j";
    db.exec(`INSERT INTO hidden_organization SELECT o.id FROM main.organizations o
      WHERE (EXISTS (SELECT 1 FROM main.events e WHERE e.organization_id = o.id AND ${gone}) OR EXISTS (SELECT 1 FROM ${sources} WHERE j.value IN (SELECT id FROM named_record)))
        AND NOT EXISTS (SELECT 1 FROM main.events e WHERE e.organization_id = o.id AND e.status <> 'superseded' AND NOT ${gone})
        AND NOT EXISTS (SELECT 1 FROM ${sources} WHERE j.value NOT IN (SELECT id FROM named_record))`);
  }

  // So does a house or place known only through living people: it is likely where they live now.
  if (everyLiving.length && has('addresses') && has('address_events') && has('event_participants') && columns('events').includes('address_id')) {
    const seats = columns('organizations').includes('seat_address_id');
    const at = '(e.address_id = a.id OR e.id IN (SELECT event_id FROM main.address_events WHERE address_id = a.id))';
    db.exec(`INSERT INTO hidden_address SELECT a.id FROM main.addresses a
      WHERE (EXISTS (SELECT 1 FROM main.events e WHERE ${at} AND ${gone})${seats ? ' OR EXISTS (SELECT 1 FROM main.organizations o WHERE o.seat_address_id = a.id AND o.id IN (SELECT id FROM hidden_organization))' : ''})
        AND NOT EXISTS (SELECT 1 FROM main.events e WHERE ${at} AND e.status <> 'superseded' AND NOT ${gone})
        ${seats ? 'AND NOT EXISTS (SELECT 1 FROM main.organizations o WHERE o.seat_address_id = a.id AND o.id NOT IN (SELECT id FROM hidden_organization))' : ''}`);
  }
  if (everyLiving.length && has('places') && has('addresses') && has('event_participants') && has('person_computed') && columns('events').includes('place_id')) {
    // `direct`: who or what is at a place. `up`: from a place to the one above it and to its parish seat, in circles too.
    // A place goes when hidden people lead to it, and nothing that stays is there or refers to it.
    db.exec(`WITH RECURSIVE direct(place, hidden) AS (
        SELECT birth_place_id, person_id IN (SELECT id FROM hidden_person) FROM main.person_computed UNION SELECT death_place_id, person_id IN (SELECT id FROM hidden_person) FROM main.person_computed
        UNION SELECT e.place_id, ${gone} FROM main.events e WHERE e.status <> 'superseded' OR ${gone}
        UNION SELECT place_id, id IN (SELECT id FROM hidden_address) FROM main.addresses
        ${columns('organizations').includes('seat_place_id') ? 'UNION SELECT seat_place_id, id IN (SELECT id FROM hidden_organization) FROM main.organizations' : ''}),
      up(place, above) AS (SELECT id, parent_place_id FROM main.places
        ${has('place_jurisdictions') ? 'UNION SELECT place_id, seat_place_id FROM main.place_jurisdictions' : ''}),
      reached(id) AS (SELECT place FROM direct WHERE hidden AND place IS NOT NULL
        UNION SELECT up.above FROM reached JOIN up ON up.place = reached.id WHERE up.above IS NOT NULL),
      stays(id) AS (SELECT place FROM direct WHERE NOT hidden AND place IS NOT NULL
        UNION SELECT id FROM main.places WHERE id NOT IN (SELECT id FROM reached)
        UNION SELECT up.above FROM stays JOIN up ON up.place = stays.id WHERE up.above IS NOT NULL)
      INSERT INTO hidden_place SELECT id FROM main.places WHERE id IN (SELECT id FROM reached) AND id NOT IN (SELECT id FROM stays)`);
  }

  // The sync places living people of a lineage at an estimate. A drawing from an older sync gives their year away.
  const outdated = has('derived_branch_members') ? `t.line_slug IN (SELECT m.line_slug FROM main.derived_branch_members m JOIN hidden_person h ON h.id = m.person_id
    WHERE h.living AND m.year IS NOT NULL AND NOT m.estimated)` : '0';

  const isHidden = (column: string) => `t.${column} IN (SELECT id FROM hidden_person)`;
  const label = (column: string) => `(SELECT label FROM hidden_person WHERE id = t.${column})`;
  const id = (column: string) => `coalesce((SELECT alias FROM hidden_person WHERE id = t.${column}), t.${column})`;
  const blank = (condition: string, value = 'NULL') => (column: string) => `CASE WHEN ${condition} THEN ${value} ELSE t.${column} END`;
  const noKind = (kind: string) => blank(`${isHidden('person_id')} OR (t.person_id, '${kind}') IN (SELECT id, kind FROM hidden_kind)`);
  const lists = (column: string, table: string) => `EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(t.${column}) THEN t.${column} ELSE '[]' END) j WHERE j.value IN (SELECT id FROM ${table}))`;
  const text = (column: string) => `without_ids(t.${column})`;
  const routes = (column: string) => `without_ids(without_routes(t.${column}))`;

  // For each table: what its columns turn into, and which rows stay. A column that is not named keeps its value.
  type Rule = { set?: Record<string, (column: string) => string>; others?: (column: string) => string; keep?: string };
  const ofPerson = isHidden('id');
  const sharedEvent = 'EXISTS (SELECT 1 FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id WHERE ep.event_id = t.id)';
  // A proof quotes dates, so it goes when anything of either person is restricted.
  const eitherEnd = `(${isHidden('from_person_id')} OR ${isHidden('to_person_id')} OR t.from_person_id IN (SELECT id FROM hidden_kind) OR t.to_person_id IN (SELECT id FROM hidden_kind))`;
  const livingRelative = has('relationships') ? `EXISTS (SELECT 1 FROM main.relationships r JOIN main.person_computed o ON o.person_id IN (r.from_person_id, r.to_person_id) AND o.person_id <> t.person_id
    WHERE t.person_id IN (r.from_person_id, r.to_person_id) AND o.is_living)` : '0';
  const cutoff = new Date().getFullYear() - presumedYears;
  const blankRecord = 't.id IN (SELECT id FROM blank_record)';
  const noBirth = "(t.person_id, 'birth') IN (SELECT id, kind FROM hidden_kind)";
  // An event with no evidence to begin with stays public. If it had evidence, check what
  // survives in the filtered view before the last citation can disappear from the copy.
  const withheldAge = has('event_evidence') && columns('records').includes('private') && columns('events').includes('extra_json')
    ? `t.age_text IS NOT NULL AND t.role='principal' AND EXISTS (
        SELECT 1 FROM main.events e JOIN main.persons p ON p.id=t.person_id
        WHERE e.id=t.event_id AND ${DEATH_AGE_NEEDS_PUBLIC_EVIDENCE_SQL}
          AND EXISTS (SELECT 1 FROM main.event_evidence ee WHERE ee.event_id=e.id)
          AND NOT EXISTS (SELECT 1 FROM temp.event_evidence ee LEFT JOIN main.records r ON r.id=ee.record_id
            WHERE ee.event_id=e.id AND (ee.record_id IS NULL OR coalesce(r.private, 0)=0))
      )` : '0';
  const rules: Record<string, Rule> = {
    _meta: { set: { value: (c) => `CASE WHEN t.key = 'project_json' THEN ${routes(c)} ELSE t.${c} END` } },
    // `others`: a new column of this table is blank for a marked person until someone decides otherwise.
    persons: { set: { id, given_name: blank(ofPerson, label('id')), full_name: blank(ofPerson, label('id')), surname: blank(ofPerson, "''"), sex: blank(ofPerson, "'U'"),
      notes: (c) => `CASE WHEN ${ofPerson} OR t.id IN (SELECT id FROM quiet_person) THEN '' ELSE t.${c} END`, name_variants_json: blank(ofPerson, "'[]'"), external_ids_json: blank(ofPerson, "'{}'"), extra_json: (c) => `CASE WHEN ${ofPerson} THEN '{}' ELSE without_facts(t.${c}, t.id) END`,
      slug: blank(`${ofPerson} OR (t.id IN (SELECT id FROM hidden_kind UNION SELECT id FROM renamed_person WHERE dated) AND t.slug GLOB '*[0-9][0-9][0-9][0-9]*') OR exposes_living(t.slug)`), privacy: (c) => `t.${c}` }, others: blank(ofPerson) },
    person_computed: { set: { person_id: id, ...Object.fromEntries(['in_main_component', 'is_direct_ancestor', 'primary_kekule', 'all_kekules_json', 'blood_relation', 'is_blood']
      .map((c) => [c, (column: string) => `t.${column}`])),
      // 0 for every private placeholder, so nobody can tell living people from deceased ones.
      // Someone with a restricted death counts as living as long as their birth allows it, like anyone without a known death.
      is_living: (c) => `CASE WHEN ${isHidden('person_id')} THEN (SELECT living FROM hidden_person WHERE id = t.person_id) WHEN (t.person_id, 'death') IN (SELECT id, kind FROM hidden_kind) AND (coalesce(t.birth_year, t.est_birth_max, 0) > ${cutoff}
        OR t.birth_precision = 'after' OR (t.birth_precision = 'range' AND (t.birth_year_end IS NULL OR t.birth_year_end > ${cutoff}))
        OR (t.birth_precision = 'approx' AND t.birth_year + 10 > ${cutoff})
        OR (coalesce(t.birth_year, t.est_birth_max) IS NULL AND ${livingRelative})) THEN 1 ELSE t.${c} END`,
      reader_facts_json: blank(`${isHidden('person_id')} OR t.person_id IN (SELECT id FROM hidden_kind)`, "'{}'"),
      derived_status: blank(isHidden('person_id'), "'unk'"), has_conflict: blank(isHidden('person_id'), '0'),
      ...Object.fromEntries(['birth_year', 'birth_year_end', 'birth_precision', 'birth_date', 'birth_place_id', 'birth_place_derived'].map((c) => [c, noKind('birth')])),
      ...Object.fromEntries(['death_year', 'death_year_end', 'death_precision', 'death_date', 'death_place_id', 'death_place_derived'].map((c) => [c, noKind('death')])),
      ...Object.fromEntries(['est_birth_min', 'est_birth_max', 'est_death_min', 'est_death_max'].map((c) => [c, blank('t.person_id IN (SELECT id FROM near_person)')])),
      profile_url: blank(`${isHidden('person_id')} OR t.person_id IN (SELECT id FROM hidden_kind UNION SELECT id FROM renamed_person) OR exposes_living(t.profile_url)`) },
      others: blank(isHidden('person_id')) },
    person_legacy_ids: { keep: `NOT ${isHidden('person_id')} AND NOT (t.person_id IN (SELECT id FROM hidden_kind UNION SELECT id FROM renamed_person WHERE dated) AND t.legacy_id GLOB '*[0-9][0-9][0-9][0-9]*') AND NOT exposes_living(t.legacy_id)` },
    relationships: { set: { from_person_id: id, to_person_id: id, proof_json: blank(eitherEnd), notes: blank(eitherEnd) } },
    relationship_evidence: { set: { note: blank(`coalesce(t.record_id, '') IN (SELECT id FROM blank_record) OR t.relationship_id IN (SELECT r.id FROM main.relationships r WHERE r.from_person_id IN (SELECT id FROM hidden_kind) OR r.to_person_id IN (SELECT id FROM hidden_kind))`) }, keep: `t.relationship_id NOT IN (SELECT r.id FROM main.relationships r WHERE r.from_person_id IN (SELECT id FROM hidden_person)
      OR r.to_person_id IN (SELECT id FROM hidden_person)) AND coalesce(t.record_id, '') NOT IN (SELECT id FROM hidden_record)` },
    events: { set: Object.fromEntries(['detail', 'conflict_note', 'occupation', 'orig_date', 'organization_role'].map((c) => [c, blank(sharedEvent)]).concat([['extra_json', blank(sharedEvent, "'{}'")]])),
      keep: 't.id NOT IN (SELECT id FROM hidden_event)' },
    // An age at another event gives the year of a restricted birth away.
    event_participants: { set: { age_text: blank(`${noBirth} OR ${withheldAge}`), recorded_json: blank(`${noBirth} OR t.event_id IN (SELECT ep.event_id FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id)`, "'{}'") },
      keep: `NOT ${isHidden('person_id')} AND t.event_id NOT IN (SELECT id FROM hidden_event)` },
    event_evidence: { set: { note: blank("coalesce(t.record_id, '') IN (SELECT id FROM blank_record)") }, keep: "t.event_id NOT IN (SELECT id FROM hidden_event) AND coalesce(t.record_id, '') NOT IN (SELECT id FROM hidden_record)" },
    records: { set: { id: (c) => `t.${c}`, private: (c) => `t.${c}`, volume_id: (c) => `t.${c}`, kind: (c) => `t.${c}`, title: blank(blankRecord, "''"), summary: blank(blankRecord, "''"), extra_json: blank(blankRecord, "'{}'"),
      source_file: (c) => `t.${c}`, record_private: (c) => `t.${c}` }, others: blank(blankRecord), keep: 't.id NOT IN (SELECT id FROM hidden_record)' },
    person_records: { keep: `NOT ${isHidden('person_id')} AND t.record_id NOT IN (SELECT id FROM hidden_record)` },
    // A step to a hidden person claims nothing. Whether it is a weak one still counts for the people behind it.
    parent_steps: { set: { child_id: id, parent_id: id, step: (c) => `CASE WHEN NOT (${isHidden('child_id')} OR ${isHidden('parent_id')}) THEN t.${c} WHEN t.${c} IN ('doc', 'known') THEN 'hidden' ELSE 'hidden-weak' END` } },
    line_ends: { set: { person_id: (c) => `t.${c}`, missing: (c) => `t.${c}` }, others: noKind('birth'), keep: `NOT ${isHidden('person_id')}` },
    address_events: { keep: 't.event_id NOT IN (SELECT id FROM hidden_event) AND t.address_id NOT IN (SELECT id FROM hidden_address)' },
    addresses: { keep: 't.id NOT IN (SELECT id FROM hidden_address)' },
    places: { keep: 't.id NOT IN (SELECT id FROM hidden_place)' },
    place_jurisdictions: { keep: 't.place_id NOT IN (SELECT id FROM hidden_place)' },
    branches: { set: { founder_ids_json: text, extra_json: routes } },
    derived_branches: { set: { slug: text, root_person_id: id, attach_person_id: id, name: blank(isHidden('root_person_id'), label('root_person_id')), auto_slug: text, parent_slug: text, married_in_json: text, entry_id: id,
      year_from: blank(outdated), year_to: blank(outdated) } },
    derived_branch_members: { set: { person_id: id, parent_id: id, branch_slug: text, year: blank('t.person_id IN (SELECT id FROM hidden_person WHERE living)') } }, // the sync stores an estimated year for a restricted person
    branch_drawings: { set: { data_json: (c) => `without_ids(without_drawn_names(t.${c}))` }, keep: `NOT ${outdated}` },
    organizations: { keep: 't.id NOT IN (SELECT id FROM hidden_organization)' },
    organization_names: { keep: 't.organization_id NOT IN (SELECT id FROM hidden_organization)' },
    organization_identifiers: { keep: 't.organization_id NOT IN (SELECT id FROM hidden_organization)' },
    research_items: { keep: 't.id NOT IN (SELECT id FROM hidden_item)' },
    research_item_persons: { keep: 't.item_id NOT IN (SELECT id FROM hidden_item)' },
    research_events: { keep: `NOT ${lists('item_ids_json', 'hidden_item')}` },
    // The log page also shows its id, the volume, the scans, the result, and the collection and pages of a coverage item.
    search_log: { keep: `NOT names_hidden(t.text)${['id', 'volume_id', 'scans', 'result'].filter((c) => columns('search_log').includes(c)).map((c) => ` AND NOT names_hidden(t.${c})`).join('')}${columns('search_log').includes('coverage_json') ? ' AND NOT names_hidden_in(t.coverage_json)' : ''}${has('volumes') ? ' AND NOT coalesce((SELECT names_hidden(v.title) FROM main.volumes v WHERE v.id = t.volume_id), 0)' : ''} AND NOT ${lists('person_ids_json', 'hidden_person')} AND NOT ${lists('record_ids_json', 'named_record')}
      AND t.id NOT IN (SELECT s.log_id FROM main.search_log_persons s JOIN hidden_person h ON h.id = s.person_id)` },
    search_log_persons: { keep: 't.log_id NOT IN (SELECT s.log_id FROM main.search_log_persons s JOIN hidden_person h ON h.id = s.person_id)' },
    documents: { keep: `NOT ${lists('person_ids_json', 'hidden_person')}` },
    document_persons: { keep: 't.document_id NOT IN (SELECT d.document_id FROM main.document_persons d JOIN hidden_person h ON h.id = d.person_id)' },
  };
  return Object.entries(rules).flatMap(([table, rule]) => {
    const found = columns(table);
    if (!found.length) return [];
    // A column that must not be empty gets its own default where the rule blanks it, so a JSON field stays readable.
    const required = new Map(db.prepare(`SELECT name, type, dflt_value AS preset FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE "notnull" = 1`).all()
      .map((r) => [String(r.name), r.preset != null ? String(r.preset) : /INT|REAL/.test(String(r.type)) ? '0' : /_json$/.test(String(r.name)) ? "'{}'" : "''"]));
    const value = (c: string) => (rule.set?.[c] ?? rule.others ?? ((x: string) => `t.${x}`))(c);
    const select = found.map((c) => `${required.has(c) ? `coalesce(${value(c)}, ${required.get(c)})` : value(c)} AS "${c}"`);
    db.exec(`CREATE TEMP VIEW ${table} AS SELECT ${select.join(', ')} FROM main.${table} t${rule.keep ? ` WHERE ${rule.keep}` : ''}`);
    // A calculated column can't be written; it follows from the others.
    const own = db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE hidden = 0`).all().map((r) => `"${r.name}"`);
    return [{ table, columns: own.join(', ') }];
  });
}
