/**
 * Overview statistics, inherited given names, implex summary, and non-living ancestor calendar
 * computed directly from engine.sqlite (ported from rodokmen-skill #243, #237, #240, #238).
 */
import { displayName } from './database/readerNames.ts';
import { isRestrictedId } from './restricted.ts';
import { withDb, getProjectConfig } from './db.ts';
import { YEAR_COLUMNS, personYears, yearText } from './yearText.ts';

export interface DemographicStats {
  lifespanCount: number;
  medianLifespan: number | null;
  avgLifespan: number | null;
  groomMarriageCount: number;
  avgGroomAge: number | null;
  brideMarriageCount: number;
  avgBrideAge: number | null;
  topOccupations: Array<{ name: string; count: number }>;
}

export interface GivenNameStat {
  name: string;
  count: number;
  byLine: Array<{ line: string; count: number }>;
}

export interface ImplexEntry {
  id: string;
  full_name: string;
  years: string;
  birth_year: number | null;
  death_year: number | null;
  primary_kekule: number;
  kekules: number[];
  paths: number;
  profile_url: string | undefined;
}

export interface CalendarItem {
  kind: string;
  year: number;
  /** The year with its certainty. */
  year_text: string;
  month: number;
  day: number;
  person_id: string;
  full_name: string;
  profile_url: string | undefined;
}

export interface CalendarData {
  total: number;
  byMonth: Record<number, Record<number, CalendarItem[]>>;
}

function round1(n: number): number {
  return Math.round(n * 10) / 10;
}

function ancestorLineRoot(k: number | null): number | null {
  if (!k || k < 8) return null;
  let cur = k;
  while (cur >= 16) cur = Math.floor(cur / 2);
  return cur;
}

export function computeDemographics(
  persons: Array<{ is_direct_ancestor?: number; is_living?: number; birth_year?: number | null; death_year?: number | null }>,
  marriages: Array<{ year?: number | null; role?: string; birth_year?: number | null }>,
  occupations: string[],
): DemographicStats {
  const lifespans: number[] = [];
  for (const p of persons) {
    if (!p.is_direct_ancestor || p.is_living) continue;
    if (p.birth_year != null && p.death_year != null) {
      const age = p.death_year - p.birth_year;
      if (age >= 0 && age <= 115) lifespans.push(age);
    }
  }
  lifespans.sort((a, b) => a - b);
  let medianLifespan: number | null = null;
  let avgLifespan: number | null = null;
  if (lifespans.length > 0) {
    const mid = Math.floor(lifespans.length / 2);
    medianLifespan = lifespans.length % 2 === 1
      ? lifespans[mid]
      : round1((lifespans[mid - 1] + lifespans[mid]) / 2);
    avgLifespan = round1(lifespans.reduce((s, v) => s + v, 0) / lifespans.length);
  }

  const groomAges: number[] = [];
  const brideAges: number[] = [];
  for (const m of marriages) {
    if (m.year == null || m.birth_year == null) continue;
    const age = m.year - m.birth_year;
    if (age < 12 || age > 85) continue;
    if (m.role === 'groom') groomAges.push(age);
    else if (m.role === 'bride') brideAges.push(age);
  }

  const occCounts = new Map<string, { label: string; count: number }>();
  for (const raw of occupations) {
    const clean = String(raw || '').trim();
    if (!clean) continue;
    const key = clean.toLowerCase();
    const cur = occCounts.get(key);
    if (cur) cur.count += 1;
    else occCounts.set(key, { label: clean.charAt(0).toUpperCase() + clean.slice(1), count: 1 });
  }
  const topOccupations = Array.from(occCounts.values())
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label))
    .slice(0, 10)
    .map((o) => ({ name: o.label, count: o.count }));

  return {
    lifespanCount: lifespans.length,
    medianLifespan,
    avgLifespan,
    groomMarriageCount: groomAges.length,
    avgGroomAge: groomAges.length ? round1(groomAges.reduce((s, v) => s + v, 0) / groomAges.length) : null,
    brideMarriageCount: brideAges.length,
    avgBrideAge: brideAges.length ? round1(brideAges.reduce((s, v) => s + v, 0) / brideAges.length) : null,
    topOccupations,
  };
}

