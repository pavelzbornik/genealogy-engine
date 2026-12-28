/**
 * The family branches section: the drawing the engine computed (engine/core/branch_layout.py) with its texts and links.
 * Positions, groups and counts come from the derived tables; nothing here counts from data/branches.json.
 */
import type { DatabaseSync } from 'node:sqlite';
import { yearText } from './yearText.ts';

type Locale = 'cs' | 'en' | 'fr';
export interface Link { name: string; href: string }
export interface Drawing {
  box: [number, number, number, number];
  center: [number, number];
  dots: Array<[string, number, number, number, string]>;
  curves: Array<[string, number, number, number[]]>;
  rings: Array<[number, number, number, number, number]>;
  /** Names always visible on a wide screen: person, group, x, baseline, text anchor, text, and the end of a hairline. */
  names?: Array<[string, string, number, number, string, string, number?, number?]>;
}
export interface DerivedBranch {
  slug: string; kind: 'side' | 'unlinked' | 'part'; root: string; attach: string | null; people: number; probable: boolean;
  from: number | null; to: number | null; name: string; entry: string | null; parent: string; autoSlug: string; marriedIn: string[];
}
export interface Group { key: string; color: string; label: string; people: number; text: string; links: Link[]; tail: string }

const pick = (n: number, one: string, few: string, many: string) => (n === 1 ? one : n > 1 && n < 5 ? few : many);

const TEXT = {
  en: {
    people: (n: number) => `${n} ${n === 1 ? 'person' : 'people'}`,
    about: 'about', you: 'You', line: 'Direct line', smaller: 'Smaller branches', open: 'Open the branch',
    span: (a: number, b: number) => (a === b ? `${a}` : `${a} to ${b}`),
    lineText: (from: number | null, head: string | null) => `The direct line${from == null ? '' : `, from ${from}`} to ${head ?? 'you'}.`,
    linked: 'Linked to our line by records.', probable: 'The link to our line is only probable.',
    smallText: 'Brothers and sisters of the direct ancestors, with their descendants:',
    twigs: (n: number) => `and ${n} more ${n === 1 ? 'person' : 'people'} without descendants`,
    onlyTwigs: (n: number) => `Brothers and sisters of the direct ancestors, ${n} without known descendants.`,
    page: (name: string, n: number) => ({
      heading: 'Family branches', tabTree: 'Tree', tabTime: 'Timeline', tabs: 'View of the branches',
      intro: `Each dot is one person named ${name}, ${n} in all.`,
      rooted: 'The further from the root, the later they were born.',
      dashed: 'A dashed start means the link is only probable.',
      hint: 'Tap a branch to highlight it.', others: `Other ${name} families`,
      othersText: 'No blood link to our line is recorded yet, so they grow beside it.', rest: 'Smaller groups and single people',
      small: 'Small families with a page of their own:', unplaced: 'Also described, but not placed in the tree:', entries: 'Pages about parts of this family:',
    }),
    restText: (n: number) => `${n} ${n === 1 ? 'person' : 'people'} we cannot place on any tree yet.`,
    alt: (n: number, parts: string) => `Tree of ${n} people. ${parts}.`,
  },
  cs: {
    people: (n: number) => `${n} ${pick(n, 'člověk', 'lidé', 'lidí')}`,
    about: 'asi', you: 'Ty', line: 'Tvoje linie', smaller: 'Menší větve', open: 'Otevřít větev',
    span: (a: number, b: number) => (a === b ? `${a}` : `${a} až ${b}`),
    lineText: (from: number | null, head: string | null) => (head ? `Přímá linie${from == null ? '' : `, od roku ${from}`}. Poslední v ní je ${head}.` : `Přímá linie${from == null ? '' : ` od roku ${from}`} až k tobě.`),
    linked: 'S naší linií ji spojují zápisy.', probable: 'Vazba na naši linii je jen pravděpodobná.',
    smallText: 'Sourozenci přímých předků a jejich potomci:',
    twigs: (n: number) => `a ${pick(n, 'ještě', 'ještě', 'dalších')} ${n} ${pick(n, 'člověk', 'lidé', 'lidí')} bez potomků`,
    onlyTwigs: (n: number) => `Sourozenci přímých předků, u kterých neznáme potomky: ${n}.`,
    page: (name: string, n: number) => ({
      heading: 'Větve rodu', tabTree: 'Strom', tabTime: 'Časová osa', tabs: 'Pohled na větve',
      intro: `Každá tečka je jeden člověk. ${name}: celkem ${n}.`,
      rooted: 'Čím dál od kořene, tím později se narodil.',
      dashed: 'Čárkovaný začátek znamená, že vazba je jen pravděpodobná.',
      hint: 'Klepnutím větev zvýrazníš.', others: 'Další rodiny stejného jména',
      othersText: 'Pokrevní vazbu na naši linii zatím neznáme, proto rostou vedle ní.', rest: 'Menší skupiny a jednotlivci',
      small: 'Malé rodiny s vlastní stránkou:', unplaced: 'Popsané, ale ve stromu zatím bez místa:', entries: 'Stránky o částech rodu:',
    }),
    restText: (n: number) => `${n} ${pick(n, 'člověk, kterého', 'lidé, které', 'lidí, které')} zatím neumíme zařadit do žádného stromu.`,
    alt: (n: number, parts: string) => `Strom, počet lidí: ${n}. ${parts}.`,
  },
  fr: {
    people: (n: number) => `${n} ${n === 1 ? 'personne' : 'personnes'}`,
    about: 'vers', you: 'Vous', line: 'Lignée directe', smaller: 'Petites branches', open: 'Ouvrir la branche',
    span: (a: number, b: number) => (a === b ? `${a}` : `${a} à ${b}`),
    lineText: (from: number | null, head: string | null) => `La lignée directe${from == null ? ' jusqu’à' : `, de ${from} à`} ${head ?? 'vous'}.`,
    linked: 'Reliée à notre lignée par des actes.', probable: 'Le lien avec notre lignée est seulement probable.',
    smallText: 'Frères et sœurs des ancêtres directs, avec leurs descendants :',
    twigs: (n: number) => `et ${n} ${n === 1 ? 'autre personne' : 'autres personnes'} sans descendants`,
    onlyTwigs: (n: number) => `Frères et sœurs des ancêtres directs, sans descendants connus : ${n}.`,
    page: (name: string, n: number) => ({
      heading: 'Branches de la famille', tabTree: 'Arbre', tabTime: 'Chronologie', tabs: 'Vue des branches',
      intro: `Chaque point est une personne du nom de ${name}, ${n} en tout.`,
      rooted: 'Plus on s’éloigne de la racine, plus la naissance est récente.',
      dashed: 'Un départ en pointillé signale un lien seulement probable.',
      hint: 'Touchez une branche pour la mettre en évidence.', others: `Autres familles ${name}`,
      othersText: 'Aucun lien de sang avec notre lignée n’est encore connu : elles poussent à côté.', rest: 'Petits groupes et personnes isolées',
      small: 'Petites familles qui ont leur page :', unplaced: 'Décrites, mais pas encore placées dans l’arbre :', entries: 'Pages sur des parties de la famille :',
    }),
    restText: (n: number) => `${n} ${n === 1 ? 'personne' : 'personnes'} que nous ne pouvons encore placer sur aucun arbre.`,
    alt: (n: number, parts: string) => `Arbre de ${n} personnes. ${parts}.`,
  },
};

