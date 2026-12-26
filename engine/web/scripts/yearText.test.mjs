import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { eventDateText, lifeYears, yearText } from '../src/lib/yearText.ts';
import { formatPersonEventDate, repeatsDate } from '../src/lib/personLabels.ts';
import { getDictionary } from '../src/i18n/index.ts';

const cases = JSON.parse(fs.readFileSync(new URL('../../../tests/fixtures/year_texts.json', import.meta.url), 'utf8'));

test('years read as in the Python function', () => {
  for (const c of cases) {
    for (const locale of ['cs', 'fr', 'en']) {
      assert.equal(lifeYears(c.birth, c.death, locale).replaceAll('\u00a0', ' '), c[locale]);
    }
  }
});

test('the short form takes signs and drops the repeated century of a range', () => {
  assert.equal(yearText([1920, 'range', 1930], 'cs', true), '1920/30');
  assert.equal(yearText([1895, 'range', 1905], 'cs', true), '1895/1905');
  assert.equal(lifeYears([1850, 'approx'], [1902, 'before'], 'fr', '*', '†', true), '≈1850–<1902');
});

test('a rough event date says so, and a detail that repeats it is known', () => {
  const read = (ev, locale) => formatPersonEventDate(ev, false, getDictionary(locale)).replaceAll('\u00a0', ' ');
  assert.equal(read({ kind: 'birth', year: 1786, precision: 'approx' }, 'cs'), 'asi 1786');
  assert.equal(read({ kind: 'death', year: 1847, date_iso: '1847-03', precision: 'before' }, 'cs'), 'před 3/1847');
  assert.equal(read({ kind: 'death', year: 1902, precision: 'after' }, 'fr'), 'après 1902');
  assert.equal(read({ kind: 'birth', year: 1850, year_end: 1855, precision: 'range' }, 'en'), '1850/1855');
  assert.equal(read({ kind: 'residence', year: 1850, year_end: 1855, precision: 'range' }, 'en'), '1850–1855');
  assert.equal(read({ kind: 'birth', year: 1786, date_iso: '1786-05-01', precision: 'exact' }, 'fr'), '1/05/1786');
  assert.equal(read({ kind: 'death', year: 1800, date_iso: '1800-06-07', precision: 'before' }, 'cs'), 'před 7. 6. 1800');
  // The original text may hold the word already.
  assert.equal(read({ kind: 'birth', year: 1744, orig_date: 'asi 1744', precision: 'approx' }, 'cs'), 'asi 1744');
  assert.equal(read({ kind: 'birth', year: 1744, orig_date: '1744 (asi)', precision: 'approx' }, 'cs'), '1744 (asi)');
  assert.equal(read({ kind: 'birth', year: 1744, date_iso: '1744', orig_date: 'asi 1744', precision: 'approx' }, 'cs'), 'asi 1744');
  assert.ok(repeatsDate('Asi 1786.', 'asi\u00a01786'));
  assert.ok(!repeatsDate('asi 1786, podle věku', 'asi\u00a01786') && !repeatsDate('', 'asi\u00a01786'));
});

test('the date of an event keeps a range and falls back to the year', () => {
  assert.equal(eventDateText('1850', { year: 1850, precision: 'range', year_end: 1855 }, 'cs'), '1850/1855');
  assert.equal(eventDateText('', { year: 1850, precision: 'before' }, 'fr'), 'avant\u00a01850');
  assert.equal(eventDateText('', { year: null, precision: 'approx' }, 'cs'), '');
});
