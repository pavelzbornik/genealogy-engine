// Pure rendering & filtering helpers for Co hledáme (ported directly from legacy web/src/lib/badani.js)

export const STAVY = [
  ['otevrene', 'Otevřené'], ['k_provereni', 'K prověření'], ['probiha', 'Probíhá'],
  ['cekame', 'Čekáme'], ['uzavreno', 'Uzavřené'], ['vse', 'Všechny'],
];
export const POHLEDY = [['zdroj', 'Podle zdroje'], ['seznam', 'Seznam']];
const DRUHY = [
  ['archiv', 'Archivy'], ['matrika', 'Matriky, obce a hřbitovy'], ['zahranicni', 'Zahraniční úřady'],
  ['badatel', 'Badatelé'], ['ostatni', 'Ostatní'],
];
const STITEK = {
  k_provereni: 'K prověření', probiha: 'Probíhá', cekame: 'Čekáme', uzavreno: 'Uzavřeno',
  vycerpano: 'Možnosti vyčerpány',
};
const DUVOD = {
  vyreseno: 'vyřešeno', vyloucena: 'stopa vyloučena', vycerpano: 'možnosti vyčerpány', odlozeno: 'odloženo',
};
const TRIDA = { k_provereni: 'st-unk', uzavreno: 'st-doc', vycerpano: 'st-doc' };
const VYCHOZI = { q: '', stav: 'otevrene', pohled: 'zdroj' };
export const NA_ZDROJ = 8;
export const DAVKA = 20;
export const NEURCENO = '_neurceno';

