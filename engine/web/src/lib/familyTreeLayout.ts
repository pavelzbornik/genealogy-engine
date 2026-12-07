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
// A stub stands for a person drawn in full elsewhere in the view: via is the parent the full
// card hangs under (descendants), sosa its view-relative Sosa number (ancestors). badge is the
// number of paths from the view's root, set where two lines join.
export type Card = {
  id: string;
  x: number;
  y: number;
  w: number;
  side: Side;
  sel?: boolean;
  sp?: string;
  stub?: boolean;
  via?: string;
  sosa?: number;
  badge?: number;
};
export type LayoutOptions = { repeat?: boolean };

// A card while the layout is built; kids are children (descendants) or parents (ancestors).
type Node = Omit<Card, 'x' | 'y' | 'sel' | 'sp'> & { d: number; cx: number; kids: Node[] };

export const CW = 150;
export const CH = 54;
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

// Third line of a stub card: where the person is drawn in full.
const STUB_LABELS: Record<string, { under: string; sosa: string }> = {
  cs: { under: 'pod', sosa: 'č.' },
  fr: { under: 'sous', sosa: 'Sosa' },
  en: { under: 'under', sosa: 'no.' },
};
export const IMPLEX = '#a4452c';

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

const card = (n: Node, x: number, y: number): Card => {
  const c: Card = { id: n.id, x, y, w: n.w, side: n.side };
  if (n.stub) c.stub = true;
  if (n.via) c.via = n.via;
  if (n.sosa) c.sosa = n.sosa;
  if (n.badge) c.badge = n.badge;
  return c;
};

const nodesOf = (top: Node) => {
  const out = new Set<Node>();
  const walk = (n: Node) => {
    if (out.has(n)) return;
    out.add(n);
    n.kids.forEach(walk);
  };
  walk(top);
  return [...out];
};

// Moves unit and everything beyond it (kids, recursively) sideways so that unit is centred on
// target. Refused when a card outside the move, on unit's row or further from the root, sits
// between lo and hi, or when a moved card would come closer than GX to another card.
function tryMerge(all: Node[], unit: Node[], drop: Node[], lo: number, hi: number, target: number) {
  const moved = new Set<Node>();
  const walk = (n: Node) => {
    if (moved.has(n)) return;
    moved.add(n);
    n.kids.forEach(walk);
  };
  unit.forEach(walk);
  const shift = target - (unit[0].cx + unit[unit.length - 1].cx) / 2;
  const others = all.filter((o) => !moved.has(o) && !drop.includes(o) && o.d >= unit[0].d);
  if (others.some((o) => o.cx > lo + 1e-6 && o.cx < hi - 1e-6)) return false;
  for (const m of moved) {
    for (const o of others) {
      if (o.d === m.d && Math.abs(m.cx + shift - o.cx) < (m.w + o.w) / 2 + GX - 1e-6) return false;
    }
  }
  for (const m of moved) m.cx += shift;
  return true;
}

const kidOwners = (all: Node[]) => {
  const owners = new Map<Node, Node[]>();
  for (const n of all) for (const k of n.kids) owners.set(k, [...(owners.get(k) ?? []), n]);
  return owners;
};

// Descendants: a stub sits on the same row as the full card -> centre the full card between
// its two parents and drop the stub.
function mergeDown(top: Node) {
  let merged = 0;
  const pending = nodesOf(top).filter((n) => n.stub).sort((a, b) => a.d - b.d);
  for (const s of pending) {
    const all = nodesOf(top);
    const owners = kidOwners(all);
    const f = all.find((n) => n.id === s.id && !n.stub);
    const m = owners.get(s)?.[0];
    const h = f && owners.get(f)?.[0];
    if (!f || !m || !h || f.d !== s.d) continue;
    const lo = Math.min(h.cx, m.cx);
    const hi = Math.max(h.cx, m.cx);
    if (tryMerge(all, [f], [s], lo, hi, (h.cx + m.cx) / 2)) {
      m.kids[m.kids.indexOf(s)] = f;
      merged++;
    }
  }
  return merged;
}

