import test from 'node:test';
import assert from 'node:assert/strict';
import {
  computeDemographics,
  computeGivenNames,
  computeImplexEntries,
  computeCalendarEvents,
} from '../src/lib/insights.ts';

test('computeDemographics calculates median lifespan, marriage ages, and top occupations', () => {
  const persons = [
    { id: 'p1', is_direct_ancestor: 1, is_living: 0, sex: 'M', birth_year: 1800, death_year: 1860 },
    { id: 'p2', is_direct_ancestor: 1, is_living: 0, sex: 'F', birth_year: 1804, death_year: 1874 },
    { id: 'p3', is_direct_ancestor: 1, is_living: 0, sex: 'M', birth_year: 1830, death_year: 1900 },
    { id: 'p4', is_direct_ancestor: 1, is_living: 1, sex: 'M', birth_year: 1980, death_year: null },
  ];
  const marriages = [
    { year: 1825, role: 'groom', birth_year: 1800 },
    { year: 1825, role: 'bride', birth_year: 1804 },
    { year: 1854, role: 'groom', birth_year: 1830 },
  ];
  const occupations = ['Sedlák', 'sedlák', 'Chalupník', 'Podruh', 'Sedlák'];

  const d = computeDemographics(persons, marriages, occupations);
  assert.equal(d.lifespanCount, 3);
  assert.equal(d.medianLifespan, 70);
  assert.equal(d.avgGroomAge, 24.5);
  assert.equal(d.avgBrideAge, 21);
  assert.deepEqual(d.topOccupations[0], { name: 'Sedlák', count: 3 });
});

test('computeGivenNames ranks inherited names with lineage breakdown', () => {
  const ancestors = [
    { given_name: 'Jan', full_name: 'Jan Novák', primary_kekule: 8 },
    { given_name: 'Jan Josef', full_name: 'Jan Josef Novák', primary_kekule: 16 },
    { given_name: 'Marie', full_name: 'Marie Dvořáková', primary_kekule: 9 },
    { given_name: 'Jan', full_name: 'Jan Dvořák', primary_kekule: 18 },
  ];
  const lineNames = { 8: 'Novák', 9: 'Dvořák' };
  const names = computeGivenNames(ancestors, lineNames);
  assert.equal(names[0].name, 'Jan');
  assert.equal(names[0].count, 3);
  assert.deepEqual(names[0].byLine, [
    { line: 'Novák', count: 2 },
    { line: 'Dvořák', count: 1 },
  ]);
});

test('computeImplexEntries finds ancestors with multiple Kekule numbers', () => {
  const rows = [
    { id: 'p1', full_name: 'Václav Novák', primary_kekule: 16, all_kekules: [16, 20], birth_year: 1760, death_year: 1825, profile_url: '/person/vaclav/' },
    { id: 'p2', full_name: 'Jan Novák', primary_kekule: 8, all_kekules: [8], birth_year: 1790, death_year: 1850, profile_url: '/person/jan/' },
  ];
  const implex = computeImplexEntries(rows);
  assert.equal(implex.length, 1);
  assert.equal(implex[0].paths, 2);
  assert.deepEqual(implex[0].kekules, [16, 20]);
});

test('computeCalendarEvents excludes living persons and marriages with a living spouse', () => {
  const events = [
    { kind: 'birth', date_iso: '1854-05-03', person_id: 'p1', full_name: 'Jan Novák', is_living: 0, any_living: 0, profile_url: '/person/jan/' },
    { kind: 'birth', date_iso: '1990-05-03', person_id: 'p2', full_name: 'Living Person', is_living: 1, any_living: 1, profile_url: '/person/live/' },
    { kind: 'marriage', date_iso: '1985-05-06', person_id: 'p3', full_name: 'Deceased Spouse', is_living: 0, any_living: 1, profile_url: '/person/dec/' },
    { kind: 'death', date_iso: '1880-05-03', person_id: 'p1', full_name: 'Jan Novák', is_living: 0, any_living: 0, profile_url: '/person/jan/' },
  ];
  const cal = computeCalendarEvents(events);
  assert.equal(cal.total, 2);
  assert.equal(cal.byMonth[5][3].length, 2);
  assert.equal(cal.byMonth[5][6], undefined);
});
