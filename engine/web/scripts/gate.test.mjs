// Tests for the Netlify invite gate (engine/web/gate/gate.template.js) and its generator (scripts/gate.mjs).
// Run: node --test scripts/gate.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { readInvites, renderGate, renderLogin, writeGate } from './gate.mjs';

const hash = (k) => createHash('sha256').update(k).digest('hex');
const { default: gate, config } = await import('data:text/javascript,' + encodeURIComponent(renderGate([hash('abc')], 'family')));

const LOGIN = '<html>login</html>';
globalThis.fetch = async (url) => {
  assert.equal(new URL(url).pathname, '/login.html');
  return new Response(LOGIN);
};

async function request(route, cookie) {
  let passed = false;
  const context = {
    cookies: { get: (n) => (n === 'family' ? cookie : undefined) },
    next: async () => { passed = true; return new Response('site'); },
  };
  const res = await gate(new Request('https://fam.netlify.app' + route), context);
  return { res, passed, body: await res.text() };
}

test('valid key in the address: cookie and redirect without the key', async () => {
  const { res, passed } = await request('/?k=abc');
  assert.equal(res.status, 302);
  assert.equal(passed, false);
  assert.equal(res.headers.get('location'), '/?_gate=1');
  const c = res.headers.get('set-cookie');
  assert.match(c, /^family=abc;/);
  for (const p of ['HttpOnly', 'Secure', 'SameSite=Lax', 'Path=/', 'Max-Age=31536000']) assert.ok(c.includes(p), p);
  assert.equal(res.headers.get('referrer-policy'), 'no-referrer');
  assert.equal(res.headers.get('cache-control'), 'no-store');
});

test('redirect keeps the path and other parameters', async () => {
  const { res } = await request('/person/jan/?k=abc&x=1');
  assert.equal(res.headers.get('location'), '/person/jan/?x=1&_gate=1');
});

test('cookie kept after a valid link: the marker leaves the address', async () => {
  const { res, passed } = await request('/person/jan/?x=1&_gate=1', 'abc');
  assert.equal(res.status, 302);
  assert.equal(passed, false);
  assert.equal(res.headers.get('location'), '/person/jan/?x=1');
  assert.equal(res.headers.get('set-cookie'), null);
});

test('cookie lost after a valid link: login page, never the site', async () => {
  const { res, passed, body } = await request('/person/jan/?_gate=1');
  assert.equal(res.status, 401);
  assert.equal(passed, false);
  assert.equal(body, LOGIN);
});

for (const route of ['/?k=wrong', '/?k=', '/?k=a%20b']) {
  test(`invalid key ${route}: login page with 401`, async () => {
    const { res, passed, body } = await request(route);
    assert.equal(res.status, 401);
    assert.equal(passed, false);
    assert.equal(body, LOGIN);
    assert.equal(res.headers.get('x-robots-tag'), 'noindex, nofollow');
    assert.equal(res.headers.get('set-cookie'), null);
  });
}

for (const route of ['//other.site/?k=abc', '/\\other.site/?k=abc', '///other.site/?k=old', '//other.site/?_gate=1', '/\\other.site/?_gate=1']) {
  test(`redirect stays on the site: ${route}`, async () => {
    const { res } = await request(route, 'abc');
    const target = new URL(res.headers.get('location'), 'https://fam.netlify.app/');
    assert.equal(target.origin, 'https://fam.netlify.app');
  });
}

test('valid cookie passes', async () => {
  const { res, passed, body } = await request('/person/jan/', 'abc');
  assert.equal(passed, true);
  assert.equal(body, 'site');
  assert.equal(res.headers.get('x-robots-tag'), 'noindex, nofollow');
});

test('valid cookie and an old revoked key in the address: passes, key leaves the address', async () => {
  const { res } = await request('/person/jan/?k=old', 'abc');
  assert.equal(res.status, 302);
  assert.equal(res.headers.get('location'), '/person/jan/');
  assert.equal(res.headers.get('set-cookie'), null);
});

test('revoked or foreign cookie: 401', async () => {
  const { res, passed } = await request('/', 'other');
  assert.equal(res.status, 401);
  assert.equal(passed, false);
});

