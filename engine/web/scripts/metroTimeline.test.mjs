import test from 'node:test';
import assert from 'node:assert/strict';
import { buildMetroTimelineModel } from '../src/lib/metroTimeline.ts';

test('buildMetroTimelineModel builds colored lineage tracks and marriage merges', () => {
  const ancestors = [
    { primary_kekule: 4, birth_year: 1854, death_year: 1920, full_name: 'Jan Novák' },
    { primary_kekule: 8, birth_year: 1824, death_year: 1896, full_name: 'Josef Novák' },
    { primary_kekule: 16, all_kekules: [16, 18], birth_year: 1790, death_year: 1850, full_name: 'Václav Novák' },
    { primary_kekule: 9, birth_year: 1828, death_year: 1901, full_name: 'Anna Dvořáková' },
  ];
  const meta = {
    8: { name: 'Novák', slug: 'novak', color: '#8a5a2b' },
    9: { name: 'Dvořák', slug: 'dvorak', color: '#3f7d4a' },
  };
  const m = buildMetroTimelineModel(ancestors, meta, 'cs');
  assert.equal(m.tracks.length, 2);
  assert.equal(m.tracks[0].name, 'Novák');
  assert.equal(m.tracks[0].minYear, 1790);
  assert.equal(m.merges.length, 1);
  assert.equal(m.merges[0].year, 1854);
  assert.equal(m.merges[0].label, 'Novák × Dvořák');
  assert.equal(m.sharedOrigins.length, 1);
  assert.deepEqual(m.sharedOrigins[0].lines, [8, 9]);
  assert.equal(m.sharedOrigins[0].sampleName, 'Václav Novák');
  assert.ok(m.eras.some((e) => e.start === 1848));
});
