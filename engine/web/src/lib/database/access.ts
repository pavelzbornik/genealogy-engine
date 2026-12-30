/**
 * Unified read-only SQLite access layer for genealogy-engine web (SSR + SSG).
 *
 * Node 22.13.0 made `node:sqlite` available without a flag. Astro requires
 * Node 22.23.4 or newer. Every page of the website
 * (ancestors, relatives, houses/addresses, places, records, lineages, search)
 * reads from the exact same canonical + computed tables in `engine.sqlite`.
 */
import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import path from 'node:path';
import { getDictionary } from '../../i18n/index.ts';
import { anyHidden, readGeneration, releaseCopy, withFilteredCopy } from '../restricted.ts';
import { type ProjectConfig, getProjectConfigFromDb } from './project.ts';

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

/** Which of a record's crop (crops/) and full scan (sources/) the web may link; none for a private record. */
export function recordMediaFlags(mediaRoot: string, recordId: string, isPrivate: unknown) {
  if (Number(isPrivate)) return { has_img: false, has_full: false };
  return {
    has_img: mediaFile(mediaRoot, 'crops', `${recordId}.jpg`) !== null,
    has_full: mediaFile(mediaRoot, 'sources', `${recordId}.jpg`) !== null,
  };
}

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

export function getProjectConfig(dbPath?: string): ProjectConfig {
  return withDb(getProjectConfigFromDb, dbPath);
}
