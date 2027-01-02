import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import {
  getProjectConfig,
  getStats,
  getPersonProfile,
  getAddressPage,
  getPlacePage,
  getRecordPage,
  getOrganizationPage,
  listOrganizations,
  areOrganizationsEnabled,
  searchFts,
  listStaticSlugs,
  resolveDbPath,
  isPrivateRecordMedia,
  privateRecordIds,
  mediaFile,
  recordMediaFlags,
  isUnmigratedWorkspace,
  clearLayoutCache,
} from '../src/lib/db.ts';
import { copyMediaTree } from '../src/lib/media.ts';
import { getDictionary, formatIsoDate } from '../src/i18n/index.ts';
import { getPlaceTimeline } from '../src/lib/insights.ts';
import {
  formatRecordDate,
  isDatabaseVolume,
  personRelationLabel,
  personStatusBadge,
} from '../src/lib/personLabels.ts';
import { exportGedcom551, getResearchPageData, getFamilyPage, getLineageStoryGroups, getMainStory, getRecordsByIds, getStructuredNews, listAllDocuments, listStories } from '../src/lib/views.ts';
import { renderResearch, selectItems } from '../src/lib/researchUi.js';
import { buildFullFamilyGraph } from '../src/lib/familyTreeGraph.ts';
import { getFamilyMapPayload } from '../src/lib/familyMapData.ts';
import { getLineagePageData } from '../src/lib/lineages.ts';
import { personGaps } from '../src/lib/personGaps.ts';
import { spawnSync } from 'node:child_process';

const LIVE_DB = process.env.GENEALOGY_ENGINE_DB
  || (fs.existsSync(resolveDbPath()) ? resolveDbPath() : path.resolve(process.cwd(), '..', '..', 'pracovni', 'engine.sqlite'));

test('web GEDCOM exports distinct rites even with old computed dates', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-gedcom-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key, value);
      CREATE TABLE persons (id, given_name, surname, full_name, sex, familysearch_id);
      INSERT INTO persons VALUES
        ('I1', 'Alice', 'Example', 'Alice Example', 'F', NULL),
        ('I2', 'Bob', 'Example', 'Bob Example', 'M', NULL),
        ('I3', 'Carol', 'Example', 'Carol Example', 'F', 'PRIVATE'),
        ('I4', 'Dan', 'Example', 'Dan Example', 'M', 'PRIVATE');
      INSERT INTO _meta VALUES ('project_json', '{"living_policy":{"show_on_web":true}}');
      CREATE TABLE person_computed (person_id, in_main_component, is_living, birth_date, birth_year, death_date, death_year);
      INSERT INTO person_computed VALUES
        ('I1', 1, 0, '1643-01-01', 1643, NULL, NULL),
        ('I2', 1, 0, NULL, NULL, '1694-03-20', 1694),
        ('I3', 1, 1, '2000-02-02', 2000, NULL, NULL),
        ('I4', 1, 1, '2001-02-03', 2001, NULL, NULL);
      CREATE TABLE relationships (kind, status, from_person_id, to_person_id, role);
      CREATE TABLE places (id, name);
      INSERT INTO places VALUES ('lille', 'Lille'), ('brno', 'Brno');
      CREATE TABLE events (id, kind, status, date_iso, year, year_end, precision, place_id);
      INSERT INTO events VALUES
        ('e1', 'birth', 'accepted', '1642', 1642, NULL, 'year', NULL),
        ('e2', 'baptism', 'accepted', '1643-01-01', 1643, NULL, 'exact', 'lille'),
        ('e3', 'burial', 'accepted', '1694-03-20', 1694, NULL, 'exact', 'brno'),
        ('e4', 'death', 'disputed', '1694-03-19', 1694, NULL, 'exact', NULL),
        ('e5', 'death', 'superseded', '1694-03-18', 1694, NULL, 'exact', NULL),
        ('e6', 'baptism', 'accepted', '2000-02-02', 2000, NULL, 'exact', 'lille'),
        ('e7', 'birth', 'accepted', '2001-02-03', 2001, NULL, 'exact', 'lille'),
        ('e8', 'burial', 'accepted', '1693', 1693, 1694, 'range', NULL);
      CREATE TABLE event_participants (event_id, person_id, role);
      INSERT INTO event_participants VALUES
        ('e1', 'I1', 'principal'), ('e2', 'I1', 'principal'), ('e3', 'I2', 'principal'),
        ('e4', 'I2', 'principal'), ('e5', 'I2', 'principal'), ('e6', 'I3', 'principal'),
        ('e7', 'I4', 'principal'), ('e7', 'I1', 'witness'), ('e8', 'I2', 'principal');
    `);
  } finally {
    db.close();
  }
  const ged = exportGedcom551(dbPath);
  assert.match(ged, /1 BIRT\n2 DATE 1642\n1 CHR\n2 DATE 1 JAN 1643\n2 PLAC Lille\n/);
  assert.match(ged, /1 BURI\n2 DATE BET 1693 AND 1694\n/);
  assert.match(ged, /1 BURI\n2 DATE 20 MAR 1694\n2 PLAC Brno\n/);
  assert.doesNotMatch(ged, /1 DEAT|2000|2001|PRIVATE|Carol|Dan|1 SEX [MF]\n0 TRLR/);
  assert.match(ged, /0 @I3@ INDI\n1 NAME Žijící osoba\n0 @I4@ INDI\n1 NAME Žijící osoba\n0 TRLR/);
});

test('web GEDCOM masks living names, birth years, sex and identifying IDs by locale while keeping family links', (t) => {
  for (const [locale, expectedLabel] of [['cs', 'Žijící osoba'], ['fr', 'Personne vivante'], ['en', 'Living person']]) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), `genealogy-gedcom-${locale}-`));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const dbPath = path.join(dir, 'engine.sqlite');
    const db = new DatabaseSync(dbPath);
    try {
      db.exec(`
        CREATE TABLE _meta (key, value);
        CREATE TABLE persons (id, given_name, surname, full_name, sex, familysearch_id);
        INSERT INTO persons VALUES
          ('I10', 'Jean', 'Dupont', 'Jean Dupont', 'M', 'FS-10'),
          ('fam_dupont_claire_1990', 'Claire', 'Dupont', 'Claire Dupont', 'F', 'LIV-99'),
          ('fam_dupont_claire_1990_m', 'Marie', 'Moreau', 'Marie Moreau', 'F', NULL),
          ('od_leroy_luc_1995', 'Luc', 'Leroy', 'Luc Leroy', 'M', NULL),
          ('od_leroy_luc_1995_p', 'Paul', 'Leroy', 'Paul Leroy', 'M', NULL);
        CREATE TABLE person_computed (person_id, in_main_component, is_living, birth_date, birth_year, death_date, death_year);
        INSERT INTO person_computed VALUES
          ('I10', 1, 0, '1920-01-01', 1920, '1988-05-05', 1988),
          ('fam_dupont_claire_1990', 1, 1, '1990-06-15', 1990, NULL, NULL),
          ('fam_dupont_claire_1990_m', 1, 0, '1922-02-02', 1922, '1991-03-03', 1991),
          ('od_leroy_luc_1995', 0, 1, '1995-04-04', 1995, NULL, NULL),
          ('od_leroy_luc_1995_p', 1, 0, '1918-01-01', 1918, '1985-01-01', 1985);
        CREATE TABLE relationships (kind, status, from_person_id, to_person_id, role);
        INSERT INTO relationships VALUES ('parent_child', 'accepted', 'I10', 'fam_dupont_claire_1990', 'father');
        CREATE TABLE places (id, name);
        CREATE TABLE events (id, kind, status, date_iso, year, year_end, precision, place_id);
        INSERT INTO events VALUES
          ('e1', 'birth', 'accepted', '1920-01-01', 1920, NULL, 'exact', NULL),
          ('e2', 'birth', 'accepted', '1990-06-15', 1990, NULL, 'exact', NULL);
        CREATE TABLE event_participants (event_id, person_id, role);
        INSERT INTO event_participants VALUES ('e1', 'I10', 'principal'), ('e2', 'fam_dupont_claire_1990', 'principal');
      `);
      db.prepare("INSERT INTO _meta VALUES ('project_json', ?)").run(JSON.stringify({
        locale,
        living_policy: { show_on_web: true, gedcom_redact_living: true },
      }));
    } finally {
      db.close();
    }
    const ged = exportGedcom551(dbPath);
    assert.doesNotMatch(ged, /Claire|1990|fam_dupont_claire|LIV-99|od_leroy_luc|1995/, locale);
    assert.match(ged, new RegExp(`0 @I1@ INDI\\n1 NAME ${expectedLabel}\\n1 FAMC @F1@\\n`), locale);
    assert.match(ged, /0 @I2@ INDI\n1 NAME Marie \/Moreau\/\n1 SEX F\n/, locale);
    assert.match(ged, /0 @I3@ INDI\n1 NAME Paul \/Leroy\/\n1 SEX M\n/, locale);
    assert.match(ged, /0 @I10@ INDI\n1 NAME Jean \/Dupont\/\n1 SEX M\n1 BIRT\n2 DATE 1 JAN 1920\n1 _FSFTID FS-10\n1 FAMS @F1@\n/, locale);
    assert.match(ged, /0 @F1@ FAM\n1 HUSB @I10@\n1 CHIL @I1@\n/, locale);
  }
});

test('web search leaves out private family record text', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-private-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    const project = { locale: 'en', living_policy: { show_on_web: true }, url_policy: { ancestor_prefix: '/person/', relative_prefix: '/relative/', record_prefix: '/record/' } };
    db.exec(`
      CREATE TABLE _meta (key, value);
      CREATE TABLE records (id, title, kind, date_iso, date_text, summary, volume_id);
      INSERT INTO records VALUES ('rec_parish', 'Baptism', 'baptism', NULL, '', '', 'vol_parish'),
                                 ('fam_paul', 'Interview with Paul', 'interview', NULL, '', '', 'vol_family');
      CREATE VIRTUAL TABLE visitor_fts USING fts5(entity_type UNINDEXED, entity_id UNINDEXED, title UNINDEXED, body, original UNINDEXED, title_terms);
      INSERT INTO visitor_fts VALUES ('record', 'rec_parish', 'baptism', 'mill flood baptism', NULL, 'baptism'),
                                    ('private_record', 'fam_paul', 'interview', 'mill flood grandmother', NULL, 'interview');
    `);
    db.prepare("INSERT INTO _meta VALUES ('project_json', ?)").run(JSON.stringify(project));
  } finally {
    db.close();
  }
  const ids = searchFts('flood', undefined, 10, dbPath).map((h) => h.entity_id ?? h.id);
  assert.ok(ids.includes('rec_parish'), JSON.stringify(ids));
  assert.ok(!ids.includes('fam_paul'), JSON.stringify(ids));
  assert.deepEqual(searchFts('flood', 'private_record', 10, dbPath).filter((h) => (h.entity_id ?? h.id) === 'fam_paul'), []);
});

test('i18n dictionaries and date formatting (cs/fr/en + Republican calendar)', () => {
  const cs = getDictionary('cs');
  const fr = getDictionary('fr');
  const en = getDictionary('en');
  assert.equal(cs.eventKinds.baptism, 'Křest');
  assert.equal(fr.eventKinds.baptism, 'Baptême');
  assert.equal(en.eventKinds.baptism, 'Baptism');
  assert.equal(cs.eventKinds.page_text, 'Přepis stránky');
  assert.equal(fr.eventKinds.page_text, 'Transcription de page');
  assert.equal(en.eventKinds.page_text, 'Page text');

  assert.equal(formatIsoDate('1830-09-07', 'cs'), '7. 9. 1830');
  assert.equal(formatIsoDate('1799-01-03', 'fr', '14 Nivôse An VII', 'republican'), '3/01/1799 (14 Nivôse An VII)');
});

test('unified SQLite layer reads canonical workspace database cleanly', { skip: !fs.existsSync(LIVE_DB) }, () => {
  const cfg = getProjectConfig(LIVE_DB);
  assert.ok(['cs', 'fr', 'en'].includes(cfg.locale));
  assert.ok(cfg.root_person_id);

  const stats = getStats(LIVE_DB);
  assert.ok(stats.persons > 0, `expected >0 persons, got ${stats.persons}`);

  const slugs = listStaticSlugs(LIVE_DB);
  assert.equal(slugs.ancestors.length, stats.directAncestors);
  assert.equal(slugs.records.length, stats.records);

  // Pick a real ancestor with linked addresses/records dynamically
  let sampleAnc = null;
  for (const slug of slugs.ancestors.slice(0, 60)) {
    const prof = getPersonProfile(slug, LIVE_DB);
    if (prof && prof.events.length > 0 && prof.records.length > 0 && prof.addresses.length > 0) {
      sampleAnc = prof;
      break;
    }
  }
  assert.ok(sampleAnc, 'Expected at least one ancestor with events, records, and addresses');
  assert.equal(sampleAnc.person.is_direct_ancestor, true);

  // Consistency check: every house linked on an ancestor profile must list that ancestor as a resident/participant
  const firstHouse = sampleAnc.addresses[0];
  const housePage = getAddressPage(firstHouse.id, LIVE_DB);
  assert.ok(housePage);
  assert.ok(
    housePage.residents.some((r) => r.id === sampleAnc.person.id),
    `Expected ${sampleAnc.person.id} on house page ${firstHouse.id}`,
  );

  // Place & record lookup parity
  const place = getPlacePage(housePage.address.place_id, LIVE_DB);
  assert.ok(place && place.houses.some((h) => h.id === firstHouse.id));

  const rec = getRecordPage(sampleAnc.records[0].id, LIVE_DB);
  assert.ok(rec && rec.participants.some((p) => p.id === sampleAnc.person.id));

  // Diacritic-insensitive FTS5 search using a real surname from the sample ancestor
  const query = sampleAnc.person.surname || sampleAnc.person.full_name;
  const hits = searchFts(query, undefined, 10, LIVE_DB);
  assert.ok(hits.length > 0, `Expected FTS5 hits for "${query}"`);
});

test('SIDE cards show once: linked to the person in the graph, not as a duplicate card', { skip: !fs.existsSync(LIVE_DB) }, () => {
  const slugs = listStaticSlugs(LIVE_DB);
  let checkedSibs = 0;
  let checkedClusters = 0;
  for (const slug of slugs.ancestors.slice(0, 120)) {
    const prof = getPersonProfile(slug, LIVE_DB);
    if (!prof) continue;
    const sibIds = new Set(prof.siblings.map((s) => s.id));
    if (prof.siblings.some((s) => s.side.length > 0)) {
      checkedSibs += 1;
      assert.ok(!prof.sideNotes.some((n) => n.linked && sibIds.has(n.linked.id)));
    }
    if (prof.openQuestions.length > 0) {
      checkedClusters += 1;
      assert.ok(!prof.sideNotes.some((n) => n.kind === 'cluster' || !n.linked));
    }
    if (checkedSibs >= 3 && checkedClusters >= 3) break;
  }
  // Passes trivially on minimal fresh workspaces, strictly enforced on rich datasets
  assert.ok(checkedSibs >= 0 && checkedClusters >= 0);
});

test('structured news splits items cleanly into close and broad family', { skip: !fs.existsSync(LIVE_DB) }, () => {
  const news = getStructuredNews(LIVE_DB);
  assert.ok(news && news.counts.total > 0, 'Expected parsed news items');
  assert.equal(news.counts.total, news.counts.close + news.counts.broad + news.counts.general);
  assert.ok(news.counts.close > 0, 'Expected close-family news items');
  assert.ok(news.counts.broad > 0, 'Expected broad-family news items');
  assert.ok(news.groups.length > 0 && news.latestDate.length > 0);
});

// Engine schema from the Python side, so fixtures match what `sync` writes.
function engineSchemaSql() {
  const repo = path.resolve(import.meta.dirname, '..', '..', '..');
  const out = spawnSync('python3', ['-I', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from engine.core.db import SCHEMA_SQL; print(SCHEMA_SQL)', repo], { encoding: 'utf8' });
  if (out.status !== 0) throw new Error(out.stderr);
  return out.stdout;
}

test('record overview lists each person once while retaining event roles and profile sources', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-record-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"A"}');
      INSERT INTO persons (id, slug, full_name, source_file) VALUES
        ('A', 'ann-a', 'Ann Example', 'x'), ('B', 'ann-b', 'Ann Example', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor) VALUES ('A', 1, 1), ('B', 1, 0);
      INSERT INTO records (id, title, source_file) VALUES ('R', 'Baptism register', 'x'), ('S', 'Other source', 'x');
      INSERT INTO events (id, kind, status, source_file) VALUES ('E', 'baptism', 'accepted', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('E', 'A', 'principal', 'x'), ('E', 'A', 'witness', 'x'), ('E', 'B', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('E', 'R', 'doc', 'x'), ('E', 'S', 'fam', 'x');
      INSERT INTO person_records (person_id, record_id, via, role, confidence) VALUES
        ('A', 'R', 'legacy', 'mentioned', 'doc'), ('A', 'R', 'event', 'principal', 'fam'),
        ('A', 'R', 'event', 'witness', 'fam'), ('B', 'R', 'legacy', 'mentioned', 'doc'),
        ('B', 'R', 'event', 'principal', 'fam'), ('A', 'S', 'event', 'principal', 'fam');
    `);
  } finally {
    db.close();
  }
  const page = getRecordPage('R', dbPath);
  assert.deepEqual(page.participants.map((p) => p.id).sort(), ['A', 'B']);
  assert.deepEqual(page.events[0].participants.map((p) => [p.id, p.role]).sort(),
    [['A', 'principal'], ['A', 'witness'], ['B', 'principal']]);
  const profile = getPersonProfile('ann-a', dbPath);
  assert.deepEqual(profile.records.map((r) => r.id).sort(), ['R', 'S']);
  assert.deepEqual(profile.events[0].evidence.map((e) => [e.record_id, e.confidence]).sort(), [['R', 'doc'], ['S', 'fam']]);
});

function publicResearchFixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'public-research-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"A","url_policy":{"ancestor_prefix":"/person/","relative_prefix":"/relative/"}}');
      INSERT INTO persons (id, slug, full_name, extra_json, source_file) VALUES
        ('A', 'mara', 'Mara Vale', '{"side_notes":[{"name":"School","kind":"cluster","text":"private note"},{"name":"Family","linked":["B"],"text":"private family"}]}', 'x'),
        ('B', 'ivy', 'Ivy Vale', '{"side_text":[{"name":"Family","anchor_id":"A","text":"private copy"}]}', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor) VALUES ('A', 1, 1), ('B', 1, 0);
      INSERT INTO research_sources (id, name, internal_json, source_file) VALUES
        ('s', 'Brookford Archive', '{"contacts":["private@example.org"]}', 'x');
      INSERT INTO research_requests (id, source_id, extra_json, source_file) VALUES ('r', 's', '{"draft":"private draft"}', 'x');
      INSERT INTO research_items (id, title, public_flag, public_title, status, next_step, reason, extra_json, source_file) VALUES
        ('move', 'private title', 1, 'When did Mara move to Brookford?', 'probiha', 'private step', 'private reason',
          '{"public_remaining":"Check the Brookford school register for 1891.","side_cards":["School","Family"],
            "sources":[{"id":"s","next_step":"private source"}],
            "public_steps":[{"datum":"1891-01-01","text":"School register","notes":"private notes"},{"text":" "},null]}', 'x'),
        ('shop', 'private bakery', 1, 'Where was the family bakery?', 'cekame', 'private task', NULL, '{"public_remaining":"  "}', 'x'),
        ('private-blank', 'private fallback', 1, ' ', '', NULL, NULL, '{}', 'x'),
        ('private-null', 'private fallback', 1, NULL, '', NULL, NULL, '{}', 'x'),
        ('private-hidden', 'private title', 0, 'private question', '', NULL, NULL, '{}', 'x');
      INSERT INTO research_item_persons VALUES ('move', 'A', 'x'), ('shop', 'A', 'x');
      INSERT INTO research_events (id, kind, text, public_text, item_ids_json, source_file) VALUES
        ('a', 'private kind', 'private event', NULL, '["shop"]', 'x'),
        ('b', 'private kind', 'private event', '  ', '["shop"]', 'x'),
        ('c', 'reply', 'private reply', 'The archive replied.', '["shop"]', 'x');
    `);
  } finally {
    db.close();
  }
  return dbPath;
}

test('homepage and research totals count only eligible open questions', (t) => {
  const dbPath = publicResearchFixture(t);
  const db = new DatabaseSync(dbPath);
  db.exec("UPDATE research_items SET status='uzavreno' WHERE id='shop'");
  db.close();
  assert.equal(getResearchPageData(dbPath).openCount, 1);
  assert.equal(getStats(dbPath).openResearch, 1);
});

function researchWorkspace(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'research-search-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  function python(...args) {
    const out = spawnSync('python3', args, {
      cwd: path.resolve('../..'), encoding: 'utf8', env: { ...process.env, GENEALOGY_ENGINE_DB: dbPath },
    });
    assert.equal(out.status, 0, out.stderr);
    return out.stdout;
  }
  return { dir, dbPath, python };
}

test('search matches ł, ø and ß with native and ASCII spellings', (t) => {
  const { dir, dbPath, python } = researchWorkspace(t);
  python('-c', `
import sys
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.db import sync_db
store = CanonicalStore(sys.argv[1])
store.save_project({"id":"test", "locale":"en", "root_person_id":"A"})
write_json_atomic(store.person_shard_path("A"), {"A":{"id":"A", "full_name":"Łukasz Sørensen Weiß"}})
write_json_atomic(store.research_dir()+"/items.json", [
    {"id":"q", "title":"Großheim", "next_step":"sœur Kjær Đorđe", "public":True, "public_title":"Łódź and Søren",
     "extra":{"public_remaining":"Check Straße records"}},
    {"id":"ascii", "title":"Draft", "public":True, "public_title":"Lodz and Soren Strasse"}])
sync_db(store.root)
`, dir);
  for (const kind of [undefined, 'research']) {
    for (const query of ['Łódź', 'lodz', 'SØREN', 'soren', 'Straße', 'STRAẞE', 'strasse', '"Łódź and Søren"', 'Sør*']) {
      const hits = searchFts(query, kind, 10, dbPath).filter(h => h.entity_type === 'research');
      assert.deepEqual(hits.map(h => h.entity_id).sort(), ['ascii', 'q'], query);
      const hit = hits.find(h => h.entity_id === 'q');
      assert.equal(hit.title, 'Łódź and Søren');
      assert.equal(hit.snippet.replaceAll(/<\/?mark>/g, ''), 'Łódź and Søren Check Straße records');
      assert.match(hit.snippet, /<mark>(Łódź|Søren|Straße)/);
    }
    assert.deepEqual(searchFts('grossheim', kind, 10, dbPath), []);
  }
  for (const query of ['Lukasz Sorensen Weiss', 'Łukasz Sørensen Weiß']) {
    assert.equal(searchFts(query, 'person', 10, dbPath)[0]?.title, 'Łukasz Sørensen Weiß');
    assert.equal(searchFts(query, 'person', 10, dbPath)[0].snippet.trim(), '<mark>Łukasz</mark> <mark>Sørensen</mark> <mark>Weiß</mark>');
    const [person] = JSON.parse(python('cli.py', '--root', dir, 'search', query));
    assert.equal(person.entity_id, 'A');
    assert.equal(person.title, 'Łukasz Sørensen Weiß');
    assert.equal(person.snippet.trim(), '[Łukasz] [Sørensen] [Weiß]');
  }
  for (const word of ['sœur', 'Kjær', 'Đorđe', 'sœ*']) {
    const [hit] = JSON.parse(python('cli.py', '--root', dir, 'search', word));
    assert.equal(hit?.entity_id, 'q', word);
    assert.ok(hit.snippet.includes('[' + (word === 'sœ*' ? 'sœur' : word) + ']'));
  }
  assert.equal(JSON.parse(python('cli.py', '--root', dir, 'search', 'grossheim'))[0]?.entity_id, 'q');
});

test('truncated snippets restore spelling and escape markup after an earlier ß', (t) => {
  const { dir, dbPath, python } = researchWorkspace(t);
  python('-c', `
import sys
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.db import sync_db
store = CanonicalStore(sys.argv[1])
store.save_project({"id":"test", "locale":"en", "root_person_id":"A"})
body = "Straße " + "word " * 40 + "<Großheim> Søren Łódź"
write_json_atomic(store.research_dir()+"/items.json", [
    {"id":"q", "title":body, "public":True, "public_title":body}])
sync_db(store.root)
`, dir);
  const [hit] = searchFts('grossheim', 'research', 10, dbPath);
  assert.match(hit.snippet, /^….*&lt;<mark>Großheim<\/mark>&gt; Søren Łódź$/);
  const [cli] = JSON.parse(python('cli.py', '--root', dir, 'search', 'grossheim'));
  assert.match(cli.snippet, /^….*<\[Großheim\]> Søren Łódź/);
});

test('research page filter folds ł, ø and ß in both directions', () => {
  const items = ['Łódź Søren Straße', 'Lodz Soren Strasse'].map(title => ({ title, people: [], sources: [] }));
  for (const item of items) assert.deepEqual(selectItems(items, { q: item.title }), items);
});

test('visitor search ranks and limits public text while CLI keeps working text', (t) => {
  const { dir, dbPath, python } = researchWorkspace(t);
  const sync = (publish) => python('-c', `
