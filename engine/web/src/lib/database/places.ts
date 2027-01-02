import { displayName } from './readerNames.ts';
import { YEAR_COLUMNS, personYears, yearText } from '../yearText.ts';
import { getDictionary } from '../../i18n/index.ts';
import { sqlRoleList, OWN_ROLES, PRESENT_ROLES } from '../roles.ts';
import { resolveMediaRoot, mediaFile, withDb } from './access.ts';
import { parseJson, getProjectConfigFromDb } from './project.ts';
import { isVillageOnlyPrecision, readMapItem, readPictureItem } from '../vocab.js';
import { placeSlug, addressSlug, personUrl, organizationSlug, organizationUrl, formatYearRange } from './shared.ts';
import {
  hasOrganizationsTable, organizationsEnabledInDb, hideLivingOnWeb, normalizeSensitiveCategory,
  hiddenSensitiveOrgCategories, hasOrgSensitiveCategoryColumn, hasRecordExtraJsonColumn,
  eventHasElectionPartyRecord, formatRecordTitleAndSummary, isRecordHiddenBySensitiveOrg,
  EVENT_PUBLIC_SQL, isOrganizationVisible,
} from './visibility.ts';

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
    const villageMaps = parseJson<Array<{ img: string; caption?: string; house?: string; popis?: string; dum?: string }>>(addr.place_maps_json, [])
      .map((m) => readMapItem(m));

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
          full_name: displayName(db, cfg.locale, r, r.person_id),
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
        images: parseJson<Array<{ img: string; caption?: string; popis?: string; alt?: string }>>(addr.images_json, [])
          .map((pic) => readPictureItem(pic)),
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
        list.push({ id: pid, name: displayName(db, cfg.locale, r) });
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
    const maps = parseJson<Array<{ img: string; caption?: string; house?: string; popis?: string; dum?: string }>>(pl.maps_json, [])
      .filter((m) => mediaFile(mediaRoot, 'crops', `${m.img}.jpg`) !== null)
      .map((m) => readMapItem(m));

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
    const located = mappedHouses.filter((h) => !isVillageOnlyPrecision(h.precision)).length;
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
          full_name: displayName(db, cfg.locale, p),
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
