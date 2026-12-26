/** A person's own restriction (`privacy`, `restricted_events`) wins over every setting of the site.
 *
 *  When someone is marked, `withDb` answers from a copy of the database that holds only what is left, so all queries
 *  of the site are covered, also those written later. The copy is made once after each change of the data. Filtering on
 *  every query instead was far too slow for the fan and the family tree. Without a mark the database itself is read.
 *
 *  The person stays as a position in the tree: a neutral label under a made-up id, because real ids can hold names.
 *  Records that name them are left out like in the books (core/publication_privacy.py, core/book_model.py).
 *  Not covered here: the search index, which the sync filters (visitor_fts in core/db.py), and free text by others. */
import { randomBytes } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';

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

/** The person whose event it is. A parent, godparent or witness only takes part in it. */
const isSubject = (ep: string, e: string) => `(${ep}.role IN ('principal', 'bride', 'groom', 'resident') OR (${ep}.role = 'spouse' AND ${e}.kind IN ('marriage', 'banns', 'divorce')))`;
const EVENTS_OF: Record<string, string[]> = { birth: ['birth', 'baptism'], baptism: ['birth', 'baptism'], death: ['death', 'burial', 'succession'], burial: ['death', 'burial', 'succession'] };

/** `restricted_events` of a person, or null when the field can't be read. */
function restrictedKinds(extra: unknown): string[] | null {
  try {
    const kinds = JSON.parse(String(extra)).restricted_events ?? [];
    return Array.isArray(kinds) ? [...new Set(kinds.flatMap((k) => EVENTS_OF[String(k)] ?? [String(k)]))] : null;
  } catch {
    return null;
  }
}

/** A page name often holds the year of birth. */
const YEAR = /\d{4}/;