/** False for a database built before the engine derived branches; the old section renders then. */
export function hasDerivedBranches(db: DatabaseSync): boolean {
  const n = db.prepare(`SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table'
    AND name IN ('derived_branches', 'derived_branch_members', 'branch_drawings')`).get() as { n: number };
  return Number(n.n) === 3;
}

export function derivedBranches(db: DatabaseSync, lineSlug?: string): Array<DerivedBranch & { line: string }> {
  if (!hasDerivedBranches(db)) return [];
  const rows = db.prepare(`SELECT * FROM derived_branches ${lineSlug ? 'WHERE line_slug = ?' : ''} ORDER BY line_slug, position`)
    .all(...(lineSlug ? [lineSlug] : [])) as Array<Record<string, any>>;
  return rows.map((r) => ({
    line: String(r.line_slug), slug: String(r.slug), kind: r.kind, root: String(r.root_person_id), attach: r.attach_person_id ?? null,
    people: Number(r.people), probable: Boolean(r.probable), from: r.year_from ?? null, to: r.year_to ?? null, name: String(r.name),
    entry: r.entry_id ?? null, parent: String(r.parent_slug || ''), autoSlug: String(r.auto_slug || ''), marriedIn: JSON.parse(r.married_in_json || '[]'),
  }));
}

export interface ViewOptions { name: string; locale: string; base: string; focus: string }

