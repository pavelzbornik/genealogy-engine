// Pure layout algorithms for lineage branch spine, timeline, and generation tree (ported from web/src/lib/branchLayout.js)

const byFrom = (a, b) => (a.from ?? 9999) - (b.from ?? 9999);
const RANK = { bocni: 0, prob: 1 };

export function spine(line, branches, people) {
  const anc = line.surnameLine ?? [];
  const onSpine = new Set(anc);
  const at = {};
  const probTop = [];
  const marriages = [];
  const shelfItems = [];
  for (const b of branches) {
    if (b.rel === 'linie') continue;
    if (b.rel === 'by_marriage') marriages.push(b);
    else if (b.rel === 'none') shelfItems.push(b);
    else if (b.attach && onSpine.has(b.attach)) (at[b.attach] ??= []).push(b);
    else probTop.push(b);
  }
  const rows = [];
  let run = [];
  const flush = (tail) => {
    if (run.length >= 2) rows.push({ kind: tail ? 'tail' : 'gap', n: run.length });
    else run.forEach((s) => rows.push(ancRow(s, [], people)));
    run = [];
  };
  anc.forEach((s, i) => {
    if (i === 0 || at[s]) {
      flush(false);
      const chips = (at[s] ?? []).sort((a, b) => (RANK[a.rel] ?? 2) - (RANK[b.rel] ?? 2) || byFrom(a, b));
      rows.push(ancRow(s, chips, people));
    } else run.push(s);
  });
  flush(true);
  const groups = {};
  for (const b of shelfItems) (groups[b.kraj ?? ''] ??= []).push(b);
  const shelf = Object.entries(groups)
    .sort(([a, x], [b, y]) => Number(a === '') - Number(b === '') || y.length - x.length || a.localeCompare(b, 'cs'))
    .map(([k, items]) => ({ kraj: k || null, items: items.sort(byFrom) }));
  return { rows, marriages: marriages.sort(byFrom), probTop: probTop.sort(byFrom), shelf, shelfCount: shelfItems.length };
}

function ancRow(slug, chips, people) {
  const p = people[slug] ?? {};
  return {
    kind: 'anc',
    slug,
    href: p.href ?? `/osoba/${slug}/`,
    name: p.name ?? slug,
    years: p.years ?? '',
    place: p.birthPlace ?? '',
    right: chips.filter((_, i) => i % 2 === 0),
    left: chips.filter((_, i) => i % 2 === 1),
  };
}

export const weight = (n) => (n >= 50 ? 3 : n >= 10 ? 2 : 1);

export function timeline(branches, now) {
  const items = branches.filter((b) => b.from);
  if (!items.length) return { start: now - 100, end: now, ticks: [], groups: [] };
  const start = Math.floor(Math.min(...items.map((b) => b.from)) / 50) * 50;
  const end = now;
  const pct = (y) => (100 * (y - start)) / Math.max(1, end - start);
  const ticks = [];
  for (let y = start; y <= end; y += 100) ticks.push({ year: y, at: pct(y) });
  const row = (b) => {
    const left = pct(b.from);
    const to = b.rel === 'linie' || b.to == null ? end : b.to;
    return { b, left, width: Math.max(pct(to) - left, 0.6), weight: weight(b.people), hook: b.rel === 'bocni' ? left : null };
  };
  const pick = (f) => items.filter(f).sort((a, b) => (a.rel === 'linie' ? -1 : b.rel === 'linie' ? 1 : byFrom(a, b))).map(row);
  const none = pick((b) => b.rel === 'none');
  const groups = [
    { key: 'linie', rows: pick((b) => b.rel === 'linie' || b.rel === 'bocni'), more: [] },
    { key: 'by_marriage', rows: pick((b) => b.rel === 'by_marriage'), more: [] },
    { key: 'prob', rows: pick((b) => b.rel === 'prob'), more: [] },
    { key: 'none', rows: none.filter((r) => r.b.people > 7), more: none.filter((r) => r.b.people <= 7) },
  ].filter((g) => g.rows.length || g.more.length);
  return { start, end, ticks, groups };
}

const ROMAN = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV', 'XV'];
const birthYear = (n) => Number((n.years?.match(/\d{4}/) ?? [])[0]) || null;

function visibleKids(node) {
  const kids = node.children ?? [];
  if (kids.length <= 4) return { shown: kids, hidden: [] };
  const hide = new Set(kids.filter((c) => !c.children?.length).slice(3));
  return { shown: kids.filter((c) => !hide.has(c)), hidden: kids.filter((c) => hide.has(c)) };
}

export function treeGrid(roots) {
  const cells = [];
  const links = [];
  const width = (n) => {
    const { shown, hidden } = visibleKids(n);
    return Math.max(1, shown.reduce((s, c) => s + width(c), 0) + (hidden.length ? 1 : 0));
  };
  const place = (n, col, gen) => {
    const span = width(n);
    cells.push({ node: n, gen, col, span, leaf: !n.children?.length });
    const { shown, hidden } = visibleKids(n);
    const xs = [];
    let c = col;
    for (const k of shown) {
      const w = width(k);
      xs.push(((c - col + 0.5) / span) * 100);
      place(k, c, gen + 1);
      c += w;
    }
    if (hidden.length) {
      xs.push(((c - col + 0.5) / span) * 100);
      cells.push({ more: hidden, gen: gen + 1, col: c, span: 1 });
    }
    if (xs.length) links.push({ gen: gen + 1, col, span, px: (0.5 / span) * 100, xs });
    return span;
  };
  let col = 1;
  for (const r of roots) col += place(r, col, 1);
  const by = {};
  for (const cell of cells) {
    for (const n of cell.more ?? [cell.node]) {
      const y = birthYear(n);
      const g = (by[cell.gen] ??= { gen: cell.gen, roman: ROMAN[cell.gen] ?? String(cell.gen), from: null, to: null });
      if (y) {
        g.from = Math.min(g.from ?? y, y);
        g.to = Math.max(g.to ?? y, y);
      }
    }
  }
  return { cols: Math.max(1, col - 1), cells, links, gens: Object.values(by).sort((a, b) => a.gen - b.gen) };
}

export function treeList(roots) {
  const out = [];
  const walk = (n, gen) => {
    out.push({ node: n, gen, roman: ROMAN[gen] ?? String(gen) });
    const { shown, hidden } = visibleKids(n);
    shown.forEach((k) => walk(k, gen + 1));
    if (hidden.length) out.push({ more: hidden, gen: gen + 1, roman: ROMAN[gen + 1] ?? String(gen + 1) });
  };
  roots.forEach((r) => walk(r, 1));
  return out;
}
