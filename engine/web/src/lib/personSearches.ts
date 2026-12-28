/** "What we checked": the searches made for a person, as lines of sources with the years they covered. */
import type { DatabaseSync } from 'node:sqlite';
import { shownLogEntries } from './logCoverage.ts';
import { restrictedKinds } from './restricted.ts';

export const SEARCH_GROUPS = ['birth', 'marriage', 'death', 'parents', 'other'] as const;
export type SearchGroupKind = (typeof SEARCH_GROUPS)[number];
/** How the years were covered. `notes` stands for a catalogue or other researchers' notes, which nobody checked further. */
export type Reading = 'read' | 'partly' | 'index' | 'notes';
export type SearchResult = 'found' | 'notThere' | 'notInIndex' | 'unsure' | 'seeLog' | 'compiled' | 'catalog' | 'waiting';

export interface SearchLine {
  source: string;
  /** Where the source is kept, when the source has a name of its own. */
  place: string;
  spans: Array<{ from: number; to: number; reading: Reading }>;
  /** The years as they were written, for those that hold no year. */
  yearsText: string[];
  readings: Reading[];
  /** The log says that something was missing or unreadable. What it was can name people. */
  gaps: boolean;
  result: SearchResult;
  /** The day a request was sent. */
  asked: string;
}
export interface SearchGroup { kind: SearchGroupKind; lines: SearchLine[]; axis: { from: number; to: number; ticks: number[] } | null; band: { from: number; to: number } | null }
export interface PersonSearches { groups: SearchGroup[]; total: number; /** The entries that count, for the link to the log. */ ids: string[] }

export interface LogEntry { id?: string; outcome: string; coverage: Array<Record<string, unknown>>; /** Restricted events of the others it names. */ hidden?: string[] }
export interface Years { from: number; to: number }
interface Facts { birth: Years | null; marriage: Years | null; death: Years | null; /** Kinds the site may not speak of. */ hidden: string[] }

const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');

/** Like `_parse_year_spans` in core/spatial.py: ranges, or else single years. */
export function yearSpans(years: unknown): Years[] {
  const ranges = [...text(years).matchAll(/\b(\d{4})\s*[-–—.]+\s*(\d{4})\b/g)].map((m) => [Number(m[1]), Number(m[2])]);
  const found = ranges.length ? ranges : [...text(years).matchAll(/\b(\d{4})\b/g)].map((m) => [Number(m[1]), Number(m[1])]);
  return found.map(([a, b]) => ({ from: Math.min(a, b), to: Math.max(a, b) }));
}

/** How far off an approximate year may be, as in core/reasoner.py. */
const ABOUT = 10;

/** The years a recorded date allows, or else the window worked out from the tree. "Before" and "after" have no other end. */
export function likelyYears(date: { year: number | null; end?: number | null; precision?: string }, window: Years | null = null): Years | null {
  const { year, end, precision } = date;
  if (year == null || precision === 'before' || precision === 'after') return window;
  if (precision === 'range') return end != null && end >= year ? { from: year, to: end } : window;
  if (precision === 'approx') return window ?? { from: year - ABOUT, to: year + ABOUT };
  return { from: year, to: year };
}

function readingOf(item: Record<string, unknown>, outcome: string): Reading {
  if (item.checked === 'register') return text(item.gaps) || outcome === 'limited' ? 'partly' : 'read';
  return item.checked === 'index' ? 'index' : 'notes';
}

/** An entry has one outcome for all its sources, so only "not found" says something about each of several. */
function resultOf(item: Record<string, unknown>, reading: Reading, entry: LogEntry): SearchResult {
  if (reading === 'notes') return item.checked === 'compiled' ? 'compiled' : 'catalog';
  if (entry.outcome === 'not_found') return reading === 'partly' ? 'unsure' : reading === 'index' ? 'notInIndex' : 'notThere';
  if (entry.coverage.length > 1 || entry.outcome === 'found_elsewhere') return 'seeLog';
  return entry.outcome === 'found' ? 'found' : 'unsure';
}

function axisOf(lines: SearchLine[], band: Years | null): SearchGroup['axis'] {
  const spans = lines.flatMap((l) => l.spans);
  if (!spans.length) return null;
  const all = band ? [...spans, band] : spans;
  const from = Math.min(...all.map((s) => s.from)) - 2;
  const to = Math.max(...all.map((s) => s.to)) + 3;    // a year ends where the next begins
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => (to - from) / s <= 6) ?? 1000;
  const ticks: number[] = [];
  const edge = (to - from) * 0.04;    // a label there would stick out on a phone
  for (let y = Math.ceil((from + edge) / step) * step; y <= to - edge; y += step) ticks.push(y);
  return { from, to, ticks };
}