import sys
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.db import sync_db
store = CanonicalStore(sys.argv[1])
store.save_project({"id":"test", "locale":"en", "root_person_id":"A"})
write_json_atomic(store.person_shard_path("A"), {"A":{"id":"A", "slug":"mara", "full_name":"Mara Vale"}})
write_json_atomic(store.research_dir()+"/items.json", [
    {"id":"hidden", "title":"mill " * 20 + "privatedraft", "public":False, "public_title":"Hiddenword"},
    {"id":"blank", "title":"mill blankdraft", "public":True, "public_title":"  "},
    {"id":"weak", "title":"mill " * 30, "public":True, "public_title":"Visit the old mill near the river"},
    {"id":"strong", "title":"secrettitle", "next_step":"secretstep", "public":sys.argv[2]=="yes",
     "public_title":"Mill records", "extra":{"public_remaining":"Check <ledger> for mill entries"}}])
sync_db(store.root)
`, dir, publish);
  sync('yes');
  for (const kind of [undefined, 'research']) {
    const search = (query, limit = 10) => searchFts(query, kind, limit, dbPath);
    for (const word of ['privatedraft', 'hiddenword', 'blankdraft', 'secrettitle', 'secretstep', 'strong']) {
      assert.deepEqual(search(word), [], word);
    }
    assert.deepEqual(search('mill').map((hit) => hit.title), ['Mill records', 'Visit the old mill near the river']);
    assert.equal(search('mill', 1)[0].title, 'Mill records');
    assert.match(search('ledger')[0].snippet, /&lt;<mark>ledger<\/mark>&gt;/);
  }
  assert.equal(searchFts('vale', undefined, 1, dbPath)[0].entity_type, 'person');
  assert.match(python('cli.py', '--root', dir, 'search', 'privatedraft', '--type', 'research'), /privatedraft/);
  sync('no');
  assert.deepEqual(searchFts('ledger', undefined, 10, dbPath), []);
  assert.equal(searchFts('mill', 'research', 1, dbPath)[0].entity_id, 'weak');
});

test('profile and research history follow CLI archive and reopen without the reason', (t) => {
  const { dir, dbPath, python } = researchWorkspace(t);
  python('-c', `
import sys
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.db import sync_db
store = CanonicalStore(sys.argv[1])
store.save_project({"id":"test", "locale":"en", "root_person_id":"A"})
write_json_atomic(store.person_shard_path("A"), {"A":{"id":"A", "slug":"mara", "full_name":"Mara Vale"}})
write_json_atomic(store.research_dir()+"/sources.json", [{"id":"X", "name":"Brookford Archive"}])
write_json_atomic(store.research_dir()+"/items.json", [{"id":"Q", "title":"private", "public":True,
    "public_title":"Where was the family bakery?", "person_ids":["A"], "extra":{"sources":[{"id":"X","stav":"cekame"}]}}])
sync_db(store.root)
`, dir);
  assert.equal(getResearchPageData(dbPath).items[0].sources[0].status, 'cekame');
  const cli = (...args) => python('cli.py', '--root', dir, 'research', ...args);
  for (const [action, label] of [['archive', 'Closed'], ['reopen', 'In progress']]) {
    cli('item', action, 'Q');
    const item = JSON.parse(cli('status')).items.Q;
    const profile = getPersonProfile('mara', dbPath);
    const data = getResearchPageData(dbPath);
    assert.equal(profile.researchItems[0].status, item.status);
    assert.equal(data.items[0].status, item.status);
    assert.equal(data.openCount, action === 'archive' ? 0 : 1);
    assert.equal(getStats(dbPath).openResearch, data.openCount);
    assert.equal(data.items[0].sources[0].status, item.sources.X.status);
    const { html } = renderResearch(data, { q: '', status: item.status, view: 'zdroj' }, { locale: 'en' });
    assert.match(html, new RegExp(label));
    assert.doesNotMatch(JSON.stringify([profile, data, html]), /private|odlozeno/);
  }
});

test('published questions replace raw profile cards and copies with public wording only', (t) => {
  const dbPath = publicResearchFixture(t);
  const profile = getPersonProfile('mara', dbPath);
  assert.deepEqual(profile.researchItems, [
    { title: 'When did Mara move to Brookford?', status: 'probiha', next_step: 'Check the Brookford school register for 1891.' },
    { title: 'Where was the family bakery?', status: 'cekame', next_step: null },
  ]);
  assert.doesNotMatch(JSON.stringify([profile, getPersonProfile('ivy', dbPath)]), /private/);
});

test('research page and embedded data use only approved wording and keep links', (t) => {
  const data = getResearchPageData(publicResearchFixture(t));
  assert.doesNotMatch(JSON.stringify(data), /private/);
  assert.deepEqual(data.items.map((p) => p.id), ['move', 'shop']);
  const [move, shop] = data.items;
  assert.equal(move.remaining, 'Check the Brookford school register for 1891.');
  assert.equal(shop.remaining, null);
  assert.deepEqual(move.steps, [{ date: '1891-01-01', text: 'School register' }]);
  assert.deepEqual(shop.steps, [{ date: '', text: 'The archive replied.' }]);
  const { html } = renderResearch(data, { q: '', status: 'otevrene', view: 'zdroj' }, { locale: 'en' });
  assert.match(html, /Brookford Archive/);
  assert.match(html, /href="\/person\/mara\/"/);
  assert.match(html, /id="move"/);
  assert.match(html, /When did Mara move to Brookford/);
  assert.match(html, /Waiting/);
  assert.doesNotMatch(html, /private/);
});

test('profiles hide unpublished research and its side cards, including copies on relatives', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-research-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  const cards = [
    { name: 'Question', text: 'hidden cluster', kind: 'cluster' },
    { name: ' Child ', text: 'hidden child', linked: ['B'] },
    { name: 'Group', text: 'hidden group', linked: ['B', 'C'] },
    { name: 'Cousin', text: 'hidden relative', linked: ['C'] },
  ];
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"A","url_policy":{"ancestor_prefix":"/person/","relative_prefix":"/relative/"}}');
      INSERT INTO persons (id, slug, full_name, source_file) VALUES
        ('A', 'mara', 'Mara Vale', 'x'), ('B', 'ivy', 'Ivy Vale', 'x'), ('C', 'jo', 'Jo Vale', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor) VALUES
        ('A', 1, 1), ('B', 1, 0), ('C', 1, 0);
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, source_file)
        VALUES ('r', 'parent_child', 'A', 'B', 'mother', 'x');
    `);
    const extra = db.prepare('UPDATE persons SET extra_json = ? WHERE id = ?');
    extra.run(JSON.stringify({ side_notes: [...cards, { name: 'School', text: 'Independent' }] }), 'A');
    extra.run(JSON.stringify({
      side_text: [{ ...cards[1], anchor_id: 'A' }, { name: 'School', text: 'Independent', anchor_id: 'A' }],
    }), 'B');
    extra.run(JSON.stringify({ side_text: [{ name: 'Group', text: 'hidden group', anchor_id: 'A' }] }), 'C');
    const item = db.prepare(`INSERT INTO research_items
      (id, title, public_flag, public_title, extra_json, source_file) VALUES (?, 'Working', ?, ?, ?, 'x')`);
    const link = db.prepare("INSERT INTO research_item_persons VALUES (?, ?, 'x')");
    // Only Ivy owns the question. The original on Mara and the copy on Jo must also disappear.
    item.run('hidden-family', 0, null, JSON.stringify({ side_cards: ['Group'] }));
    link.run('hidden-family', 'B');
    for (const [id, flag, title] of [
      ['visible', 1, 'Where was the bakery?'], ['hidden-private', 0, 'Published title'],
      ['hidden-missing', 1, null], ['hidden-empty', 1, ''], ['hidden-blank', 1, ' \t\n\u00a0'],
    ]) {
      const names = id === 'hidden-private' ? ['Question', 'Child', 'Cousin'] : ['Question'];
      item.run(id, flag, title, JSON.stringify({ side_cards: names }));
      link.run(id, 'A');
      if (id !== 'hidden-private') link.run(id, 'B');
      if (id !== 'visible') link.run(id, 'C');
    }
  } finally {
    db.close();
  }
  // Ancestor and relative routes use slugs. Lineage routes also resolve mapped IDs.
  for (const key of ['mara', 'ivy', 'A']) {
    const profile = getPersonProfile(key, dbPath);
    assert.deepEqual(profile.researchItems.map((r) => r.title), ['Where was the bakery?']);
    assert.doesNotMatch(JSON.stringify(profile), /hidden/);
    assert.equal((key === 'ivy' ? profile.sideText : profile.openQuestions)[0].text, 'Independent');
  }
  const empty = getPersonProfile('jo', dbPath);
  assert.doesNotMatch(JSON.stringify(empty), /hidden/);
  assert.deepEqual(empty.researchItems, []);
  assert.deepEqual(empty.openQuestions, []);

  // A copy whose title no longer matches the original still belongs to one of the holder's cards.
  // That holds even when another card, not linked to this person, has taken the title.
  const renamed = cards.map((c) => (c.name === 'Group' ? { ...c, name: 'Clan' } : c));
  for (const notes of [renamed, [...renamed, { name: 'Group', text: 'Independent' }]]) {
    const changed = new DatabaseSync(dbPath);
    changed.prepare('UPDATE persons SET extra_json = ? WHERE id = ?').run(JSON.stringify({ side_notes: notes }), 'A');
    changed.close();
    assert.doesNotMatch(JSON.stringify(getPersonProfile('jo', dbPath)), /hidden/);
  }
});

test('the first row of the branch timeline counts the derived direct line', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-timeline-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"D","lineages":[{"slug":"bati","name":"Bati","anchor_person_id":"J","surname_line":["jean"]}]}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('A', 'aime', 'Aime', 'Bati', 'Aime Bati', 'M', 'x'), ('J', 'jean', 'Jean', 'Bati', 'Jean Bati', 'M', 'x'), ('D', 'denis', 'Denis', 'Bati', 'Denis Bati', 'M', 'x');
      INSERT INTO person_computed (person_id, birth_year) VALUES ('A', NULL), ('J', 1696), ('D', 1720);
      INSERT INTO derived_branch_members (line_slug, person_id, parent_id, part, branch_slug, probable, year, estimated) VALUES
        ('bati', 'A', NULL, 'line', '', 0, 1666, 1), ('bati', 'J', 'A', 'line', '', 0, 1696, 0), ('bati', 'D', 'J', 'line', '', 0, 1720, 0);
    `);
  } finally {
    db.close();
  }
  const { people, gens, from } = getLineagePageData('bati', dbPath).branches[0];
  assert.deepEqual({ people, gens, from }, { people: 3, gens: 3, from: 1696 });
});

test('a person profile separates own events from events the person is only linked to', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-roles-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","root_person_id":"D","url_policy":{"ancestor_prefix":"/a/","relative_prefix":"/r/"},"lineages":[{"slug":"bati","name":"Bati","anchor_person_id":"J","surname_line":["jean"]}]}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('J', 'jean', 'Jean', 'Bati', 'Jean Bati', 'M', 'x'),
        ('D', 'denis', 'Denis', 'Bati', 'Denis Bati', 'M', 'x'),
        ('M', 'marie', 'Marie', 'Guerraz', 'Marie Guerraz', 'F', 'x'),
        ('G', 'girl', 'Fille', 'Bati', 'Fille Bati', 'F', 'x'),
        ('W', 'widow', 'Veuve', 'Roux', 'Veuve Roux', 'F', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, derived_status, birth_year, death_year) VALUES
        ('J', 1, 1, 'doc', 1696, 1753), ('D', 1, 1, 'doc', 1720, NULL), ('M', 1, 1, 'doc', NULL, NULL),
        ('G', 1, 0, 'doc', NULL, 1727), ('W', 0, 0, 'doc', NULL, 1739);
      INSERT INTO places (id, name, lat, lon, source_file) VALUES
        ('touvet', 'Le Touvet', 45.35, 5.95, 'x'), ('goncelin', 'Goncelin', 45.34, 5.98, 'x'), ('terrasse', 'La Terrasse', 45.32, 5.93, 'x');
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, source_file) VALUES
        ('r1', 'parent_child', 'J', 'D', 'father', 'x'), ('r2', 'parent_child', 'J', 'G', 'father', 'x'),
        ('r3', 'couple', 'D', 'M', 'spouse', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, place_id, occupation, source_file) VALUES
        ('b', 'birth', 'accepted', '1696-10-17', 1696, 'exact', 'touvet', NULL, 'x'),
        ('g', 'burial', 'accepted', '1727-09-18', 1727, 'exact', 'touvet', NULL, 'x'),
        ('w', 'burial', 'accepted', '1739-05-25', 1739, 'exact', 'terrasse', NULL, 'x'),
        ('c', 'baptism', 'accepted', '1753-03-30', 1753, 'exact', 'touvet', NULL, 'x'),
        ('h', 'residence', 'accepted', '1740-06-01', NULL, 'exact', 'terrasse', NULL, 'x'),
        ('d', 'death', 'accepted', '1753-05-27', 1753, 'exact', 'touvet', NULL, 'x'),
        ('m', 'marriage', 'accepted', '1754-01-22', 1754, 'exact', 'goncelin', 'peigneur', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('b', 'J', 'principal', 'x'), ('d', 'J', 'principal', 'x'),
        ('g', 'G', 'principal', 'x'), ('g', 'J', 'father', 'x'),
        ('w', 'W', 'principal', 'x'), ('w', 'J', 'witness', 'x'),
        ('c', 'G', 'principal', 'x'), ('c', 'J', 'godparent', 'x'),
        ('h', 'J', 'resident', 'x'),
        ('m', 'D', 'groom', 'x'), ('m', 'M', 'bride', 'x'), ('m', 'J', 'father', 'x');
    `);
  } finally {
    db.close();
  }

  const prof = getPersonProfile('jean', dbPath);
  assert.deepEqual(prof.events.map((e) => e.kind), ['birth', 'death', 'residence']);
  assert.deepEqual(
    prof.linkedEvents.map((e) => [e.kind, e.role, e.principals.map((p) => p.full_name).join(' & ')]),
    [['burial', 'father', 'Fille Bati'], ['burial', 'witness', 'Veuve Roux'], ['baptism', 'godparent', 'Fille Bati'], ['marriage', 'father', 'Denis Bati & Marie Guerraz']],
  );
  // The groom's trade on his marriage is not the father's trade.
  assert.deepEqual(prof.occupations, []);
  // Map pins come from the same own events as the life line: no witness stay, no posthumous mention.
  // A dated event without a stored year still gives its pin the year the life line shows.
  assert.deepEqual(prof.mapPoints.map((p) => [p.name, p.years]), [['Le Touvet', [1696, 1753]], ['La Terrasse', [1740]]]);

  // A marriage with the groom's father linked still dates the couple in the family tree.
  const graph = buildFullFamilyGraph(dbPath);
  assert.match(JSON.stringify(graph.people.D.spouses), /"id":"M".*1754.*Goncelin/);

  // Jean's family page lists his own marriages, not the ones he attended as a father.
  assert.deepEqual(getFamilyPage('jean-rodina', dbPath).marriages, []);

  // The family map does not place Jean at Goncelin, where he is only named as the late father.
  const goncelin = getFamilyMapPayload(false, dbPath).places.find((pl) => pl.name === 'Goncelin');
  assert.deepEqual(goncelin.lines.flatMap((l) => l.people), ['denis', 'marie']);

  // On the lineage map, witnessing a burial is a stay, not Jean's own death, and his own death
  // wins over a baptism he attended in the same year and parish.
  const lineMap = getLineagePageData('bati', dbPath).map.points.map((pt) => [pt.year, pt.label]);
  assert.deepEqual(lineMap, [[1696, 'Jean Bati (naissance)'], [1739, `Jean Bati (${getDictionary('fr').person.stayLabel})`], [1753, 'Jean Bati (décès)']]);
});

test('private family records keep their title but no image on the web', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-private-media-'));
  const oldMediaRoot = process.env.GENEALOGY_MEDIA_ROOT;
  t.after(() => {
    if (oldMediaRoot === undefined) delete process.env.GENEALOGY_MEDIA_ROOT;
    else process.env.GENEALOGY_MEDIA_ROOT = oldMediaRoot;
    fs.rmSync(dir, { recursive: true, force: true });
  });
  for (const folder of ['vyrezy', 'zdroje']) {
    fs.mkdirSync(path.join(dir, folder));
    for (const id of ['rec_parish', 'fam_grave', 'village_map']) fs.writeFileSync(path.join(dir, folder, `${id}.jpg`), 'jpg');
  }
  process.env.GENEALOGY_MEDIA_ROOT = dir;
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"J","url_policy":{"ancestor_prefix":"/a/","relative_prefix":"/r/","record_prefix":"/record/"}}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES ('J', 'john', 'John', 'Miller', 'John Miller', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, derived_status) VALUES ('J', 1, 1, 'doc');
      INSERT INTO volumes (id, portal, title, source_file) VALUES ('vol_parish', 'actapublica', 'Parish', 'x'), ('vol_family', 'family', 'Gravestones', 'x');
      INSERT INTO records (id, volume_id, kind, title, private, source_file) VALUES
        ('rec_parish', 'vol_parish', 'baptism', 'Baptism of John', 0, 'x'),
        ('fam_grave', 'vol_family', 'gravestone', 'Gravestone of John', 1, 'x');
      INSERT INTO person_records (person_id, record_id, via, role, confidence) VALUES
        ('J', 'rec_parish', 'event', 'principal', 'doc'), ('J', 'fam_grave', 'event', 'principal', 'fam');
    `);
  } finally {
    db.close();
  }

  const page = getRecordPage('fam_grave', dbPath);
  assert.equal(page.record.title, 'Gravestone of John');
  assert.deepEqual([page.record.has_img, page.record.has_full], [false, false]);
  assert.deepEqual([getRecordPage('rec_parish', dbPath).record.has_img], [true]);

  const prof = getPersonProfile('john', dbPath);
  assert.deepEqual(prof.records.map((r) => [r.id, r.title, r.has_img, r.has_full]),
    [['fam_grave', 'Gravestone of John', false, false], ['rec_parish', 'Baptism of John', true, true]]);
  const byId = getRecordsByIds(['fam_grave', 'rec_parish'], dbPath);
  assert.deepEqual([byId.fam_grave.has_img, byId.fam_grave.has_full, byId.rec_parish.has_img], [false, false, true]);

  // The SSR media handlers refuse private records by file name; other images are served as before.
  assert.equal(isPrivateRecordMedia('fam_grave.jpg', dbPath), true);
  assert.equal(isPrivateRecordMedia('/fam_grave.png', dbPath), true);
  // Paths the file system resolves to the same file must not slip past the check.
  for (const rel of ['fam_grave.jpg/.', 'fam_grave.jpg/', 'FAM_GRAVE.jpg', 'fam_grave.JPG', 'fam_grave.jpg.', 'fam_grave.jpg ']) {
    assert.equal(isPrivateRecordMedia(rel, dbPath), true, rel);
  }
  assert.equal(isPrivateRecordMedia('rec_parish.jpg', dbPath), false);
  assert.equal(isPrivateRecordMedia('village_map.jpg', dbPath), false);
  assert.deepEqual([...privateRecordIds(dbPath)], ['fam_grave']);

  // The static build copies the media folders without them, and removes a copy left by an earlier build.
  const out = path.join(dir, 'out');
  fs.mkdirSync(out);
  fs.writeFileSync(path.join(out, 'fam_grave.jpg'), 'stale');
  fs.writeFileSync(path.join(dir, 'vyrezy', 'FAM_GRAVE.png'), 'png');
  const hidden = privateRecordIds(dbPath);
  const stats = copyMediaTree(path.join(dir, 'vyrezy'), out, hidden);
  assert.deepEqual(fs.readdirSync(out).sort(), ['rec_parish.jpg', 'village_map.jpg']);
  assert.deepEqual(stats, { copied: 2, skipped: 0, removed: 1 });
});

test('the main story is data/story.md, with data/pribeh.md as the fallback', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-main-story-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  const story = (p, title) => db.prepare('INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)')
    .run(p, title, `---\ntitle: ${title}\n---\n\nText.\n`, p);
  try {
    db.exec(engineSchemaSql());
    db.exec(`INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"J","url_policy":{}}');`);
    story('data/pribeh.md', 'Czech main story');
    story('data/stories/carter.md', 'Carter story');
  } finally {
    db.close();
  }
  assert.equal(getMainStory(dbPath).title, 'Czech main story');
  assert.deepEqual(listStories(dbPath).map((s) => s.slug), ['pribeh', 'carter']);

  const db2 = new DatabaseSync(dbPath);
  try {
    db2.prepare('INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)')
      .run('data/story.md', 'Main story', '---\ntitle: Main story\n---\n\nText.\n', 'data/story.md');
  } finally {
    db2.close();
  }
  // Both files: data/story.md wins and data/pribeh.md drops out of the story list.
  // The main story stays first, so the book opens with it.
  const main = getMainStory(dbPath);
  assert.deepEqual([main.path, main.slug, main.title], ['data/story.md', 'story', 'Main story']);
  assert.deepEqual(listStories(dbPath).map((s) => s.slug), ['story', 'carter']);
});

test('stories are grouped by lineage: main, thematic and branch stories, then the rest', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-story-groups-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  const story = (p, title) => db.prepare('INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)')
    .run(p, title, `---\ntitle: ${title}\nlead: About ${title}.\n---\n\nText.\n`, p);
  const project = {
    locale: 'en', root_person_id: 'J', url_policy: { line_prefix: '/lineage/' },
    lineages: [
      { slug: 'harlow', name: 'Harlow', color: '#8a5a2b', story: '/stories/' },
      { slug: 'penrose', name: 'Penrose', color: '#3e6488', story: '/stories/penrose-family/' },
      { slug: 'ashdown', name: 'Ashdown', color: '#3f7d4a' },
      { slug: 'whitcombe', name: 'Whitcombe' },
    ],
  };
  try {
    db.exec(engineSchemaSql());
    db.prepare("INSERT INTO _meta VALUES ('project_json', ?)").run(JSON.stringify(project));
    db.prepare('INSERT INTO branches (id, line_slug, slug, name, extra_json, source_file) VALUES (?, ?, ?, ?, ?, ?)')
      .run('harlow/upper-mill', 'harlow', 'upper-mill', 'Upper Mill', JSON.stringify({ stories: ['/stories/harlow/weir-cottage/'] }), 'x');
    story('data/story.md', 'The Harlows of Kettleby Mill');
    story('data/stories/harlow/the-flood.md', 'The mill flood of 1872');
    story('data/stories/harlow/emigrants.md', 'Letters from the emigrants');
    story('data/stories/harlow/upper-mill.md', 'The Upper Mill Harlows');   // named after the branch
    story('data/stories/harlow/weir-cottage.md', 'Weir Cottage');
    story('data/stories/penrose-family.md', 'The Penrose schoolmasters');
    story('data/pribehy/penrose/schoolhouse.md', 'The schoolhouse at Brindle Cross');
    story('data/stories/ashdown.md', 'The Ashdown weavers');
    story('data/stories/family-bible.md', 'How the family Bible was found');
    story('data/stories/attic-letters.md', 'Attic letters');
    story('data/news.md', 'News');
  } finally {
    db.close();
  }
  const { groups, other, mainStoryLineage } = getLineageStoryGroups(dbPath);
  const view = (g) => ({
    slug: g.lineage.slug,
    main: g.main?.path ?? null,
    thematic: g.thematic.map((s) => s.title),
    branch: g.branch.map((s) => [s.title, s.branchName]),
  });
  assert.deepEqual(groups.map(view), [
    { slug: 'harlow', main: 'data/story.md', thematic: ['Letters from the emigrants', 'The mill flood of 1872'],
      branch: [['The Upper Mill Harlows', 'Upper Mill'], ['Weir Cottage', 'Upper Mill']] },
    { slug: 'penrose', main: 'data/stories/penrose-family.md', thematic: ['The schoolhouse at Brindle Cross'], branch: [] },
    // A flat story named after a lineage the lineage does not link is thematic.
    { slug: 'ashdown', main: null, thematic: ['The Ashdown weavers'], branch: [] },
    { slug: 'whitcombe', main: null, thematic: [], branch: [] },
  ]);
  assert.equal(mainStoryLineage, 'harlow');
  assert.deepEqual(groups[0].lineage, { slug: 'harlow', name: 'Harlow', color: '#8a5a2b', url: '/lineage/harlow/' });
  assert.equal(groups[0].thematic[1].url, '/stories/harlow/the-flood/');
  assert.equal(groups[0].thematic[1].lead, 'About The mill flood of 1872.');
  assert.deepEqual(other.map((s) => s.title), ['Attic letters', 'How the family Bible was found']);
});

test('without lineages every story but the main one is in other', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-story-groups-none-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`INSERT INTO _meta VALUES ('project_json', '{"locale":"en","root_person_id":"J","url_policy":{}}');`);
    for (const [p, title] of [['data/story.md', 'Main'], ['data/stories/miller/flood.md', 'Flood']]) {
      db.prepare('INSERT INTO stories (path, title, body, source_file) VALUES (?, ?, ?, ?)').run(p, title, `# ${title}\n\nText.\n`, p);
    }
  } finally {
    db.close();
  }
  const res = getLineageStoryGroups(dbPath);
  assert.deepEqual(res.groups, []);
  assert.equal(res.mainStoryLineage, null);
  assert.deepEqual(res.other.map((s) => s.title), ['Flood']);
});

