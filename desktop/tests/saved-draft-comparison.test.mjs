import test from 'node:test';
import assert from 'node:assert/strict';
import {compareSavedDraftText,recordedBehaviorChanges} from '../src/saved-draft-comparison.ts';

test('same opaque case compares recorded wording, not applicability', ()=>{
  const earlier={id:'one',name:'Previous label',condition:'New guests only',outcome:'Can comment'};
  const current={...earlier,name:'Renamed',outcome:null};
  const results=compareSavedDraftText(earlier,current);
  assert.deepEqual(results.map(({status})=>status),['changed_text','same_text','not_recorded']);
  assert.equal(results[2].earlier,'Can comment');
  assert.equal(results[2].latest,null);
  assert.equal(compareSavedDraftText(earlier,{...earlier,id:'other'}),undefined);
  assert.equal(compareSavedDraftText(earlier,{...earlier,outcome:'  '})[2].latest,null);
});

test('recorded behavior count excludes a case rename and missing wording', ()=>{
  const before={id:'same',name:'Original case',condition:'Guest invitation',outcome:'Comment'};
  const after={...before,name:'Renamed case',outcome:'Comment and react'};
  assert.equal(recordedBehaviorChanges(compareSavedDraftText(before,after)),1);
  assert.equal(recordedBehaviorChanges(compareSavedDraftText(before,{...before,name:'Only a rename'})),0);
  assert.equal(recordedBehaviorChanges(compareSavedDraftText(before,{...before,outcome:null})),0);
  assert.equal(recordedBehaviorChanges(compareSavedDraftText(before,{...after,id:'other'})),undefined);
});
