// Interactive family tree layout & SVG renderer for Velká rodina (ported from legacy web/src/lib/vrTree.ts)

export type Person = {
  name: string;
  male?: boolean;
  by?: number | null;
  k?: number | null;
  st: string;
  pageDoc?: boolean;
  years?: string;
  rel?: string;
  slug?: string | null;
  page?: string | null;
  via?: string | null;
  birth: [string, string];
  death: [string, string];
  parents: string[];
  spouses: { id: string; marr?: string; place?: string }[];
  children: string[];
  living?: boolean;
};

export type Mode = 'rodina' | 'predci' | 'potomci';
type Side = 'f' | 'm' | 'd' | '';
type Card = { id: string; x: number; y: number; w: number; side: Side; sel?: boolean; sp?: string };

const CW = 150;
const CH = 54;
const NARROW = 120;
const GX = 14;
const GY = 46;
const ROW = CH + GY;
const FILL: Record<Side, string> = { f: '#eef3fa', m: '#fbeff3', d: '#eef6ee', '': '#fffdf9' };
export const SRC: Record<string, [string, string]> = {
  doc: ['var(--doc)', 'matrika'],
  prob: ['#b07a1e', 'pravděpodobné'],
  fam: ['#3e6488', 'od rodiny'],
  mh: ['#7a5410', 'ze stromu'],
  strom: ['#7a5410', 'ze stromu'],
};

const SRC_LABELS: Record<string, Record<string, string>> = {
  cs: { doc: 'matrika', prob: 'pravděpodobné', fam: 'od rodiny', mh: 'ze stromu', strom: 'ze stromu', unk: 'neznámý zdroj' },
  fr: { doc: 'acte d’archive', prob: 'probable', fam: 'source familiale', mh: 'arbre externe', strom: 'arbre externe', unk: 'source inconnue' },
  en: { doc: 'archive record', prob: 'probable', fam: 'family source', mh: 'external tree', strom: 'external tree', unk: 'unknown source' },
};

function currentLang(): string {
  if (typeof document !== 'undefined' && document.documentElement?.lang) {
    const l = document.documentElement.lang.slice(0, 2);
    if (l in SRC_LABELS) return l;
  }
  return 'cs';
}

export const personStatus = (p: Pick<Person, 'pageDoc' | 'st'>) => (p.pageDoc ? 'doc' : p.st);

const esc = (s: unknown) =>
  String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
const byYear = (P: Record<string, Person>) => (a: string, b: string) => (P[a]?.by || 9999) - (P[b]?.by || 9999);