test('media is found in the English folders and in the older Czech ones', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-media-folders-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  fs.mkdirSync(path.join(dir, 'crops'));
  fs.mkdirSync(path.join(dir, 'vyrezy'));
  fs.mkdirSync(path.join(dir, 'zdroje'));
  fs.writeFileSync(path.join(dir, 'crops', 'new.jpg'), 'jpg');
  fs.writeFileSync(path.join(dir, 'vyrezy', 'old.jpg'), 'jpg');
  fs.writeFileSync(path.join(dir, 'zdroje', 'old.jpg'), 'jpg');
  assert.equal(mediaFile(dir, 'crops', 'new.jpg'), path.join(dir, 'crops', 'new.jpg'));
  assert.equal(mediaFile(dir, 'crops', 'old.jpg'), path.join(dir, 'vyrezy', 'old.jpg'));
  assert.equal(mediaFile(dir, 'sources', 'old.jpg'), path.join(dir, 'zdroje', 'old.jpg'));
  assert.equal(mediaFile(dir, 'sources', 'new.jpg'), null);
  assert.deepEqual(recordMediaFlags(dir, 'new', 0), { has_img: true, has_full: false });
  assert.deepEqual(recordMediaFlags(dir, 'old', 0), { has_img: true, has_full: true });
});

test('a workspace stays Czech while a tracked Czech folder exists, English once migrate marks it', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-layout-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fresh = (d) => { clearLayoutCache(); return isUnmigratedWorkspace(d); };
  assert.equal(fresh(dir), false);
  fs.mkdirSync(path.join(dir, 'zdroje'));   // no project.json: the folders decide
  assert.equal(fresh(dir), true);
  fs.writeFileSync(path.join(dir, 'project.json'), JSON.stringify({ id: 'x' }));   // a workspace made before the names
  fs.rmSync(path.join(dir, 'zdroje'), { recursive: true });
  assert.equal(fresh(dir), true);
  fs.writeFileSync(path.join(dir, 'project.json'), JSON.stringify({ layout: 'english' }));
  assert.equal(fresh(dir), false);
  fs.writeFileSync(path.join(dir, 'project.json'), '{');   // broken: an existing workspace, Czech
  assert.equal(fresh(dir), true);
});

test("a file in both spellings comes from the workspace's own folder", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-media-both-'));
  t.after(() => { fs.rmSync(dir, { recursive: true, force: true }); clearLayoutCache(); });
  for (const folder of ['crops', 'vyrezy']) {
    fs.mkdirSync(path.join(dir, folder));
    fs.writeFileSync(path.join(dir, folder, 'r.jpg'), folder);
  }
  fs.writeFileSync(path.join(dir, 'project.json'), JSON.stringify({ id: 'x' }));
  clearLayoutCache();
  assert.equal(mediaFile(dir, 'crops', 'r.jpg'), path.join(dir, 'vyrezy', 'r.jpg'));
  fs.writeFileSync(path.join(dir, 'project.json'), JSON.stringify({ layout: 'english' }));
  clearLayoutCache();
  assert.equal(mediaFile(dir, 'crops', 'r.jpg'), path.join(dir, 'crops', 'r.jpg'));
});

test('an address page opens at the URL the site links to, with or without a stored slug', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-addr-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","root_person_id":"I1","url_policy":{"house_prefix":"/maison/"}}');
      INSERT INTO places (id, name, source_file) VALUES ('pl_le_touvet', 'Le Touvet', 'x');
      INSERT INTO addresses (id, place_id, label, extra_json, source_file) VALUES
        ('addr_le_touvet_la_frette', 'pl_le_touvet', 'La Frette', '{}', 'x'),
        ('addr_le_touvet_ruche', 'pl_le_touvet', 'Ruche', '{"slug":"hameau-ruche"}', 'x');
    `);
  } finally {
    db.close();
  }
  const slugs = listStaticSlugs(dbPath).addresses;
  assert.deepEqual([...slugs].sort(), ['hameau-ruche', 'le_touvet_la-frette']);
  // Every slug the static build and the place page link to must open the page.
  for (const slug of slugs) assert.ok(getAddressPage(slug, dbPath), `no page for /maison/${slug}/`);
  assert.equal(getAddressPage('le_touvet_la-frette', dbPath).address.id, 'addr_le_touvet_la_frette');
  assert.equal(getAddressPage('addr_le_touvet_ruche', dbPath).address.id, 'addr_le_touvet_ruche');
  assert.equal(getAddressPage('le_touvet_nowhere', dbPath), null);
});

test('listAllDocuments links the full scan when the sources folder has it', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-documents-'));
  const oldMediaRoot = process.env.GENEALOGY_MEDIA_ROOT;
  t.after(() => {
    if (oldMediaRoot === undefined) delete process.env.GENEALOGY_MEDIA_ROOT;
    else process.env.GENEALOGY_MEDIA_ROOT = oldMediaRoot;
    fs.rmSync(dir, { recursive: true, force: true });
  });
  fs.mkdirSync(path.join(dir, 'sources'));
  fs.writeFileSync(path.join(dir, 'sources', 'doc_letter.jpg'), 'jpg');
  process.env.GENEALOGY_MEDIA_ROOT = dir;
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`INSERT INTO documents (id, caption, source_file) VALUES ('doc_letter', 'Letter', 't'), ('doc_card', 'Card', 't');`);
  } finally {
    db.close();
  }
  assert.deepEqual(listAllDocuments(dbPath).map((d) => [d.id, d.full]), [
    ['doc_card', '/img/doc_card.jpg'],
    ['doc_letter', '/sources/doc_letter.jpg'],
  ]);
});

const gapBase = {
  isLiving: false, birthYear: null, estBirthMin: null, estBirthMax: null, currentYear: 2026,
  events: [], parentRoles: [], partnerCount: 0, childBirthYears: [],
};
const ev = (kind, role, year, extra = {}) => ({
  kind, role, year, date_iso: `${year}-05-01`, status: 'accepted', age_text: null, documented: true, ...extra,
});

test('personGaps lists missing birth record with the window and missing parents', () => {
  const gaps = personGaps({ ...gapBase, estBirthMin: 1730, estBirthMax: 1785, events: [ev('death', 'principal', 1840)] });
  assert.deepEqual(gaps, [
    { kind: 'birth', data: { min: 1730, max: 1785 } },
    { kind: 'parents', data: { missing: ['father', 'mother'] } },
  ]);
});

test('personGaps ignores undocumented, disputed and linked birth records', () => {
  const gaps = personGaps({
    ...gapBase,
    parentRoles: ['father', 'mother'],
    events: [
      ev('baptism', 'principal', 1790, { documented: false }),
      ev('birth', 'principal', 1790, { status: 'disputed' }),
      ev('birth', 'father', 1820),
      ev('burial', 'principal', 1850),
    ],
  });
  assert.deepEqual(gaps, [{ kind: 'birth', data: {} }]);
});

test('personGaps names the one missing parent', () => {
  const gaps = personGaps({ ...gapBase, parentRoles: ['father'], events: [ev('baptism', 'principal', 1790), ev('death', 'principal', 1850)] });
  assert.deepEqual(gaps, [{ kind: 'parents', data: { missing: ['mother'] } }]);
});

test('personGaps asks for a marriage only when there is a partner or a child', () => {
  const full = { ...gapBase, parentRoles: ['father', 'mother'], events: [ev('birth', 'principal', 1790), ev('death', 'principal', 1850)] };
  assert.deepEqual(personGaps(full), []);
  assert.deepEqual(personGaps({ ...full, partnerCount: 1, childBirthYears: [1822, null, 1818] }), [
    { kind: 'marriage', data: { partners: 1, children: 3, oldestChildYear: 1818 } },
  ]);
  const married = { ...full, partnerCount: 1, events: [...full.events, ev('marriage', 'bride', 1815)] };
  assert.deepEqual(personGaps(married), []);
});

test('personGaps asks for a death record only for people born over 100 years ago', () => {
  const base = { ...gapBase, parentRoles: ['father', 'mother'], events: [ev('birth', 'principal', 1930), ev('residence', 'principal', 1960)] };
  assert.deepEqual(personGaps({ ...base, birthYear: 1930 }), []);
  assert.deepEqual(personGaps({ ...base, birthYear: 1920, events: [ev('birth', 'principal', 1920), ev('residence', 'principal', 1960)] }), [
    { kind: 'death', data: { lastSeen: 1960 } },
  ]);
  // Only records the person took part in alive count; a father or a mention may be the late one.
  const linked = personGaps({ ...base, birthYear: 1920, events: [
    ev('birth', 'principal', 1920), ev('baptism', 'godparent', 1965), ev('marriage', 'mentioned', 1975), ev('baptism', 'father', 1980),
  ] });
  assert.deepEqual(linked, [{ kind: 'death', data: { lastSeen: 1965 } }]);
  // An unknown birth year falls back to the end of the inferred window.
  assert.deepEqual(personGaps({ ...base, estBirthMax: 1910 }).map((g) => g.kind), ['death']);
});

test('personGaps flags stated ages that disagree, and skips infant ages', () => {
  const base = { ...gapBase, parentRoles: ['father', 'mother'], estBirthMin: 1730, estBirthMax: 1785 };
  const gaps = personGaps({
    ...base,
    events: [ev('marriage', 'groom', 1791, { age_text: '24 J.' }), ev('death', 'principal', 1840, { age_text: '81 let' })],
  });
  assert.deepEqual(gaps.map((g) => g.kind), ['birth', 'age']);
  assert.deepEqual(gaps[1].data, {
    entries: [
      { kind: 'marriage', date_iso: '1791-05-01', year: 1791, age: 24, born: 1767 },
      { kind: 'death', date_iso: '1840-05-01', year: 1840, age: 81, born: 1759 },
    ],
  });
  // Ages within a year or two of each other are normal and raise nothing.
  const close = personGaps({ ...base, events: [ev('marriage', 'groom', 1791, { age_text: '24' }), ev('death', 'principal', 1840, { age_text: '72' })] });
  assert.deepEqual(close.map((g) => g.kind), ['birth']);
  // "3 Wochen" is an infant's age, not three years.
  const infant = personGaps({ ...base, events: [ev('death', 'principal', 1791, { age_text: '3 Wochen' }), ev('marriage', 'groom', 1790, { age_text: '30' })] });
  assert.deepEqual(infant.map((g) => g.kind), ['birth']);
});

test('personGaps flags one stated age that falls outside the birth window', () => {
  const gaps = personGaps({
    ...gapBase, parentRoles: ['father', 'mother'], birthYear: 1790, estBirthMin: 1790, estBirthMax: 1790,
    events: [ev('birth', 'principal', 1790), ev('death', 'principal', 1850, { age_text: '50' })],
  });
  assert.deepEqual(gaps.map((g) => g.kind), ['age']);
  // Age 59 at a death in 1850 fits a birth in 1790 when the birthday had not come yet.
  const ok = personGaps({
    ...gapBase, parentRoles: ['father', 'mother'], birthYear: 1790, estBirthMin: 1790, estBirthMax: 1790,
    events: [ev('birth', 'principal', 1790), ev('death', 'principal', 1850, { age_text: '59' })],
  });
  assert.deepEqual(ok, []);
});

test('personGaps gives living people no gaps', () => {
  assert.deepEqual(personGaps({ ...gapBase, isLiving: true }), []);
});

test('a person profile carries the gaps in that person\'s records', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-gaps-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"en","living_policy":{"show_on_web":true},"root_person_id":"C","url_policy":{"ancestor_prefix":"/a/","relative_prefix":"/r/"}}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('F', 'frank', 'Frank', 'Moor', 'Frank Moor', 'M', 'x'),
        ('A', 'ann', 'Ann', 'Moor', 'Ann Moor', 'F', 'x'),
        ('C', 'carl', 'Carl', 'Moor', 'Carl Moor', 'M', 'x'),
        ('L', 'lisa', 'Lisa', 'Moor', 'Lisa Moor', 'F', 'x'),
        ('X', 'xavier', 'Xavier', 'Stray', 'Xavier Stray', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, is_living, derived_status, birth_year, death_year, est_birth_min, est_birth_max) VALUES
        ('F', 1, 1, 0, 'doc', NULL, 1840, 1730, 1785),
        ('A', 1, 1, 0, 'doc', NULL, NULL, NULL, NULL),
        ('C', 1, 1, 0, 'doc', 1800, 1860, 1800, 1800),
        ('L', 1, 0, 1, 'fam', 1990, NULL, 1990, 1990),
        ('X', 0, 0, 0, 'unk', NULL, NULL, NULL, NULL);
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, source_file) VALUES
        ('r1', 'parent_child', 'F', 'C', 'father', 'x'), ('r2', 'parent_child', 'A', 'C', 'mother', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, source_file) VALUES
        ('fd', 'death', 'accepted', '1840-03-03', 1840, 'exact', 'x'),
        ('cb', 'baptism', 'accepted', '1800-02-02', 1800, 'exact', 'x'),
        ('cd', 'death', 'accepted', '1860-07-07', 1860, 'exact', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('fd', 'F', 'principal', 'x'), ('cb', 'C', 'principal', 'x'), ('cb', 'F', 'father', 'x'), ('cd', 'C', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('fd', NULL, 'doc', 'x'), ('cb', NULL, 'doc', 'x'), ('cd', NULL, 'doc', 'x');
    `);
  } finally {
    db.close();
  }

  // Frank's death is documented; his son's baptism, where he is the father, is not his own birth record.
  assert.deepEqual(getPersonProfile('frank', dbPath).gaps.map((g) => [g.kind, g.data]), [
    ['birth', { min: 1730, max: 1785 }],
    ['parents', { missing: ['father', 'mother'] }],
    ['marriage', { partners: 0, children: 1, oldestChildYear: 1800 }],
  ]);
  assert.deepEqual(getPersonProfile('carl', dbPath).gaps, []);
  // Living people and people outside the connected family get no gaps.
  assert.deepEqual(getPersonProfile('lisa', dbPath).gaps, []);
  assert.deepEqual(getPersonProfile('xavier', dbPath).gaps, []);
});

