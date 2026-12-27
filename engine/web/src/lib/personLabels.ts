/**
 * Display helpers for person relation chips, source-evidence badges,
 * database volume labels, and locale-formatted record dates.
 */
import { formatIsoDate, kekuleRelation } from '../i18n/index.ts';
import { withYearWord, yearText } from './yearText.ts';
import type { Dictionary, Locale } from '../i18n/types.ts';

const FAMILY_SOURCES = new Set(['family_tree', 'family_document', 'family_testimony', 'interview', 'gravestone', 'correspondence']);

export function recordKindKey(kind: string, t: Dictionary): string {
  return Object.hasOwn(t.eventKinds, kind) ? kind : 'other';
}

export function recordKindLabel(kind: string, t: Dictionary): string {
  return t.eventKinds[recordKindKey(kind, t)];
}

export function recordGroups<T extends { kind: string; volume_kind?: string; portal?: string }>(records: T[], t: Dictionary) {
  const archive: T[] = [];
  const family: T[] = [];
  for (const record of records) {
    const source = record.portal === 'family' || FAMILY_SOURCES.has(record.kind) || FAMILY_SOURCES.has(record.volume_kind ?? '');
    (source ? family : archive).push(record);
  }
  const groups = [];
  if (archive.length || !family.length) groups.push({ heading: t.record.headingAll, records: archive });
  if (family.length) groups.push({ heading: t.record.headingFamily, records: family });
  return groups;
}

export interface LineageLike {
  name?: string;
  forms?: string[];
}

export interface LabelConfigLike {
  locale?: string;
  lineages?: LineageLike[];
}

export interface PersonLabelInput {
  primary_kekule?: number | null;
  in_main_component?: boolean;
  sex?: string;
  surname?: string | null;
  maiden_surname?: string | null;
  full_name?: string | null;
}

export interface PersonStatusInput {
  derived_status: string;
  has_vital_register_doc?: boolean;
  in_main_component?: boolean;
}

const NAME_PARTICLES = new Set(['de', 'du', 'des', 'la', 'le', 'les', 'd', 'dit', 'dite', 'von', 'van', 'zu', 'di', 'da']);

