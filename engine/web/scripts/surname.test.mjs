import test from 'node:test';
import assert from 'node:assert/strict';
import { classFor, mixColor, surnameView, mapRegions, decadeBars, legendFills, sourceHtml } from '../src/lib/surname.ts';

const geo = {
  viewBox: '0 0 100 100',
  attribution: 'Outlines: test',
  regions: {
    '69': { name: 'Rhône', d: 'M0,0L1,1Z' },
    '42': { name: 'Loire', d: 'M1,1L2,2Z' },
    '01': { name: 'Ain', d: 'M2,2L3,3Z' },
  },
};

const entry = {
  names: ['FONTANEL'],
  origin: { text: 'A diminutive of *fontaine*.', sources: ['A. Dauzat, *Dictionnaire* (1951)'] },
  stats: {
    provider: 'fr-insee',
    edition: '2018',
    unit: 'births',
    period: [1891, 2000],
    total: 400,
    by_name: { FONTANEL: 400 },
    regions: { '42': 131, '69': 170, '9D': 35 },
    pooled: 64,
    decades: { '1901': 52, '1891': 41, '1911': 38 },
  },
};

test('classFor uses the provider thresholds', () => {
  assert.deepEqual([170, 150, 149, 100, 99, 50, 49, 30, 29, 0].map((n) => classFor('fr-insee', n)), [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]);
  assert.deepEqual([25, 24, 10, 9, 5, 4, 1, 0].map((n) => classFor('cz-mvcr', n)), [0, 1, 1, 2, 2, 3, 3, 4]);
});

test('mixColor mixes the lineage colour into the paper colour', () => {
  assert.equal(mixColor('#6C8A9F', 1), '#6c8a9f');
  assert.equal(mixColor('#6C8A9F', 0.75), '#90a6b4');
  assert.equal(mixColor('#6C8A9F', 0.5), '#b4c1c9');
  assert.equal(mixColor('#6C8A9F', 0.3), '#d0d7d9');
  assert.equal(mixColor('#6C8A9F', 0), '#fbf8f2');
});

test('legendFills ends with the empty fill', () => {
  assert.deepEqual(legendFills('fr-insee', '#6C8A9F'), ['#6c8a9f', '#90a6b4', '#b4c1c9', '#d0d7d9', '#efe9de']);
  assert.equal(legendFills('cz-mvcr', '#9A6B4F').length, 5);
});

test('surnameView sorts regions and decades and renders the origin', () => {
  const v = surnameView(entry, { name: 'Fontanel', forms: ['Fontanel'] }, geo, 'en');
  assert.equal(v.displayName, 'Fontanel');
  assert.equal(v.origin.html, 'A diminutive of <em>fontaine</em>.');
  assert.deepEqual(v.origin.sources, ['A. Dauzat, <em>Dictionnaire</em> (1951)']);
  assert.deepEqual(v.stats.regions.map((r) => [r.code, r.name, r.count]), [['69', 'Rhône', 170], ['42', 'Loire', 131], ['9D', 'La Réunion', 35]]);
  assert.deepEqual(v.stats.decades, [{ start: 1891, count: 41 }, { start: 1901, count: 52 }, { start: 1911, count: 38 }]);
  assert.deepEqual(v.stats.byName, [{ name: 'FONTANEL', count: 400 }]);
});

test('surnameView: Czech plural lineage names fall back to a form or the first name', () => {
  const cz = { names: ['RYBNÍČEK', 'RYBNÍČKOVÁ'], origin: { text: 'From *rybník*.', sources: ['S'] }, stats: null };
  assert.equal(surnameView(cz, { name: 'Rybníčkové', forms: [] }, geo, 'cs').displayName, 'Rybníček');
  assert.equal(surnameView(cz, { name: 'Rybníčkové', forms: ['Rybnýček'] }, geo, 'cs').displayName, 'Rybnýček');
  assert.equal(surnameView(null, { name: 'X', forms: [] }, geo, 'en'), null);
  assert.equal(surnameView({ names: ['X'] }, { name: 'X', forms: [] }, geo, 'en'), null);
});

test('mapRegions fills every outline and titles the ones with counts', () => {
  const v = surnameView(entry, { name: 'Fontanel', forms: [] }, geo, 'en');
  const paths = mapRegions(v.stats, geo, '#6C8A9F');
  assert.equal(paths.length, 3);
  const byCode = Object.fromEntries(paths.map((p) => [p.code, p]));
  assert.equal(byCode['69'].fill, '#6c8a9f');
  assert.equal(byCode['42'].fill, '#90a6b4');
  assert.equal(byCode['01'].fill, '#efe9de');
  assert.equal(byCode['01'].title, null);
  assert.equal(byCode['42'].title, 'Loire (42): 131');
});

