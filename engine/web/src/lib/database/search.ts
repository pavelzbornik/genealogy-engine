import { displayName } from './readerNames.ts';
import { getDictionary } from '../../i18n/index.ts';
import { foldSearchLetters } from '../searchLetters.js';
import { personRelationLabel } from '../personLabels.ts';
import { withDb } from './access.ts';
import { getProjectConfigFromDb } from './project.ts';
import { foldAscii, personUrl, organizationUrl } from './shared.ts';
import {
  organizationsEnabledInDb, hasOrgSensitiveCategoryColumn, hasRecordExtraJsonColumn,
  formatRecordTitleAndSummary, isRecordHiddenBySensitiveOrg, isOrganizationVisible,
} from './visibility.ts';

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
          displayTitle = displayName(db, cfg.locale, p);
          url = personUrl({ id: String(p.id), slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg);
          if (!p.in_main_component) {
            badge = personRelationLabel({
              in_main_component: false,
              primary_kekule: p.primary_kekule != null ? Number(p.primary_kekule) : null,
              sex: String(p.sex || 'U'),
              surname: String(p.surname || ''),
              maiden_surname: String(p.maiden_surname || ''),
              full_name: String(p.full_name || ''),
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
