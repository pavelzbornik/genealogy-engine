import assert from 'node:assert/strict';
import { privacySite, searchPage } from './privacySite.mjs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { chromium } from 'playwright';
import { indexSearch } from './pagefind.mjs';

const profiles = ['/person/mara/', '/relative/ivy/', '/lineage/vale/mill/mara/'];
const questions = ['When did Mara move to Brookford?', 'Where was the family bakery?'];
const privateTerms = ['veiledtitle', 'veiledstep', 'veilednote', 'veiledevent', 'veiledreason',
  'veiledtask', 'veiledcontact', 'veileddraft', 'veiledflag', 'veileddecoy', 'veiledid'];
const publishedTerms = ['Brookford', 'bakery', 'school', 'Łukasz', 'Søren', 'Großheim', 'Lukasz', 'Soren', 'Grossheim', 'Łukasz Soren Grossheim'];

function checkPages(pages, published) {
  for (const [route, html] of Object.entries(pages)) {
    assert.ok(!/veiled/i.test(html), `Private research in ${route}`);
    assert.doesNotMatch(html, /rawrule|rawmessage|rawchain|Ontology|ontological|hard conflicts|soft warnings/i,
      `Check findings in ${route}`);
    if (!published) assert.ok(!/Brookford|bakery|school register|moveitem|shopitem/i.test(html), `Stale research in ${route}`);
  }
  for (const route of profiles) {
    const html = pages[route];
    if (route === '/relative/ivy/') assert.ok(html.includes('Independent memoir'), route);
    else if (!published) assert.ok(!html.includes('Open Research</h2>'), route);
    assert.ok(!/moveitem|shopitem/.test(html), route);
    if (published) {
      for (const text of [...questions, 'In progress', 'Waiting', 'Check the Brookford school register for 1891.']) {
        assert.ok(html.includes(text), `${route} missing ${text}`);
      }
    }
  }
  const research = pages['/research/'];
  const embedded = research.match(/<script[^>]+id="bd-data"[^>]*>(.*?)<\/script>/s);
  if (published) {
    assert.ok(pages['/'].includes('2 open research questions'));
    const data = JSON.parse(embedded[1]);
    assert.equal(data.openCount, 2);
    assert.deepEqual(data.items.map(item => item.id).sort(), ['moveitem', 'shopitem']);
    assert.equal(data.items.find(item => item.id === 'shopitem').remaining, null);
    assert.ok(embedded[1].includes('The 1891 register lists Mara at Brookford School.'));
    const cards = research.slice(0, embedded.index);
    for (const title of questions) assert.ok(cards.includes(title));
  } else {
    assert.ok(!pages['/'].includes('open research questions'));
    assert.equal(embedded, null);
    assert.ok(research.includes('No open research items yet.'));
  }
}

/** The filters, the view switch and the reset button work in the browser and keep the page's shared address. */
async function checkFilters(browser, base) {
  const page = await browser.newPage();
  const titles = () => page.locator('#bd-results .bd-item h3').allTextContents();
  await page.goto(base + '/research/');
  await page.click('[data-status="cekame"]');
  assert.deepEqual(await titles(), [questions[1]]);
  assert.match(page.url(), /\?stav=cekame$/);
  await page.click('[data-view="seznam"]');
  assert.match(page.url(), /stav=cekame&pohled=seznam$/);
  assert.equal(await page.locator('.bd-source').count(), 0);
  await page.fill('#bd-q', 'zzz');
  await page.click('#bd-reset');
  assert.deepEqual((await titles()).sort(), questions.toSorted());
  await page.goto(base + '/research/?stav=probiha');
  assert.deepEqual(await titles(), [questions[0]]);
  await page.close();
}

