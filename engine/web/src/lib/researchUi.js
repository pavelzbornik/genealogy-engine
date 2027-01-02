// Pure rendering & filtering helpers for the research page (Czech, French and English)
import { foldSearchLetters } from './searchLetters.js';
import {
  isClosedResearchStatus,
  normalizeResearchFilterStatus,
  normalizeResearchReason,
  normalizeResearchStatus,
  normalizeSourceKind,
} from './vocab.js';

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
      otevreno: 'Otevřené',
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
      otevreno: 'Ouverte',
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
      otevreno: 'Open',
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

export const STATUSES = I18N.cs.statuses;
export const VIEWS = I18N.cs.views;
const STATUS_CLASS = { otevreno: 'st-unk', k_provereni: 'st-unk', uzavreno: 'st-doc', vycerpano: 'st-doc' };
const DEFAULTS = { q: '', status: 'otevrene', view: 'zdroj' };
export const PER_SOURCE = 8;
export const PAGE_SIZE = 20;
export const UNASSIGNED = '_unassigned';

export function foldText(text) {
  return foldSearchLetters(String(text ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, ''));
}

const isOpen = (p) => !isClosedResearchStatus(p.status);
const matchesStatus = (p, status) => {
  const filter = normalizeResearchFilterStatus(status);
  return filter === 'vse' || (filter === 'otevrene' ? isOpen(p) : normalizeResearchStatus(p.status) === filter);
};

export function searchText(p, sources = {}) {
  return foldText([p.title, p.remaining, ...p.people.map((o) => o.name),
    ...p.sources.map((z) => sources[z.id]?.title)].filter(Boolean).join(' '));
}

function matchesText(p, q, sources) {
  const words = foldText(q).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const text = searchText(p, sources);
  return words.every((s) => text.includes(s));
}

export function selectItems(items, { q = '', status = 'otevrene' } = {}, sources = {}) {
  return items.filter((p) => matchesStatus(p, status) && matchesText(p, q, sources));
}

export function countByStatus(items, q = '', sources = {}) {
  const found = selectItems(items, { q, status: 'vse' }, sources);
  return Object.fromEntries(STATUSES.map(([k]) => [k, found.filter((p) => matchesStatus(p, k)).length]));
}

const lastStep = (p) => p.steps[p.steps.length - 1] ?? null;

export function sortItems(items) {
  return [...items].sort((a, b) => {
    const da = lastStep(a)?.date || '';
    const db = lastStep(b)?.date || '';
    return (Number(isOpen(b)) - Number(isOpen(a))) || db.localeCompare(da) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  });
}

export function groupBySource(items, sources, locale = 'cs') {
  const L = getLang(locale);
  const byId = new Map();
  const unassigned = [];
  for (const p of sortItems(items)) {
    const known = p.sources.filter((z) => sources[z.id]);
    if (!known.length) unassigned.push(p);
    for (const z of known) {
      if (!byId.has(z.id)) byId.set(z.id, []);
      byId.get(z.id).push(p);
    }
  }
  const knownKinds = new Set(L.kinds.map(([d]) => d));
  const groups = L.kinds.map(([kind, heading]) => ({
    kind,
    heading,
    sources: [...byId]
      .filter(([id]) => {
        const k = normalizeSourceKind(sources[id].kind);
        return (knownKinds.has(k) ? k : 'ostatni') === kind;
      })
      .map(([id, ps]) => ({
        id,
        title: sources[id].title || id,
        items: ps,
        openCount: ps.filter(isOpen).length,
        closedCount: ps.filter((p) => !isOpen(p)).length,
      }))
      .sort((a, b) => a.title.localeCompare(b.title, L.localeTag)),
  })).filter((s) => s.sources.length);
  return { groups, unassigned };
}

export function readSearch(search) {
  const p = new URLSearchParams(search);
  const rawStatus = p.get('stav');
  const status = rawStatus ? normalizeResearchFilterStatus(rawStatus) : null;
  const view = p.get('pohled');
  return {
    q: p.get('q') ?? '',
    status: STATUSES.some(([k]) => k === status) ? status : DEFAULTS.status,
    view: VIEWS.some(([k]) => k === view) ? view : DEFAULTS.view,
  };
}

export function writeSearch({ q = '', status = DEFAULTS.status, view = DEFAULTS.view } = {}) {
  const p = new URLSearchParams();
  if (q) p.set('q', q);
  if (status !== DEFAULTS.status) p.set('stav', status);
  if (view !== DEFAULTS.view) p.set('pohled', view);
  const s = p.toString();
  return s ? `?${s}` : '';
}

