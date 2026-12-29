/**
 * Unified read-only SQLite access layer for genealogy-engine web (SSR + SSG).
 *
 * Node 22.13.0 made `node:sqlite` available without a flag. Astro requires
 * Node 22.23.4 or newer. Every page of the website
 * (ancestors, relatives, houses/addresses, places, records, lineages, search)
 * reads from the exact same canonical + computed tables in `engine.sqlite`.
 */
import { YEAR_COLUMNS, personYears, yearText } from './yearText.ts';
import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import path from 'node:path';
import { getDictionary, getRoutes } from '../i18n/index.ts';
import { anyHidden, isRestrictedId, readGeneration, releaseCopy, restrictedMediaIds, showsLiving, withFilteredCopy } from './restricted.ts';
import { isOwnRole, sqlRoleList, OWN_ROLES, PRESENT_ROLES } from './roles.ts';
import { mediaRecordId } from './media.ts';
import { personGaps } from './personGaps.ts';
import { photoFaces, photoRows, storedFaces } from './photoPage.ts';
import { pedigreeSteps, publicStep, weakestStep, type LineEnd, type Step } from './pedigreeSteps.ts';
import { marksOfRecord } from './scanMarks.ts';
import { likelyYears, personSearches } from './personSearches.ts';
import { foldSearchLetters } from './searchLetters.js';
import {
  eventTimelineYear,
  extractElectionParty,
  extractSoleTraderInfo,
  formatElectionPartyEventDetail,
  formatElectionPartySummary,
  formatElectionPartyTitle,
  isoDateYear,
  isSingleElectionEvent,
  isUsefulBirthWindow,
  personRelationLabel,
} from './personLabels.ts';

export interface ProjectConfig {
  schema_version: number;
  id: string;
  locale: string;
  name: string;
  root_person_id: string;
  adapters: string[];
  url_policy: {
    ancestor_prefix: string;
    relative_prefix: string;
    house_prefix: string;
    place_prefix: string;
    record_prefix: string;
    line_prefix: string;
    organization_prefix?: string;
  };
  living_policy?: {
    show_on_web?: boolean;
    gedcom_redact_living?: boolean;
    presumed_dead_after_years?: number;
    sensitive_organizations?: Partial<Record<'health' | 'religion' | 'union' | 'party', 'show' | 'hide'>>;
  };
  lineages?: Array<{
    slug: string;
    name: string;
    desc?: string;
    story?: string | null;
    side?: 'paternal' | 'maternal' | string;
    anchor_person_id?: string | null;
    legacy_k?: number;
    color?: string;
    forms?: string[];
    surname_line?: string[];
    mvcr_exclude?: { branches?: string[]; people?: string[] };
  }>;
  hypotheses?: Array<{
    line_k: number;
    title: string;
    text: string;
    items?: Array<[string, string]>;
    records?: string[];
  }>;
  historical_events?: Array<{
    nazev: string;
    od: number;
    do: number;
    druh: string;
    veta?: string;
    rody?: string[];
  }>;
  branch_redirects?: {
    branches?: Record<string, string>;
    persons?: Record<string, string>;
  };
  site?: {
    glossary?: Record<string, string>;
    url?: string;
    auth_mode?: string;
    contact?: { who?: string; dative?: string; email?: string; kdo?: string; jmeno?: string };
    intro?: { nadpis?: string; odstavce?: string[]; foto?: string; foto_popis?: string };
    footer_note?: string;
    story?: { menu?: string; rod?: number; tlacitko?: string };
    curiosities_cards?: Array<{ nadpis: string; text: string }>;
    features?: { organizations?: boolean; organizations_menu?: boolean };
  };
}

export interface PersonSummary {
  id: string;
  slug: string | null;
  full_name: string;
  sex: string;
  is_direct_ancestor: boolean;
  primary_kekule: number | null;
  is_living: boolean;
  derived_status: string;
  birth_year: number | null;
  years: string;
  death_year: number | null;
  profile_url: string;
}

export function foldAscii(text: string): string {
  return (text || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

export function resolveDbPath(): string {
  if (process.env.GENEALOGY_ENGINE_DB) {
    return path.resolve(process.env.GENEALOGY_ENGINE_DB);
  }
  // The work folder the Python engine uses for that workspace (engine/core/layout.py): pracovni/ while the
  // workspace is unmigrated, else work/. Only that folder counts, so a stale copy in the other one is never read.
  const db = (base: string) => path.join(base, workFolderName(base), 'engine.sqlite');
  const candidates = [
    db(path.resolve(process.cwd(), '..', '..', '..', '..')),
    db(path.resolve(process.cwd(), '..', '..')),
    path.resolve(process.cwd(), '..', '..', 'pracovni', 'migrace_test', 'pracovni', 'engine.sqlite'),   // the v1 migration test copy
    db(path.resolve(process.cwd(), '..')),
    db(process.cwd()),
  ];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  return candidates[0];
}

/** Czech markers of a workspace not yet migrated (engine/core/layout.py CZECH_MARKERS). */
const CZECH_MARKERS = ['zdroje', 'vyrezy', 'dokumenty', path.join('data', 'novinky.md'), path.join('data', 'fary.json'), 'pracovni'];

const layoutCache = new Map<string, boolean>();

/** Whether a workspace still uses the Czech folder names: same rule as engine/core/layout.py is_unmigrated.
 * Cached per root for the life of the process (a list page asks once per record); restart after `migrate`. */
export function isUnmigratedWorkspace(root: string): boolean {
  const key = path.resolve(root);
  let czech = layoutCache.get(key);
  if (czech === undefined) {
    czech = workspaceIsCzech(key);
    layoutCache.set(key, czech);
  }
  return czech;
}

/** Forget the cached layout decisions (tests, or after `migrate` in a long-running process). */
export function clearLayoutCache(): void {
  layoutCache.clear();
}

function workspaceIsCzech(root: string): boolean {
  const file = path.join(root, 'project.json');
  if (fs.existsSync(file)) {
    try {
      const project = JSON.parse(fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, ''));
      return !(project && project.layout === 'english');
    } catch {
      return true;   // a broken project.json is an existing workspace, not an English one
    }
  }
  return CZECH_MARKERS.some((m) => fs.existsSync(path.join(root, m)));
}

function workFolderName(root: string): string {
  return isUnmigratedWorkspace(root) ? 'pracovni' : 'work';
}

export function resolveMediaRoot(): string {
  if (process.env.GENEALOGY_MEDIA_ROOT) {
    return path.resolve(process.env.GENEALOGY_MEDIA_ROOT);
  }
  const candidates = [
    path.resolve(process.cwd(), '..', '..', '..', '..'),
    path.resolve(process.cwd(), '..', '..'),
    path.resolve(process.cwd(), '..'),
    process.cwd(),
  ];
  for (const c of candidates) {
    if (MEDIA_FOLDERS.crops.some((name) => fs.existsSync(path.join(c, name)))) return c;
  }
  return candidates[0];
}

/** Media folders of a workspace: the English name first, then the older Czech one (engine/core/layout.py). */
export const MEDIA_FOLDERS = { crops: ['crops', 'vyrezy'], sources: ['sources', 'zdroje'] } as const;
export type MediaKind = keyof typeof MEDIA_FOLDERS;

/** The existing file `rel` under either spelling of the media folder, the workspace's own first, or null. */
export function mediaFile(mediaRoot: string, kind: MediaKind, rel: string): string | null {
  const names = isUnmigratedWorkspace(mediaRoot) ? [...MEDIA_FOLDERS[kind]].reverse() : MEDIA_FOLDERS[kind];
  for (const name of names) {
    const full = path.join(mediaRoot, name, rel);
    if (fs.existsSync(full) && fs.statSync(full).isFile()) return full;
  }
  return null;
}

/** Ids of private family records (`records.private`, set by sync): their scans and photos stay off the website. */
export function privateRecordIds(dbPath?: string): Set<string> {
  return withDb((db) => new Set(
    (db.prepare('SELECT id FROM records WHERE private <> 0 ORDER BY id').all() as Array<{ id: string }>).map((r) => String(r.id)),
  ), dbPath);
}

/** Ids of records whose scans/crops must stay out of static builds (private records plus hidden sensitive-org records). */
export function hiddenRecordMediaIds(dbPath?: string): Set<string> {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const out = new Set<string>();
    const rows = db.prepare('SELECT id, private FROM records ORDER BY id').all() as Array<{ id: string; private: number }>;
    for (const r of rows) {
      const rid = String(r.id);
      if (Number(r.private) || isRecordHiddenBySensitiveOrg(db, rid, cfg)) {
        out.add(rid);
      }
    }
    for (const id of restrictedMediaIds(db)) out.add(id);
    return out;
  }, dbPath);
}

/** Whether a file under crops/ or sources/ (vyrezy/, zdroje/) belongs to a private record, so the media handlers must not serve it. */
export function isPrivateRecordMedia(relPath: string, dbPath?: string): boolean {
  const id = mediaRecordId(relPath);
  // NOCASE: on a case-insensitive file system `<ID>.jpg` opens the same file.
  return withDb((db) => {
    if (restrictedMediaIds(db).some((hidden) => hidden.toLowerCase() === id.toLowerCase())) return true;
    const row = db.prepare('SELECT id, private FROM records WHERE id = ? COLLATE NOCASE').get(id) as { id: string; private: number } | undefined;
    if (!row) return false;
    if (Number(row.private)) return true;
    return isRecordHiddenBySensitiveOrg(db, String(row.id), getProjectConfigFromDb(db));
  }, dbPath);
}

/** Which of a record's crop (crops/) and full scan (sources/) the web may link; none for a private record. */
export function recordMediaFlags(mediaRoot: string, recordId: string, isPrivate: unknown) {
  if (Number(isPrivate)) return { has_img: false, has_full: false };
  return {
    has_img: mediaFile(mediaRoot, 'crops', `${recordId}.jpg`) !== null,
    has_full: mediaFile(mediaRoot, 'sources', `${recordId}.jpg`) !== null,
  };
}

/** SQL for the research log lines that visitors may see. Removals and merges carry a reason typed for the family.
 *  Same kinds as _INTERNAL_LOG_KINDS in core/db.py. */
export const PUBLIC_LOG_KINDS = "COALESCE(kind, '') NOT IN ('removal', 'merge', 'privacy')";

/** Open a fresh read-only connection (fast <1ms in WAL mode, always sees latest incremental writes). */
function openDb<T>(fn: (db: DatabaseSync) => T, dbPath: string | undefined, filtered: boolean): T {
  const target = dbPath ? path.resolve(dbPath) : resolveDbPath();
  if (!fs.existsSync(target)) {
    throw new Error(`genealogy-engine SQLite database not found at ${target}. Set GENEALOGY_ENGINE_DB or run sync.`);
  }
  // A sync that ends locks the file for a moment. Without a timeout a page would fail with "database is locked".
  const db = new DatabaseSync(target, { readOnly: true, timeout: 5000 });
  try {
    // One read transaction: the check for hidden people and all queries see the same state, even when a sync commits meanwhile.
    db.exec('BEGIN');
    const generation = readGeneration(db);
    if (!filtered) return fn(db);
    if (!anyHidden(db)) {
      releaseCopy();
      return fn(db);
    }
    return withFilteredCopy(target, (copy) => {
      const { privatePerson, livingPerson } = getDictionary(getProjectConfigFromDb(copy).locale).bigFamily;
      return { private: privatePerson, living: livingPerson };
    }, fn, generation);
  } finally {
    db.close();
  }
}

/** Everything the site shows goes through here. Restricted people, and living ones unless the site shows them, are gone before `fn` sees the data. */
export function withDb<T>(fn: (db: DatabaseSync) => T, dbPath?: string): T {
  return openDb(fn, dbPath, true);
}

/** The database with hidden people in it. Only for deciding what to withhold (the guard of the books, media files). */
export function withUnfilteredDb<T>(fn: (db: DatabaseSync) => T, dbPath?: string): T {
  return openDb(fn, dbPath, false);
}

function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== 'string' || !raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

interface ProfileEventAccount {
  event_id: string;
  occupation: string | null;
  organization_role: string | null;
  age_text: string | null;
  detail: string;
  evidence: Array<{ record_id: string | null; confidence: string; title: string | null }>;
}

/**
 * Several sources often record the same fact as separate events: a death certificate, a margin
 * note on the birth entry, a probate table and a family memoir all give the same day. A profile
 * shows those as one event with every source under it. Events merge when they share kind, status
 * and an exact day (precision `exact`), and neither place, address nor organisation contradicts the other.
 * Superseded events stay apart, and a disputed event never merges with an accepted one.
 */
function mergeSameDayEvents<E extends {
  id: string; kind: string; status: string; precision: string; date_iso: string | null;
  year_end?: number | null; place_id: string | null; address_id: string | null;
  organization_id?: string | null; organization_role?: string | null;
  occupation: string | null; age_text: string | null; detail: string;
  evidence: ProfileEventAccount['evidence'];
}>(events: E[]): Array<E & { accounts: ProfileEventAccount[] }> {
  const fits = (a: string | null | undefined, b: string | null | undefined) => !a || !b || a === b;
  const fitsEnd = (a: E, b: E) => {
    if (a.kind !== 'membership') return true;
    return (a.year_end ?? null) === (b.year_end ?? null);
  };
  const groups: Array<{ head: E; members: E[] }> = [];
  for (const ev of events) {
    const exactDay = ev.status !== 'superseded' && ev.precision === 'exact' && /^\d{4}-\d{2}-\d{2}$/.test(ev.date_iso || '');
    const group = exactDay
      ? groups.find(({ head, members }) =>
          head.kind === ev.kind && head.status === ev.status && head.date_iso === ev.date_iso
          && members.every((m) =>
            fits(m.place_id, ev.place_id)
            && fits(m.address_id, ev.address_id)
            && fits(m.organization_id, ev.organization_id)
            && fitsEnd(m, ev)))
      : undefined;
    if (group) group.members.push(ev);
    else groups.push({ head: ev, members: [ev] });
  }
  return groups.map(({ head, members }) => {
    const accounts = members.map((m) => ({
      event_id: m.id,
      occupation: m.occupation,
      organization_role: m.organization_role ?? null,
      age_text: m.age_text,
      detail: m.detail,
      evidence: m.evidence,
    }));
    // Sources with their own wording first, then the ones that only confirm the date
    const said = (a: ProfileEventAccount) => Boolean(a.organization_role || a.occupation || a.age_text || a.detail);
    accounts.sort((a, b) => Number(said(b)) - Number(said(a)));
    const withPlace = members.find((m) => m.place_id) ?? head;
    const withAddress = members.find((m) => m.address_id);
    const withOrg = members.find((m) => m.organization_id);
    const evidence = accounts.flatMap((a) => a.evidence)
      .filter((s, i, all) => !s.record_id || all.findIndex((x) => x.record_id === s.record_id) === i);
    return {
      ...head,
      ...pick(withPlace, ['place_id', 'place_name', 'place_url', 'place_lat', 'place_lon']),
      ...(withAddress ? pick(withAddress, ['address_id', 'address_label', 'address_url']) : {}),
      ...(withOrg ? pick(withOrg, ['organization_id', 'organization_name', 'organization_kind', 'organization_url', 'organization_to_year']) : {}),
      year_end: members.reduce<number | null>(
        (acc, m: any) => (m.year_end != null && (acc == null || m.year_end > acc) ? m.year_end : acc),
        (head as any).year_end ?? null,
      ),
      occupation: accounts.find((a) => a.occupation)?.occupation ?? null,
      organization_role: accounts.find((a) => a.organization_role)?.organization_role ?? null,
      age_text: accounts.find((a) => a.age_text)?.age_text ?? null,
      detail: accounts.find((a) => a.detail)?.detail ?? '',
      evidence,
      accounts,
    };
  });
}

function pick<T extends object>(obj: T, keys: string[]): Partial<T> {
  return Object.fromEntries(keys.filter((k) => k in obj).map((k) => [k, (obj as any)[k]])) as Partial<T>;
}

function placeSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  return id.replace(/^pl_/, '');
}

function addressSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  const tail = id.replace(/^addr_/, '');
  const idx = tail.lastIndexOf('_');
  return idx > 0 ? `${tail.slice(0, idx)}-${tail.slice(idx + 1)}` : tail;
}

function personUrl(p: { id: string; slug: string | null; is_direct_ancestor?: number | boolean }, cfg: ProjectConfig): string | undefined {
  if (isRestrictedId(p.id)) return undefined; // Astro leaves out an attribute without a value, so no link is made
  const anc = cfg.url_policy?.ancestor_prefix || '/osoba/';
  const rel = cfg.url_policy?.relative_prefix || '/pribuzny/';
  const token = p.slug || p.id;
  return p.is_direct_ancestor ? `${anc}${token}/` : `${rel}${token}/`;
}

export function organizationPrefix(cfg: ProjectConfig): string {
  if (cfg.url_policy?.organization_prefix) return cfg.url_policy.organization_prefix;
  const loc = String(cfg.locale || 'cs').toLowerCase().slice(0, 2);
  if (loc === 'fr') return '/organisation/';
  if (loc === 'en') return '/organization/';
  return '/organizace/';
}

function organizationSlug(id: string, slug?: string | null): string {
  if (slug && String(slug).trim()) return String(slug).trim();
  return id.replace(/^org_/, '');
}

function organizationUrl(id: string, slug: string | null | undefined, cfg: ProjectConfig): string {
  return `${organizationPrefix(cfg)}${organizationSlug(id, slug)}/`;
}

function hasOrganizationsTable(db: DatabaseSync): boolean {
  return Boolean(db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'").get());
}

function organizationsEnabledInDb(db: DatabaseSync, cfg: ProjectConfig): boolean {
  if (cfg.site?.features?.organizations === false) return false;
  if (!hasOrganizationsTable(db)) return false;
  if (cfg.site?.features?.organizations === true) return true;
  const row = db.prepare('SELECT COUNT(*) AS c FROM organizations').get() as { c: number };
  return Number(row?.c || 0) > 0;
}

function hideLivingOnWeb(cfg: ProjectConfig): boolean {
  return process.env.GENEALOGY_MODE === 'static' || !showsLiving(cfg.living_policy);
}

const SENSITIVE_ORG_CATS = ['health', 'religion', 'union', 'party'] as const;
const SENSITIVE_CAT_ALIASES: Record<string, string> = {
  health: 'health',
  religion: 'religion',
  union: 'union',
  trade_union: 'union',
  party: 'party',
  political_party: 'party',
};

export function normalizeSensitiveCategory(cat: unknown): string {
  if (typeof cat !== 'string') return '';
  return SENSITIVE_CAT_ALIASES[cat.trim().toLowerCase()] ?? '';
}

export function hiddenSensitiveOrgCategories(cfg: ProjectConfig): Set<string> {
  const raw = (cfg.living_policy?.sensitive_organizations ?? {}) as Record<string, unknown>;
  const hidden = new Set<string>();
  for (const cat of SENSITIVE_ORG_CATS) {
    let val = raw[cat];
    if (val === undefined && cat === 'union') val = raw.trade_union;
    if (val === undefined && cat === 'party') val = raw.political_party;
    if (!(typeof val === 'string' && val.trim().toLowerCase() === 'show')) {
      hidden.add(cat);
    }
  }
  return hidden;
}

export function isBarePortalHomeUrl(rawUrl: unknown): boolean {
  const s = String(rawUrl || '').trim();
  if (!s) return true;
  try {
    const u = new URL(s);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return true;
    const strippedPath = u.pathname.replace(/\/+$/, '');
    return strippedPath === '' && !u.search && !u.hash;
  } catch {
    return true;
  }
}

export function sanitizeRecordUrl(rawUrl: unknown): string {
  const s = String(rawUrl || '').trim();
  if (!s || isBarePortalHomeUrl(s)) return '';
  return s;
}

export function recordUrlKind(rawUrl: unknown): 'none' | 'direct' | 'national_list' {
  const clean = sanitizeRecordUrl(rawUrl);
  if (!clean) return 'none';
  try {
    const u = new URL(clean);
    const host = u.hostname.toLowerCase();
    const pathLow = u.pathname.toLowerCase();
    if (
      (host === 'www.data.gouv.fr' || host === 'data.gouv.fr' || host === 'static.data.gouv.fr')
      && pathLow.includes('fichier-des-personnes-decedees')
    ) {
      return 'national_list';
    }
  } catch {
    return 'none';
  }
  return 'direct';
}

function hasOrgSensitiveCategoryColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('organizations')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'sensitive_category');
}

function hasEventYearEndColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('events')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'year_end');
}

function hasRecordExtraJsonColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('records')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'extra_json');
}

function recordElectionParty(db: DatabaseSync, recordId: string): ReturnType<typeof extractElectionParty> {
  if (!hasRecordExtraJsonColumn(db)) return null;
  const row = db.prepare('SELECT extra_json FROM records WHERE id = ?').get(recordId) as { extra_json?: string } | undefined;
  if (!row?.extra_json) return null;
  return extractElectionParty(parseJson<Record<string, any>>(row.extra_json, {}));
}

function eventHasElectionPartyRecord(db: DatabaseSync, eventId: string): boolean {
  if (!hasRecordExtraJsonColumn(db)) return false;
  const rows = db.prepare(`
    SELECT r.extra_json
    FROM event_evidence ee
    JOIN records r ON r.id = ee.record_id
    WHERE ee.event_id = ? AND r.extra_json LIKE '%election_party%'
  `).all(eventId) as Array<{ extra_json?: string }>;
  return rows.some((r) => extractElectionParty(parseJson<Record<string, any>>(r.extra_json, {})) !== null);
}

function isElectionPartyVisibleForRecord(db: DatabaseSync, recordId: string, cfg: ProjectConfig): boolean {
  const hiddenCats = hiddenSensitiveOrgCategories(cfg);
  if (!hiddenCats.has('party')) return true;
  const row = db.prepare(`
    SELECT 1 AS ok
    FROM event_evidence ee
    JOIN events e ON e.id = ee.event_id
    JOIN event_participants ep ON ep.event_id = e.id
    LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
    WHERE ee.record_id = ? AND e.status <> 'superseded'
      AND COALESCE(pc.is_living, 1) = 0
    LIMIT 1
  `).get(recordId) as { ok?: number } | undefined;
  return Boolean(row?.ok);
}

function getOrgSensitiveCategory(db: DatabaseSync, orgId: string): string {
  if (!hasOrganizationsTable(db) || !hasOrgSensitiveCategoryColumn(db)) return '';
  const row = db.prepare('SELECT sensitive_category FROM organizations WHERE id = ?').get(orgId) as { sensitive_category?: string } | undefined;
  return normalizeSensitiveCategory(row?.sensitive_category);
}

export function formatRecordTitleAndSummary(
  db: DatabaseSync,
  recordId: string,
  title: string,
  summary: string,
  cfg: ProjectConfig,
  extraJson?: string | null,
): { title: string; summary: string } {
  const ep = extraJson !== undefined
    ? extractElectionParty(parseJson<Record<string, any>>(extraJson, {}))
    : recordElectionParty(db, recordId);
  if (!ep || !isElectionPartyVisibleForRecord(db, recordId, cfg)) {
    return { title, summary };
  }
  return {
    title: formatElectionPartyTitle(title, ep),
    summary: formatElectionPartySummary(summary, ep),
  };
}

export function isRecordHiddenBySensitiveOrg(db: DatabaseSync, recordId: string, cfg: ProjectConfig): boolean {
  if (!hasOrganizationsTable(db) || !hasOrgSensitiveCategoryColumn(db)) return false;
  const hiddenCats = hiddenSensitiveOrgCategories(cfg);
  if (hiddenCats.size === 0) return false;
  // Election candidacy records keep neutral stored text (place, year, occupation);
  // only party-category org links are exempted so health/religion/union links stay hidden.
  const isElectionPartyRec = recordElectionParty(db, recordId) !== null;
  const evRows = db.prepare(`
    SELECT DISTINCT e.id, e.organization_id, o.sensitive_category
    FROM event_evidence ee
    JOIN events e ON e.id = ee.event_id
    LEFT JOIN organizations o ON o.id = e.organization_id
    WHERE ee.record_id = ? AND e.status <> 'superseded'
  `).all(recordId) as Array<{ id: string; organization_id?: string | null; sensitive_category?: string | null }>;
  if (evRows.length === 0) return false;
  let hasHiddenLivingSensEv = false;
  for (const ev of evRows) {
    const parts = db.prepare(`
      SELECT COALESCE(pc.is_living, 1) AS is_living
      FROM event_participants ep
      LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
      WHERE ep.event_id = ?
    `).all(String(ev.id)) as Array<{ is_living: number }>;
    const hasLiving = parts.some((p) => Boolean(Number(p.is_living)));
    const hasDead = parts.some((p) => !Boolean(Number(p.is_living)));
    if (hasDead) return false;
    const cat = normalizeSensitiveCategory(ev.sensitive_category);
    if (ev.organization_id && cat && hiddenCats.has(cat) && hasLiving) {
      if (cat === 'party' && isElectionPartyRec) continue;
      hasHiddenLivingSensEv = true;
    }
  }
  return hasHiddenLivingSensEv;
}

const CONF_RANK: Record<string, number> = { doc: 4, fam: 3, prob: 2, mh: 1, unk: 0 };

function bestConf(confs: string[]): string {
  let best = 'unk';
  let bestScore = -1;
  for (const c of confs) {
    const score = CONF_RANK[c] ?? 0;
    if (score > bestScore) {
      bestScore = score;
      best = c;
    }
  }
  return best;
}

function formatYearRange(fromY: number | null, toY: number | null): string {
  if (fromY != null && toY != null) return fromY === toY ? String(fromY) : `${fromY}–${toY}`;
  if (fromY != null) return `${fromY}–`;
  if (toY != null) return `–${toY}`;
  return '';
}

const LIQUIDATION_NAME_RE = /\b(?:v\s+likvidaci|en\s+liquidation|in\s+liquidation)\b/i;

function isOrganizationInLiquidation(name: string): boolean {
  return LIQUIDATION_NAME_RE.test(String(name || ''));
}

function formatPersonOrgYears(
  minYear: number | null,
  maxYear: number | null,
  openEnded: boolean,
  locale: string,
): string {
  if (minYear == null) return '';
  if (openEnded) {
    const t = getDictionary(locale);
    return t.organization.sinceYear.replace('{year}', String(minYear));
  }
  return formatYearRange(minYear, maxYear ?? minYear);
}

function isPersonHiddenRow(row: { is_living?: unknown; privacy?: unknown }): boolean {
  const living = row.is_living == null ? true : Boolean(Number(row.is_living));
  const priv = String(row.privacy || '').trim().toLowerCase();
  return living || (priv !== '' && priv !== 'default');
}

// An event is publicly backed if it has no evidence rows, or at least one non-private record (or unlinked evidence).
const EVENT_PUBLIC_SQL = `(
  NOT EXISTS (SELECT 1 FROM event_evidence ee WHERE ee.event_id = e.id)
  OR EXISTS (
    SELECT 1 FROM event_evidence ee
    LEFT JOIN records r ON r.id = ee.record_id
    WHERE ee.event_id = e.id AND (ee.record_id IS NULL OR COALESCE(r.private, 0) = 0)
  )
)`;

function isOrganizationVisible(
  db: DatabaseSync,
  orgId: string,
  sourcesJson: string | null | undefined,
  cfg: ProjectConfig,
  sensitiveCategory?: string | null,
): boolean {
  const sensCat = sensitiveCategory !== undefined
    ? normalizeSensitiveCategory(sensitiveCategory)
    : getOrgSensitiveCategory(db, orgId);
  const hiddenCats = hiddenSensitiveOrgCategories(cfg);
  const sensHiddenForLiving = Boolean(sensCat && hiddenCats.has(sensCat));
  if (!hideLivingOnWeb(cfg) && !sensHiddenForLiving) return true;
  const hasVisibleOwnMember = Boolean(db.prepare(`
    SELECT 1
    FROM events e
    JOIN event_participants ep ON ep.event_id = e.id
    JOIN persons p ON p.id = ep.person_id
    LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
    WHERE e.organization_id = ? AND e.status <> 'superseded'
      AND ep.role IN (${sqlRoleList(OWN_ROLES)})
      AND COALESCE(pc.is_living, 1) = 0
      AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default'
      AND ${EVENT_PUBLIC_SQL}
    LIMIT 1
  `).get(orgId));
  if (hasVisibleOwnMember) return true;
  const hasPublicOrgEvent = Boolean(db.prepare(`
    SELECT 1
    FROM events e
    WHERE e.organization_id = ? AND e.status <> 'superseded'
      AND NOT EXISTS (SELECT 1 FROM event_participants ep WHERE ep.event_id = e.id)
      AND ${EVENT_PUBLIC_SQL}
    LIMIT 1
  `).get(orgId));
  if (hasPublicOrgEvent) return true;
  const srcIds = parseJson<string[]>(sourcesJson, []).filter((s) => typeof s === 'string' && s);
  if (srcIds.length > 0) {
    const ph = srcIds.map(() => '?').join(',');
    const pubSrcs = db.prepare(`SELECT id FROM records WHERE id IN (${ph}) AND COALESCE(private, 0) = 0`).all(...srcIds) as Array<{ id: string }>;
    const isPartySourceHidden = (sid: string) =>
      sensCat === 'party' && hiddenCats.has('party')
      && recordElectionParty(db, sid) !== null
      && !isElectionPartyVisibleForRecord(db, sid, cfg);
    if (pubSrcs.some((s) => !isRecordHiddenBySensitiveOrg(db, String(s.id), cfg) && !isPartySourceHidden(String(s.id)))) return true;
  }
  const hasAnyLink = Boolean(db.prepare(`
    SELECT 1 FROM events e WHERE e.organization_id = ? AND e.status <> 'superseded' LIMIT 1
  `).get(orgId)) || srcIds.length > 0;
  // An organisation with zero events and zero sources has no private link to leak; otherwise it was exclusively hidden/private.
  return !hasAnyLink;
}

export function isOrganizationSlugHidden(db: DatabaseSync, slugOrId: string, cfg: ProjectConfig): boolean {
  if (!hasOrganizationsTable(db)) return false;
  const hasSens = hasOrgSensitiveCategoryColumn(db);
  const org = db.prepare(`
    SELECT id, sources_json${hasSens ? ', sensitive_category' : ''}
    FROM organizations
    WHERE slug = ? OR id = ? OR id = 'org_' || ?
    LIMIT 1
  `).get(slugOrId, slugOrId, slugOrId) as Record<string, any> | undefined;
  if (!org) return false;
  return !isOrganizationVisible(db, String(org.id), org.sources_json ? String(org.sources_json) : null, cfg, hasSens ? String(org.sensitive_category || '') : undefined);
}

function hasUnrelatedPair(db: DatabaseSync, personIds: string[]): boolean {
  const unique = Array.from(new Set(personIds));
  if (unique.length < 2) return false;
  const adj = new Map<string, string[]>();
  const rows = db.prepare(`
    SELECT from_person_id AS a, to_person_id AS b
    FROM relationships
    WHERE status = 'accepted' AND kind IN ('parent_child', 'couple', 'spouse')
  `).all() as Array<{ a: string; b: string }>;
  for (const r of rows) {
    const a = String(r.a);
    const b = String(r.b);
    let la = adj.get(a);
    if (!la) { la = []; adj.set(a, la); }
    la.push(b);
    let lb = adj.get(b);
    if (!lb) { lb = []; adj.set(b, lb); }
    lb.push(a);
  }
  const targets = new Set(unique);
  const visited = new Set<string>();
  const queue = [unique[0]];
  visited.add(unique[0]);
  let reached = 0;
  while (queue.length > 0) {
    const cur = queue.shift()!;
    if (targets.has(cur)) reached += 1;
    if (reached === targets.size) return false;
    for (const nxt of adj.get(cur) ?? []) {
      if (!visited.has(nxt)) {
        visited.add(nxt);
        queue.push(nxt);
      }
    }
  }
  return reached < targets.size;
}

export function areOrganizationsEnabled(dbPath?: string): boolean {
  return withDb((db) => organizationsEnabledInDb(db, getProjectConfigFromDb(db)), dbPath);
}

export function getProjectConfig(dbPath?: string): ProjectConfig {
  return withDb((db) => {
    const row = db.prepare("SELECT value FROM _meta WHERE key='project_json'").get() as { value?: string } | undefined;
    const raw = parseJson<Partial<ProjectConfig>>(row?.value, {});
    return {
      schema_version: raw.schema_version ?? 1,
      id: raw.id ?? 'family',
      locale: raw.locale ?? 'cs',
      name: raw.name ?? 'Genealogy',
      root_person_id: raw.root_person_id ?? 'I1',
      adapters: raw.adapters ?? ['cz'],
      url_policy: {
        ancestor_prefix: raw.url_policy?.ancestor_prefix ?? '/osoba/',
        relative_prefix: raw.url_policy?.relative_prefix ?? '/pribuzny/',
        house_prefix: raw.url_policy?.house_prefix ?? '/dum/',
        place_prefix: raw.url_policy?.place_prefix ?? '/obec/',
        record_prefix: raw.url_policy?.record_prefix ?? '/zdroj/',
        line_prefix: raw.url_policy?.line_prefix ?? '/rod/',
        organization_prefix: raw.url_policy?.organization_prefix,
      },
      living_policy: raw.living_policy ?? { show_on_web: false, presumed_dead_after_years: 100 },
      lineages: raw.lineages ?? [],
      hypotheses: raw.hypotheses ?? [],
      historical_events: raw.historical_events ?? [],
      branch_redirects: raw.branch_redirects ?? { branches: {}, persons: {} },
      site: raw.site ?? {},
    };
  }, dbPath);
}

export function getPersonUrlsByIds(ids: string[], dbPath?: string): Record<string, string> {
  const clean = ids.filter(Boolean);
  if (clean.length === 0) return {};
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const ph = clean.map(() => '?').join(',');
    const rows = db.prepare(`
      SELECT p.id, p.slug, pc.is_direct_ancestor
      FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
      WHERE p.id IN (${ph})
    `).all(...clean) as Array<Record<string, any>>;
    const out: Record<string, string> = {};
    for (const r of rows) {
      if (!isRestrictedId(r.id)) out[String(r.id)] = personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg)!;
    }
    return out;
  }, dbPath);
}

export function getStats(dbPath?: string) {
  return withDb((db) => {
    const count = (sql: string) => Number((db.prepare(sql).get() as { c: number }).c);
    return {
      persons: count('SELECT COUNT(*) AS c FROM persons'),
      mainFamily: count('SELECT COUNT(*) AS c FROM person_computed WHERE in_main_component=1'),
      directAncestors: count('SELECT COUNT(*) AS c FROM person_computed WHERE is_direct_ancestor=1'),
      records: count('SELECT COUNT(*) AS c FROM records'),
      events: count("SELECT COUNT(*) AS c FROM events WHERE status <> 'superseded'"),
      places: count('SELECT COUNT(*) AS c FROM places'),
      addresses: count('SELECT COUNT(*) AS c FROM addresses'),
      inferredWindows: count('SELECT COUNT(*) AS c FROM person_computed WHERE in_main_component=1 AND birth_year IS NULL AND est_birth_min IS NOT NULL AND est_birth_max IS NOT NULL'),
      openResearch: db.prepare("SELECT public_flag, public_title FROM research_items WHERE public_flag = 1 AND status IS NOT 'uzavreno'")
        .all().filter((row) => publicResearchFields(row, {})).length,
    };
  }, dbPath);
}

export function publicResearchFields(row: Record<string, unknown>, extra: Record<string, unknown>) {
  if (row.public_flag !== 1 || typeof row.public_title !== 'string' || !row.public_title.trim()) return null;
  const remaining = extra.public_remaining;
  return {
    title: row.public_title,
    status: String(row.status || 'k_provereni'),
    next_step: typeof remaining === 'string' && remaining.trim() ? remaining : null,
  };
}

const REGISTER_RECORD_KINDS = new Set([
  'birth',
  'baptism',
  'banns',
  'marriage',
  'death',
  'burial',
  'legitimation',
  'n',
  'o',
  'z',
]);

const NON_REGISTER_VOLUME_KINDS = new Set([
  'database',
  'census',
  'military',
  'military_register',
  'cadastre',
  'succession',
  'fiscal',
  'family_document',
  'family_tree',
  'interview',
  'gravestone',
  'other',
  'index',
  'notarial',
  'external_tree',
  'newspaper',
  'press',
]);

const NON_REGISTER_PORTALS = new Set([
  'family',
  'gedcom',
  'matriky-index',
]);

// Certified certificates or extracts issued from a parish or civil register and stored among family papers.
const CERTIFIED_REGISTER_CERT_RE = /\b(?:rodn(?:y|eho)\s+(?:a\s+krestni(?:ho)?\s+)?listu?|krestni(?:ho)?\s+(?:a\s+rodn(?:y|eho)\s+)?listu?|oddaci(?:ho)?\s+listu?|umrtni(?:ho)?\s+listu?|matricni(?:ho)?\s+(?:vypis|doklad)\w*|vypis\w*\s+z\s+matriky|copie\s+(?:(?:conforme|integrale)\s+)?(?:de\s+l['’]|d['’])acte\s+de\s+(?:naissance|bapteme|mariage|deces|sepulture)|extrait\s+(?:(?:de\s+l['’]|d['’])acte\s+)?de\s+(?:naissance|bapteme|mariage|deces|sepulture)|certificat\s+de\s+(?:naissance|bapteme|mariage|deces|inhumation|sepulture)|(?:birth|baptism|baptismal|marriage|death|burial)\s+certificate|certified\s+copy\s+of\s+(?:birth|baptism|marriage|death|burial))\b/i;

export function isVitalRegisterRecord(rec: {
  recordKind?: string | null;
  volumeKind?: string | null;
  volumePortal?: string | null;
  recordTitle?: string | null;
}): boolean {
  const rk = String(rec.recordKind || '').trim().toLowerCase();
  const vk = String(rec.volumeKind || '').trim().toLowerCase();
  const vp = String(rec.volumePortal || '').trim().toLowerCase();
  if (REGISTER_RECORD_KINDS.has(rk) && !NON_REGISTER_VOLUME_KINDS.has(vk) && !NON_REGISTER_PORTALS.has(vp)) {
    return true;
  }
  const isFamilyDocSource = vk === 'family_document'
    || (vp === 'family' && vk === '')
    || (rk === 'family_document' && !NON_REGISTER_VOLUME_KINDS.has(vk));
  const isCertifiedFamilyDoc = isFamilyDocSource
    && (rk === 'family_document' || rk === 'other' || REGISTER_RECORD_KINDS.has(rk));
  if (isCertifiedFamilyDoc && CERTIFIED_REGISTER_CERT_RE.test(foldAscii(String(rec.recordTitle || '')))) {
    return true;
  }
  return false;
}