// Ancestors: a child whose parents are all stubs, with a sibling on the same row whose parents
// are those people in full -> centre the parents (and their ancestors) above both children.
function mergeUp(top: Node) {
  let merged = 0;
  const key = (n: Node) => n.kids.map((k) => k.id).sort().join('\n');
  const pending = nodesOf(top)
    .filter((n) => n.kids.length && n.kids.every((k) => k.stub))
    .sort((a, b) => a.d - b.d);
  for (const c2 of pending) {
    const all = nodesOf(top);
    const c1 = all.find((n) => n !== c2 && n.d === c2.d && n.kids.length && n.kids.every((k) => !k.stub) && key(n) === key(c2));
    if (!c1) continue;
    const lo = Math.min(c1.cx, c2.cx);
    const hi = Math.max(c1.cx, c2.cx);
    if (tryMerge(all, c1.kids, c2.kids, lo, hi, (c1.cx + c2.cx) / 2)) {
      c2.kids = c1.kids;
      merged++;
    }
  }
  return merged;
}

export function layout(P: Record<string, Person>, root: string, mode: Mode, gens: number, opts: LayoutOptions = {}) {
  const repeat = !!opts.repeat;
  const cards: Card[] = [];
  const links: string[] = [];
  const stubLinks: string[] = [];
  let merged = 0;
  const up = mode !== 'potomci' ? gens : 0;
  const down = mode !== 'predci' ? gens : 0;
  const spouseNames = (id: string) =>
    P[id].spouses
      .map((s) => P[s.id]?.name)
      .filter(Boolean)
      .join(', ') || undefined;
  const parentsOf = (id: string) =>
    P[id].parents.filter((p) => P[p]).sort((a, b) => Number(!!P[b].male) - Number(!!P[a].male));
  const kidsOf = (id: string) => P[id].children.filter((c) => P[c]);

  // Ancestors: the full card goes at the lowest Sosa number counted from root.
  const sosa = new Map<string, number>([[root, 1]]);
  const homeChild = new Map<string, string>();
  const pathsUp = new Map<string, number>();
  if (!repeat) {
    let level = [root];
    for (let d = 0; d < up && level.length; d++) {
      const next: string[] = [];
      for (const id of level) {
        const ps = parentsOf(id);
        ps.forEach((p, i) => {
          const k = 2 * sosa.get(id)! + (ps.length === 1 ? (P[p].male ? 0 : 1) : i);
          if (!sosa.has(p)) next.push(p);
          if (!sosa.has(p) || k < sosa.get(p)!) {
            sosa.set(p, k);
            homeChild.set(p, id);
          }
        });
      }
      level = next;
    }
    const walk = (id: string, d: number) => {
      pathsUp.set(id, (pathsUp.get(id) ?? 0) + 1);
      if (d < up) for (const p of parentsOf(id)) walk(p, d + 1);
    };
    walk(root, 0);
  }
  const badgeUp = (id: string) => {
    const n = pathsUp.get(id) ?? 0;
    return n > 1 && n > Math.max(0, ...P[id].children.map((c) => pathsUp.get(c) ?? 0)) ? n : undefined;
  };

  let ax = 0;
  const anc = (id: string, d: number, side: Side): Node => {
    const ps = d < up ? parentsOf(id) : [];
    const kids = ps.map((p, i): Node => {
      const s: Side = d === 0 ? (P[p].male || (ps.length === 2 && i === 0) ? 'f' : 'm') : side;
      if (repeat || homeChild.get(p) === id) return anc(p, d + 1, s);
      const cx = ax + CW / 2;
      ax += CW + GX;
      return { id: p, d: d + 1, cx, w: CW, side: s, stub: true, sosa: sosa.get(p), kids: [] };
    });
    let cx: number;
    if (!kids.length) {
      cx = ax + CW / 2;
      ax += CW + GX;
    } else {
      cx = (kids[0].cx + kids[kids.length - 1].cx) / 2;
    }
    return { id, d, cx, w: CW, side, badge: repeat ? undefined : badgeUp(id), kids };
  };
  const upTop = anc(root, 0, '');
  if (!repeat) merged += mergeUp(upTop);
  for (const n of nodesOf(upTop)) {
    if (n.kids.length) {
      const mid = -n.d * ROW - GY / 2;
      for (const k of n.kids) (k.stub ? stubLinks : links).push(`M${k.cx},${-(n.d + 1) * ROW + CH}V${mid}H${n.cx}`);
      links.push(`M${n.cx},${mid}V${-n.d * ROW}`);
    }
    if (n.d > 0) cards.push(card(n, n.cx - CW / 2, -n.d * ROW));
  }
  const rootAx = upTop.cx;

  // Descendants: the full card goes under the parent on the shortest path from root, the
  // father when both parents are on the same row.
  const depth = new Map<string, number>([[root, 0]]);
  const homeParent = new Map<string, string>();
  const pathsDown = new Map<string, number>();
  const counts: number[] = [];
  if (repeat) {
    const count = (id: string, d: number) => {
      counts[d] = (counts[d] || 0) + 1;
      if (d < down) for (const c of kidsOf(id)) count(c, d + 1);
    };
    count(root, 0);
  } else {
    counts[0] = 1;
    let level = [root];
    for (let d = 0; d < down && level.length; d++) {
      const next: string[] = [];
      for (const id of level) {
        for (const c of kidsOf(id)) {
          counts[d + 1] = (counts[d + 1] || 0) + 1;
          if (!depth.has(c)) {
            depth.set(c, d + 1);
            homeParent.set(c, id);
            next.push(c);
          } else if (depth.get(c) === d + 1 && P[id].male && !P[homeParent.get(c)!]?.male) {
            homeParent.set(c, id);
          }
        }
      }
      level = next;
    }
    const walk = (id: string, d: number) => {
      pathsDown.set(id, (pathsDown.get(id) ?? 0) + 1);
      if (d < down) for (const c of kidsOf(id)) walk(c, d + 1);
    };
    walk(root, 0);
  }
  const badgeDown = (id: string) => {
    const n = pathsDown.get(id) ?? 0;
    return n > 1 && n > Math.max(0, ...P[id].parents.map((p) => pathsDown.get(p) ?? 0)) ? n : undefined;
  };
  const cw = (d: number) => (d > 0 && counts[d] > 8 ? NARROW : CW);
  let dx = 0;
  const desc = (id: string, d: number): Node => {
    const w = cw(d);
    const kids = (d < down ? kidsOf(id).sort(byYear(P)) : []).map((c): Node => {
      if (repeat || homeParent.get(c) === id) return desc(c, d + 1);
      const wc = cw(d + 1);
      const cx = dx + wc / 2;
      dx += wc + GX;
      return { id: c, d: d + 1, cx, w: wc, side: 'd', stub: true, via: homeParent.get(c), kids: [] };
    });
    let cx: number;
    if (!kids.length) {
      cx = dx + w / 2;
      dx += w + GX;
    } else {
      cx = (kids[0].cx + kids[kids.length - 1].cx) / 2;
      dx = Math.max(dx, cx + w / 2 + GX);
    }
    return { id, d, cx, w, side: 'd', badge: repeat ? undefined : badgeDown(id), kids };
  };
  const downTop = desc(root, 0);
  if (!repeat) merged += mergeDown(downTop);
  const shift = rootAx - downTop.cx;
  for (const n of nodesOf(downTop)) {
    for (const k of n.kids) {
      const [x1, y1, x2, y2] = [n.cx, n.d * ROW + CH, k.cx, (n.d + 1) * ROW];
      const mid = y2 - GY / 2;
      (k.stub ? stubLinks : links).push(`M${x1 + shift},${y1}V${mid}H${x2 + shift}V${y2}`);
    }
    if (n.d > 0) {
      const c = card(n, n.cx - n.w / 2 + shift, n.d * ROW);
      if (mode === 'potomci') c.sp = spouseNames(n.id);
      cards.push(c);
    }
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
    stubLinks,
    merged,
    box: [minX, minY, maxX - minX, maxY - minY] as const,
    center: [rootAx, CH / 2] as const,
  };
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s);

