export interface RelPerson {
  id?: string;
  name: string;
  parents: string[];
  children: string[];
  spouses: Array<{ id: string; marr?: string; place?: string }>;
}

export type RelationshipPathResult =
  | { kind: 'same' }
  | { kind: 'none' }
  | {
      kind: 'blood';
      mrcaIds: string[];
      branchA: string[];
      branchB: string[];
      degA: number;
      degB: number;
    }
  | {
      kind: 'chain';
      path: Array<{ id: string; via: 'parent' | 'child' | 'spouse' | null }>;
    };

export type BranchSegment =
  | { type: 'person'; id: string; gen: number }
  | { type: 'collapsed'; ids: string[]; startGen: number; endGen: number };

function ancestorPaths(
  people: Record<string, RelPerson>,
  startId: string
): Map<string, string[]> {
  // Maps ancestorId -> ordered path [childOfAnc, ..., startId] (empty for startId itself)
  const paths = new Map<string, string[]>();
  if (!people[startId]) return paths;
  paths.set(startId, []);
  const queue: string[] = [startId];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const curPath = paths.get(cur)!;
    for (const par of people[cur]?.parents ?? []) {
      if (!people[par] || paths.has(par)) continue;
      paths.set(par, [cur, ...curPath]);
      queue.push(par);
    }
  }
  return paths;
}

export function findRelationshipPath(
  people: Record<string, RelPerson>,
  fromId: string,
  toId: string
): RelationshipPathResult {
  if (!people[fromId] || !people[toId]) return { kind: 'none' };
  if (fromId === toId) return { kind: 'same' };

  const ancA = ancestorPaths(people, fromId);
  const ancB = ancestorPaths(people, toId);

  let bestScore = Infinity;
  let bestKey: [number, number] | null = null;
  let bestAncs: string[] = [];

  for (const [aid, pA] of ancA.entries()) {
    const pB = ancB.get(aid);
    if (!pB) continue;
    const score = pA.length + pB.length;
    if (score < bestScore) {
      bestScore = score;
      bestKey = [pA.length, pB.length];
      bestAncs = [aid];
    } else if (
      score === bestScore &&
      bestKey &&
      pA.length === bestKey[0] &&
      pB.length === bestKey[1]
    ) {
      bestAncs.push(aid);
    }
  }

  if (bestAncs.length > 0) {
    const primary = bestAncs[0];
    const branchA = ancA.get(primary)!;
    const branchB = ancB.get(primary)!;

    // Group both partners of the common ancestral couple when both appear at the same distance
    const mrcaIds = [primary];
    if (bestAncs.length > 1) {
      const spousesOfPrimary = new Set(
        (people[primary]?.spouses ?? []).map((s) => s.id)
      );
      const childA = branchA[0];
      const childB = branchB[0];
      for (const other of bestAncs.slice(1)) {
        const sharesChildren =
          (!childA || (people[childA]?.parents ?? []).includes(other)) &&
          (!childB || (people[childB]?.parents ?? []).includes(other));
        if (spousesOfPrimary.has(other) || sharesChildren) {
          mrcaIds.push(other);
          break;
        }
      }
    }

    return {
      kind: 'blood',
      mrcaIds,
      branchA,
      branchB,
      degA: branchA.length,
      degB: branchB.length,
    };
  }

  // Fallback: undirected shortest family path across parent/child/spouse links
  const visited = new Set<string>([fromId]);
  const prev = new Map<
    string,
    { id: string; via: 'parent' | 'child' | 'spouse' }
  >();
  const queue: string[] = [fromId];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    if (cur === toId) break;
    const p = people[cur];
    if (!p) continue;
    const neighbors: Array<[string, 'parent' | 'child' | 'spouse']> = [
      ...p.parents.map((x): [string, 'parent'] => [x, 'parent']),
      ...p.children.map((x): [string, 'child'] => [x, 'child']),
      ...p.spouses.map((s): [string, 'spouse'] => [s.id, 'spouse']),
    ];
    for (const [nxt, via] of neighbors) {
      if (!people[nxt] || visited.has(nxt)) continue;
      visited.add(nxt);
      prev.set(nxt, { id: cur, via });
      queue.push(nxt);
    }
  }

  if (!visited.has(toId)) return { kind: 'none' };

  const chain: Array<{ id: string; via: 'parent' | 'child' | 'spouse' | null }> =
    [];
  let cur: string | undefined = toId;
  while (cur) {
    const step = prev.get(cur);
    chain.push({ id: cur, via: step ? step.via : null });
    cur = step?.id;
  }
  chain.reverse();
  return { kind: 'chain', path: chain };
}

