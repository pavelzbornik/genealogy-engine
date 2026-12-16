import type { DatabaseSync } from 'node:sqlite';

interface InseeStats {
  provider: string;
  unit: string;
  period: number[];
  total: number;
  by_name: Record<string, number>;
}

export interface BirthCoverage {
  count: number;
  unknown: number;
  regions: Record<string, number>;
}

export function coveragePercent(count: number, total: number, locale: string) {
  if (!Number.isFinite(total) || total <= 0) return null;
  return (count / total).toLocaleString(locale, { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// Match the importer in adapters/fr/insee_noms.py. by_name records the exact
// set of lookup spellings used for the published denominator.
const key = (name: string) => name.trim().toUpperCase().normalize('NFKD').replace(/\p{M}/gu, '');
const overseas: Record<string, string> = { '971': '9A', '972': '9B', '973': '9C', '974': '9D', '975': '9E' };

export function inseeCoverage(db: DatabaseSync, stats?: InseeStats): BirthCoverage | null {
  if (stats?.provider !== 'fr-insee' || stats.unit !== 'births' || !(stats.total > 0)) return null;
  const spellings = Object.entries(stats.by_name ?? {});
  if (!spellings.length || spellings.some(([, n]) => !(n > 0))) return null;
  const names = new Set(spellings.map(([name]) => key(name)));
  const result: BirthCoverage = { count: 0, unknown: 0, regions: {} };
  // Both joins are on primary keys. Multiple birth events cannot duplicate a person.
  const rows = db.prepare(`
    SELECT p.surname, p.maiden_surname, pc.birth_year, pc.death_year, pl.country, pl.admin_code
    FROM person_computed pc JOIN persons p ON p.id = pc.person_id
    LEFT JOIN places pl ON pl.id = pc.birth_place_id
    WHERE pc.in_main_component = 1 AND pc.birth_year BETWEEN ? AND ?
  `).iterate(stats.period[0], stats.period[1]);
  for (const row of rows) {
    if (!names.has(key(String(row.maiden_surname ?? '').trim() || String(row.surname)))) continue;
    const country = String(row.country ?? '').trim().toUpperCase();
    if (country && country !== 'FR') continue;
    const code = String(row.admin_code ?? '').trim().toUpperCase();
    const dep = overseas[code.slice(0, 3)] ?? code.slice(0, 2);
    // Without a confirmed location, assume metropolitan France for the
    // national estimate only. A bare code cannot identify a French département.
    const unlocated = !country || !code;
    const year = Number(row.birth_year);
    if (!unlocated && /^9[A-E]$/.test(dep)) {
      if (year < 1900) continue;
    } else {
      if (!unlocated && !/^(0[1-9]|[1-8]\d|9[0-5]|2[AB])$/.test(dep)) continue;
      if (year < 1946 && row.death_year != null && Number(row.death_year) < 1972) continue;
    }
    result.count++;
    if (unlocated) result.unknown++;
    else result.regions[dep] = (result.regions[dep] ?? 0) + 1;
  }
  return result;
}
