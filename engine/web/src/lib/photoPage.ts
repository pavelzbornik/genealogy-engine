/** The page of a family photo with marked faces: who may be named, how they are related, and the drawing of it. */
import type { DatabaseSync } from 'node:sqlite';

export type Relation = 'father' | 'mother' | 'parent' | 'husband' | 'wife' | 'partner' | 'son' | 'daughter' | 'child' | 'brother' | 'sister' | 'sibling';
type Box = [number, number, number, number];
/** `living` and `unnamed` have no name here, so none can reach the page. */
export type FaceState = 'person' | 'named' | 'living' | 'unnamed' | 'unknown';
export interface Face { n: number; mark: string; box: Box; state: FaceState; name: string; short: string; years: string; url: string | null; uncertain: boolean; note: string }
export interface Parents { parents: number[]; children: number[] }
export interface Drawing { width: number; height: number; boxes: Array<{ n: number; x: number; y: number }>; lines: string[] }
export interface Family { parents: Parents[]; couples: Array<[number, number]>; drawing: Drawing | null }
export interface PhotoFaces { faces: Face[]; /** What each face is to another, by mark ID: relations[start][other]. */ relations: Record<string, Record<string, Relation>>; family: Family | null }

interface StoredFace { id: string; box: Box; person_id?: string; name?: string; deceased?: boolean; unknown?: boolean; note?: string; uncertain?: boolean }
interface Shown { name: string; short: string; years: string; url: string | null; sex: string }

/** The faces a page can use, numbered from left to right, by the same rules as `readable_faces` in core/marks.py. */
export function storedFaces(json: unknown): StoredFace[] {
  let stored: unknown;
  try { stored = JSON.parse(String(json || '[]')); } catch { return []; }
  if (!Array.isArray(stored)) return [];
  const known = ['id', 'box', 'person_id', 'name', 'deceased', 'unknown', 'note', 'uncertain'];
  const usable = stored.filter((m): m is StoredFace => Boolean(m) && typeof m === 'object' && !Array.isArray(m) && Object.keys(m).every((k) => known.includes(k)) && typeof m.id === 'string' && /^m[1-9]\d{0,8}$/.test(m.id)
    && Array.isArray(m.box) && m.box.length === 4 && m.box.every((v: unknown) => typeof v === 'number') && 0 <= m.box[0] && m.box[0] < m.box[2] && m.box[2] <= 1 && 0 <= m.box[1] && m.box[1] < m.box[3] && m.box[3] <= 1
    && ['person_id', 'name', 'note'].every((k) => m[k] == null || (typeof m[k] === 'string' && m[k].trim())) && ['deceased', 'unknown', 'uncertain'].every((k) => m[k] === undefined || typeof m[k] === 'boolean')
    && [m.person_id, m.name, m.unknown].filter(Boolean).length === 1 && (m.name || !m.deceased));
  return usable.sort((a, b) => a.box[0] + a.box[2] - b.box[0] - b.box[2] || a.box[1] - b.box[1]);
}

/** Photos with their marks, also from a database that an older engine wrote and nobody has synced since. */
export function photoRows(db: DatabaseSync, id?: string): Array<{ id: string; caption: string; marks_json: string }> {
  const marks = db.prepare("SELECT 1 FROM pragma_table_info('documents') WHERE name = 'marks_json'").get() ? 'marks_json' : "'[]' AS marks_json";
  const rows = id === undefined ? db.prepare(`SELECT id, caption, ${marks} FROM documents ORDER BY id`).all() : db.prepare(`SELECT id, caption, ${marks} FROM documents WHERE id = ?`).all(id);
  return rows.map((r) => ({ id: String(r.id), caption: String(r.caption || ''), marks_json: String(r.marks_json || '[]') }));
}

/** `personOf` gives a person who has died and may be named, or null for everyone else. */
export function photoFaces(db: DatabaseSync, json: unknown, personOf: (id: string) => Shown | null): PhotoFaces {
  const faces: Face[] = [];
  const people = new Map<string, { n: number; mark: string; sex: string }>();
  storedFaces(json).forEach((m, i) => {
    const face: Face = { n: i + 1, mark: m.id, box: m.box, state: 'unknown', name: '', short: '', years: '', url: null, uncertain: m.uncertain === true, note: m.note ?? '' };
    const person = m.person_id ? personOf(m.person_id) : null;
    if (person) Object.assign(face, { state: 'person', name: person.name, short: person.short, years: person.years, url: person.url });
    else if (m.name && m.deceased) Object.assign(face, { state: 'named', name: m.name, short: m.name });
    // A note can say who it is, and doubt about someone living is nobody's business.
    else if (!m.unknown) Object.assign(face, { state: m.person_id ? 'living' : 'unnamed', note: '', uncertain: false });
    faces.push(face);
    if (person && !face.uncertain && !people.has(m.person_id!)) people.set(m.person_id!, { n: face.n, mark: m.id, sex: person.sex });
  });
  return { faces, ...related(db, people) };
}

