import assert from 'node:assert/strict';
import test from 'node:test';
import {prepareOwnerReview,releaseBindingId,SyntheticReleaseLedger,syntheticEligibility,verifyOwnerReview}
  from '../src/artifact-release-model.ts';
import {releaseFixture} from '../src/artifact-release-fixture-data.ts';

const snapshot=await prepareOwnerReview(releaseFixture);
assert.ok(snapshot);
function contextFor(review=snapshot) {
  return {binding:{...review.binding},mayInspect:true,privateTokens:['QA-PRIVATE-017'],
    consent:{owner:true,mode:'synthetic-only',state:'active',id:'approval-a',
      bindingId:releaseBindingId(review.binding),digest:review.digest,expiresAt:250}};
}
const clock=()=>200;

test('exact text, fields, redactions and recipient manifest are bound to standard digest',async()=>{
  assert.match(snapshot.digest,/^[a-f0-9]{64}$/);
  assert.match(snapshot.exactText,/Guest comments must not add a paid seat./);
  assert.match(snapshot.exactText,/Earlier invitation eligibility is not decided/);
  assert.equal((await prepareOwnerReview(releaseFixture)).digest,snapshot.digest);
  const live=contextFor();
  assert.deepEqual(await verifyOwnerReview(snapshot,live),{state:'verified'});
  for(const change of [
    {...snapshot,exactText:snapshot.exactText+'invented'},
    {...snapshot,redactions:['Unexpected omission']},
    {...snapshot,fields:snapshot.fields.map(row=>({...row,text:row.text+' policy drift'}))},
  ]) assert.deepEqual(await verifyOwnerReview(change,live),{state:'denied',reason:'damaged'});
  const malformed={...releaseFixture,fields:releaseFixture.fields.filter(row=>row.key!=='protections')};
  assert.equal(await prepareOwnerReview(malformed),null);
});

test('private preparation does not authorize any destination; role/recipient/revision/policy change invalidates old approval',async()=>{
  const live=contextFor();
  assert.deepEqual(syntheticEligibility(snapshot,{...live,consent:undefined},200),{state:'denied',reason:'not-authorized'});
  assert.equal(await new SyntheticReleaseLedger().record(snapshot,()=>({...live,mayInspect:false}),clock,'received')
    .then(x=>x.reason),'stale');
  for(const patch of [
    {recipientId:'another'},{destinationLabel:'Changed inbox'},{audience:'qa'},
    {selectionRevision:'new selected cases'},{policyRevision:'updated policy'},{authorityEpoch:'rotated'},{revision:'r6'},
  ]) {
    const change={...live,binding:{...live.binding,...patch}};
    assert.deepEqual(await verifyOwnerReview(snapshot,change),{state:'denied',reason:'stale'});
    const ledger=new SyntheticReleaseLedger();
    assert.deepEqual(await ledger.record(snapshot,()=>change,clock,'received'),{state:'denied',reason:'stale'});
    assert.equal(ledger.attempts,0);
  }
  const blocked=await prepareOwnerReview({...releaseFixture,binding:{...releaseFixture.binding,destinationKind:'outbound-disabled'}});
  assert.equal(syntheticEligibility(blocked,contextFor(blocked),200).reason,'disabled');
});

test('revocation after verification, expiry, and a planted identifier in rationale each deny without an attempt',async()=>{
  const live=contextFor();
  const revoked={...live,consent:{...live.consent,state:'revoked'}};
  const ledger=new SyntheticReleaseLedger();
  let reads=0;
  assert.deepEqual(await ledger.record(snapshot,()=>++reads===1?live:revoked,clock,'received'),
    {state:'denied',reason:'revoked'});
  assert.equal(await ledger.record(snapshot,()=>live,()=>250,'received').then(x=>x.reason),'expired');
  const planted=await prepareOwnerReview({...releaseFixture,fields:[...releaseFixture.fields,
    {key:'rationale',label:'Decision rationale',text:'A private token QA-PRIVATE-017 was planted here, not in evidence.'}]});
  assert.equal(await ledger.record(planted,()=>contextFor(planted),clock,'received').then(x=>x.reason),'sensitive');
  assert.equal(ledger.attempts,0);
});

test('two concurrent rehearsals yield one synthetic receipt, and uncertain is not retried even with a fresh consent ID',async()=>{
  const fresh=contextFor(), ledger=new SyntheticReleaseLedger();
  const requests=[];
  const old=globalThis.fetch;
  globalThis.fetch=(...call)=>{requests.push(call);throw Error('Unexpected network request');};
  try {
    const result=await Promise.all([
      ledger.record(snapshot,()=>fresh,clock,'received'),
      ledger.record(snapshot,()=>fresh,clock,'received'),
    ]);
    assert.deepEqual(result,[{state:'recorded',receipt:'SYNTHETIC-1'},{state:'recorded',receipt:'SYNTHETIC-1'}]);
    assert.equal(ledger.attempts,1);
    const uncertain=new SyntheticReleaseLedger();
    const first=await uncertain.record(snapshot,()=>fresh,clock,'uncertain');
    const second=await uncertain.record(snapshot,()=>({...fresh,consent:{...fresh.consent,id:'renewed'}}),clock,'received');
    assert.deepEqual(first,second);
    assert.deepEqual(second,{state:'outcome-unknown',attempt:'SYNTHETIC-1'});
    assert.equal(uncertain.attempts,1);
    assert.deepEqual(requests,[]);
  } finally {globalThis.fetch=old;}
});
