/** How well each step of a person's pedigree is known, for the profile.
 *
 *  The strengths and the reasons come from the sync (`parent_steps` and `line_ends`, computed by engine/core/ancestry_query.py).
 *  This only reads them and follows them upward from one person. Hidden people have a made-up id by then, and a step
 *  that touches one is `hidden`: it claims nothing. `hidden-weak` only serves to find who stands behind it, because they
 *  are uncertain like behind any other weak step. It must not reach the page: `publicStep` makes the two the same. */
import type { DatabaseSync } from 'node:sqlite';

export type Step = 'doc' | 'known' | 'prob' | 'fam' | 'mh' | 'none' | 'hidden' | 'hidden-weak';
export type Role = 'father' | 'mother';
export interface LineEnd { missing: Role[]; code: string; years: string }
export interface PedigreeSteps {
  /** The steps from child to parent, by child. */
  up: Map<string, Array<{ parent: string; step: Step }>>;
  ends: Map<string, LineEnd>;
  /** Everyone above the start, and those of them whom no route of certain steps reaches. */
  ancestors: Set<string>;
  uncertain: Set<string>;
}

const CERTAIN = new Set<Step>(['doc', 'known', 'hidden']);
/** Steps that a word names on the page. The others are certain or claim nothing. */
export const WORDED = new Set<Step>(['prob', 'fam', 'mh', 'none']);

export const publicStep = (step: Step): Step => (step === 'hidden-weak' ? 'hidden' : step);

export function above(steps: Pick<PedigreeSteps, 'up'>, start: string, follow: (step: Step) => boolean = () => true): Set<string> {
  const seen = new Set<string>([start]);
  const queue = [start];
  for (const child of queue) {
    for (const { parent, step } of steps.up.get(child) ?? []) {
      if (!seen.has(parent) && follow(step)) { seen.add(parent); queue.push(parent); }
    }
  }
  seen.delete(start);
  return seen;
}

export function pedigreeSteps(db: DatabaseSync, start: string): PedigreeSteps {
  const up: PedigreeSteps['up'] = new Map();
  const ends: PedigreeSteps['ends'] = new Map();
  // A database from before this change has neither table until the next sync.
  if (db.prepare("SELECT count(*) AS n FROM sqlite_master WHERE type = 'table' AND name IN ('parent_steps', 'line_ends')").get()!.n === 2) {
    for (const r of db.prepare('SELECT child_id, parent_id, step FROM parent_steps ORDER BY child_id, parent_id').all()) {
      const child = String(r.child_id);
      up.set(child, [...(up.get(child) ?? []), { parent: String(r.parent_id), step: String(r.step) as Step }]);
    }
    for (const r of db.prepare('SELECT person_id, missing, code, years FROM line_ends').all()) {
      ends.set(String(r.person_id), { missing: String(r.missing).split(',') as Role[], code: String(r.code), years: String(r.years) });
    }
  }
  const ancestors = above({ up }, start);
  const certain = above({ up }, start, (step) => CERTAIN.has(step));
  return { up, ends, ancestors, uncertain: new Set([...ancestors].filter((id) => !certain.has(id))) };
}

/** Whether the page has something to show: an ancestor, or why the person's own line stops. */
export const hasSteps = (pedigree: Record<number, { end: LineEnd | null }> | undefined): boolean =>
  Object.keys(pedigree ?? {}).length > 1 || Boolean(pedigree?.[1]?.end);

export interface WeakestStep { child: string; roles: Role[]; step: Step; behind: Set<string> }

/** The uncertain step with the most people behind it, among those that certain steps lead to. Both parents of one child
 *  count as one step when they are equally weak. */
export function weakestStep(steps: PedigreeSteps, start: string, roleOf: (child: string, parent: string) => Role | null): WeakestStep | null {
  let best: WeakestStep | null = null;
  for (const child of [start, ...steps.ancestors]) {
    if (steps.uncertain.has(child)) continue;
    const byStep = new Map<Step, string[]>();
    for (const { parent, step } of steps.up.get(child) ?? []) if (WORDED.has(step)) byStep.set(step, [...(byStep.get(step) ?? []), parent]);
    for (const [step, parents] of byStep) {
      const behind = new Set(parents.flatMap((p) => [p, ...above(steps, p)]).filter((id) => steps.uncertain.has(id)));
      if (behind.size > (best?.behind.size ?? 0)) {
        best = { child, roles: parents.map((p) => roleOf(child, p)).filter((r): r is Role => r !== null).sort(), step, behind };
      }
    }
  }
  return best;
}
