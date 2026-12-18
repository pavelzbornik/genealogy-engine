/**
 * Surname section of a lineage page: turns a `data/surnames.json` entry into the view the
 * SurnameSection component renders (origin HTML, sorted regions and decades, map fills, bars).
 * Pure functions, no database access.
 */
import type { TreeCounts } from './mvcrCoverage.ts';
import { coveragePercent, type BirthCoverage } from './inseeCoverage.ts';
import { kotikPage } from './kotikPages.ts';
import { renderInline } from './markdown.ts';

export type SurnameProvider = 'fr-insee' | 'cz-mvcr';

export interface SurnameGeo {
  viewBox: string;
  attribution: string;
  regions: Record<string, { name: string; d: string }>;
}

interface Ratio {
  count: number;
  percent: string;
}

export interface SurnameStatsView {
  treeShare: (Ratio & { total: number; inferred: number }) | null;
  residentShare: Ratio | null;
  coverage: (Ratio & { unknown: number }) | null;
  provider: SurnameProvider;
  unit: 'births' | 'residents';
  edition: string;
  period: [number, number];
  total: number;
  byName: Array<{ name: string; count: number }>;
  regions: Array<{ code: string; name: string; count: number; coverage: Ratio | null }>;
  pooled: number;
  decades: Array<{ start: number; count: number }>;
}

interface BookMatch {
  name: string;
  page: number;
  status: 'index_only' | 'text_only' | 'gloss_candidate' | 'passage';
  gloss: string;
  excerpts: string[];
}

function bookView(book?: { source: string; matches: BookMatch[]; unavailable?: boolean; review_needed?: boolean }) {
  if (!book) return null;
  const fold = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  const matches = book.matches.map(m => ({
    ...m,
    url: kotikPage(book.source, m.page),
    // Render each fragment as text in Astro. OCR punctuation is never Markdown.
    excerpts: m.excerpts.map(q => q.split(/([\p{L}\p{M}]+)/u).map(text => ({
      text, mark: fold(text) === fold(m.name),
    }))),
  }));
  const state = book.unavailable ? 'unavailable' : !matches.length ? 'missing'
    : matches.every(m => m.status === 'index_only') ? 'index'
    : matches.some(m => m.status === 'gloss_candidate') ? 'possible' : 'mention';
  const differentReadings = matches.some(m => m.excerpts.length > 1);
  return { matches, state, source: book.source, reviewNeeded: !!book.review_needed, differentReadings };
}

export interface SurnameView {
  displayName: string;
  origin: { html: string; sources: string[]; meaning: string; category: string; reviewed: boolean } | null;
  book: ReturnType<typeof bookView>;
  possible: boolean;
  showUnavailable: boolean;
  stats: SurnameStatsView | null;
}

const PAPER = '#fbf8f2';
export const EMPTY_FILL = '#efe9de';

const CLASSES: Record<SurnameProvider, { min: number[]; weight: number[] }> = {
  'fr-insee': { min: [150, 100, 50, 30], weight: [1, 0.75, 0.5, 0.3] },
  'cz-mvcr': { min: [25, 10, 5, 1], weight: [1, 0.7, 0.45, 0.25] },
};

// Overseas départements: counted in the total and the top five, but not drawn on the map.
const FR_OVERSEAS: Record<string, string> = {
  '9A': 'Guadeloupe',
  '9B': 'Martinique',
  '9C': 'Guyane',
  '9D': 'La Réunion',
  '9E': 'Saint-Pierre-et-Miquelon',
};

/** Class index for a region count: 0 is the darkest, 4 is the empty fill. */
export function classFor(provider: SurnameProvider, count: number): number {
  const i = CLASSES[provider].min.findIndex((m) => count >= m);
  return i === -1 ? 4 : i;
}

/** The lineage colour mixed into the paper colour at weight `w` (1 = full colour). */
export function mixColor(hex: string, w: number): string {
  const rgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const a = rgb(hex);
  const b = rgb(PAPER);
  return '#' + a.map((c, i) => Math.round(c * w + b[i] * (1 - w)).toString(16).padStart(2, '0')).join('');
}

/** Fills for the five legend classes, darkest first. */
export function legendFills(provider: SurnameProvider, color: string): string[] {
  return [...CLASSES[provider].weight.map((w) => mixColor(color, w)), EMPTY_FILL];
}

function titleCase(s: string): string {
  return s.toLocaleLowerCase('cs').replace(/(^|[\s-])(\p{L})/gu, (_m, sep, ch) => sep + ch.toLocaleUpperCase('cs'));
}

/** Render a citation; a bare URL in it becomes a short link named after its site. */
export function sourceHtml(text: string): string {
  // Existing Markdown links pass through; each bare URL becomes a placeholder, so its href never goes through
  // the Markdown rules (parentheses, asterisks), and is put back as an escaped link after rendering.
  const links: string[] = [];
  const attr = (v: string) => v.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const md = text.replace(/!?\[[^\]]*\]\([^)]+\)|(https?:\/\/[^\s<>"\u0000]+)/g, (m, raw?: string) => {
    if (!raw) return m;
    let url = raw;
    while (/[.,;:»]$/.test(url) || (url.endsWith(')') && !url.includes('('))) url = url.slice(0, -1);
    let host: string;
    try {
      host = new URL(url).hostname.replace(/^www\./, '');
    } catch {
      return m;
    }
    links.push(`<a href="${attr(url)}" target="_blank" rel="noopener">${attr(host)} ↗</a>`);
    return `\u0000${links.length - 1}\u0000${raw.slice(url.length)}`;
  });
  return renderInline(md).replace(/\u0000(\d+)\u0000/g, (_m, i) => links[Number(i)]);
}

