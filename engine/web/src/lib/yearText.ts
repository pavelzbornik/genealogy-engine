import words from '../../../ontology/year_words.json' with { type: 'json' };

/**
 * Years as text with their certainty, for display only. The same as engine/core/year_text.py: both pass the cases in
 * tests/fixtures/year_texts.json.
 */
type YearDate = [year?: number | null, precision?: string | null, yearEnd?: number | null] | null | undefined;

const NBSP = '\u00a0';
const WORDS = words as Record<string, Record<string, string>>;

/** "asi", "avant" ... for a rough date, or an empty text. */
export function yearWord(precision?: string | null, locale?: string): string {
  return (WORDS[(locale || 'en').toLowerCase().split('-')[0]] ?? WORDS.en)[precision ?? ''] ?? '';
}

/** One year. A range is "1850/1855", because "1850–1855" next to a name reads as birth and death. With `short`, a sign
 * stands for the word ("≈1850"); `signLegend` explains the signs. */
export function yearText([year, precision, yearEnd]: NonNullable<YearDate>, locale?: string, short = false): string {
  if (year == null) return '';
  if (precision === 'range') {
    const text = yearEnd && yearEnd !== year ? `${year}/${yearEnd}` : String(year);
    return short ? text.replace(/^(\d\d)(\d\d)\/\1(\d\d)$/, '$1$2/$3') : text;
  }
  if (short) return `${WORDS.signs[precision ?? ''] ?? ''}${year}`;
  const word = yearWord(precision, locale);
  return word ? `${word}${NBSP}${year}` : String(year);
}

/** Birth and death. The dash gets spaces only in front of a word. */
export function lifeYears(birth: YearDate, death: YearDate, locale?: string, born = '*', died = '†', short = false): string {
  const b = yearText(birth ?? [], locale, short);
  const d = yearText(death ?? [], locale, short);
  if (b && d) return short || /^\d/.test(d) ? `${b}–${d}` : `${b}${NBSP}– ${d}`;
  return b ? `${born}${NBSP}${b}` : d ? `${died}${NBSP}${d}` : '';
}

/** A finished date with the word for its certainty in front, unless it says so already or begins with other words. */
export function withYearWord(date: string, precision?: string | null, locale?: string): string {
  const word = /^\d/.test(date) ? yearWord(precision, locale) : '';
  const said = date.toLowerCase().split(/[^\p{L}]+/u).includes(word);
  return word && !said ? `${word}${NBSP}${date}` : date;
}

/** The date of an event with its certainty. `date` is the formatted date and may be empty. */
export function eventDateText(date: string, ev: { year?: number | null; precision?: string | null; year_end?: number | null }, locale?: string): string {
  if (ev.precision === 'range' && ev.year != null && ev.year_end != null) return yearText([Number(ev.year), 'range', Number(ev.year_end)], locale);
  return withYearWord(date || (ev.year != null ? String(ev.year) : ''), ev.precision, locale);
}

/** "≈ asi · < před" for the signs that the texts use, or an empty text. */
export function signLegend(texts: Iterable<string>, locale?: string): string {
  const all = [...texts].join(' ');
  return Object.entries(WORDS.signs).filter(([, sign]) => all.includes(sign)).map(([precision, sign]) => `${sign} ${yearWord(precision, locale)}`).join(' · ');
}

/** The line of a printed sheet that shows some people without their years, or an empty text. */
export function leftOutNote(people: number, locale?: string): string {
  const text = WORDS.left_out[(locale || 'en').toLowerCase().split('-')[0]] ?? WORDS.left_out.en;
  return people ? text.replace('{n}', String(people)) : '';
}

/** The columns `personYears` reads, for a query with `person_computed pc`. */
export const YEAR_COLUMNS = `pc.birth_year, pc.birth_precision, pc.birth_year_end,
             pc.death_year, pc.death_precision, pc.death_year_end`;

/**
 * The same for a row or object with the columns of `person_computed`. `written` is a text kept with the person, for
 * someone whose data gives no year. Someone who counts as living has no death.
 */
export function personYears(p: Record<string, any>, locale?: string, written?: unknown, short = false): string {
  const years = lifeYears([p.birth_year, p.birth_precision, p.birth_year_end], p.is_living ? null : [p.death_year, p.death_precision, p.death_year_end], locale, '*', '†', short);
  return years || (p.is_living || !written ? '' : String(written));
}
