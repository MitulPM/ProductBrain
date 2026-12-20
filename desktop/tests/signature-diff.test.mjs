import assert from 'node:assert/strict';
import test from 'node:test';
import { assessSelection, comparisonIdentity, exactDiffEvidence } from '../src/signature-diff-model.ts';
import {comparison,policy} from './signature-diff-fixture-data.ts';

test('four customer outcomes keep paid editors, exact exclusions, and separate no-seat protection', () => {
  const diff=comparison();
  assert.equal(diff.rows.length,4);
  assert.equal(diff.rows[2].after.outcome,'Editors still have edit access.');
  assert.match(diff.rows[3].after.conditions[0], /^Unless/);
  assert.equal(diff.controls[0].state,'preserved');
  assert.match(diff.controls[0].forbidden_effect,/must not add a paid seat/);
  assert.equal(diff.authority,'comparison_only');
});

test('omitted dependencies, offscreen scope blockers and unknown exceptions remain visible', () => {
  const assessment=assessSelection(comparison(),{earlier:'proposed',enterprise:'proposed'});
  assert.deepEqual(assessment.included.map(row=>row.id),['earlier']);
  assert.match(assessment.unresolved.join(' '),/needs a resolved selection for Enterprise exclusions/);
  assert.match(assessment.unresolved.join(' '),/signed enterprise exception has not been checked/);
  assert.match(assessment.unresolved.join(' '),/not verified what the restriction covers/);
});

test('a different proposed revision invalidates preview identity and cannot retain a now-unchanged selection as included', () => {
  assert.notEqual(comparisonIdentity(comparison(2)),comparisonIdentity(comparison(3)));
  assert.deepEqual(assessSelection(comparison(3),{earlier:'proposed'}).included,[]);
});

test('unexpected duplicate IDs and invalid locators fail closed', () => {
  const diff=comparison();
  diff.rows.push(diff.rows[0]);
  const result=assessSelection(diff,{new:'proposed'});
  assert.equal(result.valid,false);
  assert.deepEqual(result.included,[]);
  assert.equal(exactDiffEvidence(policy),true);
  assert.equal(exactDiffEvidence({...policy,start_line:0}),false);
  assert.equal(exactDiffEvidence({...policy,end_line:null}),false);
  assert.equal(exactDiffEvidence({...policy,reference:'latest'}),false);
});
