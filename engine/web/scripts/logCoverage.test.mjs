import test from 'node:test';
import assert from 'node:assert/strict';
import { pagesRead } from '../src/lib/logCoverage.ts';

test('the pages line names each source and leaves out the search itself', () => {
  assert.equal(pagesRead(JSON.stringify([
    { repository: 'Milltown Archive', collection: 'Baptisms index', pages: 'images 12-48', query: 'Carver', gaps: 'image 30' },
    { repository: 'Hill Parish', pages: '3-9' },
    { repository: 'Hill Parish', collection: 'Burials' },
  ])), 'Baptisms index: images 12-48; Hill Parish: 3-9');
});

test('older entries and broken values give no line', () => {
  for (const value of [undefined, null, '', '[]', '{}', '[null]', 'not json', '[{"pages":" "}]']) assert.equal(pagesRead(value), '');
});
