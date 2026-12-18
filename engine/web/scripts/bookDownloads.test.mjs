import test from 'node:test';
import assert from 'node:assert/strict';
import { selectVolume } from '../src/lib/selectVolume.ts';

test('family link chooses its volume and never substitutes another family', () => {
  const volumes = [{slug:null,edition:'general'}, {slug:'mills',edition:'general'}, {slug:'mills',edition:'personal'}];
  assert.equal(selectVolume(volumes,'','general'), volumes[0]);
  assert.equal(selectVolume(volumes,'mills','personal'), volumes[2]);
  assert.equal(selectVolume(volumes,'','personal'), volumes[0]);
  assert.equal(selectVolume(volumes,'missing','general'), undefined);
  assert.equal(selectVolume([],'','general'), undefined);
});
