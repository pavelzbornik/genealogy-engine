import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ancestorLineageSlugs,
  isIncludedByFilter,
  lineageForStory,
  parseLineageSelection,
} from '../src/lib/bookFilter.ts';

// Invented 8-lineage family tree (Kekule 8..15)
const LINEAGES = [
  { slug: 'morel', name: 'Morel', side: 'paternal', legacy_k: 8, story: '/stories/' },
  { slug: 'garnier', name: 'Garnier', side: 'paternal', legacy_k: 9, story: '/stories/garnier/' },
  { slug: 'faure', name: 'Faure', side: 'paternal', legacy_k: 10, story: '/stories/faure/' },
  { slug: 'dupont', name: 'Dupont', side: 'paternal', legacy_k: 11, story: '/stories/dupont/' },
  { slug: 'martin', name: 'Martin', side: 'maternal', legacy_k: 12, story: '/stories/martin/' },
  { slug: 'lefevre', name: 'Lefevre', side: 'maternal', legacy_k: 13, story: '/stories/lefevre/' },
  { slug: 'roux', name: 'Roux', side: 'maternal', legacy_k: 14, story: '/stories/roux/' },
  { slug: 'blanc', name: 'Blanc', side: 'maternal', legacy_k: 15, story: '/stories/blanc/' },
];

const ALL_SLUGS = LINEAGES.map((l) => l.slug);

test('ancestorLineageSlugs maps great-grandparents and older generations to their single lineage', () => {
  assert.deepEqual(ancestorLineageSlugs(8, LINEAGES), ['morel']);
  assert.deepEqual(ancestorLineageSlugs(16, LINEAGES), ['morel']);
  assert.deepEqual(ancestorLineageSlugs(17, LINEAGES), ['morel']);
  assert.deepEqual(ancestorLineageSlugs(35, LINEAGES), ['morel']);
  assert.deepEqual(ancestorLineageSlugs(9, LINEAGES), ['garnier']);
  assert.deepEqual(ancestorLineageSlugs(18, LINEAGES), ['garnier']);
  assert.deepEqual(ancestorLineageSlugs(15, LINEAGES), ['blanc']);
  assert.deepEqual(ancestorLineageSlugs(63, LINEAGES), ['blanc']);
});

test('ancestorLineageSlugs maps root, parents, and grandparents to their descendant lineages', () => {
  assert.deepEqual(ancestorLineageSlugs(1, LINEAGES), ALL_SLUGS);
  assert.deepEqual(ancestorLineageSlugs(2, LINEAGES), ['morel', 'garnier', 'faure', 'dupont']);
  assert.deepEqual(ancestorLineageSlugs(3, LINEAGES), ['martin', 'lefevre', 'roux', 'blanc']);
  assert.deepEqual(ancestorLineageSlugs(4, LINEAGES), ['morel', 'garnier']);
  assert.deepEqual(ancestorLineageSlugs(5, LINEAGES), ['faure', 'dupont']);
  assert.deepEqual(ancestorLineageSlugs(6, LINEAGES), ['martin', 'lefevre']);
  assert.deepEqual(ancestorLineageSlugs(7, LINEAGES), ['roux', 'blanc']);
});

test('ancestorLineageSlugs returns empty array for invalid k or unconfigured lineages', () => {
  assert.deepEqual(ancestorLineageSlugs(0, LINEAGES), []);
  assert.deepEqual(ancestorLineageSlugs(8, []), []);
});

test('lineageForStory resolves main story via site.story.rod and other stories via slug', () => {
  const cfg = { lineages: LINEAGES, site: { story: { rod: 8 } } };
  assert.equal(lineageForStory('story', cfg), 'morel');
  assert.equal(lineageForStory('pribeh', cfg), 'morel');
  assert.equal(lineageForStory('garnier', cfg), 'garnier');
  assert.equal(lineageForStory('blanc', cfg), 'blanc');
  assert.equal(lineageForStory('unknown-chapter', cfg), null);
});

test('lineageForStory falls back to legacy_k 8 when site.story.rod is omitted', () => {
  const cfg = { lineages: LINEAGES, site: {} };
  assert.equal(lineageForStory('story', cfg), 'morel');
});

test('isIncludedByFilter matches selected lineages and handles empty/all cases', () => {
  const onlyMorel = new Set(['morel']);
  assert.equal(isIncludedByFilter(['morel'], onlyMorel, ALL_SLUGS), true);
  assert.equal(isIncludedByFilter(['garnier'], onlyMorel, ALL_SLUGS), false);
  // Paternal grandfather (#4) belongs to morel + garnier -> included when morel is selected
  assert.equal(isIncludedByFilter(['morel', 'garnier'], onlyMorel, ALL_SLUGS), true);
  // Maternal grandmother (#7) belongs to roux + blanc -> excluded when only morel is selected
  assert.equal(isIncludedByFilter(['roux', 'blanc'], onlyMorel, ALL_SLUGS), false);
  // Unclassified item is included only when all lineages are selected
  assert.equal(isIncludedByFilter([], onlyMorel, ALL_SLUGS), false);
  assert.equal(isIncludedByFilter([], new Set(ALL_SLUGS), ALL_SLUGS), true);
  // Empty selection hides everything
  assert.equal(isIncludedByFilter(['morel'], new Set(), ALL_SLUGS), false);
  // Workspace with no lineages configured always includes everything
  assert.equal(isIncludedByFilter([], new Set(), []), true);
});

test('parseLineageSelection reads URL query parameter and filters to known slugs', () => {
  assert.deepEqual([...parseLineageSelection('', ALL_SLUGS)], ALL_SLUGS);
  assert.deepEqual([...parseLineageSelection('?lineages=morel,roux', ALL_SLUGS)], ['morel', 'roux']);
  assert.deepEqual([...parseLineageSelection('?lineages=morel,nonexistent', ALL_SLUGS)], ['morel']);
  assert.deepEqual([...parseLineageSelection('?lineages=', ALL_SLUGS)], []);
  assert.deepEqual([...parseLineageSelection('?family=faure', ALL_SLUGS)], ['faure']);
});
