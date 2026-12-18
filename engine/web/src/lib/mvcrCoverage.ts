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
// Compare all recorded variants, including spellings without vowel length marks.
const spelling = (value: string) => value.trim().toUpperCase().normalize('NFKD').replace(/[^\x00-\x7F]/g, '').replace(/ \(\?\)$/, '');
export function mvcrCoverage(db: DatabaseSync, stats?: MvcrStats, variants: string[] = [], presumedYears = 100,
  exclude?: { branches?: string[]; people?: string[] }): TreeCounts | null {
  if (stats?.provider !== 'cz-mvcr' || stats.unit !== 'residents' || !(stats.total > 0)
      || stats.period?.[0] !== 2017 || stats.period?.[1] !== 2017) return null;
  const names = new Set(Object.keys(stats.by_name ?? {}).map(spelling));
  if (!names.size) return null;
  for (const variant of variants) names.add(spelling(variant));
  names.delete('');
  const omitted = new Set(exclude?.people ?? []);
  const slugs = new Set<string>();
  for (const id of exclude?.branches ?? []) {
    const row = db.prepare('SELECT extra_json FROM branches WHERE id=?').get(id);
    for (const slug of JSON.parse(String(row?.extra_json ?? '{}')).member_slugs ?? []) slugs.add(slug);
  }
  const counts = { count: 0, total: stats.total, residents: 0 };
  const rows = db.prepare(`
    SELECT p.id, p.slug, p.surname, r.resident
    FROM person_computed pc JOIN persons p ON p.id=pc.person_id
    LEFT JOIN (
      SELECT ep.person_id, max(upper(trim(pl.country))='CZ') AS resident FROM events e
      JOIN event_participants ep ON ep.event_id=e.id
      LEFT JOIN addresses a ON a.id=e.address_id
      JOIN places pl ON pl.id=coalesce(e.place_id,a.place_id)
      WHERE e.kind='residence' AND e.status='accepted' AND trim(pl.country)<>''
        AND ep.role IN ('principal','resident','household_head')
        AND ((e.precision IN ('month','exact') AND e.year=2017 AND e.month=1)
          OR (e.precision='range' AND e.year<2017 AND e.year_end>2017))
      GROUP BY ep.person_id
    ) r ON r.person_id=p.id AND (pc.birth_year IS NULL OR pc.birth_year<=2017)
           AND (pc.death_year IS NULL OR pc.death_year>=2017)
    WHERE coalesce(r.resident,1)=1 AND (pc.birth_year IS NULL OR pc.birth_year<=2017)
      AND (pc.death_year IS NULL OR pc.death_year>=2017)
      AND (r.person_id IS NOT NULL OR pc.is_living=1
        OR (pc.birth_year IS NOT NULL AND pc.death_year IS NOT NULL)
        OR (pc.birth_year>? AND p.living_override IS NULL AND NOT EXISTS (
          SELECT 1 FROM event_participants ep JOIN events e ON e.id=ep.event_id
          WHERE ep.person_id=p.id AND ep.role='principal' AND e.kind IN ('death','burial') AND e.status='accepted'
        )))
  `).iterate(2017 - presumedYears);
  for (const row of rows) {
    if (omitted.has(String(row.id)) || slugs.has(String(row.slug ?? ''))) continue;
    if (!names.has(spelling(String(row.surname ?? '')))) continue;
    counts.count++;
    if (row.resident != null) counts.residents++;
  }
  return counts;
}