function related(db: DatabaseSync, people: Map<string, { n: number; mark: string; sex: string }>): Pick<PhotoFaces, 'relations' | 'family'> {
  // Without a prototype, so that no key from the data can mean anything else.
  const relations: PhotoFaces['relations'] = Object.create(null);
  if (people.size < 2) return { relations, family: null };
  const ids = JSON.stringify([...people.keys()]);
  const rows = db.prepare(`SELECT kind, role, from_person_id AS a, to_person_id AS b FROM relationships
    WHERE status = 'accepted' AND kind IN ('parent_child', 'couple') AND (from_person_id IN (SELECT value FROM json_each(?)) OR to_person_id IN (SELECT value FROM json_each(?)))`).all(ids, ids)
    .map((r) => ({ kind: String(r.kind), role: String(r.role || ''), a: String(r.a), b: String(r.b) }));
  const set = (start: string, other: string, word: Relation) => { (relations[people.get(start)!.mark] ??= Object.create(null))[people.get(other)!.mark] = word; };
  const by = (id: string, female: Relation, male: Relation, else_: Relation) => ({ F: female, M: male }[people.get(id)!.sex] ?? else_);
  const parentsOf = new Map<string, string[]>();
  for (const r of rows) if (r.kind === 'parent_child' && people.has(r.b)) parentsOf.set(r.b, [...(parentsOf.get(r.b) ?? []), r.a]);
  for (const a of people.keys()) for (const b of people.keys()) {
    if (a !== b && parentsOf.get(a)?.some((p) => parentsOf.get(b)?.includes(p))) set(a, b, by(b, 'sister', 'brother', 'sibling'));
  }
  const couples: Array<[number, number]> = [];
  const children = new Map<string, Parents>();
  for (const r of rows) {
    if (!people.has(r.a) || !people.has(r.b) || r.a === r.b) continue;
    if (r.kind === 'couple') {
      set(r.a, r.b, by(r.b, 'wife', 'husband', 'partner'));
      set(r.b, r.a, by(r.a, 'wife', 'husband', 'partner'));
      couples.push([people.get(r.a)!.n, people.get(r.b)!.n]);
    } else {
      set(r.b, r.a, r.role === 'father' || r.role === 'mother' ? r.role : by(r.a, 'mother', 'father', 'parent'));
      set(r.a, r.b, by(r.b, 'daughter', 'son', 'child'));
    }
  }
  for (const [child, all] of parentsOf) {
    const shown = [...new Set(all.filter((p) => people.has(p)))].map((p) => people.get(p)!.n).sort((x, y) => x - y);
    if (!shown.length) continue;
    const entry = children.get(shown.join()) ?? { parents: shown, children: [] };
    entry.children.push(people.get(child)!.n);
    children.set(shown.join(), entry);
  }
  const parents = [...children.values()].map((p) => ({ ...p, children: p.children.sort((x, y) => x - y) }));
  // Older generations first: whoever has parents in the photo comes after them.
  const depth = (of: number[], seen: number[] = []): number => Math.max(0, ...parents.filter((p) => p.children.some((c) => of.includes(c) && !seen.includes(c))).map((p) => 1 + depth(p.parents, [...seen, ...of])));
  parents.sort((a, b) => depth(a.parents) - depth(b.parents) || a.parents[0] - b.parents[0]);
  const childless = couples.filter(([a, b]) => !parents.some((p) => p.parents.includes(a) && p.parents.includes(b)));
  return { relations, family: parents.length || couples.length ? { parents, couples: childless, drawing: draw(parents, couples) } : null };
}

const [W, H, INNER, GAP, ROW] = [200, 56, 60, 40, 91];

