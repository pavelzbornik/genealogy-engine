/**
 * Metro-map lineage timeline data & layout generator (ported from rodokmen-skill #269).
 * Renders great-grandparent lineages (k=8..15) as colored tracks that merge at marriages
 * toward the root generation across historical era bands.
 */
import { displayName } from './database/readerNames.ts';
import { withDb, getProjectConfig } from './db.ts';

export interface MetroLineTrack {
  k: number;
  name: string;
  slug: string;
  color: string;
  minYear: number;
  maxYear: number;
  ancestorCount: number;
  y: number;
}

export interface MetroMerge {
  pair: [number, number];
  childK: number;
  year: number;
  label: string;
  y: number;
}

export interface MetroSharedOrigin {
  lines: [number, number];
  year: number;
  count: number;
  sampleName: string;
  label: string;
}

export interface MetroEra {
  start: number;
  end: number;
  label: string;
}

export interface MetroTimelineModel {
  minYear: number;
  maxYear: number;
  tracks: MetroLineTrack[];
  merges: MetroMerge[];
  sharedOrigins: MetroSharedOrigin[];
  eras: MetroEra[];
}

const DEFAULT_COLORS: Record<number, string> = {
  8: '#8a5a2b',
  9: '#3f7d4a',
  10: '#3c6e9c',
  11: '#a4452c',
  12: '#7d5ba6',
  13: '#2e8b8b',
  14: '#b07a1e',
  15: '#6d7f3c',
};

function lineRootOf(k: number): number | null {
  if (k < 8) return null;
  let cur = k;
  while (cur >= 16) cur = Math.floor(cur / 2);
  return cur;
}

export function buildMetroTimelineModel(
  ancestors: Array<{ primary_kekule: number; all_kekules?: number[]; birth_year: number | null; death_year: number | null; full_name: string }>,
  lineMeta: Record<number, { name: string; slug: string; color?: string }>,
  locale: string = 'en',
): MetroTimelineModel {
  const byLine = new Map<number, { years: number[]; count: number }>();
  const byK = new Map<number, { birth_year: number | null; death_year: number | null; full_name: string }>();
  const sharedByPair = new Map<string, { lines: [number, number]; years: number[]; names: string[] }>();

  for (const a of ancestors) {
    byK.set(a.primary_kekule, a);
    const ks = a.all_kekules && a.all_kekules.length ? a.all_kekules : [a.primary_kekule];
    const lineRoots = Array.from(new Set(ks.map(lineRootOf).filter((r): r is number => r != null))).sort((x, y) => x - y);
    for (const root of lineRoots) {
      let bucket = byLine.get(root);
      if (!bucket) {
        bucket = { years: [], count: 0 };
        byLine.set(root, bucket);
      }
      bucket.count += 1;
      if (a.birth_year != null) bucket.years.push(a.birth_year);
      if (a.death_year != null) bucket.years.push(a.death_year);
    }
    if (lineRoots.length >= 2) {
      const yr = a.birth_year ?? a.death_year;
      for (let i = 0; i < lineRoots.length; i++) {
        for (let j = i + 1; j < lineRoots.length; j++) {
          const key = `${lineRoots[i]}-${lineRoots[j]}`;
          let entry = sharedByPair.get(key);
          if (!entry) {
            entry = { lines: [lineRoots[i], lineRoots[j]], years: [], names: [] };
            sharedByPair.set(key, entry);
          }
          if (yr != null) entry.years.push(yr);
          if (a.full_name && !entry.names.includes(a.full_name)) entry.names.push(a.full_name);
        }
      }
    }
  }

  const orderedKeys = [8, 9, 10, 11, 12, 13, 14, 15].filter((k) => byLine.has(k));
  const allYears = Array.from(byLine.values()).flatMap((b) => b.years);
  const rawMin = allYears.length ? Math.min(...allYears) : 1750;
  const rawMax = allYears.length ? Math.max(...allYears) : 1950;
  const minYear = Math.floor(rawMin / 25) * 25;
  const maxYear = Math.max(minYear + 50, Math.ceil(rawMax / 25) * 25);

  const trackSpacing = 32;
  const topPad = 48;
  const tracks: MetroLineTrack[] = orderedKeys.map((k, idx) => {
    const b = byLine.get(k)!;
    const meta = lineMeta[k] || { name: `Line #${k}`, slug: `line-${k}` };
    const tMin = b.years.length ? Math.min(...b.years) : minYear;
    const tMax = b.years.length ? Math.max(...b.years) : maxYear;
    return {
      k,
      name: meta.name,
      slug: meta.slug,
      color: meta.color || DEFAULT_COLORS[k] || '#8a5a2b',
      minYear: tMin,
      maxYear: tMax,
      ancestorCount: b.count,
      y: topPad + idx * trackSpacing,
    };
  });

  const trackByK = new Map(tracks.map((t) => [t.k, t]));
  const merges: MetroMerge[] = [];
  const pairs: Array<[number, number, number]> = [
    [8, 9, 4],
    [10, 11, 5],
    [12, 13, 6],
    [14, 15, 7],
  ];
  for (const [a, b, childK] of pairs) {
    const ta = trackByK.get(a);
    const tb = trackByK.get(b);
    if (!ta || !tb) continue;
    const child = byK.get(childK);
    const yr = child?.birth_year ?? Math.min(maxYear - 10, Math.max(ta.maxYear, tb.maxYear));
    merges.push({
      pair: [a, b],
      childK,
      year: Math.max(minYear + 5, Math.min(maxYear - 5, yr)),
      label: `${ta.name} × ${tb.name}`,
      y: Math.round((ta.y + tb.y) / 2),
    });
  }

  const sharedOrigins: MetroSharedOrigin[] = [];
  for (const entry of sharedByPair.values()) {
    const ta = trackByK.get(entry.lines[0]);
    const tb = trackByK.get(entry.lines[1]);
    if (!ta || !tb) continue;
    const yr = entry.years.length
      ? Math.max(...entry.years)
      : Math.round((Math.max(ta.minYear, tb.minYear) + Math.min(ta.maxYear, tb.maxYear)) / 2);
    const sampleName = entry.names[0] || '';
    sharedOrigins.push({
      lines: entry.lines,
      year: Math.max(minYear + 5, Math.min(maxYear - 5, yr)),
      count: entry.names.length || 1,
      sampleName,
      label: `${ta.name} ↔ ${tb.name}`,
    });
  }

  const isCs = locale === 'cs';
  const isFr = locale === 'fr';
  const eraDefs: MetroEra[] = [
    { start: 1618, end: 1648, label: isCs ? '30letá válka' : isFr ? 'Guerre de 30 Ans' : '30 Years’ War' },
    { start: 1770, end: 1781, label: isCs ? 'Číslování 1770' : isFr ? 'XVIIIe' : '1770' },
    { start: 1848, end: 1849, label: '1848' },
    { start: 1914, end: 1918, label: isCs ? '14–18' : isFr ? '14–18' : 'WWI' },
    { start: 1939, end: 1945, label: isCs ? '39–45' : isFr ? '39–45' : 'WWII' },
  ];
  const eras = eraDefs.filter((e) => e.end >= minYear && e.start <= maxYear);

  return { minYear, maxYear, tracks, merges, sharedOrigins, eras };
}

