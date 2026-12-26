import { placesPerson } from './roles.ts';

/**
 * What a person's records still lack: the "What we're missing" box on the profile.
 * Pure function over data getPersonProfile already loads; it returns data, the component words it.
 */

export type GapKind = 'birth' | 'parents' | 'marriage' | 'death' | 'age';

export interface Gap {
  kind: GapKind;
  data: Record<string, unknown>;
}

export interface GapEvent {
  kind: string;
  status: string;
  role: string;
  year: number | null;
  date_iso: string | null;
  precision?: string;
  age_text: string | null;
  /** The event has at least one evidence row. */
  documented: boolean;
}

export interface GapInput {
  isLiving: boolean;
  birthYear: number | null;
  estBirthMin: number | null;
  estBirthMax: number | null;
  currentYear: number;
  events: GapEvent[];
  /** Roles of the person's accepted parent links ('father', 'mother'). */
  parentRoles: string[];
  partnerCount: number;
  childBirthYears: Array<number | null>;
}

/** Years older than this without a death record count as a gap. */
const DEATH_AFTER_YEARS = 100;
/** Stated ages whose implied birth years differ by more than this disagree. */
const AGE_SPREAD_YEARS = 5;
/** Ages in months, weeks or days are an infant's, not years. */
const INFANT_AGE = /monat|woch|tag|měs|týd|dn|mois|jour|semaine/i;
const OWN_AGE_ROLES = new Set(['principal', 'groom', 'bride']);

function eventYear(ev: GapEvent): number | null {
  if (ev.year != null) return ev.year;
  const y = Number(String(ev.date_iso ?? '').slice(0, 4));
  return Number.isFinite(y) && y > 0 ? y : null;
}

function parseAge(text: string | null): number | null {
  if (!text || INFANT_AGE.test(text)) return null;
  const m = text.match(/\d+/);
  return m ? Number(m[0]) : null;
}

export function personGaps(input: GapInput): Gap[] {
  if (input.isLiving) return [];
  const accepted = input.events.filter((ev) => ev.status === 'accepted');
  const documented = (kinds: string[], roles: string[]) =>
    accepted.some((ev) => ev.documented && kinds.includes(ev.kind) && roles.includes(ev.role));
  const gaps: Gap[] = [];

  if (!documented(['birth', 'baptism'], ['principal'])) {
    const { estBirthMin: min, estBirthMax: max } = input;
    gaps.push({ kind: 'birth', data: min != null && max != null ? { min, max } : {} });
  }

  const missing = ['father', 'mother'].filter((r) => !input.parentRoles.includes(r));
  if (missing.length > 0) gaps.push({ kind: 'parents', data: { missing } });

  const children = input.childBirthYears.length;
  if ((input.partnerCount > 0 || children > 0) && !documented(['marriage'], ['groom', 'bride', 'principal'])) {
    const known = input.childBirthYears.filter((y): y is number => y != null);
    gaps.push({
      kind: 'marriage',
      data: { partners: input.partnerCount, children, oldestChildYear: known.length ? Math.min(...known) : null },
    });
  }

  const bornBy = input.birthYear ?? input.estBirthMax;
  if (bornBy != null && input.currentYear - bornBy > DEATH_AFTER_YEARS && !documented(['death', 'burial'], ['principal'])) {
    // Only records the person took part in alive; a father or a mention may be the late one.
    const years = accepted.filter((ev) => placesPerson(ev.role)).map(eventYear).filter((y): y is number => y != null);
    gaps.push({ kind: 'death', data: { lastSeen: years.length ? Math.max(...years) : null } });
  }

  const entries = accepted
    .filter((ev) => OWN_AGE_ROLES.has(ev.role))
    .map((ev) => ({ ev, year: eventYear(ev), age: parseAge(ev.age_text) }))
    .filter((x): x is { ev: GapEvent; year: number; age: number } => x.year != null && x.age != null)
    .map(({ ev, year, age }) => ({ kind: ev.kind, date_iso: ev.date_iso, ...(ev.precision ? { precision: ev.precision } : {}), year, age, born: year - age }));
  if (entries.length > 0) {
    const borns = entries.map((e) => e.born);
    const spread = Math.max(...borns) - Math.min(...borns);
    const { estBirthMin: min, estBirthMax: max } = input;
    // A stated age fits a birth in `born` or the year before, if the birthday had not come yet.
    const outside = min != null && max != null && borns.some((b) => b < min || b - 1 > max);
    if (spread > AGE_SPREAD_YEARS || outside) gaps.push({ kind: 'age', data: { entries } });
  }

  return gaps;
}
