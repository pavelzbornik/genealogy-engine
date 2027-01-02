import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';

import { lineageForStory } from '../src/lib/bookFilter.ts';
import { getAddressPage, getPlacePage, getProjectConfig, getStats, PUBLIC_LOG_KINDS } from '../src/lib/db.ts';
import { getFamilyMapPayload } from '../src/lib/familyMapData.ts';
import { getBranchPageData, getLineagePageData } from '../src/lib/lineages.ts';
import { getLineageHistoricalMaps } from '../src/lib/metroTimeline.ts';
import { personSearches } from '../src/lib/personSearches.ts';
import { countByStatus, groupBySource, readSearch, renderResearch, selectItems } from '../src/lib/researchUi.js';
import { getBranchDetail, getResearchPageData, getResearchTracker } from '../src/lib/views.ts';
import {
  isApproximatePrecision,
  isStateHistoricalEvent,
  isVerifiedPrecision,
  isVillageOnlyPrecision,
  normalizeAddressPrecision,
  readMapItem,
  readPictureItem,
} from '../src/lib/vocab.js';
import { renderLogin } from './gate.mjs';

function makeDb(t, setup) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-vocab-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(file);
  setup(db, dir);
  db.close();
  return { file, dir };
}

test('research tracker reads English and Czech statuses, reasons, source kinds, public_steps.date, and events', (t) => {
  const { file } = makeDb(t, (db) => {
    db.exec(`
      CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons(id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_computed(person_id TEXT PRIMARY KEY, is_direct_ancestor INT DEFAULT 0, is_living INT DEFAULT 0, birth_year INT, death_year INT, primary_kekule INT, in_main_component INT DEFAULT 1, est_birth_min INT, est_birth_max INT);
      CREATE TABLE research_sources(id TEXT PRIMARY KEY, name TEXT, kind TEXT);
      CREATE TABLE research_items(id TEXT PRIMARY KEY, title TEXT, public_title TEXT, status TEXT, reason TEXT, next_step TEXT, public_flag INT, source_status_json TEXT DEFAULT '{}', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons(item_id TEXT, person_id TEXT);
      CREATE TABLE research_requests(id TEXT PRIMARY KEY, source_id TEXT, status TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_events(id TEXT PRIMARY KEY, event_date TEXT, recorded_at TEXT, kind TEXT, source_id TEXT, request_id TEXT, text TEXT, public_text TEXT, item_ids_json TEXT DEFAULT '[]');
      CREATE TABLE search_log(id TEXT PRIMARY KEY, log_date TEXT, outcome TEXT, coverage_json TEXT DEFAULT '[]', kind TEXT DEFAULT '');
      CREATE TABLE search_log_persons(log_id TEXT, person_id TEXT, role TEXT, how TEXT);
      CREATE TABLE events(id TEXT PRIMARY KEY, kind TEXT, status TEXT, year INT, year_end INT, precision TEXT);
      CREATE TABLE event_participants(event_id TEXT, person_id TEXT, role TEXT);
      CREATE TABLE relationships(kind TEXT, status TEXT, from_person_id TEXT, to_person_id TEXT);
      CREATE TABLE records(id TEXT PRIMARY KEY);
      CREATE TABLE places(id TEXT PRIMARY KEY);
      CREATE TABLE addresses(id TEXT PRIMARY KEY);
    `);
    db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
      locale: 'en', living_policy: { show_on_web: true },
      url_policy: { ancestor_prefix: '/person/', relative_prefix: '/relative/' },
    }));
    db.prepare("INSERT INTO persons VALUES ('P1', 'anna', 'Anna Miller', '{}')").run();
    db.prepare('INSERT INTO person_computed VALUES (\'P1\', 1, 0, 1850, 1910, 8, 1, NULL, NULL)').run();
    db.prepare("INSERT INTO research_sources VALUES ('S1', 'North Archive', 'archive'), ('S2', 'Town Register', 'register'), ('S3', 'Foreign Office', 'foreign'), ('S4', 'Local Historian', 'researcher'), ('S5', 'Misc', 'other')").run();
    db.prepare(`
      INSERT INTO research_items VALUES
        ('Q1', 'Private 1', 'Birth of Anna', 'waiting', NULL, 'Await reply', 1, '{}', ?),
        ('Q2', 'Private 2', 'Marriage of Anna', 'closed', 'resolved', NULL, 1, '{}', ?),
        ('Q3', 'Private 3', 'Census of Anna', 'in_progress', NULL, 'Check index', 1, '{}', ?),
        ('Q4', 'Private 4', 'Origin of Anna', 'to_verify', NULL, NULL, 1, '{}', '{}'),
        ('Q5', 'Private 5', 'Legacy open', 'open', NULL, NULL, 1, '{}', '{}'),
        ('Q6', 'Private 6', 'Legacy closed', 'uzavreno', 'vyreseno', NULL, 1, '{}', '{}')
    `).run(
      JSON.stringify({
        sources: [{ id: 'S1', status: 'waiting' }, { id: 'S2', stav: 'cekame' }],
        public_steps: [
          { date: '2026-01-10', datum: '2025-01-01', text: 'English date wins' },
          { datum: '2026-01-05', text: 'Czech datum fallback' },
        ],
      }),
      JSON.stringify({ sources: [{ id: 'S3', status: 'exhausted' }] }),
      JSON.stringify({ sources: [{ id: 'S4', status: 'in_progress' }, { id: 'S5', status: 'open' }] }),
    );
    for (const qid of ['Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6']) {
      db.prepare('INSERT INTO research_item_persons VALUES (?, ?)').run(qid, 'P1');
    }
    db.prepare("INSERT INTO research_requests VALUES ('R1', 'S1', 'sent', '{}'), ('R2', 'S2', 'fulfilled', '{}')").run();
    db.prepare(`
      INSERT INTO research_events VALUES
        ('E1', '2026-02-01', '2026-02-01T10:00:00', 'sent', 'S1', 'R1', 'Sent', NULL, '["Q1"]'),
        ('E2', '2026-02-01', '2026-02-01T10:00:00', 'sent', 'S2', 'R2', 'Sent 2', NULL, '["Q1"]'),
        ('E3', '2026-02-05', '2026-02-05T10:00:00', 'reply', 'S2', 'R2', 'Replied', NULL, '["Q1"]')
    `).run();
  });

  // getStats openResearch excludes both 'closed' and 'uzavreno'
  assert.equal(getStats(file).openResearch, 4);

  // getResearchPageData reads public_steps.date with precedence over datum, and counts open excluding both closed & uzavreno
  const page = getResearchPageData(file);
  assert.equal(page.openCount, 4);
  const q1 = page.items.find((i) => i.id === 'Q1');
  assert.deepEqual(q1.steps, [
    { date: '2026-01-10', text: 'English date wins' },
    { date: '2026-01-05', text: 'Czech datum fallback' },
  ]);
  assert.equal(q1.sources[0].status, 'waiting');
  assert.equal(q1.sources[1].status, 'cekame');

  // getResearchTracker filters open, closed, and English/Czech statuses identically, and statusCounts merges them
  const openTracker = getResearchTracker('open', '', file);
  assert.equal(openTracker.items.length, 4);
  assert.equal(openTracker.statusCounts.open, 4);
  assert.equal(openTracker.statusCounts.uzavreno, 2);
  assert.equal(openTracker.statusCounts.otevreno, 1);
  assert.equal(openTracker.statusCounts.cekame, 1);
  assert.equal(getResearchTracker('waiting', '', file).items.map((i) => i.id).join(','), 'Q1');
  assert.equal(getResearchTracker('cekame', '', file).items.map((i) => i.id).join(','), 'Q1');
  assert.equal(getResearchTracker('closed', '', file).items.length, 2);

  // researchUi.js handles English statuses, reasons, source kinds, and URL filters
  assert.equal(readSearch('?stav=waiting').status, 'cekame');
  assert.equal(readSearch('?stav=open').status, 'otevrene');
  assert.equal(readSearch('?stav=closed').status, 'uzavreno');
  assert.equal(selectItems(page.items, { status: 'cekame' }, page.sources).map((i) => i.id).join(','), 'Q1');
  assert.equal(selectItems(page.items, { status: 'waiting' }, page.sources).map((i) => i.id).join(','), 'Q1');
  assert.equal(selectItems(page.items, { status: 'otevrene' }, page.sources).length, 4);
  assert.equal(selectItems(page.items, { status: 'uzavreno' }, page.sources).length, 2);

  const counts = countByStatus(page.items, '', page.sources);
  assert.equal(counts.otevrene, 4);
  assert.equal(counts.cekame, 1);
  assert.equal(counts.probiha, 1);
  assert.equal(counts.k_provereni, 1);
  assert.equal(counts.uzavreno, 2);

  const grouped = groupBySource(page.items, page.sources, 'en');
  assert.deepEqual(grouped.groups.map((g) => g.kind), ['archiv', 'matrika', 'zahranicni', 'badatel', 'ostatni']);

  const rendered = renderResearch(
    {
      sources: page.sources,
      items: [{ id: 'X', title: 'Test closed', status: 'closed', reason: 'resolved', people: [], sources: [{ id: 'S3', status: 'exhausted' }], steps: [], remaining: null }],
    },
    { status: 'uzavreno', view: 'seznam' },
    { locale: 'en' },
  );
  assert.match(rendered.html, /Closed · resolved/);
  assert.match(rendered.html, /exhausted/);

  // personSearches reads English 'sent' and 'reply' events for open requests
  const db = new DatabaseSync(file);
  try {
    const searches = personSearches(
      db,
      'P1',
      { birth: { from: 1850, to: 1850 }, death: { from: 1910, to: 1910 }, life: { from: 1850, to: 1910 } },
      PUBLIC_LOG_KINDS,
    );
    const waitingLines = searches.groups.flatMap((g) => g.lines).filter((l) => l.result === 'waiting');
    assert.deepEqual(waitingLines.map((l) => ({ source: l.source, asked: l.asked })), [{ source: 'North Archive', asked: '2026-02-01' }]);
  } finally {
    db.close();
  }
});