/** The groups that could tell about restricted events. Without a clear purpose nobody knows what a search was about. */
function hiddenGroups(kinds: string[]): Set<SearchGroupKind> {
  const of: Record<string, SearchGroupKind[]> = { birth: ['birth', 'parents'], baptism: ['birth', 'parents'], marriage: ['marriage'], banns: ['marriage'], divorce: ['marriage'], death: ['death'], burial: ['death'], succession: ['death'] };
  return new Set(kinds.flatMap((k): SearchGroupKind[] => ['other', ...(Object.hasOwn(of, k) ? of[k] : [])]));
}

export function groupSearches(entries: LogEntry[], requests: Array<{ source: string; asked: string }>, facts: Facts): PersonSearches | null {
  const lines = new Map<string, { kind: SearchGroupKind; line: SearchLine }>();
  let total = 0;
  const ids: string[] = [];
  for (const entry of entries) {
    const hidden = hiddenGroups([...facts.hidden, ...(entry.hidden ?? [])]);
    const purposes = entry.coverage.map((item) => {
      const given = Array.isArray(item.purpose) ? SEARCH_GROUPS.filter((g) => (item.purpose as unknown[]).includes(g)) : [];
      return given.length ? given : (['other'] as SearchGroupKind[]);
    });
    // A source searched for something hidden too stays out whole: its years and its name are about both.
    const open = purposes.map((groups) => !groups.some((g) => hidden.has(g)));
    if (hidden.size && !open.includes(true)) continue;
    total += 1;
    if (entry.id) ids.push(entry.id);
    entry.coverage.forEach((item, i) => {
      const named = text(item.collection) || text(item.ref);
      const source = named || text(item.repository);
      if (!source || !open[i]) return;
      const reading = readingOf(item, entry.outcome);
      const result = resultOf(item, reading, entry);
      for (const kind of purposes[i]) {
        const key = JSON.stringify([kind, source, text(item.repository), item.checked]);
        const known = lines.get(key);
        const line = known?.line ?? { source, place: named ? text(item.repository) : '', spans: [], yearsText: [], readings: [], gaps: false, result, asked: '' };
        if (!known) lines.set(key, { kind, line });
        else if (line.result !== result) line.result = line.result === 'found' || result === 'found' ? 'found' : 'seeLog';
        if (!line.readings.includes(reading)) line.readings.push(reading);
        if (reading === 'partly' && text(item.gaps)) line.gaps = true;
        const spans = yearSpans(item.years);
        for (const s of spans) if (!line.spans.some((o) => o.from === s.from && o.to === s.to && o.reading === reading)) line.spans.push({ ...s, reading });
        if (!spans.length && text(item.years) && !line.yearsText.includes(text(item.years))) line.yearsText.push(text(item.years));
      }
    });
  }
  if (!facts.hidden.length) requests.forEach((r, i) => lines.set(`request ${i}`, { kind: 'other', line: { source: r.source, place: '', spans: [], yearsText: [], readings: [], gaps: false, result: 'waiting', asked: r.asked } }));
  const groups = SEARCH_GROUPS.flatMap((kind): SearchGroup[] => {
    const own = [...lines.values()].filter((l) => l.kind === kind).map((l) => l.line);
    if (!own.length) return [];
    // Drawn in this order, so what was read in full lies on top.
    for (const l of own) l.spans.sort((a, b) => Number(a.reading === 'read') - Number(b.reading === 'read') || a.from - b.from || a.to - b.to);
    const band = kind === 'other' ? null : kind === 'parents' ? facts.birth : facts[kind];
    const axis = axisOf(own, band);
    return [{ kind, lines: own, axis, band: axis && band }];
  });
  return groups.length ? { groups, total, ids } : null;
}

const parse = (json: unknown): any => { try { return JSON.parse(String(json ?? '')); } catch { return null; } };
const has = (db: DatabaseSync, table: string, column: string) => db.prepare('SELECT 1 FROM pragma_table_info(?) WHERE name = ?').get(table, column) !== undefined;

const plain = (value: unknown): string => String(value ?? '').normalize('NFC').toLocaleLowerCase().replace(/\s+/g, ' ');

/** Every text in a stored value, read after decoding, because JSON writes quotes and line breaks differently. */
const texts = (value: unknown): string[] => (typeof value === 'string' ? [value] : value && typeof value === 'object' ? Object.values(value).flatMap(texts) : []);