export function vitalRegisterDocIds(db: DatabaseSync, personIds: string[]): Set<string> {
  const clean = Array.from(new Set(personIds.filter(Boolean)));
  if (clean.length === 0) return new Set();
  const out = new Set<string>();
  const hasRelEvidence = Boolean(
    db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='relationship_evidence'").get(),
  );
  const checkRows = (rows: Array<{
    person_id: string;
    record_kind?: string | null;
    record_title?: string | null;
    volume_portal?: string | null;
    volume_extra_json?: string | null;
  }>) => {
    for (const row of rows) {
      const pid = String(row.person_id);
      if (out.has(pid)) continue;
      const vExtra = parseJson<Record<string, any> | null>(row.volume_extra_json, null);
      const vKind = vExtra && typeof vExtra === 'object' ? String(vExtra.kind || '') : '';
      if (isVitalRegisterRecord({
        recordKind: row.record_kind,
        volumeKind: vKind,
        volumePortal: row.volume_portal,
        recordTitle: row.record_title,
      })) {
        out.add(pid);
      }
    }
  };
  const chunkSize = 400;
  for (let i = 0; i < clean.length; i += chunkSize) {
    const chunk = clean.slice(i, i + chunkSize);
    const ph = chunk.map(() => '?').join(',');
    const evRows = db.prepare(`
      SELECT DISTINCT ep.person_id, r.kind AS record_kind, r.title AS record_title,
                      v.portal AS volume_portal, v.extra_json AS volume_extra_json
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      JOIN event_evidence ee ON ee.event_id = e.id
      JOIN records r ON r.id = ee.record_id
      LEFT JOIN volumes v ON v.id = r.volume_id
      WHERE ep.person_id IN (${ph})
        AND e.status <> 'superseded'
        AND ee.confidence = 'doc'
    `).all(...chunk) as Array<{
      person_id: string;
      record_kind?: string | null;
      record_title?: string | null;
      volume_portal?: string | null;
      volume_extra_json?: string | null;
    }>;
    checkRows(evRows);

    if (hasRelEvidence) {
      const missing = chunk.filter((id) => !out.has(id));
      if (missing.length > 0) {
        const phM = missing.map(() => '?').join(',');
        const relRows = db.prepare(`
          SELECT DISTINCT rel.from_person_id AS person_id, r.kind AS record_kind, r.title AS record_title,
                          v.portal AS volume_portal, v.extra_json AS volume_extra_json
          FROM relationships rel
          JOIN relationship_evidence re ON re.relationship_id = rel.id
          JOIN records r ON r.id = re.record_id
          LEFT JOIN volumes v ON v.id = r.volume_id
          WHERE rel.status = 'accepted' AND re.confidence = 'doc' AND rel.from_person_id IN (${phM})
          UNION
          SELECT DISTINCT rel.to_person_id AS person_id, r.kind AS record_kind, r.title AS record_title,
                          v.portal AS volume_portal, v.extra_json AS volume_extra_json
          FROM relationships rel
          JOIN relationship_evidence re ON re.relationship_id = rel.id
          JOIN records r ON r.id = re.record_id
          LEFT JOIN volumes v ON v.id = r.volume_id
          WHERE rel.status = 'accepted' AND re.confidence = 'doc' AND rel.to_person_id IN (${phM})
        `).all(...missing, ...missing) as Array<{
          person_id: string;
          record_kind?: string | null;
          record_title?: string | null;
          volume_portal?: string | null;
          volume_extra_json?: string | null;
        }>;
        checkRows(relRows);
      }
    }
  }
  return out;
}

