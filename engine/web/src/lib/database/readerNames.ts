import type { DatabaseSync } from 'node:sqlite';
import { EVENT_PUBLIC_SQL } from './visibility.ts';
import { personYears, yearText } from '../yearText.ts';

// Only read the projection from the filtered connection. The source JSON can contain private claims.
type Facts = {
  name_status?: 'unknown' | 'never_named';
  birth_outcome?: 'stillborn' | 'live_birth';
  death_age?: [number, 'minute' | 'hour' | 'day' | 'week'];
  burial_only?: boolean;
};
const cache = new WeakMap<DatabaseSync, Map<string, Facts>>();
function factsFor(db: DatabaseSync, id: string): Facts {
  let facts = cache.get(db);
  if (!facts) {
    facts = new Map();
    if (db.prepare("SELECT 1 FROM pragma_table_info('person_computed') WHERE name='reader_facts_json'").get()) {
      for (const row of db.prepare("SELECT person_id, reader_facts_json FROM person_computed WHERE reader_facts_json <> '{}'").iterate()) {
        facts.set(String(row.person_id), JSON.parse(String(row.reader_facts_json)));
      }
    }
    cache.set(db, facts);
  }
  return facts.get(id) ?? {};
}

/** A private-only death age must not reappear as account text below a withheld detail.
 * Keep the existing rules for ordinary accounts and non-principal roles. */
export function statedAge(db: DatabaseSync, event: string, person: string, role: unknown, age: unknown) {
  if (!age) return null;
  if (role === 'principal' && db.prepare(`SELECT 1 FROM events e JOIN persons p ON p.id=?
      WHERE e.id=? AND e.kind='death' AND NOT ${EVENT_PUBLIC_SQL}
        AND (instr(p.extra_json, '"name_status"') OR instr(e.extra_json, '"birth_outcome"') OR EXISTS (
          SELECT 1 FROM event_participants ep JOIN events claim ON claim.id=ep.event_id
          WHERE ep.person_id=p.id AND ep.role='principal' AND claim.status='accepted'
            AND instr(claim.extra_json, '"birth_outcome"')
        ))`).get(person, event)) return null;
  return String(age);
}

const words = {
  en: { unknown: 'Name unknown', partial: 'Given name unknown', never: 'Never named', still: 'Stillborn',
    live: 'Born alive', buried: 'Buried in', position: 'list position', died: 'Died aged' },
  cs: { unknown: 'Jméno neznámé', partial: 'Křestní jméno neznámé', never: 'Bez uděleného jména', still: 'Mrtvě narozené dítě',
    live: 'Živě narozené dítě', buried: 'Pohřeb v roce', position: 'pozice v seznamu', died: 'Úmrtí ve věku' },
  fr: { unknown: 'Nom inconnu', partial: 'Prénom inconnu', never: 'Aucun prénom donné', still: 'Enfant mort-né',
    live: 'Enfant né vivant', buried: 'Inhumation en', position: 'position dans la liste', died: 'Décès à' },
};
const localeOf = (locale: string) => locale === 'cs' || locale === 'fr' ? locale : 'en';

function deathAge([n, unit]: NonNullable<Facts['death_age']>, locale: keyof typeof words) {
  const count = locale === 'en' ? ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'][n]
    : locale === 'fr' ? ['', unit === 'day' ? 'un' : 'une', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf', 'dix', 'onze', 'douze'][n] : '';
  const label = locale === 'cs' ? { minute: ['minuty', 'minut'], hour: ['hodiny', 'hodin'], day: ['dne', 'dnů'], week: ['týdne', 'týdnů'] }[unit][n === 1 ? 0 : 1]
    : (locale === 'fr' ? { minute: 'minute', hour: 'heure', day: 'jour', week: 'semaine' }[unit] : unit) + (n === 1 ? '' : 's');
  return `${words[locale].died} ${count || n} ${label}`;
}

/** Keep the name, editorial status and outcome separate even when a text-only reader joins them. */
export function readerName(db: DatabaseSync, locale: string, row: Record<string, any>, id = row.id) {
  const lang = localeOf(locale);
  const t = words[lang];
  const facts = factsFor(db, String(id));
  const recordedName = String(row.full_name || '').trim();
  const statusLabel = facts.name_status === 'never_named' ? t.never
    : !recordedName ? t.unknown : facts.name_status === 'unknown' ? t.partial : '';
  const full_name = recordedName && statusLabel ? `${recordedName} (${statusLabel})` : recordedName || statusLabel;
  const lifeDetail = facts.death_age ? deathAge(facts.death_age, lang)
    : facts.birth_outcome === 'stillborn' ? t.still : facts.birth_outcome === 'live_birth' ? t.live : '';
  return { recordedName, statusLabel, full_name, lifeDetail, burialOnly: facts.burial_only, hasDeathAge: !!facts.death_age };
}

export function displayName(db: DatabaseSync, locale: string, row: Record<string, any>, id = row.id) {
  const { full_name, lifeDetail } = readerName(db, locale, row, id);
  return [full_name, lifeDetail].filter(Boolean).join(' · ');
}

export function familyLabel(db: DatabaseSync, locale: string, row: Record<string, any>, written?: unknown) {
  const name = readerName(db, locale, row);
  const years = personYears(row, locale, written);
  let displayYears = years;
  if (name.statusLabel || name.lifeDetail) {
    if (name.burialOnly && row.death_year && !row.birth_year) {
      displayYears = words[localeOf(locale)].buried + ' ' + yearText([row.death_year, row.death_precision, row.death_year_end], locale);
    } else if (row.birth_year && (!row.death_year || row.birth_year === row.death_year)) {
      displayYears = yearText([row.birth_year, row.birth_precision, row.birth_year_end], locale);
    } else if (!row.birth_year && row.death_year && name.hasDeathAge) {
      displayYears = yearText([row.death_year, row.death_precision, row.death_year_end], locale);
    }
  }
  const linkLabel = [name.full_name, displayYears, name.lifeDetail].filter(Boolean).join(', ');
  return { ...name, displayYears, linkLabel, years };
}

export function distinguishLinks(people: Array<{ linkLabel: string }>, locale: string) {
  const seen = new Set<string>(), repeats = new Set<string>();
  for (const { linkLabel } of people) {
    if (seen.has(linkLabel)) repeats.add(linkLabel);
    seen.add(linkLabel);
  }
  people.forEach((p, index) => {
    if (repeats.has(p.linkLabel)) p.linkLabel += `, ${words[localeOf(locale)].position} ${index + 1}`;
  });
}