test('decadeBars scales to the tallest decade and labels every other tick', () => {
  const bars = decadeBars([{ start: 1891, count: 41 }, { start: 1901, count: 82 }, { start: 1911, count: 0 }]);
  assert.equal(bars.length, 3);
  assert.equal(bars[1].height, 142);
  assert.equal(bars[0].height, 71);
  assert.equal(bars[2].height, 0);
  assert.deepEqual(bars.map((b) => b.tick), [true, false, true]);
  assert.ok(bars[0].x < bars[1].x);
});

test('Czech total takes the plural form of its count', async () => {
  const { getDictionary, pluralize } = await import('../src/i18n/index.ts');
  const cs = getDictionary('cs').lineages.surnameTotalCz;
  assert.equal(pluralize(1, cs, 'cs'), 'člověk v Česku');
  assert.equal(pluralize(3, cs, 'cs'), 'lidé v Česku');
  assert.equal(pluralize(407, cs, 'cs'), 'lidí v Česku');
  const en = getDictionary('en').lineages.surnameTotalCz;
  assert.equal(pluralize(1, en, 'en'), 'person in Czechia');
  assert.equal(pluralize(2, en, 'en'), 'people in Czechia');
});

test('sourceHtml turns a bare URL into a short link to its site', () => {
  assert.equal(
    sourceHtml('J. Roux, *Noms*, « Fontanel », https://www.example.org/noms/f.html.'),
    'J. Roux, <em>Noms</em>, « Fontanel », <a href="https://www.example.org/noms/f.html" target="_blank" rel="noopener">example.org ↗</a>.',
  );
  assert.equal(sourceHtml('A. Dauzat, *Dictionnaire* (1951)'), 'A. Dauzat, <em>Dictionnaire</em> (1951)');
  assert.equal(sourceHtml('[Roux](https://example.org/r)'), '<a href="https://example.org/r" target="_blank" rel="noopener">Roux</a>');
  assert.equal(sourceHtml('see (https://example.org/a_b)'), 'see (<a href="https://example.org/a_b" target="_blank" rel="noopener">example.org ↗</a>)');
});

test('sourceHtml keeps the whole URL and leaves existing links alone', () => {
  assert.equal(
    sourceHtml('see https://example.org/wiki/Name_(surname)*x*.'),
    'see <a href="https://example.org/wiki/Name_(surname)*x*" target="_blank" rel="noopener">example.org ↗</a>.',
  );
  assert.equal(
    sourceHtml('[Link](https://example.org/?next=https://other.example/a)'),
    '<a href="https://example.org/?next=https://other.example/a" target="_blank" rel="noopener">Link</a>',
  );
  assert.equal(
    sourceHtml('https://example.org/?a=1&b=2'),
    '<a href="https://example.org/?a=1&amp;b=2" target="_blank" rel="noopener">example.org ↗</a>',
  );
});

test('sourceHtml leaves a URL inside image or link syntax alone', () => {
  for (const s of ['![https://e.org/x](y.jpg)', '[a](https://e.org/a) https://e.org/b', '[x](![a](https://e.org/c))']) {
    const html = sourceHtml(s);
    for (const [, attrs] of html.matchAll(/<[a-z]+([^>]*)>/g)) assert.ok(!/=\s*"[^"]*</.test(attrs) && !attrs.replace(/"[^"]*"/g, '""').includes('<'), html);
  }
});