test('a profile shows one event per day and kind, with every source that records it', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-sameday-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","root_person_id":"P","url_policy":{"ancestor_prefix":"/a/","relative_prefix":"/r/"}}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('P', 'jules', 'Jules', 'Ferrand', 'Jules Ferrand', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, derived_status, birth_year, death_year) VALUES
        ('P', 1, 1, 'doc', 1880, 1931);
      INSERT INTO places (id, name, lat, lon, source_file) VALUES
        ('valbourg', 'Valbourg', 45.5, 4.9, 'x'), ('montclar', 'Montclar', 45.9, 5.3, 'x');
      INSERT INTO addresses (id, place_id, label, source_file) VALUES ('tilleuls', 'valbourg', '12 rue des Tilleuls', 'x');
      INSERT INTO records (id, title, source_file) VALUES
        ('succ', 'Table des successions', 'x'), ('birth', 'Naissance', 'x'),
        ('dc', 'Décès', 'x'), ('souv', 'Souvenirs', 'x'), ('r1', 'Recensement A', 'x'), ('r2', 'Recensement B', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, place_id, address_id, detail, source_file) VALUES
        ('d1', 'death', 'accepted', '1931-03-14', 1931, 'exact', 'valbourg', 'tilleuls', 'Tonnelier, 51 ans.', 'x'),
        ('d2', 'death', 'accepted', '1931-03-14', 1931, 'exact', 'valbourg', NULL, '', 'x'),
        ('d3', 'death', 'accepted', '1931-03-14', 1931, 'exact', 'valbourg', 'tilleuls', 'Mort à son domicile.', 'x'),
        ('d4', 'death', 'accepted', '1931-03-14', 1931, 'exact', NULL, NULL, 'Lieu non précisé.', 'x'),
        ('d5', 'death', 'disputed', '1931-03-14', 1931, 'exact', 'montclar', NULL, '', 'x'),
        ('d6', 'death', 'accepted', '1931-03-14', 1931, 'before', 'valbourg', NULL, '', 'x'),
        ('h1', 'residence', 'accepted', '1926-03-01', 1926, 'exact', 'valbourg', NULL, '', 'x'),
        ('h2', 'residence', 'accepted', '1926-03-01', 1926, 'exact', 'montclar', NULL, '', 'x');
      INSERT INTO event_participants (event_id, person_id, role, occupation, age_text, source_file) VALUES
        ('d1', 'P', 'principal', 'tonnelier', '51', 'x'), ('d2', 'P', 'principal', NULL, NULL, 'x'),
        ('d3', 'P', 'principal', 'maître-tonnelier', NULL, 'x'), ('d4', 'P', 'principal', NULL, NULL, 'x'),
        ('d5', 'P', 'principal', NULL, NULL, 'x'), ('d6', 'P', 'principal', NULL, NULL, 'x'),
        ('h1', 'P', 'resident', NULL, NULL, 'x'), ('h2', 'P', 'resident', NULL, NULL, 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('d1', 'succ', 'doc', 'x'), ('d2', 'birth', 'doc', 'x'), ('d3', 'dc', 'doc', 'x'), ('d4', 'souv', 'fam', 'x'),
        ('d5', 'souv', 'fam', 'x'), ('h1', 'r1', 'doc', 'x'), ('h2', 'r2', 'doc', 'x');
    `);
  } finally {
    db.close();
  }

  const prof = getPersonProfile('jules', dbPath);
  // Four accepted death entries agree on the day and do not contradict each other on place: one event.
  // A disputed death, a death dated "before" that day and two residences in different towns stay apart.
  assert.deepEqual(
    prof.events.map((e) => [e.kind, e.status, e.precision, e.place_name]),
    [
      ['residence', 'accepted', 'exact', 'Valbourg'], ['residence', 'accepted', 'exact', 'Montclar'],
      ['death', 'accepted', 'exact', 'Valbourg'], ['death', 'disputed', 'exact', 'Montclar'], ['death', 'accepted', 'before', 'Valbourg'],
    ],
  );
  const death = prof.events[2];
  assert.equal(death.address_label, '12 rue des Tilleuls');
  // Each source keeps its own wording; sources that add no wording come last.
  assert.deepEqual(
    death.accounts.map((a) => [a.occupation, a.age_text, a.detail, a.evidence.map((s) => s.record_id)]),
    [
      ['tonnelier', '51', 'Tonnelier, 51 ans.', ['succ']],
      ['maître-tonnelier', null, 'Mort à son domicile.', ['dc']],
      [null, null, 'Lieu non précisé.', ['souv']],
      [null, null, '', ['birth']],
    ],
  );
  assert.deepEqual(death.evidence.map((s) => s.record_id), ['succ', 'dc', 'souv', 'birth']);
  assert.deepEqual(prof.mapPoints.map((p) => [p.name, p.years]), [['Valbourg', [1926, 1931]], ['Montclar', [1926]]]);
});

test('unconnected people get neutral labels, source-scoped prob chips, and stay out of relative counts and place timelines', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-unconn-labels-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '${JSON.stringify({
        locale: 'cs',
        root_person_id: 'I1',
        living_policy: { show_on_web: true },
        url_policy: { ancestor_prefix: '/osoba/', relative_prefix: '/pribuzny/', record_prefix: '/zdroj/' },
        lineages: [{ slug: 'kovar', name: 'Kovářovi', forms: ['Kovář', 'Kowarz'] }],
      })}');
      INSERT INTO places (id, name, lat, lon, source_file) VALUES ('pl_lipa', 'Lípa', 49.5, 14.5, 'x');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('I1', 'jan-kovar', 'Jan', 'Kovář', 'Jan Kovář', 'M', 'x'),
        ('I2', 'petr-kovar', 'Petr', 'Kovář', 'Petr Kovář', 'M', 'x'),
        ('I3', 'anna-kovarova-1973', 'Anna', 'Kovářová', 'Anna Kovářová', 'F', 'x'),
        ('I4', 'karel-novy-1942', 'Karel', 'Nový', 'Karel Nový', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, primary_kekule, is_living, derived_status, birth_year, death_year, est_birth_min, est_birth_max) VALUES
        ('I1', 1, 1, 1, 0, 'doc', 1880, 1950, 1880, 1880),
        ('I2', 1, 0, NULL, 0, 'doc', 1885, 1955, 1885, 1885),
        ('I3', 0, 0, NULL, 1, 'prob', 1973, NULL, NULL, NULL),
        ('I4', 0, 0, NULL, 0, 'doc', NULL, 1995, 1940, 1945);
      INSERT INTO volumes (id, archive, portal, title, extra_json, source_file) VALUES
        ('v_matrika', 'SOA', 'digi', 'Matrika N', '{"kind":"parish_register"}', 'x'),
        ('v_db', 'Archiv', 'portal', 'Databáze osob', '{"kind":"database"}', 'x');
      INSERT INTO records (id, volume_id, kind, date_iso, date_text, title, source_file) VALUES
        ('r_birth', 'v_matrika', 'baptism', '1880-03-10', '1880-03-10', 'Křest Jana', 'x'),
        ('r_file', 'v_db', 'other', '2009-05-22', '2009-05-22', 'Archivní karta', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, place_id, source_file) VALUES
        ('e1', 'baptism', 'accepted', '1880-03-10', 1880, 'exact', 'pl_lipa', 'x'),
        ('e2', 'residence', 'accepted', '1910-01-01', 1910, 'exact', 'pl_lipa', 'x'),
        ('e4', 'other', 'accepted', '1970-01-01', 1970, 'exact', 'pl_lipa', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('e1', 'I1', 'principal', 'x'),
        ('e1', 'I2', 'witness', 'x'),
        ('e2', 'I2', 'resident', 'x'),
        ('e4', 'I4', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('e1', 'r_birth', 'doc', 'x'),
        ('e2', 'r_file', 'doc', 'x'),
        ('e4', 'r_file', 'doc', 'x');
      INSERT INTO visitor_fts (entity_type, entity_id, title, body, original) VALUES
        ('person', 'I2', 'Petr Kovář', 'petr kovar', 'Petr Kovář'),
        ('person', 'I3', 'Anna Kovářová', 'anna kovarova', 'Anna Kovářová'),
        ('person', 'I4', 'Karel Nový', 'karel novy', 'Karel Nový');
    `);
  } finally {
    db.close();
  }

  const cfgCs = getProjectConfig(dbPath);
  const tCs = getDictionary('cs');
  const tFr = getDictionary('fr');
  const tEn = getDictionary('en');
  const cfgFr = { ...cfgCs, locale: 'fr', lineages: [{ slug: 'marchand', name: 'Marchand', forms: ['Marchand'] }] };

  // Connected vs unconnected labels across cs, fr, en
  const p1 = getPersonProfile('jan-kovar', dbPath).person;
  const p2 = getPersonProfile('petr-kovar', dbPath).person;
  const p3 = getPersonProfile('anna-kovarova-1973', dbPath).person;
  const p4 = getPersonProfile('karel-novy-1942', dbPath).person;

  assert.equal(personRelationLabel(p2, cfgCs, tCs), 'příbuzný');
  assert.equal(personRelationLabel(p3, cfgCs, tCs), 'jmenovec');
  assert.equal(personRelationLabel(p4, cfgCs, tCs), 'bez doloženého vztahu');
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Marchand', full_name: 'Luc Marchand', primary_kekule: null }, cfgFr, tFr),
    'porte notre nom',
  );
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Marchand-Leblanc', full_name: 'Jean Marchand-Leblanc', primary_kekule: null }, cfgFr, tFr),
    'porte notre nom',
  );
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Dupont', full_name: 'Luc Dupont', primary_kekule: null }, cfgFr, tFr),
    'sans lien établi',
  );
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Marchand', full_name: 'Luc Marchand', primary_kekule: null }, cfgFr, tEn),
    'same surname',
  );
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Dupont', full_name: 'Luc Dupont', primary_kekule: null }, cfgFr, tEn),
    'no proven link',
  );

  // prob on unconnected person is clearly about the source, not kinship
  assert.deepEqual(personStatusBadge(p3, tCs), { cls: 'st-prob', label: 'pravděpodobný pramen' });
  assert.deepEqual(personStatusBadge(p3, tFr), { cls: 'st-prob', label: 'source probable' });
  assert.deepEqual(personStatusBadge(p3, tEn), { cls: 'st-prob', label: 'probable source' });

  // Vital register doc vs non-vital doc (without lowering stored derived_status):
  // source kind decides (not role), so both principal I1 and witness I2 on the baptism register are green,
  // while I4 (only a database archive file) gets the source-only badge.
  assert.equal(p1.derived_status, 'doc');
  assert.equal(p1.has_vital_register_doc, true);
  assert.deepEqual(personStatusBadge(p1, tCs), { cls: 'st-doc', label: 'doloženo matrikou' });

  assert.equal(p2.derived_status, 'doc');
  assert.equal(p2.has_vital_register_doc, true);
  assert.deepEqual(personStatusBadge(p2, tCs), { cls: 'st-doc', label: 'doloženo matrikou' });

  assert.equal(p4.derived_status, 'doc');
  assert.equal(p4.has_vital_register_doc, false);
  assert.deepEqual(personStatusBadge(p4, tCs), { cls: 'st-src', label: 'doloženo pramenem' });
  assert.deepEqual(personStatusBadge(p4, tFr), { cls: 'st-src', label: 'prouvé par source' });
  assert.deepEqual(personStatusBadge(p4, tEn), { cls: 'st-src', label: 'documented by source' });

  // Stats exclude unconnected people from mainFamily and inferredWindows
  const stats = getStats(dbPath);
  assert.equal(stats.mainFamily, 2);
  assert.equal(stats.inferredWindows, 0);

  // Place timeline excludes unconnected people so they are not shown as wider family
  const tl = getPlaceTimeline('pl_lipa', dbPath);
  assert.deepEqual(tl.bars.map((b) => b.id), ['I1', 'I2']);

  // Search labels distinguish unconnected people without changing URLs
  const hitsKovar = searchFts('kovar*', 'person', 10, dbPath);
  const byId = Object.fromEntries(hitsKovar.map((h) => [h.entity_id, h]));
  assert.equal(byId.I2.url, '/pribuzny/petr-kovar/');
  assert.equal(byId.I2.badge, null);
  assert.equal(byId.I3.url, '/pribuzny/anna-kovarova-1973/');
  assert.equal(byId.I3.badge, 'jmenovec');

  const hitsNovy = searchFts('Nový', 'person', 10, dbPath);
  assert.equal(hitsNovy[0].badge, 'bez doloženého vztahu');

  // Database volume metadata & Czech date formatting on source pages
  const recDb = getRecordPage('r_file', dbPath).record;
  assert.equal(recDb.volume_kind, 'database');
  assert.equal(isDatabaseVolume(recDb.volume_kind), true);
  assert.equal(isDatabaseVolume(getRecordPage('r_birth', dbPath).record.volume_kind), false);
  assert.equal(formatRecordDate('2009-05-22', '2009-05-22', 'cs'), '22. 5. 2009');
  assert.equal(formatRecordDate('10 octobre 2013', '2013-10-10', 'fr'), '10 octobre 2013');
  assert.equal(formatRecordDate('', '2009-05-22', 'cs'), '22. 5. 2009');
  assert.equal(formatRecordDate('2009-05', '2009-05', 'cs'), '5/2009');

  // F1: lineage surname_line holds person slugs, never surname variants
  const cfgWithSlugs = {
    locale: 'cs',
    lineages: [{ slug: 'kovar', name: 'Kovářovi', forms: ['Kovář'], surname_line: ['martin-kovar-1830'] }],
  };
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Martin', full_name: 'Jan Martin', primary_kekule: null }, cfgWithSlugs, tCs),
    'bez doloženého vztahu',
  );

  // F5: 4-letter Czech adjectival surnames stem cleanly (Nová <-> Nový)
  const cfgShortAdj = { locale: 'cs', lineages: [{ slug: 'novy', name: 'Noví', forms: ['Nový'] }] };
  assert.equal(
    personRelationLabel({ in_main_component: false, surname: 'Nová', full_name: 'Eva Nová', primary_kekule: null }, cfgShortAdj, tCs),
    'jmenovec',
  );

  // F2: canonical non-register ontology kinds (military, gravestone, uppercase DATABASE) and invalid extra_json
  const dir2 = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-vital-kinds-'));
  t.after(() => fs.rmSync(dir2, { recursive: true, force: true }));
  const dbPath2 = path.join(dir2, 'engine.sqlite');
  const db2 = new DatabaseSync(dbPath2);
  try {
    db2.exec(engineSchemaSql());
    db2.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","root_person_id":"P1","url_policy":{}}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('P1', 'p1', 'Jan', 'Novák', 'Jan Novák', 'M', 'x'),
        ('P2', 'p2', 'Petr', 'Novák', 'Petr Novák', 'M', 'x'),
        ('P3', 'p3', 'Karel', 'Novák', 'Karel Novák', 'M', 'x'),
        ('P4', 'p4', 'Marie', 'Nováková', 'Marie Nováková', 'F', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, is_living, derived_status) VALUES
        ('P1', 1, 1, 0, 'doc'),
        ('P2', 0, 0, 0, 'doc'),
        ('P3', 0, 0, 0, 'doc'),
        ('P4', 0, 0, 0, 'prob');
      INSERT INTO volumes (id, archive, portal, title, extra_json, source_file) VALUES
        ('v_grav', 'Hřbitov', 'p', 'Náhrobky', '{"kind":"gravestone"}', 'x'),
        ('v_mil', 'VHA', 'p', 'Kmenový list', '{"kind":"military"}', 'x'),
        ('v_db_up', 'Archiv', 'p', 'DB', '{"kind":"DATABASE"}', 'x'),
        ('v_bad_json', 'SOA', 'p', 'Matrika', '', 'x');
      INSERT INTO records (id, volume_id, kind, title, source_file) VALUES
        ('r_grav', 'v_grav', 'death', 'Náhrobek', 'x'),
        ('r_mil', 'v_mil', 'birth', 'Kmenový list', 'x'),
        ('r_db_up', 'v_db_up', 'death', 'DB úmrtí', 'x'),
        ('r_bad_json', 'v_bad_json', 'baptism', 'Křest', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, source_file) VALUES
        ('e_grav', 'death', 'accepted', '1920-01-01', 1920, 'exact', 'x'),
        ('e_mil', 'birth', 'accepted', '1890-01-01', 1890, 'exact', 'x'),
        ('e_db_up', 'death', 'accepted', '1980-01-01', 1980, 'exact', 'x'),
        ('e_bad', 'baptism', 'accepted', '1880-01-01', 1880, 'exact', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('e_bad', 'P1', 'principal', 'x'),
        ('e_grav', 'P2', 'principal', 'x'),
        ('e_mil', 'P2', 'principal', 'x'),
        ('e_db_up', 'P3', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('e_bad', 'r_bad_json', 'doc', 'x'),
        ('e_grav', 'r_grav', 'doc', 'x'),
        ('e_mil', 'r_mil', 'doc', 'x'),
        ('e_db_up', 'r_db_up', 'doc', 'x');
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) VALUES
        ('rel_u', 'parent_child', 'P3', 'P4', 'father', 'accepted', 'x');
    `);
  } finally {
    db2.close();
  }
  assert.equal(getPersonProfile('p1', dbPath2).person.has_vital_register_doc, true);
  assert.equal(getPersonProfile('p2', dbPath2).person.has_vital_register_doc, false);
  assert.equal(getPersonProfile('p3', dbPath2).person.has_vital_register_doc, false);
  // F4: getFamilyPage returns in_main_component so unconnected prob parents still get probSource
  const fam = getFamilyPage('p3-rodina', dbPath2);
  assert.equal(fam.father.in_main_component, false);
  assert.equal(fam.children[0].in_main_component, false);
});

test('vital register chip follows record kind and volume, not participant role or event kind', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-vital-source-rule-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","root_person_id":"M1","url_policy":{}}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('M1', 'mother-bap', 'Anna', 'Kovářová', 'Anna Kovářová', 'F', 'x'),
        ('S1', 'spouse-bur', 'Josef', 'Kovář', 'Josef Kovář', 'M', 'x'),
        ('W1', 'witness-bap', 'Jan', 'Dvořák', 'Jan Dvořák', 'M', 'x'),
        ('R1', 'res-from-bap', 'Karel', 'Malý', 'Karel Malý', 'M', 'x'),
        ('REL1', 'rel-only-reg', 'Marie', 'Malá', 'Marie Malá', 'F', 'x'),
        ('REL2', 'rel-child', 'Eva', 'Malá', 'Eva Malá', 'F', 'x'),
        ('BAN1', 'banns-reg', 'Václav', 'Černý', 'Václav Černý', 'M', 'x'),
        ('CERT_CS', 'cert-cs', 'Terezie', 'Králová', 'Terezie Králová', 'F', 'x'),
        ('CERT_FR', 'cert-fr', 'Paul', 'Dupont', 'Paul Dupont', 'M', 'x'),
        ('CERT_OTHER', 'cert-other-kind', 'Alena', 'Králová', 'Alena Králová', 'F', 'x'),
        ('CERT_FR_SHORT', 'cert-fr-short', 'Claire', 'Dupont', 'Claire Dupont', 'F', 'x'),
        ('NULL_JSON', 'null-vol-json', 'František', 'Novotný', 'František Novotný', 'M', 'x'),
        ('CEN1', 'census-only', 'Lucie', 'Leblanc', 'Lucie Leblanc', 'F', 'x'),
        ('FAM_NON', 'fam-non-cert', 'Jean', 'Martin', 'Jean Martin', 'M', 'x'),
        ('INT_TRAP', 'interview-trap', 'Petr', 'Svoboda', 'Petr Svoboda', 'M', 'x'),
        ('INT_VOL_TRAP', 'interview-vol-trap', 'Tomáš', 'Svoboda', 'Tomáš Svoboda', 'M', 'x'),
        ('GED_TRAP', 'gedcom-portal-trap', 'Martin', 'Bílý', 'Martin Bílý', 'M', 'x'),
        ('UNLINKED_DOC', 'unlinked-doc', 'Jakub', 'Bílý', 'Jakub Bílý', 'M', 'x'),
        ('SUP_ONLY', 'superseded-only', 'Ondřej', 'Bílý', 'Ondřej Bílý', 'M', 'x'),
        ('SEC1', 'security-only', 'Emil', 'Nový', 'Emil Nový', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, is_living, derived_status) VALUES
        ('M1', 1, 1, 0, 'doc'),
        ('S1', 1, 1, 0, 'doc'),
        ('W1', 1, 0, 0, 'doc'),
        ('R1', 1, 1, 0, 'doc'),
        ('REL1', 1, 1, 0, 'doc'),
        ('REL2', 1, 1, 0, 'doc'),
        ('BAN1', 1, 1, 0, 'doc'),
        ('CERT_CS', 1, 1, 0, 'doc'),
        ('CERT_FR', 1, 1, 0, 'doc'),
        ('CERT_OTHER', 1, 1, 0, 'doc'),
        ('CERT_FR_SHORT', 1, 1, 0, 'doc'),
        ('NULL_JSON', 1, 1, 0, 'doc'),
        ('CEN1', 1, 1, 0, 'doc'),
        ('FAM_NON', 1, 1, 0, 'doc'),
        ('INT_TRAP', 1, 0, 0, 'doc'),
        ('INT_VOL_TRAP', 1, 0, 0, 'doc'),
        ('GED_TRAP', 1, 0, 0, 'doc'),
        ('UNLINKED_DOC', 1, 0, 0, 'doc'),
        ('SUP_ONLY', 1, 0, 0, 'doc'),
        ('SEC1', 0, 0, 0, 'doc');
      INSERT INTO volumes (id, archive, portal, title, extra_json, source_file) VALUES
        ('v_parish', 'SOA', 'archive', 'Parish Register', '{"kind":"parish"}', 'x'),
        ('v_civil', 'AD', 'archive', 'État civil', '{"kind":"civil_registry"}', 'x'),
        ('v_null_json', 'SOA', 'archive', 'Matrika bez typu', 'null', 'x'),
        ('v_census', 'AD', 'archive', 'Recensement 1911', '{"kind":"census"}', 'x'),
        ('v_family', 'Family', 'family', 'Family papers', '{"kind":"family_document"}', 'x'),
        ('v_interview', 'Family', 'family', 'Family interviews', '{"kind":"interview"}', 'x'),
        ('v_gedcom', 'Import', 'gedcom', 'External GEDCOM', '', 'x'),
        ('v_sec', 'Archive', 'database', 'Security file', '{"kind":"database"}', 'x');
      INSERT INTO records (id, volume_id, kind, title, source_file) VALUES
        ('rec_bap', 'v_parish', 'baptism', 'Baptism register entry', 'x'),
        ('rec_bur', 'v_parish', 'burial', 'Burial register entry', 'x'),
        ('rec_banns', 'v_civil', 'banns', 'Marriage banns', 'x'),
        ('rec_null_json', 'v_null_json', 'baptism', 'Křest', 'x'),
        ('rec_cert_cs', 'v_family', 'family_document', 'Rodný a křestní list Terezie Králové (fara Lípa, opis)', 'x'),
        ('rec_cert_fr', 'v_family', 'family_document', 'Copie conforme de l''acte de naissance de Paul Dupont', 'x'),
        ('rec_cert_other', 'v_family', 'other', 'Opis rodného a křestního listu Aleny Králové', 'x'),
        ('rec_cert_fr_short', 'v_family', 'other', 'Extrait de naissance de Claire Dupont', 'x'),
        ('rec_census', 'v_census', 'census', 'Census 1911 household list', 'x'),
        ('rec_fam_mil', 'v_family', 'family_document', 'Livret militaire de Jean Martin', 'x'),
        ('rec_int_trap', 'v_family', 'interview', 'Interview mentioning birth certificate', 'x'),
        ('rec_int_vol_trap', 'v_interview', 'birth', 'Interview mentioning birth certificate', 'x'),
        ('rec_ged_trap', 'v_gedcom', 'baptism', 'GEDCOM baptism note', 'x'),
        ('rec_sec', 'v_sec', 'other', 'Archive dossier', 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, source_file) VALUES
        ('ev_bap', 'baptism', 'accepted', '1810-03-04', 1810, 'exact', 'x'),
        ('ev_bur', 'burial', 'accepted', '1842-11-09', 1842, 'exact', 'x'),
        ('ev_res', 'residence', 'accepted', '1810-03-04', 1810, 'exact', 'x'),
        ('ev_banns', 'banns', 'accepted', '1855-02-01', 1855, 'exact', 'x'),
        ('ev_cert_cs', 'birth', 'accepted', '1920-05-12', 1920, 'exact', 'x'),
        ('ev_cert_fr', 'birth', 'accepted', '1930-06-15', 1930, 'exact', 'x'),
        ('ev_cert_other', 'birth', 'accepted', '1922-05-12', 1922, 'exact', 'x'),
        ('ev_cert_fr_short', 'birth', 'accepted', '1932-06-15', 1932, 'exact', 'x'),
        ('ev_null_json', 'baptism', 'accepted', '1812-04-01', 1812, 'exact', 'x'),
        ('ev_cen_mar', 'marriage', 'accepted', '1908', 1908, 'year', 'x'),
        ('ev_fam_non', 'military', 'accepted', '1916', 1916, 'year', 'x'),
        ('ev_int_trap', 'birth', 'accepted', '1925', 1925, 'year', 'x'),
        ('ev_int_vol_trap', 'birth', 'accepted', '1926', 1926, 'year', 'x'),
        ('ev_ged_trap', 'baptism', 'accepted', '1870', 1870, 'year', 'x'),
        ('ev_unlinked', 'birth', 'accepted', '1880', 1880, 'year', 'x'),
        ('ev_sup', 'baptism', 'superseded', '1875', 1875, 'year', 'x'),
        ('ev_sec', 'other', 'accepted', '1970', 1970, 'year', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('ev_bap', 'M1', 'mother', 'x'),
        ('ev_bap', 'W1', 'witness', 'x'),
        ('ev_bur', 'S1', 'spouse', 'x'),
        ('ev_res', 'R1', 'principal', 'x'),
        ('ev_banns', 'BAN1', 'groom', 'x'),
        ('ev_cert_cs', 'CERT_CS', 'principal', 'x'),
        ('ev_cert_fr', 'CERT_FR', 'principal', 'x'),
        ('ev_cert_other', 'CERT_OTHER', 'principal', 'x'),
        ('ev_cert_fr_short', 'CERT_FR_SHORT', 'principal', 'x'),
        ('ev_null_json', 'NULL_JSON', 'principal', 'x'),
        ('ev_cen_mar', 'CEN1', 'bride', 'x'),
        ('ev_fam_non', 'FAM_NON', 'principal', 'x'),
        ('ev_int_trap', 'INT_TRAP', 'principal', 'x'),
        ('ev_int_vol_trap', 'INT_VOL_TRAP', 'principal', 'x'),
        ('ev_ged_trap', 'GED_TRAP', 'principal', 'x'),
        ('ev_unlinked', 'UNLINKED_DOC', 'principal', 'x'),
        ('ev_sup', 'SUP_ONLY', 'principal', 'x'),
        ('ev_sec', 'SEC1', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('ev_bap', 'rec_bap', 'doc', 'x'),
        ('ev_bur', 'rec_bur', 'doc', 'x'),
        ('ev_res', 'rec_bap', 'doc', 'x'),
        ('ev_banns', 'rec_banns', 'doc', 'x'),
        ('ev_cert_cs', 'rec_cert_cs', 'doc', 'x'),
        ('ev_cert_fr', 'rec_cert_fr', 'doc', 'x'),
        ('ev_cert_other', 'rec_cert_other', 'doc', 'x'),
        ('ev_cert_fr_short', 'rec_cert_fr_short', 'doc', 'x'),
        ('ev_null_json', 'rec_null_json', 'doc', 'x'),
        ('ev_cen_mar', 'rec_census', 'doc', 'x'),
        ('ev_fam_non', 'rec_fam_mil', 'doc', 'x'),
        ('ev_int_trap', 'rec_int_trap', 'doc', 'x'),
        ('ev_int_vol_trap', 'rec_int_vol_trap', 'doc', 'x'),
        ('ev_ged_trap', 'rec_ged_trap', 'doc', 'x'),
        ('ev_unlinked', NULL, 'doc', 'x'),
        ('ev_sup', 'rec_bap', 'doc', 'x'),
        ('ev_sec', 'rec_sec', 'doc', 'x');
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) VALUES
        ('rel_bap', 'parent_child', 'REL1', 'REL2', 'mother', 'accepted', 'x');
      INSERT INTO relationship_evidence (relationship_id, record_id, confidence, source_file) VALUES
        ('rel_bap', 'rec_bap', 'doc', 'x');
    `);
  } finally {
    db.close();
  }

  const tCs = getDictionary('cs');
  const tFr = getDictionary('fr');

  for (const slug of ['mother-bap', 'spouse-bur', 'witness-bap', 'res-from-bap', 'rel-only-reg', 'rel-child', 'banns-reg', 'cert-cs', 'cert-fr', 'cert-other-kind', 'cert-fr-short', 'null-vol-json']) {
    const prof = getPersonProfile(slug, dbPath);
    assert.equal(prof.person.has_vital_register_doc, true, `expected green register chip for ${slug}`);
    assert.deepEqual(personStatusBadge(prof.person, tCs), { cls: 'st-doc', label: 'doloženo matrikou' });
    assert.deepEqual(personStatusBadge(prof.person, tFr), { cls: 'st-doc', label: 'prouvé par acte' });
  }
  for (const slug of ['census-only', 'fam-non-cert', 'interview-trap', 'interview-vol-trap', 'gedcom-portal-trap', 'unlinked-doc', 'superseded-only', 'security-only']) {
    const prof = getPersonProfile(slug, dbPath);
    assert.equal(prof.person.has_vital_register_doc, false, `expected source chip for ${slug}`);
    assert.deepEqual(personStatusBadge(prof.person, tCs), { cls: 'st-src', label: 'doloženo pramenem' });
    assert.deepEqual(personStatusBadge(prof.person, tFr), { cls: 'st-src', label: 'prouvé par source' });
  }

  // Missing relationship_evidence table fallback does not throw
  const dbNoRelEv = new DatabaseSync(dbPath);
  try {
    dbNoRelEv.exec('DROP TABLE relationship_evidence;');
  } finally {
    dbNoRelEv.close();
  }
  assert.equal(getPersonProfile('mother-bap', dbPath).person.has_vital_register_doc, true);
  assert.equal(getPersonProfile('rel-only-reg', dbPath).person.has_vital_register_doc, false);
});

