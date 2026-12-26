import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { lifeYears } from '../src/lib/yearText.ts';

const cases = JSON.parse(fs.readFileSync(new URL('../../../tests/fixtures/year_texts.json', import.meta.url), 'utf8'));

test('years read as in the Python function', () => {
  for (const c of cases) {
    for (const locale of ['cs', 'fr', 'en']) {
      assert.equal(lifeYears(c.birth, c.death, locale).replaceAll('\u00a0', ' '), c[locale]);
    }
  }
});
