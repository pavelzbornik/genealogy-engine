// Pure rendering & filtering helpers for Research / Co hledáme / Recherches (i18n cs/fr/en)
import { foldSearchLetters } from './searchLetters.js';

const I18N = {
  cs: {
    localeTag: 'cs-CZ',
    statuses: [
      ['otevrene', 'Otevřené'],
      ['k_provereni', 'K prověření'],
      ['probiha', 'Probíhá'],
      ['cekame', 'Čekáme'],
      ['uzavreno', 'Uzavřené'],
      ['vse', 'Všechny'],
    ],
    views: [
      ['zdroj', 'Podle zdroje'],
      ['seznam', 'Seznam'],
    ],
    kinds: [
      ['archiv', 'Archivy'],
      ['matrika', 'Matriky, obce a hřbitovy'],
      ['zahranicni', 'Zahraniční úřady'],
      ['badatel', 'Badatelé'],
      ['ostatni', 'Ostatní'],
    ],
    badges: {
      k_provereni: 'K prověření',
      probiha: 'Probíhá',
      cekame: 'Čekáme',
      uzavreno: 'Uzavřeno',
      vycerpano: 'Možnosti vyčerpány',
    },
    reasons: {
      vyreseno: 'vyřešeno',
      vyloucena: 'stopa vyloučena',
      vycerpano: 'možnosti vyčerpány',
      odlozeno: 'odloženo',
    },
    noDate: 'Datum nezapsáno',
    atSource: 'U tohoto zdroje:',
    sourcesLabel: 'Zdroje:',
    remainingLabel: 'Zbývá:',
    showMore: (n) => `Zobrazit dalších ${n}`,
    showMoreLeft: (n, left) => `Zobrazit dalších ${n} (zbývá ${left})`,
    unassignedSource: 'Zdroj zatím neurčen',
    listCount: (shown, total) => `Zobrazeno ${shown} z ${total} ${total === 1 ? 'položky' : 'položek'}`,
    openCount: (n) => `${n} ${n === 1 ? 'otevřená' : n <= 4 ? 'otevřené' : 'otevřených'}`,
    closedCount: (n) => `${n} ${n === 1 ? 'uzavřená' : n <= 4 ? 'uzavřené' : 'uzavřených'}`,
    groupedCount: (n, srcs) =>
      `${n} ${n === 1 ? 'položka' : n >= 2 && n <= 4 ? 'položky' : 'položek'}` +
      (srcs ? ` u ${srcs} ${srcs === 1 ? 'zdroje' : 'zdrojů'}` : ''),
    fmtDate: (d) => (d ? d.split('-').reverse().map(Number).join('. ') : 'Datum nezapsáno'),
  },
  fr: {
    localeTag: 'fr-FR',
    statuses: [
      ['otevrene', 'Ouvertes'],
      ['k_provereni', 'À vérifier'],
      ['probiha', 'En cours'],
      ['cekame', 'En attente'],
      ['uzavreno', 'Clôturées'],
      ['vse', 'Toutes'],
    ],
    views: [
      ['zdroj', 'Par archive'],
      ['seznam', 'Liste'],
    ],
    kinds: [
      ['archiv', 'Archives'],
      ['matrika', 'Mairies, paroisses et cimetières'],
      ['zahranicni', 'Institutions étrangères'],
      ['badatel', 'Chercheurs'],
      ['ostatni', 'Autres'],
    ],
    badges: {
      k_provereni: 'À vérifier',
      probiha: 'En cours',
      cekame: 'En attente',
      uzavreno: 'Clôturée',
      vycerpano: 'Pistes épuisées',
    },
    reasons: {
      vyreseno: 'résolu',
      vyloucena: 'piste écartée',
      vycerpano: 'pistes épuisées',
      odlozeno: 'reporté',
    },
    noDate: 'Date non précisée',
    atSource: 'Pour cette archive :',
    sourcesLabel: 'Sources :',
    remainingLabel: 'Reste à faire :',
    showMore: (n) => `Afficher ${n} de plus`,
    showMoreLeft: (n, left) => `Afficher ${n} de plus (${left} restantes)`,
    unassignedSource: 'Source non encore attribuée',
    listCount: (shown, total) => `Affichage de ${shown} sur ${total} ${total === 1 ? 'piste' : 'pistes'}`,
    openCount: (n) => `${n} ${n === 1 ? 'ouverte' : 'ouvertes'}`,
    closedCount: (n) => `${n} ${n === 1 ? 'clôturée' : 'clôturées'}`,
    groupedCount: (n, srcs) =>
      `${n} ${n === 1 ? 'piste' : 'pistes'}` +
      (srcs ? ` dans ${srcs} ${srcs === 1 ? 'archive' : 'archives'}` : ''),
    fmtDate: (d) => (d ? d.split('-').reverse().join('/') : 'Date non précisée'),
  },
  en: {
    localeTag: 'en-US',
    statuses: [
      ['otevrene', 'Open'],
      ['k_provereni', 'To check'],
      ['probiha', 'In progress'],
      ['cekame', 'Waiting'],
      ['uzavreno', 'Closed'],
      ['vse', 'All'],
    ],
    views: [
      ['zdroj', 'By archive'],
      ['seznam', 'List'],
    ],
    kinds: [
      ['archiv', 'Archives'],
      ['matrika', 'Registries, towns & cemeteries'],
      ['zahranicni', 'Foreign offices'],
      ['badatel', 'Researchers'],
      ['ostatni', 'Other'],
    ],
    badges: {
      k_provereni: 'To check',
      probiha: 'In progress',
      cekame: 'Waiting',
      uzavreno: 'Closed',
      vycerpano: 'Exhausted',
    },
    reasons: {
      vyreseno: 'resolved',
      vyloucena: 'ruled out',
      vycerpano: 'options exhausted',
      odlozeno: 'deferred',
    },
    noDate: 'Undated',
    atSource: 'At this source:',
    sourcesLabel: 'Sources:',
    remainingLabel: 'Next step:',
    showMore: (n) => `Show ${n} more`,
    showMoreLeft: (n, left) => `Show ${n} more (${left} remaining)`,
    unassignedSource: 'Source not yet assigned',
    listCount: (shown, total) => `Showing ${shown} of ${total} ${total === 1 ? 'item' : 'items'}`,
    openCount: (n) => `${n} open`,
    closedCount: (n) => `${n} closed`,
    groupedCount: (n, srcs) =>
      `${n} ${n === 1 ? 'item' : 'items'}` +
      (srcs ? ` across ${srcs} ${srcs === 1 ? 'source' : 'sources'}` : ''),
    fmtDate: (d) => d || 'Undated',
  },
};

