import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { layout, svg } from '../src/lib/familyTreeLayout.ts';
import { layout as legacyLayout } from './fixtures/legacyFamilyTreeLayout.ts';

// An invented family with two cousin marriages: André Faure descends from Jean (1790)
// through his father and his mother, and married Hélène, who also descends from Jean.
function person(name, male, by, parents = [], children = []) {
  return { name, male, by, st: 'doc', years: by ? `* ${by}` : '', rel: '', birth: ['', ''], death: ['', ''], parents, spouses: [], children };
}
function family() {
  const P = {
    jean: person('Jean Morel', true, 1790, [], ['pierre', 'louis']),
    pierre: person('Pierre Morel', true, 1823, ['jean'], ['auguste']),
    louis: person('Louis Morel', true, 1825, ['jean'], ['victor', 'adele', 'h']),
    auguste: person('Auguste Morel', true, 1863, ['pierre'], ['marcel']),
    marcel: person('Marcel Morel', true, 1899, ['auguste'], ['helene']),
    helene: person('Hélène Morel', false, 1937, ['marcel'], ['claire', 'sophie', 'anne']),
    victor: person('Victor Morel', true, 1848, ['louis'], ['emile']),
    adele: person('Adèle Morel', false, 1850, ['louis'], ['paul', 'marie']),
    h: person('Henri Morel', true, 1852, ['louis']),
    emile: person('Émile Morel', true, 1884, ['victor'], ['jeanne', 'alice']),
    jeanne: person('Jeanne Morel', false, 1910, ['emile'], ['andre']),
    alice: person('Alice Morel', false, 1912, ['emile']),
    paul: person('Paul Garnier', true, 1871, ['adele']),
    marie: person('Marie Garnier', false, 1884, ['adele'], ['rene']),
    rene: person('René Faure', true, 1908, ['marie'], ['andre']),
    andre: person('André Faure', true, 1934, ['rene', 'jeanne'], ['claire', 'sophie', 'anne']),
    claire: person('Claire Faure', false, 1958, ['andre', 'helene']),
    sophie: person('Sophie Faure', false, 1962, ['andre', 'helene'], ['lucas', 'lea', 'hugo']),
    anne: person('Anne Faure', false, 1965, ['andre', 'helene']),
    lucas: person('Lucas Martin', true, 1988, ['sophie']),
    lea: person('Léa Martin', false, 1990, ['sophie']),
    hugo: person('Hugo Martin', true, 1993, ['sophie']),
  };
  return P;
}

const full = (L, id) => L.cards.filter((c) => c.id === id && !c.stub);
const stubs = (L, id) => L.cards.filter((c) => c.id === id && c.stub);
const CH = 54;
const GX = 14;

function assertNoOverlap(L, label) {
  for (let i = 0; i < L.cards.length; i++) {
    for (let j = i + 1; j < L.cards.length; j++) {
      const a = L.cards[i];
      const b = L.cards[j];
      if (a.y !== b.y) continue;
      const apart = a.x + a.w <= b.x + 1e-6 || b.x + b.w <= a.x + 1e-6;
      assert.ok(apart, `${label}: ${a.id} and ${b.id} overlap at y=${a.y}`);
    }
  }
}

function assertOneFullCard(L, label) {
  const seen = new Map();
  for (const c of L.cards) if (!c.stub) seen.set(c.id, (seen.get(c.id) || 0) + 1);
  for (const [id, n] of seen) assert.equal(n, 1, `${label}: ${id} has ${n} full cards`);
  for (const c of L.cards) if (c.stub) assert.equal(full(L, c.id).length, 1, `${label}: stub ${c.id} has no full card`);
}

test('descendants: each person is drawn in full once, other paths end in stubs', () => {
  const P = family();
  const L = layout(P, 'jean', 'potomci', 7);
  assertOneFullCard(L, 'potomci');
  // André's daughters are one generation closer to Jean through Hélène, so they hang under her.
  for (const id of ['claire', 'sophie', 'anne']) {
    const s = stubs(L, id);
    assert.equal(s.length, 1, `${id} has one stub`);
    assert.equal(s[0].via, 'helene', `${id} stub points at Hélène`);
    assert.equal(s[0].y, full(L, 'andre')[0].y + 100, `${id} stub sits under André`);
    assert.equal(full(L, id)[0].y, full(L, 'helene')[0].y + 100, `${id} full card sits under Hélène`);
  }
  // Sophie's children are drawn once.
  for (const id of ['lucas', 'lea', 'hugo']) assert.equal(L.cards.filter((c) => c.id === id).length, 1);
});

test('descendants: a junction whose parents are neighbours merges into one card', () => {
  const P = family();
  const L = layout(P, 'jean', 'potomci', 7);
  const g = L.cards.filter((c) => c.id === 'andre');
  assert.equal(g.length, 1, 'André has one card and no stub');
  const [a] = full(L, 'jeanne');
  const [b] = full(L, 'rene');
  assert.equal(g[0].x + g[0].w / 2, (a.x + a.w / 2 + b.x + b.w / 2) / 2, 'André is centred between his parents');
  assert.equal(g[0].badge, 2);
  assert.equal(L.stubLinks.length, 3, 'only the three daughters under André keep a dashed link');
});

test('descendants: no merge when a card with drawn children sits between the parents', () => {
  const P = family();
  // Alice gets a child, drawn on André's row between Jeanne and René.
  P.alice.children = ['alicek'];
  P.alicek = person('Enfant d’Alice', true, 1940, ['alice']);
  const L = layout(P, 'jean', 'potomci', 7);
  assert.equal(stubs(L, 'andre').length, 1, 'André keeps a stub');
  assert.equal(stubs(L, 'andre')[0].via, 'rene', 'the stub points at his father');
  assertOneFullCard(L, 'potomci, blocked merge');
  assertNoOverlap(L, 'potomci, blocked merge');
});

