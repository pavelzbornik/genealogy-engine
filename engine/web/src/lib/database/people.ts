import { displayName, distinguishLinks, familyLabel, statedAge } from './readerNames.ts';
import { YEAR_COLUMNS, personYears } from '../yearText.ts';
import { getRoutes } from '../../i18n/index.ts';
import { isRestrictedId } from '../restricted.ts';
import { isOwnRole, sqlRoleList, OWN_ROLES, PRESENT_ROLES } from '../roles.ts';
import { personGaps } from '../personGaps.ts';
import { photoFaces, photoRows, storedFaces } from '../photoPage.ts';
import { pedigreeSteps, publicStep, weakestStep, type LineEnd, type Step } from '../pedigreeSteps.ts';
import { likelyYears, personSearches } from '../personSearches.ts';
import {
  eventTimelineYear, extractElectionParty, formatElectionPartyEventDetail, formatElectionPartySummary,
  formatElectionPartyTitle, isoDateYear, isSingleElectionEvent, isUsefulBirthWindow,
} from '../personLabels.ts';
import { resolveMediaRoot, mediaFile, recordMediaFlags, withDb } from './access.ts';
import { parseJson, getProjectConfigFromDb } from './project.ts';
import { placeSlug, addressSlug, personUrl, organizationUrl, sanitizeRecordUrl, formatPersonOrgYears } from './shared.ts';
import {
  PUBLIC_LOG_KINDS, hasOrganizationsTable, organizationsEnabledInDb, normalizeSensitiveCategory,
  hiddenSensitiveOrgCategories, hasOrgSensitiveCategoryColumn, hasEventYearEndColumn,
  hasRecordExtraJsonColumn, eventHasElectionPartyRecord, isRecordHiddenBySensitiveOrg,
  isOrganizationVisible, publicResearchFields,
} from './visibility.ts';
import { vitalRegisterDocIds } from './evidence.ts';

export interface PersonSummary extends ReturnType<typeof familyLabel> {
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
            full_name: displayName(db, cfg.locale, r),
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
      age_text: statedAge(db, eid, pid, e.role, e.role_age),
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
      ...familyLabel(db, cfg.locale, row),
      sex: String(row.sex || 'U'),
      is_direct_ancestor: Boolean(row.is_direct_ancestor),
      primary_kekule: row.primary_kekule != null ? Number(row.primary_kekule) : null,
      is_living: row.is_living == null || Boolean(row.is_living), // nothing known counts as living, as in the books
      derived_status: String(row.derived_status || 'unk'),
      birth_year: row.birth_year != null ? Number(row.birth_year) : null,
      death_year: row.death_year != null ? Number(row.death_year) : null,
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
      ORDER BY COALESCE(pc.birth_year, pc.death_year, 9999), p.full_name, p.id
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
      ORDER BY COALESCE(pc.birth_year, pc.death_year, 9999), p.full_name, p.id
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
        ORDER BY COALESCE(pc.birth_year, pc.death_year, 9999), p.full_name, p.id
      `).all(...parentIds, pid) as Array<Record<string, any>>;
      siblings = siblingRows.map(makeSummary);
    }

    distinguishLinks(parents.map((p) => p.person), cfg.locale);
    distinguishLinks(partners, cfg.locale);
    distinguishLinks(children, cfg.locale);
    distinguishLinks(siblings, cfg.locale);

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
    // don't clutter the person's own parish register records unless also directly linked to this person!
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
    let ancestryPath: Array<{ shortName: string; k: number; full_name: string; years: string; url: string; current: boolean }> = [];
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
            full_name: displayName(db, cfg.locale, r),
            years: personYears(r, cfg.locale),
            url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg),
            shortName: r.full_name && !isRestrictedId(r.id) && displayName(db, cfg.locale, r) === r.full_name
              ? r.full_name.split(' ')[0] : displayName(db, cfg.locale, r),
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
            full_name: displayName(db, cfg.locale, r),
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
          const named = originals.filter((s) => String(s.name).trim() === String(copy.name).trim() && s.linked?.includes(pid));
          // A copy that lost its original (a title changed by hand) may belong to any of the holder's cards.
          copy.linked = (named.length ? named : originals).flatMap((s) => s.linked ?? []);
        }
      }
    }
    const owners = new Set([pid, ...anchors, ...[...notes, ...copies].flatMap((s) => s.linked ?? [])]);
    const resRows = db.prepare(`
      SELECT rip.person_id, ri.public_title, ri.status, ri.public_flag, ri.extra_json
      FROM research_item_persons rip
      JOIN research_items ri ON ri.id = rip.item_id
      WHERE rip.person_id IN (${[...owners].map(() => '?').join(',')})
      ORDER BY CASE WHEN ri.status IN ('uzavreno', 'closed') THEN 1 ELSE 0 END, ri.id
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
        ...familyLabel(db, cfg.locale, pRow, pExtra.years_text),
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
      return { name: displayName(db, cfg.locale, p), short: String(p.given_name || displayName(db, cfg.locale, p)), sex: String(p.sex || 'U'), years: personYears(p, cfg.locale),
        url: personUrl({ id: pid, slug: p.slug ? String(p.slug) : null, is_direct_ancestor: p.is_direct_ancestor }, cfg) ?? null };
    });
    return { id, caption: photo.caption, img: `/img/${id}.jpg`, full: mediaFile(mediaRoot, 'sources', `${id}.jpg`) ? `/sources/${id}.jpg` : `/img/${id}.jpg`, ...seen };
  }, dbPath);
}

/** Whether an id stands for someone the site hides. */
export const isHiddenPerson = (id: string): boolean => isRestrictedId(id);