export function layout(P: Record<string, Person>, root: string, mode: Mode, gens: number) {
  const cards: Card[] = [];
  const links: string[] = [];
  const up = mode !== 'potomci' ? gens : 0;
  const down = mode !== 'predci' ? gens : 0;
  const spouseNames = (id: string) =>
    P[id].spouses
      .map((s) => P[s.id]?.name)
      .filter(Boolean)
      .join(', ') || undefined;

  let ax = 0;
  const anc = (id: string, d: number, side: Side): number => {
    const ps =
      d < up
        ? P[id].parents
            .filter((p) => P[p])
            .sort((a, b) => Number(!!P[b].male) - Number(!!P[a].male))
        : [];
    let cx: number;
    if (!ps.length) {
      cx = ax + CW / 2;
      ax += CW + GX;
    } else {
      const xs = ps.map((p, i) =>
        anc(p, d + 1, d === 0 ? (P[p].male || (ps.length === 2 && i === 0) ? 'f' : 'm') : side)
      );
      cx = (xs[0] + xs[xs.length - 1]) / 2;
      const mid = -d * ROW - GY / 2;
      for (const x of xs) links.push(`M${x},${-(d + 1) * ROW + CH}V${mid}H${cx}`);
      links.push(`M${cx},${mid}V${-d * ROW}`);
    }
    if (d > 0) cards.push({ id, x: cx - CW / 2, y: -d * ROW, w: CW, side });
    return cx;
  };
  const rootAx = anc(root, 0, '');

  const counts: number[] = [];
  const count = (id: string, d: number) => {
    counts[d] = (counts[d] || 0) + 1;
    if (d < down) for (const c of P[id].children) if (P[c]) count(c, d + 1);
  };
  count(root, 0);
  const cw = (d: number) => (d > 0 && counts[d] > 8 ? NARROW : CW);
  const dCards: Card[] = [];
  const dLinks: [number, number, number, number][] = [];
  let dx = 0;
  const desc = (id: string, d: number): number => {
    const kids = d < down ? P[id].children.filter((c) => P[c]).sort(byYear(P)) : [];
    const w = cw(d);
    let cx: number;
    if (!kids.length) {
      cx = dx + w / 2;
      dx += w + GX;
    } else {
      const xs = kids.map((c) => desc(c, d + 1));
      cx = (xs[0] + xs[xs.length - 1]) / 2;
      dx = Math.max(dx, cx + w / 2 + GX);
      for (const x of xs) dLinks.push([cx, d * ROW + CH, x, (d + 1) * ROW]);
    }
    if (d > 0) {
      dCards.push({
        id,
        x: cx - w / 2,
        y: d * ROW,
        w,
        side: 'd',
        sp: mode === 'potomci' ? spouseNames(id) : undefined,
      });
    }
    return cx;
  };
  const shift = rootAx - desc(root, 0);
  for (const c of dCards) {
    c.x += shift;
    cards.push(c);
  }
  for (const [x1, y1, x2, y2] of dLinks) {
    const mid = y2 - GY / 2;
    links.push(`M${x1 + shift},${y1}V${mid}H${x2 + shift}V${y2}`);
  }

  const me: Card = {
    id: root,
    x: rootAx - CW / 2,
    y: 0,
    w: CW,
    side: '',
    sel: true,
    sp: mode === 'potomci' ? spouseNames(root) : undefined,
  };
  cards.push(me);

  if (mode === 'rodina') {
    let prev = me.x + CW;
    for (const s of P[root].spouses.map((s) => s.id).filter((s) => P[s])) {
      const x = prev + GX * 2;
      cards.push({ id: s, x, y: 0, w: CW, side: '' });
      links.push(`M${prev},${CH / 2}H${x}`);
      prev = x + CW;
    }
    const sib = new Set<string>();
    for (const par of P[root].parents) {
      for (const c of P[par]?.children ?? []) {
        if (c !== root && P[c]) sib.add(c);
      }
    }
    const linked = up > 0 && P[root].parents.some((p) => P[p]);
    let sx = me.x - GX - CW;
    for (const s of [...sib].sort(byYear(P)).reverse()) {
      cards.push({ id: s, x: sx, y: 0, w: CW, side: '' });
      if (linked) links.push(`M${rootAx},${-GY / 2}H${sx + CW / 2}V0`);
      sx -= CW + GX;
    }
  }

  const minX = Math.min(...cards.map((c) => c.x));
  const maxX = Math.max(...cards.map((c) => c.x + c.w));
  const minY = Math.min(...cards.map((c) => c.y));
  const maxY = Math.max(...cards.map((c) => c.y + CH));
  return {
    cards,
    links,
    box: [minX, minY, maxX - minX, maxY - minY] as const,
    center: [rootAx, CH / 2] as const,
  };
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s);

export function svg(P: Record<string, Person>, L: ReturnType<typeof layout>, colors: boolean) {
  const out: string[] = [];
  out.push(`<g class="vt-links">${L.links.map((d) => `<path d="${d}"/>`).join('')}</g>`);
  for (const c of L.cards) {
    const p = P[c.id];
    const n = c.w < CW ? 15 : 20;
    const st = personStatus(p);
    const lbls = SRC_LABELS[currentLang()] || SRC_LABELS.en;
    const dot = (SRC[st] && SRC[st][0]) || 'var(--unk)';
    const src = lbls[st] || lbls.unk;
    const stroke = c.sel
      ? 'stroke="#3b2e22" stroke-width="2.5"'
      : p.k
      ? 'stroke="var(--doc)" stroke-width="2"'
      : 'stroke="#d8cfc2" stroke-width="1"';
    const years = p.living ? (p.by ? `* ${p.by}` : '') : p.years || '';
    out.push(
      `<g class="vt-card" data-id="${c.id}" tabindex="0" role="button" aria-label="${esc(p.name)} ${esc(years)}" transform="translate(${c.x},${c.y})">` +
        `<title>${esc(p.name)}${years ? ' · ' + esc(years) : ''}${p.rel ? '\n' + esc(p.rel) : ''}</title>` +
        `<rect width="${c.w}" height="${CH}" rx="7" fill="${colors ? FILL[c.side] : FILL['']}" ${stroke}/>` +
        `<circle cx="${c.w - 9}" cy="9" r="3.5" fill="${dot}"><title>${esc(src)}</title></circle>` +
        `<text x="8" y="17" class="vt-nm">${esc(clip(p.name, n))}</text>` +
        `<text x="8" y="32" class="vt-yr">${esc(years)}</text>` +
        (c.sp
          ? `<text x="8" y="46" class="vt-sp">× ${esc(clip(c.sp, n + 4))}</text>`
          : `<text x="8" y="46" class="vt-rl">${esc(clip(p.rel || '', n + 4))}</text>`) +
        `</g>`
    );
  }
  return out.join('');
}