/** The page name of a derived branch without its "b-", as auto_slug in core/branches.py makes it. */
const branchSlug = (id: string) => id.normalize('NFKD').replace(/[^\x00-\x7f]/g, '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'x';

/** Old addresses hold the page names people had: drop those of marked people from a branch's `person_map` and from
 *  `branch_redirects.persons` of the project, both {address: person id}. */
function withoutRoutes(raw: unknown, hidden: Set<string>, noYear: Set<string>): unknown {
  if (typeof raw !== 'string') return raw;
  let data: any;
  try { data = JSON.parse(raw); } catch { return '{}'; }
  for (const map of [data?.person_map, data?.branch_redirects?.persons]) {
    if (map && typeof map === 'object') for (const [address, id] of Object.entries(map)) if (hidden.has(String(id)) || (noYear.has(String(id)) && YEAR.test(address))) delete map[address];
  }
  return JSON.stringify(data);
}

/** A branch drawing holds the names beside its dots as finished text: [person, group, x, y, anchor, text, …]. */
function withoutDrawnNames(raw: unknown, hidden: Set<string>, label: string): unknown {
  if (typeof raw !== 'string') return raw;
  let data: any;
  try { data = JSON.parse(raw); } catch { return '{}'; }
  for (const drawing of [data?.wide, data?.narrow, ...(data?.trees ?? []), ...(data?.clusters ?? [])]) {
    for (const name of drawing?.names ?? []) if (hidden.has(String(name[0]))) name[5] = label;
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
  return JSON.stringify([db.prepare('SELECT alias FROM hidden_person ORDER BY alias').all(), db.prepare('SELECT * FROM hidden_kind ORDER BY id, kind').all()]);
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const quote = (s: string) => `'${s.replace(/'/g, "''")}'`;

/** Whether anyone is marked. Both conditions have a partial index (core/db.py), so the usual no costs nothing. */
export function anyRestricted(db: DatabaseSync): boolean {
  const has = db.prepare("SELECT count(*) AS n FROM pragma_table_xinfo('persons') WHERE name IN ('privacy', 'extra_json')").get() as { n: number };
  if (has.n !== 2) return false;
  if (db.prepare("SELECT 1 FROM persons WHERE privacy <> 'default' AND privacy <> '' LIMIT 1").get()) return true;
  // An empty list marks nothing.
  return db.prepare("SELECT extra_json FROM persons WHERE instr(extra_json, 'restricted_events') > 0").all().some((r) => restrictedKinds(r.extra_json)?.length !== 0);
}

type Copy = { of: string; db: DatabaseSync; file: string };
let copy: Copy | null = null;
let running = 0; // calls that read a copy right now; one can start another
const replaced: Copy[] = [];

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

/** Run `fn` on a copy of the database without the restricted people. */
export function withFilteredCopy<T>(source: string, labelOf: (db: DatabaseSync) => string, fn: (db: DatabaseSync) => T): T {
  running += 1;
  try {
    return fn(filteredCopy(source, labelOf));
  } finally {
    running -= 1;
    closeReplaced();
  }
}

/** A read-only connection to the copy, kept until the database changes. */
function filteredCopy(source: string, labelOf: (db: DatabaseSync) => string): DatabaseSync {
  const state = stateOf(source); // before copying: a change in between makes the next call copy again
  if (copy?.of === state) return copy.db;
  if (copy) replaced.push(copy);
  copy = null;
  // Beside the database if possible, readable by the owner only. It holds less than the database does.
  let folder = path.dirname(source);
  try { fs.accessSync(folder, fs.constants.W_OK); } catch { folder = os.tmpdir(); }
  const file = path.join(folder, `.filtered-${process.pid}-${randomBytes(4).toString('hex')}.sqlite`);
  fs.writeFileSync(file, '', { mode: 0o600 });
  try {
    const from = new DatabaseSync(source, { readOnly: true, timeout: 5000 });
    try { from.exec(`VACUUM INTO ${quote(file)}`); } finally { from.close(); }
    const db = new DatabaseSync(file);
    copy = { of: state, db, file };
    db.exec('PRAGMA journal_mode = MEMORY; PRAGMA synchronous = OFF; BEGIN');
    const views = hideRestricted(db, () => labelOf(db));
    // Work out every table from the untouched data first, then put the results in place of the tables.
    for (const { table } of views) db.exec(`CREATE TEMP TABLE left_${table} AS SELECT * FROM temp.${table}`);
    for (const { table, columns } of views) {
      db.exec(`DROP VIEW temp.${table}; DELETE FROM main.${table}; INSERT INTO main.${table}(${columns}) SELECT ${columns} FROM left_${table}; DROP TABLE left_${table}`);
    }
    // Links to the person can stand in any text: stories, places, the log, the search.
    if (views.length) for (const { name } of db.prepare("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND (name = 'visitor_fts' OR name NOT LIKE '%\\_fts%' ESCAPE '\\')").all() as Array<{ name: string }>) {
      for (const c of db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(name)}, 'main') WHERE hidden = 0 AND (type = 'TEXT' OR type = '')`).all()) {
        db.exec(`UPDATE main.${name} SET "${c.name}" = without_links("${c.name}") WHERE instr("${c.name}", '](') > 0`);
      }
    }
    // The sync filters the search index. Should it lag behind, for example after an update, nothing hidden shows here either.
    const has = (name: string) => db.prepare('SELECT 1 FROM main.sqlite_master WHERE name = ?').get(name) !== undefined;
    if (views.length && has('visitor_fts')) {
      for (const [type, table] of [['person', 'persons'], ['record', 'records'], ['organization', 'organizations'], ['research', 'research_items'], ['log', 'search_log']]) {
        if (has(table)) db.exec(`DELETE FROM main.visitor_fts WHERE entity_type = '${type}' AND entity_id NOT IN (SELECT id FROM main.${table})`);
      }
    }
    if (has('_meta')) db.exec("DELETE FROM main._meta WHERE key = 'restricted_log'");
    // The site never reads these. They hold the texts of private records and of everyone.
    for (const table of ['search_fts', 'private_record_texts', 'legacy_record_links', 'reasoner_findings', 'exceptions']) {
      if (db.prepare("SELECT 1 FROM main.sqlite_master WHERE name = ?").get(table)) db.exec(`DELETE FROM main.${table}`);
    }
    db.exec('COMMIT; PRAGMA query_only = ON');
    // The open connection keeps the file alive; without a name nothing is left behind, not even after a crash.
    try { fs.rmSync(file); } catch { /* Windows keeps an open file; closeReplaced removes it */ }
    return db;
  } catch (error) {
    if (copy) replaced.push(copy);
    copy = null;
    fs.rmSync(file, { force: true });
    throw error; // no page rather than an unfiltered one
  }
}

/** Puts temporary views that leave restricted people out over the tables, and returns which. */
function hideRestricted(db: DatabaseSync, labelOf: () => string): Array<{ table: string; columns: string }> {
  // table_xinfo, because table_info leaves out calculated columns.
  const columns = (table: string) => db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE hidden <> 1`).all().map((r) => String(r.name));
  const personColumns = columns('persons');
  if (!personColumns.includes('privacy') || !personColumns.includes('extra_json')) return [];

  const hidden = new Set(db.prepare("SELECT id FROM main.persons WHERE privacy <> 'default' AND privacy <> ''").all().map((r) => String(r.id)));
  const kinds: Array<[string, string]> = [];
  for (const r of db.prepare("SELECT id, extra_json FROM main.persons WHERE instr(extra_json, 'restricted_events') > 0").all()) {
    const found = restrictedKinds(r.extra_json);
    if (!found) hidden.add(String(r.id));
    else if (!hidden.has(String(r.id))) for (const kind of found) kinds.push([String(r.id), kind]);
  }
  if (!hidden.size && !kinds.length) return [];

  const labelText = labelOf();
  const label = quote(labelText);
  const alias = new Map([...hidden].map((id) => [id, madeUpId(id)]));
  // An id also stands inside JSON and in the page name of a derived branch, which may end in a number ("b-…-2").
  const branches = new Map([...alias].map(([id, to]) => [`b-${branchSlug(id)}`, `b-${to}`]));
  const oneOf = (names: Iterable<string>) => [...names].sort((a, b) => b.length - a.length).map(escape).join('|');
  const inText = alias.size
    ? new RegExp(`(?<![\\p{L}\\p{N}_@-])(?:(${oneOf(alias.keys())})|(${oneOf(branches.keys())})(-\\d+)?)(?![\\p{L}\\p{N}_@-])`, 'gu') : null;
  db.function('without_ids', { deterministic: true }, (text) => (typeof text === 'string' && inText
    ? text.replace(inText, (m, id, branch, number) => (id ? alias.get(id)! : `${branches.get(branch)}${number ?? ''}`)) : text));

  // What a text can call them by: id, page name, old ids and full name. A bare number says too little, and an old id
  // or page name that is one ordinary word stands for much else.
  const calls = new Set<string>();
  const pages = new Set<string>();
  const words = new Set<string>(); // of these, the ones that are an ordinary word
  const noYear = new Set(kinds.map(([id]) => id));
  const oldIds = db.prepare("SELECT 1 FROM main.sqlite_master WHERE name = 'person_legacy_ids'").get() ? db.prepare('SELECT legacy_id FROM main.person_legacy_ids WHERE person_id = ?') : null;
  for (const id of hidden) {
    const p = db.prepare('SELECT slug, full_name FROM main.persons WHERE id = ?').get(id) as { slug: string | null; full_name: string | null };
    const own = [id, p.slug, ...(oldIds?.all(id).map((r) => String(r.legacy_id)) ?? [])].filter((x): x is string => Boolean(x));
    for (const name of own) {
      pages.add(name);
      if (name === id || !/^(\p{L}+|\d+)$/u.test(name)) calls.add(name);
      else words.add(name);
    }
    if (p.full_name && p.full_name.trim().includes(' ')) calls.add(p.full_name);
  }
  for (const id of noYear) {
    const { slug } = db.prepare('SELECT slug FROM main.persons WHERE id = ?').get(id) as { slug: string | null };
    if (slug && YEAR.test(slug)) pages.add(slug);
  }
  let policy: Record<string, unknown> = {};
  try { policy = JSON.parse(String(db.prepare("SELECT value FROM main._meta WHERE key = 'project_json'").get()?.value ?? '{}')).url_policy ?? {}; } catch { /* the defaults */ }
  const toPeople = [policy.ancestor_prefix, policy.relative_prefix, '/osoba/', '/pribuzny/', '/personne/', '/parent/', '/person/', '/relative/'].filter((p): p is string => typeof p === 'string' && p.length > 1);
  const called = calls.size ? new RegExp(`(?<![\\p{L}\\p{N}_-])(?:${[...calls].map(escape).join('|')})(?![\\p{L}\\p{N}_-])`, 'u') : null;
  db.function('names_hidden', { deterministic: true }, (text) => (typeof text === 'string' && called?.test(text) ? 1 : 0));
  // [text](/person/page-name/) becomes its text.
  db.function('without_links', { deterministic: true }, (text) => (typeof text !== 'string' ? text : text.replace(/\[([^\]]*)\]\(([^)\s]*)\)/g, (all, label, url) => {
    const last = url.replace(/[?#].*$/, '').split('/').filter(Boolean).at(-1) ?? '';
    let page = last;
    try { page = decodeURIComponent(last); } catch { /* not encoded */ }
    return pages.has(page) && (!words.has(page) || toPeople.some((prefix) => url.includes(prefix))) ? label : all;
  })));
  db.function('without_routes', { deterministic: true }, (text) => withoutRoutes(text, hidden, noYear) as string);

  db.function('without_drawn_names', { deterministic: true }, (text) => withoutDrawnNames(text, hidden, labelText) as string);
  db.exec(`CREATE TEMP TABLE hidden_person(id TEXT PRIMARY KEY, alias TEXT NOT NULL) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_kind(id TEXT, kind TEXT, PRIMARY KEY (id, kind)) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_event(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_record(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_item(id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TEMP TABLE hidden_organization(id TEXT PRIMARY KEY) WITHOUT ROWID;`);
  const addPerson = db.prepare('INSERT INTO hidden_person VALUES (?, ?)');
  for (const pair of alias) addPerson.run(...pair);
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
  if (has('research_item_persons')) db.exec('INSERT OR IGNORE INTO hidden_item SELECT rp.item_id FROM main.research_item_persons rp JOIN hidden_person h ON h.id = rp.person_id');

  // A record that is private anyway stays as such, without its text: it is what keeps the events of others private.
  db.exec('CREATE TEMP TABLE blank_record(id TEXT PRIMARY KEY) WITHOUT ROWID;');
  if (columns('records').includes('private')) {
    db.exec(`INSERT INTO blank_record SELECT r.id FROM main.records r JOIN hidden_record h ON h.id = r.id WHERE r.private <> 0;
      DELETE FROM hidden_record WHERE id IN (SELECT id FROM blank_record);`);
  }
  db.exec('CREATE TEMP TABLE hidden_media AS SELECT id FROM hidden_record UNION SELECT id FROM blank_record;');
  if (has('document_persons')) db.exec('INSERT INTO hidden_media SELECT d.document_id FROM main.document_persons d JOIN hidden_person h ON h.id = d.person_id');
  // An organisation known only through the person goes too: its page would say that someone was left out.
  if (has('organizations') && columns('events').includes('organization_id') && has('event_participants')) {
    const gone = `(e.id IN (SELECT id FROM hidden_event) OR EXISTS (SELECT 1 FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id WHERE ep.event_id = e.id)
      AND NOT EXISTS (SELECT 1 FROM main.event_participants ep WHERE ep.event_id = e.id AND ep.person_id NOT IN (SELECT id FROM hidden_person)))`;
    const sources = "json_each(CASE WHEN json_valid(o.sources_json) THEN o.sources_json ELSE '[]' END) j";
    db.exec(`INSERT INTO hidden_organization SELECT o.id FROM main.organizations o
      WHERE (EXISTS (SELECT 1 FROM main.events e WHERE e.organization_id = o.id AND ${gone}) OR EXISTS (SELECT 1 FROM ${sources} WHERE j.value IN (SELECT id FROM hidden_record)))
        AND NOT EXISTS (SELECT 1 FROM main.events e WHERE e.organization_id = o.id AND e.status <> 'superseded' AND NOT ${gone})
        AND NOT EXISTS (SELECT 1 FROM ${sources} WHERE j.value NOT IN (SELECT id FROM hidden_record))`);
  }

  const isHidden = (column: string) => `t.${column} IN (SELECT id FROM hidden_person)`;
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
  const eitherEnd = `(${isHidden('from_person_id')} OR ${isHidden('to_person_id')})`;
  const blankRecord = 't.id IN (SELECT id FROM blank_record)';
  const noBirth = "(t.person_id, 'birth') IN (SELECT id, kind FROM hidden_kind)";
  const rules: Record<string, Rule> = {
    _meta: { set: { value: (c) => `CASE WHEN t.key = 'project_json' THEN ${routes(c)} ELSE t.${c} END` } },
    // `others`: a new column of this table is blank for a marked person until someone decides otherwise.
    persons: { set: { id, given_name: blank(ofPerson, label), full_name: blank(ofPerson, label), surname: blank(ofPerson, "''"), sex: blank(ofPerson, "'U'"),
      notes: blank(ofPerson, "''"), name_variants_json: blank(ofPerson, "'[]'"), external_ids_json: blank(ofPerson, "'{}'"), extra_json: blank(ofPerson, "'{}'"),
      slug: blank(`${ofPerson} OR (t.id IN (SELECT id FROM hidden_kind) AND t.slug GLOB '*[0-9][0-9][0-9][0-9]*')`), privacy: (c) => `t.${c}` }, others: blank(ofPerson) },
    person_computed: { set: { person_id: id, ...Object.fromEntries(['in_main_component', 'is_direct_ancestor', 'primary_kekule', 'all_kekules_json', 'blood_relation', 'is_blood']
      .map((c) => [c, (column: string) => `t.${column}`])), is_living: blank(isHidden('person_id'), '0'), derived_status: blank(isHidden('person_id'), "'unk'"), has_conflict: blank(isHidden('person_id'), '0'),
      ...Object.fromEntries(['birth_year', 'birth_date', 'birth_place_id', 'est_birth_min', 'est_birth_max', 'birth_place_derived'].map((c) => [c, noKind('birth')])),
      ...Object.fromEntries(['death_year', 'death_date', 'death_place_id', 'est_death_min', 'est_death_max', 'death_place_derived'].map((c) => [c, noKind('death')])) },
      others: blank(isHidden('person_id')) },
    person_legacy_ids: { keep: `NOT ${isHidden('person_id')} AND NOT (t.person_id IN (SELECT id FROM hidden_kind) AND t.legacy_id GLOB '*[0-9][0-9][0-9][0-9]*')` },
    relationships: { set: { from_person_id: id, to_person_id: id, proof_json: blank(eitherEnd), notes: blank(eitherEnd) } },
    relationship_evidence: { keep: `t.relationship_id NOT IN (SELECT r.id FROM main.relationships r WHERE r.from_person_id IN (SELECT id FROM hidden_person)
      OR r.to_person_id IN (SELECT id FROM hidden_person)) AND coalesce(t.record_id, '') NOT IN (SELECT id FROM hidden_record)` },
    events: { set: Object.fromEntries(['detail', 'conflict_note', 'occupation', 'orig_date', 'organization_role'].map((c) => [c, blank(sharedEvent)]).concat([['extra_json', blank(sharedEvent, "'{}'")]])),
      keep: 't.id NOT IN (SELECT id FROM hidden_event)' },
    // An age at another event gives the year of a restricted birth away.
    event_participants: { set: { age_text: blank(noBirth), recorded_json: blank(`${noBirth} OR t.event_id IN (SELECT ep.event_id FROM main.event_participants ep JOIN hidden_person h ON h.id = ep.person_id)`, "'{}'") },
      keep: `NOT ${isHidden('person_id')} AND t.event_id NOT IN (SELECT id FROM hidden_event)` },
    event_evidence: { set: { note: blank("coalesce(t.record_id, '') IN (SELECT id FROM blank_record)") }, keep: "t.event_id NOT IN (SELECT id FROM hidden_event) AND coalesce(t.record_id, '') NOT IN (SELECT id FROM hidden_record)" },
    records: { set: { id: (c) => `t.${c}`, private: (c) => `t.${c}`, volume_id: (c) => `t.${c}`, kind: (c) => `t.${c}`, title: blank(blankRecord, "''"), summary: blank(blankRecord, "''"), extra_json: blank(blankRecord, "'{}'"),
      source_file: (c) => `t.${c}`, record_private: (c) => `t.${c}` }, others: blank(blankRecord), keep: 't.id NOT IN (SELECT id FROM hidden_record)' },
    person_records: { keep: `NOT ${isHidden('person_id')} AND t.record_id NOT IN (SELECT id FROM hidden_record)` },
    address_events: { keep: 't.event_id NOT IN (SELECT id FROM hidden_event)' },
    branches: { set: { founder_ids_json: text, extra_json: routes } },
    derived_branches: { set: { slug: text, root_person_id: id, attach_person_id: id, name: blank(isHidden('root_person_id'), label), auto_slug: text, parent_slug: text, married_in_json: text, entry_id: id } },
    derived_branch_members: { set: { person_id: id, parent_id: id, branch_slug: text } }, // the sync stores an estimated year for a protected person
    branch_drawings: { set: { data_json: (c) => `without_ids(without_drawn_names(t.${c}))` } },
    organizations: { keep: 't.id NOT IN (SELECT id FROM hidden_organization)' },
    organization_names: { keep: 't.organization_id NOT IN (SELECT id FROM hidden_organization)' },
    organization_identifiers: { keep: 't.organization_id NOT IN (SELECT id FROM hidden_organization)' },
    research_items: { keep: 't.id NOT IN (SELECT id FROM hidden_item)' },
    research_item_persons: { keep: 't.item_id NOT IN (SELECT id FROM hidden_item)' },
    research_events: { keep: `NOT ${lists('item_ids_json', 'hidden_item')}` },
    search_log: { keep: `NOT names_hidden(t.text) AND NOT ${lists('person_ids_json', 'hidden_person')} AND NOT ${lists('record_ids_json', 'hidden_record')}
      AND t.id NOT IN (SELECT s.log_id FROM main.search_log_persons s JOIN hidden_person h ON h.id = s.person_id)` },
    search_log_persons: { keep: 't.log_id NOT IN (SELECT s.log_id FROM main.search_log_persons s JOIN hidden_person h ON h.id = s.person_id)' },
    documents: { keep: `NOT ${lists('person_ids_json', 'hidden_person')}` },
    document_persons: { keep: 't.document_id NOT IN (SELECT d.document_id FROM main.document_persons d JOIN hidden_person h ON h.id = d.person_id)' },
  };
  return Object.entries(rules).flatMap(([table, rule]) => {
    const found = columns(table);
    if (!found.length) return [];
    // A column that must not be empty gets an empty text or 0 where the rule blanks it.
    const required = new Map(db.prepare(`SELECT name, type FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE "notnull" = 1`).all().map((r) => [String(r.name), /INT|REAL/.test(String(r.type)) ? '0' : "''"]));
    const value = (c: string) => (rule.set?.[c] ?? rule.others ?? ((x: string) => `t.${x}`))(c);
    const select = found.map((c) => `${required.has(c) ? `coalesce(${value(c)}, ${required.get(c)})` : value(c)} AS "${c}"`);
    db.exec(`CREATE TEMP VIEW ${table} AS SELECT ${select.join(', ')} FROM main.${table} t${rule.keep ? ` WHERE ${rule.keep}` : ''}`);
    // A calculated column can't be written; it follows from the others.
    const own = db.prepare(`SELECT name FROM pragma_table_xinfo(${quote(table)}, 'main') WHERE hidden = 0`).all().map((r) => `"${r.name}"`);
    return [{ table, columns: own.join(', ') }];
  });
}