test('project.json reads English keys for historical_events, site.intro, site.contact, site.story, site.curiosities_cards', (t) => {
  const { file } = makeDb(t, (db) => {
    db.exec(`
      CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons(id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, surname TEXT, sex TEXT, notes TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_computed(person_id TEXT PRIMARY KEY, is_direct_ancestor INT DEFAULT 0, primary_kekule INT, all_kekules_json TEXT DEFAULT '[]', is_blood INT DEFAULT 0, is_living INT DEFAULT 0, derived_status TEXT DEFAULT 'doc', birth_year INT, birth_precision TEXT, birth_year_end INT, birth_place_id TEXT, death_year INT, death_precision TEXT, death_year_end INT, death_place_id TEXT);
      CREATE TABLE places(id TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, maps_json TEXT DEFAULT '[]', extra_json TEXT DEFAULT '{}');
      CREATE TABLE events(id TEXT PRIMARY KEY, kind TEXT, status TEXT, year INT, year_end INT, precision TEXT, date_iso TEXT, place_id TEXT, detail TEXT, occupation TEXT);
      CREATE TABLE event_participants(event_id TEXT, person_id TEXT, role TEXT, occupation TEXT);
      CREATE TABLE event_evidence(event_id TEXT, record_id TEXT, confidence TEXT);
      CREATE TABLE records(id TEXT PRIMARY KEY, title TEXT, summary TEXT, date_text TEXT, kind TEXT, volume_id TEXT, scan TEXT, url TEXT, private INT DEFAULT 0, orig_text TEXT, translation_text TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE volumes(id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, description TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE branches(id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT, relation_type TEXT, description TEXT, extra_json TEXT);
      CREATE TABLE stories(path TEXT PRIMARY KEY, title TEXT, body TEXT);
      CREATE TABLE surnames(line_slug TEXT PRIMARY KEY, data_json TEXT);
    `);
    db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
      locale: 'en', name: 'Miller Tree', living_policy: { show_on_web: true },
      url_policy: { line_prefix: '/lineage/', ancestor_prefix: '/person/', relative_prefix: '/relative/' },
      lineages: [{ slug: 'miller', name: 'Millers', legacy_k: 8, surname_line: ['anna'] }],
      historical_events: [
        { title: 'Great Storm', from: 1870, to: 1871, kind: 'crisis', sentence: 'during the storm', families: ['miller'] },
        { title: 'Other Family Event', from: 1875, to: 1875, kind: 'state', families: ['baker'] },
        { title: 'English Wins', nazev: 'Czech Loses', from: 1880, od: 1800, to: 1880, do: 1800, kind: 'state', druh: 'war', sentence: 'en sentence', veta: 'cs veta', families: ['miller'], rody: ['baker'] },
      ],
      site: {
        intro: { heading: 'Welcome', paragraphs: ['First paragraph.'], photo_caption: 'Old homestead' },
        contact: { who: 'Jane Doe', name: 'Jane', email: 'jane@example.com' },
        story: { menu: 'Story', family: 8, button: 'Read story' },
        curiosities_cards: [{ heading: 'Curious fact', text: 'Details here.' }],
      },
    }));
    db.prepare("INSERT INTO persons VALUES ('P1', 'anna', 'Anna Miller', 'Miller', 'F', '', '{}')").run();
    db.prepare("INSERT INTO person_computed VALUES ('P1', 1, 8, '[8]', 1, 0, 'doc', 1850, 'exact', NULL, NULL, 1900, 'exact', NULL, NULL)").run();
  });

  const cfg = getProjectConfig(file);
  assert.equal(cfg.site?.intro?.heading, 'Welcome');
  assert.equal(cfg.site?.intro?.nadpis, 'Welcome');
  assert.deepEqual(cfg.site?.intro?.paragraphs, ['First paragraph.']);
  assert.deepEqual(cfg.site?.intro?.odstavce, ['First paragraph.']);
  assert.equal(cfg.site?.intro?.photo_caption, 'Old homestead');
  assert.equal(cfg.site?.intro?.foto_popis, 'Old homestead');
  assert.equal(cfg.site?.contact?.who, 'Jane Doe');
  assert.equal(cfg.site?.contact?.name, 'Jane');
  assert.equal(cfg.site?.story?.family, 8);
  assert.equal(cfg.site?.story?.rod, 8);
  assert.equal(cfg.site?.story?.button, 'Read story');
  assert.equal(cfg.site?.story?.tlacitko, 'Read story');
  assert.equal(cfg.site?.curiosities_cards?.[0]?.heading, 'Curious fact');
  assert.equal(cfg.site?.curiosities_cards?.[0]?.nadpis, 'Curious fact');

  // Czech project.json keys also normalize cleanly to English accessors
  const { file: csFile } = makeDb(t, (db) => {
    db.exec('CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT);');
    db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
      locale: 'cs',
      living_policy: { show_on_web: true },
      site: {
        intro: { nadpis: 'Uvod', odstavce: ['Prvni odstavec.'], foto_popis: 'Chalupa' },
        contact: { kdo: 'Jan Novak', jmeno: 'Jan' },
        story: { rod: 12, tlacitko: 'Cist' },
        curiosities_cards: [{ nadpis: 'Zajimavost', text: 'Obsah' }],
      },
    }));
  });
  const csCfg = getProjectConfig(csFile);
  assert.equal(csCfg.site?.intro?.heading, 'Uvod');
  assert.deepEqual(csCfg.site?.intro?.paragraphs, ['Prvni odstavec.']);
  assert.equal(csCfg.site?.intro?.photo_caption, 'Chalupa');
  assert.equal(csCfg.site?.contact?.who, 'Jan Novak');
  assert.equal(csCfg.site?.contact?.name, 'Jan');
  assert.equal(csCfg.site?.story?.family, 12);
  assert.equal(csCfg.site?.story?.button, 'Cist');
  assert.equal(csCfg.site?.curiosities_cards?.[0]?.heading, 'Zajimavost');

  // lineageForStory reads site.story.family (English) with precedence over rod (Czech)
  assert.equal(lineageForStory('story', cfg), 'miller');
  assert.equal(lineageForStory('story', {
    lineages: [{ slug: 'a', legacy_k: 8 }, { slug: 'b', legacy_k: 10 }],
    site: { story: { family: 10, rod: 8 } },
  }), 'b');

  // gate.mjs renderLogin reads site.contact.who and site.contact.name
  const html = renderLogin({
    locale: 'en', name: 'Miller Tree',
    site: { contact: { who: 'Jane Doe', name: 'Jane Smith', email: 'jane@example.com' } },
  });
  assert.match(html, /Jane Doe/);
  assert.match(html, /Write to Jane Smith/);

  // lineages timeline filters historical_events using English families/from/to/title/sentence
  const line = getLineagePageData('miller', file);
  assert.equal(line.timeline.events.length, 2);
  assert.equal(isStateHistoricalEvent(line.timeline.events[1]), true);
  assert.equal(isStateHistoricalEvent({ druh: 'stat' }), true);
  assert.equal(isStateHistoricalEvent({ kind: 'war' }), false);
  assert.ok(line.timeline.rows[0].hover.some((h) => h.includes('during the storm')));
  assert.ok(line.timeline.rows[0].hover.some((h) => h.includes('en sentence')));
});

