import type { DatabaseSync } from 'node:sqlite';

export interface TreeCounts {
  count: number;
  total: number;
  residents: number;
}

interface MvcrStats {
  provider: string;
  unit: string;
  period: number[];
  total: number;
  by_name: Record<string, number>;
}

// MV ČR counted residents in January 2017, not births across all generations.
// Match the two published surname forms literally, including Czech accents.
export function mvcrCoverage(db: DatabaseSync, stats?: MvcrStats): TreeCounts | null {
  if (stats?.provider !== 'cz-mvcr' || stats.unit !== 'residents' || !(stats.total > 0)
      || stats.period?.[0] !== 2017 || stats.period?.[1] !== 2017) return null;
  const names = new Set(Object.keys(stats.by_name ?? {}).map(n => n.trim().toUpperCase()));
  if (!names.size) return null;
  const counts = { count: 0, total: 0, residents: 0 };
  const rows = db.prepare(`
    SELECT p.surname, r.person_id AS resident
    FROM person_computed pc JOIN persons p ON p.id=pc.person_id
    LEFT JOIN (
      SELECT DISTINCT ep.person_id FROM events e
      JOIN event_participants ep ON ep.event_id=e.id
      LEFT JOIN addresses a ON a.id=e.address_id
      JOIN places pl ON pl.id=coalesce(e.place_id,a.place_id)
      WHERE e.kind='residence' AND e.status='accepted' AND upper(pl.country)='CZ'
        AND ep.role IN ('principal','resident','household_head')
        AND ((e.precision IN ('month','exact') AND e.year=2017 AND e.month=1)
          OR (e.precision='range' AND e.year<2017 AND e.year_end>2017))
    ) r ON r.person_id=p.id AND (pc.birth_year IS NULL OR pc.birth_year<=2017)
           AND (pc.death_year IS NULL OR pc.death_year>=2017)
    WHERE pc.in_main_component=1
  `).iterate();
  for (const row of rows) {
    counts.total++;
    if (!names.has(String(row.surname ?? '').trim().toUpperCase())) continue;
    counts.count++;
    if (row.resident != null) counts.residents++;
  }
  return counts.total ? counts : null;
}