/** A source can be named after someone living whom the log doesn't link. */
const livingNames = (db: DatabaseSync): string[] => db.prepare(`SELECT p.full_name FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
  WHERE coalesce(pc.is_living, 1) <> 0`).all().map((r) => plain(r.full_name).trim()).filter((n) => n.includes(' '));

/** Only searches that name the person by ID as the one searched for. One that also names someone living, or whom the site
 *  doesn't know, stays out. No text of the log leaves this function: it can name people. */
export function personSearches(db: DatabaseSync, personId: string, bands: Omit<Facts, 'hidden'>, publicKinds: string): PersonSearches | null {
  if (!has(db, 'search_log', 'coverage_json') || !has(db, 'search_log_persons', 'role')) return null;
  const person = db.prepare('SELECT p.extra_json, pc.is_living FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id WHERE p.id = ?').get(personId);
  const kinds = person && restrictedKinds(person.extra_json || '{}');
  if (!person || person.is_living !== 0 || !kinds) return null;
  const living = (link: string) => `EXISTS (SELECT 1 FROM ${link} AND NOT EXISTS (SELECT 1 FROM persons q JOIN person_computed qc ON qc.person_id = q.id WHERE q.id = o.person_id AND qc.is_living = 0))`;
  const others = db.prepare('SELECT DISTINCT p.extra_json FROM search_log_persons s JOIN persons p ON p.id = s.person_id WHERE s.log_id = ? AND s.person_id <> ?');
  const rows = db.prepare(`SELECT id, outcome, coverage_json FROM search_log l WHERE ${shownLogEntries(db, publicKinds)}
    AND EXISTS (SELECT 1 FROM search_log_persons s WHERE s.log_id = l.id AND s.person_id = ? AND s.role = 'searched' AND s.how = 'id')
    AND NOT ${living('search_log_persons o WHERE o.log_id = l.id')} ORDER BY log_date, id`).all(personId);
  const names = rows.length ? livingNames(db) : [];
  const entries = rows.flatMap((row): LogEntry[] => {
    const coverage = parse(row.coverage_json);
    const written = texts(coverage).map(plain);
    if (names.some((name) => written.some((w) => w.includes(name)))) return [];
    const kindsOf = others.all(String(row.id), personId).map((o) => restrictedKinds(o.extra_json || '{}'));
    if (kindsOf.includes(null)) return [];
    return [{ id: String(row.id), outcome: String(row.outcome || ''), coverage: Array.isArray(coverage) ? coverage.filter((c) => c && typeof c === 'object') : [], hidden: kindsOf.flatMap((k) => k ?? []) }];
  });
  return groupSearches(entries, openRequests(db, personId, living), { ...bands, hidden: kinds });
}

/** Requests that wait for an answer, when their question is public and lists the source, as on the research page. */
function openRequests(db: DatabaseSync, personId: string, living: (link: string) => string): Array<{ source: string; asked: string }> {
  if (!has(db, 'research_events', 'request_id') || !has(db, 'research_requests', 'source_id')) return [];
  const allowed = new Map<string, Set<string>>();
  for (const item of db.prepare(`SELECT i.id, i.extra_json FROM research_items i JOIN research_item_persons ip ON ip.item_id = i.id
    WHERE ip.person_id = ? AND i.public_flag = 1 AND trim(coalesce(i.public_title, '')) <> '' AND i.status <> 'uzavreno'
      AND NOT ${living('research_item_persons o WHERE o.item_id = i.id')}`).all(personId)) {
    const sources = parse(item.extra_json)?.sources;
    allowed.set(String(item.id), new Set((Array.isArray(sources) ? sources : []).map((s) => String(s?.id ?? ''))));
  }
  if (!allowed.size) return [];
  const sent = new Map<string, { source: string; asked: string }>();
  for (const ev of db.prepare(`SELECT e.kind, e.event_date, e.item_ids_json, e.request_id, r.source_id, s.name FROM research_events e
    JOIN research_requests r ON r.id = e.request_id JOIN research_sources s ON s.id = r.source_id
    WHERE e.kind IN ('odeslani', 'odpoved', 'konec_zadosti') ORDER BY coalesce(e.event_date, ''), coalesce(e.recorded_at, ''), e.id`).all()) {
    const request = String(ev.request_id);
    if (ev.kind !== 'odeslani') { sent.delete(request); continue; }
    const items = parse(ev.item_ids_json);
    if (Array.isArray(items) && items.some((id) => allowed.get(String(id))?.has(String(ev.source_id))) && text(ev.name)) sent.set(request, { source: text(ev.name), asked: text(ev.event_date) });
  }
  return [...sent.values()];
}