test('dictionary cards keep evidence status separate from editorial review', () => {
  const match = { name: 'Lipovický', page: 136, gloss: 'Lipovice', status: 'gloss_candidate',
    excerpts: ['Lipovicky (Lipovice)', 'Lipovický (od Lipovic)'] };
  const book = { source: 'Printed book', matches: [match] };
  const view = (book, origin) => surnameView({ book, origin }, { name: 'Lipovický' }, null, 'cs');
  assert.equal(view(book).book.state, 'possible');
  assert.equal(view(book).book.matches[0].excerpts.length, 2);
  assert.equal(view({ ...book, matches: [] }).book.state, 'missing');
  assert.equal(view({ ...book, matches: [], unavailable: true }).book.state, 'unavailable');
  assert.equal(view({ ...book, matches: [{ ...match, gloss: '', status: 'passage' }] }).book.state, 'mention');
  const origin = { meaning: 'From Lipovice', text: 'A place.', sources: ['Book'], status: 'reviewed', category: 'Place' };
  const reviewed = view(book, origin);
  assert.equal(reviewed.origin.meaning, origin.meaning);
  assert.equal(reviewed.origin.category, 'Place');
  assert.equal(reviewed.origin.reviewed, true);
  assert.equal(view({ ...book, review_needed: true }, origin).book.reviewNeeded, true);
  assert.equal(view(book, { ...origin, status: 'possible' }).origin.reviewed, false);
  assert.equal(view(undefined, origin).book, null);
});

test('excerpts highlight whole accented spellings and keep markup literal', () => {
  const book = { source: 'Book', matches: [
    { name: 'Lipovický', page: 21, status: 'text_only', excerpts: ['<b>Lipovicky</b> Lipovickým.'] },
    { name: 'Lipovický', page: 12, status: 'index_only', excerpts: [] },
  ] };
  const { matches } = surnameView({ book }, { name: 'Lipovický' }, null, 'cs').book;
  assert.deepEqual(matches[0].excerpts[0].filter(x => x.mark).map(x => x.text), ['Lipovicky']);
  assert.equal(matches[0].excerpts[0].map(x => x.text).join(''), '<b>Lipovicky</b> Lipovickým.');
  assert.equal(matches[1].status, 'index_only');
});

test('index-only references do not assert that the text mentions the name', () => {
  const book = { source: 'Book', matches: [{ name: 'Lipovický', page: 12, status: 'index_only', excerpts: [] }] };
  assert.equal(surnameView({ book }, { name: 'Lipovický' }, null, 'en').book.state, 'index');
});

test('two readings prompt comparison without treating a transcription as an authored heading', () => {
  const match = { name: 'Lipovický', page: 136, gloss: 'Lipovice', status: 'gloss_candidate',
    excerpts: ['Lipovicky (Lipovice)', 'Lipovický (od Lipovic)'] };
  const entry = { book: { source: 'Book', matches: [match] } };
  const v = surnameView(entry, { name: 'Lipovický' }, null, 'en');
  assert.equal(v.book.differentReadings, true);
  assert.equal(v.origin, null);
});

test('evidence never downgrades an existing explanation', () => {
  const match = { name: 'Lipovický', status: 'gloss_candidate', gloss: 'Lipovice', page: 136, excerpts: [] };
  const book = { source: 'Book', matches: [match] };
  const view = (origin, data = book) => surnameView({ origin, book: data }, { name: 'Lipovický' }, null, 'en');
  assert.equal(view(entry.origin).possible, false);
  assert.equal(view(undefined).possible, true);
  assert.equal(view({ ...entry.origin, meaning: 'Spring', status: 'possible' }).possible, true);
  assert.equal(view(entry.origin, { ...book, unavailable: true, matches: [] }).showUnavailable, false);
  assert.equal(view(undefined, { ...book, unavailable: true, matches: [] }).showUnavailable, true);
});

import { DatabaseSync } from 'node:sqlite';
import { inseeCoverage, coveragePercent } from '../src/lib/inseeCoverage.ts';