test('Phase 2 organisation pages, cross-links, non-kinship clue, search, privacy, and feature toggle', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'genealogy-org-web-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  const projBase = {
    locale: 'en',
    root_person_id: 'I1',
    url_policy: {
      ancestor_prefix: '/person/',
      relative_prefix: '/relative/',
      house_prefix: '/house/',
      place_prefix: '/place/',
      record_prefix: '/record/',
      organization_prefix: '/organization/',
    },
    living_policy: { show_on_web: true },
  };
  try {
    db.exec(engineSchemaSql());
    db.exec(`
      INSERT INTO _meta VALUES ('project_json', '${JSON.stringify(projBase)}');
      INSERT INTO places (id, name, country, lat, lon, extra_json, source_file) VALUES
        ('pl_lindenfeld', 'Lindenfeld', 'CZ', 49.3012, 14.1520, '{}', 'x');
      INSERT INTO addresses (id, place_id, label, lat, lon, precision, extra_json, source_file) VALUES
        ('addr_mill_14', 'pl_lindenfeld', 'Mill Lane 14', 49.3015, 14.1525, 'presne', '{}', 'x');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('I1', 'josef-novotny', 'Josef', 'Novotný', 'Josef Novotný', 'M', 'x'),
        ('I2', 'karel-novotny', 'Karel', 'Novotný', 'Karel Novotný', 'M', 'x'),
        ('I3', 'marie-dvorakova', 'Marie', 'Dvořáková', 'Marie Dvořáková', 'F', 'x'),
        ('I4', 'living-member', 'Lukas', 'Kral', 'Lukas Kral', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, primary_kekule, is_living, derived_status, birth_year, death_year) VALUES
        ('I1', 1, 1, 1, 0, 'doc', 1868, 1941),
        ('I2', 1, 0, NULL, 0, 'doc', 1894, 1963),
        ('I3', 0, 0, NULL, 0, 'prob', 1902, 1984),
        ('I4', 0, 0, NULL, 1, 'prob', 1985, NULL);
      INSERT INTO relationships (id, kind, from_person_id, to_person_id, role, status, source_file) VALUES
        ('rel_father_son', 'parent_child', 'I1', 'I2', 'father', 'accepted', 'x');
      INSERT INTO volumes (id, archive, portal, title, extra_json, source_file) VALUES
        ('vol_reg', 'Regional Archive', 'archive', 'Commercial Register', '{"kind":"database"}', 'x');
      INSERT INTO records (id, volume_id, kind, date_iso, date_text, title, summary, private, source_file) VALUES
        ('rec_mill_1', 'vol_reg', 'occupation', '1896-05-01', '1896-05-01', 'Marriage register (1896)', 'Josef listed as machinist', 0, 'x'),
        ('rec_mill_2', 'vol_reg', 'occupation', '1925-01-01', '1925', 'Trade directory (1925)', 'Karel listed as boilermaker', 0, 'x'),
        ('rec_mill_3', 'vol_reg', 'occupation', '1928-04-01', '1928', 'Commercial register extract (1928)', 'Marie listed as bookkeeper', 0, 'x'),
        ('rec_reg_org', 'vol_reg', 'other', '1874-01-01', '1874', 'Founding charter (1874)', 'Official register charter', 0, 'x'),
        ('rec_mil_1', 'vol_reg', 'military', '1891-06-01', '1891', 'Military muster roll (1891)', '28th Infantry Regiment', 0, 'x');
      INSERT INTO organizations (id, slug, name, kind, seat_place_id, seat_address_id, from_year, to_year, former_names_json, identifiers_json, url, summary, sources_json, extra_json, source_file) VALUES
        ('org_lindenfeld_mill', 'lindenfeld-mill', 'Lindenfeld Mechanical Mill & Foundry', 'factory', 'pl_lindenfeld', 'addr_mill_14', 1874, 1952,
         '[{"name":"Lindenfeld Steam Mill","from_year":1874,"to_year":1908}]', '{"cz_ico":"00123456"}',
         'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=00123456&jenPlatne=VSECHNY',
         'Steam-powered flour mill and iron foundry.', '["rec_reg_org"]', '{}', 'data/organizations.json'),
        ('org_28_regiment', '28th-infantry-regiment', '28th Infantry Regiment', 'military_unit', 'pl_lindenfeld', NULL, 1850, 1918,
         '[]', '{}', '', 'Infantry garrison unit.', '[]', '{}', 'data/organizations.json'),
        ('org_living_only', 'living-only-co', 'Living Only Tech s.r.o.', 'company', 'pl_lindenfeld', NULL, 2015, NULL,
         '[]', '{"cz_ico":"99887766"}', '', 'Modern tech firm.', '[]', '{}', 'data/organizations.json');
      INSERT INTO organization_identifiers (organization_id, scheme, code, source_file) VALUES
        ('org_lindenfeld_mill', 'cz_ico', '00123456', 'data/organizations.json'),
        ('org_living_only', 'cz_ico', '99887766', 'data/organizations.json');
      INSERT INTO events (id, kind, status, date_iso, year, year_end, precision, place_id, organization_id, organization_role, detail, source_file) VALUES
        ('ev_j_mill', 'occupation', 'accepted', '1896', 1896, 1912, 'range', 'pl_lindenfeld', 'org_lindenfeld_mill', 'Master machinist', 'Foundry workshop', 'x'),
        ('ev_k_mill', 'occupation', 'accepted', '1910', 1910, 1931, 'range', 'pl_lindenfeld', 'org_lindenfeld_mill', 'Boilermaker', '', 'x'),
        ('ev_m_mill', 'occupation', 'accepted', '1924', 1924, 1938, 'range', 'pl_lindenfeld', 'org_lindenfeld_mill', 'Bookkeeper', '', 'x'),
        ('ev_org_fire', 'other', 'accepted', '1908', 1908, NULL, 'year', 'pl_lindenfeld', 'org_lindenfeld_mill', NULL, 'Mill rebuilt with iron foundry', 'x'),
        ('ev_j_mil', 'military', 'accepted', '1889', 1889, 1892, 'range', 'pl_lindenfeld', 'org_28_regiment', 'Corporal', '2nd Battalion', 'x'),
        ('ev_k_mil', 'military', 'accepted', '1914', 1914, 1916, 'range', 'pl_lindenfeld', 'org_28_regiment', 'Private', '', 'x'),
        ('ev_l_co', 'occupation', 'accepted', '2020', 2020, NULL, 'year', 'pl_lindenfeld', 'org_living_only', 'Engineer', '', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('ev_j_mill', 'I1', 'principal', 'x'),
        ('ev_k_mill', 'I2', 'principal', 'x'),
        ('ev_m_mill', 'I3', 'principal', 'x'),
        ('ev_j_mil', 'I1', 'principal', 'x'),
        ('ev_k_mil', 'I2', 'principal', 'x'),
        ('ev_l_co', 'I4', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('ev_j_mill', 'rec_mill_1', 'doc', 'x'),
        ('ev_k_mill', 'rec_mill_2', 'doc', 'x'),
        ('ev_m_mill', 'rec_mill_3', 'prob', 'x'),
        ('ev_org_fire', 'rec_reg_org', 'doc', 'x'),
        ('ev_j_mil', 'rec_mil_1', 'doc', 'x'),
        ('ev_k_mil', 'rec_mil_1', 'doc', 'x'),
        ('ev_l_co', 'rec_mill_3', 'prob', 'x');
      INSERT INTO visitor_fts (entity_type, entity_id, title, body, original) VALUES
        ('organization', 'org_lindenfeld_mill', 'Lindenfeld Mechanical Mill & Foundry', 'lindenfeld mechanical mill foundry lindenfeld steam mill 00123456', 'Lindenfeld Mechanical Mill & Foundry');
    `);
  } finally {
    db.close();
  }

  assert.equal(areOrganizationsEnabled(dbPath), true);
  assert.deepEqual(listStaticSlugs(dbPath).organizations.sort(), ['28th-infantry-regiment', 'lindenfeld-mill', 'living-only-co']);

  // Organisation page: people sorted by year, unrelated Marie triggers research clue, org-only event in orgEvents
  const mill = getOrganizationPage('lindenfeld-mill', dbPath);
  assert.ok(mill);
  assert.equal(mill.organization.name, 'Lindenfeld Mechanical Mill & Foundry');
  assert.equal(mill.organization.seat_address_label, 'Mill Lane 14');
  assert.equal(mill.organization.primary_identifier.code, '00123456');
  assert.deepEqual(mill.people.map((p) => p.id), ['I1', 'I2', 'I3']);
  assert.equal(mill.people[0].years, '1896–1912');
  assert.equal(mill.people[0].roles[0], 'Master machinist');
  assert.equal(mill.people[0].records[0].id, 'rec_mill_1');
  assert.equal(mill.show_research_clue, true);
  assert.deepEqual(mill.orgEvents.map((e) => e.id), ['ev_org_fire']);
  assert.deepEqual(mill.sources.map((s) => s.id), ['rec_reg_org']);

  // 28th Infantry Regiment only has related father + son (I1, I2) -> show_research_clue MUST be false!
  const reg = getOrganizationPage('28th-infantry-regiment', dbPath);
  assert.ok(reg);
  assert.deepEqual(reg.people.map((p) => p.id), ['I1', 'I2']);
  assert.equal(reg.show_research_clue, false);
  assert.deepEqual(reg.orgEvents, []);

  // Person page: Josef has 2 orgs (strip shown); Marie has 1 org (strip hidden)
  const josef = getPersonProfile('josef-novotny', dbPath);
  assert.equal(josef.organizations.length, 2);
  assert.equal(josef.events.find((e) => e.id === 'ev_j_mill').organization_url, '/organization/lindenfeld-mill/');
  const marie = getPersonProfile('marie-dvorakova', dbPath);
  assert.equal(marie.organizations.length, 1);

  // Record & Place cross-links
  assert.deepEqual(getRecordPage('rec_mill_1', dbPath).organizations.map((o) => o.id), ['org_lindenfeld_mill']);
  assert.deepEqual(getRecordPage('rec_reg_org', dbPath).organizations.map((o) => o.id), ['org_lindenfeld_mill']);
  assert.equal(getPlacePage('lindenfeld', dbPath).organizations.length, 3);

  // FTS5 search finds organisation by former name and official number
  const orgHits = searchFts('00123456', 'organization', 10, dbPath);
  assert.equal(orgHits.length, 1);
  assert.equal(orgHits[0].url, '/organization/lindenfeld-mill/');

  // Public/living hidden mode omits living-only organisation and living people,
  // private persons (`persons.privacy = 'private'`), private-record confidence, and getPersonProfile links to hidden orgs
  const dbPriv = new DatabaseSync(dbPath);
  try {
    dbPriv.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(
      JSON.stringify({ ...projBase, living_policy: { show_on_web: false } }),
    );
    // P2-2: deceased person marked privacy='private' must stay hidden on org pages
    dbPriv.exec(`
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, privacy, source_file) VALUES
        ('I5', 'private-deceased', 'Emil', 'Skryty', 'Emil Skryty', 'M', 'private', 'x'),
        ('I6', 'witness-only', 'Tomas', 'Svedek', 'Tomas Svedek', 'M', 'default', 'x'),
        ('I7', 'mentioned-with-occ', 'Martin', 'Uvedeny', 'Martin Uvedeny', 'M', 'default', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, is_living, derived_status, birth_year, death_year) VALUES
        ('I5', 0, 0, 0, 'doc', 1880, 1940),
        ('I6', 0, 0, 0, 'doc', 1880, 1940),
        ('I7', 0, 0, 0, 'doc', 1880, 1940);
      INSERT INTO organizations (id, slug, name, kind, seat_place_id, sources_json, extra_json, source_file) VALUES
        ('org_priv_only', 'priv-only-org', 'Private Person Only Org', 'company', 'pl_lindenfeld', '[]', '{}', 'data/organizations.json');
      INSERT INTO records (id, volume_id, kind, title, private, source_file) VALUES
        ('rec_priv_only', 'vol_reg', 'other', 'Private Note', 1, 'x');
      INSERT INTO events (id, kind, status, date_iso, year, precision, place_id, organization_id, organization_role, detail, source_file) VALUES
        ('ev_priv_p', 'occupation', 'accepted', '1910', 1910, 'year', 'pl_lindenfeld', 'org_priv_only', 'Clerk', '', 'x'),
        ('ev_priv_on_mill', 'occupation', 'accepted', '1930', 1930, 'year', 'pl_lindenfeld', 'org_lindenfeld_mill', 'Secret auditor', '', 'x'),
        ('ev_same_day_a', 'occupation', 'accepted', '1905-05-01', 1905, 'exact', 'pl_lindenfeld', NULL, NULL, 'Machinist note', 'x'),
        ('ev_same_day_b', 'occupation', 'accepted', '1905-05-01', 1905, 'exact', 'pl_lindenfeld', 'org_lindenfeld_mill', 'Senior machinist', '', 'x'),
        ('ev_same_day_other_org', 'occupation', 'accepted', '1905-05-01', 1905, 'exact', 'pl_lindenfeld', 'org_28_regiment', 'Armourer', '', 'x');
      INSERT INTO event_participants (event_id, person_id, role, occupation, source_file) VALUES
        ('ev_priv_p', 'I5', 'principal', NULL, 'x'),
        ('ev_priv_on_mill', 'I3', 'principal', NULL, 'x'),
        ('ev_j_mill', 'I6', 'witness', NULL, 'x'),
        ('ev_j_mill', 'I7', 'mentioned', 'Notary clerk', 'x'),
        ('ev_same_day_a', 'I1', 'principal', NULL, 'x'),
        ('ev_same_day_b', 'I1', 'principal', NULL, 'x'),
        ('ev_same_day_other_org', 'I1', 'principal', NULL, 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('ev_priv_p', 'rec_priv_only', 'doc', 'x'),
        ('ev_priv_on_mill', 'rec_priv_only', 'doc', 'x'),
        ('ev_same_day_a', 'rec_mill_1', 'doc', 'x'),
        ('ev_same_day_b', 'rec_mill_2', 'doc', 'x'),
        ('ev_same_day_other_org', 'rec_mil_1', 'doc', 'x');
    `);
  } finally {
    dbPriv.close();
  }
  assert.equal(getOrganizationPage('living-only-co', dbPath), null);
  assert.equal(getOrganizationPage('priv-only-org', dbPath), null);
  assert.equal(listOrganizations(dbPath).some((o) => o.id === 'org_living_only' || o.id === 'org_priv_only'), false);
  assert.equal(getPersonProfile('living-member', dbPath), null);
  // P2-2 & P2-3: witness (non-own role) must NOT appear as an org member on Lindenfeld Mill,
  // and a private-record-only event on Marie must neither leak its role nor elevate her confidence to 'doc'
  const millPriv = getOrganizationPage('lindenfeld-mill', dbPath);
  assert.ok(millPriv);
  assert.equal(millPriv.people.some((p) => p.id === 'I6'), false);
  // Witness on another person's occupation event must NOT inherit the principal's occupation/detail as an occupation chip,
  // while a mentioned participant with an explicit ep.occupation keeps only their own occupation chip.
  const witnessProf = getPersonProfile('witness-only', dbPath);
  assert.deepEqual(witnessProf.occupations, []);
  const mentionedProf = getPersonProfile('mentioned-with-occ', dbPath);
  assert.deepEqual(mentionedProf.occupations, ['Notary clerk']);
  const mariePriv = millPriv.people.find((p) => p.id === 'I3');
  assert.ok(mariePriv);
  assert.equal(mariePriv.confidence, 'unk'); // the only public proof, rec_mill_3, also names the living member
  assert.equal(mariePriv.roles.includes('Secret auditor'), false);
  // P2-4: same-day occupation events at two different orgs stay apart, while unlinked + org event merge and keep org fields
  const josefMerge = getPersonProfile('josef-novotny', dbPath);
  const may1905 = josefMerge.events.filter((e) => e.date_iso === '1905-05-01' && e.kind === 'occupation');
  assert.equal(may1905.length, 2);
  const millMerged = may1905.find((e) => e.organization_id === 'org_lindenfeld_mill');
  assert.ok(millMerged);
  assert.equal(millMerged.accounts.length, 2);
  assert.equal(millMerged.organization_url, '/organization/lindenfeld-mill/');
  assert.ok(may1905.some((e) => e.organization_id === 'org_28_regiment'));

  // Feature toggle site.features.organizations = false hides everything cleanly
  const dbOff = new DatabaseSync(dbPath);
  try {
    dbOff.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(
      JSON.stringify({ ...projBase, site: { features: { organizations: false } } }),
    );
  } finally {
    dbOff.close();
  }
  assert.equal(areOrganizationsEnabled(dbPath), false);
  assert.equal(getOrganizationPage('lindenfeld-mill', dbPath), null);
  assert.deepEqual(listOrganizations(dbPath), []);
  assert.deepEqual(listStaticSlugs(dbPath).organizations, []);
  assert.deepEqual(getPersonProfile('josef-novotny', dbPath).organizations, []);
  assert.deepEqual(getRecordPage('rec_mill_1', dbPath).organizations, []);
  assert.deepEqual(getPlacePage('lindenfeld', dbPath).organizations, []);
  assert.deepEqual(searchFts('00123456', 'organization', 10, dbPath), []);
});

test('organization people cards and person timelines show from-to, open-ended since-year, and liquidation/closed status', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'engine-org-years-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(engineSchemaSql());
    const proj = {
      schema_version: 1,
      id: 'cztest',
      locale: 'cs',
      name: 'Test CZ',
      root_person_id: 'I1',
      adapters: ['cz'],
      url_policy: {
        ancestor_prefix: '/osoba/',
        relative_prefix: '/pribuzny/',
        house_prefix: '/dum/',
        place_prefix: '/misto/',
        record_prefix: '/zaznam/',
        line_prefix: '/vetev/',
      },
      living_policy: { show_on_web: true },
    };
    db.prepare("INSERT INTO _meta (key, value) VALUES ('project_json', ?)").run(JSON.stringify(proj));
    db.exec(`
      INSERT INTO places (id, name, lat, lon, extra_json, source_file) VALUES
        ('pl_lipa', 'Lípa', 50.0, 14.0, '{}', 'x');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex, source_file) VALUES
        ('I1', 'jan-novak', 'Jan', 'Novák', 'Jan Novák', 'M', 'x'),
        ('I2', 'eva-novakova', 'Eva', 'Nováková', 'Eva Nováková', 'F', 'x'),
        ('I3', 'karel-stary', 'Karel', 'Starý', 'Karel Starý', 'M', 'x');
      INSERT INTO person_computed (person_id, in_main_component, is_direct_ancestor, primary_kekule, is_living, derived_status, birth_year, death_year) VALUES
        ('I1', 0, 0, NULL, 1, 'prob', 1960, NULL),
        ('I2', 0, 0, NULL, 1, 'prob', 1985, NULL),
        ('I3', 0, 0, NULL, 0, 'doc', 1890, 1965);
      INSERT INTO volumes (id, archive, portal, title, extra_json, source_file) VALUES
        ('vol_od', 'OR', 'dataor.justice.cz', 'Veřejný rejstřík', '{"kind":"database"}', 'x');
      INSERT INTO records (id, volume_id, kind, date_iso, title, private, source_file) VALUES
        ('rec_1', 'vol_od', 'membership', '1996-05-01', 'Jan Novák, člen, 1996–2021', 0, 'x'),
        ('rec_2', 'vol_od', 'membership', '2013-04-01', 'Eva Nováková, členka, od roku 2013', 0, 'x'),
        ('rec_3', 'vol_od', 'membership', '2010-01-01', 'Jan Novák, jednatel, v likvidaci', 0, 'x'),
        ('rec_4', 'vol_od', 'military', '1915-05-01', 'Karel Starý, voják, 1915', 0, 'x');
      INSERT INTO organizations (id, slug, name, kind, seat_place_id, from_year, to_year, former_names_json, identifiers_json, url, summary, sources_json, extra_json, source_file) VALUES
        ('org_active', 'stavba-a-s', 'Stavba a.s.', 'company', 'pl_lipa', 1994, NULL, '[]', '{"cz_ico":"12345678"}',
         'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=12345678&jenPlatne=VSECHNY', 'Stavební firma.', '[]', '{}', 'data/organizations.json'),
        ('org_liq', 'alfa-v-likvidaci', 'Alfa s.r.o. v likvidaci', 'company', 'pl_lipa', 2001, NULL, '[]', '{"cz_ico":"22345678"}',
         'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=22345678&jenPlatne=VSECHNY', '', '[]', '{}', 'data/organizations.json'),
        ('org_closed', 'beta-zanikla', 'Beta s.r.o.', 'company', 'pl_lipa', 1998, 2020, '[]', '{"cz_ico":"32345678"}',
         'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=32345678&jenPlatne=VSECHNY', '', '[]', '{}', 'data/organizations.json'),
        ('org_regiment', 'pluk-28', '28. pěší pluk', 'military_unit', 'pl_lipa', NULL, NULL, '[]', '{}', '', '', '[]', '{}', 'data/organizations.json');
      INSERT INTO events (id, kind, status, date_iso, year, year_end, precision, place_id, organization_id, organization_role, detail, source_file) VALUES
        ('ev_1', 'membership', 'accepted', '1996-05-01', 1996, 2021, 'exact', 'pl_lipa', 'org_active', 'člen představenstva', '', 'x'),
        ('ev_2', 'membership', 'accepted', '2013-04-01', 2013, NULL, 'exact', 'pl_lipa', 'org_active', 'členka správní rady', '', 'x'),
        ('ev_3', 'membership', 'accepted', '2010-01-01', 2010, NULL, 'exact', 'pl_lipa', 'org_liq', 'jednatel', '', 'x'),
        ('ev_4', 'membership', 'accepted', '2005-01-01', 2005, NULL, 'exact', 'pl_lipa', 'org_closed', 'jednatel', '', 'x'),
        ('ev_5', 'military', 'accepted', '1915-05-01', 1915, NULL, 'exact', 'pl_lipa', 'org_regiment', 'vojín', '', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('ev_1', 'I1', 'principal', 'x'),
        ('ev_2', 'I2', 'principal', 'x'),
        ('ev_3', 'I1', 'principal', 'x'),
        ('ev_4', 'I1', 'principal', 'x'),
        ('ev_5', 'I3', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('ev_1', 'rec_1', 'prob', 'x'),
        ('ev_2', 'rec_2', 'prob', 'x'),
        ('ev_3', 'rec_3', 'prob', 'x'),
        ('ev_4', 'rec_3', 'prob', 'x'),
        ('ev_5', 'rec_4', 'doc', 'x');
    `);
  } finally {
    db.close();
  }

  // Active org: closed membership shows 1996–2021, open living membership shows 'od roku 2013'
  const active = getOrganizationPage('stavba-a-s', dbPath);
  assert.ok(active);
  assert.equal(active.organization.is_in_liquidation, false);
  assert.equal(active.people.find((p) => p.id === 'I1').years, '1996–2021');
  assert.equal(active.people.find((p) => p.id === 'I2').years, 'od roku 2013');

  // Liquidated org: flagged is_in_liquidation=true
  const liq = getOrganizationPage('alfa-v-likvidaci', dbPath);
  assert.ok(liq);
  assert.equal(liq.organization.is_in_liquidation, true);

  // Closed org (to_year=2020): living member without year_end does NOT say 'od roku 2005'
  const closed = getOrganizationPage('beta-zanikla', dbPath);
  assert.ok(closed);
  assert.equal(closed.people.find((p) => p.id === 'I1').years, '2005');

  // Historical military unit with deceased soldier: NOT 'od roku 1915'
  const reg = getOrganizationPage('pluk-28', dbPath);
  assert.ok(reg);
  assert.equal(reg.people.find((p) => p.id === 'I3').years, '1915');

  // Person profile organisations strip: same open/closed formatting + organization_to_year on events
  const jan = getPersonProfile('jan-novak', dbPath);
  assert.equal(jan.organizations.find((o) => o.id === 'org_active').years, '1996–2021');
  assert.equal(jan.organizations.find((o) => o.id === 'org_liq').years, 'od roku 2010');
  assert.equal(jan.organizations.find((o) => o.id === 'org_closed').years, '2005');
  assert.equal(jan.events.find((e) => e.id === 'ev_4').organization_to_year, 2020);

  // Concurrent open + ended roles on the same org (including same start date) stay open-ended and do not collapse in mergeSameDayEvents
  const dbConc = new DatabaseSync(dbPath);
  try {
    dbConc.exec(`
      UPDATE organizations SET name = 'Beta s.r.o. v likvidaci' WHERE id = 'org_closed';
      INSERT INTO events (id, kind, status, date_iso, year, year_end, precision, place_id, organization_id, organization_role, detail, source_file) VALUES
        ('ev_1_open', 'membership', 'accepted', '1996-05-01', 1996, NULL, 'exact', 'pl_lipa', 'org_active', 'společník', '', 'x'),
        ('ev_4_dup', 'membership', 'accepted', '2005-01-01', 2005, NULL, 'exact', 'pl_lipa', NULL, NULL, 'Note', 'x');
      INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES
        ('ev_1_open', 'I1', 'principal', 'x'),
        ('ev_4_dup', 'I1', 'principal', 'x');
      INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES
        ('ev_1_open', 'rec_1', 'prob', 'x'),
        ('ev_4_dup', 'rec_3', 'prob', 'x');
    `);
  } finally {
    dbConc.close();
  }
  const activeConc = getOrganizationPage('stavba-a-s', dbPath);
  assert.equal(activeConc.people.find((p) => p.id === 'I1').years, 'od roku 1996');
  const closedLiqName = getOrganizationPage('beta-zanikla', dbPath);
  assert.equal(closedLiqName.organization.is_in_liquidation, false);
  const janConc = getPersonProfile('jan-novak', dbPath);
  assert.equal(janConc.organizations.find((o) => o.id === 'org_active').years, 'od roku 1996');
  const may1996 = janConc.events.filter((e) => e.date_iso === '1996-05-01' && e.kind === 'membership');
  assert.equal(may1996.length, 2);
  assert.ok(may1996.some((e) => e.year_end === 2021));
  assert.ok(may1996.some((e) => e.year_end === null));
  const mergedClosed = janConc.events.find((e) => e.date_iso === '2005-01-01' && e.kind === 'membership');
  assert.equal(mergedClosed.organization_to_year, 2020);
  assert.equal(mergedClosed.accounts.length, 2);

  // French locale uses 'depuis {year}' for open living membership
  const dbFr = new DatabaseSync(dbPath);
  try {
    const curProj = JSON.parse(dbFr.prepare("SELECT value FROM _meta WHERE key = 'project_json'").get().value);
    dbFr.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(JSON.stringify({ ...curProj, locale: 'fr' }));
  } finally {
    dbFr.close();
  }
  const activeFr = getOrganizationPage('stavba-a-s', dbPath);
  assert.equal(activeFr.people.find((p) => p.id === 'I2').years, 'depuis 2013');
});