function getLang(locale) {
  const key = String(locale || 'cs').toLowerCase().slice(0, 2);
  return I18N[key] || I18N.cs;
}

export function getResearchViews(locale = 'cs') {
  return getLang(locale).views;
}

export const STAVY = I18N.cs.statuses;
export const POHLEDY = I18N.cs.views;
const TRIDA = { k_provereni: 'st-unk', uzavreno: 'st-doc', vycerpano: 'st-doc' };
const VYCHOZI = { q: '', stav: 'otevrene', pohled: 'zdroj' };
export const NA_ZDROJ = 8;
export const DAVKA = 20;
export const NEURCENO = '_neurceno';

export function slozit(text) {
  return foldSearchLetters(String(text ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, ''));
}

const otevrena = (p) => p.stav !== 'uzavreno';
const sediStav = (p, stav) => stav === 'vse' || (stav === 'otevrene' ? otevrena(p) : p.stav === stav);

export function textHledani(p, zdroje = {}) {
  return slozit([p.nazev, p.zbyva, ...p.osoby.map((o) => o.name),
    ...p.zdroje.map((z) => zdroje[z.id]?.nazev)].filter(Boolean).join(' '));
}

function sediText(p, q, zdroje) {
  const slova = slozit(q).split(/\s+/).filter(Boolean);
  if (!slova.length) return true;
  const text = textHledani(p, zdroje);
  return slova.every((s) => text.includes(s));
}

export function vyber(polozky, { q = '', stav = 'otevrene' } = {}, zdroje = {}) {
  return polozky.filter((p) => sediStav(p, stav) && sediText(p, q, zdroje));
}

export function pocty(polozky, q = '', zdroje = {}) {
  const najite = vyber(polozky, { q, stav: 'vse' }, zdroje);
  return Object.fromEntries(STAVY.map(([k]) => [k, najite.filter((p) => sediStav(p, k)).length]));
}

const posledni = (p) => p.kroky[p.kroky.length - 1] ?? null;

export function serad(polozky) {
  return [...polozky].sort((a, b) => {
    const da = posledni(a)?.datum || '';
    const db = posledni(b)?.datum || '';
    return (Number(otevrena(b)) - Number(otevrena(a))) || db.localeCompare(da) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  });
}