/** Generations as rows, partners side by side. Null when sentences say it better: more than three generations, or a knot. */
export function draw(parents: Parents[], couples: Array<[number, number]>): Drawing | null {
  const partners = new Map<number, Set<number>>();
  const all = new Set<number>([...parents.flatMap((p) => [...p.parents, ...p.children]), ...couples.flat()]);
  const pair = (a: number, b: number) => { for (const [x, y] of [[a, b], [b, a]]) partners.set(x, (partners.get(x) ?? new Set()).add(y)); };
  for (const [a, b] of couples) pair(a, b);
  for (const p of parents) { if (p.parents.length > 2) return null; if (p.parents.length === 2) pair(p.parents[0], p.parents[1]); }

  const row = new Map<number, number>();
  const groups: number[][] = [];
  for (const start of [...all].sort((a, b) => a - b)) {
    if (row.has(start)) continue;
    const group = [start];
    row.set(start, 0);
    for (let i = 0; i < group.length; i += 1) {
      const me = group[i];
      const next: Array<[number, number]> = [...(partners.get(me) ?? [])].map((x) => [x, 0]);
      for (const p of parents) { if (p.parents.includes(me)) next.push(...p.children.map((c): [number, number] => [c, 1])); if (p.children.includes(me)) next.push(...p.parents.map((c): [number, number] => [c, -1])); }
      for (const [other, step] of next) {
        if (!row.has(other)) { row.set(other, row.get(me)! + step); group.push(other); } else if (row.get(other) !== row.get(me)! + step) return null;
      }
    }
    const top = Math.min(...group.map((x) => row.get(x)!));
    for (const x of group) row.set(x, row.get(x)! - top);
    if (Math.max(...group.map((x) => row.get(x)!)) > 2) return null;
    groups.push(group);
  }

  const x = new Map<number, number>();
  let left = 0;
  for (const group of groups) {
    const placed: number[] = [];
    for (const level of [0, 1, 2]) {
      const units: number[][] = [];
      for (const me of group.filter((g) => row.get(g) === level).sort((a, b) => a - b)) {
        if (units.some((u) => u.includes(me))) continue;
        const unit = [me];
        for (const u of unit) for (const o of partners.get(u) ?? []) if (!unit.includes(o)) unit.push(o);
        if (unit.length > 3) return null;
        // Someone with two partners stands between them.
        if (unit.length === 3) { const middle = unit.find((u) => partners.get(u)!.size === 2)!; units.push([...unit.filter((u) => u !== middle).slice(0, 1), middle, ...unit.filter((u) => u !== middle).slice(1)]); } else units.push(unit);
      }
      const wish = (unit: number[]): number | null => {
        for (const [i, me] of unit.entries()) {
          const from = parents.find((p) => p.children.includes(me));
          if (from && from.parents.every((p) => x.has(p))) {
            const spread = from.children.indexOf(me) - (from.children.length - 1) / 2;
            return middle(from.parents) + spread * (W + GAP) - W / 2 - i * (W + INNER);
          }
        }
        return null;
      };
      const wanted = units.map((unit) => ({ unit, at: wish(unit) })).sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity));
      let free = -Infinity;
      for (const { unit, at } of wanted) {
        const start = Math.max(at ?? (Number.isFinite(free) ? free : left), free);
        unit.forEach((me, i) => { x.set(me, start + i * (W + INNER)); placed.push(me); });
        free = start + unit.length * (W + INNER) - INNER + GAP;
      }
    }
    const shift = left - Math.min(...placed.map((me) => x.get(me)!));
    for (const me of placed) x.set(me, x.get(me)! + shift);
    left = Math.max(...placed.map((me) => x.get(me)! + W)) + GAP * 2;
  }
  function middle(of: number[]): number { return of.reduce((sum, p) => sum + x.get(p)! + W / 2, 0) / of.length; }
  const y = (me: number) => 2 + row.get(me)! * ROW;
  const width = left - GAP * 2 + 4;
  if (width > 4 * (W + GAP)) return null;    // wider ones would shrink below a readable size
  for (const key of x.keys()) x.set(key, x.get(key)! + 2);
  const lines = new Set<string>();
  for (const [a, others] of partners) for (const b of others) if (x.get(a)! < x.get(b)!) lines.add(`M${x.get(a)! + W} ${y(a) + H / 2}H${x.get(b)}`);
  for (const p of parents) {
    const from = middle(p.parents);
    const start = p.parents.length === 2 ? y(p.parents[0]) + H / 2 : y(p.parents[0]) + H;
    for (const c of p.children) lines.add(`M${from} ${start}V${y(c) - 16}H${x.get(c)! + W / 2}V${y(c)}`);
  }
  return { width, height: Math.max(...[...all].map(y)) + H + 2, boxes: [...all].sort((a, b) => a - b).map((n) => ({ n, x: x.get(n)!, y: y(n) })), lines: [...lines] };
}