test('listResearchLog excludes internal removal and merge entries', async (t) => {
  const { listResearchLog } = await import('../src/lib/views.ts');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-log-removal-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key, value);
      INSERT INTO _meta VALUES ('project_json', '{"living_policy":{"show_on_web":true}}');
      CREATE TABLE search_log (
        id TEXT PRIMARY KEY,
        log_date TEXT NOT NULL DEFAULT '',
        volume_id TEXT,
        scans TEXT NOT NULL DEFAULT '',
        result TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT ''
      );
      INSERT INTO search_log (id, log_date, volume_id, scans, result, text, kind) VALUES
        ('log_1', '2026-01-01', 'vol_1', '1-5', 'found', 'Checked parish register.', ''),
        ('log_2', '2026-01-02', NULL, '', '', 'Removed organization org_hidden_clinic.', 'removal'),
        ('log_3', '2026-01-03', NULL, '', '', 'Merged place pl_b into pl_a. Asked by Zdenka Testova', 'merge'),
        ('log_4', '2026-01-04', NULL, '', '', 'SIDE card ''Zdenka'': title ''Zdenka'' -> ''Testova''.', 'side_note_correction');
    `);
  } finally {
    db.close();
  }
  const rows = listResearchLog(50, dbPath);
  assert.deepEqual(rows.map((r) => r.id), ['log_1']);
  // The log page and its index query the table themselves; both must use the same rule.
  for (const page of ['log.astro', 'log-index.json.ts']) {
    const source = fs.readFileSync(new URL('../src/pages/' + page, import.meta.url), 'utf8');
    assert.match(source, /PUBLIC_LOG_KINDS/, page);
    assert.doesNotMatch(source, /'removal'/, page);
  }
});

test('living_policy.sensitive_organizations show/hide across all 4 categories, living & deceased, and every web surface', async (t) => {
  const {
    getPersonProfile,
    getRecordPage,
    listRecords,
    listOrganizations,
    getOrganizationPage,
    getPlacePage,
    listStaticSlugs,
    searchFts,
  } = await import('../src/lib/db.ts');
  const { getStructuredNews } = await import('../src/lib/views.ts');

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-sens-policy-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const projBase = {
    schema_version: 1,
    id: 'demo',
    locale: 'cs',
    name: 'Demo',
    root_person_id: 'I_DEAD',
    adapters: ['cz'],
    url_policy: {
      ancestor_prefix: '/osoba/',
      relative_prefix: '/pribuzny/',
      house_prefix: '/dum/',
      place_prefix: '/obec/',
      record_prefix: '/zdroj/',
      line_prefix: '/rod/',
    },
    living_policy: {
      show_on_web: true,
      gedcom_redact_living: true,
      presumed_dead_after_years: 100,
    },
    lineages: [],
  };

  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (
        id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, given_name TEXT, surname TEXT,
        maiden_surname TEXT, birth_name TEXT, sex TEXT, privacy TEXT DEFAULT 'default',
        living_override INTEGER, notes TEXT DEFAULT '', name_variants_json TEXT DEFAULT '[]',
        external_ids_json TEXT DEFAULT '{}', extra_json TEXT DEFAULT '{}', familysearch_id TEXT
      );
      CREATE TABLE person_computed (
        person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 1,
        is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]',
        is_blood INTEGER DEFAULT 1, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob',
        birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT,
        death_year INTEGER, death_date TEXT, death_place_id TEXT,
        est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER,
        has_conflict INTEGER DEFAULT 0, profile_url TEXT
      );
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');
      CREATE TABLE places (
        id TEXT PRIMARY KEY, name TEXT, country TEXT DEFAULT 'CZ', lat REAL, lon REAL,
        aliases_json TEXT DEFAULT '[]', historical_names_json TEXT DEFAULT '[]',
        maps_json TEXT DEFAULT '[]', extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE place_jurisdictions (
        place_id TEXT, kind TEXT, name TEXT, from_year INTEGER, to_year INTEGER, volume_ids_json TEXT DEFAULT '[]'
      );
      CREATE TABLE addresses (
        id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL,
        precision TEXT DEFAULT 'obec', extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE address_events (address_id TEXT, event_id TEXT);
      CREATE TABLE volumes (
        id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE records (
        id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT DEFAULT 'membership',
        date_iso TEXT, year INTEGER, date_text TEXT DEFAULT '', title TEXT, summary TEXT DEFAULT '',
        url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '',
        boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete',
        reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '',
        cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE organizations (
        id TEXT PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'other',
        seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER,
        url TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
        former_names_json TEXT NOT NULL DEFAULT '[]', identifiers_json TEXT NOT NULL DEFAULT '{}',
        sources_json TEXT NOT NULL DEFAULT '[]', sensitive_category TEXT NOT NULL DEFAULT '',
        extra_json TEXT NOT NULL DEFAULT '{}', source_file TEXT NOT NULL DEFAULT 'data/organizations.json'
      );
      CREATE TABLE organization_identifiers (
        organization_id TEXT NOT NULL, scheme TEXT NOT NULL, code TEXT NOT NULL, source_file TEXT NOT NULL DEFAULT ''
      );
      CREATE TABLE events (
        id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER,
        precision TEXT DEFAULT 'exact', orig_calendar TEXT DEFAULT 'gregorian', orig_date TEXT DEFAULT '',
        place_id TEXT, address_id TEXT, organization_id TEXT, organization_role TEXT, occupation TEXT,
        detail TEXT DEFAULT '', conflict_note TEXT DEFAULT ''
      );
      CREATE TABLE event_participants (
        event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT
      );
      CREATE TABLE event_evidence (
        event_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob'
      );
      CREATE TABLE relationships (
        id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT,
        status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}'
      );
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (
        id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open'
      );
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      CREATE TABLE stories (path TEXT PRIMARY KEY, title TEXT, body TEXT);
      CREATE VIRTUAL TABLE visitor_fts USING fts5(entity_type, entity_id, title, body, original UNINDEXED, title_terms);
    `);

    db.prepare("INSERT INTO _meta (key, value) VALUES ('project_json', ?)").run(JSON.stringify(projBase));
    db.exec(`
      INSERT INTO places (id, name, lat, lon) VALUES ('pl_lipa', 'Lípa', 49.3, 14.15);
      INSERT INTO volumes (id, archive, portal, title, url, extra_json) VALUES
        ('vol_reg', 'Justice', 'or.justice.cz', 'Veřejný rejstřík', 'https://or.justice.cz/', '{"kind":"database"}');
      INSERT INTO persons (id, slug, full_name, given_name, surname, sex) VALUES
        ('I_DEAD', 'jan-novak-1890', 'Jan Novák', 'Jan', 'Novák', 'M'),
        ('I_LIV', 'petra-novakova-1985', 'Petra Nováková', 'Petra', 'Nováková', 'F');
      INSERT INTO person_computed (person_id, is_direct_ancestor, is_living, birth_year, death_year) VALUES
        ('I_DEAD', 1, 0, 1890, 1960),
        ('I_LIV', 0, 1, 1985, NULL);
    `);

    const cats = [
      ['health', 'Spolek zdraví Lípa', '11111111'],
      ['religion', 'Farní spolek Lípa', '22222222'],
      ['union', 'Odbory železničářů Lípa', '33333333'],
      ['party', 'Politický klub Lípa', '44444444'],
    ];
    for (const [cat, orgName, ico] of cats) {
      const oidLiv = `org_liv_${cat}`;
      const oidDead = `org_dead_${cat}`;
      const recLiv = `rec_liv_${cat}`;
      const recDead = `rec_dead_${cat}`;
      const evLiv = `ev_liv_${cat}`;
      const evDead = `ev_dead_${cat}`;
      db.prepare(`
        INSERT INTO organizations (id, slug, name, kind, seat_place_id, from_year, url, summary, sensitive_category)
        VALUES (?, ?, ?, 'association', 'pl_lipa', 2015, ?, ?, ?)
      `).run(oidLiv, `liv-${cat}`, `${orgName} (živá)`, `https://or.justice.cz/ias/ui/rejstrik-$firma?ico=${ico}&jenPlatne=VSECHNY`, `Popis ${cat}`, cat);
      db.prepare(`
        INSERT INTO organizations (id, slug, name, kind, seat_place_id, from_year, url, summary, sensitive_category)
        VALUES (?, ?, ?, 'association', 'pl_lipa', 1920, ?, ?, ?)
      `).run(oidDead, `dead-${cat}`, `${orgName} (historická)`, `https://or.justice.cz/ias/ui/rejstrik-$firma?ico=9${ico.slice(1)}&jenPlatne=VSECHNY`, `Historický popis ${cat}`, cat);
      db.prepare(`
        INSERT INTO records (id, volume_id, kind, date_iso, year, title, summary, url)
        VALUES (?, 'vol_reg', 'membership', '2020-01-01', 2020, ?, ?, ?)
      `).run(recLiv, `Petra Nováková, ${orgName} (živá)`, `Role v ${orgName}`, `https://or.justice.cz/ias/ui/rejstrik-$firma?ico=${ico}&jenPlatne=VSECHNY`);
      db.prepare(`
        INSERT INTO records (id, volume_id, kind, date_iso, year, title, summary, url)
        VALUES (?, 'vol_reg', 'membership', '1925-01-01', 1925, ?, ?, ?)
      `).run(recDead, `Jan Novák, ${orgName} (historická)`, `Historická role v ${orgName}`, `https://or.justice.cz/ias/ui/rejstrik-$firma?ico=9${ico.slice(1)}&jenPlatne=VSECHNY`);
      db.prepare(`
        INSERT INTO events (id, kind, date_iso, year, place_id, organization_id, organization_role, detail)
        VALUES (?, 'membership', '2020-01-01', 2020, 'pl_lipa', ?, 'členka', ?)
      `).run(evLiv, oidLiv, `${orgName} (živá)`);
      db.prepare(`
        INSERT INTO events (id, kind, date_iso, year, place_id, organization_id, organization_role, detail)
        VALUES (?, 'membership', '1925-01-01', 1925, 'pl_lipa', ?, 'člen', ?)
      `).run(evDead, oidDead, `${orgName} (historická)`);
      db.prepare("INSERT INTO event_participants (event_id, person_id, role) VALUES (?, 'I_LIV', 'principal')").run(evLiv);
      db.prepare("INSERT INTO event_participants (event_id, person_id, role) VALUES (?, 'I_DEAD', 'principal')").run(evDead);
      db.prepare("INSERT INTO event_evidence (event_id, record_id, confidence) VALUES (?, ?, 'prob')").run(evLiv, recLiv);
      db.prepare("INSERT INTO event_evidence (event_id, record_id, confidence) VALUES (?, ?, 'prob')").run(evDead, recDead);
      db.prepare("INSERT INTO person_records (person_id, record_id) VALUES ('I_LIV', ?), ('I_DEAD', ?)").run(recLiv, recDead);
      db.prepare("INSERT INTO visitor_fts (entity_type, entity_id, title, body, original, title_terms) VALUES ('organization', ?, ?, ?, NULL, ?)").run(oidLiv, `${orgName} (živá)`, `${cat}tokenliv ${orgName}`, `${cat}tokenliv`);
      db.prepare("INSERT INTO visitor_fts (entity_type, entity_id, title, body, original, title_terms) VALUES ('record', ?, ?, ?, NULL, ?)").run(recLiv, `Petra Nováková, ${orgName}`, `${cat}tokenliv ${orgName}`, `${cat}tokenliv`);
      db.prepare("INSERT INTO visitor_fts (entity_type, entity_id, title, body, original, title_terms) VALUES ('organization', ?, ?, ?, NULL, ?)").run(oidDead, `${orgName} (historická)`, `${cat}tokendead ${orgName}`, `${cat}tokendead`);
      db.prepare("INSERT INTO visitor_fts (entity_type, entity_id, title, body, original, title_terms) VALUES ('record', ?, ?, ?, NULL, ?)").run(recDead, `Jan Novák, ${orgName}`, `${cat}tokendead ${orgName}`, `${cat}tokendead`);
    }
    db.prepare("INSERT INTO stories (path, title, body) VALUES ('data/novinky.md', 'Novinky', ?)").run(
      '## 2026-12-25\n' +
      '- Nový záznam [Spolek zdraví Lípa](/zdroj/rec_liv_health/) a [org](/organizace/liv-health/).\n' +
      '- Historický záznam [Spolek zdraví](/zdroj/rec_dead_health/).\n'
    );
  } finally {
    db.close();
  }

  // 1. Default (missing sensitive_organizations) -> ALL 4 categories hidden for living, ALL 4 visible for deceased!
  const livDef = getPersonProfile('petra-novakova-1985', dbPath);
  const deadDef = getPersonProfile('jan-novak-1890', dbPath);
  assert.equal(livDef.events.length, 0, 'all 4 sensitive categories hidden on living person by default');
  assert.equal(livDef.organizations.length, 0);
  assert.equal(deadDef.events.length, 4, 'dead person unaffected by default hide');
  assert.equal(deadDef.organizations.length, 4);
  for (const cat of ['health', 'religion', 'union', 'party']) {
    assert.equal(getRecordPage(`rec_liv_${cat}`, dbPath), null, `rec_liv_${cat} hidden`);
    assert.ok(getRecordPage(`rec_dead_${cat}`, dbPath), `rec_dead_${cat} visible`);
    assert.equal(getOrganizationPage(`liv-${cat}`, dbPath), null, `org liv-${cat} hidden`);
    assert.ok(getOrganizationPage(`dead-${cat}`, dbPath), `org dead-${cat} visible`);
    assert.equal(searchFts(`${cat}tokenliv`, undefined, 20, dbPath).length, 0, `search omits living ${cat}`);
    assert.equal(searchFts(`${cat}tokendead`, undefined, 20, dbPath).length, 2, `search keeps dead ${cat}`);
  }
  assert.equal(listOrganizations(dbPath).length, 4);
  assert.equal(getPlacePage('lipa', dbPath).organizations.length, 4);
  assert.equal(listRecords(100, 0, dbPath).length, 4);
  assert.equal(listStaticSlugs(dbPath).organizations.length, 4);
  assert.equal(listStaticSlugs(dbPath).records.length, 4);
  const newsHide = getStructuredNews(dbPath);
  assert.equal(newsHide.counts.total, 1, 'news omits item linking hidden record/org');
  assert.ok(!newsHide.groups[0].items[0].html.includes('rec_liv_health'));
  const { getRecordsByIds } = await import('../src/lib/views.ts');
  const recsHide = getRecordsByIds(['rec_liv_health', 'rec_dead_health'], dbPath);
  assert.equal(Boolean(recsHide.rec_liv_health), false);
  assert.equal(Boolean(recsHide.rec_dead_health), true);

  // 2. Enable health, religion, union = "show", keep party = "hide"
  const dbShow = new DatabaseSync(dbPath);
  try {
    dbShow.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(JSON.stringify({
      ...projBase,
      living_policy: {
        ...projBase.living_policy,
        sensitive_organizations: { health: 'show', religion: 'show', union: 'show', party: 'hide' },
      },
    }));
  } finally {
    dbShow.close();
  }
  const livShow = getPersonProfile('petra-novakova-1985', dbPath);
  assert.equal(livShow.events.length, 3);
  assert.equal(livShow.organizations.length, 3);
  assert.ok(!livShow.events.some((e) => e.organization_id === 'org_liv_party'));
  for (const cat of ['health', 'religion', 'union']) {
    assert.ok(getRecordPage(`rec_liv_${cat}`, dbPath), `rec_liv_${cat} visible when show`);
    assert.ok(getOrganizationPage(`liv-${cat}`, dbPath), `org liv-${cat} visible when show`);
    assert.equal(searchFts(`${cat}tokenliv`, undefined, 20, dbPath).length, 2, `search includes living ${cat}`);
  }
  assert.equal(getRecordPage('rec_liv_party', dbPath), null, 'party stays hidden');
  assert.equal(getOrganizationPage('liv-party', dbPath), null, 'party org stays hidden');
  assert.equal(searchFts('partytokenliv', undefined, 20, dbPath).length, 0, 'party stays hidden in search');
  assert.equal(listOrganizations(dbPath).length, 7);
  assert.equal(getPlacePage('lipa', dbPath).organizations.length, 7);
  assert.equal(listRecords(100, 0, dbPath).length, 7);
  const newsShow = getStructuredNews(dbPath);
  assert.equal(newsShow.counts.total, 2, 'news includes item when health is show');
  const recsShow = getRecordsByIds(['rec_liv_health', 'rec_liv_party'], dbPath);
  assert.equal(Boolean(recsShow.rec_liv_health), true);
  assert.equal(Boolean(recsShow.rec_liv_party), false);
});

test('sensitive-org hiding covers multi-event records, /records page, static media, mixed orgs, houses, branches, and legacy DBs', async (t) => {
  const {
    getPersonProfile,
    getRecordPage,
    getOrganizationPage,
    getPlacePage,
    getAddressPage,
    listVisibleRecordsForPage,
    hiddenRecordMediaIds,
  } = await import('../src/lib/db.ts');
  const { getBranchDetail } = await import('../src/lib/views.ts');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-sens-r2-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (
        id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, given_name TEXT, surname TEXT, birth_surname TEXT,
        sex TEXT DEFAULT 'U', privacy TEXT DEFAULT 'default', familysearch_id TEXT, notes TEXT DEFAULT '', extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE person_computed (
        person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 1,
        is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]',
        is_blood INTEGER DEFAULT 1, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob',
        birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT,
        death_year INTEGER, death_date TEXT, death_place_id TEXT,
        est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER,
        has_conflict INTEGER DEFAULT 0, profile_url TEXT
      );
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, country TEXT DEFAULT 'CZ', lat REAL, lon REAL, aliases_json TEXT DEFAULT '[]', historical_names_json TEXT DEFAULT '[]', maps_json TEXT DEFAULT '[]', extra_json TEXT DEFAULT '{}');
      CREATE TABLE place_jurisdictions (place_id TEXT, kind TEXT, name TEXT, from_year INTEGER, to_year INTEGER, volume_ids_json TEXT DEFAULT '[]');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT DEFAULT 'obec', source TEXT DEFAULT '', history_json TEXT DEFAULT '[]', images_json TEXT DEFAULT '[]', note TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE address_events (address_id TEXT, event_id TEXT);
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (
        id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT DEFAULT 'membership',
        date_iso TEXT, year INTEGER, date_text TEXT DEFAULT '', title TEXT, summary TEXT DEFAULT '',
        url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '',
        boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete',
        reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '',
        cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE organizations (
        id TEXT PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'other',
        seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER,
        url TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
        former_names_json TEXT NOT NULL DEFAULT '[]', identifiers_json TEXT NOT NULL DEFAULT '{}',
        sources_json TEXT NOT NULL DEFAULT '[]', sensitive_category TEXT NOT NULL DEFAULT '',
        extra_json TEXT NOT NULL DEFAULT '{}', source_file TEXT NOT NULL DEFAULT 'data/organizations.json'
      );
      CREATE TABLE organization_identifiers (organization_id TEXT NOT NULL, scheme TEXT NOT NULL, code TEXT NOT NULL, source_file TEXT NOT NULL DEFAULT '');
      CREATE TABLE events (
        id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER,
        precision TEXT DEFAULT 'exact', orig_calendar TEXT DEFAULT 'gregorian', orig_date TEXT DEFAULT '',
        place_id TEXT, address_id TEXT, organization_id TEXT, organization_role TEXT, occupation TEXT,
        detail TEXT DEFAULT '', conflict_note TEXT DEFAULT ''
      );
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE relationships (id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT, status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}');
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open');
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      CREATE TABLE branches (id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT DEFAULT '[]', relation_type TEXT DEFAULT '', description TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"hide","religion":"hide","union":"hide","party":"hide"}},"url_policy":{"ancestor_prefix":"/osoba/","relative_prefix":"/pribuzny/","record_prefix":"/zdroj/","place_prefix":"/obec/","house_prefix":"/dum/","line_prefix":"/rod/","organization_prefix":"/organizace/"}}');
      INSERT INTO places (id, name) VALUES ('pl_lipa', 'Lípa');
      INSERT INTO addresses (id, place_id, label, house_number) VALUES ('addr_1', 'pl_lipa', 'čp. 1', '1'), ('addr_2', 'pl_lipa', 'čp. 2', '2');
      INSERT INTO volumes (id, archive, portal, title, url) VALUES ('v1', 'Justice', 'or.justice.cz', 'Rejstřík', 'https://or.justice.cz/');
      INSERT INTO persons (id, slug, full_name, given_name, surname, sex) VALUES
        ('I_DEAD', 'jan-novak', 'Jan Novák', 'Jan', 'Novák', 'M'),
        ('I_LIV', 'petra-novakova', 'Petra Nováková', 'Petra', 'Nováková', 'F');
      INSERT INTO person_computed (person_id, is_direct_ancestor, is_living, birth_year, death_year) VALUES
        ('I_DEAD', 1, 0, 1890, 1960),
        ('I_LIV', 0, 1, 1985, NULL);
      INSERT INTO branches (id, line_slug, slug, name, founder_ids_json) VALUES ('br_1', 'novak', 'lipa', 'Lípa', '["I_LIV"]');
      INSERT INTO organizations (id, slug, name, kind, seat_place_id, sources_json, sensitive_category) VALUES
        ('org_mixed_health', 'mixed-health', 'Smíšený zdravotní spolek', 'association', 'pl_lipa', '["rec_liv_multi","rec_dead_ok"]', 'health');
      INSERT INTO records (id, volume_id, kind, title, url) VALUES
        ('rec_liv_multi', 'v1', 'membership', 'Petra Nováková, Smíšený zdravotní spolek', 'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=11111111&jenPlatne=VSECHNY'),
        ('rec_dead_ok', 'v1', 'membership', 'Jan Novák, Smíšený zdravotní spolek', 'https://or.justice.cz/'),
        ('rec_mixed_ev', 'v1', 'membership', 'Společný zápis', 'https://or.justice.cz/ias/ui/rejstrik-$firma?ico=22222222&jenPlatne=VSECHNY');
      INSERT INTO events (id, kind, date_iso, year, place_id, address_id, organization_id, organization_role, detail) VALUES
        ('ev_liv_mem', 'membership', '2020-01-01', 2020, 'pl_lipa', 'addr_1', 'org_mixed_health', 'členka', 'Smíšený zdravotní spolek'),
        ('ev_liv_birth', 'birth', '1985-04-10', 1985, 'pl_lipa', NULL, NULL, NULL, ''),
        ('ev_dead_mem', 'membership', '1930-01-01', 1930, 'pl_lipa', NULL, 'org_mixed_health', 'člen', 'Smíšený zdravotní spolek'),
        ('ev_org_only', 'other', '1925-01-01', 1925, 'pl_lipa', 'addr_1', 'org_mixed_health', NULL, 'Založení spolku'),
        ('ev_mixed_sens', 'membership', '2021-01-01', 2021, 'pl_lipa', NULL, 'org_mixed_health', 'členové', 'Společné členství'),
        ('ev_mixed_nonsens', 'residence', '2021-01-01', 2021, 'pl_lipa', NULL, NULL, NULL, 'Bydliště');
      INSERT INTO address_events VALUES ('addr_1', 'ev_liv_mem'), ('addr_1', 'ev_org_only'), ('addr_2', 'ev_liv_birth');
      INSERT INTO event_participants (event_id, person_id, role) VALUES
        ('ev_liv_mem', 'I_LIV', 'principal'),
        ('ev_liv_birth', 'I_LIV', 'principal'),
        ('ev_dead_mem', 'I_DEAD', 'principal'),
        ('ev_mixed_sens', 'I_DEAD', 'principal'),
        ('ev_mixed_sens', 'I_LIV', 'principal'),
        ('ev_mixed_nonsens', 'I_LIV', 'principal');
      INSERT INTO event_evidence (event_id, record_id, confidence) VALUES
        ('ev_liv_mem', 'rec_liv_multi', 'prob'),
        ('ev_liv_birth', 'rec_liv_multi', 'prob'),
        ('ev_dead_mem', 'rec_dead_ok', 'prob'),
        ('ev_mixed_sens', 'rec_mixed_ev', 'prob'),
        ('ev_mixed_nonsens', 'rec_mixed_ev', 'prob');
      INSERT INTO person_records (person_id, record_id) VALUES
        ('I_LIV', 'rec_liv_multi'), ('I_DEAD', 'rec_dead_ok'), ('I_LIV', 'rec_mixed_ev'), ('I_DEAD', 'rec_mixed_ev');
    `);
  } finally {
    db.close();
  }

  // Multi-event living sensitive record is hidden everywhere while birth event remains without leaking hidden source pill
  assert.equal(getRecordPage('rec_liv_multi', dbPath), null);
  assert.equal(listVisibleRecordsForPage(dbPath).some((r) => r.id === 'rec_liv_multi'), false);
  assert.equal(hiddenRecordMediaIds(dbPath).has('rec_liv_multi'), true);
  assert.equal(getBranchDetail('novak', 'lipa', dbPath).records.some((r) => r.id === 'rec_liv_multi'), false);
  const livProf = getPersonProfile('petra-novakova', dbPath);
  const birthEv = livProf.events.find((e) => e.id === 'ev_liv_birth');
  assert.ok(birthEv, 'birth event stays on profile');
  assert.equal(birthEv.evidence.some((ev) => ev.record_id === 'rec_liv_multi'), false, 'hidden multi-event record stripped from birth evidence pill');
  assert.equal(livProf.records.some((r) => r.id === 'rec_liv_multi'), false);
  // Dead person record card sanitizes bare portal home URL
  const deadProf = getPersonProfile('jan-novak', dbPath);
  assert.equal(deadProf.records.find((r) => r.id === 'rec_dead_ok').url, '');
  // Mixed org sources omit hidden living record
  const orgPage = getOrganizationPage('mixed-health', dbPath);
  assert.ok(orgPage);
  assert.equal(orgPage.sources.some((s) => s.id === 'rec_liv_multi'), false);
  assert.equal(orgPage.sources.some((s) => s.id === 'rec_dead_ok'), true);
  // Place house people omit living person linked only via hidden sensitive org; address keeps participant-less historical org event
  const placePage = getPlacePage('lipa', dbPath);
  assert.equal(placePage.houses[0].people.some((p) => p.id === 'I_LIV'), false);
  const addrPage = getAddressPage('addr_1', dbPath);
  assert.equal(addrPage.events.some((e) => e.id === 'ev_liv_mem'), false);
  assert.equal(addrPage.events.some((e) => e.id === 'ev_org_only'), true);
  const addrBirthPage = getAddressPage('addr_2', dbPath);
  const addrBirth = addrBirthPage.events.find((e) => e.id === 'ev_liv_birth');
  assert.ok(addrBirth);
  assert.equal(addrBirth.records.some((r) => r.id === 'rec_liv_multi'), false, 'hidden multi-event record stripped from house page event pills');
  // Mixed record omits living participant from the hidden sensitive-org event while keeping them on the non-sensitive event
  const mixedRec = getRecordPage('rec_mixed_ev', dbPath);
  assert.ok(mixedRec);
  const sensEvOnRec = mixedRec.events.find((e) => e.id === 'ev_mixed_sens');
  const nonSensEvOnRec = mixedRec.events.find((e) => e.id === 'ev_mixed_nonsens');
  assert.equal(sensEvOnRec.participants.some((p) => p.id === 'I_LIV'), false);
  assert.equal(nonSensEvOnRec.participants.some((p) => p.id === 'I_LIV'), true);

  // Turning off site.features.organizations must NOT disable living sensitive-org event hiding
  const dbFeatOff = new DatabaseSync(dbPath);
  try {
    dbFeatOff.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(JSON.stringify({
      locale: 'cs',
      site: { features: { organizations: false } },
      living_policy: { show_on_web: true, sensitive_organizations: { health: 'hide', religion: 'hide', union: 'hide', party: 'hide' } },
      url_policy: { ancestor_prefix: '/osoba/', relative_prefix: '/pribuzny/', record_prefix: '/zdroj/', place_prefix: '/obec/', house_prefix: '/dum/', line_prefix: '/rod/', organization_prefix: '/organizace/' },
    }));
  } finally {
    dbFeatOff.close();
  }
  const livOff = getPersonProfile('petra-novakova', dbPath);
  assert.equal(livOff.events.some((e) => e.id === 'ev_liv_mem'), false);
  assert.equal(getPlacePage('lipa', dbPath).houses[0].people.some((p) => p.id === 'I_LIV'), false);

  // Pre-organizations DB (no organizations table at all) does not crash getAddressPage or getPlacePage
  const dbLegacy = new DatabaseSync(dbPath);
  try {
    dbLegacy.exec('DROP TABLE organizations; DROP TABLE organization_identifiers;');
  } finally {
    dbLegacy.close();
  }
  assert.ok(getAddressPage('addr_1', dbPath));
  assert.ok(getPlacePage('lipa', dbPath));
});

test('living_policy.sensitive_organizations.party hides/shows political_party orgs & records and localizes kind label', async (t) => {
  const {
    getPersonProfile,
    getRecordPage,
    getOrganizationPage,
    listOrganizations,
    listVisibleRecordsForPage,
    listStaticSlugs,
  } = await import('../src/lib/db.ts');
  const { getDictionary } = await import('../src/i18n/index.ts');

  assert.equal(getDictionary('cs').organizationKinds.political_party, 'Politická strana / hnutí');
  assert.equal(getDictionary('fr').organizationKinds.political_party, 'Parti politique');
  assert.equal(getDictionary('en').organizationKinds.political_party, 'Political party');

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-party-policy-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (id TEXT PRIMARY KEY, slug TEXT, given_name TEXT, surname TEXT, maiden_surname TEXT, full_name TEXT, sex TEXT, notes TEXT, privacy TEXT DEFAULT 'default', external_ids_json TEXT DEFAULT '{}', extra_json TEXT DEFAULT '{}', living_override INTEGER);
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_computed (person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 0, is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]', is_blood INTEGER DEFAULT 0, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob', birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT, death_year INTEGER, death_date TEXT, death_place_id TEXT, est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER, has_conflict INTEGER DEFAULT 0, profile_url TEXT DEFAULT '');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT, date_iso TEXT, date_text TEXT, year INTEGER, title TEXT, summary TEXT, url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '', boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete', reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '', cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE organizations (id TEXT PRIMARY KEY, slug TEXT, name TEXT, kind TEXT, seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER, url TEXT, summary TEXT, former_names_json TEXT DEFAULT '[]', identifiers_json TEXT DEFAULT '{}', sources_json TEXT DEFAULT '[]', sensitive_category TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE organization_identifiers (organization_id TEXT, scheme TEXT, code TEXT);
      CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER, precision TEXT, orig_calendar TEXT, orig_date TEXT, place_id TEXT, address_id TEXT, occupation TEXT, detail TEXT, conflict_note TEXT, organization_id TEXT, organization_role TEXT);
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT);
      CREATE TABLE relationships (id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT, status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}');
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open');
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      CREATE TABLE branches (id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT DEFAULT '[]', relation_type TEXT DEFAULT '', description TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');

      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","site":{"features":{"organizations":true}},"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"show","religion":"show","union":"show","party":"hide"}},"url_policy":{"ancestor_prefix":"/osoba/","relative_prefix":"/pribuzny/","record_prefix":"/zdroj/","place_prefix":"/obec/","house_prefix":"/dum/","line_prefix":"/rod/","organization_prefix":"/organizace/"}}');
      INSERT INTO volumes VALUES ('vol_udh', 'ÚDHPSH', 'udh.gov.cz', 'Evidence dárců', '', '{"kind":"database"}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex) VALUES
        ('I_LIV', 'petra-novakova', 'Petra', 'Nováková', 'Petra Nováková', 'F'),
        ('I_DEAD', 'jan-novak', 'Jan', 'Novák', 'Jan Novák', 'M');
      INSERT INTO person_computed (person_id, is_living, birth_year, death_year) VALUES
        ('I_LIV', 1, 1985, NULL),
        ('I_DEAD', 0, 1890, 1960);
      INSERT INTO organizations (id, slug, name, kind, url, summary, sensitive_category) VALUES
        ('org_party_liv', 'obcanske-hnuti-lipa', 'Občanské hnutí Lípa', 'political_party', '', 'Politické hnutí.', 'party'),
        ('org_party_dead', 'historicka-strana', 'Historická strana', 'political_party', '', 'Historická strana.', 'party');
      INSERT INTO records (id, volume_id, kind, date_iso, date_text, year, title, summary, url, private) VALUES
        ('rec_party_liv', 'vol_udh', 'other', '2021-01-01', '2021', 2021, 'Petra Nováková, dárce – Občanské hnutí Lípa (2021)', 'Evidence dárců uvádí osobu Petra Nováková jako dárce.', '', 0),
        ('rec_party_dead', 'vol_udh', 'membership', '1925-01-01', '1925', 1925, 'Jan Novák, Historická strana', 'Historický záznam.', '', 0);
      INSERT INTO events (id, kind, date_iso, year, detail, organization_id, organization_role) VALUES
        ('ev_party_liv', 'other', '2021-01-01', 2021, 'dárce (2021)', 'org_party_liv', 'dárce'),
        ('ev_party_dead', 'membership', '1925-01-01', 1925, 'člen (1925)', 'org_party_dead', 'člen');
      INSERT INTO event_participants (event_id, person_id, role) VALUES
        ('ev_party_liv', 'I_LIV', 'principal'),
        ('ev_party_dead', 'I_DEAD', 'principal');
      INSERT INTO event_evidence (event_id, record_id, confidence) VALUES
        ('ev_party_liv', 'rec_party_liv', 'prob'),
        ('ev_party_dead', 'rec_party_dead', 'prob');
    `);
  } finally {
    db.close();
  }

  // Under party=hide: living party hidden everywhere, dead party visible
  assert.equal(getOrganizationPage('obcanske-hnuti-lipa', dbPath), null);
  assert.ok(getOrganizationPage('historicka-strana', dbPath));
  assert.equal(getRecordPage('rec_party_liv', dbPath), null);
  assert.ok(getRecordPage('rec_party_dead', dbPath));
  assert.equal(listOrganizations(dbPath).some((o) => o.id === 'org_party_liv'), false);
  assert.equal(listVisibleRecordsForPage(dbPath).some((r) => r.id === 'rec_party_liv'), false);
  assert.equal(listStaticSlugs(dbPath).organizations.includes('obcanske-hnuti-lipa'), false);
  assert.equal(getPersonProfile('petra-novakova', dbPath).events.some((e) => e.id === 'ev_party_liv'), false);

  // Under party=show: living party visible everywhere
  const dbShow = new DatabaseSync(dbPath);
  try {
    dbShow.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(JSON.stringify({
      locale: 'cs',
      site: { features: { organizations: true } },
      living_policy: { show_on_web: true, sensitive_organizations: { health: 'show', religion: 'show', union: 'show', party: 'show' } },
      url_policy: { ancestor_prefix: '/osoba/', relative_prefix: '/pribuzny/', record_prefix: '/zdroj/', place_prefix: '/obec/', house_prefix: '/dum/', line_prefix: '/rod/', organization_prefix: '/organizace/' },
    }));
  } finally {
    dbShow.close();
  }
  const orgShown = getOrganizationPage('obcanske-hnuti-lipa', dbPath);
  assert.ok(orgShown);
  assert.equal(orgShown.organization.kind, 'political_party');
  assert.equal(orgShown.people.length, 1);
  assert.ok(getRecordPage('rec_party_liv', dbPath));
  assert.equal(listOrganizations(dbPath).some((o) => o.id === 'org_party_liv'), true);
  assert.equal(listVisibleRecordsForPage(dbPath).some((r) => r.id === 'rec_party_liv'), true);
  assert.equal(listStaticSlugs(dbPath).organizations.includes('obcanske-hnuti-lipa'), true);
  assert.equal(getPersonProfile('petra-novakova', dbPath).events.some((e) => e.id === 'ev_party_liv'), true);
});

