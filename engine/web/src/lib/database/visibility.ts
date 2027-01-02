import type { DatabaseSync } from 'node:sqlite';
import { showsLiving } from '../restricted.ts';
import { sqlRoleList, OWN_ROLES } from '../roles.ts';
import { extractElectionParty, formatElectionPartySummary, formatElectionPartyTitle } from '../personLabels.ts';
import { type ProjectConfig, parseJson } from './project.ts';

/** SQL for the research log lines that visitors may see. Removals and merges carry a reason typed for the family,
 *  and the correction of a SIDE card quotes a card that the site may hide.
 *  Same kinds as _INTERNAL_LOG_KINDS in the Python projection. */
export const PUBLIC_LOG_KINDS = "COALESCE(kind, '') NOT IN ('removal', 'merge', 'privacy', 'side_note_correction')";

export function hasOrganizationsTable(db: DatabaseSync): boolean {
  return Boolean(db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'").get());
}

export function organizationsEnabledInDb(db: DatabaseSync, cfg: ProjectConfig): boolean {
  if (cfg.site?.features?.organizations === false) return false;
  if (!hasOrganizationsTable(db)) return false;
  if (cfg.site?.features?.organizations === true) return true;
  const row = db.prepare('SELECT COUNT(*) AS c FROM organizations').get() as { c: number };
  return Number(row?.c || 0) > 0;
}

export function hideLivingOnWeb(cfg: ProjectConfig): boolean {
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

export function hasOrgSensitiveCategoryColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('organizations')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'sensitive_category');
}

export function hasEventYearEndColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('events')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'year_end');
}

export function hasRecordExtraJsonColumn(db: DatabaseSync): boolean {
  const cols = db.prepare("PRAGMA table_info('records')").all() as Array<{ name: string }>;
  return cols.some((c) => c.name === 'extra_json');
}

function recordElectionParty(db: DatabaseSync, recordId: string): ReturnType<typeof extractElectionParty> {
  if (!hasRecordExtraJsonColumn(db)) return null;
  const row = db.prepare('SELECT extra_json FROM records WHERE id = ?').get(recordId) as { extra_json?: string } | undefined;
  if (!row?.extra_json) return null;
  return extractElectionParty(parseJson<Record<string, any>>(row.extra_json, {}));
}

export function eventHasElectionPartyRecord(db: DatabaseSync, eventId: string): boolean {
  if (!hasRecordExtraJsonColumn(db)) return false;
  const rows = db.prepare(`
    SELECT r.extra_json
    FROM event_evidence ee
    JOIN records r ON r.id = ee.record_id
    WHERE ee.event_id = ? AND r.extra_json LIKE '%election_party%'
  `).all(eventId) as Array<{ extra_json?: string }>;
  return rows.some((r) => extractElectionParty(parseJson<Record<string, any>>(r.extra_json, {})) !== null);
}

export function isElectionPartyVisibleForRecord(db: DatabaseSync, recordId: string, cfg: ProjectConfig): boolean {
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

// An event is publicly backed if it has no evidence rows, or at least one non-private record (or unlinked evidence).
export const EVENT_PUBLIC_SQL = `(
  NOT EXISTS (SELECT 1 FROM event_evidence ee WHERE ee.event_id = e.id)
  OR EXISTS (
    SELECT 1 FROM event_evidence ee
    LEFT JOIN records r ON r.id = ee.record_id
    WHERE ee.event_id = e.id AND (ee.record_id IS NULL OR COALESCE(r.private, 0) = 0)
  )
)`;

export function isOrganizationVisible(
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

export function publicResearchFields(row: Record<string, unknown>, extra: Record<string, unknown>) {
  if (row.public_flag !== 1 || typeof row.public_title !== 'string' || !row.public_title.trim()) return null;
  const remaining = extra.public_remaining;
  return {
    title: row.public_title,
    status: String(row.status || 'k_provereni'),
    next_step: typeof remaining === 'string' && remaining.trim() ? remaining : null,
  };
}
