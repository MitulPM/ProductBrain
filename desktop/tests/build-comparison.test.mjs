import assert from 'node:assert/strict';
import test from 'node:test';
import {comparisonChoices,recheckComparison} from '../src/build-comparison.ts';

const check={id:'billing',status:'mismatch',expected:10,unit:'seats',observations:[11]};
const original={run:'r1',receipt:'p1',artifact_digest:'sha1',environment:'test',checks:[check]};
const passing={run:'r2',receipt:'p2',artifact_digest:'sha2',environment:'test',
  checks:[{...check,status:'pass',observations:[10]}]};
test('compare distinct exact build and matching assertion in same environment only',()=>{
  assert.deepEqual(comparisonChoices(original,[passing,original],'billing'),[passing]);
  for(const rejected of [{...passing,environment:'other'},{...passing,artifact_digest:original.artifact_digest},
    {...passing,checks:[{...passing.checks[0],id:'comment'}]},
    {...passing,checks:[{...passing.checks[0],expected:11}]}])
    assert.deepEqual(comparisonChoices(original,[original,rejected],'billing'),[]);
});
test('re-read exact pair rejects disappeared, stale, foreign and duplicate reports',()=>{
  assert.equal(recheckComparison(original,passing,'billing',[original,passing]),passing);
  for(const rows of [[original],[passing],[original,passing,passing],[original,passing,{...passing,receipt:'other'}],
    [original,{...passing,receipt:'changed'}],
    [original,{...passing,environment:'other'}],
    [{...original,checks:[{...check,observations:[12]}]},passing]])
    assert.equal(recheckComparison(original,passing,'billing',rows),undefined);
});