test('visitor research across SSR, static pages and Pagefind before and after withdrawal', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'visitor-research-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true, maxRetries: 3 }));
  const { python, build, start, out } = privacySite(t, root, root, path.join(root, 'engine.sqlite'));
  const fixture = state => python('-m', 'engine.web.scripts.fixtures.visitor_research', root, state);
  fixture('published');
  const base = await start();
  async function get(route) {
    const response = await fetch(base + route, { redirect: 'error' });
    assert.equal(response.status, 200, route);
    return response.text();
  }
  const browser = await chromium.launch();
  t.after(() => browser.close());
  for (const published of [true, false]) {
    if (!published) fixture('withdrawn');
    const authorHits = python('cli.py', '--root', root, 'search', 'veiledtitle', '--type', 'research');
    assert.match(authorHits, /veiledid/);
    assert.match(authorHits, /moveitem/);
    const routes = ['/', '/overview/', '/research/', '/search/', ...profiles];
    const pages = {};
    for (const route of routes) pages[route] = await get(route);
    checkPages(pages, published);
    if (published) await checkFilters(browser, base);
    for (const term of [...privateTerms, ...publishedTerms]) {
      for (const filter of ['', '&type=research']) {
        const html = await get('/search/?q=' + term + filter);
        const hit = published && publishedTerms.includes(term);
        assert.equal(html.includes('No results found.'), !hit, term + filter);
        if (hit) {
          assert.ok(html.includes(term === 'bakery' ? questions[1] : questions[0]), term);
          assert.ok(!/veiled/i.test(html));
        }
      }
    }
    build('static');
    const files = {};
    for (const file of fs.readdirSync(out, { recursive: true })) {
      if (file.endsWith('.html')) {
        const route = '/' + file.split(path.sep).join('/').replace(/index\.html$/, '');
        files[route] = fs.readFileSync(path.join(out, file), 'utf8');
      }
    }
    checkPages(files, published);
    assert.ok(files['/search/'].includes('PagefindUI'));
    const spellings = fs.readFileSync(path.join(out, 'pagefind', 'spellings.js'), 'utf8');
    assert.equal(spellings.includes('großheim'), published);
    assert.doesNotMatch(spellings, /veiled/i);
    const wordFiles = fs.readdirSync(path.join(out, 'pagefind')).filter(file => file.startsWith('words-'));
    const words = wordFiles.map(file => fs.readFileSync(path.join(out, 'pagefind', file), 'utf8')).join('');
    assert.doesNotMatch(words, /veiled/i);
    assert.equal(words.includes('"brookford"'), published);
    assert.equal(words.includes('"søren"'), published);
    await checkIndex(browser, out, published);
  }
});

test('Pagefind requires every prefix and preserves native and ordinary spellings', async (t) => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'search-prefix-'));
  const browser = await chromium.launch();
  t.after(async () => {
    await browser.close();
    fs.rmSync(out, { recursive: true, force: true });
  });
  fs.mkdirSync(path.join(out, 'search'));
  for (const [file, text] of [
    ['search/index.html', 'Search'], ['native.html', 'Søren Weiß'], ['ordinary.html', 'Sorenson'],
    ['short.html', 'We walk so far'], ['long.html', 'Walking farther'], ['names.html', 'Jean-Pierre O’Neill Côte-d’Or'],
  ]) {
    fs.writeFileSync(path.join(out, file), `<html lang="en"><body>${text}</body></html>`);
  }
  indexSearch({ webDir: process.cwd(), repoRoot: path.resolve('../..'), outDir: out });
  const page = await searchPage(browser, out);
  for (const [term, expected] of [
    ['Soren', ['/native.html', '/ordinary.html']], ['Søren', ['/native.html', '/ordinary.html']],
    ['Weiss', ['/native.html']], ['Weiß', ['/native.html']], ['Weissbach', []],
    ['Soren Weiss', ['/native.html']], ['Soren nonexistent', []],
    ['JeanPierre', ['/names.html']], ['Pierre', ['/names.html']], ['ONeill', ['/names.html']],
    ['Côte-d’Or', ['/names.html']], ['walking', ['/long.html']], ['walk', ['/long.html', '/short.html']],
  ]) {
    const { urls, count } = await page.evaluate(async query => {
      const index = await import('/pagefind/pagefind.js');
      const { results, unfilteredResultCount } = await index.search(query);
      return { urls: await Promise.all(results.map(async hit => (await hit.data()).url)), count: unfilteredResultCount };
    }, term);
    assert.deepEqual(urls.sort(), expected, term);
    assert.equal(count, expected.length, term);
  }
});

async function checkIndex(browser, out, published) {
  const page = await searchPage(browser, out);
  await page.locator('.pagefind-ui__search-input').fill('Lukasz Soren Grossheim');
  if (published) {
    const first = page.locator('.pagefind-ui__result').first();
    // Pagefind shows a placeholder until the result fragment supplies the link and excerpt.
    await first.locator('.pagefind-ui__result-link').first().waitFor({ timeout: 8000 });
    assert.match(await first.innerText(), /Łukasz, Søren and Großheim/);
  } else {
    await page.getByText(/no results for/i).first().waitFor({ timeout: 8000 });
    assert.equal(await page.locator('.pagefind-ui__result').count(), 0);
  }
  const publicWords = [...publishedTerms, 'Luka', 'Gros'];
  for (const term of ['Vale', ...publicWords, ...privateTerms]) {
    const hits = await page.evaluate(async query => {
      const index = await import('/pagefind/pagefind.js');
      const { results } = await index.search(query);
      return Promise.all(results.map(result => result.data()));
    }, term);
    const urls = hits.map(hit => hit.url);
    const expected = term === 'Vale' || (published && publicWords.includes(term));
    assert.equal(hits.length > 0, expected, term + ': ' + urls);
    assert.equal(new Set(urls).size, urls.length);
    if (published && publicWords.includes(term)) {
      assert.ok(urls.includes('/research/'), term + ': ' + urls);
      if (term === 'Grossheim') {
        assert.match(hits.find(hit => hit.url === '/research/').excerpt, /<mark>Großheim/);
      }
      assert.ok(urls.includes('/person/mara/'), term + ': ' + urls);
    }
    assert.ok(!/veiled/i.test(JSON.stringify(hits)), term);
  }
  await page.close();
}
