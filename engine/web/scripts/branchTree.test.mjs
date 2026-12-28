import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { branchTree, hasDerivedBranches, drawingSvg } from '../src/lib/branchTree.ts';

const drawing = {
  box: [0, 0, 100, 80], center: [50, 70],
  dots: [['P1', 50, 60, 5.8, 'line'], ['P2', 50, 20, 5.8, 'line'], ['P3', 30, 40, 3.3, 'pavel'], ['P4', 70, 40, 3.3, 'small']],
  curves: [['line', 7, 0, [50, 60, 50, 50, 50, 30, 50, 20]], ['pavel', 2, 1, [50, 60, 40, 50, 30, 45, 30, 40]]],
  rings: [[1800, 20, 1, 58, 47], [1850, 30, 0, 0, 0]],
};
const family = { box: [0, 0, 90, 60], center: [45, 50], dots: [['P5', 45, 30, 3, 'horni']], curves: [], rings: [] };
const cluster = { box: [0, 0, 10, 10], center: [5, 5], dots: [['P6', 5, 5, 2.8, 'rest'], ['P7', 8, 5, 2.8, 'rest']], curves: [], rings: [] };

function fixture({ shown = true, derived = true } = {}) {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE person_computed(person_id, birth_precision, birth_year_end); CREATE TABLE persons(id TEXT PRIMARY KEY, slug, full_name);
    CREATE TABLE branches(id, line_slug, slug, name, founder_ids_json, relation_type, description, extra_json);
    INSERT INTO persons VALUES('P1','jan','Jan Rybníček'),('P2','eva','Eva & Ota <Rybníček>'),('P3','pavel','Pavel Rybníček'),
      ('P4','vit','Vít Rybníček'),('P5','ota','Ota Rybníček'),('P6','','Ida Rybníčková'),('P7','','');
    INSERT INTO branches VALUES('r/pavel','rybnicek','pavel','Pavel of Lhota','["P3"]','unlinked','From Lhota.','{"people_count":99}'),
      ('r/lost','rybnicek','lost','Lost entry','[]','unlinked','','{}'),
      ('r/koc','rybnicek','koc','The Koc family','["K1"]','by_marriage','','{}');
  `);
  if (!derived) return db;
  db.exec(`
    CREATE TABLE derived_branches(line_slug, position, slug, kind, root_person_id, attach_person_id, people, probable, year_from,
      year_to, name, auto_name, entry_id, parent_slug, auto_slug, married_in_json);
    CREATE TABLE derived_branch_members(line_slug, person_id, parent_id, part, branch_slug, probable, year, estimated);
    CREATE TABLE branch_drawings(line_slug PRIMARY KEY, data_json);
    INSERT INTO derived_branches VALUES
      ('rybnicek',0,'pavel','side','P3','P1',20,1,1830,1900,'Pavel of Lhota',0,'r/pavel','','p-p3','["r/koc"]'),
      ('rybnicek',1,'p-p4','side','P4','P1',2,0,1840,1870,'Vít Rybníček 1840',1,NULL,'','p-p4','[]'),
      ('rybnicek',2,'horni','unlinked','P5',NULL,16,0,1801,1901,'Horní',1,NULL,'','horni','[]'),
      ('rybnicek',3,'dolni','unlinked','P6',NULL,2,0,NULL,NULL,'Dolní',1,NULL,'','dolni','[]'),
      ('rybnicek',4,'inner','part','P3',NULL,3,0,1860,1890,'Inner part',0,'r/inner','pavel','x','[]');
    INSERT INTO derived_branch_members VALUES
      ('rybnicek','P1',NULL,'line','',0,1800,0),('rybnicek','P2','P1','line','',0,1830,0),('rybnicek','P3','P1','side','pavel',1,1830,1),
      ('rybnicek','P4','P1','side','p-p4',0,1840,0),('rybnicek','P5',NULL,'unlinked','horni',0,1801,0),
      ('rybnicek','P6',NULL,'rest','',0,1850,1),('rybnicek','P7',NULL,'rest','',0,1850,1);
  `);
  if (shown) db.prepare('INSERT INTO branch_drawings VALUES(?,?)').run('rybnicek', JSON.stringify({
    wide: drawing, narrow: drawing, trees: [family], clusters: [cluster],
    groups: [{ key: 'line', color: '#3b2e22', people: 2, branches: [] }, { key: 'pavel', color: '#E39A35', people: 20, branches: ['pavel'] },
      { key: 'small', color: '#A8862F', people: 5, branches: ['p-p4'] }],
    families: [{ key: 'horni', color: '#4F8587', people: 16 }],
  }));
  return db;
}
const opts = { name: 'Rybníček', locale: 'en', base: '/lineage/rybnicek/', focus: 'P2' };

test('the view counts every member once and splits them by group', () => {
  const v = branchTree(fixture(), 'rybnicek', opts);
  assert.equal(v.total, 7);
  assert.match(v.text.intro, /one person named Rybníček, 7 in all/);
  assert.deepEqual(v.groups.map((g) => [g.key, g.label, g.people]), [['line', 'Direct line', 2], ['pavel', 'Pavel of Lhota', 20], ['small', 'Smaller branches', 5]]);
  assert.deepEqual(v.families.map((f) => [f.name, f.people, f.href]), [['Horní', '16 people', '/lineage/rybnicek/horni/']]);
  assert.equal(v.rest, 2);
});

test('every branch, small ones included, has a link, and entries without a place are listed once', () => {
  const v = branchTree(fixture(), 'rybnicek', opts);
  assert.deepEqual(v.groups[1].links, [{ name: 'Open the branch', href: '/lineage/rybnicek/pavel/' }]);
  assert.match(v.groups[1].text, /1830 to 1900.*only probable/);
  assert.deepEqual(v.groups[2].links, [{ name: 'Vít Rybníček 1840', href: '/lineage/rybnicek/p-p4/' }]);
  assert.match(v.groups[2].tail, /and 3 more people without descendants/);
  assert.deepEqual(v.small, [{ name: 'Dolní', href: '/lineage/rybnicek/dolni/' }]);
  assert.deepEqual(v.unplaced, [{ name: 'Lost entry', href: '/lineage/rybnicek/lost/' }]);   // not Koc: its branch links it
});

test('a tree speaks of dashes and of highlighting only when it has them', () => {
  const view = (locale, ...sql) => {
    const db = fixture();
    for (const q of sql) db.exec(q);
    return branchTree(db, 'rybnicek', { ...opts, locale });
  };
  // The people in clusters have no curve, so a probable link among them is not a dash.
  const sure = `UPDATE branch_drawings SET data_json = json_set(data_json, '$.wide.curves[1][2]', 0, '$.narrow.curves[1][2]', 0)`;
  const lineOnly = `UPDATE branch_drawings SET data_json = json_set(json_remove(data_json, '$.groups[2]', '$.groups[1]'), '$.families', json('[]'))`;
  for (const [locale, dash] of [['en', /dashed/], ['cs', /Čárkovaný/], ['fr', /pointillé/]]) {
    assert.match(view(locale).text.intro, dash);
    assert.doesNotMatch(view(locale, sure).text.intro, dash);
    assert.ok(view(locale, sure).text.hint);
    assert.equal(view(locale, sure, lineOnly).text.hint, '');
  }
});

test('people without any drawn tree are not described by a root', () => {
  const noLine = `UPDATE branch_drawings SET data_json = json_set(data_json, '$.wide', NULL, '$.narrow', NULL, '$.groups', json('[]'))`;
  const noTree = `${noLine}; UPDATE branch_drawings SET data_json = json_set(data_json, '$.trees', json('[]'), '$.families', json('[]'))`;
  for (const [locale, root] of [['en', /root/], ['cs', /kořene/], ['fr', /racine/]]) {
    for (const [sql, rooted] of [[noLine, true], [noTree, false]]) {
      const db = fixture();
      db.exec(sql);
      const v = branchTree(db, 'rybnicek', { ...opts, locale });
      assert.equal(v.wide, null);
      assert.deepEqual(v.groups, []);
      assert.equal(root.test(v.text.intro), rooted);
      assert.equal(v.rest, 2);
    }
  }
});

test('without a drawing there are only links to the pages somebody wrote', () => {
  const v = branchTree(fixture({ shown: false }), 'rybnicek', opts);
  assert.equal(v.shown, false);
  assert.deepEqual(v.entries.map((e) => e.href), ['/lineage/rybnicek/koc/', '/lineage/rybnicek/lost/', '/lineage/rybnicek/pavel/']);
});

test('a database without the derived tables has no tree', () => {
  const db = fixture({ derived: false });
  assert.equal(hasDerivedBranches(db), false);
  assert.equal(branchTree(db, 'rybnicek', opts), null);
});

test('the drawing escapes names, says about for an estimate and gives a nameless person no tooltip', () => {
  const v = branchTree(fixture(), 'rybnicek', opts);
  const wide = drawingSvg(v.wide, v);
  assert.match(wide, /<title>Eva &amp; Ota &lt;Rybníček&gt;, 1830<\/title>/);
  assert.match(wide, /<title>Pavel Rybníček, about 1830<\/title>/);
  assert.match(wide, /stroke-dasharray="3 5"/);
  assert.match(wide, />You</);
  assert.equal((wide.match(/<circle/g) || []).length, 4);
  assert.equal((drawingSvg(v.clusters[0], v).match(/<title>/g) || []).length, 1);
  assert.doesNotMatch(drawingSvg(v.wide, v, { titles: false }), /<title>/);
});

test('names always visible are drawn in their group, escaped, and only for people the page may name', () => {
  const v = branchTree(fixture(), 'rybnicek', opts);
  assert.doesNotMatch(drawingSvg(v.wide, v), /class="nm"/);          // a database from before the names
  const names = [['P1', 'line', 60, 64, 'start', 'Jan <1800>'], ['P3', 'pavel', 20, 30, 'end', 'Pavel 1830', 25, 34],
    ['P9', 'pavel', 1, 1, 'end', 'Nobody']];
  const svg = drawingSvg({ ...v.wide, names }, v);
  assert.match(svg, /<g class="nm"><g data-g="line" [^>]*><text x="60" y="64" text-anchor="start">Jan &lt;1800&gt;<\/text><\/g>/);
  assert.match(svg, /<g data-g="pavel" [^>]*><path d="M30 40L25 34" [^>]*\/><text x="20"/);
  assert.doesNotMatch(svg, /Nobody/);
});

test('a line that ends above the focus person names its last member instead of You', () => {
  const v = branchTree(fixture(), 'rybnicek', { ...opts, focus: 'P9' });
  assert.match(drawingSvg(v.wide, v), />Eva &amp; Ota &lt;Rybníček&gt;</);
  assert.doesNotMatch(v.groups[0].text, /to you/);
});

test('an estimated year is not where the direct line starts', () => {
  const text = (sql, locale = 'en') => {
    const db = fixture();
    db.exec(sql);
    const v = branchTree(db, 'rybnicek', { ...opts, locale });
    return [v.groups[0].text, v.line];
  };
  const first = "UPDATE derived_branch_members SET year = 1770, estimated = 1 WHERE person_id = 'P1'";
  assert.deepEqual(text(first), ['The direct line, from 1830 to you.', { people: 2, from: 1830 }]);
  const all = "UPDATE derived_branch_members SET estimated = 1 WHERE part = 'line'";
  assert.deepEqual(text(all), ['The direct line to you.', { people: 2, from: null }]);
  for (const locale of ['cs', 'fr']) assert.doesNotMatch(text(all, locale)[0], /\d|null/);
  assert.deepEqual(branchTree(fixture({ shown: false }), 'rybnicek', opts).line, { people: 2, from: 1800 });
});

test('texts exist in three languages with their own plurals', () => {
  const of = (locale) => branchTree(fixture(), 'rybnicek', { ...opts, locale });
  assert.equal(of('cs').families[0].people, '16 lidí');
  assert.equal(of('fr').families[0].people, '16 personnes');
  for (const locale of ['cs', 'fr']) {
    const v = of(locale);
    assert.equal(Object.keys(v.text).length, Object.keys(of('en').text).length);
    assert.notEqual(v.text.heading, of('en').text.heading);
    assert.match(v.text.alt, /7/);
  }
  assert.match(drawingSvg(of('cs').wide, of('cs')), /asi 1830/);
  assert.match(drawingSvg(of('fr').wide, of('fr')), /vers 1830/);
});

test('a name wider in the reader’s font than measured is not cut at the edge of the drawing, but the rings are', () => {
  const v = branchTree(fixture(), 'rybnicek', opts);
  const named = { ...drawing, rings: [[1900, 60, 0, 0, 0]], names: [['P3', 'pavel', 0, 40, 'start', 'Pavel 1830']] };
  const svg = drawingSvg(named, v);
  assert.match(svg, /^<svg [^>]*overflow="visible"/);
  assert.match(svg, /<svg x="0" y="0" width="100" height="80" viewBox="0 0 100 80" overflow="hidden"><path class="ax" [^>]*><\/svg><g class="br"/);
  assert.doesNotMatch(drawingSvg({ ...named, names: [] }, v), /overflow="visible"/);
});