export function readHash(hash) {
  try {
    return decodeURIComponent(String(hash ?? '').replace(/^#/, ''));
  } catch {
    return '';
  }
}

export function pageUrl(path, st) {
  return path + writeSearch(st) + (st.anchor ? `#${encodeURIComponent(st.anchor)}` : '');
}

export function change(st, changes) {
  return { ...st, ...changes, anchor: '' };
}

export function showItem(st, data, id) {
  const p = data.items.find((x) => x.id === id);
  if (!p) return null;
  const next = { ...st, view: 'zdroj', anchor: id, expanded: new Set(st.expanded), opened: new Set(st.opened) };
  if (!selectItems([p], next, data.sources).length) {
    next.status = 'vse';
    if (!selectItems([p], next, data.sources).length) next.q = '';
  }
  const keys = p.sources.filter((z) => data.sources[z.id]).map((z) => z.id);
  for (const k of keys.length ? keys : [UNASSIGNED]) {
    next.expanded.add(k);
    next.opened.add(k);
  }
  return next;
}

export function afterHashChange(st, data, id) {
  return showItem(st, data, id) ?? { ...st, anchor: '' };
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

export function date(d, locale = 'cs') {
  return getLang(locale).fmtDate(d);
}

function badge(status, reason, L) {
  const normStatus = normalizeResearchStatus(status);
  const normReason = normalizeResearchReason(reason);
  const lbl = L.badges[normStatus] || status;
  const text = lbl + (normStatus === 'uzavreno' && L.reasons[normReason] ? ` · ${L.reasons[normReason]}` : '');
  return `<span class="chip bd-status ${STATUS_CLASS[normStatus] ?? ''}">${esc(text)}</span>`;
}

function itemHtml(p, data, source, printed, L) {
  const id = printed.has(p.id) ? '' : ` id="${esc(p.id)}"`;
  printed.add(p.id);
  const last = lastStep(p);
  const people = p.people.map((o) => (o.href ? `<a href="${esc(o.href)}">${esc(o.name)}</a>` : esc(o.name))).join(', ');
  const atSource = source && normalizeResearchStatus(source.status) !== normalizeResearchStatus(p.status)
    ? `<p class="bd-meta muted">${esc(L.atSource)} ${badge(source.status, null, L)}</p>` : '';
  const steps = p.steps.map((k) => `<li><span class="bd-date">${esc(L.fmtDate(k.date))}</span><span>${esc(k.text)}</span></li>`).join('');
  const sources = p.sources.filter((z) => data.sources[z.id])
    .map((z) => {
      const zStatus = normalizeResearchStatus(z.status);
      return `${esc(data.sources[z.id].title)} (${esc((L.badges[zStatus] || z.status).toLowerCase())})`;
    }).join(', ');
  return `<article class="bd-item"${id} data-id="${esc(p.id)}" data-status="${esc(p.status)}" data-search="${esc(searchText(p, data.sources))}">`
    + '<details><summary>'
    + `<div class="bd-row"><h3>${esc(p.title)}</h3>${badge(p.status, p.reason, L)}</div>`
    + (people ? `<p class="bd-meta">${people}</p>` : '')
    + atSource
    + `<p class="bd-meta muted small">${esc(L.fmtDate(last?.date))}${last?.text ? ` · ${esc(last.text)}` : ''}</p>`
    + '</summary><div class="bd-detail">'
    + (steps ? `<ol class="bd-steps">${steps}</ol>` : '')
    + (sources ? `<p>${esc(L.sourcesLabel)} ${sources}</p>` : '')
    + (p.remaining ? `<p><strong>${esc(L.remainingLabel)}</strong> ${esc(p.remaining)}</p>` : '')
    + '</div></details></article>';
}

function moreButton(key, remaining, L) {
  return `<button type="button" class="bd-more" data-more="${esc(key)}">${esc(L.showMore(remaining))}</button>`;
}

export function renderResearch(data, selection, ui = {}) {
  const { limit = true, pageSize = PAGE_SIZE, expanded = new Set(), opened = new Set(), locale = 'cs' } = ui;
  const L = getLang(locale);
  const q = selection.q ?? '';
  const status = selection.status ?? DEFAULTS.status;
  const selected = selectItems(data.items, { q, status }, data.sources);
  const n = countByStatus(data.items, q, data.sources);
  const buttons = L.statuses.map(([k, title]) =>
    `<button type="button" data-status="${k}" aria-pressed="${status === k}">${esc(title)} ${n[k]}</button>`).join('');
  const printed = new Set();
  let html = '';
  let summary;
  if (selection.view === 'seznam') {
    const all = sortItems(selected);
    const shown = limit ? Math.min(pageSize, all.length) : all.length;
    html = all.slice(0, shown).map((p) => itemHtml(p, data, null, printed, L)).join('');
    if (shown < all.length) {
      html += `<button type="button" class="bd-more" data-more="seznam">${esc(L.showMoreLeft(Math.min(PAGE_SIZE, all.length - shown), all.length - shown))}</button>`;
    }
    summary = L.listCount(shown, all.length);
  } else {
    const { groups, unassigned } = groupBySource(selected, data.sources, locale);
    for (const s of groups) {
      html += `<h2 class="bd-kind">${esc(s.heading)}</h2>`;
      for (const z of s.sources) {
        const max = limit && !expanded.has(z.id) ? PER_SOURCE : z.items.length;
        const countText = [
          z.openCount && L.openCount(z.openCount),
          z.closedCount && L.closedCount(z.closedCount),
        ].filter(Boolean).join(' · ');
        const expand = q || s.sources.length === 1 || opened.has(z.id);
        html += `<details class="bd-source" data-source="${esc(z.id)}"${expand ? ' open' : ''}>`
          + `<summary><span class="bd-title">${esc(z.title)}</span><span class="muted small">${esc(countText)}</span></summary>`
          + z.items.slice(0, max).map((p) => itemHtml(p, data, p.sources.find((x) => x.id === z.id), printed, L)).join('')
          + (z.items.length > max ? moreButton(z.id, z.items.length - max, L) : '')
          + '</details>';
      }
    }
    if (unassigned.length) {
      const max = limit && !expanded.has(UNASSIGNED) ? PER_SOURCE : unassigned.length;
      html += `<h2 class="bd-kind">${esc(L.unassignedSource)}</h2>`
        + unassigned.slice(0, max).map((p) => itemHtml(p, data, null, printed, L)).join('')
        + (unassigned.length > max ? moreButton(UNASSIGNED, unassigned.length - max, L) : '');
    }
    const sourceCount = groups.reduce((a, s) => a + s.sources.length, 0);
    summary = L.groupedCount(selected.length, sourceCount);
  }
  return { html, buttons, summary, empty: selected.length === 0 };
}