export function podleZdroje(polozky, zdroje, locale = 'cs') {
  const L = getLang(locale);
  const podleId = new Map();
  const neurceno = [];
  for (const p of serad(polozky)) {
    const vlastni = p.zdroje.filter((z) => zdroje[z.id]);
    if (!vlastni.length) neurceno.push(p);
    for (const z of vlastni) {
      if (!podleId.has(z.id)) podleId.set(z.id, []);
      podleId.get(z.id).push(p);
    }
  }
  const znamy = new Set(L.kinds.map(([d]) => d));
  const skupiny = L.kinds.map(([druh, nadpis]) => ({
    druh,
    nadpis,
    zdroje: [...podleId]
      .filter(([id]) => (znamy.has(zdroje[id].druh) ? zdroje[id].druh : 'ostatni') === druh)
      .map(([id, ps]) => ({
        id,
        nazev: zdroje[id].nazev || id,
        polozky: ps,
        otevrenych: ps.filter(otevrena).length,
        uzavrenych: ps.filter((p) => !otevrena(p)).length,
      }))
      .sort((a, b) => a.nazev.localeCompare(b.nazev, L.localeTag)),
  })).filter((s) => s.zdroje.length);
  return { skupiny, neurceno };
}

export function ctiAdresu(search) {
  const p = new URLSearchParams(search);
  const stav = p.get('stav');
  const pohled = p.get('pohled');
  return {
    q: p.get('q') ?? '',
    stav: STAVY.some(([k]) => k === stav) ? stav : VYCHOZI.stav,
    pohled: POHLEDY.some(([k]) => k === pohled) ? pohled : VYCHOZI.pohled,
  };
}

export function zapisAdresu({ q = '', stav = VYCHOZI.stav, pohled = VYCHOZI.pohled } = {}) {
  const p = new URLSearchParams();
  if (q) p.set('q', q);
  if (stav !== VYCHOZI.stav) p.set('stav', stav);
  if (pohled !== VYCHOZI.pohled) p.set('pohled', pohled);
  const s = p.toString();
  return s ? `?${s}` : '';
}

