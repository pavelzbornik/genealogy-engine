import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { renderFanChartSvg } from '../src/lib/fanChart.ts';

// Made-up tree: root (k1), father (k2, born 1945, mother marked unnamed but too recent),
// mother (k3, born 1871, father marked unnamed), paternal grandfather (k4, born 1920, father
// marked unnamed with consent), maternal grandmother (k7, father marked unnamed but a
// relationship gives one, so the mark is stale).
function makeDb(locale = 'cs') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-fan-'));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  db.exec(`
    CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE persons (id TEXT PRIMARY KEY, given_name TEXT, full_name TEXT, slug TEXT, sex TEXT, extra_json TEXT DEFAULT '{}');
    CREATE TABLE person_computed (
      person_id TEXT PRIMARY KEY, is_direct_ancestor INTEGER, is_living INTEGER,
      primary_kekule INTEGER, all_kekules_json TEXT, derived_status TEXT,
      birth_year INTEGER, death_year INTEGER
    );
    CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT, year INTEGER);
    CREATE TABLE relationships (id TEXT PRIMARY KEY, kind TEXT, from_person_id TEXT, to_person_id TEXT, role TEXT, status TEXT);
  `);
  db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
    id: 'test', name: 'Test', locale, url_policy: { ancestor_prefix: '/osoba/' },
  }));
  const insP = db.prepare('INSERT INTO persons VALUES (?,?,?,?,?,?)');
  const insPC = db.prepare('INSERT INTO person_computed VALUES (?,?,?,?,?,?,?,?)');
  const mark = (role, extra = {}) => JSON.stringify({ unnamed_parents: { [role]: { record_id: 'rec_b', ...extra } } });
  insP.run('p1', 'Eva', 'Eva Root', 'eva-root', 'F', '{}');
  insPC.run('p1', 1, 1, 1, '[1]', 'doc', 1975, null);
  insP.run('p2', 'Karel', 'Karel Father', 'karel-father', 'M', mark('mother'));
  insPC.run('p2', 1, 0, 2, '[2]', 'doc', 1945, 2010);
  insP.run('p3', 'Marie', 'Marie Mother', 'marie-mother', 'F', mark('father'));
  insPC.run('p3', 1, 0, 3, '[3]', 'doc', 1871, 1940);
  insP.run('p4', 'Josef', 'Josef Grandpa', 'josef-grandpa', 'M', mark('father', { public: true }));
  insPC.run('p4', 1, 0, 4, '[4]', 'doc', 1920, 1990);
  insP.run('p7', 'Anna', 'Anna Hillová', 'anna-hillova', 'F', mark('father'));
  insPC.run('p7', 1, 0, 7, '[7]', 'doc', 1850, 1910);
  insP.run('p15', 'Tomáš', 'Tomáš Reed', 'tomas-reed', 'M', '{}');
  insPC.run('p15', 1, 0, 15, '[15]', 'doc', 1820, 1880);
  db.prepare('INSERT INTO records VALUES (?,?,?)').run('rec_b', 'baptism', 1871);
  const insR = db.prepare('INSERT INTO relationships VALUES (?,?,?,?,?,?)');
  insR.run('r1', 'parent_child', 'p7', 'p3', 'mother', 'accepted');
  insR.run('r2', 'parent_child', 'p15', 'p7', 'father', 'accepted');
  db.close();
  return { dir, dbPath };
}

const count = (s, needle) => s.split(needle).length - 1;

test('fan hatches an unnamed parent slot and closes its wedge to the rim', () => {
  const { dir, dbPath } = makeDb('cs');
  try {
    const { svg } = renderFanChartSvg('web', dbPath);
    // Shown: k6 (father of k3, child born 1871) and k8 (father of k4, consent given).
    // Hidden: k5 (child born 1945, no consent). Stale: k14 (relationship gives the father).
    assert.equal(count(svg, 'fill="url(#unnamed-hatch)"'), 2);
    assert.equal(count(svg, 'fill="url(#unnamed-hatch-faint)"'), 2);
    assert.equal(count(svg, 'otec neuveden'), 6, 'two slot labels, plus data-name and aria-label on each link');
    assert.ok(!svg.includes('matka neuvedena'), 'a recent child keeps the plain empty slot');
    assert.ok(svg.includes('Křest 1871'), 'second line names the record');
    // the faint wedge runs from the slot's outer edge to the outer ring of the chart (ring 10 ends at 2240)
    const wedges = svg.match(/<path d="[^"]+" fill="url\(#unnamed-hatch-faint\)"/g) ?? [];
    assert.ok(wedges.every((w) => w.includes('A2240,2240')), wedges.join('\n'));
    // the unflagged missing slots (k5, k12, k13 ...) stay the plain grey
    assert.ok(svg.includes('fill="#ECE8E0"'));
    // popover data: link to the child's page, the other parent, no re-root
    assert.match(svg, /<a href="\/osoba\/marie-mother\/" data-slug="marie-mother" data-name="otec neuveden" data-years="matka: Anna Hillová · Křest 1871" data-unnamed="1"/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('re-rooting keeps the mark on the child', () => {
  const { dir, dbPath } = makeDb('cs');
  try {
    const { svg } = renderFanChartSvg('web', dbPath, 'marie-mother');
    assert.equal(count(svg, 'fill="url(#unnamed-hatch)"'), 1);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('poster legend has the unnamed entry in every locale', () => {
  for (const [locale, label, slot] of [
    ['cs', 'neuveden v matrice, konec linie', 'otec neuveden'],
    ['en', 'not named in the register, line ends', 'father not named'],
    ['fr', 'non nommé dans le registre, fin de lignée', 'père non nommé'],
  ]) {
    const { dir, dbPath } = makeDb(locale);
    try {
      const { svg } = renderFanChartSvg('poster', dbPath);
      assert.ok(svg.includes(label), `${locale} legend`);
      assert.ok(svg.includes(slot), `${locale} slot label`);
      assert.ok(svg.includes('id="unnamed-hatch"'), 'poster defines the pattern');
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});