test('no cookie and no key: 401', async () => {
  const { res } = await request('/person/jan/');
  assert.equal(res.status, 401);
});

test('login page itself is reachable without a cookie', async () => {
  const { passed } = await request('/login.html');
  assert.equal(passed, true);
});

test('gate runs on every path', () => {
  assert.deepEqual(config, { path: '/*' });
});

test('cookie name with quotes cannot break out of the generated source', async () => {
  const src = renderGate([], "x';alert(1);'");
  assert.ok(src.includes('const COOKIE = "x\';alert(1);\'";'));
});

// --- generator -------------------------------------------------------------------------------------------------

function workspace(t, { site, invites, legacy }) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'gate-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, 'data'));
  fs.writeFileSync(path.join(root, 'project.json'), JSON.stringify({ name: 'Famille Test', locale: 'fr', site }));
  if (invites) fs.writeFileSync(path.join(root, 'data', 'invites.json'), JSON.stringify(invites));
  if (legacy) fs.writeFileSync(path.join(root, 'data', 'pozvanky.json'), JSON.stringify(legacy));
  const webDir = path.join(root, 'web');
  const outDir = path.join(root, 'out');
  fs.mkdirSync(outDir, { recursive: true });
  return { root, webDir, outDir };
}

test('readInvites reads English and legacy Czech files', (t) => {
  const a = workspace(t, { invites: [{ id: 'p1', name: 'Anne', hash: 'aa', created: '2026-12-07' }] });
  assert.deepEqual(readInvites(a.root).map((i) => i.hash), ['aa']);
  const b = workspace(t, { legacy: [{ id: 'p1', jmeno: 'Jana', otisk: 'bb', vytvoreno: '2026-11-04' }] });
  assert.deepEqual(readInvites(b.root), [{ id: 'p1', name: 'Jana', hash: 'bb', created: '2026-11-04' }]);
});

test('writeGate writes the gate and the login page for netlify-invites', (t) => {
  const w = workspace(t, { site: { auth_mode: 'netlify-invites', contact: { who: 'Lucie' } },
    invites: [{ id: 'p2', name: 'B', hash: 'h2' }, { id: 'p1', name: 'A', hash: 'h1' }] });
  const legacyGate = path.join(w.webDir, 'netlify', 'edge-functions', 'brana.js');
  fs.mkdirSync(path.dirname(legacyGate), { recursive: true });
  fs.writeFileSync(legacyGate, 'stale');
  const info = writeGate({ repoRoot: w.root, webDir: w.webDir, outDir: w.outDir });
  assert.deepEqual(info, { gated: true, invites: 2 });
  const src = fs.readFileSync(path.join(w.webDir, 'netlify', 'edge-functions', 'gate.js'), 'utf8');
  assert.ok(src.includes('new Set(["h1","h2"])'));
  assert.ok(src.includes('const COOKIE = "family";'));
  assert.equal(fs.existsSync(legacyGate), false, 'stale gate from before the cutover must go');
  const login = fs.readFileSync(path.join(w.outDir, 'login.html'), 'utf8');
  assert.match(login, /<html lang="fr">/);
  assert.match(login, /Famille Test/);
  assert.match(login, /envoyé par Lucie/);
  assert.ok(login.includes('<meta name="genealogy-invite-gate" content="login">'), 'deploy.py GATE_MARKER');
});

test('writeGate honours a configured cookie name', (t) => {
  const w = workspace(t, { site: { auth_mode: 'netlify-invites', invite_cookie: 'arbre' }, invites: [{ id: 'p1', name: 'A', hash: 'h' }] });
  writeGate({ repoRoot: w.root, webDir: w.webDir, outDir: w.outDir });
  assert.ok(fs.readFileSync(path.join(w.webDir, 'netlify', 'edge-functions', 'gate.js'), 'utf8').includes('"arbre"'));
});

test('writeGate refuses a gated site without any invite', (t) => {
  const w = workspace(t, { site: { auth_mode: 'netlify-invites' } });
  assert.throws(() => writeGate({ repoRoot: w.root, webDir: w.webDir, outDir: w.outDir }), /no invite/i);
});