export function branchTree(db: DatabaseSync, lineSlug: string, { name, locale, base, focus }: ViewOptions) {
  if (!hasDerivedBranches(db)) return null;
  const L = TEXT[(locale in TEXT ? locale : 'en') as Locale];
  const branches = derivedBranches(db, lineSlug);
  const href = (slug: string) => `${base}${slug}/`;
  const entries = (db.prepare('SELECT id, slug, name FROM branches WHERE line_slug = ? ORDER BY slug').all(lineSlug) as Array<Record<string, any>>)
    .map((e) => ({ id: String(e.id), name: String(e.name || e.slug), href: href(String(e.slug)) }));
  const row = db.prepare('SELECT data_json FROM branch_drawings WHERE line_slug = ?').get(lineSlug) as { data_json: string } | undefined;
  const strip = ({ name, href }: Link): Link => ({ name, href });
  const members = db.prepare(`SELECT m.person_id AS id, m.part, m.year, m.estimated, p.full_name AS name, pc.birth_precision, pc.birth_year_end
    FROM derived_branch_members m LEFT JOIN persons p ON p.id = m.person_id LEFT JOIN person_computed pc ON pc.person_id = m.person_id WHERE m.line_slug = ?`).all(lineSlug) as Array<Record<string, any>>;
  const onLine = members.filter((m) => m.part === 'line');
  const known = onLine.filter((m) => m.year && !m.estimated).map((m) => Number(m.year));
  const line = { people: onLine.length, from: known.length ? Math.min(...known) : null };
  if (!row) return { shown: false as const, branches, line, entries: entries.map(strip), text: { entries: L.page(name, 0).entries } };

  const data = JSON.parse(row.data_json) as {
    wide: Drawing | null; narrow: Drawing | null; trees: Drawing[]; clusters: Drawing[];
    groups: Array<{ key: string; color: string; people: number; branches: string[] }>; families: Array<{ key: string; color: string; people: number }>;
  };
  const people: Record<string, { name: string; tip: string }> = {}; // a living person the site hides has the year 0
  for (const m of members) {
    const who = String(m.name || '');
    people[m.id] = { name: who, tip: who && m.year ? `${who}, ${m.estimated ? `${L.about} ${m.year}` : yearText([Number(m.year), m.birth_precision, m.birth_year_end], locale)}` : who };
  }
  const bySlug = new Map(branches.filter((b) => b.kind !== 'part').map((b) => [b.slug, b]));
  // The last of the direct line stands furthest from the root.
  const top = (data.wide?.dots ?? []).filter((d) => d[4] === 'line').sort((a, b) => a[2] - b[2])[0]?.[0];
  const head = top === focus ? null : people[top ?? '']?.name || null;
  const years = (b: DerivedBranch) => (b.from != null && b.to != null ? `${L.span(b.from, b.to)}. ` : '');

  const groups: Group[] = data.groups.map((g) => {
    if (g.key === 'line') {
      return { ...pickGroup(g), label: L.line, text: L.lineText(line.from, head), links: [] };
    }
    const own = g.branches.map((s) => bySlug.get(s)).filter((b): b is DerivedBranch & { line: string } => Boolean(b));
    if (g.key === 'small') {
      const twigs = g.people - own.reduce((n, b) => n + b.people, 0);
      return {
        ...pickGroup(g), label: L.smaller, text: own.length ? L.smallText : L.onlyTwigs(twigs), tail: own.length && twigs ? L.twigs(twigs) : '',
        links: own.map((b) => ({ name: b.name, href: href(b.slug) })),
      };
    }
    const b = own[0];
    return { ...pickGroup(g), label: b.name, text: `${years(b)}${b.probable ? L.probable : L.linked}`, links: [{ name: L.open, href: href(b.slug) }] };
  });
  const drawn = new Set(data.families.map((f) => f.key));
  const families = data.families.map((f, i) => {
    const b = bySlug.get(f.key)!;
    return { key: f.key, color: f.color, name: b.name, people: L.people(b.people), href: href(b.slug), drawing: data.trees[i] };
  });
  const linked = new Set([...branches.map((b) => b.entry), ...branches.flatMap((b) => b.marriedIn)]);
  const rest = data.clusters.reduce((n, c) => n + c.dots.length, 0);
  const total = members.length;
  const text = L.page(name, total);
  const drawings = [data.wide, data.narrow, ...data.trees].filter((d) => d !== null);
  const dashed = drawings.some((d) => d.curves.some((c) => c[2]));
  const alt = [...groups.map((g) => `${g.label}: ${g.people}`), ...families.map((f) => `${f.name}: ${f.people}`)].join(', ');
  return {
    shown: true as const, total, branches, line, groups, families, rest, people, top, head: head ?? L.you,
    wide: data.wide, narrow: data.narrow, clusters: data.clusters,
    colors: Object.fromEntries([...groups, ...families].map((g) => [g.key, g.color])) as Record<string, string>,
    small: branches.filter((b) => b.kind === 'unlinked' && !drawn.has(b.slug)).map((b) => ({ name: b.name, href: href(b.slug) })),
    unplaced: entries.filter((e) => !linked.has(e.id)).map(strip),
    entries: entries.map(strip),
    text: { ...text,
      intro: [text.intro, drawings.length > 0 && text.rooted, dashed && text.dashed].filter(Boolean).join(' '),
      hint: groups.some((g) => g.key !== 'line') ? text.hint : '', rest_people: L.restText(rest), alt: L.alt(total, alt) },
  };
}