export function kotvaZAdresy(hash) {
  try {
    return decodeURIComponent(String(hash ?? '').replace(/^#/, ''));
  } catch {
    return '';
  }
}

export function adresaStranky(cesta, st) {
  return cesta + zapisAdresu(st) + (st.kotva ? `#${encodeURIComponent(st.kotva)}` : '');
}

export function zmenit(st, zmena) {
  return { ...st, ...zmena, kotva: '' };
}

export function ukazatPolozku(st, data, id) {
  const p = data.polozky.find((x) => x.id === id);
  if (!p) return null;
  const novy = { ...st, pohled: 'zdroj', kotva: id, vice: new Set(st.vice), otevrene: new Set(st.otevrene) };
  if (!vyber([p], novy, data.zdroje).length) {
    novy.stav = 'vse';
    if (!vyber([p], novy, data.zdroje).length) novy.q = '';
  }
  const klice = p.zdroje.filter((z) => data.zdroje[z.id]).map((z) => z.id);
  for (const k of klice.length ? klice : [NEURCENO]) {
    novy.vice.add(k);
    novy.otevrene.add(k);
  }
  return novy;
}

export function poZmeneKotvy(st, data, id) {
  return ukazatPolozku(st, data, id) ?? { ...st, kotva: '' };
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

export function datum(d, locale = 'cs') {
  return getLang(locale).fmtDate(d);
}

function stitek(stav, duvod, L) {
  const lbl = L.badges[stav] || stav;
  const text = lbl + (stav === 'uzavreno' && L.reasons[duvod] ? ` · ${L.reasons[duvod]}` : '');
  return `<span class="chip bd-stav ${TRIDA[stav] ?? ''}">${esc(text)}</span>`;
}

function polozka(p, data, zdroj, vypsane, L) {
  const id = vypsane.has(p.id) ? '' : ` id="${esc(p.id)}"`;
  vypsane.add(p.id);
  const krok = posledni(p);
  const osoby = p.osoby.map((o) => (o.href ? `<a href="${esc(o.href)}">${esc(o.name)}</a>` : esc(o.name))).join(', ');
  const tady = zdroj && zdroj.stav !== p.stav
    ? `<p class="bd-meta muted">${esc(L.atSource)} ${stitek(zdroj.stav, null, L)}</p>` : '';
  const kroky = p.kroky.map((k) => `<li><span class="bd-d">${esc(L.fmtDate(k.datum))}</span><span>${esc(k.text)}</span></li>`).join('');
  const zdroje = p.zdroje.filter((z) => data.zdroje[z.id])
    .map((z) => `${esc(data.zdroje[z.id].nazev)} (${esc((L.badges[z.stav] || z.stav).toLowerCase())})`).join(', ');
  return `<article class="bd-item"${id} data-id="${esc(p.id)}" data-stav="${esc(p.stav)}" data-hledat="${esc(textHledani(p, data.zdroje))}">`
    + '<details><summary>'
    + `<div class="bd-row"><h3>${esc(p.nazev)}</h3>${stitek(p.stav, p.duvod, L)}</div>`
    + (osoby ? `<p class="bd-meta">${osoby}</p>` : '')
    + tady
    + `<p class="bd-meta muted small">${esc(L.fmtDate(krok?.datum))}${krok?.text ? ` · ${esc(krok.text)}` : ''}</p>`
    + '</summary><div class="bd-detail">'
    + (kroky ? `<ol class="bd-kroky">${kroky}</ol>` : '')
    + (zdroje ? `<p>${esc(L.sourcesLabel)} ${zdroje}</p>` : '')
    + (p.zbyva ? `<p><strong>${esc(L.remainingLabel)}</strong> ${esc(p.zbyva)}</p>` : '')
    + '</div></details></article>';
}

function dalsi(klic, zbyva, L) {
  return `<button type="button" class="bd-vice" data-vice="${esc(klic)}">${esc(L.showMore(zbyva))}</button>`;
}

export function vykresli(data, vyb, ui = {}) {
  const { omezit = true, davka = DAVKA, vice = new Set(), otevrene = new Set(), locale = 'cs' } = ui;
  const L = getLang(locale);
  const q = vyb.q ?? '';
  const stav = vyb.stav ?? VYCHOZI.stav;
  const vybrane = vyber(data.polozky, { q, stav }, data.zdroje);
  const n = pocty(data.polozky, q, data.zdroje);
  const tlacitka = L.statuses.map(([k, nazev]) =>
    `<button type="button" data-stav="${k}" aria-pressed="${stav === k}">${esc(nazev)} ${n[k]}</button>`).join('');
  const vypsane = new Set();
  let html = '';
  let pocet;
  if (vyb.pohled === 'seznam') {
    const vse = serad(vybrane);
    const kolik = omezit ? Math.min(davka, vse.length) : vse.length;
    html = vse.slice(0, kolik).map((p) => polozka(p, data, null, vypsane, L)).join('');
    if (kolik < vse.length) {
      html += `<button type="button" class="bd-vice" data-vice="seznam">${esc(L.showMoreLeft(Math.min(DAVKA, vse.length - kolik), vse.length - kolik))}</button>`;
    }
    pocet = L.listCount(kolik, vse.length);
  } else {
    const { skupiny, neurceno } = podleZdroje(vybrane, data.zdroje, locale);
    for (const s of skupiny) {
      html += `<h2 class="bd-druh">${esc(s.nadpis)}</h2>`;
      for (const z of s.zdroje) {
        const lim = omezit && !vice.has(z.id) ? NA_ZDROJ : z.polozky.length;
        const poctyTxt = [
          z.otevrenych && L.openCount(z.otevrenych),
          z.uzavrenych && L.closedCount(z.uzavrenych),
        ].filter(Boolean).join(' · ');
        const rozbalit = q || s.zdroje.length === 1 || otevrene.has(z.id);
        html += `<details class="bd-zdroj" data-zdroj="${esc(z.id)}"${rozbalit ? ' open' : ''}>`
          + `<summary><span class="bd-nazev">${esc(z.nazev)}</span><span class="muted small">${esc(poctyTxt)}</span></summary>`
          + z.polozky.slice(0, lim).map((p) => polozka(p, data, p.zdroje.find((x) => x.id === z.id), vypsane, L)).join('')
          + (z.polozky.length > lim ? dalsi(z.id, z.polozky.length - lim, L) : '')
          + '</details>';
      }
    }
    if (neurceno.length) {
      const lim = omezit && !vice.has(NEURCENO) ? NA_ZDROJ : neurceno.length;
      html += `<h2 class="bd-druh">${esc(L.unassignedSource)}</h2>`
        + neurceno.slice(0, lim).map((p) => polozka(p, data, null, vypsane, L)).join('')
        + (neurceno.length > lim ? dalsi(NEURCENO, neurceno.length - lim, L) : '');
    }
    const zdroju = skupiny.reduce((a, s) => a + s.zdroje.length, 0);
    pocet = L.groupedCount(vybrane.length, zdroju);
  }
  return { html, tlacitka, pocet, prazdne: vybrane.length === 0 };
}
