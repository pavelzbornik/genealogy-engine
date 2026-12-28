// What the site looks like on paper. Browsers print without background graphics unless the reader turns them on.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

test('the mark on a scan has no fill in print', () => {
  const css = fs.readFileSync(new URL('../src/styles/global.css', import.meta.url), 'utf8');
  const print = css.slice(css.indexOf('@media print'));
  // Chrome turns a see-through fill into solid white there and covers the entry (seen in 2026-12).
  assert.match(print, /\.hl \{ background: none; box-shadow: none; \}/);
});
