// The whole website of a made-up family with `living_policy.show_on_web` off and on, live and static.
// Run with `npm run test:privacy`. Needs no family workspace and publishes nothing.
import assert from 'node:assert/strict';
import { execFile, execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { gunzipSync } from 'node:zlib';

const LABELS = { en: 'Living person', cs: 'Žijící osoba', fr: 'Personne vivante' };
// Names, places, ids and addresses of the living, in any kind of file. Teodora's house number is 41.
const NAMES = /teodora|barnaby|odalys|florizel|wexcombe|isolde|zanfordham|yelverby|quennerby|clocks|horologist/i;
// Their years, in files people read. Program files and styles hold such numbers too.
const YEARS = /\b(1988|1959|1985|2015|2016|2019)\b/;
const LIVING_PAGES = ['/person/teodora-vale-1988/', '/person/I1/', '/person/OLDTEODORA/', '/person/barnaby-vale-1959/', '/relative/odalys_vale/',
  '/relative/florizel-wexcombe/', '/relative/isolde-wexcombe/', '/osoba/teodora-vale-1988/', '/personne/barnaby-vale-1959/',
  '/person/teodora-vale-1988/sheet/', '/relative/florizel-wexcombe/sheet/', '/record/rec_teodora/', '/record/rec_wedding/', '/house/zanfordham-41/', '/place/zanfordham/', '/organization/teodora/', '/organization/org_teodora/', '/photo/doc_group/', '/foto/doc_group/'];
const LIVING_MEDIA = ['rec_teodora', 'rec_barnaby', 'rec_wedding', 'rec_census', 'doc_barnaby', 'doc_group'].flatMap((id) => [`/img/${id}.jpg`, `/sources/${id}.jpg`]);
const LISTS = ['/', '/ancestors/', '/overview/', '/family-tree/', '/family-tree.json', '/fan/', '/fan-poster.svg', '/tree.ged', '/log/', '/log-index.json',
  '/news/', '/stories/', '/highlights/', '/map/', '/calendar/', '/places/', '/houses/', '/records/', '/research/', '/lineages/', '/organizations/', '/book/', '/search/',
  ...['Teodora', 'Barnaby', 'Vale', 'Zanfordham', 'Clocks', '1988'].map((word) => `/search/?q=${word}`)];

const leak = (text) => text.match(new RegExp(`.{0,80}(?:${NAMES.source}|${YEARS.source}).{0,60}`, 'is'))?.[0];

/** Every page of the live site: the lists, and whatever they link to. */
async function crawl(base) {
  const pages = {};
  const queue = [...LISTS];
  while (queue.length) {
    const route = queue.shift();
    if (route in pages) continue;
    const response = await fetch(base + route);
    if (!/text|json|svg/.test(response.headers.get('content-type') ?? '')) { pages[route] = ''; continue; }
    pages[route] = `${response.status} ${await response.text()}`;
    for (const [, href] of pages[route].matchAll(/href="(\/[^"#]*)/g)) if (!href.startsWith('/_astro/')) queue.push(href.replaceAll('&amp;', '&'));
  }
  return pages;
}

/** Every file of a static build as text, the packed search index unpacked. */
function readAll(out) {
  const files = {};
  for (const name of fs.readdirSync(out, { recursive: true }).map((f) => f.split(path.sep).join('/'))) {
    const full = path.join(out, name);
    if (!fs.statSync(full).isFile()) continue;
    const raw = fs.readFileSync(full);
    files[name] = (raw[0] === 0x1f && raw[1] === 0x8b ? gunzipSync(raw) : raw).toString('utf8');
  }
  return files;
}

test('living people on the live site and in static builds', async (t) => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'living-privacy-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 }));
  /** A workspace and its own copy of the website's code, so builds can run side by side and leave the working tree alone. */
  const site = (name, show) => {
    const root = path.join(temp, name), web = path.join(temp, `${name}-engine`, 'web');
    for (const folder of [root, web]) fs.mkdirSync(folder, { recursive: true });
    for (const part of ['src', 'scripts', 'gate', 'astro.config.mjs', 'package.json', 'tsconfig.json']) fs.cpSync(part, path.join(web, part), { recursive: true });
    fs.symlinkSync(path.resolve('node_modules'), path.join(web, 'node_modules'), 'junction');
    fs.cpSync('../ontology', path.join(web, '..', 'ontology'), { recursive: true }); // word lists that the site shares with the engine
    const env = { ...process.env, GENEALOGY_MEDIA_ROOT: root, GENEALOGY_ENGINE_DB: path.join(root, 'work', 'engine.sqlite'),
      GENEALOGY_STATIC_OUT: './dist-static', GENEALOGY_MODE: 'server', HOST: '127.0.0.1', PORT: '0' };
    const set = (locale, shown) => execFileSync('python3', ['-m', 'engine.web.scripts.fixtures.living_family', root, locale, String(shown)], { cwd: '../..', env });
    set('en', show);
    const build = (mode) => promisify(execFile)('npm', ['run', `build:${mode}`], { cwd: web, env, maxBuffer: 1e8 });
    return { root, web, env, set, build, out: path.join(web, 'dist-static') };
  };
  const off = site('off', false), on = site('on', true);
  await Promise.all([off.build('ssr'), on.build('static')]);
  await off.build('static');

  await t.test('static, setting off: no file and no file name tells anything', () => {
    const files = readAll(off.out);
    assert.ok(files['person/cuthbert-vale/index.html'].includes('Cuthbert Vale'));
    assert.ok(files['pagefind/pagefind.js'] && Object.keys(files).some((f) => f.endsWith('.pf_fragment')));
    const leaks = Object.entries(files).filter(([name, text]) => NAMES.test(name) || NAMES.test(text) || (/\.(html|json|ged|svg|txt|pf_fragment)$|_redirects$/.test(name) && (YEARS.test(name) || YEARS.test(text))));
    assert.deepEqual(leaks.map(([name, text]) => `${name}: ${leak(name + ' ' + text)}`), []);
    for (const page of [...LIVING_PAGES, ...LIVING_MEDIA]) assert.ok(!(page.slice(1) in files) && !(`${page.slice(1)}index.html` in files), page);
    assert.ok('img/rec_cuthbert.jpg' in files && 'img/doc_cuthbert.jpg' in files);
    assert.match(files['photo/doc_cuthbert/index.html'], /Cuthbert Vale[\s\S]*Name not shown[\s\S]*Not known yet[\s\S]*By the wheel/);
    assert.match(files['person/cuthbert-vale/index.html'], /href="\/photo\/doc_cuthbert\/#m1"/);
  });

  await t.test('static, setting on: they are all there', () => {
    const files = readAll(on.out);
    for (const page of ['person/teodora-vale-1988', 'person/barnaby-vale-1959', 'relative/odalys_vale', 'relative/florizel-wexcombe', 'record/rec_teodora', 'house/zanfordham-41', 'place/zanfordham']) assert.ok(`${page}/index.html` in files, page);
    assert.match(files['person/teodora-vale-1988/index.html'], /Teodora Vale[\s\S]*1988[\s\S]*Zanfordham/);
    assert.ok(Object.entries(files).some(([name, text]) => name.endsWith('.pf_fragment') && text.includes('Teodora')));
    assert.ok('img/rec_teodora.jpg' in files);
    // The large-print sheet leaves living people out here too: they have none, and those of others don't name them.
    for (const page of ['person/teodora-vale-1988', 'person/barnaby-vale-1959', 'relative/florizel-wexcombe']) {
      assert.ok(!(`${page}/sheet/index.html` in files) && !files[`${page}/index.html`].includes('/sheet/"'), page);
    }
    assert.match(files['person/cuthbert-vale/index.html'], /href="\/person\/cuthbert-vale\/sheet\/"/);
    assert.match(files['person/cuthbert-vale/sheet/index.html'], /Cuthbert Vale[\s\S]*Philippa Marrowby/);
    // A sheet links back to its own person, and the id of Odalys's late son, which is his address, holds her name.
    for (const [name, text] of Object.entries(files)) {
      if (name.endsWith('/sheet/index.html')) assert.equal(leak(text.replaceAll(`href="/${name.slice(0, -'sheet/index.html'.length)}"`, '')), undefined, name);
    }
    // A face of someone living is a number and a label, in the page's source too.
    assert.match(files['photo/doc_group/index.html'], /Cuthbert Vale[\s\S]*Philippa Marrowby[\s\S]*Living person/);
    for (const name of ['photo/doc_group/index.html', 'photo/doc_cuthbert/index.html']) assert.equal(leak(files[name]), undefined, name);
    assert.ok(!Object.values(files).some((text) => text.includes('"name":"Living person"')));
  });

  const server = spawn(process.execPath, ['dist/server/entry.mjs'], { cwd: off.web, env: off.env, stdio: ['ignore', 'pipe', 'inherit'] });
  t.after(async () => { if (server.kill()) await once(server, 'exit'); });
  const base = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('SSR startup timed out')), 15000);
    server.on('exit', (code) => { clearTimeout(timer); reject(new Error(`SSR exited with ${code}`)); });
    server.stdout.on('data', (chunk) => {
      const url = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (url) { clearTimeout(timer); resolve(url[0]); }
    });
  });

  for (const [locale, label] of Object.entries(LABELS)) {
    await t.test(`live, setting off, ${locale}: no page tells anything, and the tree stays connected`, async () => {
      off.set(locale, false);
      const pages = await crawl(base);
      assert.ok(pages['/person/cuthbert-vale/'].startsWith('200'));
      assert.ok(pages[`/${locale === 'cs' ? 'foto' : 'photo'}/doc_cuthbert/`].startsWith('200'), 'the profile links to the photo page');
      assert.deepEqual(JSON.parse(pages['/log-index.json'].slice(4)).entries.map((e) => [e.id, e.pages]), [['log_2', 'Brookford estates: 1-4']]);
      const broken = Object.entries(pages).filter(([route, text]) => /^[45]/.test(text) && !/^\/organi[sz]a/.test(route));
      assert.deepEqual(broken.map(([route, text]) => `${route} ${text.slice(0, 60)}`), []);
      // The search page repeats the word that was asked for.
      const leaks = Object.entries(pages).map(([route, text]) => [route, route.includes('?q=') ? text.replaceAll(decodeURIComponent(route.split('?q=')[1]), '') : text])
        .filter(([route, text]) => !route.includes('?q=') && (NAMES.test(route) || YEARS.test(route)) || NAMES.test(text) || YEARS.test(text));
      assert.deepEqual(leaks.map(([route, text]) => `${route}: ${leak(text)}`), []);
      for (const page of [...LIVING_PAGES, ...LIVING_MEDIA]) assert.equal((await fetch(base + page)).status, 404, page);
      assert.equal((await fetch(`${base}/img/rec_cuthbert.jpg`)).status, 200);

      const { root, people } = JSON.parse(pages['/family-tree.json'].slice(4));
      const mother = Object.entries(people).find(([, p]) => p.name === 'Rosalind Marchbanks')[0];
      assert.equal(Object.keys(people).length, 11);
      assert.deepEqual([people[root].name, people[root].slug, people[root].page, people[root].years], [label, null, null, '']);
      const father = people[root].parents.find((id) => id !== mother);
      assert.equal(people[father].name, label);
      assert.ok(people[father].parents.some((id) => people[id].name === 'Cuthbert Vale'));
      assert.equal(Object.values(people).filter((p) => p.name === label).length, 5);
      assert.ok(Object.values(people).some((p) => p.name === 'Ignatz Vale'), 'born too long ago to be living');
      assert.equal(Object.values(people).filter((p) => p.name === { en: 'Private person', cs: 'Soukromá osoba', fr: 'Personne privée' }[locale]).length, 1);
      for (const route of ['/person/cuthbert-vale/', '/person/rosalind-marchbanks/', '/ancestors/', '/fan/', '/fan-poster.svg', '/tree.ged']) assert.ok(pages[route].includes(label), route);
    });
  }

  await t.test('live, setting on: the same server shows them again', async () => {
    off.set('en', true);
    const pages = await crawl(base);
    for (const page of ['/person/teodora-vale-1988/', '/person/barnaby-vale-1959/', '/relative/odalys_vale/', '/record/rec_teodora/', '/house/zanfordham-41/', '/place/zanfordham/']) assert.ok(pages[page].startsWith('200'), page);
    for (const page of ['/person/teodora-vale-1988/', '/relative/odalys_vale/']) assert.equal((await fetch(`${base}${page}sheet/`)).status, 404, page);
    assert.ok(pages['/search/?q=Barnaby'].includes('/person/barnaby-vale-1959/'));
    assert.ok(!pages['/family-tree.json'].includes('"name":"Living person"'));
  });
});
