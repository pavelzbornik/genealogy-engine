// Invite gate for the static Netlify build. With project.json site.auth_mode "netlify-invites", writes
// netlify/edge-functions/gate.js (key hashes from data/invites.json) and <outDir>/login.html on every build, so the
// gate never lags behind the invite list. Invites are managed with `python -m engine invites`.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const gateDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'gate');
export const LOGIN_PATH = '/login.html';

// data/invites.json (English keys), or data/pozvanky.json from Czech workspaces (jmeno, otisk, vytvoreno) when
// invites.json is missing or empty (the scaffold creates an empty one). Both filled is an error. Same rule as
// engine/core/invites.py.
export function readInvites(repoRoot) {
  const read = (file) => {
    const p = path.join(repoRoot, 'data', file);
    return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null;
  };
  const current = read('invites.json') || [];
  const legacy = read('pozvanky.json');
  if (legacy && current.length) {
    throw new Error('Both data/invites.json and data/pozvanky.json list invites; merge them into one file.');
  }
  return legacy
    ? legacy.map((i) => ({ id: i.id, name: i.jmeno, hash: i.otisk, created: i.vytvoreno }))
    : current.map((i) => ({ id: i.id, name: i.name, hash: i.hash, created: i.created }));
}

// Why a gated workspace cannot be built, or null.
export function gateProblem(repoRoot) {
  const site = JSON.parse(fs.readFileSync(path.join(repoRoot, 'project.json'), 'utf8')).site || {};
  if (site.auth_mode !== 'netlify-invites' || readInvites(repoRoot).length) return null;
  return 'No invite in data/invites.json: nobody could open the site. Add one with '
    + '`python -I -X utf8 vendor/engine/cli.py invites add "Name"`.';
}

export function renderGate(hashes, cookie) {
  return fs.readFileSync(path.join(gateDir, 'gate.template.js'), 'utf8')
    .replace('__HASHES__', () => JSON.stringify([...hashes].sort()))
    .replace('__COOKIE__', () => JSON.stringify(cookie))
    .replace('__LOGIN__', () => JSON.stringify(LOGIN_PATH));
}