export function getMetroTimeline(dbPath?: string): MetroTimelineModel {
  return withDb((db) => {
    const cfg = getProjectConfig(dbPath);
    const lineMeta: Record<number, { name: string; slug: string; color?: string }> = {};
    for (const l of cfg.lineages ?? []) {
      const k = l.legacy_k ? Number(l.legacy_k) : 0;
      if (k >= 8 && k <= 15) {
        lineMeta[k] = {
          name: String(l.name || `Line #${k}`),
          slug: String(l.slug || `line-${k}`),
          color: l.color ? String(l.color) : undefined,
        };
      }
    }
    for (const [kStr, val] of Object.entries(cfg.site?.lines || {})) {
      const k = Number(kStr);
      if (k >= 8 && k <= 15 && !lineMeta[k] && val && typeof val === 'object') {
        const v = val as Record<string, any>;
        lineMeta[k] = {
          name: String(v.name || `Line #${k}`),
          slug: String(v.slug || `line-${k}`),
          color: v.color ? String(v.color) : undefined,
        };
      }
    }
    const rows = db.prepare(`
      SELECT p.id, p.full_name, pc.primary_kekule, pc.all_kekules_json, pc.birth_year, pc.death_year
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1 AND pc.primary_kekule IS NOT NULL
    `).all() as Array<Record<string, any>>;

    return buildMetroTimelineModel(
      rows.map((r) => {
        let allK: number[] = [];
        try { allK = JSON.parse(String(r.all_kekules_json || '[]')); } catch { allK = []; }
        return {
          primary_kekule: Number(r.primary_kekule),
          all_kekules: allK,
          birth_year: r.birth_year != null ? Number(r.birth_year) : null,
          death_year: r.death_year != null ? Number(r.death_year) : null,
          full_name: displayName(db, cfg.locale, r),
        };
      }),
      lineMeta,
      cfg.locale,
    );
  }, dbPath);
}

export interface LineageHistoricalMap {
  place_id: string;
  place_name: string;
  img: string;
  popis: string;
  dum: string;
  anchor: string;
}

export function getLineageHistoricalMaps(lineK: number | null, dbPath?: string): LineageHistoricalMap[] {
  if (!lineK) return [];
  return withDb((db) => {
    const rows = db.prepare(`
      SELECT DISTINCT pl.id, pl.name, pl.maps_json, pc.primary_kekule
      FROM places pl
      JOIN events e ON e.place_id = pl.id
      JOIN event_participants ep ON ep.event_id = e.id
      JOIN person_computed pc ON pc.person_id = ep.person_id
      WHERE e.status = 'accepted' AND pc.is_direct_ancestor = 1
        AND pc.primary_kekule IS NOT NULL
        AND pl.maps_json IS NOT NULL AND pl.maps_json != '[]' AND pl.maps_json != ''
    `).all() as Array<Record<string, any>>;

    const seen = new Set<string>();
    const out: LineageHistoricalMap[] = [];
    for (const r of rows) {
      if (lineRootOf(Number(r.primary_kekule)) !== lineK) continue;
      let maps: Array<{ img?: string; caption?: string; house?: string; popis?: string; dum?: string }> = [];
      try { maps = JSON.parse(String(r.maps_json || '[]')); } catch { maps = []; }
      for (const m of maps) {
        if (!m?.img) continue;
        const key = `${r.id}:${m.img}`;
        if (seen.has(key)) continue;
        seen.add(key);
        out.push({
          place_id: String(r.id),
          place_name: String(r.name),
          img: String(m.img),
          popis: String(m.caption || m.popis || ''),
          dum: String(m.house || m.dum || ''),
          anchor: `map-${String(m.img).replace(/[^a-zA-Z0-9_-]/g, '-')}`,
        });
      }
    }
    return out;
  }, dbPath);
}