function births() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE persons(id INTEGER PRIMARY KEY, surname, maiden_surname);
    CREATE TABLE person_computed(person_id INTEGER PRIMARY KEY, birth_year, death_year, birth_place_id, in_main_component);
    CREATE TABLE places(id INTEGER PRIMARY KEY, country, admin_code);
  `);
  return { db, add(year, code, { surname = 'Fontanel', maiden = '', country = 'FR', death = null, main = 1 } = {}) {
    const { lastInsertRowid: id } = db.prepare('INSERT INTO persons VALUES(NULL,?,?)').run(surname, maiden);
    if (code) db.prepare('INSERT INTO places VALUES(?,?,?)').run(id, country, code);
    db.prepare('INSERT INTO person_computed VALUES(?,?,?,?,?)').run(id, year, death, id, main);
  }};
}

test('coverage follows connected birth surnames once per person and refreshes from the tree', () => {
  const { db, add } = births();
  add(1891, '42001', { maiden: '  Fóntanel ', surname: 'Other', death: 1972 });
  add(2000, '42001', { maiden: ' ' });
  add(1950, null);
  add(1950, '42001', { main: 0 });
  add(1950, '42001', { maiden: 'Other' });
  add(1945, '42001', { death: 1971 });
  add(1890, '42001');
  add(2001, '42001');
  add(1960, '42001', { country: 'BE' });
  assert.deepEqual(inseeCoverage(db, entry.stats), { count: 3, unknown: 1, regions: { '42': 2 } });
  add(1946, '2A004', { death: 1971 });
  assert.equal(inseeCoverage(db, entry.stats).regions['2A'], 1);
  assert.equal(inseeCoverage(db, entry.stats).count, 4);
  db.close();
});

test('overseas scope, variants and unavailable denominators', () => {
  const { db, add } = births();
  add(1899, '97101');
  add(1900, '97101', { death: 1950 });
  add(1950, '97501', { surname: 'Fontanels' });
  add(1970, '97601');
  const stats = { ...entry.stats, by_name: { FONTANEL: 300, FONTANELS: 100 } };
  assert.deepEqual(inseeCoverage(db, stats), { count: 2, unknown: 0, regions: { '9A': 1, '9E': 1 } });
  assert.equal(inseeCoverage(db, { ...stats, provider: 'cz-mvcr' }), null);
  assert.equal(inseeCoverage(db, { ...stats, total: 0 }), null);
  assert.equal(inseeCoverage(db, { ...stats, by_name: { FONTANEL: 300, OTHER: 0 } }), null);
  assert.equal(coveragePercent(1, 150, 'fr').replace(/\s/g, ' '), '0,67 %');
  assert.equal(coveragePercent(0, 100, 'en'), '0.00%');
  assert.equal(coveragePercent(1, 0, 'fr'), null);
  db.close();
});

test('only the cited Kotík edition links to the corresponding National Library page', () => {
  const view = (source, page) => surnameView({ book: { source, matches: [{ page, name: 'Test', excerpts: [] }] } }, { name: 'Test' }, geo, 'en').book.matches[0];
  const title = 'Antonín Kotík, Naše příjmení (Praha, 1897)';
  assert.equal(view(title, 50).url, 'https://ndk.cz/view/uuid:21318cf0-28b5-11dd-93aa-000d606f5dc6?page=uuid:46430330-fddf-11e6-8830-005056827e51');
  assert.equal(view(title, 0).url, null);
  assert.equal(view('Other book', 50).url, null);
});

test('only published French birth figures receive national and departmental ratios', () => {
  const coverage = { count: 3, unknown: 1, regions: { '42': 2 } };
  const view = (stats) => surnameView({ stats }, { name: 'Fontanel' }, geo, 'fr', coverage).stats;
  const fr = view({ ...entry.stats, regions: { '42': 150, '01': 100, '69': 0 } });
  assert.equal(fr.coverage.percent.replace(/\s/g, ' '), '0,75 %');
  assert.equal(fr.coverage.unknown, 1);
  assert.equal(fr.regions[0].coverage.percent.replace(/\s/g, ' '), '1,33 %');
  assert.equal(fr.regions[1].coverage.count, 0);
  assert.equal(fr.regions[2].coverage, null);
  const cz = view({ ...entry.stats, provider: 'cz-mvcr', unit: 'residents' });
  assert.equal(cz.coverage, null);
  assert.equal(cz.regions[0].coverage, null);
});

test('pooled counts across spellings can hide part of a departmental denominator', () => {
  const stats = { ...entry.stats, by_name: { FONTANEL: 300, FONTANELS: 100 } };
  const births = { count: 2, unknown: 0, regions: { '42': 2 } };
  const v = surnameView({ stats }, { name: 'Fontanel' }, geo, 'fr', births).stats;
  assert.equal(v.coverage.count, 2);
  assert.ok(v.regions.every(r => r.coverage === null));
});

test('missing country or department contributes only to the national estimate', () => {
  const { db, add } = births();
  add(1950, '42001', { country: '' });
  add(1950, ' ');
  add(1950, null);
  add(1945, null, { death: 1971 });
  add(1950, ' ', { country: 'BE' });
  assert.deepEqual(inseeCoverage(db, entry.stats), { count: 3, unknown: 3, regions: {} });
  db.exec("INSERT INTO places VALUES(3, 'FR', '42001')");
  assert.deepEqual(inseeCoverage(db, entry.stats), { count: 3, unknown: 2, regions: { '42': 1 } });
  db.exec("UPDATE places SET country = 'BE' WHERE id = 3");
  assert.deepEqual(inseeCoverage(db, entry.stats), { count: 2, unknown: 2, regions: {} });
  db.close();
});

test('Czech coverage includes presumed survivors and name variants across components', async () => {
  const { mvcrCoverage } = await import('../src/lib/mvcrCoverage.ts');
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE persons(id INTEGER PRIMARY KEY, surname, living_override);
    CREATE TABLE person_computed(person_id, in_main_component, birth_year, death_year, is_living);
    CREATE TABLE events(id, kind, status, precision, year, year_end, month, place_id, address_id);
    CREATE TABLE places(id, country);
    CREATE TABLE addresses(id, place_id);
    CREATE TABLE event_participants(event_id, person_id, role);
    INSERT INTO persons VALUES(1,'Veselý',NULL),(2,'Veselá',NULL),(3,'Veselý',NULL),(4,'Other',NULL),(5,'Vesela',NULL),(6,'Veselý',0),(7,'Veselý',1),(8,'Veselá',1),(9,'Veselý',NULL);
    INSERT INTO person_computed VALUES(1,1,1980,2020,0),(2,1,1890,1950,0),(3,0,1970,2021,0),(4,1,1970,NULL,0),(5,1,1930,NULL,0),(6,1,1930,NULL,0),(7,1,NULL,NULL,1),(8,1,2018,NULL,1),(9,1,1917,NULL,0);
    INSERT INTO places VALUES(1,'CZ');
    INSERT INTO events VALUES(1,'residence','accepted','month',2017,NULL,2,1,NULL);
    INSERT INTO event_participants VALUES(1,1,'resident'),(1,1,'principal'),(1,2,'principal'),(1,3,'mentioned');
  `);
  db.exec(`ALTER TABLE persons ADD COLUMN slug;
    ALTER TABLE persons ADD COLUMN sex;
    ALTER TABLE persons ADD COLUMN maiden_surname;
    CREATE TABLE relationships(kind, role, status, from_person_id, to_person_id);
    UPDATE persons SET sex=CASE WHEN id=4 THEN 'F' ELSE 'M' END;`);
  const stats = { provider: 'cz-mvcr', unit: 'residents', period: [2017,2017], by_name: { VESELÝ: 60, VESELÁ: 40 }, total: 100 };
  assert.deepEqual(mvcrCoverage(db, stats), { count: 4, total: 100, residents: 0, inferred: 0 });
  db.exec('UPDATE events SET month=1');
  const counts = mvcrCoverage(db, stats);
  assert.equal(counts.residents, 1);
  const view = surnameView({ stats }, { name: 'Veselý' }, geo, 'cs', null, counts).stats;
  assert.equal(view.treeShare.percent.trim(), '4,00 %');
  assert.equal(view.residentShare.percent.trim(), '1,00 %');
  db.exec("UPDATE persons SET slug='abroad' WHERE id=5; CREATE TABLE branches(id,extra_json);");
  db.prepare("INSERT INTO branches VALUES(?,?)").run('overseas', JSON.stringify({member_slugs: ['abroad']}));
  const exclude = {branches: ['overseas'], people: ['3']};
  assert.equal(mvcrCoverage(db, stats, [], 100, exclude).count, 2);
  db.exec("UPDATE places SET country='US'");
  assert.equal(mvcrCoverage(db, stats, [], 100, exclude).count, 1);
  db.exec("UPDATE events SET status='superseded'");
  assert.equal(mvcrCoverage(db, stats).residents, 0);
  db.exec("INSERT INTO relationships VALUES('couple','marriage','accepted',3,4)");
  assert.equal(mvcrCoverage(db, stats).count, 5);
  assert.equal(mvcrCoverage(db, stats).inferred, 1);
  assert.equal(mvcrCoverage(db, stats, [], 100, exclude).count, 2);
  db.exec(`INSERT INTO events VALUES(2,'marriage','accepted','year',2019,NULL,NULL,NULL,NULL);
           INSERT INTO event_participants VALUES(2,3,'principal'),(2,4,'principal');`);
  assert.equal(mvcrCoverage(db, stats).count, 4);
  db.exec("UPDATE events SET year=2009 WHERE id=2");
  assert.equal(mvcrCoverage(db, stats).count, 5);
  db.exec("INSERT INTO relationships VALUES('spouse','spouse','accepted',4,1)");
  assert.equal(mvcrCoverage(db, stats).count, 4);
  db.close();
});
