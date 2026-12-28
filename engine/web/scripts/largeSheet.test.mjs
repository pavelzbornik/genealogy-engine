// What the large-print sheet says. All people are invented.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ageAtDeath, largeSheet, longDate, sheetHeadings } from '../src/lib/largeSheet.ts';
import { getDictionary } from '../src/i18n/index.ts';

const person = (id, full_name, years, more = {}) => ({ id, full_name, years, sex: 'U', is_living: false, ...more });
const event = (id, kind, date, place_name = 'Thornwick', more = {}) => ({ id, kind, status: 'accepted', date_iso: date, year: Number(date.slice(0, 4)),
  precision: 'unknown', place_name, ...more });
const thomas = (more = {}) => ({
  person: person('t', 'Thomas Hollis', '1897–1966', { given_name: 'Thomas', surname: 'Hollis', sex: 'M' }),
  parents: [{ role: 'father', person: person('j', 'John Hollis', '1866–1931') }, { role: 'mother', person: person('m', 'Mary Ann Thorne', '1870–1944') }],
  partners: [person('a', 'Ada Brightwell', '1901–1979', { sex: 'F' })],
  children: [person('c1', 'Alfred Hollis', '1923–1944'), person('c2', 'Dorothy Pask', '1925–2009'), person('c3', 'Nora Hollis', '* 1988', { is_living: true })],
  events: [event('e1', 'birth', '1897-03-19'), event('e2', 'baptism', '1897-04-11'), event('e3', 'marriage', '1924'), event('e4', 'death', '1966'),
    event('e5', 'occupation', '1920', 'Thornwick', { occupation: 'wheelwright' }), event('e6', 'birth', '1899-01-01', 'Elsewhere', { status: 'disputed' }),
    event('e7', 'occupation', '1930', 'Thornwick', { occupation: 'bell ringer' }), ...[1931, 1932, 1933].map((y) => event(`x${y}`, 'residence', String(y)))],
  weddings: { e3: ['a'] },
  occupations: ['wheelwright'],
  documents: [{ caption: 'With Nora', img: '/img/d1.jpg', with_living: true, has_img: true }, { caption: 'About 1930', img: '/img/d2.jpg', with_living: false, has_img: true }],
  ...more,
});
const make = (locale, more, hidden = () => false) => largeSheet(thomas(more), getDictionary(locale), hidden);

test('the English sheet reads like the mock', () => {
  const s = make('en');
  assert.equal(s.subtitle, '1897–1966, wheelwright in Thornwick');
  assert.deepEqual(s.family.map((r) => [r.label, ...r.lines]), [['Father', 'John Hollis, 1866–1931'], ['Mother', 'Mary Ann Thorne, 1870–1944'], ['Wife, married 1924', 'Ada Brightwell, 1901–1979']]);
  assert.deepEqual(s.children, ['Alfred, 1923–1944', 'Dorothy Pask, 1925–2009']);
  assert.deepEqual(s.life.filter((e) => !e.extra).map((e) => [e.date, e.text]), [['19 March 1897', 'Born in Thornwick'], ['11 April 1897', 'Baptised in Thornwick'],
    ['1924', 'Married Ada in Thornwick'], ['1966', 'Died in Thornwick, aged 68 or 69']]);
  assert.deepEqual(s.life.filter((e) => e.extra).map((e) => e.text), ['Bell ringer, Thornwick', 'Residence, Thornwick', 'Residence, Thornwick']);     // three at most, and not the trade under the name
});

test('Czech and French use nouns, so no name or place needs another form', () => {
  assert.deepEqual(make('cs').life.filter((e) => !e.extra).map((e) => [e.date, e.text]), [['19. března 1897', 'Narození, Thornwick'], ['11. dubna 1897', 'Křest, Thornwick'],
    ['1924', 'Sňatek: Ada Brightwell, Thornwick'], ['1966', 'Úmrtí, Thornwick, věk: 68 nebo 69']]);
  assert.equal(make('fr').life[0].date, '19 mars 1897');
  assert.equal(make('cs').subtitle, '1897–1966, wheelwright (Thornwick)');
});

test('living relatives leave no trace, and neither does a photo with one of them', () => {
  const alive = { is_living: true };
  const s = make('en', { parents: [{ role: 'father', person: person('j', 'John Hollis', '* 1950', alive) }], partners: [person('a', 'Ada Brightwell', '* 1951', alive)] });
  assert.deepEqual([s.family, s.life.find((e) => e.text.startsWith('Married')).text], [[], 'Married in Thornwick']);
  assert.equal(s.photo.caption, 'About 1930');
  assert.doesNotMatch(JSON.stringify(s), /Nora|John|Ada|195\d|1988/);
  assert.equal(make('en', { documents: [thomas().documents[0]] }).photo, null);
});

test('someone the site hides is left out like a living relative', () => {
  const s = make('en', {}, (id) => id === 'm' || id === 'a');
  assert.deepEqual(s.family.map((r) => r.label), ['Father']);
  assert.doesNotMatch(JSON.stringify(s), /Mary|Ada/);
});

test('dates and ages say how sure they are', () => {
  assert.deepEqual([longDate('1897', 1897, 'en'), longDate('1897-03', 1897, 'cs'), longDate(null, 1850, 'fr'), longDate(null, null, 'en')], ['1897', 'březen 1897', '1850', '']);
  const [b, d] = [event('b', 'birth', '1897-03-19'), event('d', 'death', '1966-03-18')];
  assert.deepEqual([ageAtDeath(b, d), ageAtDeath(b, event('d', 'death', '1966-03-19')), ageAtDeath(b, event('d', 'death', '1966'))], [[68], [69], [68, 69]]);
  assert.deepEqual([ageAtDeath({ ...b, precision: 'approx' }, d), ageAtDeath(undefined, d)], [[], []]);
  assert.match(make('en', { events: [event('e', 'birth', '1897', 'X', { precision: 'approx' })] }).life[0].date, /^about\s1897$/);
});

test('headings follow the recorded sex', () => {
  const t = getDictionary('en');
  assert.deepEqual(['M', 'F', 'U'].map((s) => sheetHeadings(t, s).family), ['His family', 'Her family', 'Family']);
});