function foldName(text: string | null | undefined): string {
  return String(text || '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

function surnameTokens(raw: string | null | undefined): string[] {
  const f = foldName(raw).replace(/\s*\(\?\)\s*$/, '');
  if (!f) return [];
  const out = new Set<string>([f]);
  for (const part of f.split(/[\s\-–—/']+/).filter(Boolean)) {
    if (part.length >= 3 && !NAME_PARTICLES.has(part)) out.add(part);
  }
  return Array.from(out);
}

function czStems(token: string): string[] {
  const out = new Set<string>([token]);
  for (const suf of ['ova', 'ove', 'ovi']) {
    if (token.length > suf.length + 2 && token.endsWith(suf)) {
      out.add(token.slice(0, -suf.length));
    }
  }
  // Czech adjectival plural -ští/-čtí (-sti/-cti) <-> -ský/-ská/-cký/-cká (e.g. Novovští <-> Novovský/Novovská)
  if (token.length > 5 && token.endsWith('sti')) {
    out.add(token.slice(0, -3) + 'sk');
  }
  if (token.length > 5 && token.endsWith('cti')) {
    out.add(token.slice(0, -3) + 'ck');
  }
  for (const suf of ['ych', 'ymi']) {
    if (token.length > suf.length + 3 && token.endsWith(suf)) {
      out.add(token.slice(0, -suf.length));
    }
  }
  if (token.length >= 4 && /[ayi]$/.test(token)) {
    out.add(token.slice(0, -1));
  }
  // Fleeting Czech -e- before final k/c/l (e.g. Nováček -> Nováčková, Němec -> Němcová)
  if (token.length > 4 && /e[kcl]$/.test(token)) {
    out.add(token.slice(0, -2) + token.slice(-1));
  }
  return Array.from(out);
}

function lineageKeySet(cfg: LabelConfigLike): { exact: Set<string>; cz: Set<string> } {
  const exact = new Set<string>();
  const cz = new Set<string>();
  const isCs = (cfg.locale || '').toLowerCase().startsWith('cs');
  for (const line of cfg.lineages ?? []) {
    const rawList = [line.name, ...(line.forms ?? [])];
    for (const raw of rawList) {
      for (const tok of surnameTokens(raw)) {
        exact.add(tok);
        if (isCs) {
          for (const st of czStems(tok)) cz.add(st);
        }
      }
    }
  }
  return { exact, cz };
}

export function matchesLineageSurname(
  person: { surname?: string | null; maiden_surname?: string | null; full_name?: string | null },
  cfg: LabelConfigLike,
): boolean {
  const keys = lineageKeySet(cfg);
  if (keys.exact.size === 0) return false;
  const isCs = (cfg.locale || '').toLowerCase().startsWith('cs');
  const candidates: string[] = [];
  if (person.surname) candidates.push(person.surname);
  if (person.maiden_surname) candidates.push(person.maiden_surname);
  if (candidates.length === 0 && person.full_name) {
    const parts = String(person.full_name).trim().split(/\s+/);
    if (parts.length > 1) candidates.push(parts[parts.length - 1]);
  }
  for (const cand of candidates) {
    for (const tok of surnameTokens(cand)) {
      if (keys.exact.has(tok)) return true;
      if (isCs && czStems(tok).some((st) => keys.cz.has(st))) return true;
    }
  }
  return false;
}

export function unconnectedPersonLabel(person: PersonLabelInput, cfg: LabelConfigLike, t: Dictionary): string {
  return matchesLineageSurname(person, cfg) ? t.person.sameSurname : t.person.noProvenLink;
}

export function personRelationLabel(person: PersonLabelInput, cfg: LabelConfigLike, t: Dictionary): string {
  if (person.primary_kekule) {
    return kekuleRelation(person.primary_kekule, t.locale, person.sex);
  }
  if (person.in_main_component) {
    return t.person.relative;
  }
  return unconnectedPersonLabel(person, cfg, t);
}

export function personStatusBadge(person: PersonStatusInput, t: Dictionary): { cls: string; label: string } {
  const st = String(person.derived_status || 'unk');
  if (st === 'doc') {
    if (person.has_vital_register_doc === false) {
      return { cls: 'st-src', label: t.status.docSource ?? t.status.doc };
    }
    return { cls: 'st-doc', label: t.status.doc };
  }
  if (st === 'prob' && person.in_main_component === false) {
    return { cls: 'st-prob', label: t.status.probSource ?? t.status.prob };
  }
  const cls = ({ prob: 'st-prob', fam: 'st-fam', mh: 'st-mh' } as Record<string, string>)[st] ?? 'st-unk';
  return { cls, label: t.status[st] ?? st };
}

export function isDatabaseVolume(volumeKind: string | null | undefined): boolean {
  return String(volumeKind || '').trim().toLowerCase() === 'database';
}

export function formatRecordDate(
  dateText: string | null | undefined,
  dateIso: string | null | undefined,
  locale: Locale,
): string {
  const raw = String(dateText || '').trim();
  if (/^\d{4}(?:-\d{2}(?:-\d{2})?)?$/.test(raw)) {
    return formatIsoDate(raw, locale);
  }
  if (raw) return raw;
  if (dateIso) return formatIsoDate(dateIso, locale);
  return '';
}

export function isoDateYear(iso: string | null | undefined): number | null {
  const m = /^\s*(\d{4})(?:-|$)/.exec(String(iso || ''));
  return m ? Number(m[1]) : null;
}

export function lifeLineAnchor(index: number, count: number, hasTail: boolean): 'start' | 'middle' | 'end' {
  if (index === 0) return 'start';
  if (index === count - 1 && !hasTail) return 'end';
  return 'middle';
}

export function lifeLineTextX(x: number, anchor: 'start' | 'middle' | 'end'): number {
  return x + (anchor === 'start' ? -10 : anchor === 'end' ? 10 : 0);
}

const SINGLE_ELECTION_RE = /\b(?:kandidat\w*|candidat\w*|volb\w*|election\w*)\b/;

export function isSingleElectionEvent(ev: {
  organization_role?: string | null;
  detail?: string | null;
}): boolean {
  const hay = foldName(`${ev.organization_role || ''} ${ev.detail || ''}`);
  return SINGLE_ELECTION_RE.test(hay);
}

export function eventTimelineYear(ev: {
  year?: number | null;
  date_iso?: string | null;
  year_end?: number | null;
}): number | null {
  if (ev.year != null) return Number(ev.year);
  const fromIso = isoDateYear(ev.date_iso);
  if (fromIso != null) return fromIso;
  if (ev.year_end != null) return Number(ev.year_end);
  return null;
}

const VITAL_KINDS = new Set(['birth', 'baptism', 'death', 'burial']);

export function formatPersonEventDate(
  ev: {
    kind?: string;
    date_iso?: string | null;
    year?: number | null;
    year_end?: number | null;
    precision?: string | null;
    orig_date?: string | null;
    orig_calendar?: string | null;
    organization_id?: string | null;
    organization_role?: string | null;
    organization_to_year?: number | null;
    detail?: string | null;
  },
  isLiving: boolean,
  t: Dictionary,
): string {
  if (ev.year != null && ev.year_end != null && ev.year !== ev.year_end) {
    return VITAL_KINDS.has(ev.kind ?? '') ? yearText([ev.year, 'range', ev.year_end], t.locale) : `${ev.year}–${ev.year_end}`;
  }
  if (ev.year == null && !ev.date_iso && ev.year_end != null) {
    return t.organization.untilYear.replace('{year}', String(ev.year_end));
  }
  if (
    ev.kind === 'membership'
    && Boolean(ev.organization_id)
    && ev.year != null
    && ev.year_end == null
    && isLiving
    && ev.organization_to_year == null
    && !isSingleElectionEvent(ev)
  ) {
    return t.organization.sinceYear.replace('{year}', String(ev.year));
  }
  const date = formatIsoDate(ev.date_iso ?? null, t.locale, ev.orig_date ?? undefined, ev.orig_calendar ?? undefined)
    || (ev.year != null ? String(ev.year) : '—');
  return withYearWord(date, ev.precision, t.locale);
}

/** Whether a detail such as "asi 1786" only repeats the date that is shown above it. */
export function repeatsDate(detail: unknown, date: string): boolean {
  const plain = (s: string) => s.replace(/\s+/g, ' ').replace(/[.\s]+$/, '').trim().toLowerCase();
  return plain(String(detail ?? '')) === plain(date);
}

export interface SoleTraderInfo {
  trade: string | null;
  identifier_scheme: 'fr_siren' | 'cz_ico' | null;
  identifier_code: string | null;
  identifier_formatted: string | null;
}

const SOLE_TRADER_KINDS = new Set([
  'sole_trader',
  'sole trader',
  'entrepreneur_individuel',
  'entrepreneur individuel',
  'osvc',
  'podnikajici fyzicka osoba',
  'zemedelsky podnikatel - fyzicka osoba',
  'zahranicni fyzicka osoba',
]);

const GENERIC_SOLE_TRADER_OCCS = new Set([
  'zivnostnik',
  'zivnostnice',
  'podnikatel',
  'podnikatelka',
  'sole trader',
  'entrepreneur individuel',
  'entrepreneur',
]);

export function formatSirenNumber(raw: string): string {
  const digits = String(raw || '').replace(/\D+/g, '');
  if (digits.length === 9) {
    return `${digits.slice(0, 3)} ${digits.slice(3, 6)} ${digits.slice(6, 9)}`;
  }
  return String(raw || '').trim();
}

const RAW_ACTIVITY_CODE_RE = /^\d{2}\.?\d{2}[A-Z]?$/i;
const REGISTER_DATE_PHRASE_RE = /^(?:(?:v\s+rejstriku\s+)?zapsan[aey]?\b|(?:od|do|depuis|jusqu'?en|from|until)\s+\d)/i;

function isDisplayableTrade(raw: unknown): string | null {
  const s = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!s) return null;
  if (RAW_ACTIVITY_CODE_RE.test(s)) return null;
  const folded = foldName(s);
  if (GENERIC_SOLE_TRADER_OCCS.has(folded)) return null;
  if (REGISTER_DATE_PHRASE_RE.test(folded)) return null;
  return s;
}

export function extractSoleTraderInfo(
  extra: Record<string, any> | null | undefined,
  events: Array<{ occupation?: string | null; participants?: Array<{ occupation?: string | null }> }> = [],
): SoleTraderInfo | null {
  if (!extra || typeof extra !== 'object') return null;
  const kindFold = foldName(String(extra.kind || ''));
  const isSole = extra.sole_trader === true
    || SOLE_TRADER_KINDS.has(kindFold)
    || kindFold.startsWith('fyzicka osoba podnikajici');
  if (!isSole) return null;

  let identifier_scheme: 'fr_siren' | 'cz_ico' | null = null;
  let identifier_code: string | null = null;
  let identifier_formatted: string | null = null;

  const rawSiren = String(extra.siren || '').replace(/\D+/g, '');
  const rawIco = String(extra.ico || '').replace(/\D+/g, '');
  if (rawSiren.length === 9) {
    identifier_scheme = 'fr_siren';
    identifier_code = rawSiren;
    identifier_formatted = `SIREN ${formatSirenNumber(rawSiren)}`;
  } else if (rawIco.length > 0 && rawIco.length <= 8) {
    const padded = rawIco.padStart(8, '0');
    identifier_scheme = 'cz_ico';
    identifier_code = padded;
    identifier_formatted = `IČO ${padded}`;
  }

  let trade: string | null = isDisplayableTrade(extra.trade) || isDisplayableTrade(extra.activity);
  if (!trade && typeof extra.role === 'string') {
    const roleClean = extra.role.replace(/\s+/g, ' ').trim();
    const paren = /^([^()]*)\(([^()]+)\)\s*$/.exec(roleClean);
    if (paren) {
      trade = isDisplayableTrade(paren[2]) || isDisplayableTrade(paren[1]);
    } else {
      trade = isDisplayableTrade(roleClean);
    }
  }
  if (!trade) {
    for (const ev of events) {
      const candidates = [
        ev.occupation,
        ...(ev.participants ?? []).map((p) => p.occupation),
      ];
      for (const c of candidates) {
        const hit = isDisplayableTrade(c);
        if (hit) {
          trade = hit;
          break;
        }
      }
      if (trade) break;
    }
  }

  return { trade, identifier_scheme, identifier_code, identifier_formatted };
}

export function isUsefulBirthWindow(
  min: number | null | undefined,
  max: number | null | undefined,
  maxSpan = 40,
): boolean {
  return min != null && max != null && max >= min && (max - min) <= maxSpan;
}

export interface ElectionPartyInfo {
  list_name: string;
  title_list_label: string;
  party_code: number | null;
  party_name: string | null;
  nomination_code: number | null;
  nomination_name: string | null;
  affiliation: 'member' | 'nominated' | 'independent_list';
  no_party_affiliation: boolean;
  election_year: number | null;
  sex: 'M' | 'F' | '';
}

const VALID_ELECTION_AFFILIATIONS = new Set(['member', 'nominated', 'independent_list']);
const TRAILING_PAREN_RE = /\s*(\([^()]+\))\s*$/;
const PORTAL_HINT_RE = /\s+(Na portálu volby\.gov\.cz\b|Na stránce vyhledejte\b)/;

function cleanEpStr(val: unknown): string | null {
  if (typeof val !== 'string') return null;
  const s = val.replace(/\s+/g, ' ').trim();
  return s || null;
}

function cleanEpInt(val: unknown): number | null {
  if (typeof val === 'boolean' || val == null) return null;
  if (typeof val === 'number') return Number.isInteger(val) ? val : null;
  if (typeof val === 'string') {
    const s = val.trim();
    if (!s || !/^-?\d+$/.test(s)) return null;
    const n = Number(s);
    return Number.isSafeInteger(n) ? n : null;
  }
  return null;
}

export function extractElectionParty(extra: Record<string, any> | null | undefined): ElectionPartyInfo | null {
  if (!extra || typeof extra !== 'object') return null;
  const raw = extra.election_party;
  if (!raw || typeof raw !== 'object') return null;
  const list_name = cleanEpStr(raw.list_name);
  const aff = String(raw.affiliation || '').trim().toLowerCase();
  if (!list_name || !VALID_ELECTION_AFFILIATIONS.has(aff)) return null;
  const title_list_label = cleanEpStr(raw.title_list_label) ?? list_name;
  const party_name = cleanEpStr(raw.party_name);
  const nomination_name = cleanEpStr(raw.nomination_name);
  const party_code = cleanEpInt(raw.party_code);
  const nomination_code = cleanEpInt(raw.nomination_code);
  const election_year = cleanEpInt(raw.election_year);
  const rawSex = String(raw.sex || '').trim().toUpperCase();
  const sex: 'M' | 'F' | '' = rawSex === 'M' || rawSex === 'F' ? rawSex : '';
  return {
    list_name,
    title_list_label,
    party_code,
    party_name,
    nomination_code,
    nomination_name,
    affiliation: aff as ElectionPartyInfo['affiliation'],
    no_party_affiliation: raw.no_party_affiliation === true,
    election_year,
    sex,
  };
}

function truncateEpLabel(label: string, maxChars: number): string {
  if (maxChars <= 1) return '…';
  if (label.length <= maxChars) return label;
  let cut = label.slice(0, maxChars - 1).replace(/[ ,;\-–]+$/, '');
  if (cut.includes(' ') && cut.length > 12) {
    const idx = cut.lastIndexOf(' ');
    const wordCut = cut.slice(0, idx).replace(/[ ,;\-–]+$/, '');
    if (wordCut.length >= 8) cut = wordCut;
  }
  return `${cut}…`;
}

export function formatElectionPartyTitle(
  baseTitle: string,
  ep: ElectionPartyInfo | null | undefined,
  maxLen = 110,
): string {
  const base = String(baseTitle || '').trim();
  if (!base || !ep) return base;
  const label = cleanEpStr(ep.title_list_label) ?? cleanEpStr(ep.list_name);
  if (!label) return base;
  if (base.toLowerCase().includes(label.toLowerCase())) return base;
  const m = TRAILING_PAREN_RE.exec(base);
  if (m) {
    const prefix = base.slice(0, m.index).replace(/[, ]+$/, '');
    const suffix = ` ${m[1]}`;
    const budget = maxLen - prefix.length - 2 - suffix.length;
    if (budget >= 8) {
      return `${prefix}, ${truncateEpLabel(label, budget)}${suffix}`;
    }
    return base;
  }
  const budget = maxLen - base.length - 2;
  if (budget >= 8) {
    return `${base}, ${truncateEpLabel(label, budget)}`;
  }
  return base;
}

function electionPartyClause(ep: ElectionPartyInfo, includeIndependentNoParty: boolean): string {
  const isFem = ep.sex === 'F';
  const yrPrefix = ep.election_year != null ? `v roce ${ep.election_year} ` : '';
  if (ep.affiliation === 'member' && ep.party_name) {
    const role = isFem ? 'členka' : 'člen';
    return `na kandidátce: ${ep.list_name}; ${yrPrefix}${role}: ${ep.party_name}`;
  }
  if (ep.affiliation === 'nominated' && ep.nomination_name) {
    const role = isFem ? 'navržena' : 'navržen';
    const tail = ep.no_party_affiliation ? ', bez politické příslušnosti' : '';
    return `na kandidátce: ${ep.list_name}; ${yrPrefix}${role}: ${ep.nomination_name}${tail}`;
  }
  if (includeIndependentNoParty && ep.no_party_affiliation) {
    return `na kandidátce: ${ep.list_name} (bez politické příslušnosti)`;
  }
  return `na kandidátce: ${ep.list_name}`;
}

export function formatElectionPartySummary(
  baseSummary: string,
  ep: ElectionPartyInfo | null | undefined,
): string {
  const base = String(baseSummary || '').trim();
  if (!ep) return base;
  const body = electionPartyClause(ep, true);
  const sentence = `${body[0].toUpperCase()}${body.slice(1)}.`;
  if (base.includes(sentence)) return base;
  if (!base) return sentence;
  const m = PORTAL_HINT_RE.exec(base);
  if (m) {
    const before = base.slice(0, m.index).trimEnd();
    const after = base.slice(m.index).trimStart();
    const sep = before.endsWith('.') ? '' : '.';
    return `${before}${sep} ${sentence} ${after}`;
  }
  const sep = base.endsWith('.') ? '' : '.';
  return `${base}${sep} ${sentence}`;
}

export function formatElectionPartyEventDetail(
  baseDetail: string,
  ep: ElectionPartyInfo | null | undefined,
): string {
  const base = String(baseDetail || '').trim();
  if (!ep) return base;
  const clause = electionPartyClause(ep, false);
  if (base.includes(clause)) return base;
  if (!base) return clause;
  return `${base}, ${clause}`;
}