export function computeGivenNames(
  ancestors: Array<{ surname?: string | null; given_name?: string | null; full_name?: string | null; primary_kekule?: number | null }>,
  lineNames: Record<number, string>,
): GivenNameStat[] {
  const byName = new Map<string, { name: string; count: number; lines: Map<string, number> }>();
  for (const a of ancestors) {
    if (!a.given_name && a.surname && a.surname === a.full_name) continue;
    const raw = String(a.given_name || a.full_name || '').trim();
    const first = raw.split(/\s+/)[0]?.replace(/[.,;()]/g, '') || '';
    if (first.length < 2 || /^(nn|n\.|unknown|neuveden)/i.test(first)) continue;
    const key = first.toLowerCase();
    let rec = byName.get(key);
    if (!rec) {
      rec = { name: first, count: 0, lines: new Map() };
      byName.set(key, rec);
    }
    rec.count += 1;
    const lk = ancestorLineRoot(a.primary_kekule ?? null);
    if (lk && lineNames[lk]) {
      rec.lines.set(lineNames[lk], (rec.lines.get(lineNames[lk]) ?? 0) + 1);
    }
  }
  return Array.from(byName.values())
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
    .slice(0, 15)
    .map((r) => ({
      name: r.name,
      count: r.count,
      byLine: Array.from(r.lines.entries())
        .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .map(([line, count]) => ({ line, count })),
    }));
}

export function computeImplexEntries(
  rows: Array<{
    id: string;
    full_name: string;
    primary_kekule: number | null;
    all_kekules: number[];
    years: string;
    birth_year: number | null;
    death_year: number | null;
    profile_url: string | undefined;
  }>,
): ImplexEntry[] {
  return rows
    .filter((r) => r.all_kekules.length > 1 && r.primary_kekule != null)
    .map((r) => ({
      id: r.id,
      full_name: r.full_name,
      years: r.years,
      birth_year: r.birth_year,
      death_year: r.death_year,
      primary_kekule: r.primary_kekule!,
      kekules: [...r.all_kekules].sort((a, b) => a - b),
      paths: r.all_kekules.length,
      profile_url: r.profile_url,
    }))
    .sort((a, b) => a.primary_kekule - b.primary_kekule);
}

export function computeCalendarEvents(
  rows: Array<{
    kind: string;
    date_iso: string | null;
    precision?: string | null;
    person_id: string;
    full_name: string;
    is_living: number;
    any_living: number;
    profile_url: string | undefined;
  }>,
  locale?: string,
): CalendarData {
  const byMonth: Record<number, Record<number, CalendarItem[]>> = {};
  const seen = new Set<string>();
  let total = 0;
  for (const r of rows) {
    if (r.is_living || r.any_living) continue;
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(r.date_iso || ''));
    if (!m) continue;
    const year = Number(m[1]);
    const month = Number(m[2]);
    const day = Number(m[3]);
    if (month < 1 || month > 12 || day < 1 || day > 31) continue;
    const dedup = `${r.kind}:${r.person_id}:${r.date_iso}`;
    if (seen.has(dedup)) continue;
    seen.add(dedup);
    byMonth[month] ??= {};
    byMonth[month][day] ??= [];
    byMonth[month][day].push({
      kind: r.kind,
      year,
      year_text: yearText([year, r.precision], locale),
      month,
      day,
      person_id: r.person_id,
      full_name: r.full_name,
      profile_url: r.profile_url,
    });
    total += 1;
  }
  for (const mo of Object.values(byMonth)) {
    for (const items of Object.values(mo)) {
      items.sort((a, b) => a.year - b.year || a.full_name.localeCompare(b.full_name));
    }
  }
  return { total, byMonth };
}

