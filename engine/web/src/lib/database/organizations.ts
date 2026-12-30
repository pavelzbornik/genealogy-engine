import { displayName } from './readerNames.ts';
import { YEAR_COLUMNS, personYears } from '../yearText.ts';
import type { DatabaseSync } from 'node:sqlite';
import { isOwnRole, sqlRoleList, OWN_ROLES } from '../roles.ts';
import {
  extractElectionParty, formatElectionPartySummary, formatElectionPartyTitle, isSingleElectionEvent,
} from '../personLabels.ts';
import { withDb } from './access.ts';
import { parseJson, getProjectConfigFromDb } from './project.ts';
import {
  placeSlug, addressSlug, personUrl, organizationSlug, organizationUrl, formatYearRange,
  formatPersonOrgYears,
} from './shared.ts';
import {
  organizationsEnabledInDb, hideLivingOnWeb, normalizeSensitiveCategory, hiddenSensitiveOrgCategories,
  hasOrgSensitiveCategoryColumn, hasEventYearEndColumn, hasRecordExtraJsonColumn,
  isElectionPartyVisibleForRecord, isRecordHiddenBySensitiveOrg, EVENT_PUBLIC_SQL,
  isOrganizationVisible,
} from './visibility.ts';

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

const LIQUIDATION_NAME_RE = /\b(?:v\s+likvidaci|en\s+liquidation|in\s+liquidation)\b/i;

function isOrganizationInLiquidation(name: string): boolean {
  return LIQUIDATION_NAME_RE.test(String(name || ''));
}

function isPersonHiddenRow(row: { is_living?: unknown; privacy?: unknown }): boolean {
  const living = row.is_living == null ? true : Boolean(Number(row.is_living));
  const priv = String(row.privacy || '').trim().toLowerCase();
  return living || (priv !== '' && priv !== 'default');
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
            full_name: displayName(db, cfg.locale, pr, pid),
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