export function svg(P: Record<string, Person>, L: ReturnType<typeof layout>, colors: boolean) {
  const out: string[] = [];
  out.push(
    `<g class="vt-links">${L.links.map((d) => `<path d="${d}"/>`).join('')}` +
      `${L.stubLinks.map((d) => `<path class="stub" d="${d}" stroke-dasharray="4 4"/>`).join('')}</g>`
  );
  const lang = currentLang();
  const stubLbl = STUB_LABELS[lang] || STUB_LABELS.en;
  for (const c of L.cards) {
    const p = P[c.id];
    const n = c.w < CW ? 15 : 20;
    const st = personStatus(p);
    const lbls = SRC_LABELS[lang] || SRC_LABELS.en;
    const dot = (SRC[st] && SRC[st][0]) || 'var(--unk)';
    const src = lbls[st] || lbls.unk;
    const stroke = c.stub
      ? `stroke="${IMPLEX}" stroke-width="1.2" stroke-dasharray="4 3"`
      : c.sel
      ? 'stroke="#3b2e22" stroke-width="2.5"'
      : p.k
      ? 'stroke="var(--doc)" stroke-width="2"'
      : 'stroke="#d8cfc2" stroke-width="1"';
    const years = p.living ? (p.by ? `* ${p.by}` : '') : p.years || '';
    const where = !c.stub
      ? ''
      : c.sosa
      ? `↗ ${stubLbl.sosa} ${c.sosa}`
      : `↗ ${stubLbl.under} ${P[c.via ?? '']?.name ?? ''}`;
    out.push(
      `<g class="vt-card${c.stub ? ' vt-stub' : ''}" data-id="${c.id}" tabindex="0" role="button" aria-label="${esc(p.name)} ${esc(years)}${where ? ', ' + esc(where) : ''}" transform="translate(${c.x},${c.y})">` +
        `<title>${esc(p.name)}${years ? ' · ' + esc(years) : ''}${p.rel ? '\n' + esc(p.rel) : ''}${where ? '\n' + esc(where) : ''}</title>` +
        `<rect width="${c.w}" height="${CH}" rx="7" fill="${c.stub ? FILL[''] : colors ? FILL[c.side] : FILL['']}" ${stroke}/>` +
        (c.stub ? '' : `<circle cx="${c.w - 9}" cy="9" r="3.5" fill="${dot}"><title>${esc(src)}</title></circle>`) +
        `<text x="8" y="17" class="vt-nm">${esc(clip(p.name, n))}</text>` +
        `<text x="8" y="32" class="vt-yr">${esc(years)}</text>` +
        (where
          ? `<text x="8" y="46" class="vt-st" fill="${IMPLEX}">${esc(clip(where, n + 6))}</text>`
          : c.sp
          ? `<text x="8" y="46" class="vt-sp">× ${esc(clip(c.sp, c.badge ? n - 4 : n + 4))}</text>`
          : `<text x="8" y="46" class="vt-rl">${esc(clip(p.rel || '', c.badge ? n - 3 : n + 4))}</text>`) +
        (c.badge
          ? `<rect x="${c.w - 30}" y="${CH - 17}" width="22" height="13" rx="6" fill="${IMPLEX}"/>` +
            `<text x="${c.w - 19}" y="${CH - 7}" class="vt-bd" text-anchor="middle" fill="#fff">×${c.badge}</text>`
          : '') +
        `</g>`
    );
  }
  return out.join('');
}