test('descendants: the father keeps the full card when both parents are on the same row', () => {
  const P = family();
  P.andre.children = [];
  P.claire.parents = ['helene'];
  P.sophie.parents = ['helene'];
  P.anne.parents = ['helene'];
  // Block the merge so both the full card and the stub stay visible.
  P.alice.children = ['alicek'];
  P.alicek = person('Enfant d’Alice', true, 1940, ['alice']);
  const L = layout(P, 'jean', 'potomci', 7);
  const [f] = full(L, 'andre');
  const [gb] = full(L, 'rene');
  assert.equal(f.x + f.w / 2, gb.x + gb.w / 2, 'full card under René');
  assert.equal(stubs(L, 'andre')[0].via, 'rene');
});

test('ancestors: an implex ancestor above two neighbouring siblings merges into one card', () => {
  const P = family();
  const L = layout(P, 'lea', 'predci', 7);
  assertOneFullCard(L, 'predci');
  const j = L.cards.filter((c) => c.id === 'louis');
  assert.equal(j.length, 1, 'Jean 1825 has one card and no stub');
  const [a] = full(L, 'adele');
  const [b] = full(L, 'victor');
  assert.equal(j[0].x + j[0].w / 2, (a.x + a.w / 2 + b.x + b.w / 2) / 2, 'centred above both children');
  assert.equal(j[0].badge, 2);
  assert.equal(L.merged, 1);
});

test('ancestors: half-siblings keep a stub labelled with the lowest Sosa number', () => {
  const P = family();
  // Adèle gets a mother who is not Jean 1848's mother, so the parents differ.
  P.adele.parents = ['louis', 'mo'];
  P.mo = person('Mère d’Adèle', false, 1828, [], ['adele']);
  const L = layout(P, 'lea', 'predci', 7);
  assertOneFullCard(L, 'predci, half-siblings');
  assertNoOverlap(L, 'predci, half-siblings');
  const s = stubs(L, 'louis');
  assert.equal(s.length, 1);
  // Léa 1, Sophie 3, André 6, René 12, Marie-Louise 25, Adèle 51, Jean 1825 = 102.
  // Through Jeanne 13, Auguste 26, Jean 1848 52, Jean 1825 = 104.
  assert.equal(s[0].sosa, 102);
  // The stub draws nothing above it.
  const above = L.cards.filter((c) => c.y === s[0].y - 100 && c.x + c.w / 2 > s[0].x && c.x + c.w / 2 < s[0].x + s[0].w);
  assert.deepEqual(above, []);
  assert.match(svg(P, L, true), /↗ č\. 102/);
});

test('repeat option reproduces the old layout', () => {
  const P = family();
  for (const mode of ['rodina', 'predci', 'potomci']) {
    for (const root of ['jean', 'lea', 'andre']) {
      for (let gens = 1; gens <= 7; gens++) {
        const a = layout(P, root, mode, gens, { repeat: true });
        const b = legacyLayout(P, root, mode, gens);
        const key = (c) => `${c.id}|${c.x}|${c.y}|${c.w}|${c.side}|${c.sel ?? ''}|${c.sp ?? ''}`;
        assert.deepEqual(a.cards.map(key).sort(), b.cards.map(key).sort(), `${mode} ${root} ${gens}`);
        assert.deepEqual([...a.links].sort(), [...b.links].sort(), `${mode} ${root} ${gens} links`);
        assert.deepEqual(a.stubLinks, []);
      }
    }
  }
});

test('no overlaps and one full card per person, all modes, gens 1 to 6', () => {
  const P = family();
  for (const mode of ['rodina', 'predci', 'potomci']) {
    for (const root of Object.keys(P)) {
      for (let gens = 1; gens <= 6; gens++) {
        const L = layout(P, root, mode, gens);
        assertNoOverlap(L, `${mode} ${root} ${gens}`);
        assertOneFullCard(L, `${mode} ${root} ${gens}`);
      }
    }
  }
});

test('svg marks stubs and badges', () => {
  const P = family();
  const L = layout(P, 'jean', 'potomci', 7);
  const out = svg(P, L, true);
  assert.equal((out.match(/class="vt-card vt-stub"/g) || []).length, 3);
  assert.match(out, /↗ pod Hélène Morel/);
  assert.match(out, /×2/);
  assert.match(out, /<path class="stub"/);
});

// Real data: GENEALOGY_ENGINE_DB=<workspace>/pracovni/engine.sqlite npm test
test('workspace tree: one full card per person and no overlaps', { skip: !process.env.GENEALOGY_ENGINE_DB || !fs.existsSync(process.env.GENEALOGY_ENGINE_DB) }, async () => {
  const { buildFullFamilyGraph } = await import('../src/lib/familyTreeGraph.ts');
  const { people } = buildFullFamilyGraph(process.env.GENEALOGY_ENGINE_DB);
  let merged = 0;
  let stubCount = 0;
  for (const mode of ['rodina', 'predci', 'potomci']) {
    for (const root of Object.keys(people)) {
      for (let gens = 1; gens <= 6; gens++) {
        const L = layout(people, root, mode, gens);
        assertNoOverlap(L, `${mode} ${root} ${gens}`);
        assertOneFullCard(L, `${mode} ${root} ${gens}`);
        stubCount += L.cards.filter((c) => c.stub).length;
        merged += L.merged;
      }
    }
  }
  console.log(`workspace: ${Object.keys(people).length} people, ${stubCount} stubs, ${merged} merges over all views`);
});
