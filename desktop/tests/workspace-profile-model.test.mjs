import test from 'node:test';
import assert from 'node:assert/strict';
import {defaultProfile,validProfile,readProfiles} from '../src/workspace-profile-model.ts';

test('profile replies use opaque IDs, labels and no private filesystem path',()=>{
  const a={id:'a'.repeat(32),label:'Workspace A'};
  assert.deepEqual(readProfiles({profiles:[defaultProfile,a],unavailable:2}),{profiles:[defaultProfile,a],unavailable:2});
  assert.equal(readProfiles({profiles:[defaultProfile,a],unavailable:1.5}),null);
  assert.equal(readProfiles({profiles:[defaultProfile,a],unavailable:-1}),null);
  assert.equal(readProfiles({profiles:[defaultProfile,a],unavailable:0,details:['/private']}),null);
  assert.equal(validProfile({...a,path:'/tmp/private'}),false);
  assert.equal(validProfile({id:'../workspace',label:'Other'}),false);
  assert.equal(validProfile({...a,label:'Bad\u0000name'}),false);
  assert.equal(readProfiles({profiles:[a],unavailable:0}),null);
  assert.equal(readProfiles({profiles:[defaultProfile,a,a],unavailable:0}),null);
  assert.equal(readProfiles({profiles:[defaultProfile,...Array(33).fill(a)],unavailable:0}),null);
});
