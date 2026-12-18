import test from 'node:test';
import assert from 'node:assert/strict';
import { glossaryFor } from '../src/lib/glossary.ts';

test('site and books share localized definitions and project additions', () => {
  const terms = glossaryFor({locale: 'fr-FR', site: {glossary: {Métier: 'Travail'}}});
  assert.equal(terms.Métier, 'Travail');
  assert.match(terms['Sosa-Stradonitz'], /ascendance/);
  assert.ok(terms.Baptême);
  assert.equal(terms.Ancestor, undefined);
});