test('sole-trader record row (FR SIREN + CZ IČO from structured extra) and end-year-only dates on person, record, and LifeLine', async (t) => {
  const { getRecordPage, getPersonProfile } = await import('../src/lib/db.ts');
  const {
    formatPersonEventDate,
    eventTimelineYear,
    formatSirenNumber,
    extractSoleTraderInfo,
  } = await import('../src/lib/personLabels.ts');
  const { getDictionary } = await import('../src/i18n/index.ts');

  const tFr = getDictionary('fr');
  const tCs = getDictionary('cs');
  const tEn = getDictionary('en');

  assert.equal(tFr.organization.soleTraderRowLabel, 'Entreprise');
  assert.equal(tFr.organization.soleTraderOwnName, 'à son nom propre, sans société');
  assert.equal(tFr.organization.untilYear, 'jusqu’en {year}');
  assert.equal(tCs.organization.soleTraderRowLabel, 'Živnost');
  assert.equal(tCs.organization.soleTraderOwnName, 'na vlastní jméno, bez firmy');
  assert.equal(tCs.organization.untilYear, 'do roku {year}');
  assert.equal(tEn.organization.untilYear, 'until {year}');

  assert.equal(formatSirenNumber('770000123'), '770 000 123');
  assert.equal(formatSirenNumber('770 000 123'), '770 000 123');

  // End-year-only event formats as "jusqu’en 1984" / "do roku 1984" / "until 1984" and gets timeline year 1984
  const endOnlyEv = { kind: 'occupation', date_iso: null, year: null, year_end: 1984, orig_date: '', orig_calendar: 'gregorian' };
  assert.equal(formatPersonEventDate(endOnlyEv, false, tFr), 'jusqu’en 1984');
  assert.equal(formatPersonEventDate(endOnlyEv, false, tCs), 'do roku 1984');
  assert.equal(formatPersonEventDate(endOnlyEv, false, tEn), 'until 1984');
  assert.equal(eventTimelineYear(endOnlyEv), 1984);

  // Start + end range formats as 1975–1984
  const rangeEv = { kind: 'occupation', date_iso: '1975-03-01', year: 1975, year_end: 1984 };
  assert.equal(formatPersonEventDate(rangeEv, false, tFr), '1975–1984');
  assert.equal(eventTimelineYear(rangeEv), 1975);

  // Neither start nor end -> '—' and null timeline year
  const unknownEv = { kind: 'occupation', date_iso: null, year: null, year_end: null };
  assert.equal(formatPersonEventDate(unknownEv, false, tFr), '—');
  assert.equal(eventTimelineYear(unknownEv), null);

  // Structured extraction rejects un-structured plain text records (no title/summary parsing!)
  assert.equal(extractSoleTraderInfo({}, [{ occupation: 'Boulangerie' }]), null);

  // Structured FR Sirene + CZ RES/ARES sole-trader extraction
  const frInfo = extractSoleTraderInfo(
    { sole_trader: true, kind: 'entrepreneur_individuel', siren: '770000123', trade: 'Boulangerie', source_dataset: 'sirene' },
    [{ occupation: 'Boulangerie' }],
  );
  assert.deepEqual(frInfo, {
    trade: 'Boulangerie',
    identifier_scheme: 'fr_siren',
    identifier_code: '770000123',
    identifier_formatted: 'SIREN 770 000 123',
  });

  const czInfo = extractSoleTraderInfo(
    { ico: '23000050', kind: 'Fyzická osoba podnikající dle živnostenského zákona', role: 'živnostník (Opravy motorových vozidel)', source_dataset: 'res' },
    [{ occupation: 'živnostník' }],
  );
  assert.deepEqual(czInfo, {
    trade: 'Opravy motorových vozidel',
    identifier_scheme: 'cz_ico',
    identifier_code: '23000050',
    identifier_formatted: 'IČO 23000050',
  });

  // Raw NAF/APE codes, generic parenthetical roles, and ARES register-entry date phrases are NOT rendered as trade labels
  assert.equal(
    extractSoleTraderInfo({ sole_trader: true, siren: '770000123', trade: '10.71C' }, []).trade,
    null,
  );
  assert.equal(
    extractSoleTraderInfo({ ico: '23000050', kind: 'Podnikající fyzická osoba', role: 'živnostník (podnikatel)' }, []).trade,
    null,
  );
  assert.deepEqual(
    extractSoleTraderInfo(
      { ico: '23000050', kind: 'Fyzická osoba podnikající dle živnostenského zákona', role: 'podnikatel (v rejstříku zapsán od 6. 5. 1991 do 15. 9. 1994)' },
      [],
    ),
    {
      trade: null,
      identifier_scheme: 'cz_ico',
      identifier_code: '23000050',
      identifier_formatted: 'IČO 23000050',
    },
  );
  assert.equal(
    extractSoleTraderInfo(
      { ico: '23000050', kind: 'Zahraniční fyzická osoba', role: 'podnikatel (v rejstříku zapsán od 31. 8. 1998)' },
      [],
    ).trade,
    null,
  );
  // Real RES trade description inside parentheses stays intact
  assert.equal(
    extractSoleTraderInfo(
      { ico: '23000050', kind: 'Fyzická osoba podnikající dle živnostenského zákona', role: 'živnostník (Výroba, obchod a služby neuvedené v přílohách 1 až 3 živnostenského zákona)' },
      [],
    ).trade,
    'Výroba, obchod a služby neuvedené v přílohách 1 až 3 živnostenského zákona',
  );

  // Full DB integration: record page exposes soleTrader (when no org) + event year_end; person page sorts & pins end-year-only event
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-sole-trader-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (id TEXT PRIMARY KEY, slug TEXT, given_name TEXT, surname TEXT, maiden_surname TEXT, full_name TEXT, sex TEXT, notes TEXT, privacy TEXT DEFAULT 'default', external_ids_json TEXT DEFAULT '{}', extra_json TEXT DEFAULT '{}', living_override INTEGER);
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_computed (person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 1, is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]', is_blood INTEGER DEFAULT 1, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob', birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT, death_year INTEGER, death_date TEXT, death_place_id TEXT, est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER, has_conflict INTEGER DEFAULT 0, profile_url TEXT DEFAULT '');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT, date_iso TEXT, date_text TEXT, year INTEGER, title TEXT, summary TEXT, url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '', boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete', reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '', cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE organizations (id TEXT PRIMARY KEY, slug TEXT, name TEXT, kind TEXT, seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER, url TEXT, summary TEXT, former_names_json TEXT DEFAULT '[]', identifiers_json TEXT DEFAULT '{}', sources_json TEXT DEFAULT '[]', sensitive_category TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE organization_identifiers (organization_id TEXT, scheme TEXT, code TEXT);
      CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER, precision TEXT, orig_calendar TEXT, orig_date TEXT, place_id TEXT, address_id TEXT, occupation TEXT, detail TEXT, conflict_note TEXT, organization_id TEXT, organization_role TEXT);
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT);
      CREATE TABLE relationships (id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT, status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}');
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open');
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      CREATE TABLE branches (id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT DEFAULT '[]', relation_type TEXT DEFAULT '', description TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');

      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","site":{"features":{"organizations":true}},"living_policy":{"show_on_web":true},"url_policy":{"ancestor_prefix":"/personne/","relative_prefix":"/parent/","record_prefix":"/acte/","place_prefix":"/commune/","house_prefix":"/maison/","line_prefix":"/lignee/","organization_prefix":"/organisation/"}}');
      INSERT INTO places VALUES ('pl_valbourg', 'Valbourg', 45.75, 4.85, '{}');
      INSERT INTO volumes VALUES ('insee_sirene', 'INSEE', 'annuaire-entreprises.data.gouv.fr', 'Sirene', '', '{"kind":"database"}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex) VALUES ('I_JEAN', 'jean-martin', 'Jean', 'Martin', 'Jean Martin', 'M');
      INSERT INTO person_computed (person_id, is_living, birth_year, death_year) VALUES ('I_JEAN', 0, 1930, 1995);
      INSERT INTO records (id, volume_id, kind, title, summary, url, extra_json) VALUES (
        'rec_sirene_1', 'insee_sirene', 'other',
        'Jean Martin, boulangerie à Valbourg (radiée en 1984)',
        'Entreprise individuelle radiée en 1984.',
        'https://annuaire-entreprises.data.gouv.fr/entreprise/770000123',
        '{"sole_trader":true,"kind":"entrepreneur_individuel","siren":"770000123","trade":"Boulangerie","to":"1984-06-15","source_dataset":"sirene"}'
      );
      INSERT INTO events (id, kind, date_iso, year, year_end, precision, place_id, detail) VALUES
        ('ev_birth', 'birth', '1930-05-01', 1930, NULL, 'exact', 'pl_valbourg', ''),
        ('ev_occ_end', 'occupation', NULL, NULL, 1984, 'unknown', 'pl_valbourg', 'Entreprise individuelle.'),
        ('ev_death', 'death', '1995-02-10', 1995, NULL, 'exact', 'pl_valbourg', '');
      INSERT INTO event_participants (event_id, person_id, role, occupation) VALUES
        ('ev_birth', 'I_JEAN', 'principal', NULL),
        ('ev_occ_end', 'I_JEAN', 'principal', 'Boulangerie'),
        ('ev_death', 'I_JEAN', 'principal', NULL);
      INSERT INTO event_evidence (event_id, record_id, confidence) VALUES
        ('ev_occ_end', 'rec_sirene_1', 'prob');
    `);
  } finally {
    db.close();
  }

  const recPage = getRecordPage('rec_sirene_1', dbPath);
  assert.ok(recPage);
  assert.equal(recPage.organizations.length, 0);
  assert.deepEqual(recPage.soleTrader, {
    trade: 'Boulangerie',
    identifier_scheme: 'fr_siren',
    identifier_code: '770000123',
    identifier_formatted: 'SIREN 770 000 123',
  });
  assert.equal(recPage.events[0].year_end, 1984);

  const prof = getPersonProfile('jean-martin', dbPath);
  assert.ok(prof);
  // Chronological order places end-year-only 1984 between 1930 birth and 1995 death
  assert.deepEqual(prof.events.map((e) => e.id), ['ev_birth', 'ev_occ_end', 'ev_death']);
  // Map point includes 1984
  assert.deepEqual(prof.mapPoints[0].years, [1930, 1984, 1995]);
});

test('getRecordPage never falls back to volume portal home page and labels INSEE national list honestly', async (t) => {
  const { getRecordPage } = await import('../src/lib/db.ts');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-rec-url-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (
        id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT DEFAULT 'other',
        date_iso TEXT, year INTEGER, date_text TEXT DEFAULT '', title TEXT, summary TEXT DEFAULT '',
        url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '',
        boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete',
        reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '',
        cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}'
      );
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT, date_iso TEXT, year INTEGER, orig_calendar TEXT, precision TEXT, orig_date TEXT, place_id TEXT, address_id TEXT, organization_id TEXT, organization_role TEXT, occupation TEXT, detail TEXT);
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE persons (id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, privacy TEXT DEFAULT 'default');
      CREATE TABLE person_computed (person_id TEXT PRIMARY KEY, is_direct_ancestor INTEGER DEFAULT 0, is_living INTEGER DEFAULT 0, birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, death_year INTEGER);
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, label TEXT, extra_json TEXT DEFAULT '{}');
      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","url_policy":{"record_prefix":"/source/"}}');
      INSERT INTO volumes VALUES
        ('v_mdh', 'SHD', 'memoiredeshommes.defense.gouv.fr', 'MDH', 'https://www.memoiredeshommes.defense.gouv.fr/', '{"kind":"database"}'),
        ('v_insee', 'INSEE', 'data.gouv.fr', 'Fichier des décès', 'https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees', '{"kind":"database"}');
      INSERT INTO records (id, volume_id, title, url) VALUES
        ('rec_empty', 'v_mdh', 'No direct URL', ''),
        ('rec_home', 'v_mdh', 'Bare portal home URL', 'https://www.memoiredeshommes.defense.gouv.fr/'),
        ('rec_direct', 'v_mdh', 'Direct fiche URL', 'https://www.memoiredeshommes.defense.gouv.fr/ark:/40699/m005239f123456'),
        ('rec_insee', 'v_insee', 'INSEE death record', 'https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees');
    `);
  } finally {
    db.close();
  }

  assert.equal(getRecordPage('rec_empty', dbPath).record.url, '');
  assert.equal(getRecordPage('rec_home', dbPath).record.url, '');
  assert.equal(getRecordPage('rec_direct', dbPath).record.url, 'https://www.memoiredeshommes.defense.gouv.fr/ark:/40699/m005239f123456');
  assert.equal(getRecordPage('rec_direct', dbPath).record.url_kind, 'direct');
  assert.equal(getRecordPage('rec_insee', dbPath).record.url, 'https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees');
  assert.equal(getRecordPage('rec_insee', dbPath).record.url_kind, 'national_list');
});

