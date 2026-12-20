import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import {handleKey,investigationPacket,visiblePair} from '../src/claim-conflict-model.ts';

const source=fileURLToPath(new URL('../../engine/python/handshake.py',import.meta.url));
const packet=JSON.parse(execFileSync('python',['-B',source,'--claim-conflict-fixture'],{
  encoding:'utf8',env:{...process.env,PB_CLAIM_CONFLICT_FIXTURE:'1'},
}));
const originals=result=>visiblePair(result).map(side=>packet.originals.find(row=>handleKey(row)===handleKey(side)));

test('paired authorized sources record exact handles and prepare only an unsent question',()=>{
  const result=packet.scenarios.opposite;
  const source=originals(result);
  assert.deepEqual(source.map(one=>one.text),['Annual guests can comment.\r\n','Annual guests cannot comment.\n']);
  assert.equal(result.source_independence,'shared');
  assert.equal(result.ranking,null);
  assert.equal(result.policy_changed,false);
  const preview=investigationPacket(result,source);
  assert.match(preview,/This preview has not been sent/);
  for(const original of source)assert.ok(preview.includes(original.reference)&&preview.includes(original.text));
});

test('disjoint, uncertain, same claim and fallback pairs have no preview; denied never discloses a side',()=>{
  const {disjoint,unknown,same,fallback,denied}=packet.scenarios;
  for(const result of [disjoint,unknown,same,fallback]) {
    assert.equal(visiblePair(result).length,2);
    assert.equal(investigationPacket(result,originals(result)),null);
  }
  assert.equal(disjoint.state,'different_context');
  assert.match(originals(disjoint)[1].text,/Enterprise guests/);
  assert.equal(unknown.state,'unresolved');
  assert.equal(same.state,'same_claim');
  assert.equal(fallback.state,'unranked');
  assert.deepEqual(visiblePair(denied),[]);
});

test('missing or changed original identities and non-authoritative previews fail closed',()=>{
  const result=packet.scenarios.opposite;
  const source=originals(result);
  assert.equal(investigationPacket(result,[source[0],{...source[1],start_line:1}]),null);
  assert.equal(investigationPacket(result,source.slice(0,1)),null);
  assert.equal(investigationPacket({...result,comparison:{...result.comparison,audience:'unknown'}},source),null);
  assert.equal(investigationPacket({...result,policy_changed:true},source),null);
});