export function getPersonProfile(slugOrId: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    let pRow = db.prepare(`
      SELECT p.*, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule, pc.all_kekules_json,
             pc.is_blood, pc.is_living, pc.derived_status, pc.birth_year, pc.birth_date, pc.birth_place_id, pc.birth_precision, pc.birth_year_end, pc.death_precision, pc.death_year_end,
             pc.death_year, pc.death_date, pc.death_place_id,
             pc.est_birth_min, pc.est_birth_max, pc.est_death_min, pc.est_death_max,
             pc.has_conflict, pc.profile_url
      FROM persons p
      LEFT JOIN person_computed pc ON pc.person_id = p.id
      WHERE p.slug = ? OR p.id = ?
      LIMIT 1
    `).get(slugOrId, slugOrId) as Record<string, any> | undefined;

    if (!pRow) {
      const leg = db
        .prepare('SELECT person_id FROM person_legacy_ids WHERE legacy_id = ? OR legacy_id = ? LIMIT 1')
        .get(slugOrId, `@${slugOrId.replace(/^@|@$/g, '')}@`) as { person_id: string } | undefined;
      if (leg) {
        pRow = db.prepare(`
          SELECT p.*, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule, pc.all_kekules_json,
                 pc.is_blood, pc.is_living, pc.derived_status, pc.birth_year, pc.birth_date, pc.birth_place_id, pc.birth_precision, pc.birth_year_end, pc.death_precision, pc.death_year_end,
                 pc.death_year, pc.death_date, pc.death_place_id,
                 pc.est_birth_min, pc.est_birth_max, pc.est_death_min, pc.est_death_max,
                 pc.has_conflict, pc.profile_url
          FROM persons p
          LEFT JOIN person_computed pc ON pc.person_id = p.id
          WHERE p.id = ?
        `).get(leg.person_id) as Record<string, any> | undefined;
      }
    }
    if (!pRow || isRestrictedId(pRow.id)) return null;

    const pid = String(pRow.id);

    const orgsEnabled = organizationsEnabledInDb(db, cfg);
    const hasOrgsTbl = hasOrganizationsTable(db);
    const hasSensCol = hasOrgsTbl && hasOrgSensitiveCategoryColumn(db);
    const hasYearEndCol = hasEventYearEndColumn(db);
    const evYearEndSel = hasYearEndCol ? 'e.year_end' : 'NULL AS year_end';
    const evYearOrder = hasYearEndCol ? 'COALESCE(e.year, e.year_end, 9999)' : 'COALESCE(e.year, 9999)';
    const hiddenSensCats = hiddenSensitiveOrgCategories(cfg);
    const personIsLiving = pRow.is_living == null ? true : Boolean(Number(pRow.is_living));
    // Events with place, address, organisation, and evidence
    const rawEvRows = (hasOrgsTbl
      ? db.prepare(`
        SELECT e.id, e.kind, e.status, e.date_iso, e.year, ${evYearEndSel}, e.precision,
               e.orig_calendar, e.orig_date, e.place_id, e.address_id, e.occupation, e.detail, e.conflict_note,
               e.organization_id, e.organization_role,
               ep.role, ep.occupation AS role_occupation, ep.age_text AS role_age,
               pl.name AS place_name, pl.lat AS place_lat, pl.lon AS place_lon, pl.extra_json AS place_extra_json,
               ad.label AS address_label, ad.house_number AS address_number, ad.extra_json AS address_extra_json,
               o.slug AS org_slug, o.name AS org_name, o.kind AS org_kind, o.to_year AS org_to_year, o.sources_json AS org_sources_json,
               ${hasSensCol ? 'o.sensitive_category' : "''"} AS org_sensitive_category
        FROM event_participants ep
        JOIN events e ON e.id = ep.event_id
        LEFT JOIN places pl ON pl.id = e.place_id
        LEFT JOIN addresses ad ON ad.id = e.address_id
        LEFT JOIN organizations o ON o.id = e.organization_id
        WHERE ep.person_id = ?
        ORDER BY ${evYearOrder}, COALESCE(e.date_iso, '9999'), e.id
      `).all(pid)
      : db.prepare(`
        SELECT e.id, e.kind, e.status, e.date_iso, e.year, ${evYearEndSel}, e.precision,
               e.orig_calendar, e.orig_date, e.place_id, e.address_id, e.occupation, e.detail, e.conflict_note,
               NULL AS organization_id, NULL AS organization_role,
               ep.role, ep.occupation AS role_occupation, ep.age_text AS role_age,
               pl.name AS place_name, pl.lat AS place_lat, pl.lon AS place_lon, pl.extra_json AS place_extra_json,
               ad.label AS address_label, ad.house_number AS address_number, ad.extra_json AS address_extra_json,
               NULL AS org_slug, NULL AS org_name, NULL AS org_kind, NULL AS org_to_year, NULL AS org_sources_json,
               '' AS org_sensitive_category
        FROM event_participants ep
        JOIN events e ON e.id = ep.event_id
        LEFT JOIN places pl ON pl.id = e.place_id
        LEFT JOIN addresses ad ON ad.id = e.address_id
        WHERE ep.person_id = ?
        ORDER BY ${evYearOrder}, COALESCE(e.date_iso, '9999'), e.id
      `).all(pid)) as Array<Record<string, any>>;
    const hiddenEvIdsForPerson = new Set<string>();
    const strippedOrgEvIds = new Set<string>();
    const evRows = rawEvRows.filter((e) => {
      if (!personIsLiving || !e.organization_id) return true;
      const cat = normalizeSensitiveCategory(e.org_sensitive_category);
      if (cat && hiddenSensCats.has(cat)) {
        const eid = String(e.id);
        if (cat === 'party' && eventHasElectionPartyRecord(db, eid)) {
          strippedOrgEvIds.add(eid);
          return true;
        }
        hiddenEvIdsForPerson.add(eid);
        return false;
      }
      return true;
    });

    const hiddenRecsForPersonOnly = new Set<string>();
    if (hiddenEvIdsForPerson.size > 0) {
      const phH = Array.from(hiddenEvIdsForPerson).map(() => '?').join(',');
      const hiddenRecCandidates = new Set(
        (db.prepare(`SELECT DISTINCT record_id FROM event_evidence WHERE event_id IN (${phH}) AND record_id IS NOT NULL`).all(...Array.from(hiddenEvIdsForPerson)) as Array<{ record_id: string }>).map((r) => String(r.record_id)),
      );
      const visibleEvIds = evRows.map((e) => String(e.id));
      const visibleRecIds = new Set<string>();
      if (visibleEvIds.length > 0) {
        const phV = visibleEvIds.map(() => '?').join(',');
        for (const r of db.prepare(`SELECT DISTINCT record_id FROM event_evidence WHERE event_id IN (${phV}) AND record_id IS NOT NULL`).all(...visibleEvIds) as Array<{ record_id: string }>) {
          visibleRecIds.add(String(r.record_id));
        }
      }
      for (const rid of hiddenRecCandidates) {
        if (!visibleRecIds.has(rid)) hiddenRecsForPersonOnly.add(rid);
      }
    }

    const evIds = evRows.map((r) => String(r.id));
    const evEvidenceMap = new Map<string, Array<{ record_id: string | null; confidence: string; title: string | null }>>();
    const evElectionPartyMap = new Map<string, NonNullable<ReturnType<typeof extractElectionParty>>>();
    const showPersonElectionParty = !personIsLiving || !hiddenSensCats.has('party');
    const hasRecExtraCol = hasRecordExtraJsonColumn(db);
    if (evIds.length > 0) {
      const placeholders = evIds.map(() => '?').join(',');
      const srcRows = db.prepare(`
        SELECT ee.event_id, ee.record_id, ee.confidence, r.title,
               ${hasRecExtraCol ? 'r.extra_json' : "'{}'"} AS rec_extra_json
        FROM event_evidence ee
        LEFT JOIN records r ON r.id = ee.record_id
        WHERE ee.event_id IN (${placeholders})
      `).all(...evIds) as Array<Record<string, any>>;
      for (const s of srcRows) {
        if (s.record_id && isRecordHiddenBySensitiveOrg(db, String(s.record_id), cfg)) continue;
        const ep = extractElectionParty(parseJson<Record<string, any>>(s.rec_extra_json, {}));
        const eid = String(s.event_id);
        if (ep && !evElectionPartyMap.has(eid)) {
          evElectionPartyMap.set(eid, ep);
        }
        const recTitle = s.title != null
          ? (ep && showPersonElectionParty ? formatElectionPartyTitle(String(s.title), ep) : String(s.title))
          : null;
        const list = evEvidenceMap.get(eid) ?? [];
        list.push({ record_id: s.record_id ?? null, confidence: String(s.confidence), title: recTitle });
        evEvidenceMap.set(eid, list);
      }
    }

    // Whose events these are, for the ones the person is only linked to
    const principalsMap = new Map<string, Array<{ id: string; full_name: string; profile_url: string }>>();
    const linkedIds = evRows.filter((r) => !isOwnRole(r.role)).map((r) => String(r.id));
    if (linkedIds.length > 0) {
      const ph = linkedIds.map(() => '?').join(',');
      const prRows = db.prepare(`
        SELECT ep.event_id, p.id, p.slug, p.full_name, pc.is_direct_ancestor
        FROM event_participants ep
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE ep.event_id IN (${ph}) AND ep.role IN (${sqlRoleList(OWN_ROLES)}) AND ep.person_id <> ?
        ORDER BY ep.event_id, CASE ep.role WHEN 'groom' THEN 0 WHEN 'bride' THEN 1 ELSE 2 END, p.full_name
      `).all(...linkedIds, pid) as Array<Record<string, any>>;
      for (const r of prRows) {
        const list = principalsMap.get(String(r.event_id)) ?? [];
        if (!list.some((x) => x.id === String(r.id))) {
          list.push({
            id: String(r.id),
            full_name: String(r.full_name || r.id),
            profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
          });
        }
        principalsMap.set(String(r.event_id), list);
      }
    }

    const orgVisCache = new Map<string, boolean>();
    const orgVisible = (oid: string | null, sourcesJson: string | null, sensCat?: string | null) => {
      if (!orgsEnabled || !oid) return false;
      let v = orgVisCache.get(oid);
      if (v === undefined) {
        v = isOrganizationVisible(db, oid, sourcesJson, cfg, sensCat);
        orgVisCache.set(oid, v);
      }
      return v;
    };

    const allEvents = evRows.map((e) => {
      const eid = String(e.id);
      const oid = strippedOrgEvIds.has(eid) ? null : (e.organization_id ? String(e.organization_id) : null);
      const showOrg = Boolean(
        oid && e.org_name
        && orgVisible(oid, e.org_sources_json ? String(e.org_sources_json) : null, e.org_sensitive_category ? String(e.org_sensitive_category) : '')
      );
      const epForEv = String(e.kind) === 'membership' ? evElectionPartyMap.get(eid) : undefined;
      const evDetail = epForEv && showPersonElectionParty
        ? formatElectionPartyEventDetail(String(e.detail || ''), epForEv)
        : String(e.detail || '');
      return {
      id: eid,
      kind: String(e.kind),
      status: String(e.status),
      role: String(e.role),
      date_iso: e.date_iso ? String(e.date_iso) : null,
      year: e.year != null ? Number(e.year) : null,
      year_end: e.year_end != null ? Number(e.year_end) : null,
      precision: String(e.precision || 'unknown'),
      orig_calendar: String(e.orig_calendar || 'gregorian'),
      orig_date: String(e.orig_date || ''),
      place_id: e.place_id ? String(e.place_id) : null,
      place_name: e.place_name ? String(e.place_name) : null,
      place_url: e.place_id ? `${cfg.url_policy.place_prefix}${placeSlug(String(e.place_id), parseJson(e.place_extra_json, {}))}/` : null,
      place_lat: e.place_lat != null ? Number(e.place_lat) : null,
      place_lon: e.place_lon != null ? Number(e.place_lon) : null,
      address_id: e.address_id ? String(e.address_id) : null,
      address_label: e.address_label ? String(e.address_label) : null,
      address_url: e.address_id ? `${cfg.url_policy.house_prefix}${addressSlug(String(e.address_id), parseJson(e.address_extra_json, {}))}/` : null,
      organization_id: showOrg ? oid : null,
      organization_name: showOrg ? String(e.org_name) : null,
      organization_kind: showOrg && e.org_kind ? String(e.org_kind) : null,
      organization_url: showOrg && oid
        ? organizationUrl(oid, e.org_slug ? String(e.org_slug) : null, cfg)
        : null,
      organization_role: showOrg && e.organization_role ? String(e.organization_role) : null,
      organization_to_year: showOrg && e.org_to_year != null ? Number(e.org_to_year) : null,
      // The event's own trade belongs to its principal, not to a linked father or witness
      occupation: e.role_occupation || (isOwnRole(e.role) ? e.occupation : null) || null,
      age_text: e.role_age ? String(e.role_age) : null,
      detail: evDetail,
      conflict_note: String(e.conflict_note || ''),
      evidence: evEvidenceMap.get(String(e.id)) ?? [],
      principals: principalsMap.get(String(e.id)) ?? [],
      };
    });
    // Own events make up the person's life; linked events are other people's records naming them
    const events = mergeSameDayEvents(allEvents.filter((e) => isOwnRole(e.role)));
    const linkedEvents = allEvents.filter((e) => !isOwnRole(e.role));
    // Whom each own marriage was with, by event id
    const weddings: Record<string, string[]> = {};
    for (const r of db.prepare(`SELECT o.event_id, o.person_id FROM event_participants s JOIN events e ON e.id = s.event_id AND e.kind = 'marriage'
      JOIN event_participants o ON o.event_id = s.event_id AND o.person_id <> s.person_id AND o.role IN ('groom', 'bride', 'principal')
      WHERE s.person_id = ? AND s.role IN ('groom', 'bride', 'principal')`).all(pid)) (weddings[String(r.event_id)] ??= []).push(String(r.person_id));

    // Deduplicated occupations across both explicit `occupation` events and participant roles
    const occupations: string[] = [];
    const seenOcc = new Set<string>();
    const addOcc = (raw: string | null | undefined) => {
      const val = String(raw || '').trim();
      if (!val) return;
      const key = val.toLowerCase();
      if (seenOcc.has(key)) return;
      seenOcc.add(key);
      occupations.push(val);
    };
    for (const ev of allEvents) {
      if (ev.status === 'superseded') continue;
      if (ev.kind === 'occupation') addOcc(isOwnRole(ev.role) ? (ev.occupation || ev.detail) : ev.occupation);
      else if (ev.kind !== 'membership' && ev.occupation) addOcc(ev.occupation);
    }

    // Deduplicated organisations across own accepted/disputed events (strip shown on PersonProfile when >= 2)
    const orgMap = new Map<string, {
      id: string; name: string; kind: string; url: string; toYear: number | null; roles: string[];
      minYear: number | null; maxYear: number | null; hasOpenMembership: boolean;
    }>();
    if (orgsEnabled) {
      for (const ev of allEvents) {
        if (ev.status === 'superseded' || !isOwnRole(ev.role) || !ev.organization_id || !ev.organization_name || !ev.organization_url) continue;
        let entry = orgMap.get(ev.organization_id);
        if (!entry) {
          entry = {
            id: ev.organization_id,
            name: ev.organization_name,
            kind: ev.organization_kind || 'other',
            url: ev.organization_url,
            toYear: ev.organization_to_year ?? null,
            roles: [],
            minYear: null,
            maxYear: null,
            hasOpenMembership: false,
          };
          orgMap.set(ev.organization_id, entry);
        }
        const roleTxt = String(ev.organization_role || ev.occupation || '').trim();
        if (roleTxt && !entry.roles.some((r) => r.toLowerCase() === roleTxt.toLowerCase())) {
          entry.roles.push(roleTxt);
        }
        for (const y of [ev.year, ev.year_end]) {
          if (y != null) {
            entry.minYear = entry.minYear == null ? y : Math.min(entry.minYear, y);
            entry.maxYear = entry.maxYear == null ? y : Math.max(entry.maxYear, y);
          }
        }
        if (
          ev.kind === 'membership'
          && ev.year != null
          && ev.year_end == null
          && personIsLiving
          && entry.toYear == null
          && !isSingleElectionEvent(ev)
        ) {
          entry.hasOpenMembership = true;
        }
      }
    }
    const organizations = Array.from(orgMap.values())
      .sort((a, b) => (a.minYear ?? 9999) - (b.minYear ?? 9999) || a.name.localeCompare(b.name))
      .map((o) => ({
        id: o.id,
        name: o.name,
        kind: o.kind,
        url: o.url,
        roles: o.roles,
        years: formatPersonOrgYears(o.minYear, o.maxYear, o.hasOpenMembership, cfg.locale),
      }));

    // Houses / addresses derived strictly from events (100% consistent with house pages!)
    const addressMap = new Map<string, { id: string; label: string; place_id: string | null; place_name: string | null; url: string }>();
    for (const ev of allEvents) {
      if (PRESENT_ROLES.has(ev.role)) continue; // house pages leave out godparents, witnesses, officiants
      if (ev.status !== 'superseded' && ev.address_id && !addressMap.has(ev.address_id)) {
        addressMap.set(ev.address_id, {
          id: ev.address_id,
          label: [ev.place_name, ev.address_label].filter(Boolean).join(' '),
          place_id: ev.place_id,
          place_name: ev.place_name,
          url: ev.address_url || `${cfg.url_policy.house_prefix}${addressSlug(ev.address_id)}/`,
        });
      }
    }

    // Family relationships
    const makeSummary = (row: Record<string, any>): PersonSummary => ({
      id: String(row.id),
      slug: row.slug ? String(row.slug) : null,
      full_name: String(row.full_name || row.id),
      sex: String(row.sex || 'U'),
      is_direct_ancestor: Boolean(row.is_direct_ancestor),
      primary_kekule: row.primary_kekule != null ? Number(row.primary_kekule) : null,
      is_living: row.is_living == null || Boolean(row.is_living), // nothing known counts as living, as in the books
      derived_status: String(row.derived_status || 'unk'),
      birth_year: row.birth_year != null ? Number(row.birth_year) : null,
      death_year: row.death_year != null ? Number(row.death_year) : null,
      years: personYears(row, cfg.locale),
      profile_url: personUrl({ id: String(row.id), slug: row.slug ? String(row.slug) : null, is_direct_ancestor: row.is_direct_ancestor }, cfg),
    });

    const parentRows = db.prepare(`
      SELECT r.id AS rel_id, r.role, r.proof_json, p.id, p.slug, p.full_name, p.sex,
             pc.is_direct_ancestor, pc.primary_kekule, pc.is_living, pc.derived_status, ${YEAR_COLUMNS}
      FROM relationships r
      JOIN persons p ON p.id = r.from_person_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
      WHERE r.to_person_id = ? AND r.kind = 'parent_child' AND r.status = 'accepted'
      ORDER BY CASE r.role WHEN 'father' THEN 0 WHEN 'mother' THEN 1 ELSE 2 END
    `).all(pid) as Array<Record<string, any>>;

    const parentRelIds = parentRows.map((r) => String(r.rel_id));
    const proofRecIds = new Set<string>();
    const proofRecs: Array<{ id: string; title: string; date_text: string; href: string }> = [];
    if (parentRelIds.length > 0) {
      const phR = parentRelIds.map(() => '?').join(',');
      const prEvRows = db.prepare(`
        SELECT DISTINCT re.record_id, r.title, r.date_text
        FROM relationship_evidence re
        JOIN records r ON r.id = re.record_id
        WHERE re.relationship_id IN (${phR}) AND re.record_id IS NOT NULL
      `).all(...parentRelIds) as Array<Record<string, any>>;
      for (const rr of prEvRows) {
        const rid = String(rr.record_id);
        proofRecIds.add(rid);
        proofRecs.push({
          id: rid,
          title: String(rr.title || rid),
          date_text: String(rr.date_text || ''),
          href: `${cfg.url_policy.record_prefix}${rid}/`,
        });
      }
    }

    const parents = parentRows.map((r) => ({
      role: String(r.role),
      proof: parseJson<{ matching_facts?: string[]; summary?: string } | null>(r.proof_json, null),
      person: makeSummary(r),
    }));
    const parentProofObj = parents.find((p) => p.proof && (p.proof.summary || p.proof.matching_facts?.length))?.proof ?? null;
    const parentProof = parentProofObj ? { ...parentProofObj, records: proofRecs } : null;

    const childRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex,
             pc.is_direct_ancestor, pc.primary_kekule, pc.is_living, pc.derived_status, ${YEAR_COLUMNS}
      FROM relationships r
      JOIN persons p ON p.id = r.to_person_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
      WHERE r.from_person_id = ? AND r.kind = 'parent_child' AND r.status = 'accepted'
      ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
    `).all(pid) as Array<Record<string, any>>;
    const children = childRows.map(makeSummary);

    const partnerRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex,
             pc.is_direct_ancestor, pc.primary_kekule, pc.is_living, pc.derived_status, ${YEAR_COLUMNS}
      FROM (
        SELECT to_person_id AS partner_id FROM relationships WHERE from_person_id = ? AND kind = 'couple' AND status = 'accepted'
        UNION
        SELECT from_person_id AS partner_id FROM relationships WHERE to_person_id = ? AND kind = 'couple' AND status = 'accepted'
      ) u
      JOIN persons p ON p.id = u.partner_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
      ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
    `).all(pid, pid) as Array<Record<string, any>>;
    const partners = partnerRows.map(makeSummary);

    const parentIds = parents.map((par) => par.person.id);
    let siblings: PersonSummary[] = [];
    if (parentIds.length > 0) {
      const ph = parentIds.map(() => '?').join(',');
      const siblingRows = db.prepare(`
        SELECT DISTINCT p.id, p.slug, p.full_name, p.sex,
               pc.is_direct_ancestor, pc.primary_kekule, pc.is_living, pc.derived_status, ${YEAR_COLUMNS}
        FROM relationships r
        JOIN persons p ON p.id = r.to_person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE r.from_person_id IN (${ph}) AND r.kind = 'parent_child' AND r.status = 'accepted' AND r.to_person_id <> ?
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(...parentIds, pid) as Array<Record<string, any>>;
      siblings = siblingRows.map(makeSummary);
    }

    // Linked records across all roles (with scans, red highlight boxes & transcriptions!)
    const recRows = db.prepare(`
      SELECT DISTINCT r.id, r.volume_id, r.scan, r.kind, r.date_iso, r.year, r.date_text,
             r.title, r.summary, r.url, r.orig_text, r.translation_text, r.boxes_json, r.diffs_json, r.extraction_state, r.private,
             r.reading_confidence, r.reading_review, r.reading_note, r.cause_of_death_json,
             ${hasRecExtraCol ? 'r.extra_json' : "'{}'"} AS rec_extra_json,
             pr.role, pr.confidence,
             v.archive, v.portal, v.title AS volume_title, v.extra_json AS volume_extra_json
      FROM person_records pr
      JOIN records r ON r.id = pr.record_id
      LEFT JOIN volumes v ON v.id = r.volume_id
      WHERE pr.person_id = ?
      ORDER BY COALESCE(r.year, 9999), COALESCE(r.date_iso, '9999'), r.id
    `).all(pid) as Array<Record<string, any>>;

    // Prefer direct records (event/legacy_link) over relationship_proof-only records so parent-proof records
    // don't clutter the person's own Zápisy z matrik unless also directly linked to this person!
    const directRecIds = new Set<string>();
    for (const r of recRows) {
      if (String(r.role) !== 'relationship_proof') directRecIds.add(String(r.id));
    }

    const mediaRoot = resolveMediaRoot();
    const seenRecIds = new Set<string>();
    const records: Array<any> = [];
    for (const r of recRows) {
      const rid = String(r.id);
      if (seenRecIds.has(rid)) continue;
      if (isRecordHiddenBySensitiveOrg(db, rid, cfg) || hiddenRecsForPersonOnly.has(rid)) continue;
      if (String(r.role) === 'relationship_proof' && directRecIds.size > 0 && !directRecIds.has(rid)) continue;
      seenRecIds.add(rid);
      const epRec = extractElectionParty(parseJson<Record<string, any>>(r.rec_extra_json, {}));
      const recTitle = epRec && showPersonElectionParty
        ? formatElectionPartyTitle(String(r.title || rid), epRec)
        : String(r.title || rid);
      const recSummary = epRec && showPersonElectionParty
        ? formatElectionPartySummary(String(r.summary || ''), epRec)
        : String(r.summary || '');
      records.push({
        id: rid,
        title: recTitle,
        kind: String(r.kind || 'other'),
        date_iso: r.date_iso ? String(r.date_iso) : null,
        date_text: String(r.date_text || ''),
        summary: recSummary,
        orig_text: String(r.orig_text || ''),
        translation_text: String(r.translation_text || ''),
        boxes: parseJson<number[][]>(r.boxes_json, []),
        diffs: parseJson<Array<{ co?: string; plati?: string; cte?: string }>>(r.diffs_json, []),
        volume_title: String(r.volume_title || r.volume_id || ''),
        volume_kind: String(parseJson<Record<string, any>>(r.volume_extra_json, {}).kind || ''),
        archive: String(r.archive || ''),
        portal: String(r.portal || ''),
        scan: String(r.scan || ''),
        url: sanitizeRecordUrl(r.url),
        role: String(r.role || ''),
        confidence: String(r.confidence || 'unk'),
        extraction_state: String(r.extraction_state || 'complete'),
        reading_confidence: String(r.reading_confidence || ''),
        reading_review: String(r.reading_review || ''),
        reading_note: String(r.reading_note || ''),
        cause_of_death: r.private ? null : parseJson<Record<string, string> | null>(r.cause_of_death_json, null),
        ...recordMediaFlags(mediaRoot, rid, r.private),
        href: `${cfg.url_policy.record_prefix}${rid}/`,
      });
    }

    // Recurring godparents (>=2 baptisms of the person's children among linked birth/baptism records)
    const foldName = (s: string) =>
      String(s || '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/\s+/g, ' ')
        .trim();
    const ownBirthYear = pRow.birth_year != null ? Number(pRow.birth_year) : null;
    const ownBirthDate = pRow.birth_date ? String(pRow.birth_date) : null;
    const ownGivenFold = foldName(String(pRow.given_name || String(pRow.full_name || '').split(/\s+/)[0] || ''));
    const gpMap = new Map<string, { name: string; records: Array<{ key: string; child: string; year: number | null; href: string }> }>();
    for (const rec of records) {
      if (rec.kind !== 'birth' && rec.kind !== 'baptism' && rec.kind !== 'N') continue;
      const orig = rec.orig_text || '';
      const nameMatch = orig.match(/^\[Jméno\]\s*(.*)$/m);
      const childRaw = nameMatch ? nameMatch[1].replace(/\([^)]*\)/g, ' ') : '';
      const childWord = (childRaw.split(/[;,(]/)[0] || '').trim().split(/\s+/)[0] || '';
      const ym = String(rec.date_text || rec.date_iso || '').match(/\d{4}/);
      const recYear = ym ? Number(ym[0]) : null;
      const isOwnBirth =
        (ownBirthDate && rec.date_iso && rec.date_iso === ownBirthDate) ||
        (ownBirthYear != null && recYear != null && recYear === ownBirthYear && (!childWord || foldName(childWord) === ownGivenFold)) ||
        (!ownBirthYear && childWord && ownGivenFold && foldName(childWord) === ownGivenFold);
      if (isOwnBirth) continue;
      const names: string[] = [];
      if (orig) {
        const reGp = /^\[Kmot(?:r|ra|ři)\]\s*(.*)$/gm;
        let gm: RegExpExecArray | null;
        while ((gm = reGp.exec(orig)) !== null) {
          const head = (gm[1] || '').split(',')[0] || '';
          for (const part of head.split(' a ')) {
            const clean = part.trim();
            if (clean) names.push(clean);
          }
        }
      }
      for (const nm of names) {
        const fk = foldName(nm);
        if (!fk) continue;
        let entry = gpMap.get(fk);
        if (!entry) {
          entry = { name: nm, records: [] };
          gpMap.set(fk, entry);
        }
        if (!entry.records.some((x) => x.key === rec.id)) {
          entry.records.push({ key: rec.id, child: childWord, year: recYear, href: rec.href });
        }
      }
    }
    const godparents = Array.from(gpMap.values())
      .filter((g) => g.records.length >= 2)
      .map((g) => ({
        name: g.name,
        count: g.records.length,
        records: g.records.sort((a, b) => (a.year ?? 0) - (b.year ?? 0)),
      }));

    // Family documents (dokumenty.json -> documents)
    /** Where the photo's page starts for this person, null when it has none, and their face when it is certain. */
    const ownFace = (json: unknown): { start: string | null; face: number[] | null } => {
      const faces = storedFaces(json);
      const own = faces.filter((f) => f.person_id === pid).sort((a, b) => Number(a.uncertain ?? false) - Number(b.uncertain ?? false))[0];
      return { start: faces.length ? own?.id ?? '' : null, face: own && !own.uncertain ? own.box : null };
    };
    const docRows = db.prepare(`
      SELECT d.id, d.caption, EXISTS (SELECT 1 FROM document_persons o LEFT JOIN person_computed oc ON oc.person_id = o.person_id
        WHERE o.document_id = d.id AND coalesce(oc.is_living, 1) <> 0) AS with_living
      FROM document_persons dp
      JOIN documents d ON d.id = dp.document_id
      WHERE dp.person_id = ?
      ORDER BY d.id
    `).all(pid) as Array<Record<string, any>>;
    const documents = docRows.map((d) => ({
      id: String(d.id),
      caption: String(d.caption || ''),
      with_living: Boolean(d.with_living),
      has_img: Boolean(mediaFile(mediaRoot, 'crops', `${d.id}.jpg`)),
      img: `/img/${d.id}.jpg`,
      full: mediaFile(mediaRoot, 'sources', `${d.id}.jpg`) ? `/sources/${d.id}.jpg` : `/img/${d.id}.jpg`,
      ...ownFace(photoRows(db, String(d.id))[0]?.marks_json),
    })).map(({ start, ...d }) => ({ ...d, page: start == null || !d.has_img ? null : `${getRoutes(cfg.locale).photoPrefix}${d.id}/${start && `#${start}`}` }));

    // Map points from the same own accepted events as the life line, so pins and line match
    const mapPointMap = new Map<string, { place_id: string; name: string; lat: number; lon: number; years: number[]; url: string }>();
    for (const ev of events) {
      if (ev.status === 'accepted' && ev.place_id && ev.place_lat != null && ev.place_lon != null) {
        let pt = mapPointMap.get(ev.place_id);
        if (!pt) {
          pt = {
            place_id: ev.place_id,
            name: ev.place_name || ev.place_id,
            lat: ev.place_lat,
            lon: ev.place_lon,
            years: [],
            url: ev.place_url || `${cfg.url_policy.place_prefix}${placeSlug(ev.place_id)}/`,
          };
          mapPointMap.set(ev.place_id, pt);
        }
        // Same year fallback as the life line (includes end-year-only events)
        const y = eventTimelineYear(ev);
        if (y != null && !pt.years.includes(y)) pt.years.push(y);
      }
    }
    const mapPoints = Array.from(mapPointMap.values()).map((pt) => ({
      ...pt,
      years: pt.years.sort((a, b) => a - b),
    }));

    // Ancestry breadcrumbs, lineage chip, and 4-gen pedigree tree for direct ancestors
    const allKekules = parseJson<number[]>(pRow.all_kekules_json, []);
    const primaryKekule = pRow.primary_kekule != null ? Number(pRow.primary_kekule) : null;
    let ancestryPath: Array<{ k: number; full_name: string; years: string; url: string; current: boolean }> = [];
    let lineage: { slug: string; name: string; color: string; url: string } | null = null;
    let pedigree: Record<number, { k: number; full_name: string; years: string; url: string; step: Step; uncertain: boolean; end: LineEnd | null }> = {};
    let pedigreeSummary: { ancestors: number; uncertain: number; weakest: { name: string; who: string; step: Step; behind: number; beyond: number } | null } | null = null;

    if (primaryKekule != null) {
      // Path from k=1 up to primaryKekule
      const pathKs: number[] = [];
      let curK = primaryKekule;
      while (curK >= 1) {
        pathKs.push(curK);
        curK = Math.floor(curK / 2);
      }
      pathKs.reverse();

      // 4-generation pedigree slots relative to primaryKekule (0..3 gens above -> 1..15 slots)
      const pedSlotKs: Array<{ slot: number; k: number }> = [];
      for (let slot = 1; slot <= 15; slot++) {
        // slot 1 = self, slot 2 = 2*k, slot 3 = 2*k+1, etc.
        let k = primaryKekule;
        const bits = slot.toString(2).slice(1);
        for (const b of bits) {
          k = b === '0' ? 2 * k : 2 * k + 1;
        }
        pedSlotKs.push({ slot, k });
      }

      const neededKs = Array.from(new Set([...pathKs, ...pedSlotKs.map((x) => x.k)]));
      const phK = neededKs.map(() => '?').join(',');
      const ancRows = db.prepare(`
        SELECT p.id, p.slug, p.full_name, pc.primary_kekule, pc.all_kekules_json,
               pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
        FROM persons p
        JOIN person_computed pc ON pc.person_id = p.id
        WHERE pc.primary_kekule IN (${phK})
      `).all(...neededKs) as Array<Record<string, any>>;

      const byK = new Map<number, Record<string, any>>();
      for (const ar of ancRows) {
        const ks = parseJson<number[]>(ar.all_kekules_json, [Number(ar.primary_kekule)]);
        for (const kv of ks) byK.set(kv, ar);
      }
      // Also catch implex ancestors whose primary_kekule wasn't in neededKs
      const missingKs = neededKs.filter((k) => !byK.has(k));
      if (missingKs.length > 0) {
        for (const ar of db.prepare(`
          SELECT p.id, p.slug, p.full_name, pc.primary_kekule, pc.all_kekules_json,
                 pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
          FROM persons p JOIN person_computed pc ON pc.person_id = p.id
          WHERE pc.is_direct_ancestor = 1
        `).all() as Array<Record<string, any>>) {
          const ks = parseJson<number[]>(ar.all_kekules_json, []);
          for (const kv of ks) {
            if (!byK.has(kv)) byK.set(kv, ar);
          }
        }
      }

      ancestryPath = pathKs
        .filter((k) => byK.has(k))
        .map((k) => {
          const r = byK.get(k)!;
          return {
            k,
            full_name: String(r.full_name),
            years: personYears(r, cfg.locale),
            url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg),
            current: k === primaryKekule,
          };
        });

      const steps = pedigreeSteps(db, pid);
      const drawn = new Set<string>();
      for (const { slot, k } of pedSlotKs) {
        const r = byK.get(k);
        if (r) {
          const child = byK.get(Math.floor(k / 2));
          drawn.add(String(r.id));
          pedigree[slot] = {
            k,
            full_name: String(r.full_name),
            years: personYears(r, cfg.locale),
            url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg),
            step: publicStep((slot > 1 && steps.up.get(String(child?.id))?.find((s) => s.parent === String(r.id))?.step) || 'hidden'),
            uncertain: steps.uncertain.has(String(r.id)) && !isRestrictedId(r.id),
            end: steps.ends.get(String(r.id)) ?? null,
          };
        }
      }
      if (steps.ancestors.size > 0) {
        const roles = db.prepare("SELECT role FROM relationships WHERE kind = 'parent_child' AND status = 'accepted' AND from_person_id = ? AND to_person_id = ?");
        const weak = weakestStep(steps, pid, (child, parent) => {
          const role = roles.all(parent, child).map((x) => String(x.role)).find((x) => x === 'father' || x === 'mother');
          return (role as 'father' | 'mother') ?? null;
        });
        const name = weak && db.prepare('SELECT full_name FROM persons WHERE id = ?').get(weak.child)?.full_name;
        // Hidden people are not counted: a number that moves with them would tell how sure their link is.
        const shown = (ids: Iterable<string>) => [...ids].filter((id) => !isRestrictedId(id));
        pedigreeSummary = {
          ancestors: shown(steps.ancestors).length,
          uncertain: shown(steps.uncertain).length,
          weakest: weak && name ? { name: String(name), who: weak.roles.length === 1 ? weak.roles[0] : 'parents', step: weak.step,
            behind: shown(weak.behind).length, beyond: shown(weak.behind).filter((id) => !drawn.has(id)).length } : null,
        };
      }

      let lk = primaryKekule;
      while (lk >= 16) lk = Math.floor(lk / 2);
      const foundLine = (cfg.lineages ?? []).find((l) => Number(l.legacy_k) === lk);
      if (foundLine) {
        lineage = {
          slug: foundLine.slug,
          name: foundLine.name,
          color: foundLine.color || '#8a5a2b',
          url: `${cfg.url_policy.line_prefix}${foundLine.slug}/`,
        };
      }
    }

    // What the person's records still lack, for people in the connected family who are not living
    const num = (v: unknown) => (v != null ? Number(v) : null);
    const gaps = Number(pRow.in_main_component) === 1
      ? personGaps({
        isLiving: Boolean(pRow.is_living),
        birthYear: num(pRow.birth_year),
        estBirthMin: num(pRow.est_birth_min),
        estBirthMax: num(pRow.est_birth_max),
        currentYear: new Date().getFullYear(),
        events: allEvents.map((e) => ({ ...e, documented: e.evidence.length > 0 })),
        parentRoles: parents.map((par) => par.role),
        partnerCount: partners.length,
        childBirthYears: children.map((c) => c.birth_year ?? null),
      })
      : [];

    const window = isUsefulBirthWindow(num(pRow.est_birth_min), num(pRow.est_birth_max)) ? { from: Number(pRow.est_birth_min), to: Number(pRow.est_birth_max) } : null;
    const recorded = (kind: 'birth' | 'death') => ({ year: num(pRow[`${kind}_year`]), end: num(pRow[`${kind}_year_end`]), precision: String(pRow[`${kind}_precision`] || '') });
    const marriages = allEvents.filter((e) => e.kind === 'marriage' && e.status === 'accepted' && ['groom', 'bride', 'principal'].includes(e.role))
      .map((e) => likelyYears({ year: e.year, end: e.year_end, precision: e.precision })).filter((y) => y != null);
    const searches = personSearches(db, pid, {
      birth: likelyYears(recorded('birth'), window),
      marriage: marriages.length ? { from: Math.min(...marriages.map((y) => y.from)), to: Math.max(...marriages.map((y) => y.to)) } : null,
      death: likelyYears(recorded('death')),
    }, PUBLIC_LOG_KINDS);

    // Migration copies a card to each relative's side_text without its linked IDs.
    // Recover them from the anchor. Any one of those relatives can own the question.
    type RawSide = { name: string; text: string; st?: string; records?: string[]; kind?: string; linked?: string[]; anchor_id?: string };
    const pExtra = parseJson<Record<string, any>>(pRow.extra_json, {});
    const notes: RawSide[] = Array.isArray(pExtra.side_notes) ? pExtra.side_notes : [];
    const copies: RawSide[] = Array.isArray(pExtra.side_text) ? pExtra.side_text : [];
    const anchors = [...new Set(copies.flatMap((s) => s.anchor_id ? [s.anchor_id] : []))];
    if (anchors.length) {
      const rows = db.prepare(`SELECT id, extra_json FROM persons WHERE id IN (${anchors.map(() => '?')})`)
        .all(...anchors) as Array<{ id: string; extra_json: string }>;
      for (const row of rows) {
        const originals = parseJson<{ side_notes?: RawSide[] }>(row.extra_json, {})?.side_notes;
        if (!Array.isArray(originals)) continue;
        for (const copy of copies.filter((s) => s.anchor_id === row.id)) {
          copy.linked = originals.filter((s) => String(s.name).trim() === String(copy.name).trim()).flatMap((s) => s.linked ?? []);
        }
      }
    }
    const owners = new Set([pid, ...anchors, ...[...notes, ...copies].flatMap((s) => s.linked ?? [])]);
    const resRows = db.prepare(`
      SELECT rip.person_id, ri.public_title, ri.status, ri.public_flag, ri.extra_json
      FROM research_item_persons rip
      JOIN research_items ri ON ri.id = rip.item_id
      WHERE rip.person_id IN (${[...owners].map(() => '?').join(',')})
      ORDER BY CASE WHEN ri.status = 'uzavreno' THEN 1 ELSE 0 END, ri.id
    `).all(...owners) as Array<Record<string, any>>;
    // Publication approves the question's wording, never the original card or its copies.
    const claimedCards = new Map<string, Set<string>>();
    const researchItems = [];
    for (const row of resRows) {
      const extra = parseJson<Record<string, unknown>>(row.extra_json, {}) ?? {};
      if (Array.isArray(extra.side_cards)) {
        const claimed = claimedCards.get(row.person_id) ?? new Set<string>();
        for (const name of extra.side_cards) claimed.add(String(name).trim());
        claimedCards.set(row.person_id, claimed);
      }
      const fields = publicResearchFields(row, extra);
      if (row.person_id === pid && fields) researchItems.push(fields);
    }

    // SIDE cards (legacy "Příbuzní mimo přímou linii"). The migration links each card to persons in the
    // graph (engine/core/side_links.py); a linked card is shown once, next to that person, never twice.
    const visibleCard = (s: RawSide) => {
      const name = String(s.name).trim();
      return ![pid, s.anchor_id, ...(s.linked ?? [])].some((id) => id && claimedCards.get(id)?.has(name));
    };
    const rawSideNotes = notes.filter(visibleCard);
    const rawSideText = copies.filter(visibleCard);
    const sideRecIds = Array.from(new Set([...rawSideNotes, ...rawSideText].flatMap((s) => s.records ?? [])));
    const sideRecDates = new Map<string, string>();
    if (sideRecIds.length > 0) {
      const phS = sideRecIds.map(() => '?').join(',');
      for (const sr of db.prepare(`SELECT id, date_text, year FROM records WHERE id IN (${phS})`).all(...sideRecIds) as Array<Record<string, any>>) {
        sideRecDates.set(String(sr.id), String(sr.date_text || sr.year || sr.id));
      }
    }
    const sideRefIds = Array.from(new Set([
      ...rawSideNotes.flatMap((s) => s.linked ?? []),
      ...rawSideText.map((s) => s.anchor_id).filter((x): x is string => Boolean(x)),
    ]));
    const sideRefs = new Map<string, PersonSummary>();
    if (sideRefIds.length > 0) {
      const phR = sideRefIds.map(() => '?').join(',');
      for (const r of db.prepare(`
        SELECT p.id, p.slug, p.full_name, p.sex,
               pc.is_direct_ancestor, pc.primary_kekule, pc.is_living, pc.derived_status, ${YEAR_COLUMNS}
        FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE p.id IN (${phR})
      `).all(...sideRefIds) as Array<Record<string, any>>) {
        sideRefs.set(String(r.id), makeSummary(r));
      }
    }
    const toNote = (s: RawSide) => ({
      name: s.name,
      text: s.text,
      st: s.st || 'doc',
      kind: s.kind || 'other',
      records: (s.records ?? [])
        .filter((rid) => sideRecDates.has(rid))
        .map((rid) => ({ id: rid, label: sideRecDates.get(rid)!, href: `${cfg.url_policy.record_prefix}${rid}/` })),
    });
    type SideNote = ReturnType<typeof toNote>;
    const siblingIds = new Set(siblings.map((s) => s.id));
    const childIds = new Set(children.map((c) => c.id));
    const sideByRelative = new Map<string, SideNote[]>();
    const groupNotes: { siblings: SideNote[]; children: SideNote[] } = { siblings: [], children: [] };
    const sideNotes: Array<SideNote & { linked: PersonSummary | null }> = [];
    // Cards with no person in the graph, and "vztah nedoložen" clusters, are open questions:
    // they belong to the research section, not to the relatives box.
    const openNotes: SideNote[] = [];
    for (const s of rawSideNotes) {
      const linked = (s.linked ?? []).filter((id) => sideRefs.has(id));
      if (s.kind === 'cluster' || linked.length === 0) {
        openNotes.push(toNote(s));
      } else if (linked.length === 1 && (siblingIds.has(linked[0]) || childIds.has(linked[0]))) {
        const list = sideByRelative.get(linked[0]) ?? [];
        list.push(toNote(s));
        sideByRelative.set(linked[0], list);
      // side_osoby also pairs persons a group card merely mentions (a daughter, a spouse), so a card
      // goes under the siblings or children it covers; the card's own kind breaks a tie.
      } else if (linked.some((id) => siblingIds.has(id)) && (s.kind === 'siblings' || !linked.some((id) => childIds.has(id)))) {
        groupNotes.siblings.push(toNote(s));
      } else if (linked.some((id) => childIds.has(id))) {
        groupNotes.children.push(toNote(s));
      } else {
        sideNotes.push({ ...toNote(s), linked: linked.length === 1 ? sideRefs.get(linked[0])! : null });
      }
    }
    const openQuestions = Array.from(new Map(openNotes.map((n) => [n.name, n])).values());
    const withSide = (ps: PersonSummary[]) => ps.map((ps1) => ({ ...ps1, side: sideByRelative.get(ps1.id) ?? [] }));
    const sideText = rawSideText
      .filter((s) => s.anchor_id && sideRefs.has(s.anchor_id))
      .map((s) => ({ ...toNote(s), anchor: sideRefs.get(s.anchor_id!)! }));

    // Green "register" badge requires doc evidence of the person's own birth/baptism/marriage/death/burial in a register.
    const hasVitalRegisterDoc = String(pRow.derived_status || 'unk') === 'doc' && vitalRegisterDocIds(db, [pid]).has(pid);

    return {
      person: {
        id: pid,
        slug: pRow.slug ? String(pRow.slug) : null,
        full_name: String(pRow.full_name || pid),
        given_name: String(pRow.given_name || ''),
        surname: String(pRow.surname || ''),
        maiden_surname: String(pRow.maiden_surname || ''),
        sex: String(pRow.sex || 'U'),
        familysearch_id: pRow.familysearch_id ? String(pRow.familysearch_id) : null,
        notes: String(pRow.notes || ''),
        years_text: pExtra.years_text ? String(pExtra.years_text) : '',
        name_variants: parseJson<Array<{ name: string; record_id?: string }>>(pRow.name_variants_json, []),
        in_main_component: Boolean(pRow.in_main_component),
        is_direct_ancestor: Boolean(pRow.is_direct_ancestor),
        primary_kekule: primaryKekule,
        all_kekules: allKekules,
        is_blood: Boolean(pRow.is_blood),
        is_living: personIsLiving,
        derived_status: String(pRow.derived_status || 'unk'),
        has_vital_register_doc: hasVitalRegisterDoc,
        birth_year: pRow.birth_year != null ? Number(pRow.birth_year) : isoDateYear(pRow.birth_date),
        birth_date: pRow.birth_date ? String(pRow.birth_date) : null,
        death_year: pRow.death_year != null ? Number(pRow.death_year) : isoDateYear(pRow.death_date),
        death_date: pRow.death_date ? String(pRow.death_date) : null,
        est_birth_min: pRow.est_birth_min != null ? Number(pRow.est_birth_min) : null,
        est_birth_max: pRow.est_birth_max != null ? Number(pRow.est_birth_max) : null,
        years: personYears(pRow, cfg.locale, pExtra.years_text),
        has_conflict: Boolean(pRow.has_conflict),
        profile_url: personUrl({ id: pid, slug: pRow.slug ? String(pRow.slug) : null, is_direct_ancestor: pRow.is_direct_ancestor }, cfg),
      },
      ancestryPath,
      lineage,
      pedigree,
      pedigreeSummary,
      mapPoints,
      documents,
      weddings,
      events,
      linkedEvents,
      occupations,
      organizations,
      addresses: Array.from(addressMap.values()),
      parents,
      parentProof,
      partners,
      children: withSide(children),
      siblings: withSide(siblings),
      sideNotes,
      groupNotes,
      sideText,
      records,
      godparents,
      researchItems,
      gaps,
      searches,
      openQuestions,
    };
  }, dbPath);
}

/** A family photo with marked faces, or null: unknown, hidden, without a picture or without a usable face. */
export function getPhotoPage(id: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const photo = photoRows(db, id)[0];
    const mediaRoot = resolveMediaRoot();
    if (!photo || !storedFaces(photo.marks_json).length || !mediaFile(mediaRoot, 'crops', `${id}.jpg`)) return null;
    const find = db.prepare(`SELECT p.id, p.slug, p.given_name, p.full_name, p.sex, pc.is_direct_ancestor, pc.is_living, ${YEAR_COLUMNS}
      FROM persons p JOIN person_computed pc ON pc.person_id = p.id WHERE p.id = ? AND pc.is_living = 0`);
    const seen = photoFaces(db, photo.marks_json, (pid) => {
      const p = find.get(pid);
      if (!p || isRestrictedId(pid)) return null;
      return { name: String(p.full_name || p.id), short: String(p.given_name || p.full_name || p.id), sex: String(p.sex || 'U'), years: personYears(p, cfg.locale),
        url: personUrl({ id: pid, slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg) ?? null };
    });
    return { id, caption: photo.caption, img: `/img/${id}.jpg`, full: mediaFile(mediaRoot, 'sources', `${id}.jpg`) ? `/sources/${id}.jpg` : `/img/${id}.jpg`, ...seen };
  }, dbPath);
}

export function getAddressPage(addressIdOrSlug: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const lookup = db.prepare(`
      SELECT a.*, pl.name AS place_name, pl.country AS place_country, pl.lat AS place_lat, pl.lon AS place_lon,
             pl.maps_json AS place_maps_json, pl.extra_json AS place_extra_json
      FROM addresses a
      LEFT JOIN places pl ON pl.id = a.place_id
      WHERE a.id = ? OR json_extract(a.extra_json, '$.slug') = ?
      LIMIT 1
    `);
    let addr = lookup.get(addressIdOrSlug, addressIdOrSlug) as Record<string, any> | undefined;
    if (!addr) {
      // Links to an address without a stored slug use the slug derived from its id (addressSlug).
      const match = (db.prepare('SELECT id, extra_json FROM addresses').all() as Array<{ id: string; extra_json?: string }>)
        .find((r) => addressSlug(String(r.id), parseJson<Record<string, any>>(r.extra_json, {})) === addressIdOrSlug);
      if (match) addr = lookup.get(match.id, match.id) as Record<string, any> | undefined;
    }
    if (!addr) return null;
    const addressId = String(addr.id);
    const aExtra = parseJson<Record<string, any>>(addr.extra_json, {});
    const pExtra = parseJson<Record<string, any>>(addr.place_extra_json, {});
    const plSlug = placeSlug(String(addr.place_id), pExtra);
    const villageMaps = parseJson<Array<{ img: string; popis?: string; dum?: string }>>(addr.place_maps_json, []);

    const hiddenCatsAddr = hiddenSensitiveOrgCategories(cfg);
    const hasOrgsAddr = hasOrganizationsTable(db);
    const hasSensAddr = hasOrgsAddr && hasOrgSensitiveCategoryColumn(db);
    const evRowsRaw = (hasOrgsAddr
      ? db.prepare(`
        SELECT e.id, e.kind, e.status, e.date_iso, e.year, e.year_end, e.precision, e.orig_calendar, e.orig_date, e.detail,
               e.organization_id,
               ${hasSensAddr ? 'o.sensitive_category' : "''"} AS org_sensitive_category,
               ep.person_id, ep.role,
               p.full_name, p.slug, pc.is_direct_ancestor, ${YEAR_COLUMNS}, pc.is_living
        FROM address_events ae
        JOIN events e ON e.id = ae.event_id
        LEFT JOIN organizations o ON o.id = e.organization_id
        LEFT JOIN event_participants ep ON ep.event_id = e.id
        LEFT JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE ae.address_id = ?
        ORDER BY COALESCE(e.year, 9999), COALESCE(e.date_iso, '9999'), e.id
      `).all(addressId)
      : db.prepare(`
        SELECT e.id, e.kind, e.status, e.date_iso, e.year, e.year_end, e.precision, e.orig_calendar, e.orig_date, e.detail,
               NULL AS organization_id, '' AS org_sensitive_category,
               ep.person_id, ep.role,
               p.full_name, p.slug, pc.is_direct_ancestor, ${YEAR_COLUMNS}, pc.is_living
        FROM address_events ae
        JOIN events e ON e.id = ae.event_id
        LEFT JOIN event_participants ep ON ep.event_id = e.id
        LEFT JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE ae.address_id = ?
        ORDER BY COALESCE(e.year, 9999), COALESCE(e.date_iso, '9999'), e.id
      `).all(addressId)) as Array<Record<string, any>>;
    const evRows = evRowsRaw.filter((r) => {
      const cat = normalizeSensitiveCategory(r.org_sensitive_category);
      if (r.organization_id && cat && hiddenCatsAddr.has(cat)) {
        if (cat === 'party' && eventHasElectionPartyRecord(db, String(r.id))) return true;
        if (r.person_id && Boolean(r.is_living ?? 1)) return false;
      }
      return true;
    });

    const evIdsAddr = Array.from(new Set(evRows.map((r) => String(r.id))));
    const evRecMap = new Map<string, Array<{ id: string; title: string; summary: string; date_text: string; href: string }>>();
    if (evIdsAddr.length > 0) {
      const phE = evIdsAddr.map(() => '?').join(',');
      const hasRecExAddr = hasRecordExtraJsonColumn(db);
      const erows = db.prepare(`
        SELECT DISTINCT ee.event_id, r.id, r.title, r.summary, r.date_text,
               ${hasRecExAddr ? 'r.extra_json' : "'{}'"} AS rec_extra_json
        FROM event_evidence ee
        JOIN records r ON r.id = ee.record_id
        WHERE ee.event_id IN (${phE}) AND ee.record_id IS NOT NULL
      `).all(...evIdsAddr) as Array<Record<string, any>>;
      for (const er of erows) {
        const eid = String(er.event_id);
        const rid = String(er.id);
        if (isRecordHiddenBySensitiveOrg(db, rid, cfg)) continue;
        const list = evRecMap.get(eid) ?? [];
        if (!list.some((x) => x.id === rid)) {
          const fmt = formatRecordTitleAndSummary(db, rid, String(er.title || rid), String(er.summary || ''), cfg, String(er.rec_extra_json || '{}'));
          list.push({
            id: rid,
            title: fmt.title,
            summary: fmt.summary,
            date_text: String(er.date_text || ''),
            href: `${cfg.url_policy.record_prefix}${rid}/`,
          });
        }
        evRecMap.set(eid, list);
      }
    }

    const tDict = getDictionary(cfg.locale);
    const kindShort: Record<string, string> = {
      birth: '*',
      baptism: (tDict.eventKinds.baptism || 'baptism').toLowerCase(),
      marriage: (tDict.eventKinds.marriage || 'marriage').toLowerCase(),
      death: '†',
      burial: (tDict.eventKinds.burial || 'burial').toLowerCase(),
      census: (tDict.eventKinds.census || 'census').toLowerCase(),
      residence: (tDict.eventKinds.residence || 'residence').toLowerCase(),
      occupation: (tDict.eventKinds.occupation || 'occupation').toLowerCase(),
      property: (tDict.eventKinds.property || 'property').toLowerCase(),
    };

    const eventsMap = new Map<string, any>();
    const residentsMap = new Map<string, any>();
    for (const r of evRows) {
      const eid = String(r.id);
      if (!eventsMap.has(eid)) {
        eventsMap.set(eid, {
          id: eid,
          kind: String(r.kind),
          date_iso: r.date_iso ? String(r.date_iso) : null,
          year: r.year != null ? Number(r.year) : null,
          year_end: r.year_end != null ? Number(r.year_end) : null,
          precision: String(r.precision || 'unknown'),
          orig_calendar: String(r.orig_calendar || 'gregorian'),
          orig_date: String(r.orig_date || ''),
          detail: String(r.detail || ''),
          participants: [],
          records: evRecMap.get(eid) ?? [],
        });
      }
      if (r.person_id) {
        const role = String(r.role || '');
        const pObj = {
          id: String(r.person_id),
          full_name: String(r.full_name || r.person_id),
          role,
          birth_year: r.birth_year != null ? Number(r.birth_year) : null,
          death_year: r.death_year != null ? Number(r.death_year) : null,
          years: personYears(r, cfg.locale),
          profile_url: personUrl({ id: String(r.person_id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
        };
        if (!eventsMap.get(eid).participants.some((x: any) => x.id === pObj.id)) {
          eventsMap.get(eid).participants.push(pObj);
        }
        // Exclude godparents/witnesses/midwives who didn't live in the house
        if (!PRESENT_ROLES.has(role)) {
          if (!residentsMap.has(pObj.id)) {
            residentsMap.set(pObj.id, { ...pObj, event_years: [] as number[], event_labels: [] as string[] });
          }
          const resObj = residentsMap.get(pObj.id);
          if (r.year != null) resObj.event_years.push(Number(r.year));
          const lbl = `${kindShort[String(r.kind)] ?? String(r.kind)}${r.year != null ? ` ${yearText([Number(r.year), r.precision, r.year_end], cfg.locale)}` : ''}`;
          if (!resObj.event_labels.includes(lbl)) resObj.event_labels.push(lbl);
        }
      }
    }

    const others = db.prepare(`
      SELECT a.id, a.label, a.house_number, a.extra_json, COUNT(ae.event_id) AS ev_count
      FROM addresses a
      LEFT JOIN address_events ae ON ae.address_id = a.id
      WHERE a.place_id = ? AND a.id <> ?
      GROUP BY a.id
      ORDER BY CAST(COALESCE(a.house_number, '99999') AS INTEGER), a.label
    `).all(addr.place_id, addressId) as Array<Record<string, any>>;

    const mediaRoot = resolveMediaRoot();
    const mapImg = villageMaps[0] && mediaFile(mediaRoot, 'crops', `${villageMaps[0].img}.jpg`)
      ? villageMaps[0]
      : null;

    return {
      address: {
        id: addressId,
        slug: addressSlug(addressId, aExtra),
        place_id: String(addr.place_id),
        place_name: String(addr.place_name || addr.place_id),
        place_url: `${cfg.url_policy.place_prefix}${plSlug}/`,
        kind: String(addr.kind),
        kind_label: String(aExtra.kind_label || ''),
        house_name: String(aExtra.house_name || ''),
        settlement: String(aExtra.settlement || ''),
        description: String(aExtra.description || ''),
        label: String(addr.label),
        full_label: [addr.place_name, addr.label].filter(Boolean).join(' '),
        house_number: addr.house_number ? String(addr.house_number) : null,
        lat: addr.lat != null ? Number(addr.lat) : (addr.place_lat != null ? Number(addr.place_lat) : null),
        lon: addr.lon != null ? Number(addr.lon) : (addr.place_lon != null ? Number(addr.place_lon) : null),
        precision: String(addr.precision || ''),
        source: String(addr.source || ''),
        history: parseJson<Array<{ period: string; label: string }>>(addr.history_json, []),
        images: parseJson<Array<{ img: string; popis?: string; alt?: string }>>(addr.images_json, []),
        village_map: mapImg,
        note: String(addr.note || ''),
      },
      events: Array.from(eventsMap.values()),
      residents: Array.from(residentsMap.values()),
      otherAddresses: others.map((o) => {
        const oe = parseJson<Record<string, any>>(o.extra_json, {});
        return {
          id: String(o.id),
          label: String(o.label),
          event_count: Number(o.ev_count),
          url: `${cfg.url_policy.house_prefix}${addressSlug(String(o.id), oe)}/`,
        };
      }),
    };
  }, dbPath);
}

export function getPlacePage(placeIdOrSlug: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const pl = db.prepare(`
      SELECT * FROM places
      WHERE id = ? OR id = 'pl_' || ? OR json_extract(extra_json, '$.slug') = ?
      LIMIT 1
    `).get(placeIdOrSlug, placeIdOrSlug, placeIdOrSlug) as Record<string, any> | undefined;
    if (!pl) return null;
    const placeId = String(pl.id);
    const pExtra = parseJson<Record<string, any>>(pl.extra_json, {});

    const jurs = db.prepare(`
      SELECT kind, name, from_year, to_year, volume_ids_json
      FROM place_jurisdictions WHERE place_id = ?
      ORDER BY COALESCE(from_year, 0), name
    `).all(placeId) as Array<Record<string, any>>;

    const hiddenCatsPlace = hiddenSensitiveOrgCategories(cfg);
    const hasOrgsPlace = hasOrganizationsTable(db);
    const hasSensPlace = hasOrgsPlace && hasOrgSensitiveCategoryColumn(db);
    const houses = db.prepare(`
      SELECT a.id, a.label, a.house_number, a.lat, a.lon, a.precision, a.extra_json,
             COUNT(DISTINCT ae.event_id) AS ev_count,
             MIN(e.year) AS min_year, MAX(e.year) AS max_year,
             COUNT(DISTINCT ee.record_id) AS rec_count
      FROM addresses a
      LEFT JOIN address_events ae ON ae.address_id = a.id
      LEFT JOIN events e ON e.id = ae.event_id AND e.status <> 'superseded'
      LEFT JOIN event_evidence ee ON ee.event_id = e.id AND ee.record_id IS NOT NULL
      WHERE a.place_id = ?
      GROUP BY a.id
      ORDER BY CAST(COALESCE(a.house_number, '99999') AS INTEGER), a.label
    `).all(placeId) as Array<Record<string, any>>;

    const housePeopleRaw = (hasOrgsPlace
      ? db.prepare(`
        SELECT DISTINCT ae.address_id, p.id, p.full_name, pc.birth_year, pc.is_living,
               e.id AS event_id, e.organization_id, ${hasSensPlace ? 'o.sensitive_category' : "''"} AS org_sensitive_category
        FROM addresses a
        JOIN address_events ae ON ae.address_id = a.id
        JOIN events e ON e.id = ae.event_id AND e.status <> 'superseded'
        LEFT JOIN organizations o ON o.id = e.organization_id
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE a.place_id = ? AND ep.role NOT IN (${sqlRoleList(PRESENT_ROLES)})
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(placeId)
      : db.prepare(`
        SELECT DISTINCT ae.address_id, p.id, p.full_name, pc.birth_year, pc.is_living,
               e.id AS event_id, NULL AS organization_id, '' AS org_sensitive_category
        FROM addresses a
        JOIN address_events ae ON ae.address_id = a.id
        JOIN events e ON e.id = ae.event_id AND e.status <> 'superseded'
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE a.place_id = ? AND ep.role NOT IN (${sqlRoleList(PRESENT_ROLES)})
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(placeId)) as Array<Record<string, any>>;
    const housePeopleRows = housePeopleRaw.filter((r) => {
      const cat = normalizeSensitiveCategory(r.org_sensitive_category);
      if (r.organization_id && cat && hiddenCatsPlace.has(cat) && Boolean(r.is_living ?? 1)) {
        if (cat === 'party' && r.event_id && eventHasElectionPartyRecord(db, String(r.event_id))) return true;
        return false;
      }
      return true;
    });

    const peopleByHouse = new Map<string, Array<{ id: string; name: string }>>();
    const housedPersonIds = new Set<string>();
    for (const r of housePeopleRows) {
      const aid = String(r.address_id);
      const pid = String(r.id);
      housedPersonIds.add(pid);
      const list = peopleByHouse.get(aid) ?? [];
      if (!list.some((x) => x.id === pid)) {
        list.push({ id: pid, name: String(r.full_name || pid) });
      }
      peopleByHouse.set(aid, list);
    }

    const placeYearBounds = db.prepare(`
      SELECT MIN(e.year) AS min_y, MAX(e.year) AS max_y
      FROM events e
      WHERE e.place_id = ? AND e.status <> 'superseded' AND e.year IS NOT NULL
    `).get(placeId) as { min_y: number | null; max_y: number | null } | undefined;

    const otherPeopleRaw = (hasOrgsPlace
      ? db.prepare(`
        SELECT DISTINCT p.id, p.slug, p.full_name, pc.is_direct_ancestor, ${YEAR_COLUMNS}, pc.is_living,
               e.id AS event_id, e.organization_id, ${hasSensPlace ? 'o.sensitive_category' : "''"} AS org_sensitive_category
        FROM events e
        LEFT JOIN organizations o ON o.id = e.organization_id
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE e.place_id = ? AND e.address_id IS NULL AND e.status <> 'superseded'
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
        LIMIT 300
      `).all(placeId)
      : db.prepare(`
        SELECT DISTINCT p.id, p.slug, p.full_name, pc.is_direct_ancestor, ${YEAR_COLUMNS}, pc.is_living,
               e.id AS event_id, NULL AS organization_id, '' AS org_sensitive_category
        FROM events e
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE e.place_id = ? AND e.address_id IS NULL AND e.status <> 'superseded'
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
        LIMIT 300
      `).all(placeId)) as Array<Record<string, any>>;
    const seenOtherPid = new Set<string>();
    const otherPeopleRows = otherPeopleRaw.filter((r) => {
      const cat = normalizeSensitiveCategory(r.org_sensitive_category);
      if (r.organization_id && cat && hiddenCatsPlace.has(cat) && Boolean(r.is_living ?? 1)) {
        if (!(cat === 'party' && r.event_id && eventHasElectionPartyRecord(db, String(r.event_id)))) return false;
      }
      const pid = String(r.id);
      if (seenOtherPid.has(pid)) return false;
      seenOtherPid.add(pid);
      return true;
    });

    const evCount = Number((db.prepare("SELECT COUNT(*) AS c FROM events WHERE place_id = ? AND status <> 'superseded'").get(placeId) as { c: number }).c);
    const mediaRoot = resolveMediaRoot();
    const maps = parseJson<Array<{ img: string; popis?: string; dum?: string }>>(pl.maps_json, [])
      .filter((m) => mediaFile(mediaRoot, 'crops', `${m.img}.jpg`) !== null);

    const mappedHouses = houses.map((h) => {
      const he = parseJson<Record<string, any>>(h.extra_json, {});
      const id = String(h.id);
      const prec = String(h.precision || 'obec') || 'obec';
      const minY = h.min_year != null ? Number(h.min_year) : null;
      const maxY = h.max_year != null ? Number(h.max_year) : null;
      return {
        id,
        slug: addressSlug(id, he),
        label: String(h.label),
        full_label: [pl.name, h.label].filter(Boolean).join(' '),
        house_number: h.house_number ? String(h.house_number) : '',
        house_name: String(he.house_name || ''),
        settlement: String(he.settlement || ''),
        place_name: String(pl.name),
        lat: h.lat != null ? Number(h.lat) : (pl.lat != null ? Number(pl.lat) : null),
        lon: h.lon != null ? Number(h.lon) : (pl.lon != null ? Number(pl.lon) : null),
        precision: prec,
        years: minY != null ? [minY, maxY ?? minY] as [number, number] : null,
        people: peopleByHouse.get(id) ?? [],
        record_count: Number(h.rec_count || 0),
        event_count: Number(h.ev_count),
        url: `${cfg.url_policy.house_prefix}${addressSlug(id, he)}/`,
      };
    });
    const located = mappedHouses.filter((h) => h.precision && h.precision !== 'obec').length;
    const allYears = mappedHouses
      .flatMap((h) => (h.years ? h.years : []))
      .concat(placeYearBounds?.min_y != null ? [placeYearBounds.min_y, placeYearBounds.max_y ?? placeYearBounds.min_y] : []);
    const placeYears = allYears.length ? ([Math.min(...allYears), Math.max(...allYears)] as [number, number]) : null;

    return {
      place: {
        id: placeId,
        slug: placeSlug(placeId, pExtra),
        name: String(pl.name),
        region: String(pExtra.region || ''),
        country: String(pl.country || ''),
        admin_code: pl.admin_code ? String(pl.admin_code) : null,
        lat: pl.lat != null ? Number(pl.lat) : null,
        lon: pl.lon != null ? Number(pl.lon) : null,
        years: placeYears,
        located,
        aliases: parseJson<string[]>(pl.aliases_json, []),
        historical_names: parseJson<string[]>(pl.historical_names_json, []),
        maps,
        history: pExtra.history ?? null,
      },
      jurisdictions: jurs.map((j) => ({
        kind: String(j.kind),
        name: String(j.name),
        from_year: j.from_year != null ? Number(j.from_year) : null,
        to_year: j.to_year != null ? Number(j.to_year) : null,
        volume_ids: parseJson<string[]>(j.volume_ids_json, []),
      })),
      houses: mappedHouses,
      organizations: (() => {
        if (!organizationsEnabledInDb(db, cfg)) return [];
        const hideLiving = hideLivingOnWeb(cfg);
        const hiddenCats = hiddenSensitiveOrgCategories(cfg);
        const hasSensCol = hasOrgSensitiveCategoryColumn(db);
        const oRows = db.prepare(`
          SELECT o.id, o.slug, o.name, o.kind, o.from_year, o.to_year, o.summary, o.sources_json,
                 ${hasSensCol ? 'o.sensitive_category' : "''"} AS sensitive_category
          FROM organizations o
          WHERE o.seat_place_id = ?
          ORDER BY COALESCE(o.from_year, 9999), o.name
        `).all(placeId) as Array<Record<string, any>>;
        const out: Array<any> = [];
        for (const o of oRows) {
          const oid = String(o.id);
          const sensCat = normalizeSensitiveCategory(o.sensitive_category);
          if (!isOrganizationVisible(db, oid, o.sources_json ? String(o.sources_json) : null, cfg, sensCat)) continue;
          const effHide = hideLiving || (Boolean(sensCat) && hiddenCats.has(sensCat));
          const cntRow = db.prepare(`
            SELECT COUNT(DISTINCT ep.person_id) AS c
            FROM events e
            JOIN event_participants ep ON ep.event_id = e.id
            JOIN persons p ON p.id = ep.person_id
            LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
            WHERE e.organization_id = ? AND e.status <> 'superseded'
              AND ep.role IN (${sqlRoleList(OWN_ROLES)})
              ${effHide ? `AND COALESCE(pc.is_living, 1) = 0 AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default' AND ${EVENT_PUBLIC_SQL}` : ''}
          `).get(oid) as { c: number };
          out.push({
            id: oid,
            slug: organizationSlug(oid, o.slug ? String(o.slug) : null),
            name: String(o.name || oid),
            kind: String(o.kind || 'other'),
            from_year: o.from_year != null ? Number(o.from_year) : null,
            to_year: o.to_year != null ? Number(o.to_year) : null,
            years: formatYearRange(o.from_year != null ? Number(o.from_year) : null, o.to_year != null ? Number(o.to_year) : null),
            people_count: Number(cntRow?.c || 0),
            url: organizationUrl(oid, o.slug ? String(o.slug) : null, cfg),
          });
        }
        return out;
      })(),
      otherPeople: otherPeopleRows
        .filter((p) => !housedPersonIds.has(String(p.id)))
        .map((p) => ({
          id: String(p.id),
          full_name: String(p.full_name || p.id),
          years: personYears(p, cfg.locale),
          birth_year: p.birth_year != null ? Number(p.birth_year) : null,
          death_year: p.death_year != null ? Number(p.death_year) : null,
          is_living: Boolean(p.is_living),
          profile_url: personUrl({ id: String(p.id), slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg),
        })),
      eventCount: evCount,
    };
  }, dbPath);
}

export function getRecordPage(recordId: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const rec = db.prepare(`
      SELECT r.*, v.archive, v.portal, v.title AS volume_title, v.url AS volume_url, v.extra_json AS volume_extra_json
      FROM records r
      LEFT JOIN volumes v ON v.id = r.volume_id
      WHERE r.id = ?
    `).get(recordId) as Record<string, any> | undefined;
    if (!rec) return null;
    if (isRecordHiddenBySensitiveOrg(db, recordId, cfg)) return null;

    const orgsEnabled = organizationsEnabledInDb(db, cfg);
    const hasOrgsRec = hasOrganizationsTable(db);
    const hasSensCol = hasOrgsRec && hasOrgSensitiveCategoryColumn(db);
    const hasYearEndRec = hasEventYearEndColumn(db);
    const recYearEndSel = hasYearEndRec ? 'e.year_end' : 'NULL AS year_end';
    const recYearOrder = hasYearEndRec ? 'COALESCE(e.year, e.year_end, 9999)' : 'COALESCE(e.year, 9999)';
    const hiddenCats = hiddenSensitiveOrgCategories(cfg);
    const rawEvRows = (hasOrgsRec
      ? db.prepare(`
        SELECT DISTINCT e.id, e.kind, e.status, e.date_iso, e.year, ${recYearEndSel}, e.precision, e.orig_calendar, e.orig_date,
               e.place_id, e.address_id, e.organization_id, e.organization_role, e.occupation, e.detail, ee.confidence,
               pl.name AS place_name, pl.extra_json AS place_extra_json,
               ad.label AS address_label, ad.extra_json AS address_extra_json,
               ${hasSensCol ? 'o.sensitive_category' : "''"} AS org_sensitive_category
        FROM event_evidence ee
        JOIN events e ON e.id = ee.event_id
        LEFT JOIN places pl ON pl.id = e.place_id
        LEFT JOIN addresses ad ON ad.id = e.address_id
        LEFT JOIN organizations o ON o.id = e.organization_id
        WHERE ee.record_id = ?
        ORDER BY ${recYearOrder}, e.id
      `).all(recordId)
      : db.prepare(`
        SELECT DISTINCT e.id, e.kind, e.status, e.date_iso, e.year, ${recYearEndSel}, e.precision, e.orig_calendar, e.orig_date,
               e.place_id, e.address_id, NULL AS organization_id, NULL AS organization_role, e.occupation, e.detail, ee.confidence,
               pl.name AS place_name, pl.extra_json AS place_extra_json,
               ad.label AS address_label, ad.extra_json AS address_extra_json,
               '' AS org_sensitive_category
        FROM event_evidence ee
        JOIN events e ON e.id = ee.event_id
        LEFT JOIN places pl ON pl.id = e.place_id
        LEFT JOIN addresses ad ON ad.id = e.address_id
        WHERE ee.record_id = ?
        ORDER BY ${recYearOrder}, e.id
      `).all(recordId)) as Array<Record<string, any>>;

    const rawEvIds = rawEvRows.map((e) => String(e.id));
    const hiddenLivingEventIds = new Set<string>();
    const sensHiddenEventIds = new Set<string>();
    const hiddenLivingPidsOnRecord = new Set<string>();
    const visiblePidsOnRecord = new Set<string>();
    const recExtra = parseJson<Record<string, any>>(rec.extra_json, {});
    const electionParty = extractElectionParty(recExtra);
    const showElectionParty = Boolean(electionParty) && isElectionPartyVisibleForRecord(db, recordId, cfg);
    const strippedPartyOrgEvIds = new Set<string>();
    if (rawEvIds.length > 0 && hiddenCats.size > 0) {
      const phAll = rawEvIds.map(() => '?').join(',');
      const epLivingRows = db.prepare(`
        SELECT ep.event_id, ep.person_id, COALESCE(pc.is_living, 1) AS is_living
        FROM event_participants ep
        LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
        WHERE ep.event_id IN (${phAll})
      `).all(...rawEvIds) as Array<{ event_id: string; person_id: string; is_living: number }>;
      const epByEv = new Map<string, Array<{ pid: string; living: boolean }>>();
      for (const r of epLivingRows) {
        const list = epByEv.get(String(r.event_id)) ?? [];
        list.push({ pid: String(r.person_id), living: Boolean(Number(r.is_living)) });
        epByEv.set(String(r.event_id), list);
      }
      for (const e of rawEvRows) {
        const eid = String(e.id);
        const cat = normalizeSensitiveCategory(e.org_sensitive_category);
        const isSensHidden = Boolean(e.organization_id && cat && hiddenCats.has(cat));
        const pts = epByEv.get(eid) ?? [];
        if (isSensHidden) {
          const hasLiving = pts.some((p) => p.living);
          const hasDead = pts.some((p) => !p.living);
          if (electionParty && cat === 'party') {
            if (hasLiving && !hasDead) strippedPartyOrgEvIds.add(eid);
            for (const p of pts) visiblePidsOnRecord.add(p.pid);
          } else {
            sensHiddenEventIds.add(eid);
            for (const p of pts) {
              if (p.living) hiddenLivingPidsOnRecord.add(p.pid);
              else visiblePidsOnRecord.add(p.pid);
            }
            if (hasLiving && !hasDead) {
              hiddenLivingEventIds.add(eid);
            }
          }
        } else {
          for (const p of pts) visiblePidsOnRecord.add(p.pid);
        }
      }
    }
    const evRows = rawEvRows.filter((e) => !hiddenLivingEventIds.has(String(e.id)));

    const evIdsRec = evRows.map((e) => String(e.id));
    const evPartMap = new Map<string, Array<{
      id: string;
      full_name: string;
      role: string;
      occupation: string | null;
      age_text: string | null;
      profile_url: string;
    }>>();
    if (evIdsRec.length > 0) {
      const phEv = evIdsRec.map(() => '?').join(',');
      const epRows = db.prepare(`
        SELECT ep.event_id, ep.person_id, ep.role, ep.occupation, ep.age_text,
               p.full_name, p.slug, pc.is_direct_ancestor, COALESCE(pc.is_living, 1) AS is_living
        FROM event_participants ep
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE ep.event_id IN (${phEv})
        ORDER BY CASE ep.role
          WHEN 'principal' THEN 1
          WHEN 'groom' THEN 2
          WHEN 'bride' THEN 3
          WHEN 'father' THEN 4
          WHEN 'mother' THEN 5
          WHEN 'spouse' THEN 6
          WHEN 'godparent' THEN 7
          WHEN 'witness' THEN 8
          WHEN 'midwife' THEN 9
          WHEN 'officiant' THEN 10
          ELSE 11
        END, p.full_name
      `).all(...evIdsRec) as Array<Record<string, any>>;
      for (const ep of epRows) {
        const eid = String(ep.event_id);
        const epPid = String(ep.person_id);
        if (sensHiddenEventIds.has(eid) && Boolean(Number(ep.is_living))) continue;
        if (hiddenLivingPidsOnRecord.has(epPid) && !visiblePidsOnRecord.has(epPid)) continue;
        const list = evPartMap.get(eid) ?? [];
        list.push({
          id: epPid,
          full_name: String(ep.full_name || ep.person_id),
          role: String(ep.role || ''),
          occupation: ep.occupation ? String(ep.occupation) : null,
          age_text: ep.age_text ? String(ep.age_text) : null,
          profile_url: personUrl({ id: epPid, slug: ep.slug ? String(ep.slug) : null, is_direct_ancestor: ep.is_direct_ancestor }, cfg),
        });
        evPartMap.set(eid, list);
      }
    }

    const partRows = (db.prepare(`
      SELECT DISTINCT pr.person_id,
             p.full_name, p.slug, pc.is_direct_ancestor, ${YEAR_COLUMNS}
      FROM person_records pr
      JOIN persons p ON p.id = pr.person_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
      WHERE pr.record_id = ?
      ORDER BY p.full_name
    `).all(recordId) as Array<Record<string, any>>).filter((pr) => {
      const ppid = String(pr.person_id);
      return !(hiddenLivingPidsOnRecord.has(ppid) && !visiblePidsOnRecord.has(ppid));
    });

    const mediaRoot = resolveMediaRoot();
    const { has_img: hasImg, has_full: hasFull } = recordMediaFlags(mediaRoot, String(rec.id), rec.private);

    const recordOrganizations: Array<{ id: string; name: string; kind: string; url: string }> = [];
    if (orgsEnabled) {
      const orgIdSet = new Set<string>();
      for (const e of evRows) {
        if (e.organization_id && !strippedPartyOrgEvIds.has(String(e.id))) orgIdSet.add(String(e.organization_id));
      }
      const allOrgs = db.prepare(
        `SELECT id, slug, name, kind, sources_json, ${hasSensCol ? 'sensitive_category' : "''"} AS sensitive_category FROM organizations ORDER BY name`
      ).all() as Array<Record<string, any>>;
      for (const o of allOrgs) {
        const oid = String(o.id);
        const srcs = parseJson<string[]>(o.sources_json, []);
        if (!orgIdSet.has(oid) && !srcs.includes(recordId)) continue;
        if (electionParty && !showElectionParty && normalizeSensitiveCategory(o.sensitive_category) === 'party') continue;
        if (!isOrganizationVisible(db, oid, o.sources_json ? String(o.sources_json) : null, cfg, String(o.sensitive_category || ''))) continue;
        recordOrganizations.push({
          id: oid,
          name: String(o.name || oid),
          kind: String(o.kind || 'other'),
          url: organizationUrl(oid, o.slug ? String(o.slug) : null, cfg),
        });
      }
    }

    const cleanUrl = sanitizeRecordUrl(rec.url);
    const urlKind = recordUrlKind(cleanUrl);
    const visibleOrgIdsOnRec = new Set(recordOrganizations.map((o) => o.id));
    const formattedEvents = evRows.map((e) => {
      const eid = String(e.id);
      const rawOid = e.organization_id && !strippedPartyOrgEvIds.has(eid) ? String(e.organization_id) : null;
      const keepOid = rawOid && visibleOrgIdsOnRec.has(rawOid) ? rawOid : null;
      const evDetail = electionParty && showElectionParty && !strippedPartyOrgEvIds.has(eid) && String(e.kind) === 'membership'
        ? formatElectionPartyEventDetail(String(e.detail || ''), electionParty)
        : String(e.detail || '');
      return {
        id: eid,
        kind: String(e.kind),
        status: String(e.status),
        date_iso: e.date_iso ? String(e.date_iso) : null,
        year: e.year != null ? Number(e.year) : null,
        year_end: e.year_end != null ? Number(e.year_end) : null,
        precision: String(e.precision || 'unknown'),
        orig_calendar: String(e.orig_calendar || 'gregorian'),
        orig_date: String(e.orig_date || ''),
        place_id: e.place_id ? String(e.place_id) : null,
        place_name: e.place_name ? String(e.place_name) : null,
        address_id: e.address_id ? String(e.address_id) : null,
        address_label: e.address_label ? String(e.address_label) : null,
        address_url: e.address_id ? `${cfg.url_policy.house_prefix}${addressSlug(String(e.address_id), parseJson(e.address_extra_json, {}))}/` : null,
        organization_id: keepOid,
        organization_role: keepOid && e.organization_role ? String(e.organization_role) : null,
        occupation: e.occupation ? String(e.occupation) : null,
        detail: evDetail,
        confidence: String(e.confidence || 'unk'),
        participants: evPartMap.get(eid) ?? [],
      };
    });
    const soleTrader = recordOrganizations.length === 0
      ? (rec.private
        ? extractSoleTraderInfo({
            sole_trader: recExtra.sole_trader,
            kind: recExtra.kind,
            siren: recExtra.siren,
            ico: recExtra.ico,
            trade: recExtra.trade,
          }, [])
        : extractSoleTraderInfo(recExtra, formattedEvents))
      : null;
    const displayTitle = electionParty && showElectionParty
      ? formatElectionPartyTitle(String(rec.title || rec.id), electionParty)
      : String(rec.title || rec.id);
    const displaySummary = electionParty && showElectionParty
      ? formatElectionPartySummary(String(rec.summary || ''), electionParty)
      : String(rec.summary || '');

    return {
      record: {
        id: String(rec.id),
        volume_id: String(rec.volume_id || ''),
        volume_title: String(rec.volume_title || rec.volume_id || ''),
        volume_kind: String(parseJson<Record<string, any>>(rec.volume_extra_json, {}).kind || ''),
        archive: String(rec.archive || ''),
        portal: String(rec.portal || ''),
        scan: String(rec.scan || ''),
        kind: String(rec.kind || 'other'),
        date_iso: rec.date_iso ? String(rec.date_iso) : null,
        date_text: String(rec.date_text || ''),
        title: displayTitle,
        summary: displaySummary,
        url: cleanUrl,
        url_kind: urlKind,
        orig_lang: String(rec.orig_lang || ''),
        orig_text: String(rec.orig_text || ''),
        translation_text: String(rec.translation_text || ''),
        boxes: parseJson<number[][]>(rec.boxes_json, []),
        // Someone living, or whom the site leaves out of this record, is a label only.
        marks: rec.private ? [] : marksOfRecord(db, rec.marks_json, getDictionary(cfg.locale).bigFamily.livingPerson, (row) => {
          const id = String(row.id);
          const living = row.is_living == null || Boolean(row.is_living) || isRestrictedId(id) || (hiddenLivingPidsOnRecord.has(id) && !visiblePidsOnRecord.has(id));
          return { living, name: living ? getDictionary(cfg.locale).bigFamily.livingPerson : String(row.full_name || id), years: personYears(row, cfg.locale),
            url: personUrl({ id, slug: row.slug ? String(row.slug) : null, is_direct_ancestor: row.is_direct_ancestor }, cfg) ?? null };
        }),
        diffs: parseJson<Array<{ co?: string; plati?: string; cte?: string }>>(rec.diffs_json, []),
        extraction_state: String(rec.extraction_state || 'complete'),
        reading_confidence: String(rec.reading_confidence || ''),
        reading_review: String(rec.reading_review || ''),
        reading_note: String(rec.reading_note || ''),
        cause_of_death: rec.private ? null : parseJson<Record<string, string> | null>(rec.cause_of_death_json, null),
        has_img: hasImg,
        has_full: hasFull,
      },
      events: formattedEvents,
      participants: partRows.map((p) => ({
        id: String(p.person_id),
        full_name: String(p.full_name || p.person_id),
        years: personYears(p, cfg.locale),
        birth_year: p.birth_year != null ? Number(p.birth_year) : null,
        death_year: p.death_year != null ? Number(p.death_year) : null,
        profile_url: personUrl({ id: String(p.person_id), slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg),
      })),
      organizations: recordOrganizations,
      soleTrader,
    };
  }, dbPath);
}

export function listOrganizations(dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    if (!organizationsEnabledInDb(db, cfg)) return [];
    const hideLiving = hideLivingOnWeb(cfg);
    const hiddenCats = hiddenSensitiveOrgCategories(cfg);
    const hasSensCol = hasOrgSensitiveCategoryColumn(db);
    const rows = db.prepare(`
      SELECT o.id, o.slug, o.name, o.kind, o.seat_place_id, o.from_year, o.to_year, o.summary, o.sources_json,
             ${hasSensCol ? 'o.sensitive_category' : "''"} AS sensitive_category,
             pl.name AS seat_place_name, pl.extra_json AS seat_place_extra_json
      FROM organizations o
      LEFT JOIN places pl ON pl.id = o.seat_place_id
      ORDER BY o.name
    `).all() as Array<Record<string, any>>;
    const out: Array<any> = [];
    for (const r of rows) {
      const oid = String(r.id);
      const sensCat = normalizeSensitiveCategory(r.sensitive_category);
      if (!isOrganizationVisible(db, oid, r.sources_json ? String(r.sources_json) : null, cfg, sensCat)) continue;
      const effHide = hideLiving || (Boolean(sensCat) && hiddenCats.has(sensCat));
      const cntRow = db.prepare(`
        SELECT COUNT(DISTINCT ep.person_id) AS c
        FROM events e
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
        WHERE e.organization_id = ? AND e.status <> 'superseded'
          AND ep.role IN (${sqlRoleList(OWN_ROLES)})
          ${effHide ? `AND COALESCE(pc.is_living, 1) = 0 AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default' AND ${EVENT_PUBLIC_SQL}` : ''}
      `).get(oid) as { c: number };
      out.push({
        id: oid,
        slug: organizationSlug(oid, r.slug ? String(r.slug) : null),
        name: String(r.name || oid),
        kind: String(r.kind || 'other'),
        seat_place_id: r.seat_place_id ? String(r.seat_place_id) : null,
        seat_place_name: r.seat_place_name ? String(r.seat_place_name) : null,
        seat_place_url: r.seat_place_id
          ? `${cfg.url_policy.place_prefix}${placeSlug(String(r.seat_place_id), parseJson(r.seat_place_extra_json, {}))}/`
          : null,
        from_year: r.from_year != null ? Number(r.from_year) : null,
        to_year: r.to_year != null ? Number(r.to_year) : null,
        years: formatYearRange(r.from_year != null ? Number(r.from_year) : null, r.to_year != null ? Number(r.to_year) : null),
        summary: String(r.summary || ''),
        people_count: Number(cntRow?.c || 0),
        url: organizationUrl(oid, r.slug ? String(r.slug) : null, cfg),
      });
    }
    return out;
  }, dbPath);
}

export function getOrganizationPage(slugOrId: string, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    if (!organizationsEnabledInDb(db, cfg)) return null;
    const org = db.prepare(`
      SELECT o.*,
             pl.name AS seat_place_name, pl.lat AS seat_place_lat, pl.lon AS seat_place_lon, pl.extra_json AS seat_place_extra_json,
             ad.label AS seat_address_label, ad.lat AS seat_address_lat, ad.lon AS seat_address_lon,
             ad.precision AS seat_address_precision, ad.extra_json AS seat_address_extra_json
      FROM organizations o
      LEFT JOIN places pl ON pl.id = o.seat_place_id
      LEFT JOIN addresses ad ON ad.id = o.seat_address_id
      WHERE o.slug = ? OR o.id = ? OR o.id = 'org_' || ?
      LIMIT 1
    `).get(slugOrId, slugOrId, slugOrId) as Record<string, any> | undefined;
    if (!org) return null;
    const oid = String(org.id);
    const orgSensCat = normalizeSensitiveCategory(org.sensitive_category);
    if (!isOrganizationVisible(db, oid, org.sources_json ? String(org.sources_json) : null, cfg, orgSensCat)) return null;

    const hiddenCats = hiddenSensitiveOrgCategories(cfg);
    const hideLiving = hideLivingOnWeb(cfg) || (Boolean(orgSensCat) && hiddenCats.has(orgSensCat));
    const idRows = db.prepare(`
      SELECT scheme, code FROM organization_identifiers WHERE organization_id = ? ORDER BY scheme, code
    `).all(oid) as Array<{ scheme: string; code: string }>;
    const identifiersMap = parseJson<Record<string, string>>(org.identifiers_json, {});
    const identifiers = idRows.length > 0
      ? idRows.map((r) => ({ scheme: String(r.scheme), code: String(r.code) }))
      : Object.entries(identifiersMap).map(([scheme, code]) => ({ scheme, code: String(code) }));
    const primaryIdentifier = identifiers[0] ?? null;

    const formerNames = parseJson<Array<{ name: string; from_year?: number | null; to_year?: number | null }>>(org.former_names_json, [])
      .filter((x) => x && typeof x.name === 'string' && x.name.trim())
      .map((x) => ({
        name: x.name.trim(),
        from_year: x.from_year != null ? Number(x.from_year) : null,
        to_year: x.to_year != null ? Number(x.to_year) : null,
        years: formatYearRange(x.from_year != null ? Number(x.from_year) : null, x.to_year != null ? Number(x.to_year) : null),
      }));

    // Events linked to this organisation
    const hasYearEndOrg = hasEventYearEndColumn(db);
    const orgYearEndSel = hasYearEndOrg ? 'e.year_end' : 'NULL AS year_end';
    const orgYearOrder = hasYearEndOrg ? 'COALESCE(e.year, e.year_end, 9999)' : 'COALESCE(e.year, 9999)';
    const evRows = db.prepare(`
      SELECT e.id, e.kind, e.status, e.date_iso, e.year, ${orgYearEndSel}, e.precision,
             e.orig_calendar, e.orig_date, e.organization_role, e.occupation, e.detail,
             e.place_id, pl.name AS place_name
      FROM events e
      LEFT JOIN places pl ON pl.id = e.place_id
      WHERE e.organization_id = ? AND e.status <> 'superseded'
      ORDER BY ${orgYearOrder}, COALESCE(e.date_iso, '9999'), e.id
    `).all(oid) as Array<Record<string, any>>;

    const evIds = evRows.map((e) => String(e.id));
    const evPartMap = new Map<string, Array<Record<string, any>>>();
    const evRecMap = new Map<string, Array<{ id: string; title: string; date_iso: string | null; date_text: string; confidence: string; href: string }>>();
    const evConfMap = new Map<string, string[]>();
    const evHasEvidence = new Set<string>();
    const evHasPublicEvidence = new Set<string>();

    if (evIds.length > 0) {
      const ph = evIds.map(() => '?').join(',');
      const pRows = db.prepare(`
        SELECT ep.event_id, ep.person_id, ep.role, ep.occupation,
               p.full_name, p.slug, p.privacy, pc.is_direct_ancestor, pc.in_main_component,
               pc.is_living, ${YEAR_COLUMNS}
        FROM event_participants ep
        JOIN persons p ON p.id = ep.person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE ep.event_id IN (${ph})
        ORDER BY p.full_name
      `).all(...evIds) as Array<Record<string, any>>;
      for (const pr of pRows) {
        const eid = String(pr.event_id);
        const list = evPartMap.get(eid) ?? [];
        list.push(pr);
        evPartMap.set(eid, list);
      }

      const hasRecExtraOrg = hasRecordExtraJsonColumn(db);
      const rRows = db.prepare(`
        SELECT ee.event_id, ee.record_id, ee.confidence,
               r.title, r.date_iso, r.date_text, r.private,
               ${hasRecExtraOrg ? 'r.extra_json' : "'{}'"} AS rec_extra_json
        FROM event_evidence ee
        LEFT JOIN records r ON r.id = ee.record_id
        WHERE ee.event_id IN (${ph})
      `).all(...evIds) as Array<Record<string, any>>;
      for (const rr of rRows) {
        const eid = String(rr.event_id);
        evHasEvidence.add(eid);
        const isHiddenRec = Boolean(
          rr.record_id
          && ((hideLiving && Number(rr.private)) || isRecordHiddenBySensitiveOrg(db, String(rr.record_id), cfg))
        );
        if (isHiddenRec) continue;
        evHasPublicEvidence.add(eid);
        const confs = evConfMap.get(eid) ?? [];
        confs.push(String(rr.confidence || 'unk'));
        evConfMap.set(eid, confs);
        if (rr.record_id) {
          const recs = evRecMap.get(eid) ?? [];
          const rid = String(rr.record_id);
          if (!recs.some((x) => x.id === rid)) {
            const epOrgRec = extractElectionParty(parseJson<Record<string, any>>(rr.rec_extra_json, {}));
            const showEpOrgRec = Boolean(epOrgRec) && isElectionPartyVisibleForRecord(db, rid, cfg);
            recs.push({
              id: rid,
              title: epOrgRec && showEpOrgRec ? formatElectionPartyTitle(String(rr.title || rid), epOrgRec) : String(rr.title || rid),
              date_iso: rr.date_iso ? String(rr.date_iso) : null,
              date_text: String(rr.date_text || ''),
              confidence: String(rr.confidence || 'unk'),
              href: `${cfg.url_policy.record_prefix}${rid}/`,
            });
          }
          evRecMap.set(eid, recs);
        }
      }
    }

    const orgToYear = org.to_year != null ? Number(org.to_year) : null;
    const peopleMap = new Map<string, {
      id: string;
      full_name: string;
      life: string;
      birth_year: number | null;
      death_year: number | null;
      is_living: boolean;
      in_main_component: boolean;
      profile_url: string;
      roles: string[];
      minYear: number | null;
      maxYear: number | null;
      hasOpenMembership: boolean;
      confs: string[];
      records: Array<{ id: string; title: string; date_iso: string | null; date_text: string; confidence: string; href: string }>;
    }>();
    const orgEvents: Array<any> = [];

    for (const ev of evRows) {
      const eid = String(ev.id);
      if (hideLiving && evHasEvidence.has(eid) && !evHasPublicEvidence.has(eid)) continue;
      const rawParts = evPartMap.get(eid) ?? [];
      const ownParts = rawParts.filter((p) => isOwnRole(String(p.role || '')));
      const visibleParts = hideLiving ? ownParts.filter((p) => !isPersonHiddenRow(p)) : ownParts;
      const evRecs = evRecMap.get(eid) ?? [];
      const evConfs = evConfMap.get(eid) ?? [];

      if (rawParts.length === 0) {
        // Pure organisation-level event (no person card): show in separate chronology.
        orgEvents.push({
          id: eid,
          kind: String(ev.kind),
          date_iso: ev.date_iso ? String(ev.date_iso) : null,
          year: ev.year != null ? Number(ev.year) : null,
          year_end: ev.year_end != null ? Number(ev.year_end) : null,
          precision: String(ev.precision || 'unknown'),
          orig_calendar: String(ev.orig_calendar || 'gregorian'),
          orig_date: String(ev.orig_date || ''),
          place_name: ev.place_name ? String(ev.place_name) : null,
          detail: String(ev.detail || ''),
          records: evRecs,
        });
        continue;
      }

      const evStartY = ev.year != null ? Number(ev.year) : null;
      const evEndY = ev.year_end != null ? Number(ev.year_end) : null;
      for (const pr of visibleParts) {
        const pid = String(pr.person_id);
        let card = peopleMap.get(pid);
        if (!card) {
          card = {
            id: pid,
            full_name: String(pr.full_name || pid),
            life: personYears(pr, cfg.locale),
            birth_year: pr.birth_year != null ? Number(pr.birth_year) : null,
            death_year: pr.death_year != null ? Number(pr.death_year) : null,
            is_living: Boolean(pr.is_living),
            in_main_component: Boolean(pr.in_main_component),
            profile_url: personUrl({ id: pid, slug: pr.slug ? String(pr.slug) : null, is_direct_ancestor: pr.is_direct_ancestor }, cfg),
            roles: [],
            minYear: null,
            maxYear: null,
            hasOpenMembership: false,
            confs: [],
            records: [],
          };
          peopleMap.set(pid, card);
        }
        const roleTxt = String(ev.organization_role || pr.occupation || ev.occupation || ev.detail || '').trim();
        if (roleTxt && !card.roles.some((r) => r.toLowerCase() === roleTxt.toLowerCase())) {
          card.roles.push(roleTxt);
        }
        for (const y of [evStartY, evEndY]) {
          if (y != null) {
            card.minYear = card.minYear == null ? y : Math.min(card.minYear, y);
            card.maxYear = card.maxYear == null ? y : Math.max(card.maxYear, y);
          }
        }
        if (
          String(ev.kind) === 'membership'
          && evStartY != null
          && evEndY == null
          && card.is_living
          && orgToYear == null
          && !isSingleElectionEvent({ organization_role: ev.organization_role, detail: ev.detail })
        ) {
          card.hasOpenMembership = true;
        }
        card.confs.push(...evConfs);
        for (const r of evRecs) {
          if (!card.records.some((x) => x.id === r.id)) card.records.push(r);
        }
      }
    }

    const people = Array.from(peopleMap.values())
      .sort((a, b) => (a.minYear ?? 9999) - (b.minYear ?? 9999) || a.full_name.localeCompare(b.full_name))
      .map((p) => ({
        id: p.id,
        full_name: p.full_name,
        life: p.life,
        birth_year: p.birth_year,
        death_year: p.death_year,
        is_living: p.is_living,
        in_main_component: p.in_main_component,
        profile_url: p.profile_url,
        roles: p.roles,
        years: formatPersonOrgYears(p.minYear, p.maxYear, p.hasOpenMembership, cfg.locale),
        confidence: bestConf(p.confs),
        records: p.records,
      }));

    // Organisation-level cited sources
    const srcIds = parseJson<string[]>(org.sources_json, []).filter((s) => typeof s === 'string' && s);
    const sources: Array<{ id: string; title: string; summary: string; date_iso: string | null; date_text: string; href: string }> = [];
    if (srcIds.length > 0) {
      const phS = srcIds.map(() => '?').join(',');
      const hasRecExOrg = hasRecordExtraJsonColumn(db);
      const sRows = db.prepare(`
        SELECT id, title, summary, date_iso, date_text, private,
               ${hasRecExOrg ? 'extra_json' : "'{}'"} AS rec_extra_json
        FROM records WHERE id IN (${phS})
        ORDER BY COALESCE(year, 9999), id
      `).all(...srcIds) as Array<Record<string, any>>;
      for (const s of sRows) {
        const sid = String(s.id);
        if ((hideLiving && Number(s.private)) || isRecordHiddenBySensitiveOrg(db, sid, cfg)) continue;
        const epSrc = extractElectionParty(parseJson<Record<string, any>>(s.rec_extra_json, {}));
        const epSrcVis = epSrc ? isElectionPartyVisibleForRecord(db, sid, cfg) : true;
        if (orgSensCat === 'party' && hiddenCats.has('party') && epSrc && !epSrcVis) continue;
        sources.push({
          id: sid,
          title: epSrc && epSrcVis ? formatElectionPartyTitle(String(s.title || sid), epSrc) : String(s.title || sid),
          summary: epSrc && epSrcVis ? formatElectionPartySummary(String(s.summary || ''), epSrc) : String(s.summary || ''),
          date_iso: s.date_iso ? String(s.date_iso) : null,
          date_text: String(s.date_text || ''),
          href: `${cfg.url_policy.record_prefix}${sid}/`,
        });
      }
    }

    const lat = org.seat_address_lat != null
      ? Number(org.seat_address_lat)
      : org.seat_place_lat != null
        ? Number(org.seat_place_lat)
        : null;
    const lon = org.seat_address_lon != null
      ? Number(org.seat_address_lon)
      : org.seat_place_lon != null
        ? Number(org.seat_place_lon)
        : null;
    const seatPlaceUrl = org.seat_place_id
      ? `${cfg.url_policy.place_prefix}${placeSlug(String(org.seat_place_id), parseJson(org.seat_place_extra_json, {}))}/`
      : null;
    const seatAddressUrl = org.seat_address_id
      ? `${cfg.url_policy.house_prefix}${addressSlug(String(org.seat_address_id), parseJson(org.seat_address_extra_json, {}))}/`
      : null;

    return {
      organization: {
        id: oid,
        slug: organizationSlug(oid, org.slug ? String(org.slug) : null),
        name: String(org.name || oid),
        kind: String(org.kind || 'other'),
        from_year: org.from_year != null ? Number(org.from_year) : null,
        to_year: orgToYear,
        years: formatYearRange(org.from_year != null ? Number(org.from_year) : null, orgToYear),
        is_in_liquidation: orgToYear == null && isOrganizationInLiquidation(String(org.name || '')),
        summary: String(org.summary || ''),
        url: String(org.url || ''),
        page_url: organizationUrl(oid, org.slug ? String(org.slug) : null, cfg),
        identifiers,
        primary_identifier: primaryIdentifier,
        former_names: formerNames,
        seat_place_id: org.seat_place_id ? String(org.seat_place_id) : null,
        seat_place_name: org.seat_place_name ? String(org.seat_place_name) : null,
        seat_place_url: seatPlaceUrl,
        seat_address_id: org.seat_address_id ? String(org.seat_address_id) : null,
        seat_address_label: org.seat_address_label ? String(org.seat_address_label) : null,
        seat_address_url: seatAddressUrl,
        seat_precision: String(org.seat_address_precision || (org.seat_place_lat != null ? 'obec' : '')),
        lat,
        lon,
        has_documented_source: sources.length > 0
          || people.some((p) => p.confidence === 'doc')
          || orgEvents.some((e) => e.records.some((r: any) => r.confidence === 'doc')),
      },
      people,
      show_research_clue: hasUnrelatedPair(db, people.map((p) => p.id)),
      orgEvents,
      sources,
    };
  }, dbPath);
}

export function listAddresses(limit = 2000, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const rows = db.prepare(`
      SELECT a.id, a.label, a.house_number, a.lat, a.lon, a.precision, a.extra_json,
             pl.id AS place_id, pl.name AS place_name, pl.lat AS place_lat, pl.lon AS place_lon,
             pl.extra_json AS place_extra_json,
             COUNT(DISTINCT ae.event_id) AS ev_count,
             MIN(e.year) AS min_year, MAX(e.year) AS max_year,
             COUNT(DISTINCT CASE WHEN ep.role NOT IN (${sqlRoleList(PRESENT_ROLES)}) THEN ep.person_id END) AS people_count,
             COUNT(DISTINCT ee.record_id) AS record_count
      FROM addresses a
      LEFT JOIN places pl ON pl.id = a.place_id
      LEFT JOIN address_events ae ON ae.address_id = a.id
      LEFT JOIN events e ON e.id = ae.event_id AND e.status <> 'superseded'
      LEFT JOIN event_participants ep ON ep.event_id = e.id
      LEFT JOIN event_evidence ee ON ee.event_id = e.id AND ee.record_id IS NOT NULL
      GROUP BY a.id
      ORDER BY pl.name, CAST(COALESCE(a.house_number, '99999') AS INTEGER), a.label
      LIMIT ?
    `).all(limit) as Array<Record<string, any>>;
    return rows.map((r) => {
      const ae = parseJson<Record<string, any>>(r.extra_json, {});
      const pe = parseJson<Record<string, any>>(r.place_extra_json, {});
      const plId = String(r.place_id || '');
      const minY = r.min_year != null ? Number(r.min_year) : null;
      const maxY = r.max_year != null ? Number(r.max_year) : null;
      return {
        id: String(r.id),
        slug: addressSlug(String(r.id), ae),
        label: String(r.label),
        house_number: r.house_number ? String(r.house_number) : '',
        house_name: String(ae.house_name || ''),
        settlement: String(ae.settlement || ''),
        place_id: plId,
        place_slug: placeSlug(plId, pe),
        place_name: String(r.place_name || ''),
        place_url: `${cfg.url_policy.place_prefix}${placeSlug(plId, pe)}/`,
        full_label: [r.place_name, r.label].filter(Boolean).join(' '),
        lat: r.lat != null ? Number(r.lat) : (r.place_lat != null ? Number(r.place_lat) : null),
        lon: r.lon != null ? Number(r.lon) : (r.place_lon != null ? Number(r.place_lon) : null),
        precision: String(r.precision || 'obec') || 'obec',
        years: minY != null ? [minY, maxY ?? minY] as [number, number] : null,
        people_count: Number(r.people_count || 0),
        record_count: Number(r.record_count || 0),
        event_count: Number(r.ev_count),
        url: `${cfg.url_policy.house_prefix}${addressSlug(String(r.id), ae)}/`,
      };
    });
  }, dbPath);
}

export function listPlaces(dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const rows = db.prepare(`
      SELECT pl.id, pl.name, pl.country, pl.extra_json,
             (SELECT COUNT(*) FROM addresses a WHERE a.place_id = pl.id) AS house_count,
             (SELECT COUNT(*) FROM events e WHERE e.place_id = pl.id AND e.status <> 'superseded') AS ev_count
      FROM places pl
      ORDER BY ev_count DESC, house_count DESC, pl.name
    `).all() as Array<Record<string, any>>;
    return rows.map((r) => {
      const pe = parseJson<Record<string, any>>(r.extra_json, {});
      return {
        id: String(r.id),
        slug: placeSlug(String(r.id), pe),
        name: String(r.name),
        country: String(r.country || ''),
        house_count: Number(r.house_count),
        event_count: Number(r.ev_count),
        url: `${cfg.url_policy.place_prefix}${placeSlug(String(r.id), pe)}/`,
      };
    });
  }, dbPath);
}

export function listRecords(limit = 100, offset = 0, dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const hasRecEx = hasRecordExtraJsonColumn(db);
    const rows = db.prepare(`
      SELECT r.id, r.title, r.kind, r.date_iso, r.date_text, r.summary, r.extraction_state,
             ${hasRecEx ? 'r.extra_json' : "'{}'"} AS rec_extra_json,
             v.title AS volume_title, v.archive
      FROM records r
      LEFT JOIN volumes v ON v.id = r.volume_id
      ORDER BY COALESCE(r.year, 9999), r.id
    `).all() as Array<Record<string, any>>;
    const visible = rows.filter((r) => !isRecordHiddenBySensitiveOrg(db, String(r.id), cfg));
    return visible.slice(offset, offset + limit).map((r) => {
      const rid = String(r.id);
      const ep = extractElectionParty(parseJson<Record<string, any>>(r.rec_extra_json, {}));
      const showEp = Boolean(ep) && isElectionPartyVisibleForRecord(db, rid, cfg);
      return {
        id: rid,
        title: ep && showEp ? formatElectionPartyTitle(String(r.title || rid), ep) : String(r.title || rid),
        kind: String(r.kind || 'other'),
        date_iso: r.date_iso ? String(r.date_iso) : null,
        date_text: String(r.date_text || ''),
        summary: ep && showEp ? formatElectionPartySummary(String(r.summary || ''), ep) : String(r.summary || ''),
        extraction_state: String(r.extraction_state || 'complete'),
        volume_title: String(r.volume_title || ''),
        archive: String(r.archive || ''),
        href: `${cfg.url_policy.record_prefix}${rid}/`,
      };
    });
  }, dbPath);
}

export function listVisibleRecordsForPage(dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const hasRecEx = hasRecordExtraJsonColumn(db);
    const rows = db.prepare(`
      SELECT r.id, r.kind, r.date_iso, r.date_text, r.year, r.title, r.summary,
             r.reading_confidence, r.reading_review, r.reading_note,
             ${hasRecEx ? 'r.extra_json' : "'{}'"} AS rec_extra_json,
             v.title AS volume_title
      FROM records r
      LEFT JOIN volumes v ON v.id = r.volume_id
      ORDER BY COALESCE(r.year, 9999) DESC, r.id
    `).all() as Array<Record<string, any>>;
    return rows
      .filter((r) => !isRecordHiddenBySensitiveOrg(db, String(r.id), cfg))
      .map((r) => {
        const { rec_extra_json, ...rest } = r;
        const rid = String(rest.id);
        const ep = extractElectionParty(parseJson<Record<string, any>>(rec_extra_json, {}));
        const showEp = Boolean(ep) && isElectionPartyVisibleForRecord(db, rid, cfg);
        if (!ep || !showEp) return rest;
        return {
          ...rest,
          title: formatElectionPartyTitle(String(rest.title || rid), ep),
          summary: formatElectionPartySummary(String(rest.summary || ''), ep),
        };
      });
  }, dbPath);
}

// SQLite marks a window in the indexed text. Transfer its markers to the
// original spelling, counting both positions occupied by ß in the index.
function originalSnippet({ snippet, body, original }: Record<string, any>): string {
  if (!original || !snippet) return snippet ?? '';
  const plain = snippet.replace(/[\x01-\x03]/g, '');
  let offset = body.indexOf(plain);
  if (offset < 0) return snippet;
  const letters = new Map<number, string>();
  let pos = 0;
  for (const letter of original) {
    if (pos >= offset + plain.length) break;
    if (pos >= offset) letters.set(pos, letter);
    pos += /[ßẞ]/.test(letter) ? 2 : letter.length;
  }
  return snippet.replace(/[^\x01-\x03]/g, () => letters.get(offset++) ?? '');
}

export function searchFts(query: string, entityType?: string, limit = 30, dbPath?: string) {
  const folded = foldSearchLetters(foldAscii(query)).replace(/[^\w\s*"]/g, ' ').trim();
  if (!folded) return [];
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const orgsEnabled = organizationsEnabledInDb(db, cfg);
    if (entityType === 'organization' && !orgsEnabled) return [];
    const allowedTypes = orgsEnabled
      ? ['person', 'record', 'organization', 'log', 'story', 'research']
      : ['person', 'record', 'log', 'story', 'research'];
    const typed = entityType && allowedTypes.includes(entityType);
    const orgClause = orgsEnabled ? '' : "AND entity_type != 'organization'";
    let rows: Array<Record<string, any>>;
    try {
      rows = db.prepare(`
        SELECT entity_type, entity_id, title, original, CASE WHEN original IS NOT NULL THEN body END AS body,
               snippet(visitor_fts, 3, char(1), char(2), char(3), 20) AS snippet
        FROM visitor_fts WHERE visitor_fts MATCH ? AND entity_type != 'private_record' ${orgClause} ${typed ? 'AND entity_type = ?' : ''}
        ORDER BY rank LIMIT ?
      `).all(folded, ...(typed ? [entityType] : []), limit) as Array<Record<string, any>>;
    } catch {
      return [];
    }

    const tDict = getDictionary(cfg.locale);
    const out: Array<any> = [];
    for (const r of rows) {
      const et = String(r.entity_type);
      const eid = String(r.entity_id);
      let url: string | null = null;
      let displayTitle = String(r.title || eid);
      let badge: string | null = null;
      if (et === 'person') {
        const p = db.prepare(`
          SELECT p.id, p.slug, p.full_name, p.surname, p.maiden_surname, p.sex,
                 pc.is_direct_ancestor, pc.in_main_component, pc.primary_kekule
          FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
          WHERE p.id = ?
        `).get(eid) as Record<string, any> | undefined;
        if (p) {
          displayTitle = String(p.full_name || eid);
          url = personUrl({ id: String(p.id), slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg);
          if (!p.in_main_component) {
            badge = personRelationLabel({
              in_main_component: false,
              primary_kekule: p.primary_kekule != null ? Number(p.primary_kekule) : null,
              sex: String(p.sex || 'U'),
              surname: String(p.surname || ''),
              maiden_surname: String(p.maiden_surname || ''),
              full_name: displayTitle,
            }, cfg, tDict);
          }
        }
      } else if (et === 'record') {
        if (isRecordHiddenBySensitiveOrg(db, eid, cfg)) continue;
        const hasRecExFts = hasRecordExtraJsonColumn(db);
        const rec = db.prepare(`SELECT title, ${hasRecExFts ? 'extra_json' : "'{}'"} AS rec_extra_json FROM records WHERE id = ?`).get(eid) as { title?: string; rec_extra_json?: string } | undefined;
        if (rec?.title) {
          displayTitle = formatRecordTitleAndSummary(db, eid, rec.title, '', cfg, rec.rec_extra_json ?? '{}').title;
        }
        url = `${cfg.url_policy.record_prefix}${eid}/`;
      } else if (et === 'organization') {
        if (!orgsEnabled) continue;
        const hasSensCol = hasOrgSensitiveCategoryColumn(db);
        const org = db.prepare(
          `SELECT id, slug, name, kind, sources_json, ${hasSensCol ? 'sensitive_category' : "''"} AS sensitive_category FROM organizations WHERE id = ?`
        ).get(eid) as Record<string, any> | undefined;
        if (!org || !isOrganizationVisible(db, eid, org.sources_json ? String(org.sources_json) : null, cfg, String(org.sensitive_category || ''))) continue;
        displayTitle = String(org.name || eid);
        url = organizationUrl(eid, org.slug ? String(org.slug) : null, cfg);
        badge = tDict.organizationKinds[String(org.kind || 'other')] ?? null;
      }
      out.push({
        entity_type: et,
        entity_id: eid,
        title: displayTitle,
        badge,
        // search.astro renders highlights as HTML. Escape the indexed text first.
        snippet: originalSnippet(r).replaceAll('\x03', '…').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
          .replaceAll('\x01', '<mark>').replaceAll('\x02', '</mark>'),
        url,
      });
    }
    return out;
  }, dbPath);
}

/** Whose large-print sheet exists: everyone with a page who is not living. */
export function listSheetSlugs(dbPath?: string): { ancestors: string[]; relatives: string[] } {
  return withDb((db) => {
    const slugs = (where: string) => db.prepare(`SELECT COALESCE(p.slug, p.id) AS slug FROM persons p JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_living = 0 AND ${where} ORDER BY p.id`).all().map((r) => String(r.slug)).filter((slug) => !isRestrictedId(slug));
    return { ancestors: slugs('pc.is_direct_ancestor = 1'), relatives: slugs('pc.in_main_component = 1 AND pc.is_direct_ancestor = 0') };
  }, dbPath);
}

/** Whether an id stands for someone the site hides. */
export const isHiddenPerson = (id: string): boolean => isRestrictedId(id);

export function listStaticSlugs(dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfigFromDb(db);
    const ancestors = (db.prepare(`
      SELECT COALESCE(p.slug, p.id) AS slug
      FROM persons p JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
    `).all() as Array<{ slug: string }>).map((r) => r.slug).filter((slug) => !isRestrictedId(slug));

    const relatives = (db.prepare(`
      SELECT COALESCE(p.slug, p.id) AS slug
      FROM persons p JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.in_main_component = 1 AND pc.is_direct_ancestor = 0
    `).all() as Array<{ slug: string }>).map((r) => r.slug).filter((slug) => !isRestrictedId(slug));

    const addresses = (db.prepare('SELECT id, extra_json FROM addresses').all() as Array<{ id: string; extra_json?: string }>)
      .map((r) => addressSlug(r.id, parseJson<Record<string, any>>(r.extra_json, {})));
    const places = (db.prepare('SELECT id, extra_json FROM places').all() as Array<{ id: string; extra_json?: string }>)
      .map((r) => placeSlug(r.id, parseJson<Record<string, any>>(r.extra_json, {})));
    const records = (db.prepare('SELECT id FROM records').all() as Array<{ id: string }>)
      .filter((r) => !isRecordHiddenBySensitiveOrg(db, r.id, cfg))
      .map((r) => r.id);
    const hasSensCol = organizationsEnabledInDb(db, cfg) && hasOrgSensitiveCategoryColumn(db);
    const organizations = organizationsEnabledInDb(db, cfg)
      ? (db.prepare(`SELECT id, slug, sources_json, ${hasSensCol ? 'sensitive_category' : "''"} AS sensitive_category FROM organizations ORDER BY id`).all() as Array<{ id: string; slug?: string | null; sources_json?: string | null; sensitive_category?: string | null }>)
          .filter((r) => isOrganizationVisible(db, r.id, r.sources_json, cfg, r.sensitive_category))
          .map((r) => organizationSlug(r.id, r.slug))
      : [];
    const photos = photoRows(db)
      .filter((d) => storedFaces(d.marks_json).length > 0 && mediaFile(resolveMediaRoot(), 'crops', `${d.id}.jpg`)).map((d) => d.id);
    return { ancestors, relatives, addresses, places, records, organizations, photos };
  }, dbPath);
}

function getProjectConfigFromDb(db: DatabaseSync): ProjectConfig {
  const row = db.prepare("SELECT value FROM _meta WHERE key='project_json'").get() as { value?: string } | undefined;
  const raw = parseJson<Partial<ProjectConfig>>(row?.value, {});
  return {
    schema_version: raw.schema_version ?? 1,
    id: raw.id ?? 'family',
    locale: raw.locale ?? 'cs',
    name: raw.name ?? 'Genealogy',
    root_person_id: raw.root_person_id ?? 'I1',
    adapters: raw.adapters ?? ['cz'],
    url_policy: {
      ancestor_prefix: raw.url_policy?.ancestor_prefix ?? '/osoba/',
      relative_prefix: raw.url_policy?.relative_prefix ?? '/pribuzny/',
      house_prefix: raw.url_policy?.house_prefix ?? '/dum/',
      place_prefix: raw.url_policy?.place_prefix ?? '/obec/',
      record_prefix: raw.url_policy?.record_prefix ?? '/zdroj/',
      line_prefix: raw.url_policy?.line_prefix ?? '/rod/',
      organization_prefix: raw.url_policy?.organization_prefix,
    },
      living_policy: raw.living_policy ?? { show_on_web: false, presumed_dead_after_years: 100 },
      lineages: raw.lineages ?? [],
      hypotheses: raw.hypotheses ?? [],
      historical_events: raw.historical_events ?? [],
      branch_redirects: raw.branch_redirects ?? { branches: {}, persons: {} },
      site: raw.site ?? {},
    };
}
