import test from 'node:test';
import assert from 'node:assert/strict';
import {readLocalActivity} from '../src/local-activity-model.ts';
const fixture={window:'visible',window_action:'none',sleep:'unknown',local_link:'unknown',checked_at_ms:null,next_scope:'none'};
test('local activity accepts only bounded host observations and no scheduled work',()=>{
  assert.deepEqual(readLocalActivity(fixture),fixture);
  assert.equal(readLocalActivity({...fixture,interface:'eth0'}),null);
  assert.equal(readLocalActivity({...fixture,next_scope:'source'}),null);
  assert.equal(readLocalActivity({...fixture,local_link:'internet'}),null);
  assert.equal(readLocalActivity({...fixture,checked_at_ms:Infinity}),null);
  assert.equal(readLocalActivity({...fixture,sleep:'resume_observed',window_action:'focused_after_minimize',checked_at_ms:1700000000000})?.sleep,'resume_observed');
});
