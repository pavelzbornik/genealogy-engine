import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { withDb, withUnfilteredDb } from '../src/lib/database/access.ts';
import { getPersonProfile } from '../src/lib/database/people.ts';
import { buildFullFamilyGraph } from '../src/lib/familyTreeGraph.ts';
import { getFamilyPage, getFullFamilyList, exportGedcom551 } from '../src/lib/views.ts';
import { searchFts } from '../src/lib/database/search.ts';
import { releaseCopy } from '../src/lib/restricted.ts';
import { computeGivenNames } from '../src/lib/insights.ts';

function makeDb(t, locale = 'en') {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'reed-'));
  t.after(() => { releaseCopy(); fs.rmSync(root, { recursive: true, force: true }); });
  const workspace = path.join(root, 'workspace');
  fs.mkdirSync(workspace);
  const otherDb = path.join(root, 'other.sqlite');
  const db = execFileSync('python3', ['-m', 'engine.web.scripts.fixtures.unnamed_people', workspace, locale],
    { cwd: '../..', encoding: 'utf8', env: { ...process.env, GENEALOGY_ENGINE_DB: otherDb } }).trim();
  assert.equal(fs.existsSync(otherDb), false);
  return db;
}

for (const [locale, missing, partial, never, still, age, burial] of [
  ['en', 'Name unknown', 'Given name unknown', 'Never named', 'Stillborn', 'Died aged two hours', 'Buried in 1878'],
  ['cs', 'Jméno neznámé', 'Křestní jméno neznámé', 'Bez uděleného jména', 'Mrtvě narozené dítě', 'Úmrtí ve věku 2 hodin', 'Pohřeb v roce 1878'],
  ['fr', 'Nom inconnu', 'Prénom inconnu', 'Aucun prénom donné', 'Enfant mort-né', 'Décès à deux heures', 'Inhumation en 1878'],
]) test(`linked relatives and evidence in ${locale}`, (t) => {
  const db = makeDb(t, locale);
  const profile = (pid) => getPersonProfile(pid, db);
  const family = profile('thomas');
  const father = family.parents.find((p) => p.role === 'father').person;
  assert.equal(father.full_name, missing);
  assert.ok(father.profile_url);
  assert.equal(profile('father').person.statusLabel, missing);
  const child = (pid) => family.children.find((p) => p.id === pid);
  assert.equal(child('son').statusLabel, never);
  assert.equal(child('son').lifeDetail, still);
  assert.equal(child('mary').lifeDetail, still);
  assert.equal(child('mary').recordedName, 'Mary Reed');
  assert.equal(child('daughter').statusLabel, partial);
  assert.equal(child('daughter').lifeDetail, age);
  assert.equal(child('twin1').displayYears, burial);
  assert.notEqual(child('twin1').linkLabel, child('twin2').linkLabel);
  assert.equal(profile('private').person.statusLabel, partial);
  assert.equal(profile('private').person.lifeDetail, '');
  assert.doesNotMatch(JSON.stringify(profile('private').events), /three hours/);
  assert.doesNotMatch(JSON.stringify(profile('named').events), /four hours/);
  assert.equal(profile('mixed').person.lifeDetail, age);
  assert.match(JSON.stringify(profile('mixed').events), /two hours/);
  assert.equal(profile('hidden'), null);
  assert.equal(profile('recent'), null);
  const graph = buildFullFamilyGraph(db);
  assert.equal(graph.people.father.name, missing);
  assert.ok(graph.people.son.name.includes(never));
  assert.equal(graph.people.son.searchName, 'Reed');
  assert.equal(getFullFamilyList(never, '', 200, db).matched, 0);
  const familyPage = getFamilyPage('thomas-a-ellen', db);
  assert.equal(familyPage.children.find((p) => p.id === 'son').statusLabel, never);
  const ged = exportGedcom551(db);
  assert.doesNotMatch(ged.split('0 @father@ INDI')[1].split('\n0 ')[0], /1 NAME/);
  assert.match(ged, /1 HUSB @father@/);
  assert.match(ged, /0 @son@ INDI\n1 NAME \/Reed\//);
  assert.deepEqual(searchFts(never, 'person', 30, db), []);
  assert.ok(searchFts('Reed', 'person', 30, db).some((r) => r.title.includes(never)));
});

function child(db, pid) {
  const row = db.prepare(`SELECT p.extra_json, pc.reader_facts_json, ep.age_text
    FROM persons p JOIN person_computed pc ON pc.person_id=p.id
    JOIN event_participants ep ON ep.person_id=p.id JOIN events e ON e.id=ep.event_id
    WHERE p.id=? AND pc.is_living=0 AND pc.birth_year=1880 AND pc.death_year=1880
      AND ep.role='principal' AND e.kind='death' AND e.status='accepted'`).get(pid);
  return { status: JSON.parse(row.extra_json).name_status, facts: JSON.parse(row.reader_facts_json), age: row.age_text };
}

test('removing the only death record with a restricted witness keeps the age off the timeline', (t) => {
  const db = makeDb(t);
  withUnfilteredDb((source) => {
    assert.deepEqual(child(source, 'infant'), {
      status: { kind: 'unknown' }, facts: { name_status: 'unknown' }, age: 'three hours',
    });
    const records = source.prepare(`SELECT ee.record_id, r.private, v.portal, pr.role, p.privacy
      FROM event_evidence ee JOIN records r ON r.id=ee.record_id JOIN volumes v ON v.id=r.volume_id
      JOIN person_records pr ON pr.record_id=r.id JOIN persons p ON p.id=pr.person_id
      WHERE ee.event_id='infantdeath' AND p.id='hidden'`).all();
    assert.deepEqual(records.map((r) => ({ ...r })), [
      { record_id: 'rec_infantdeath', private: 0, portal: 'iiif', role: 'witness', privacy: 'restricted' },
    ]);
  }, db);
  const filtered = withDb((copy) => {
    assert.equal(copy.prepare("SELECT 1 FROM records WHERE id='rec_infantdeath'").get(), undefined);
    assert.equal(copy.prepare("SELECT 1 FROM event_evidence WHERE event_id='infantdeath'").get(), undefined);
    assert.equal(copy.prepare("SELECT 1 FROM event_participants WHERE person_id='hidden'").get(), undefined);
    return child(copy, 'infant');
  }, db);
  assert.deepEqual(filtered.facts, { name_status: 'unknown' });
  const profile = getPersonProfile('infant', db);
  const death = profile.events.find((e) => e.id === 'infantdeath');
  assert.equal(profile.person.lifeDetail, '');
  assert.deepEqual(death.evidence, []);
  assert.deepEqual([death.age_text, death.accounts[0].age_text, filtered.age], [null, null, null]);
  assert.doesNotMatch(JSON.stringify(profile.events), /three hours|rec_infantdeath/);
});

test('scrubbing a shared birth outcome keeps the named child\'s private death age off the timeline', (t) => {
  const db = makeDb(t);
  const birth = (conn) => JSON.parse(conn.prepare(
    "SELECT extra_json FROM events WHERE id='sharedbirth' AND kind='birth' AND status='accepted'").get().extra_json);
  withUnfilteredDb((source) => {
    assert.deepEqual(child(source, 'shared'), { status: undefined, facts: {}, age: 'four hours' });
    assert.deepEqual(birth(source).birth_outcome, { kind: 'live_birth', record_id: 'rec_sharedbirth' });
    assert.ok(source.prepare(`SELECT 1 FROM event_participants ep JOIN persons p ON p.id=ep.person_id
      WHERE ep.event_id='sharedbirth' AND ep.role='godparent' AND p.privacy='restricted'`).get());
    const evidence = source.prepare(`SELECT ee.record_id, r.private FROM event_evidence ee
      JOIN records r ON r.id=ee.record_id WHERE ee.event_id='shareddeath'`).all();
    assert.deepEqual(evidence.map((r) => [r.record_id, r.private]), [['rec_shareddeath', 1]]);
  }, db);
  const filtered = withDb((copy) => {
    assert.deepEqual(birth(copy), {});
    assert.equal(copy.prepare("SELECT 1 FROM event_evidence WHERE event_id='sharedbirth'").get(), undefined);
    assert.equal(copy.prepare("SELECT private FROM records WHERE id='rec_shareddeath'").get().private, 1);
    return child(copy, 'shared');
  }, db);
  assert.deepEqual(filtered.facts, {});
  const profile = getPersonProfile('shared', db);
  assert.equal(profile.person.recordedName, 'Ada Reed');
  assert.equal(profile.person.lifeDetail, '');
  const death = profile.events.find((e) => e.id === 'shareddeath');
  assert.deepEqual([death.age_text, death.accounts[0].age_text, filtered.age], [null, null, null]);
  assert.doesNotMatch(JSON.stringify(profile.events), /four hours|rec_sharedbirth|live_birth/);
});

test('filtering preserves public evidence, ordinary accounts and witness ages', (t) => {
  const db = makeDb(t);
  const kept = getPersonProfile('kept', db).events.find((e) => e.id === 'keptdeath');
  assert.deepEqual(kept.evidence.map((r) => r.record_id), ['rec_keptdeath']);
  assert.equal(kept.age_text, 'five hours');
  assert.equal(getPersonProfile('ordinary', db).events.find((e) => e.id === 'ordinarydeath').age_text, 'fifty years');
  assert.equal(getPersonProfile('father', db).linkedEvents.find((e) => e.id === 'shareddeath').age_text, 'sixty years');
  for (const pid of ['uncited', 'unlinked']) {
    const death = getPersonProfile(pid, db).events.find((e) => e.id === pid + 'death');
    assert.deepEqual(death.evidence.map((r) => r.record_id), pid === 'uncited' ? [] : [null]);
    assert.equal(death.age_text, 'one day');
  }
});

test('a known surname alone never becomes a given name', () => {
  assert.deepEqual(computeGivenNames([{ surname: 'Reed', full_name: 'Reed', given_name: '' }], {}), []);
});