export function surnameView(
  entry: any,
  line: { name: string; forms?: string[] },
  geo: SurnameGeo | null,
  locale: string,
  births: BirthCoverage | null = null,
  tree: TreeCounts | null = null,
): SurnameView | null {
  if (!entry) return null;
  const origin = entry.origin?.text
    ? {
        html: renderInline(String(entry.origin.text)),
        meaning: entry.origin.meaning ?? '',
        category: entry.origin.category ?? '',
        reviewed: entry.origin.status === 'reviewed',
        sources: (entry.origin.sources ?? []).map((s: string) => sourceHtml(String(s))),
      }
    : null;
  const s = entry.stats;
  const ratio = (count: number, total: number) => {
    const percent = coveragePercent(count, total, locale);
    return percent ? { count, percent } : null;
  };
  const cz = tree && s?.provider === 'cz-mvcr' && s.unit === 'residents' ? tree : null;
  const share = cz && ratio(cz.count, cz.total);
  const national = births && s?.provider === 'fr-insee' && s.unit === 'births' && ratio(births.count, s.total);
  // With multiple spellings the pooled XX row can hide one spelling in
  // a département where another spelling has a published count.
  const partialRegions = s?.pooled > 0 && Object.keys(s.by_name ?? {}).length > 1;
  const stats: SurnameStatsView | null = s
    ? {
        treeShare: share && cz ? { ...share, total: cz.total, inferred: cz.inferred } : null,
        residentShare: cz?.residents && cz.residents <= s.total ? ratio(cz.residents, s.total) : null,
        coverage: national && births ? { ...national, unknown: births.unknown } : null,
        provider: s.provider,
        unit: s.unit,
        edition: String(s.edition ?? ''),
        period: s.period,
        total: Number(s.total) || 0,
        byName: Object.entries(s.by_name ?? {}).map(([name, count]) => ({ name, count: Number(count) })),
        regions: Object.entries(s.regions ?? {})
          .map(([code, count]) => ({
            code,
            coverage: national && births && !partialRegions ? ratio(births.regions[code] ?? 0, Number(count)) : null,
            name: geo?.regions[code]?.name ?? (s.provider === 'fr-insee' ? FR_OVERSEAS[code] : undefined) ?? code,
            count: Number(count),
          }))
          .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
        pooled: Number(s.pooled) || 0,
        decades: Object.entries(s.decades ?? {})
          .map(([start, count]) => ({ start: Number(start), count: Number(count) }))
          .sort((a, b) => a.start - b.start),
      }
    : null;
  const book = bookView(entry.book);
  if (!origin && !stats && !book) return null;
  // Czech lineage names are plurals ("Novákové"): show the first spelling or looked-up name instead.
  const forms = line.forms ?? [];
  const displayName =
    locale === 'cs' ? forms[0] ?? (entry.names?.[0] ? titleCase(String(entry.names[0])) : line.name) : line.name;
  const possible = origin ? !!origin.meaning && !origin.reviewed : book?.state === 'possible';
  const showUnavailable = !origin && book?.state === 'unavailable';
  return { displayName, origin, book, stats, possible, showUnavailable };
}

/** One path per outline in the geometry file, filled by class; title only where there is a count. */
export function mapRegions(stats: SurnameStatsView, geo: SurnameGeo, color: string) {
  const fills = legendFills(stats.provider, color);
  const counts = new Map(stats.regions.map((r) => [r.code, r.count]));
  return Object.entries(geo.regions).map(([code, r]) => {
    const count = counts.get(code) ?? 0;
    const label = stats.provider === 'fr-insee' ? `${r.name} (${code})` : r.name;
    return { code, d: r.d, fill: fills[classFor(stats.provider, count)], title: count > 0 ? `${label}: ${count}` : null };
  });
}

const BAR_W = 440;
const BAR_BASE = 160;
const BAR_MAX = 142;

/** Bar geometry for the 440×190 decade chart; every other decade gets a tick label. */
export function decadeBars(decades: Array<{ start: number; count: number }>) {
  const max = Math.max(1, ...decades.map((d) => d.count));
  const slot = BAR_W / Math.max(1, decades.length);
  return decades.map((d, i) => {
    const height = Math.round((d.count / max) * BAR_MAX * 10) / 10;
    const cx = Math.round((i * slot + slot / 2) * 10) / 10;
    return {
      ...d,
      x: Math.round((i * slot + slot * 0.18) * 10) / 10,
      cx,
      width: Math.round(slot * 0.64 * 10) / 10,
      y: Math.round((BAR_BASE - height) * 10) / 10,
      height,
      tick: i % 2 === 0,
    };
  });
}
