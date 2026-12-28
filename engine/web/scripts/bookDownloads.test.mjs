import test from 'node:test';
import assert from 'node:assert/strict';
import { selectPoster, selectVolume } from '../src/lib/selectVolume.ts';

test('family link chooses its volume and never substitutes another family', () => {
  const volumes = [{slug:null,edition:'general'}, {slug:'mills',edition:'general'}, {slug:'mills',edition:'personal'}];
  assert.equal(selectVolume(volumes,'','general'), volumes[0]);
  assert.equal(selectVolume(volumes,'mills','personal'), volumes[2]);
  assert.equal(selectVolume(volumes,'','personal'), volumes[0]);
  assert.equal(selectVolume(volumes,'missing','general'), undefined);
  assert.equal(selectVolume([],'','general'), undefined);
});

test('marriage links stay visible without implying probable blood kinship', async () => {
  const { spine, timeline } = await import('../src/lib/branchLayout.js');
  const marriage = {rel:'by_marriage', from:1800, people:3};
  const layout = spine({},[marriage],{});
  assert.deepEqual(layout.probTop,[]);
  assert.deepEqual(layout.marriages,[marriage]);
  const group = timeline([marriage],2026).groups[0];
  assert.equal(group.key,'by_marriage');
  assert.equal(group.rows[0].b,marriage);
});

test('a poster that names living people never replaces one that does not', () => {
  const poster = (slug, edition, size) => ({slug, edition, size});
  const posters = [poster('mills','general','a1'), poster('mills','personal','a3'), poster('mills','personal','a1'), poster('kovar','personal','a3')];
  assert.equal(selectPoster(posters,'mills','general','a1'), posters[0]);
  assert.equal(selectPoster(posters,'mills','general','a3'), posters[0]);
  assert.equal(selectPoster(posters,'mills','personal','a3'), posters[1]);
  assert.equal(selectPoster(posters,'kovar','general','a3'), undefined);
  assert.equal(selectPoster(posters,'kovar','personal','a0'), posters[3]);
  assert.equal(selectPoster(posters.slice(0,1),'mills','personal','a3'), posters[0]);
  assert.equal(selectPoster(posters,'','general','a3'), undefined);
});