function pickGroup(g: { key: string; color: string; people: number }) {
  return { key: g.key, color: g.color, people: g.people, tail: '' };
}

export type BranchTreeView = Extract<NonNullable<ReturnType<typeof branchTree>>, { shown: true }>;

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);
const REST = '#B9AB97';
const UP = -Math.PI / 2;
const SPAN = (112 * Math.PI) / 180;      // same opening as branch_layout.SPAN

/** One drawing as SVG text. Neighbours of one group share a <g>, which keeps the thousand dots of a large family small.
 *  Names may overflow it: they are placed by the width of one font, and a reader’s font can be a few pixels wider.
 *  The rings may not: the outer ones are wider than the drawing, so they have a box of their own that cuts them. */
export function drawingSvg(d: Drawing, view: Pick<BranchTreeView, 'people' | 'colors' | 'top' | 'head'>, { titles = true, natural = false } = {}): string {
  const [x, y, w, h] = d.box;
  const [cx, cy] = d.center;
  const colour = (g: string) => view.colors[g] ?? REST;
  const at = (r: number, a: number) => `${(cx + r * Math.cos(a)).toFixed(1)} ${(cy + r * Math.sin(a)).toFixed(1)}`;
  const runs = <T,>(items: T[], key: (t: T) => string, open: (k: string) => string, one: (t: T) => string) => {
    let out = '';
    let last: string | null = null;
    for (const it of items) {
      if (key(it) !== last) {
        out += `${last === null ? '' : '</g>'}<g data-g="${esc(key(it))}" ${open(key(it))}>`;
        last = key(it);
      }
      out += one(it);
    }
    return last === null ? '' : `${out}</g>`;
  };
  const rings = d.rings.map(([year, r, label, lx, ly]) =>
    `<path class="ax" d="M${at(r, UP - SPAN)}A${r} ${r} 0 1 1 ${at(r, UP + SPAN)}"/>${label ? `<text class="tk" x="${lx}" y="${ly}">${year}</text>` : ''}`).join('');
  const curves = runs(d.curves, (c) => c[0], (g) => `stroke="${colour(g)}"`, ([, width, dashed, p]) =>
    `<path d="M${p[0]} ${p[1]}C${p.slice(2).join(' ')}" stroke-width="${width}"${dashed ? ' stroke-dasharray="3 5" stroke-linecap="butt"' : ''}/>`);
  const dots = runs(d.dots, (o) => o[4], (g) => `fill="${colour(g)}"`, ([id, px, py, r]) => {
    const tip = titles ? view.people[id]?.tip : '';
    return `<circle cx="${px}" cy="${py}" r="${r}"${tip ? `><title>${esc(tip)}</title></circle>` : '/>'}`;
  });
  const dotOf = new Map(d.dots.map((o) => [o[0], o]));
  const names = runs((d.names ?? []).filter((n) => view.people[n[0]]?.name), (n) => n[1], (g) => `fill="color-mix(in srgb, ${colour(g)} 55%, #000)"`,
    ([id, , nx, ny, anchor, text, lx, ly]) => {
      const dot = dotOf.get(id);
      return (lx != null && dot ? `<path d="M${dot[1]} ${dot[2]}L${lx} ${ly}" stroke="${colour(dot[4])}"/>` : '')
        + `<text x="${nx}" y="${ny}" text-anchor="${esc(anchor)}">${esc(text)}</text>`;
    });
  const top = d.dots.find((o) => o[0] === view.top && o[4] === 'line');
  const label = top ? `<text class="you" x="${top[1]}" y="${(top[2] - 13).toFixed(1)}" text-anchor="middle">${esc(view.head)}</text>` : '';
  const cutRings = names && rings ? `<svg x="${x}" y="${y}" width="${w}" height="${h}" viewBox="${x} ${y} ${w} ${h}" overflow="hidden">${rings}</svg>` : rings;
  return `<svg viewBox="${x} ${y} ${w} ${h}" ${natural ? `width="${w}" height="${h}"` : 'width="100%"'}${names && ' overflow="visible"'} aria-hidden="true">${cutRings}`
    + `<g class="br" fill="none" stroke-linecap="round">${curves}</g><g class="dt">${dots}</g>${names && `<g class="nm">${names}</g>`}${label}</svg>`;
}