export function slozit(text) {
  return String(text ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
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

export function podleZdroje(polozky, zdroje) {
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
  const znamy = new Set(DRUHY.map(([d]) => d));
  const skupiny = DRUHY.map(([druh, nadpis]) => ({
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
      .sort((a, b) => a.nazev.localeCompare(b.nazev, 'cs')),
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

export function datum(d) {
  return d ? d.split('-').reverse().map(Number).join('. ') : 'Datum nezapsáno';
}

function sklon(n, jedna, dve, pet) {
  return n === 1 ? jedna : n >= 2 && n <= 4 ? dve : pet;
}

function stitek(stav, duvod) {
  const lbl = STITEK[stav] || stav;
  const text = lbl + (stav === 'uzavreno' && DUVOD[duvod] ? ` · ${DUVOD[duvod]}` : '');
  return `<span class="chip bd-stav ${TRIDA[stav] ?? ''}">${esc(text)}</span>`;
}

function polozka(p, data, zdroj, vypsane) {
  const id = vypsane.has(p.id) ? '' : ` id="${esc(p.id)}"`;
  vypsane.add(p.id);
  const krok = posledni(p);
  const osoby = p.osoby.map((o) => (o.href ? `<a href="${esc(o.href)}">${esc(o.name)}</a>` : esc(o.name))).join(', ');
  const tady = zdroj && zdroj.stav !== p.stav
    ? `<p class="bd-meta muted">U tohoto zdroje: ${stitek(zdroj.stav)}</p>` : '';
  const kroky = p.kroky.map((k) => `<li><span class="bd-d">${datum(k.datum)}</span><span>${esc(k.text)}</span></li>`).join('');
  const zdroje = p.zdroje.filter((z) => data.zdroje[z.id])
    .map((z) => `${esc(data.zdroje[z.id].nazev)} (${esc((STITEK[z.stav] || z.stav).toLowerCase())})`).join(', ');
  return `<article class="bd-item"${id} data-id="${esc(p.id)}" data-stav="${esc(p.stav)}" data-hledat="${esc(textHledani(p, data.zdroje))}">`
    + '<details><summary>'
    + `<div class="bd-row"><h3>${esc(p.nazev)}</h3>${stitek(p.stav, p.duvod)}</div>`
    + (osoby ? `<p class="bd-meta">${osoby}</p>` : '')
    + tady
    + `<p class="bd-meta muted small">${datum(krok?.datum)}${krok?.text ? ` · ${esc(krok.text)}` : ''}</p>`
    + '</summary><div class="bd-detail">'
    + (kroky ? `<ol class="bd-kroky">${kroky}</ol>` : '')
    + (zdroje ? `<p>Zdroje: ${zdroje}</p>` : '')
    + (p.zbyva ? `<p><strong>Zbývá:</strong> ${esc(p.zbyva)}</p>` : '')
    + '</div></details></article>';
}

function dalsi(klic, zbyva) {
  return `<button type="button" class="bd-vice" data-vice="${esc(klic)}">Zobrazit dalších ${zbyva}</button>`;
}

export function vykresli(data, vyb, ui = {}) {
  const { omezit = true, davka = DAVKA, vice = new Set(), otevrene = new Set() } = ui;
  const q = vyb.q ?? '';
  const stav = vyb.stav ?? VYCHOZI.stav;
  const vybrane = vyber(data.polozky, { q, stav }, data.zdroje);
  const n = pocty(data.polozky, q, data.zdroje);
  const tlacitka = STAVY.map(([k, nazev]) =>
    `<button type="button" data-stav="${k}" aria-pressed="${stav === k}">${nazev} ${n[k]}</button>`).join('');
  const vypsane = new Set();
  const pol = (sez) => (sez.length === 1 ? 'položka' : sez.length >= 2 && sez.length <= 4 ? 'položky' : 'položek');
  let html = '';
  let pocet;
  if (vyb.pohled === 'seznam') {
    const vse = serad(vybrane);
    const kolik = omezit ? Math.min(davka, vse.length) : vse.length;
    html = vse.slice(0, kolik).map((p) => polozka(p, data, null, vypsane)).join('');
    if (kolik < vse.length) {
      html += `<button type="button" class="bd-vice" data-vice="seznam">Zobrazit dalších ${Math.min(DAVKA, vse.length - kolik)} (zbývá ${vse.length - kolik})</button>`;
    }
    pocet = `Zobrazeno ${kolik} z ${vse.length} ${sklon(vse.length, 'položky', 'položek', 'položek')}`;
  } else {
    const { skupiny, neurceno } = podleZdroje(vybrane, data.zdroje);
    for (const s of skupiny) {
      html += `<h2 class="bd-druh">${esc(s.nadpis)}</h2>`;
      for (const z of s.zdroje) {
        const lim = omezit && !vice.has(z.id) ? NA_ZDROJ : z.polozky.length;
        const poctyTxt = [
          z.otevrenych && `${z.otevrenych} ${sklon(z.otevrenych, 'otevřená', 'otevřené', 'otevřených')}`,
          z.uzavrenych && `${z.uzavrenych} ${sklon(z.uzavrenych, 'uzavřená', 'uzavřené', 'uzavřených')}`,
        ].filter(Boolean).join(' · ');
        const rozbalit = q || s.zdroje.length === 1 || otevrene.has(z.id);
        html += `<details class="bd-zdroj" data-zdroj="${esc(z.id)}"${rozbalit ? ' open' : ''}>`
          + `<summary><span class="bd-nazev">${esc(z.nazev)}</span><span class="muted small">${poctyTxt}</span></summary>`
          + z.polozky.slice(0, lim).map((p) => polozka(p, data, p.zdroje.find((x) => x.id === z.id), vypsane)).join('')
          + (z.polozky.length > lim ? dalsi(z.id, z.polozky.length - lim) : '')
          + '</details>';
      }
    }
    if (neurceno.length) {
      const lim = omezit && !vice.has(NEURCENO) ? NA_ZDROJ : neurceno.length;
      html += '<h2 class="bd-druh">Zdroj zatím neurčen</h2>'
        + neurceno.slice(0, lim).map((p) => polozka(p, data, null, vypsane)).join('')
        + (neurceno.length > lim ? dalsi(NEURCENO, neurceno.length - lim) : '');
    }
    const zdroju = skupiny.reduce((a, s) => a + s.zdroje.length, 0);
    pocet = `${vybrane.length} ${pol(vybrane)}` + (zdroju ? ` u ${zdroju} ${sklon(zdroju, 'zdroje', 'zdrojů', 'zdrojů')}` : '');
  }
  return { html, tlacitka, pocet, prazdne: vybrane.length === 0 };
}
