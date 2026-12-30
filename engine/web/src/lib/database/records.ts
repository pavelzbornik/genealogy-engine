import { displayName, statedAge } from './readerNames.ts';
import { YEAR_COLUMNS, personYears } from '../yearText.ts';
import { getDictionary } from '../../i18n/index.ts';
import { isRestrictedId, restrictedMediaIds } from '../restricted.ts';
import { mediaRecordId } from '../media.ts';
import { marksOfRecord } from '../scanMarks.ts';
import {
  extractElectionParty, extractSoleTraderInfo, formatElectionPartyEventDetail,
  formatElectionPartySummary, formatElectionPartyTitle,
} from '../personLabels.ts';
import { resolveMediaRoot, recordMediaFlags, withDb } from './access.ts';
import { parseJson, getProjectConfigFromDb } from './project.ts';
import { addressSlug, personUrl, organizationUrl, sanitizeRecordUrl, recordUrlKind } from './shared.ts';
import {
  hasOrganizationsTable, organizationsEnabledInDb, normalizeSensitiveCategory,
  hiddenSensitiveOrgCategories, hasOrgSensitiveCategoryColumn, hasEventYearEndColumn,
  hasRecordExtraJsonColumn, isElectionPartyVisibleForRecord, isRecordHiddenBySensitiveOrg,
  isOrganizationVisible,
} from './visibility.ts';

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
          full_name: displayName(db, cfg.locale, ep, ep.person_id),
          role: String(ep.role || ''),
          occupation: ep.occupation ? String(ep.occupation) : null,
          age_text: statedAge(db, eid, epPid, ep.role, ep.age_text),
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
          return { living, name: living ? getDictionary(cfg.locale).bigFamily.livingPerson : displayName(db, cfg.locale, row), years: personYears(row, cfg.locale),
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
        full_name: displayName(db, cfg.locale, p, p.person_id),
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
