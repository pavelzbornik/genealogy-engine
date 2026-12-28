/** The years that a free text such as a log entry's `years` names, read as `parse_year_spans` in core/year_spans.py does.
 *  Both take their words from ontology/year_spans.json and are tested on tests/fixtures/year_spans.json. */
import words from '../../../ontology/year_spans.json' with { type: 'json' };

export interface Years { from: number; to: number }

const YEAR = /(?<!\d)(?:1\d{3}|20\d{2})(?!\d)/g;
const oneOf = (...list: string[]) => `(?:${list.sort((a, b) => b.length - a.length).join('|')})(?!\\p{L})`;
const BETWEEN = new RegExp(`^(?:[-./]\\d{1,2}){0,2}\\)?\\s*(?:[-–—]+|\\.{2,}|…|${oneOf(...words.joins)})(?:\\s*(?:${oneOf(...words.months, ...words.roman_months, ...words.others)}|\\d{1,2})[-./]?){0,6}\\s*$`, 'u');
// A Roman number is a month only before a year: "v" is also Czech for "in".
const DAY_OF = `(?:\\d|(?:(?:of|de)\\s+)?${oneOf(...words.months)}|${oneOf(...words.roman_months)}\\.?\\s*\\d{4})`;
/** The "70" of 1865-70, which is not the day of a second date. */
const SHORT = new RegExp(`^\\s*[-–—/]\\s*(\\d{2})(?!\\d|\\p{L}|\\s*(?:[-./]\\s*)?${DAY_OF})`, 'u');

/** Lower case without accents, but a French "à" stays: a Czech "a" means "and". */
const fold = (text: string) => text.normalize('NFC').toLowerCase().replaceAll('’', "'").replaceAll('à', '\0').normalize('NFD').replace(/\p{Mn}/gu, '').replaceAll('\0', 'à');

/** Ranges and single years in the order they stand. */
export function yearSpans(value: unknown): Years[] {
  const text = fold(typeof value === 'string' ? value : '');
  const spans: Years[] = [];
  let end = -1;
  for (const m of text.matchAll(YEAR)) {
    const year = Number(m[0]);
    let span: Years = { from: year, to: year };
    let stop = m.index + m[0].length;
    const short = SHORT.exec(text.slice(stop));
    if (short && Number(short[1]) > Math.max(12, year % 100)) {    // up to 12 it could be a month
      span.to = year - (year % 100) + Number(short[1]);
      stop += short[0].length;
    }
    if (end >= 0 && BETWEEN.test(text.slice(end, m.index))) {
      const before = spans.pop()!;
      span = { from: Math.min(before.from, span.from), to: Math.max(before.to, span.to) };
    }
    spans.push(span);
    end = stop;
  }
  return spans;
}

/** One range for those that overlap or follow each other, from the first year to the last. */
export function mergeYears(spans: Years[]): Years[] {
  const merged: Years[] = [];
  for (const { from, to } of [...spans].sort((a, b) => a.from - b.from || a.to - b.to)) {
    const last = merged.at(-1);
    if (last && from <= last.to + 1) last.to = Math.max(last.to, to);
    else merged.push({ from, to });
  }
  return merged;
}