function ordinalEn(n: number): string {
  const mod100 = n % 100;
  if (mod100 >= 11 && mod100 <= 13) return `${n}th`;
  const mod10 = n % 10;
  if (mod10 === 1) return `${n}st`;
  if (mod10 === 2) return `${n}nd`;
  if (mod10 === 3) return `${n}rd`;
  return `${n}th`;
}

export function formatCousinLabel(
  degA: number,
  degB: number,
  locale: string
): string {
  const minD = Math.min(degA, degB);
  const maxD = Math.max(degA, degB);
  const diff = Math.abs(degA - degB);

  if (minD === 0) {
    if (locale === 'fr') {
      return maxD === 1
        ? 'Parent et enfant'
        : `Lignée directe · ${maxD} générations`;
    }
    if (locale === 'cs') {
      return maxD === 1
        ? 'Rodič a dítě'
        : `Přímá linie · ${maxD} generací`;
    }
    return maxD === 1
      ? 'Parent & child'
      : `Direct lineage · ${maxD} generations`;
  }

  if (degA === 1 && degB === 1) {
    if (locale === 'fr') return 'Frère et sœur';
    if (locale === 'cs') return 'Sourozenci';
    return 'Siblings';
  }

  if (minD === 1) {
    if (locale === 'fr') {
      return diff === 1
        ? 'Oncle / tante et neveu / nièce'
        : `Lignée collatérale · ${diff} générations d’écart`;
    }
    if (locale === 'cs') {
      return diff === 1
        ? 'Strýc / teta a synovec / neteř'
        : `Pobočná linie · rozdíl ${diff} generací`;
    }
    return diff === 1
      ? 'Aunt / uncle & niece / nephew'
      : `Great-aunt / uncle line · ${diff}× removed`;
  }

  const deg = minD - 1;
  if (locale === 'fr') {
    const base = deg === 1 ? 'Cousins germains' : `Cousins au ${deg}e degré`;
    if (diff === 0) return base;
    return `${base} · ${diff} génération${diff > 1 ? 's' : ''} d’écart`;
  }
  if (locale === 'cs') {
    const base =
      deg === 1 ? 'Bratranci / sestřenice' : `Bratranci z ${deg}. kolene`;
    if (diff === 0) return base;
    return `${base} · rozdíl ${diff} ${diff === 1 ? 'generace' : 'generací'}`;
  }
  const base = `${ordinalEn(deg)} cousins`;
  return diff === 0 ? base : `${base} · ${diff}× removed`;
}

export function collapseBranch(
  ids: string[],
  maxVisible = 4
): BranchSegment[] {
  if (ids.length <= maxVisible + 1) {
    return ids.map((id, i) => ({ type: 'person', id, gen: i + 1 }));
  }
  const headCount = Math.max(1, Math.floor(maxVisible / 2));
  const tailCount = Math.max(1, maxVisible - headCount);
  const head = ids
    .slice(0, headCount)
    .map((id, i): BranchSegment => ({ type: 'person', id, gen: i + 1 }));
  const middleIds = ids.slice(headCount, ids.length - tailCount);
  const tail = ids
    .slice(ids.length - tailCount)
    .map(
      (id, i): BranchSegment => ({
        type: 'person',
        id,
        gen: ids.length - tailCount + i + 1,
      })
    );
  return [
    ...head,
    {
      type: 'collapsed',
      ids: middleIds,
      startGen: headCount + 1,
      endGen: ids.length - tailCount,
    },
    ...tail,
  ];
}

export function reachablePeople(
  people: Record<string, RelPerson>,
  anchorId: string
): Array<{ id: string; dist: number }> {
  if (!people[anchorId]) return [];
  const dists = new Map<string, number>([[anchorId, 0]]);
  const queue: string[] = [anchorId];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const d = dists.get(cur)!;
    const p = people[cur];
    if (!p) continue;
    const neighbors = [
      ...p.parents,
      ...p.children,
      ...p.spouses.map((s) => s.id),
    ];
    for (const nxt of neighbors) {
      if (!people[nxt] || dists.has(nxt)) continue;
      dists.set(nxt, d + 1);
      queue.push(nxt);
    }
  }
  const out: Array<{ id: string; dist: number }> = [];
  for (const [id, dist] of dists.entries()) {
    if (id !== anchorId) out.push({ id, dist });
  }
  out.sort((a, b) => a.dist - b.dist || (people[a.id].name || '').localeCompare(people[b.id].name || ''));
  return out;
}
