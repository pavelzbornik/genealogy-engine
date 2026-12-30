import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { getPersonProfile } from '../src/lib/database/people.ts';
import { buildFullFamilyGraph } from '../src/lib/familyTreeGraph.ts';
import { getFamilyPage, getFullFamilyList, exportGedcom551 } from '../src/lib/views.ts';
import { searchFts } from '../src/lib/database/search.ts';
import { releaseCopy } from '../src/lib/restricted.ts';
import { computeGivenNames } from '../src/lib/insights.ts';

for (const [locale, missing, partial, never, still, age, burial] of [
  ['en', 'Name unknown', 'Given name unknown', 'Never named', 'Stillborn', 'Died aged two hours', 'Buried in 1878'],
  ['cs', 'Jméno neznámé', 'Křestní jméno neznámé', 'Bez uděleného jména', 'Mrtvě narozené dítě', 'Úmrtí ve věku 2 hodin', 'Pohřeb v roce 1878'],
  ['fr', 'Nom inconnu', 'Prénom inconnu', 'Aucun prénom donné', 'Enfant mort-né', 'Décès à deux heures', 'Inhumation en 1878'],
]) test(`linked relatives and evidence in ${locale}`, (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'reed-'));
  t.after(() => { releaseCopy(); fs.rmSync(root, { recursive: true, force: true }); });
  const workspace = path.join(root, 'workspace');
  fs.mkdirSync(workspace);
  const otherDb = path.join(root, 'other.sqlite');
  const db = execFileSync('python3', ['-m', 'engine.web.scripts.fixtures.unnamed_people', workspace, locale],
    { cwd: '../..', encoding: 'utf8', env: { ...process.env, GENEALOGY_ENGINE_DB: otherDb } }).trim();
  assert.equal(fs.existsSync(otherDb), false);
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

test('a known surname alone never becomes a given name', () => {
  assert.deepEqual(computeGivenNames([{ surname: 'Reed', full_name: 'Reed', given_name: '' }], {}), []);
});
