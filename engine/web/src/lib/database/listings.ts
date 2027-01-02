import { isRestrictedId } from '../restricted.ts';
import { photoRows, storedFaces } from '../photoPage.ts';
import { resolveMediaRoot, mediaFile, withDb } from './access.ts';
import { parseJson, getProjectConfigFromDb } from './project.ts';
import { placeSlug, addressSlug, organizationSlug } from './shared.ts';
import {
  organizationsEnabledInDb, hasOrgSensitiveCategoryColumn, isRecordHiddenBySensitiveOrg,
  isOrganizationVisible, publicResearchFields,
} from './visibility.ts';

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
      openResearch: db.prepare("SELECT public_flag, public_title FROM research_items WHERE public_flag = 1 AND COALESCE(status, '') NOT IN ('uzavreno', 'closed')")
        .all().filter((row) => publicResearchFields(row, {})).length,
    };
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