test('writeGate removes old gates when the site is not gated', (t) => {
  const w = workspace(t, { site: {} });
  const dir = path.join(w.webDir, 'netlify', 'edge-functions');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'gate.js'), 'old');
  assert.deepEqual(writeGate({ repoRoot: w.root, webDir: w.webDir, outDir: w.outDir }), { gated: false, invites: 0 });
  assert.equal(fs.existsSync(path.join(dir, 'gate.js')), false);
});

test('renderLogin escapes project text', () => {
  const html = renderLogin({ name: '<b>X</b>', locale: 'cs', site: {} });
  assert.ok(html.includes('&lt;b&gt;X&lt;/b&gt;'));
  assert.match(html, /<html lang="cs">/);
});

// --- review round 1 ----------------------------------------------------------------------------------------------

test('an empty scaffold invites.json defers to a filled pozvanky.json, like the Python CLI', (t) => {
  const w = workspace(t, { invites: [], legacy: [{ id: 'p1', jmeno: 'Jana', otisk: 'bb' }] });
  assert.deepEqual(readInvites(w.root).map((i) => i.hash), ['bb']);
});

test('two filled invite files are refused', (t) => {
  const w = workspace(t, { invites: [{ id: 'p1', name: 'A', hash: 'aa' }], legacy: [{ id: 'p1', jmeno: 'J', otisk: 'bb' }] });
  assert.throws(() => readInvites(w.root), /both/i);
});

test('writeGate stamps the workspace and the invite list for the deploy', (t) => {
  const w = workspace(t, { site: { auth_mode: 'netlify-invites' }, invites: [{ id: 'p2', name: 'B', hash: 'h2' }, { id: 'p1', name: 'A', hash: 'h1' }] });
  writeGate({ repoRoot: w.root, webDir: w.webDir, outDir: w.outDir });
  const stamp = JSON.parse(fs.readFileSync(path.join(w.webDir, '.static-build.json'), 'utf8'));
  assert.equal(stamp.root, w.root);
  assert.equal(stamp.out_dir, w.outDir);
  assert.equal(stamp.gated, true);
  // Same fingerprint as engine/core/invites.py digest(): sha256 of the sorted hashes joined by newlines.
  assert.equal(stamp.invites_digest, createHash('sha256').update('h1\nh2').digest('hex'));
});

test('replacement patterns in the cookie name stay literal', () => {
  assert.ok(renderGate([], "a$&b$'c").includes('const COOKIE = "a$&b$\'c";'));
});

for (const [locale, perBrowser, noCookie] of [
  ['fr', /L’accès est mémorisé dans chaque navigateur/, /Votre lien est valable/],
  ['cs', /Přístup si pamatuje každý prohlížeč zvlášť/, /Váš odkaz platí/],
  ['en', /Access is remembered in each browser separately/, /Your link is valid/],
]) {
  test(`login page (${locale}): access is per browser, and a lost cookie has its own message`, () => {
    const html = renderLogin({ name: 'Test', locale });
    assert.match(html, perBrowser);
    assert.match(html, noCookie);
    assert.doesNotMatch(html, /\{\{/);
  });
}

test('login page script picks the message from the address and cleans it', () => {
  const script = renderLogin({ name: 'Test', locale: 'en' }).match(/<script>([\s\S]*)<\/script>/)[1];
  const open = (search) => {
    const classes = [];
    let address = '/a/' + search;
    new Function('location', 'document', 'history', script)(
      { search, pathname: '/a/' },
      { querySelector: () => ({ classList: { add: (c) => classes.push(c) } }) },
      { replaceState: (_s, _t, to) => { address = to; } },
    );
    return { classes, address };
  };
  assert.deepEqual(open('?x=1'), { classes: [], address: '/a/?x=1' });
  assert.deepEqual(open('?k=bad&x=1'), { classes: ['is-invalid'], address: '/a/?x=1' });
  assert.deepEqual(open('?_gate=1'), { classes: ['is-nocookie'], address: '/a/' });
  assert.deepEqual(open('?k=bad&_gate=1'), { classes: ['is-invalid'], address: '/a/' });
});
