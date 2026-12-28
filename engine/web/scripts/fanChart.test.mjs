import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { renderFanChartSvg } from '../src/lib/fanChart.ts';

// Made-up tree. Shown marks: k6 (father of k3, born 1871), k9 (mother of k4, born 1960, with
// consent), k35 (mother of k17, no birth year, generation 4). Hidden: k5 (mother of k2, born 1945,
// no consent), k16 (father of k8, no birth year, generation 3), k14 (father of k7, but a
// relationship gives one, so the mark is stale).
function makeDb(locale = 'cs', { consent = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ge-fan-'));
  const dbPath = path.join(dir, 'engine.sqlite');
  const db = new DatabaseSync(dbPath);
  db.exec(`
    CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE persons (id TEXT PRIMARY KEY, given_name TEXT, full_name TEXT, slug TEXT, sex TEXT, extra_json TEXT DEFAULT '{}');
    CREATE TABLE person_computed (
      person_id TEXT PRIMARY KEY, is_direct_ancestor INTEGER, is_living INTEGER,
      primary_kekule INTEGER, all_kekules_json TEXT, derived_status TEXT,
      birth_year INTEGER, death_year INTEGER,
      birth_precision TEXT, birth_year_end INTEGER, death_precision TEXT, death_year_end INTEGER
    );
    CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT, year INTEGER);
    CREATE TABLE relationships (id TEXT PRIMARY KEY, kind TEXT, from_person_id TEXT, to_person_id TEXT, role TEXT, status TEXT);
  `);
  db.prepare('INSERT INTO _meta VALUES (?, ?)').run('project_json', JSON.stringify({
    id: 'test', name: 'Test', locale, living_policy: { show_on_web: true }, url_policy: { ancestor_prefix: '/osoba/' },
  }));
  const insP = db.prepare('INSERT INTO persons VALUES (?,?,?,?,?,?)');
  const insPC = db.prepare('INSERT INTO person_computed VALUES (?,?,?,?,?,?,?,?,?,NULL,?,NULL)');
  const mark = (role, extra = {}) => JSON.stringify({ unnamed_parents: { [role]: { record_id: 'rec_b', ...extra } } });
  const person = (id, k, slug, name, sex, extra, born, bornHow = 'year', died = null, diedHow = null) => {
    insP.run(id, name.split(' ')[0], name, slug, sex, extra);
    insPC.run(id, 1, 0, k, `[${k}]`, 'doc', born, died, bornHow, diedHow);
  };
  person('p1', 1, 'eva-root', 'Eva Root', 'F', '{}', 1975);
  person('p2', 2, 'karel-father', 'Karel Father', 'M', mark('mother'), 1945);
  person('p3', 3, 'marie-mother', 'Marie Mother', 'F', mark('father'), 1871);
  person('p4', 4, 'josef-grandpa', 'Josef Grandpa', 'M', mark('mother', consent ? { public: true } : {}), 1960);
  person('p7', 7, 'anna-hillova', 'Anna Hillová', 'F', mark('father'), 1850);
  person('p8', 8, 'jan-great', 'Jan Great', 'M', mark('father'), null);
  person('p15', 15, 'tomas-reed', 'Tomáš Reed', 'M', '{}', 1820);
  person('p17', 17, 'rozalie-old', 'Rozálie Old', 'F', mark('mother'), null);
  db.prepare('INSERT INTO records VALUES (?,?,?)').run('rec_b', 'baptism', 1871);
  const insR = db.prepare('INSERT INTO relationships VALUES (?,?,?,?,?,?)');
  insR.run('r1', 'parent_child', 'p7', 'p3', 'mother', 'accepted');
  insR.run('r2', 'parent_child', 'p15', 'p7', 'father', 'accepted');
  db.close();
  return { dir, dbPath };
}

const count = (s, needle) => s.split(needle).length - 1;

test('fan hatches an unnamed parent slot and closes its wedge to the outermost ring', () => {
  const { dir, dbPath } = makeDb('cs');
  try {
    const { svg } = renderFanChartSvg('web', dbPath);
    assert.equal(count(svg, 'fill="url(#unnamed-hatch)"'), 3);
    // k35 already sits in the outermost drawn ring, so only k6 and k9 have a wedge beyond them
    assert.equal(count(svg, 'fill="url(#unnamed-hatch-faint)"'), 2);
    assert.equal(count(svg, 'data-unnamed="1"'), 3);
    assert.ok(svg.includes('josef-grandpa/" data-slug="josef-grandpa" data-name="matka neuvedena"'), 'consent shows a recent mark');
    assert.ok(svg.includes('rozalie-old/" data-slug="rozalie-old" data-name="matka neuvedena"'), 'generation 4 with no birth year');
    assert.ok(!svg.includes('data-slug="jan-great" data-name="otec neuveden"'), 'generation 3 with no birth year stays hidden');
    assert.ok(!svg.includes('data-slug="karel-father" data-name="matka neuvedena"'), 'recent child without consent');
    assert.ok(!svg.includes('data-slug="anna-hillova" data-name="otec neuveden"'), 'a relationship gives the father');
    assert.ok(svg.includes('křest 1871'), 'second line names the record, lowercased');
    // deepest person is generation 4, so slots reach ring 5, which ends at 1380
    const wedges = svg.match(/<path d="[^"]+" fill="url\(#unnamed-hatch-faint\)"/g) ?? [];
    assert.ok(wedges.every((w) => w.includes('A1380,1380')), wedges.join('\n'));
    // the unflagged missing slots stay the plain grey
    assert.ok(svg.includes('fill="#ECE8E0"'));
    // popover data: link to the child's page, the other parent, no re-root
    assert.match(svg, /<a href="\/osoba\/marie-mother\/" data-slug="marie-mother" data-name="otec neuveden" data-years="matka: Anna Hillová · křest 1871" data-unnamed="1"/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('the marks of children who count as living stay hidden', () => {
  const { dir, dbPath } = makeDb('cs');
  try {
    const db = new DatabaseSync(dbPath);
    db.exec("UPDATE person_computed SET is_living = 1 WHERE person_id IN ('p3', 'p17')");
    db.close();
    const { svg } = renderFanChartSvg('web', dbPath);
    assert.equal(count(svg, 'data-unnamed="1"'), 1);
    assert.ok(!svg.includes('data-slug="rozalie-old" data-name="matka neuvedena"'));
    assert.ok(!svg.includes('data-slug="marie-mother" data-name="otec neuveden"'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('without consent a recent mark stays hidden', () => {
  const { dir, dbPath } = makeDb('cs', { consent: false });
  try {
    const { svg } = renderFanChartSvg('web', dbPath);
    assert.equal(count(svg, 'data-unnamed="1"'), 2);
    assert.ok(!svg.includes('data-slug="josef-grandpa" data-name="matka neuvedena"'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('re-rooting keeps the mark and judges age by the full-chart generation', () => {
  const { dir, dbPath } = makeDb('cs');
  try {
    let { svg } = renderFanChartSvg('web', dbPath, 'marie-mother');
    assert.equal(count(svg, 'data-unnamed="1"'), 1);
    // at karel-father, rozalie-old sits at relative generation 3 but is generation 4 on the full chart
    ({ svg } = renderFanChartSvg('web', dbPath, 'karel-father'));
    assert.ok(svg.includes('data-slug="rozalie-old" data-name="matka neuvedena"'));
    assert.ok(svg.includes('data-slug="josef-grandpa" data-name="matka neuvedena"'));
    assert.ok(!svg.includes('data-slug="jan-great" data-name="otec neuveden"'));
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

test('rough years are words where they fit and signs with a legend where they do not', () => {
  const { dir, dbPath } = makeDb('en');
  try {
    const db = new DatabaseSync(dbPath);
    const set = (id, k, b, bp, d, dp) => {
      db.prepare('DELETE FROM person_computed WHERE person_id = ?').run(id);
      db.prepare("INSERT OR REPLACE INTO persons SELECT ?, given_name, full_name, ?, sex, '{}' FROM persons WHERE id = 'p8'").run(id, `s-${id}`);
      db.prepare('INSERT INTO person_computed VALUES (?,1,0,?,?,?,?,?,?,NULL,?,NULL)').run(id, k, `[${k}]`, 'doc', b, d, bp, dp);
    };
    set('p4', 4, 1850, 'approx', 1902, 'before');
    set('p600', 600, 1650, 'approx', 1702, 'before');
    db.close();
    for (const mode of ['web', 'poster']) {
      const { svg } = renderFanChartSvg(mode, dbPath);
      assert.ok(svg.includes('about\u00a01850\u00a0– before\u00a01902'), mode);
      assert.ok(svg.includes('<title>about\u00a01650\u00a0– before\u00a01702</title>≈1650–&lt;1702'), mode);
      assert.ok(svg.includes('≈ about · &lt; before<'), mode);
      assert.ok(!/<1702/.test(svg), 'the sign is escaped');
      assert.ok(!svg.includes('Years missing'), 'nothing is left out here');
    }
    const more = new DatabaseSync(dbPath);
    more.prepare("INSERT INTO person_computed VALUES ('p9000',1,0,9000,'[9000]','doc',1400,1450,'year',NULL,'year',NULL)").run();
    more.prepare("INSERT INTO persons VALUES ('p9000','A','Ada Far','ada-far','F','{}')").run();
    more.close();
    const poster = renderFanChartSvg('poster', dbPath).svg;
    assert.ok(!poster.includes('1400–1450') && poster.includes('Years missing on this sheet, people: 1'));
    assert.ok(renderFanChartSvg('web', dbPath).svg.includes('data-years="about\u00a01650\u00a0– before\u00a01702"'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
