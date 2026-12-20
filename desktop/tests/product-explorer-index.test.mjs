import test from 'node:test';
import assert from 'node:assert/strict';
import { createProductIndex, emptyFilters, perspectives, productSummary, rowsFromDimensions } from '../src/product-explorer-index.ts';

const record = (id, type, label, extra = {}) => ({
  id, revision: 'r1', type, label,
  perspectives: Object.fromEntries(perspectives.map(p => [p, {state:'missing', evidence:[]}])),
  ...extra,
});
const dimensions = () => Object.fromEntries(
  ['identity','customer','behavior','intent','reasoning','evidence','execution','performance'].map(k => [k, []]),
);
test('sparse summary keeps unknown sections; a goal is not an observed result', () => {
  const data = dimensions();
  const goal = record('g', 'objective', 'Cut failed renewals');
  goal.perspectives.intended = {state:'present', evidence:[{ref:'owner#goal', text:'Cut failed renewals', state:'present'}]};
  data.intent.push(goal);
  const pass = productSummary(data);
  assert.equal(pass.length, 6);
  assert.equal(pass.flatMap(section => section.rows).length, 1);
  assert.deepEqual(pass.find(section => section.key === 'goals').rows.map(row => [row.basis, row.proof.ref]), [['intended','owner#goal']]);
});
test('10k records: scoped alias, deterministic ties, repeatable page two, no gaps or duplicate identities', () => {
  const data = dimensions();
  for (let i = 0; i < 10000; ++i) {
    data.behavior.push(record(String(i).padStart(5,'0'), 'feature', 'Shared name', { aliases:['Old shared name'], cohort:i % 2 ? 'pilot' : 'general' }));
  }
  data.execution.push(data.behavior[1]);
  const rows = rowsFromDimensions(data);
  assert.equal(rows.length, 10000);
  const index = createProductIndex(rows, 'snapshot-a', 31);
  const scope = { query:'old shared', type:'feature', cohort:'pilot' };
  const first = index.read(scope, 'name-z-a');
  assert.equal(first.rows[0].record.id, '00001');
  assert.equal(first.rows[0].match, 'Old shared name');
  assert.match(first.next, /^[0-9a-f-]{36}$/);
  const second = index.read(scope, 'name-z-a', first.next);
  assert.deepEqual(index.read(scope, 'name-z-a', first.next), second);
  assert.equal(second.rows[0].record.id, '00063');
  let page = first;
  const actual = [];
  do {
    actual.push(...page.rows.map(item => item.record.id));
    if (!page.next) break;
    page = index.read(scope, 'name-z-a', page.next);
  } while (true);
  assert.deepEqual(actual, Array.from({length:5000}, (_, i) => String(2 * i + 1).padStart(5,'0')));
  assert.equal(index.read(scope, 'name-z-a', first.next, 'snapshot-b').state, 'stale');
  assert.equal(index.read({...scope, cohort:'general'}, 'name-z-a', first.next).state, 'stale');
  assert.equal(index.read(scope, 'type', first.next).state, 'stale');
  assert.equal(index.read(scope, 'name-z-a', 'forged').state, 'stale');
});
test('refresh takes new snapshot with same filters; resetting filters keeps caller-controlled sort', () => {
  const rows = [record('one', 'feature', 'One'), record('two','feature','Two')];
  const index = createProductIndex(rows, 'before', 1);
  const scope = { query:'t', type:'feature', cohort:'' };
  assert.equal(index.read(scope, 'name-z-a').rows[0].record.id, 'two');
  const refreshed = createProductIndex([...rows, record('three','feature','Threefold')], 'after', 1);
  assert.equal(refreshed.read(scope, 'name-z-a').rows[0].record.id, 'two');
  assert.equal(refreshed.read(emptyFilters, 'name-z-a').rows[0].record.id, 'two');
});
