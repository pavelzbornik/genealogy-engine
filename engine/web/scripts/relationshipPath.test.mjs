import test from 'node:test';
import assert from 'node:assert/strict';
import {
  findRelationshipPath,
  formatCousinLabel,
  collapseBranch,
  reachablePeople,
} from '../src/lib/relationshipPath.ts';

function mk(id, parents = [], children = [], spouses = [], extra = {}) {
  return {
    id,
    name: id,
    parents,
    children,
    spouses: spouses.map((s) => ({ id: s })),
    ...extra,
  };
}

// Mini tree:
//   H x L  (common ancestors)
//   ├── M -> A -> Q  (3 gens down)
//   └── G -> Lo -> J -> O  (4 gens down)
//   In-law: S married to O (no shared blood ancestor with Q)
//   Isolated: X
const people = {
  H: mk('H', [], ['M', 'G'], ['L']),
  L: mk('L', [], ['M', 'G'], ['H']),
  M: mk('M', ['H', 'L'], ['A']),
  A: mk('A', ['M'], ['Q']),
  Q: mk('Q', ['A'], []),
  G: mk('G', ['H', 'L'], ['Lo']),
  Lo: mk('Lo', ['G'], ['J']),
  J: mk('J', ['Lo'], ['O']),
  O: mk('O', ['J'], [], ['S']),
  S: mk('S', [], [], ['O']),
  X: mk('X', [], [], []),
};

test('findRelationshipPath returns same when fromId === toId', () => {
  const res = findRelationshipPath(people, 'Q', 'Q');
  assert.equal(res.kind, 'same');
});

test('findRelationshipPath finds common ancestor couple and both branches', () => {
  const res = findRelationshipPath(people, 'Q', 'O');
  assert.equal(res.kind, 'blood');
  assert.deepEqual(res.mrcaIds.sort(), ['H', 'L']);
  assert.deepEqual(res.branchA, ['M', 'A', 'Q']);
  assert.deepEqual(res.branchB, ['G', 'Lo', 'J', 'O']);
  assert.equal(res.degA, 3);
  assert.equal(res.degB, 4);
});

test('findRelationshipPath handles direct ancestor / descendant', () => {
  const res = findRelationshipPath(people, 'Q', 'H');
  assert.equal(res.kind, 'blood');
  assert.deepEqual(res.mrcaIds, ['H']);
  assert.deepEqual(res.branchA, ['M', 'A', 'Q']);
  assert.deepEqual(res.branchB, []);
  assert.equal(res.degA, 3);
  assert.equal(res.degB, 0);
});

test('findRelationshipPath falls back to undirected chain across marriage', () => {
  const res = findRelationshipPath(people, 'Q', 'S');
  assert.equal(res.kind, 'chain');
  assert.equal(res.path[0].id, 'Q');
  assert.equal(res.path[res.path.length - 1].id, 'S');
  assert.equal(res.path[res.path.length - 1].via, 'spouse');
});

test('findRelationshipPath returns none for disconnected people', () => {
  const res = findRelationshipPath(people, 'Q', 'X');
  assert.equal(res.kind, 'none');
});

test('formatCousinLabel formats FR, EN, and CS cousin degrees cleanly', () => {
  assert.equal(formatCousinLabel(11, 9, 'fr'), 'Cousins au 8e degré · 2 générations d’écart');
  assert.equal(formatCousinLabel(11, 9, 'en'), '8th cousins · 2× removed');
  assert.equal(formatCousinLabel(2, 2, 'fr'), 'Cousins germains');
  assert.equal(formatCousinLabel(1, 1, 'fr'), 'Frère et sœur');
  assert.equal(formatCousinLabel(3, 0, 'en'), 'Direct lineage · 3 generations');
  assert.equal(formatCousinLabel(11, 9, 'cs'), 'Bratranci z 8. kolene · rozdíl 2 generací');
});

test('collapseBranch keeps short branches intact and collapses middle of long branches', () => {
  const short = collapseBranch(['a', 'b', 'c', 'd'], 4);
  assert.equal(short.length, 4);
  assert.ok(short.every((s) => s.type === 'person'));

  const long = collapseBranch(['g1', 'g2', 'g3', 'g4', 'g5', 'g6', 'g7', 'g8', 'g9'], 4);
  assert.equal(long.length, 5);
  assert.deepEqual(long.map((s) => s.type), ['person', 'person', 'collapsed', 'person', 'person']);
  assert.deepEqual(long[2].ids, ['g3', 'g4', 'g5', 'g6', 'g7']);
  assert.equal(long[2].startGen, 3);
  assert.equal(long[2].endGen, 7);
});

test('reachablePeople returns only traversable relatives excluding self and disconnected nodes', () => {
  const reach = reachablePeople(people, 'Q');
  const ids = reach.map((r) => r.id);
  assert.ok(!ids.includes('Q'), 'excludes self');
  assert.ok(!ids.includes('X'), 'excludes disconnected node');
  assert.ok(ids.includes('O'), 'includes blood cousin');
  assert.ok(ids.includes('S'), 'includes spouse-connected relative');
  // Closest nodes come first
  assert.equal(reach[0].id, 'A');
  assert.equal(reach[0].dist, 1);
});