test('branches, maps/pictures, and address precision read English and Czech keys/values', (t) => {
  const prevRoot = process.env.GENEALOGY_MEDIA_ROOT;
  const { file, dir } = makeDb(t, (db, root) => {
    fs.mkdirSync(path.join(root, 'crops'), { recursive: true });
    fs.writeFileSync(path.join(root, 'crops', 'map1.jpg'), 'jpg');
    db.exec(`
      CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons(id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, surname TEXT, sex TEXT, notes TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_computed(person_id TEXT PRIMARY KEY, is_direct_ancestor INT DEFAULT 0, primary_kekule INT, all_kekules_json TEXT DEFAULT '[]', is_blood INT DEFAULT 0, is_living INT DEFAULT 0, derived_status TEXT DEFAULT 'doc', birth_year INT, birth_precision TEXT, birth_year_end INT, birth_place_id TEXT, death_year INT, death_precision TEXT, death_year_end INT, death_place_id TEXT, in_main_component INT DEFAULT 1);
      CREATE TABLE places(id TEXT PRIMARY KEY, name TEXT, country TEXT, admin_code TEXT, lat REAL, lon REAL, aliases_json TEXT DEFAULT '[]', historical_names_json TEXT DEFAULT '[]', maps_json TEXT DEFAULT '[]', extra_json TEXT DEFAULT '{}');
      CREATE TABLE place_jurisdictions(place_id TEXT, kind TEXT, name TEXT, from_year INT, to_year INT, volume_ids_json TEXT DEFAULT '[]', seat_place_id TEXT, denomination TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses(id TEXT PRIMARY KEY, place_id TEXT, kind TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT, source TEXT, history_json TEXT DEFAULT '[]', images_json TEXT DEFAULT '[]', note TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE events(id TEXT PRIMARY KEY, kind TEXT, status TEXT, year INT, year_end INT, precision TEXT, date_iso TEXT, orig_calendar TEXT, orig_date TEXT, place_id TEXT, address_id TEXT, detail TEXT, occupation TEXT);
      CREATE TABLE event_participants(event_id TEXT, person_id TEXT, role TEXT, occupation TEXT);
      CREATE TABLE address_events(address_id TEXT, event_id TEXT);
      CREATE TABLE event_evidence(event_id TEXT, record_id TEXT, confidence TEXT);
      CREATE TABLE records(id TEXT PRIMARY KEY, title TEXT, summary TEXT, date_text TEXT, kind TEXT, volume_id TEXT, scan TEXT, url TEXT, private INT DEFAULT 0, orig_text TEXT, translation_text TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE volumes(id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, description TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_records(person_id TEXT, record_id TEXT);
      CREATE TABLE branches(id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT, relation_type TEXT, description TEXT, extra_json TEXT);
      CREATE TABLE stories(path TEXT PRIMARY KEY, title TEXT, body TEXT);
      CREATE TABLE surnames(line_slug TEXT PRIMARY KEY, data_json TEXT);
      CREATE TABLE relationships(kind TEXT, status TEXT, from_person_id TEXT, to_person_id TEXT);
    `);
    db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
      locale: 'en', living_policy: { show_on_web: true },
      url_policy: { line_prefix: '/lineage/', ancestor_prefix: '/person/', relative_prefix: '/relative/', house_prefix: '/house/', place_prefix: '/place/', record_prefix: '/record/' },
      lineages: [{ slug: 'miller', name: 'Millers', legacy_k: 8 }],
    }));
    db.prepare("INSERT INTO persons VALUES ('P1', 'anna', 'Anna Miller', 'Miller', 'F', '', '{}')").run();
    db.prepare("INSERT INTO person_computed VALUES ('P1', 1, 8, '[8]', 1, 0, 'doc', 1850, 'exact', NULL, 'pl_north', 1900, 'exact', NULL, NULL, 1)").run();
    db.prepare("INSERT INTO places VALUES ('pl_north', 'Northfield', 'CZ', NULL, 50.1, 14.2, '[]', '[]', ?, '{}')").run(
      JSON.stringify([{ img: 'map1', caption: 'Cadastre 1838', popis: 'Old popis', house: 'House #12', dum: 'Old dum' }]),
    );
    db.prepare(`
      INSERT INTO addresses VALUES
        ('a_muni', 'pl_north', 'house_number', 'No. 1', '1', 50.1, 14.2, 'municipality', '', '[]', ?, '', '{}'),
        ('a_exact', 'pl_north', 'house_number', 'No. 12', '12', 50.101, 14.201, 'exact', '', '[]', '[]', '', '{}'),
        ('a_cad', 'pl_north', 'house_number', 'No. 14', '14', 50.102, 14.202, 'cadastre', '', '[]', '[]', '', '{}'),
        ('a_approx', 'pl_north', 'house_number', 'No. 15', '15', 50.103, 14.203, 'approximate', '', '[]', '[]', '', '{}'),
        ('a_addr', 'pl_north', 'house_number', 'No. 16', '16', 50.104, 14.204, 'address', '', '[]', '[]', '', '{}')
    `).run(JSON.stringify([{ img: 'map1', caption: 'Front view', popis: 'Legacy view' }]));
    db.prepare("INSERT INTO events VALUES ('e1', 'birth', 'accepted', 1850, NULL, 'exact', '1850-05-01', 'gregorian', '', 'pl_north', 'a_exact', '', '')").run();
    db.prepare("INSERT INTO event_participants VALUES ('e1', 'P1', 'principal', '')").run();
    db.prepare("INSERT INTO branches VALUES ('b1', 'miller', 'north', 'North Millers', '[]', '', 'From Northfield', ?)").run(
      JSON.stringify({ rel: 'side', place: 'Northfield', misto: 'OldPlace', region: 'North Region', kraj: 'OldRegion', relation: 'Brother of founder', souvislost: 'Old relation' }),
    );
  });
  process.env.GENEALOGY_MEDIA_ROOT = dir;
  t.after(() => {
    if (prevRoot === undefined) delete process.env.GENEALOGY_MEDIA_ROOT;
    else process.env.GENEALOGY_MEDIA_ROOT = prevRoot;
  });

  // Branches: place/region/relation/rel:'side' with English precedence
  const line = getLineagePageData('miller', file);
  const br = line.branches.find((b) => b.slug === 'north');
  assert.equal(br.rel, 'side');
  assert.equal(br.place, 'Northfield');
  assert.equal(br.region, 'North Region');

  const branchPage = getBranchPageData('miller', 'north', file);
  assert.equal(branchPage.rel, 'side');
  assert.equal(branchPage.souvislost, 'Brother of founder');

  const branchDetail = getBranchDetail('miller', 'north', file);
  assert.equal(branchDetail.branch.souvislost, 'Brother of founder');

  // Maps & pictures: caption/house with precedence over popis/dum
  const addrPage = getAddressPage('a_muni', file);
  assert.equal(addrPage.address.village_map.caption, 'Cadastre 1838');
  assert.equal(addrPage.address.village_map.popis, 'Cadastre 1838');
  assert.equal(addrPage.address.village_map.house, 'House #12');
  assert.equal(addrPage.address.village_map.dum, 'House #12');
  assert.equal(addrPage.address.images[0].caption, 'Front view');
  assert.equal(addrPage.address.images[0].popis, 'Front view');

  const placePage = getPlacePage('pl_north', file);
  assert.equal(placePage.place.maps[0].caption, 'Cadastre 1838');
  assert.equal(placePage.place.maps[0].popis, 'Cadastre 1838');
  // Address precision: 'municipality' is NOT counted as located; exact/cadastre/approximate/address ARE located (4 of 5)
  assert.equal(placePage.place.located, 4);

  const familyMap = getFamilyMapPayload(false, file);
  assert.equal(familyMap.places[0].maps[0].popis, 'Cadastre 1838');

  const lineageMaps = getLineageHistoricalMaps(8, file);
  assert.equal(lineageMaps[0].popis, 'Cadastre 1838');
  assert.equal(lineageMaps[0].dum, 'House #12');

  // Null and empty captions/house fields never turn into "null" and fall back consistently
  const nullMap = readMapItem({ img: 'm0', popis: null, dum: null });
  assert.equal(nullMap.caption, undefined);
  assert.equal(nullMap.popis, undefined);
  assert.equal(nullMap.house, undefined);
  assert.equal(nullMap.dum, undefined);
  const emptyEnMap = readMapItem({ img: 'm1', caption: '', popis: 'Czech caption', house: '', dum: 'House 5' });
  assert.equal(emptyEnMap.caption, 'Czech caption');
  assert.equal(emptyEnMap.popis, 'Czech caption');
  assert.equal(emptyEnMap.house, 'House 5');
  assert.equal(emptyEnMap.dum, 'House 5');
  const nullPic = readPictureItem({ img: 'p0', popis: null });
  assert.equal(nullPic.caption, undefined);
  assert.equal(nullPic.popis, undefined);
  const emptyEnPic = readPictureItem({ img: 'p1', caption: '', popis: 'Old photo' });
  assert.equal(emptyEnPic.caption, 'Old photo');
  assert.equal(emptyEnPic.popis, 'Old photo');
  // Empty Czech dum stays '' to suppress hint via ??, and numeric dum/popis convert to text
  const emptyDumMap = readMapItem({ img: 'm2', dum: '' });
  assert.equal(emptyDumMap.house, '');
  assert.equal(emptyDumMap.dum, '');
  const numericMap = readMapItem({ img: 'm3', popis: 1838, dum: 12 });
  assert.equal(numericMap.caption, '1838');
  assert.equal(numericMap.house, '12');
  assert.equal(numericMap.dum, '12');

  // Address precision helpers cover all English and Czech values
  assert.equal(normalizeAddressPrecision('municipality'), 'obec');
  assert.equal(normalizeAddressPrecision('address'), 'adresa');
  assert.equal(normalizeAddressPrecision('approximate'), 'priblizne');
  assert.equal(normalizeAddressPrecision('exact'), 'presne');
  assert.equal(normalizeAddressPrecision('cadastre'), 'katastr');
  assert.equal(isVillageOnlyPrecision('municipality'), true);
  assert.equal(isVillageOnlyPrecision('obec'), true);
  assert.equal(isVillageOnlyPrecision('exact'), false);
  assert.equal(isApproximatePrecision('approximate'), true);
  assert.equal(isApproximatePrecision('address'), true);
  assert.equal(isApproximatePrecision('priblizne'), true);
  assert.equal(isApproximatePrecision('adresa'), true);
  assert.equal(isApproximatePrecision('exact'), false);
  assert.equal(isVerifiedPrecision('exact'), true);
  assert.equal(isVerifiedPrecision('cadastre'), true);
  assert.equal(isVerifiedPrecision('ruian'), true);
  assert.equal(isVerifiedPrecision('presne'), true);
  assert.equal(isVerifiedPrecision('katastr'), true);
  assert.equal(isVerifiedPrecision('approximate'), false);
});