export function getOverviewInsights(dbPath?: string) {
  return withDb((db) => {
    const cfg = getProjectConfig(dbPath);
    const lineNames: Record<number, string> = {};
    for (const l of cfg.lineages ?? []) {
      const k = l.legacy_k ? Number(l.legacy_k) : 0;
      if (k >= 8 && k <= 15 && l.name) lineNames[k] = String(l.name);
    }
    for (const [kStr, val] of Object.entries(cfg.site?.lines || {})) {
      const k = Number(kStr);
      if (k >= 8 && k <= 15 && !lineNames[k] && val && typeof val === 'object' && (val as any).name) {
        lineNames[k] = String((val as any).name);
      }
    }

    const surname = db.prepare("SELECT 1 FROM pragma_table_info('persons') WHERE name='surname'").get() ? 'p.surname' : 'NULL';
    const personRows = db.prepare(`
      SELECT p.id, p.given_name, ${surname} AS surname, p.full_name, p.slug, p.sex,
             pc.is_direct_ancestor, pc.is_living, pc.primary_kekule, pc.all_kekules_json,
             ${YEAR_COLUMNS}
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const marriageRows = db.prepare(`
      SELECT e.year, ep.role, pc.birth_year
      FROM events e
      JOIN event_participants ep ON ep.event_id = e.id
      JOIN person_computed pc ON pc.person_id = ep.person_id
      WHERE e.status = 'accepted' AND e.kind = 'marriage'
        AND ep.role IN ('groom', 'bride')
        AND pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const occRows = db.prepare(`
      SELECT ep.occupation AS occ
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      JOIN person_computed pc ON pc.person_id = ep.person_id
      WHERE e.status = 'accepted' AND pc.is_direct_ancestor = 1
        AND ep.occupation IS NOT NULL AND TRIM(ep.occupation) != ''
    `).all() as Array<Record<string, any>>;

    const calRows = db.prepare(`
      SELECT e.kind, e.date_iso, e.precision, p.id AS person_id, p.full_name, p.slug,
             pc.is_direct_ancestor, pc.is_living,
             COALESCE((
               SELECT MAX(pc2.is_living)
               FROM event_participants ep2
               JOIN person_computed pc2 ON pc2.person_id = ep2.person_id
               WHERE ep2.event_id = e.id AND ep2.role IN ('principal', 'groom', 'bride')
             ), 0) AS any_living
      FROM events e
      JOIN event_participants ep ON ep.event_id = e.id
      JOIN persons p ON p.id = ep.person_id
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE e.status = 'accepted'
        AND e.kind IN ('birth', 'baptism', 'marriage', 'death', 'burial')
        AND e.date_iso IS NOT NULL AND LENGTH(e.date_iso) = 10
        AND ep.role IN ('principal', 'groom', 'bride')
        AND pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const demographics = computeDemographics(
      personRows,
      marriageRows,
      occRows.map((r) => String(r.occ)),
    );
    const givenNames = computeGivenNames(personRows, lineNames);
    const implex = computeImplexEntries(
      personRows.map((p) => {
        let allK: number[] = [];
        try { allK = JSON.parse(String(p.all_kekules_json || '[]')); } catch { allK = []; }
        return {
          id: String(p.id),
          full_name: displayName(db, cfg.locale, p),
          primary_kekule: p.primary_kekule != null ? Number(p.primary_kekule) : null,
          all_kekules: allK,
          years: personYears(p, cfg.locale),
          birth_year: p.birth_year != null ? Number(p.birth_year) : null,
          death_year: p.death_year != null ? Number(p.death_year) : null,
          profile_url: isRestrictedId(p.id) ? undefined : `${cfg.url_policy.ancestor_prefix}${p.slug || p.id}/`,
        };
      }),
    );
    const calendar = computeCalendarEvents(
      calRows.map((r) => ({
        kind: String(r.kind),
        date_iso: r.date_iso ? String(r.date_iso) : null,
        precision: r.precision ? String(r.precision) : null,
        person_id: String(r.person_id),
        full_name: displayName(db, cfg.locale, r, r.person_id),
        is_living: Number(r.is_living || 0),
        any_living: Number(r.any_living || 0),
        profile_url: isRestrictedId(r.person_id) ? undefined : `${cfg.url_policy.ancestor_prefix}${r.slug || r.person_id}/`,
      })),
      cfg.locale,
    );

    return { demographics, givenNames, implex, calendar };
  }, dbPath);
}

export interface PlaceLifeBar {
  id: string;
  full_name: string;
  start: number;
  end: number;
  startEst: boolean;
  endEst: boolean;
  color: string;
  lineName: string;
  profile_url: string | undefined;
}

const COLLATERAL_COLOR = '#a99f92';
const CLOSE_ANCESTOR_COLOR = '#8a5a2b';

export function getPlaceTimeline(
  placeId: string,
  dbPath?: string,
): { minYear: number; maxYear: number; bars: PlaceLifeBar[]; legend: Array<{ name: string; color: string }> } {
  return withDb((db) => {
    const cfg = getProjectConfig(dbPath);
    const lineInfo = new Map<number, { name: string; color: string }>();
    for (const l of cfg.lineages ?? []) {
      const k = l.legacy_k ? Number(l.legacy_k) : 0;
      if (k >= 8 && k <= 15) {
        lineInfo.set(k, { name: String(l.name || `Line #${k}`), color: String(l.color || CLOSE_ANCESTOR_COLOR) });
      }
    }
    for (const [kStr, val] of Object.entries(cfg.site?.lines || {})) {
      const k = Number(kStr);
      if (k >= 8 && k <= 15 && !lineInfo.has(k) && val && typeof val === 'object') {
        const v = val as Record<string, any>;
        lineInfo.set(k, { name: String(v.name || `Line #${k}`), color: String(v.color || CLOSE_ANCESTOR_COLOR) });
      }
    }

    const rows = db.prepare(`
      SELECT DISTINCT p.id, p.slug, p.full_name,
             pc.birth_year, pc.death_year, pc.is_living, pc.is_direct_ancestor, pc.primary_kekule,
             MIN(e.year) AS first_ev, MAX(e.year) AS last_ev
      FROM events e
      JOIN event_participants ep ON ep.event_id = e.id
      JOIN persons p ON p.id = ep.person_id
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE e.place_id = ? AND e.status = 'accepted' AND pc.in_main_component = 1
        AND ep.role IN ('principal', 'groom', 'bride', 'household_head', 'resident')
      GROUP BY p.id
      ORDER BY COALESCE(pc.birth_year, MIN(e.year)) ASC, p.full_name ASC
      LIMIT 80
    `).all(placeId) as Array<Record<string, any>>;

    const usedLines = new Map<string, string>();
    const bars: PlaceLifeBar[] = [];
    for (const r of rows) {
      if (r.is_living) continue;
      const by = r.birth_year != null ? Number(r.birth_year) : null;
      const dy = r.death_year != null ? Number(r.death_year) : null;
      const fe = r.first_ev != null ? Number(r.first_ev) : null;
      const le = r.last_ev != null ? Number(r.last_ev) : null;
      const start = by ?? fe ?? (dy != null ? dy - 50 : null);
      const end = dy ?? (le != null && start != null ? Math.max(le, start + 5) : start != null ? start + 50 : null);
      if (start == null || end == null) continue;
      const prefix = r.is_direct_ancestor ? cfg.url_policy.ancestor_prefix : cfg.url_policy.relative_prefix;
      const pk = r.primary_kekule != null ? Number(r.primary_kekule) : null;
      const lk = ancestorLineRoot(pk);
      const info = lk ? lineInfo.get(lk) : undefined;
      const color = info ? info.color : r.is_direct_ancestor ? CLOSE_ANCESTOR_COLOR : COLLATERAL_COLOR;
      const lineName = info ? info.name : '';
      if (info) usedLines.set(info.name, info.color);
      bars.push({
        id: String(r.id),
        full_name: displayName(db, cfg.locale, r),
        start,
        end: Math.max(start + 1, end),
        startEst: by == null,
        endEst: dy == null,
        color,
        lineName,
        profile_url: isRestrictedId(r.id) ? undefined : `${prefix}${r.slug || r.id}/`,
      });
    }
    const minYear = bars.length ? Math.min(...bars.map((b) => b.start)) : 1750;
    const maxYear = bars.length ? Math.max(...bars.map((b) => b.end)) : 1950;
    const legend = Array.from(usedLines.entries()).map(([name, color]) => ({ name, color }));
    return { minYear, maxYear, bars, legend };
  }, dbPath);
}