const TEXT = {
  cs: {
    login: 'Přihlášení', intro: 'Tenhle web je jen pro rodinu a příbuzné.', who: 'správce rodokmenu',
    how: (who) => `Vstupuje se přes osobní odkaz, který vám poslal ${who}. Otevřete ho ze zprávy nebo e‑mailu a web si vás na tomto zařízení zapamatuje.`,
    hint: (whom) => `Odkaz nemáte nebo se ztratil? Napište ${whom}`,
    invalid: 'Tenhle odkaz už neplatí.', why: 'Mohl být nahrazený novým, zrušený, nebo se při kopírování zkrátil.',
    perBrowser: 'Přístup si pamatuje každý prohlížeč zvlášť. V novém prohlížeči otevřete svůj osobní odkaz znovu.',
    noCookie: 'Váš odkaz platí, ale prohlížeč si přístup neuložil.', noCookieWhy: 'Povolte v něm cookies, nebo otevřete odkaz přímo v Safari či Chromu, ne uvnitř jiné aplikace.',
  },
  fr: {
    login: 'Connexion', intro: 'Ce site est réservé à la famille.', who: 'l’administrateur du site',
    how: (who) => `On y entre par un lien personnel envoyé par ${who}. Ouvrez-le depuis le message ou l’e‑mail : le site vous reconnaîtra ensuite sur cet appareil.`,
    hint: (whom) => `Pas de lien, ou vous l’avez perdu ? Écrivez à ${whom}`,
    invalid: 'Ce lien n’est plus valable.', why: 'Il a peut-être été remplacé, révoqué, ou tronqué au copier-coller.',
    perBrowser: 'L’accès est mémorisé dans chaque navigateur séparément. Dans un nouveau navigateur, rouvrez votre lien personnel.',
    noCookie: 'Votre lien est valable, mais ce navigateur n’a pas gardé l’accès.', noCookieWhy: 'Autorisez les cookies, ou ouvrez le lien directement dans Safari ou Chrome, et non dans une autre application.',
  },
  en: {
    login: 'Sign in', intro: 'This site is for family only.', who: 'the keeper of the family tree',
    how: (who) => `You get in through a personal link sent to you by ${who}. Open it from the message or email and the site will remember you on this device.`,
    hint: (whom) => `No link, or lost it? Write to ${whom}`,
    invalid: 'This link no longer works.', why: 'It may have been replaced, revoked, or cut short when copied.',
    perBrowser: 'Access is remembered in each browser separately. In a new browser, open your personal link again.',
    noCookie: 'Your link is valid, but this browser did not save your access.', noCookieWhy: 'Allow cookies, or open the link directly in Safari or Chrome, not inside another app.',
  },
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

export function renderLogin(project) {
  const lang = TEXT[project.locale] ? project.locale : 'en';
  const t = TEXT[lang];
  const site = project.site || {};
  const contact = site.contact || {};
  const who = contact.who || contact.kdo || t.who;
  const whom = contact.to_whom || contact.name || contact.jmeno || who;
  const email = contact.email ? ` (<a href="mailto:${esc(contact.email)}">${esc(contact.email)}</a>)` : '';
  const values = {
    LANG: lang,
    TITLE: esc(project.name || 'Family tree'),
    LOGIN_TITLE: esc(t.login),
    INTRO: esc(site.login_intro || t.intro),
    HOW: esc(t.how(who)),
    HINT: `${esc(t.hint(whom))}${email}.`,
    INVALID: esc(t.invalid),
    INVALID_WHY: esc(t.why),
    PER_BROWSER: esc(t.perBrowser),
    NO_COOKIE: esc(t.noCookie),
    NO_COOKIE_WHY: esc(t.noCookieWhy),
  };
  return fs.readFileSync(path.join(gateDir, 'login.template.html'), 'utf8')
    .replace(/\{\{([A-Z_]+)\}\}/g, (m, k) => (k in values ? values[k] : m));
}

// Stamp read by `deploy netlify` (engine/core/deploy.py): which workspace this build is of, where it went, and the
// invite list its gate holds, so a deploy refuses another workspace's build or a gate older than the list.
function writeStamp(webDir, stamp) {
  fs.mkdirSync(webDir, { recursive: true });
  fs.writeFileSync(path.join(webDir, '.static-build.json'), JSON.stringify(stamp, null, 1) + '\n', 'utf-8');
}

export function writeGate({ repoRoot, webDir, outDir }) {
  const project = JSON.parse(fs.readFileSync(path.join(repoRoot, 'project.json'), 'utf8'));
  const site = project.site || {};
  const edgeDir = path.join(webDir, 'netlify', 'edge-functions');
  // brana.js is the gate older builds copied from the workspace; it carries an old hash list.
  for (const name of ['gate.js', 'brana.js']) fs.rmSync(path.join(edgeDir, name), { force: true });
  const stamp = { root: repoRoot, out_dir: outDir, gated: false, invites_digest: null };
  if (site.auth_mode !== 'netlify-invites') {
    fs.rmSync(path.join(outDir, 'login.html'), { force: true });
    writeStamp(webDir, stamp);
    return { gated: false, invites: 0 };
  }
  const problem = gateProblem(repoRoot);
  if (problem) throw new Error(problem);
  const hashes = readInvites(repoRoot).map((i) => i.hash);
  fs.mkdirSync(edgeDir, { recursive: true });
  fs.writeFileSync(path.join(edgeDir, 'gate.js'), renderGate(hashes, site.invite_cookie || 'family'), 'utf-8');
  fs.writeFileSync(path.join(outDir, 'login.html'), renderLogin(project), 'utf-8');
  const digest = createHash('sha256').update([...hashes].sort().join('\n')).digest('hex');
  writeStamp(webDir, { ...stamp, gated: true, invites_digest: digest });
  return { gated: true, invites: hashes.length };
}
