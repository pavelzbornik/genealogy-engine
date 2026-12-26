import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import {
  computeDemographics,
  computeGivenNames,
  computeImplexEntries,
  computeCalendarEvents,
  getOverviewInsights,
  getPlaceTimeline,
} from '../src/lib/insights.ts';
import { getMetroTimeline, getLineageHistoricalMaps } from '../src/lib/metroTimeline.ts';
import { renderFanChartSvg } from '../src/lib/fanChart.ts';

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

test('SQLite integration: URLs use ancestor_prefix, cfg.lineages populates names/metro/maps, and re-rooted fan builds active slots', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-insights-'));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  db.exec(`
    CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE persons (id TEXT PRIMARY KEY, given_name TEXT, full_name TEXT, slug TEXT, sex TEXT, extra_json TEXT DEFAULT '{}');
    CREATE TABLE person_computed (
      person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 1, is_direct_ancestor INTEGER, is_living INTEGER,
      primary_kekule INTEGER, all_kekules_json TEXT, derived_status TEXT,
      birth_year INTEGER, death_year INTEGER, birth_precision TEXT, birth_year_end INTEGER, death_precision TEXT, death_year_end INTEGER
    );
    CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT, date_iso TEXT, precision TEXT, year INTEGER, place_id TEXT);
    CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT);
    CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT, year INTEGER);
    CREATE TABLE relationships (id TEXT PRIMARY KEY, kind TEXT, from_person_id TEXT, to_person_id TEXT, role TEXT, status TEXT);
    CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, maps_json TEXT);
  `);

  const proj = {
    id: 'test', name: 'Test', locale: 'cs',
    url_policy: { ancestor_prefix: '/osoba/', relative_prefix: '/pribuzny/', lineage_prefix: '/rod/', record_prefix: '/zdroj/' },
    lineages: [{ slug: 'novak', name: 'Novák', legacy_k: 8, color: '#8a5a2b' }],
  };
  db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify(proj));
  db.prepare('INSERT INTO places VALUES (?, ?, ?)').run('pl_1', 'Holice', JSON.stringify([{ img: 'holice_1841', popis: 'Skica 1841' }]));

  const insP = db.prepare('INSERT INTO persons VALUES (?,?,?,?,?,?)');
  const insPC = db.prepare('INSERT INTO person_computed (person_id, is_direct_ancestor, is_living, primary_kekule, all_kekules_json, derived_status, birth_year, death_year) VALUES (?,?,?,?,?,?,?,?)');
  // Sparse tree {1, 3, 6, 12} plus k=8 ancestor with implex [8, 16]
  insP.run('p1', 'Petr', 'Petr Root', 'petr-root', 'M', '{}');
  insPC.run('p1', 1, 0, 1, '[1]', 'doc', 1920, 1995);
  insP.run('p3', 'Anna', 'Anna Mother', 'anna-mother', 'F', '{}');
  insPC.run('p3', 1, 0, 3, '[3]', 'doc', 1895, 1970);
  insP.run('p6', 'Josef', 'Josef Grandpa', 'josef-grandpa', 'M', '{}');
  insPC.run('p6', 1, 0, 6, '[6]', 'doc', 1865, 1940);
  insP.run('p12', 'Václav', 'Václav Great', 'vaclav-great', 'M', '{}');
  insPC.run('p12', 1, 0, 12, '[12]', 'doc', 1835, 1905);
  insP.run('p8', 'Jan', 'Jan Novák', 'jan-novak', 'M', '{}');
  insPC.run('p8', 1, 0, 8, '[8,16]', 'doc', 1824, 1896);

  db.prepare('INSERT INTO events (id, kind, status, date_iso, year, place_id) VALUES (?,?,?,?,?,?)').run('e1', 'birth', 'accepted', '1824-05-03', 1824, 'pl_1');
  db.prepare('INSERT INTO event_participants VALUES (?,?,?,?)').run('e1', 'p8', 'principal', 'sedlák');
  db.close();

  try {
    const ins = getOverviewInsights(dbPath);
    assert.equal(ins.implex[0].profile_url, '/osoba/jan-novak/');
    assert.equal(ins.calendar.byMonth[5][3][0].profile_url, '/osoba/jan-novak/');
    assert.deepEqual(ins.givenNames.find((g) => g.name === 'Jan')?.byLine, [{ line: 'Novák', count: 1 }]);

    const metro = getMetroTimeline(dbPath);
    assert.equal(metro.tracks[0].name, 'Novák');
    assert.equal(metro.tracks[0].color, '#8a5a2b');

    const maps = getLineageHistoricalMaps(8, dbPath);
    assert.equal(maps.length, 1);
    assert.equal(maps[0].img, 'holice_1841');

    const pt = getPlaceTimeline('pl_1', dbPath);
    assert.equal(pt.bars.length, 1);
    assert.equal(pt.bars[0].color, '#8a5a2b');
    assert.equal(pt.bars[0].lineName, 'Novák');
    assert.deepEqual(pt.legend, [{ name: 'Novák', color: '#8a5a2b' }]);

    // I5: re-rooting sparse tree {1,3,6,12} at p3 maps 12 -> relative key 4 (absent from original byK)
    const fan = renderFanChartSvg('web', dbPath, 'anna-mother');
    assert.ok(fan.svg.includes('Václav Great'), 're-rooted fan must include relative key 4 ancestor');
    assert.equal(fan.rootLabel, 'Anna Mother (1895–1970)');
    // Re-rooted fan trims viewBox tightly to occupied rings rather than full 10-ring canvas
    const vbMatch = fan.svg.match(/viewBox="0 0 (\d+) (\d+)"/);
    assert.ok(vbMatch && Number(vbMatch[1]) < 2500, `expected trimmed viewBox, got ${vbMatch?.[0]}`);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
