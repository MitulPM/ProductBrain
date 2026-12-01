import {test} from 'node:test';
import assert from 'node:assert/strict';
import {revisionDiff} from '../src/lib/revisionDiff.ts';

test('pairs a closely related line and highlights the actual word change',()=>{
  const [row]=revisionDiff('The team approved the limited pilot.','The team deferred the limited pilot.');
  assert.equal(row.before.words.find(word=>word.removed).value,'approved');
  assert.equal(row.after.words.find(word=>word.added).value,'deferred');
});
test('keeps unrelated lines separate and numbers the surviving context',()=>{
  const rows=revisionDiff('Intro\nOnboarding\nConclusion','Intro\nBilling\nConclusion');
  assert.equal(rows[1].after,undefined);
  assert.equal(rows[2].before,undefined);
  assert.equal(rows[3].after.number,3);
});
test('shows a paragraph append without treating preceding prose as removed',()=>{
  const rows=revisionDiff('Intro','Intro\n\nAdded paragraph.');
  assert.equal(rows[0].before.kind,'same');
  assert.equal(rows.at(-1).after.kind,'added');
});
test('marks identical and removed lines accurately and bounds large input',()=>{
  assert.equal(revisionDiff('Identical','Identical')[0].after.kind,'same');
  assert.equal(revisionDiff('Keep\nRemove','Keep')[1].before.kind,'removed');
  assert.equal(revisionDiff('a'.repeat(160001),'x'),undefined);
});
