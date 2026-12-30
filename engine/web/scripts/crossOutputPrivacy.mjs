// The same Ashwell workspace as tests/test_privacy_contracts.py.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { chromium } from 'playwright';
import { privacySite, readAll, searchPage } from './privacySite.mjs';

const hidden = /\bMary\b|\bJane\b|\bHale\b|sealed(?:note|title|step|case|question|search|reply|camera|group|face|caption|trade|birth|certificate|living)|bookonly|wheelwright portrait/i;
const dates = /\b(?:1981|1898|1975|1948)\b/;
const withdrawn = /millwrights|millcase|waterwheel|millrace/i;

function check(route, text, published) {
  const full = route + '\n' + text;
  assert.ok(!hidden.test(full), route + ' exposes ' + full.match(hidden)?.[0]);
  if (!published) assert.ok(!withdrawn.test(full), route + ' still mentions the question');
  if (route.endsWith('/') || /\.(html|json|ged|svg|txt|pf_fragment)$/.test(route)) {
    const date = dates.exec(full);
    if (date) assert.fail(route + ' exposes ' + full.slice(date.index - 90, date.index + 90));
  }
}

test('the Ashwell family on the live site and in a rebuilt static index', async t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'ashwell-privacy-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 }));
  const root = path.join(temp, 'family');
  const { python, build, start, out } = privacySite(t, temp, root, path.join(root, 'work', 'engine.sqlite'));
  const fixture = state => python('tests/privacy_family.py', state, root);
  fixture('create');
  const base = await start();
  const browser = await chromium.launch();
  t.after(() => browser.close());

  for (const published of [true, false]) {
    if (!published) fixture('withdraw');
    for (const route of ['/', '/family-tree.json', '/tree.ged', '/fan-poster.svg', '/log-index.json',
      '/research/', '/person/tom-ashwell-1921/', '/photo/mill/']) {
      const response = await fetch(base + route, { redirect: 'error' });
      assert.equal(response.status, 200, route);
      const text = await response.text();
      check(route, text, published);
      if (route === '/research/') assert.equal(text.includes('Millwrights at Brockmere'), published);
      if (route === '/family-tree.json') {
        assert.match(text, /Ned Ashwell/);
        assert.match(text, /Living person/);
        assert.match(text, /Private person/);
      }
    }
    assert.equal((await fetch(base + '/img/mill.jpg')).status, 200);
    for (const route of ['/relative/mary-ashwell-1981/', '/person/jane-hale-1898/', '/relative/I4/', '/person/I8/',
      '/photo/sealedgroup/', '/photo/sealedface/', '/img/sealedgroup.jpg', '/sources/sealedface.jpg']) {
      assert.equal((await fetch(base + route)).status, 404, route);
    }
    build('static');
    const files = readAll(out);
    assert.ok(files['img/mill.jpg']);
    assert.ok(files['family-tree.json'].includes('Ned Ashwell'));
    assert.equal(files['research/index.html'].includes('Millwrights at Brockmere'), published);
    for (const [file, text] of Object.entries(files)) check(file, text, published);

    const page = await searchPage(browser, out);
    for (const term of ['Ashwell', 'Millwrights', 'Mary', 'Jane', 'Sealednote', 'Sealedsearch', 'Sealedtitle', 'Sealedquestion']) {
      const visible = term === 'Ashwell' || (published && term === 'Millwrights');
      const response = await fetch(base + '/search/?q=' + term);
      assert.equal(response.status, 200);
      assert.equal((await response.text()).includes('No results found.'), !visible, term);
      const hits = await page.evaluate(async query => {
        const index = await import('/pagefind/pagefind.js');
        const { results } = await index.search(query);
        return Promise.all(results.map(hit => hit.data()));
      }, term);
      assert.equal(hits.length > 0, visible, term);
      check('Pagefind', JSON.stringify(hits), published);
    }
    await page.close();
  }
});