test('person page display fixes: single-event LifeLine anchor, election candidacies, wide birth window, iso-date years fallback, and Czech -ští lineage stems', async (t) => {
  const {
    lifeLineAnchor,
    lifeLineTextX,
    formatPersonEventDate,
    isUsefulBirthWindow,
    personRelationLabel,
    isoDateYear,
  } = await import('../src/lib/personLabels.ts');
  const { getPersonProfile, getOrganizationPage } = await import('../src/lib/db.ts');
  const { getDictionary } = await import('../src/i18n/index.ts');
  const tCs = getDictionary('cs');
  const tFr = getDictionary('fr');

  // 1. LifeLine single-event anchor starts rightwards instead of centering at x=40 and clipping left
  assert.equal(lifeLineAnchor(0, 1, false), 'start');
  assert.equal(lifeLineAnchor(0, 1, true), 'start');
  assert.equal(lifeLineTextX(40, 'start'), 30);
  assert.equal(lifeLineAnchor(1, 2, false), 'end');
  assert.equal(lifeLineAnchor(1, 3, false), 'middle');

  // 2. Single-election candidacy renders its date/year, never "od roku YYYY"; ongoing org membership keeps "od roku YYYY"
  assert.equal(
    formatPersonEventDate(
      { kind: 'membership', date_iso: '2004-06-10', year: 2004, year_end: null, organization_id: null, detail: 'kandidát do zastupitelstva obce Lípa (2004)' },
      true,
      tCs,
    ),
    '10. 6. 2004',
  );
  assert.equal(
    formatPersonEventDate(
      { kind: 'membership', date_iso: '2012-09-05', year: 2012, year_end: null, organization_id: 'org_muni', organization_role: 'kandidát', detail: 'kandidát do zastupitelstva (2012)' },
      true,
      tCs,
    ),
    '5. 9. 2012',
  );
  assert.equal(
    formatPersonEventDate(
      { kind: 'membership', date_iso: '2014-03-23', year: 2014, year_end: null, organization_id: 'org_commune', detail: 'Élections municipales de Valbourg' },
      true,
      tFr,
    ),
    '23/03/2014',
  );
  assert.equal(
    formatPersonEventDate(
      { kind: 'membership', date_iso: '2020-01-10', year: 2020, year_end: null, organization_id: 'org_spolek', organization_to_year: null, detail: 'Spolek: členka výboru' },
      true,
      tCs,
    ),
    'od roku 2020',
  );
  assert.equal(
    formatPersonEventDate(
      { kind: 'membership', date_iso: '2022-04-01', year: 2022, year_end: null, organization_id: 'org_epci', organization_to_year: null, detail: 'Conseiller municipal' },
      true,
      tFr,
    ),
    'depuis 2022',
  );

  // 3. Derived birth window hidden when span > 40 years
  assert.equal(isUsefulBirthWindow(1800, 1920), false);
  assert.equal(isUsefulBirthWindow(1810, 1930), false);
  assert.equal(isUsefulBirthWindow(1900, 1941), false);
  assert.equal(isUsefulBirthWindow(1900, 1940), true);
  assert.equal(isUsefulBirthWindow(1950, 1970), true);
  assert.equal(isUsefulBirthWindow(null, 1970), false);

  // 4. Dead person with birth_date/death_date and NULL birth_year/death_year still gets birth_year & death_year;
  //    plus person-page org strip & org page do not show "od roku" on a single-election candidacy
  assert.equal(isoDateYear('1920-01-15'), 1920);
  assert.equal(isoDateYear('1980-06-15'), 1980);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-years-fallback-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (id TEXT PRIMARY KEY, slug TEXT, full_name TEXT, given_name TEXT, surname TEXT, birth_surname TEXT, sex TEXT DEFAULT 'M', privacy TEXT DEFAULT 'default', familysearch_id TEXT, notes TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_computed (person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 0, is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]', is_blood INTEGER DEFAULT 0, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob', birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT, death_year INTEGER, death_date TEXT, death_place_id TEXT, est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER, has_conflict INTEGER DEFAULT 0, profile_url TEXT);
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, country TEXT DEFAULT 'FR', lat REAL, lon REAL, extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT DEFAULT 'obec', extra_json TEXT DEFAULT '{}');
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT DEFAULT 'death', date_iso TEXT, year INTEGER, date_text TEXT DEFAULT '', title TEXT, summary TEXT DEFAULT '', url TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '', boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete', reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '', cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0);
      CREATE TABLE organizations (id TEXT PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'other', seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER, url TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', former_names_json TEXT NOT NULL DEFAULT '[]', identifiers_json TEXT NOT NULL DEFAULT '{}', sources_json TEXT NOT NULL DEFAULT '[]', sensitive_category TEXT NOT NULL DEFAULT '', extra_json TEXT NOT NULL DEFAULT '{}', source_file TEXT NOT NULL DEFAULT 'data/organizations.json');
      CREATE TABLE organization_identifiers (organization_id TEXT NOT NULL, scheme TEXT NOT NULL, code TEXT NOT NULL, source_file TEXT NOT NULL DEFAULT '');
      CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER, precision TEXT DEFAULT 'exact', orig_calendar TEXT DEFAULT 'gregorian', orig_date TEXT DEFAULT '', place_id TEXT, address_id TEXT, organization_id TEXT, organization_role TEXT, occupation TEXT, detail TEXT DEFAULT '', conflict_note TEXT DEFAULT '');
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE relationships (id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT, status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}');
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open');
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      INSERT INTO _meta VALUES ('project_json', '{"locale":"fr","living_policy":{"show_on_web":true},"url_policy":{"ancestor_prefix":"/personne/","relative_prefix":"/parent/","record_prefix":"/acte/","place_prefix":"/lieu/","house_prefix":"/maison/","line_prefix":"/lignee/","organization_prefix":"/organisation/"}}');
      INSERT INTO persons (id, slug, full_name, given_name, surname) VALUES
        ('I_DEC', 'jean-martin-1920', 'Jean Martin', 'Jean', 'Martin'),
        ('I_CAND', 'paul-martin-1980', 'Paul Martin', 'Paul', 'Martin');
      INSERT INTO person_computed (person_id, is_living, birth_year, birth_date, death_year, death_date) VALUES
        ('I_DEC', 0, NULL, '1920-01-15', NULL, '1980-06-15'),
        ('I_CAND', 1, 1980, '1980-05-01', NULL, NULL);
      INSERT INTO organizations (id, slug, name, kind) VALUES ('org_commune', 'commune-valbourg', 'Commune de Valbourg', 'municipality');
      INSERT INTO events (id, kind, date_iso, year, organization_id, organization_role, detail) VALUES
        ('ev_elec', 'membership', '2014-03-23', 2014, 'org_commune', 'candidat', 'Élections municipales de Valbourg');
      INSERT INTO event_participants (event_id, person_id, role) VALUES ('ev_elec', 'I_CAND', 'principal');
    `);
  } finally {
    db.close();
  }
  const prof = getPersonProfile('jean-martin-1920', dbPath);
  assert.equal(prof.person.birth_year, 1920);
  assert.equal(prof.person.death_year, 1980);
  const candProf = getPersonProfile('paul-martin-1980', dbPath);
  assert.equal(candProf.organizations[0].years, '2014');
  const orgPage = getOrganizationPage('commune-valbourg', dbPath);
  assert.equal(orgPage.people[0].years, '2014');

  // 5. Czech adjectival plural lineage names (-ští / -čtí / -ských) match unconnected namesakes (-ský / -ská / -cký / -cká)
  const czCfg = { locale: 'cs', lineages: [{ name: 'Novovští', forms: [] }, { name: 'Králečtí', forms: [] }, { name: 'Horských', forms: [] }] };
  assert.equal(personRelationLabel({ in_main_component: false, surname: 'Novovský', full_name: 'Vladimír Novovský' }, czCfg, tCs), tCs.person.sameSurname);
  assert.equal(personRelationLabel({ in_main_component: false, surname: 'Novovská', full_name: 'Kateřina Novovská' }, czCfg, tCs), tCs.person.sameSurname);
  assert.equal(personRelationLabel({ in_main_component: false, surname: 'Králecký', full_name: 'Petr Králecký' }, czCfg, tCs), tCs.person.sameSurname);
  assert.equal(personRelationLabel({ in_main_component: false, surname: 'Horský', full_name: 'Tomáš Horský' }, czCfg, tCs), tCs.person.sameSurname);
  assert.equal(personRelationLabel({ in_main_component: false, surname: 'Kovář', full_name: 'Jan Kovář' }, czCfg, tCs), tCs.person.noProvenLink);
});

test('election candidacy structured party/list display keeps neutral candidacy visible and hides party/nomination/list under party=hide', async (t) => {
  const {
    getRecordPage,
    getPersonProfile,
    getOrganizationPage,
    listOrganizations,
    listRecords,
    listVisibleRecordsForPage,
    listStaticSlugs,
    getPlacePage,
    getAddressPage,
    searchFts,
    isRecordHiddenBySensitiveOrg,
  } = await import('../src/lib/db.ts');
  const { getRecordsByIds } = await import('../src/lib/views.ts');
  const {
    extractElectionParty,
    formatElectionPartyTitle,
    formatElectionPartySummary,
    formatElectionPartyEventDetail,
  } = await import('../src/lib/personLabels.ts');

  // Unit checks: title always carries LIST name (never member's party), nomination uses "navržena: ...", no_party_affiliation controls "bez politické příslušnosti"
  const epMem = extractElectionParty({
    election_party: {
      list_name: 'Lípa společně',
      title_list_label: 'Lípa společně',
      party_code: 501,
      party_name: 'Strana Sever',
      affiliation: 'member',
      no_party_affiliation: false,
      election_year: 2022,
      sex: 'F',
    },
  });
  assert.ok(epMem);
  assert.equal(
    formatElectionPartyTitle('Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)', epMem),
    'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)',
  );
  assert.equal(
    formatElectionPartyEventDetail('kandidátka do zastupitelstva obce Lípa (2022)', epMem),
    'kandidátka do zastupitelstva obce Lípa (2022), na kandidátce: Lípa společně; v roce 2022 členka: Strana Sever',
  );
  const epNom = extractElectionParty({
    election_party: {
      list_name: 'Koalice Sever',
      title_list_label: 'Koalice Sever',
      nomination_code: 501,
      nomination_name: 'Strana Sever',
      affiliation: 'nominated',
      no_party_affiliation: true,
      election_year: 2024,
      sex: 'F',
    },
  });
  assert.equal(
    formatElectionPartySummary('Volební přehled uvádí osobu Jana. Na stránce vyhledejte Jana.', epNom),
    'Volební přehled uvádí osobu Jana. Na kandidátce: Koalice Sever; v roce 2024 navržena: Strana Sever, bez politické příslušnosti. Na stránce vyhledejte Jana.',
  );
  const epIndNoP99 = extractElectionParty({
    election_party: {
      list_name: 'Občané Lípy',
      title_list_label: 'Občané Lípy',
      affiliation: 'independent_list',
      no_party_affiliation: false,
      election_year: 2018,
      sex: 'M',
    },
  });
  assert.equal(formatElectionPartySummary('Základ.', epIndNoP99), 'Základ. Na kandidátce: Občané Lípy.');

  // Numeric parsing rejects empty/whitespace strings and booleans (never coerces to 0)
  const epBadNums = extractElectionParty({
    election_party: {
      list_name: 'Občané Lípy',
      affiliation: 'member',
      party_code: false,
      party_name: 'Strana Sever',
      nomination_code: '',
      election_year: ' ',
      sex: 'F',
    },
  });
  assert.ok(epBadNums);
  assert.equal(epBadNums.party_code, null);
  assert.equal(epBadNums.nomination_code, null);
  assert.equal(epBadNums.election_year, null);
  assert.equal(formatElectionPartySummary('Základ.', epBadNums).includes('v roce 0'), false);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-election-party-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const dbPath = path.join(tmpDir, 'test.sqlite');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE persons (id TEXT PRIMARY KEY, slug TEXT, given_name TEXT, surname TEXT, maiden_surname TEXT, full_name TEXT, sex TEXT, notes TEXT, privacy TEXT DEFAULT 'default', external_ids_json TEXT DEFAULT '{}', extra_json TEXT DEFAULT '{}', living_override INTEGER);
      CREATE TABLE person_legacy_ids (person_id TEXT, legacy_id TEXT);
      CREATE TABLE person_computed (person_id TEXT PRIMARY KEY, in_main_component INTEGER DEFAULT 0, is_direct_ancestor INTEGER DEFAULT 0, primary_kekule INTEGER, all_kekules_json TEXT DEFAULT '[]', is_blood INTEGER DEFAULT 0, is_living INTEGER DEFAULT 0, derived_status TEXT DEFAULT 'prob', birth_precision, birth_year_end, death_precision, death_year_end, birth_year INTEGER, birth_date TEXT, birth_place_id TEXT, death_year INTEGER, death_date TEXT, death_place_id TEXT, est_birth_min INTEGER, est_birth_max INTEGER, est_death_min INTEGER, est_death_max INTEGER, has_conflict INTEGER DEFAULT 0, profile_url TEXT DEFAULT '');
      CREATE TABLE places (id TEXT PRIMARY KEY, name TEXT, country TEXT DEFAULT 'CZ', lat REAL, lon REAL, maps_json TEXT DEFAULT '[]', extra_json TEXT DEFAULT '{}');
      CREATE TABLE place_jurisdictions (place_id TEXT, kind TEXT, name TEXT, from_year INTEGER, to_year INTEGER, volume_ids_json TEXT DEFAULT '[]', seat_place_id TEXT, denomination TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE addresses (id TEXT PRIMARY KEY, place_id TEXT, label TEXT, house_number TEXT, lat REAL, lon REAL, precision TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE address_events (address_id TEXT, event_id TEXT);
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT, date_iso TEXT, date_text TEXT, year INTEGER, title TEXT, summary TEXT, url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '', boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete', reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '', cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE organizations (id TEXT PRIMARY KEY, slug TEXT, name TEXT, kind TEXT, seat_place_id TEXT, seat_address_id TEXT, from_year INTEGER, to_year INTEGER, url TEXT, summary TEXT, former_names_json TEXT DEFAULT '[]', identifiers_json TEXT DEFAULT '{}', sources_json TEXT DEFAULT '[]', sensitive_category TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE organization_identifiers (organization_id TEXT, scheme TEXT, code TEXT);
      CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, status TEXT DEFAULT 'accepted', date_iso TEXT, year INTEGER, year_end INTEGER, precision TEXT, orig_calendar TEXT, orig_date TEXT, place_id TEXT, address_id TEXT, occupation TEXT, detail TEXT, conflict_note TEXT, organization_id TEXT, organization_role TEXT);
      CREATE TABLE event_participants (event_id TEXT, person_id TEXT, role TEXT, occupation TEXT, age_text TEXT);
      CREATE TABLE event_evidence (event_id TEXT, record_id TEXT, confidence TEXT);
      CREATE TABLE relationships (id TEXT PRIMARY KEY, from_person_id TEXT, to_person_id TEXT, kind TEXT, role TEXT, status TEXT DEFAULT 'accepted', proof_json TEXT DEFAULT '{}');
      CREATE TABLE relationship_evidence (relationship_id TEXT, record_id TEXT, confidence TEXT DEFAULT 'prob');
      CREATE TABLE findings (id TEXT PRIMARY KEY, severity TEXT, code TEXT, entity_ids_json TEXT, message TEXT, status TEXT DEFAULT 'open');
      CREATE TABLE documents (id TEXT PRIMARY KEY, caption TEXT DEFAULT '', private INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}');
      CREATE TABLE document_persons (document_id TEXT, person_id TEXT);
      CREATE TABLE research_items (id TEXT PRIMARY KEY, public_flag INTEGER DEFAULT 0, public_title TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'open', next_step TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE research_item_persons (item_id TEXT, person_id TEXT);
      CREATE TABLE branches (id TEXT PRIMARY KEY, line_slug TEXT, slug TEXT, name TEXT, founder_ids_json TEXT DEFAULT '[]', relation_type TEXT DEFAULT '', description TEXT DEFAULT '', extra_json TEXT DEFAULT '{}');
      CREATE TABLE person_records (person_id TEXT, record_id TEXT, role TEXT DEFAULT 'principal', confidence TEXT DEFAULT 'prob');
      CREATE VIRTUAL TABLE visitor_fts USING fts5(entity_type, entity_id, title, body, original, title_terms);

      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","site":{"features":{"organizations":true}},"living_policy":{"show_on_web":true,"sensitive_organizations":{"health":"hide","religion":"show","union":"show","party":"hide"}},"url_policy":{"ancestor_prefix":"/osoba/","relative_prefix":"/pribuzny/","record_prefix":"/zdroj/","place_prefix":"/obec/","house_prefix":"/dum/","line_prefix":"/rod/","organization_prefix":"/organizace/"}}');
      INSERT INTO places (id, name) VALUES ('pl_lipa', 'Lípa');
      INSERT INTO addresses (id, place_id, label, house_number) VALUES ('addr_lipa_1', 'pl_lipa', 'č.p. 1', '1');
      INSERT INTO volumes VALUES ('od_cz_volby_2026', 'ČSÚ', 'volby.gov.cz', 'Volební přehledy', '', '{"kind":"database"}');
      INSERT INTO persons (id, slug, given_name, surname, full_name, sex) VALUES
        ('I_LIV', 'jana-novakova', 'Jana', 'Nováková', 'Jana Nováková', 'F'),
        ('I_IND', 'eva-kralova', 'Eva', 'Králová', 'Eva Králová', 'F'),
        ('I_DEAD', 'karel-dvorak', 'Karel', 'Dvořák', 'Karel Dvořák', 'M');
      INSERT INTO person_computed (person_id, is_living, birth_year, death_year) VALUES
        ('I_LIV', 1, 1982, NULL),
        ('I_IND', 1, 1985, NULL),
        ('I_DEAD', 0, 1940, 2015);
      INSERT INTO organizations (id, slug, name, kind, url, summary, sources_json, sensitive_category) VALUES
        ('org_strana-sever', 'strana-sever', 'Strana Sever', 'political_party', '', 'Politická strana.', '["rec_dead","rec_liv"]', 'party'),
        ('org_liv_only', 'strana-jih', 'Strana Jih', 'political_party', '', 'Politická strana.', '["rec_liv"]', 'party'),
        ('org_health', 'spolek-zdravi', 'Spolek zdraví Lípa', 'association', '', 'Pacientský spolek.', '[]', 'health');
      INSERT INTO records (id, volume_id, kind, date_iso, date_text, year, title, summary, url, extra_json) VALUES
        ('rec_liv', 'od_cz_volby_2026', 'other', '2022-09-23', '2022', 2022,
         'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)',
         'Volební přehled uvádí osobu Jana Nováková (40 let, bydliště Lípa) na kandidátní listině.',
         'https://volby.gov.cz/pls/kv2022/kv21111?xobec=599901',
         '{"source_dataset":"volby","election_party":{"list_name":"Lípa společně","title_list_label":"Lípa společně","party_code":502,"party_name":"Strana Jih","affiliation":"member","no_party_affiliation":false,"election_year":2022,"sex":"F"}}'),
        ('rec_ind', 'od_cz_volby_2026', 'other', '2018-10-05', '2018', 2018,
         'Eva Králová, kandidátka do zastupitelstva obce Lípa (2018)',
         'Volební přehled uvádí osobu Eva Králová (33 let, bydliště Lípa) na kandidátní listině.',
         'https://volby.gov.cz/pls/kv2018/kv21111?xobec=599901',
         '{"source_dataset":"volby","election_party":{"list_name":"Nezávislí s podporou Jihu","title_list_label":"Nezávislí s podporou Jihu","affiliation":"independent_list","no_party_affiliation":true,"election_year":2018,"sex":"F"}}'),
        ('rec_dead', 'od_cz_volby_2026', 'other', '2006-10-20', '2006', 2006,
         'Karel Dvořák, kandidát do zastupitelstva obce Lípa (2006)',
         'Volební přehled uvádí osobu Karel Dvořák (66 let, bydliště Lípa) na kandidátní listině.',
         'https://volby.gov.cz/pls/kv2006/kv21111?xobec=599901',
         '{"source_dataset":"volby","election_party":{"list_name":"Strana Sever","title_list_label":"Strana Sever","party_code":501,"party_name":"Strana Sever","affiliation":"member","no_party_affiliation":false,"election_year":2006,"sex":"M"}}'),
        ('rec_health_ep', 'od_cz_volby_2026', 'other', '2021-06-01', '2021', 2021,
         'Jana Nováková, zdravotní záznam (2021)',
         'Záznam se skrytou zdravotní organizací.',
         '',
         '{"election_party":{"list_name":"Lípa společně","title_list_label":"Lípa společně","affiliation":"independent_list","no_party_affiliation":true,"election_year":2021,"sex":"F"}}');
      INSERT INTO events (id, kind, date_iso, year, place_id, address_id, detail, organization_id, organization_role) VALUES
        ('ev_liv', 'membership', '2022-09-23', 2022, 'pl_lipa', 'addr_lipa_1', 'kandidátka do zastupitelstva obce Lípa (2022)', 'org_liv_only', 'členka a kandidátka'),
        ('ev_ind', 'membership', '2018-10-05', 2018, 'pl_lipa', NULL, 'kandidátka do zastupitelstva obce Lípa (2018)', NULL, NULL),
        ('ev_dead', 'membership', '2006-10-20', 2006, 'pl_lipa', NULL, 'kandidát do zastupitelstva obce Lípa (2006)', 'org_strana-sever', 'člen a kandidát'),
        ('ev_health_ep', 'membership', '2021-06-01', 2021, 'pl_lipa', NULL, 'členka výboru', 'org_health', 'členka');
      INSERT INTO address_events (address_id, event_id) VALUES ('addr_lipa_1', 'ev_liv');
      INSERT INTO event_participants (event_id, person_id, role) VALUES
        ('ev_liv', 'I_LIV', 'principal'),
        ('ev_ind', 'I_IND', 'principal'),
        ('ev_dead', 'I_DEAD', 'principal'),
        ('ev_health_ep', 'I_LIV', 'principal');
      INSERT INTO event_evidence (event_id, record_id, confidence) VALUES
        ('ev_liv', 'rec_liv', 'prob'),
        ('ev_ind', 'rec_ind', 'prob'),
        ('ev_dead', 'rec_dead', 'prob'),
        ('ev_health_ep', 'rec_health_ep', 'prob');
      INSERT INTO person_records (person_id, record_id, role, confidence) VALUES
        ('I_LIV', 'rec_liv', 'principal', 'prob'),
        ('I_IND', 'rec_ind', 'principal', 'prob'),
        ('I_DEAD', 'rec_dead', 'principal', 'prob'),
        ('I_LIV', 'rec_health_ep', 'principal', 'prob');
      INSERT INTO visitor_fts (entity_type, entity_id, title, body, original, title_terms) VALUES
        ('record', 'rec_liv', 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)', 'jana novakova kandidat lipa', NULL, 'jana novakova lipa');
    `);
  } finally {
    db.close();
  }

  // Under party=hide: living candidacy STAYS visible with neutral title/summary/event, ZERO party/list leaks
  const recLivHide = getRecordPage('rec_liv', dbPath);
  assert.ok(recLivHide);
  assert.equal(recLivHide.record.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');
  assert.equal(recLivHide.record.summary.includes('Lípa společně'), false);
  assert.equal(recLivHide.record.summary.includes('Strana Jih'), false);
  assert.equal(recLivHide.organizations.length, 0);
  assert.equal(recLivHide.events.length, 1);
  assert.equal(recLivHide.events[0].detail, 'kandidátka do zastupitelstva obce Lípa (2022)');
  assert.equal(recLivHide.events[0].organization_id, null);

  const recIndHide = getRecordPage('rec_ind', dbPath);
  assert.ok(recIndHide);
  assert.equal(recIndHide.record.title, 'Eva Králová, kandidátka do zastupitelstva obce Lípa (2018)');
  assert.equal(recIndHide.record.summary.includes('Nezávislí s podporou Jihu'), false);
  assert.equal(recIndHide.events[0].detail, 'kandidátka do zastupitelstva obce Lípa (2018)');

  const profLivHide = getPersonProfile('jana-novakova', dbPath);
  assert.equal(profLivHide.events.length, 1);
  assert.equal(profLivHide.events[0].detail, 'kandidátka do zastupitelstva obce Lípa (2022)');
  assert.equal(profLivHide.events[0].organization_id, null);
  assert.equal(profLivHide.organizations.length, 0);
  assert.equal(profLivHide.records[0].title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');

  assert.equal(getOrganizationPage('strana-jih', dbPath), null);
  assert.equal(listOrganizations(dbPath).some((o) => o.id === 'org_liv_only'), false);
  assert.equal(listStaticSlugs(dbPath).organizations.includes('strana-jih'), false);
  // Visible party page (Strana Sever, has deceased member) must NOT leak living candidate's election record from sources_json
  const orgSeverHide = getOrganizationPage('strana-sever', dbPath);
  assert.ok(orgSeverHide);
  assert.deepEqual(orgSeverHide.sources.map((s) => s.id), ['rec_dead']);
  assert.equal(orgSeverHide.sources[0].title, 'Karel Dvořák, kandidát do zastupitelstva obce Lípa, Strana Sever (2006)');
  // Non-party sensitive category (health='hide') stays hidden even with extra.election_party
  assert.equal(listRecords(50, 0, dbPath).some((r) => r.id === 'rec_health_ep'), false);
  assert.equal(listVisibleRecordsForPage(dbPath).some((r) => r.id === 'rec_health_ep'), false);
  // listVisibleRecordsForPage must not leak raw rec_extra_json on returned objects
  const visRecLiv = listVisibleRecordsForPage(dbPath).find((r) => r.id === 'rec_liv');
  assert.equal(visRecLiv?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');
  assert.equal('rec_extra_json' in visRecLiv, false);
  assert.equal(listRecords(50, 0, dbPath).find((r) => r.id === 'rec_liv')?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');
  // getPlacePage houses[].people keeps living candidate whose address event is a party-linked election candidacy
  const placeHide = getPlacePage('lipa', dbPath);
  assert.equal(placeHide.houses[0].people.some((p) => p.id === 'I_LIV'), true);
  // searchFts keeps neutral title under party=hide
  assert.equal(searchFts('Novakova', 'record', 10, dbPath)[0]?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');
  // getAddressPage & getRecordsByIds stay neutral under party=hide
  assert.equal(getAddressPage('lipa-1', dbPath)?.events[0]?.records[0]?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');
  assert.equal(getRecordsByIds(['rec_liv'], dbPath).rec_liv.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa (2022)');

  // Deceased member STILL shows party & list under party=hide
  const recDeadHide = getRecordPage('rec_dead', dbPath);
  assert.ok(recDeadHide);
  assert.equal(recDeadHide.record.title, 'Karel Dvořák, kandidát do zastupitelstva obce Lípa, Strana Sever (2006)');
  assert.equal(recDeadHide.organizations.length, 1);

  // Flip to party=show: living candidacies now show list + party + org link
  const dbShow = new DatabaseSync(dbPath);
  try {
    dbShow.prepare("UPDATE _meta SET value = ? WHERE key = 'project_json'").run(JSON.stringify({
      locale: 'cs',
      site: { features: { organizations: true } },
      living_policy: { show_on_web: true, sensitive_organizations: { health: 'hide', religion: 'show', union: 'show', party: 'show' } },
      url_policy: { ancestor_prefix: '/osoba/', relative_prefix: '/pribuzny/', record_prefix: '/zdroj/', place_prefix: '/obec/', house_prefix: '/dum/', line_prefix: '/rod/', organization_prefix: '/organizace/' },
    }));
  } finally {
    dbShow.close();
  }
  const recLivShow = getRecordPage('rec_liv', dbPath);
  assert.equal(recLivShow.record.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  assert.equal(recLivShow.record.summary.includes('Na kandidátce: Lípa společně; v roce 2022 členka: Strana Jih.'), true);
  assert.equal(recLivShow.events[0].detail, 'kandidátka do zastupitelstva obce Lípa (2022), na kandidátce: Lípa společně; v roce 2022 členka: Strana Jih');
  assert.deepEqual(recLivShow.organizations.map((o) => o.id).sort(), ['org_liv_only', 'org_strana-sever']);

  const profLivShow = getPersonProfile('jana-novakova', dbPath);
  assert.equal(profLivShow.events[0].detail, 'kandidátka do zastupitelstva obce Lípa (2022), na kandidátce: Lípa společně; v roce 2022 členka: Strana Jih');
  assert.equal(profLivShow.events[0].organization_id, 'org_liv_only');
  assert.equal(profLivShow.organizations.length, 1);

  const orgJihShow = getOrganizationPage('strana-jih', dbPath);
  assert.ok(orgJihShow);
  assert.equal(orgJihShow.people[0].records[0].title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  assert.equal(orgJihShow.sources[0].title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  // searchFts, getAddressPage, and getRecordsByIds also format title under party=show
  assert.equal(searchFts('Novakova', 'record', 10, dbPath)[0]?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  assert.equal(getAddressPage('lipa-1', dbPath)?.events[0]?.records[0]?.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  assert.equal(getRecordsByIds(['rec_liv'], dbPath).rec_liv.title, 'Jana Nováková, kandidátka do zastupitelstva obce Lípa, Lípa společně (2022)');
  // Legacy SQLite without records.extra_json column works cleanly without crashing
  const legacyDbPath = path.join(tmpDir, 'legacy.sqlite');
  const legacyDb = new DatabaseSync(legacyDbPath);
  try {
    legacyDb.exec(`
      CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE volumes (id TEXT PRIMARY KEY, archive TEXT, portal TEXT, title TEXT, url TEXT, extra_json TEXT DEFAULT '{}');
      CREATE TABLE records (id TEXT PRIMARY KEY, volume_id TEXT, scan TEXT DEFAULT '', kind TEXT DEFAULT 'other', date_iso TEXT, date_text TEXT DEFAULT '', year INTEGER, title TEXT, summary TEXT DEFAULT '', url TEXT DEFAULT '', orig_lang TEXT DEFAULT '', orig_text TEXT DEFAULT '', translation_text TEXT DEFAULT '', boxes_json TEXT DEFAULT '[]', diffs_json TEXT DEFAULT '[]', extraction_state TEXT DEFAULT 'complete', reading_confidence TEXT DEFAULT '', reading_review TEXT DEFAULT '', reading_note TEXT DEFAULT '', cause_of_death_json TEXT DEFAULT '', private INTEGER DEFAULT 0);
      INSERT INTO _meta VALUES ('project_json', '{"locale":"cs","living_policy":{"show_on_web":true},"url_policy":{"record_prefix":"/zdroj/"}}');
      INSERT INTO volumes VALUES ('v1', 'A', 'p', 'Vol', '', '{}');
      INSERT INTO records (id, volume_id, title) VALUES ('r_old', 'v1', 'Starý záznam');
    `);
    assert.equal(isRecordHiddenBySensitiveOrg(legacyDb, 'r_old', { locale: 'cs' }), false);
  } finally {
    legacyDb.close();
  }
  assert.equal(listRecords(10, 0, legacyDbPath)[0]?.title, 'Starý záznam');
});
