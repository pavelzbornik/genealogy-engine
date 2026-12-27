import test from 'node:test';
import assert from 'node:assert/strict';
import core from '../../ontology/core.json' with { type: 'json' };
import { getDictionary } from '../src/i18n/index.ts';
import * as labels from '../src/lib/personLabels.ts';

const family = ['family_tree', 'family_document', 'family_testimony', 'interview', 'gravestone', 'correspondence'];

test('the record editor accepts all family sources', () => {
  for (const kind of family) assert.ok(core.record_kinds.includes(kind), kind);
});

for (const locale of ['cs', 'fr', 'en']) {
  const t = getDictionary(locale);
  test(`one Other filter includes all unknown record codes in ${locale}`, () => {
    const kinds = ['other', 'unknown_a', 'index', 'unknown_b', 'constructor'];
    const groups = Object.groupBy(kinds, kind => labels.recordKindKey(kind, t));
    assert.deepEqual(Object.keys(groups), ['other', 'index']);
    assert.deepEqual(groups.other, ['other', 'unknown_a', 'unknown_b', 'constructor']);
  });

  test(`every record kind has a label in ${locale}`, () => {
    for (const kind of new Set([...core.record_kinds, ...family])) {
      assert.ok(t.eventKinds[kind]?.trim(), kind);
      assert.notEqual(t.eventKinds[kind], kind);
    }
    for (const kind of core.record_kinds) assert.equal(labels.recordKindLabel(kind, t), t.eventKinds[kind]);
    assert.equal(labels.recordKindLabel('unknown_code', t), t.eventKinds.other);
  });

  test(`family sources have their own heading in ${locale} and keep their order`, () => {
    const archive = [{ kind: 'birth' }, { kind: 'index' }];
    const sources = [...family.map(kind => ({ kind })), { kind: 'other', portal: 'family' },
      { kind: 'other', volume_kind: 'family_document' }];
    const group = records => labels.recordGroups(records, t);
    assert.ok(t.record.headingFamily && t.record.headingFamily !== t.record.headingAll);
    assert.deepEqual(group([archive[0], ...sources, archive[1]]), [
      { heading: t.record.headingAll, records: archive }, { heading: t.record.headingFamily, records: sources },
    ]);
    assert.deepEqual(group(sources), [{ heading: t.record.headingFamily, records: sources }]);
    assert.deepEqual(group([]), [{ heading: t.record.headingAll, records: [] }]);
  });
}
