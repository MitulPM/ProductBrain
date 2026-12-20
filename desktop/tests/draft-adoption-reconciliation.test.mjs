import test from 'node:test';
import assert from 'node:assert/strict';
import {createDraftAdoptionReconciler} from '../src/draft-adoption-reconciliation.ts';

function fixture(){
  const [product,draft,receipt,case_id,other]=['a','b','c','d','e'].map(x=>x.repeat(32));
  const expected={product,draft,revision:3,receipt,body:{title:'Permissions',active_case:case_id,cases:[
    {id:case_id,name:'Guest',condition:'Invited',outcome:'Before'},
    {id:other,name:'Paid editor',condition:'Editor',outcome:'Preserve'},
  ]}};
  const ticket={expected,reviewDigest:'b'.repeat(64),outcome:'After',selection:{packet_digest:'f'.repeat(64),packet:{
    product,case_id,baseline_receipt:'7'.repeat(32),baseline_version:2,
    citation:{reference:'8'.repeat(32)+'#text',start_line:null,end_line:null},check_receipt:null}}};
  const head={product,draft,revision:4,receipt:'1'.repeat(32)};
  const authoritative={...head,body:structuredClone(expected.body)};
  authoritative.body.cases[0].outcome=ticket.outcome;
  const current={epoch:{},saved:structuredClone(expected),edited:structuredClone(expected.body),ready:true};
  const writes=[],reads=[];
  const hooks={adopt:()=>({state:'saved-to-draft',draft:head}),latest:()=>({state:'draft',record:authoritative})};
  const adopt=createDraftAdoptionReconciler({current:()=>current,
    adopt:async args=>{writes.push(args);return hooks.adopt();},latest:async scope=>{reads.push(scope);return hooks.latest();}});
  return {ticket,head,authoritative,current,writes,reads,hooks,adopt};
}

test('one exact choice and authoritative read install only the confirmed body',async()=>{
  const f=fixture();
  assert.deepEqual(await f.adopt(f.ticket),{state:'confirmed',record:f.authoritative});
  assert.deepEqual(f.writes,[{selection:f.ticket.selection,choice:{choice:'use_proposal_in_draft',review_digest:f.ticket.reviewDigest}}]);
  assert.deepEqual(f.reads,[{product:f.head.product,draft:f.head.draft,mode:'latest_saved'}]);
  assert.deepEqual(await f.adopt(f.ticket),{state:'already-attempted'});
});

for(const fault of ['lost reply','receipt split','additional edit','newer head','foreign head','no read']){
  test(fault+' cannot confirm and never retries',async()=>{
    const f=fixture();
    if(fault==='lost reply')f.hooks.adopt=()=>{throw Error('transport lost');};
    if(fault==='receipt split')f.hooks.adopt=()=>({state:'saved-to-draft',draft:{...f.head,receipt:'2'.repeat(32)}});
    if(fault==='additional edit')f.authoritative.body.cases[1].outcome='Broken';
    if(fault==='newer head')f.authoritative.revision++;
    if(fault==='foreign head')f.authoritative.product='0'.repeat(32);
    if(fault==='no read')f.hooks.latest=()=>{throw Error('read lost');};
    const result=await f.adopt(f.ticket);
    assert.equal(result.state,'unconfirmed');
    assert.equal(Boolean(result.observed),!['foreign head','no read'].includes(fault));
    assert.deepEqual(await f.adopt(f.ticket),{state:'already-attempted'});
    assert.equal(f.writes.length,1);assert.equal(f.reads.length,1);
  });
}
test('mismatched scope, dirty body and unchanged outcome never dispatch',async()=>{
  const f=fixture();
  const wrong=structuredClone(f.ticket);wrong.selection.packet.case_id='2'.repeat(32);
  assert.equal((await f.adopt(wrong)).state,'blocked');
  assert.equal((await f.adopt({...f.ticket,outcome:'Before'})).state,'blocked');
  f.current.edited.cases[1].outcome='unsaved';
  assert.equal((await f.adopt(f.ticket)).state,'blocked');
  assert.equal(f.writes.length,0);assert.equal(f.reads.length,0);
});
test('switch during write and dirty edit during read do not return a replacement body',async()=>{
  for(const phase of ['adopt','latest']){
    const f=fixture(),original=f.hooks[phase];
    f.hooks[phase]=()=>{if(phase==='adopt')f.current.epoch={};else f.current.edited.title='Unsaved';return original();};
    assert.deepEqual(await f.adopt(f.ticket),{state:'context-changed'});
    assert.equal(f.writes.length,1);assert.equal(f.reads.length,phase==='adopt'?0:1);
  }
});
test('concurrent click does not dispatch a duplicate or another digest',async()=>{
  const f=fixture();
  let release;
  f.hooks.adopt=()=>new Promise(resolve=>{release=resolve;});
  const inFlight=f.adopt(f.ticket);
  assert.equal((await f.adopt({...f.ticket,reviewDigest:'9'.repeat(64)})).state,'already-attempted');
  release({state:'saved-to-draft',draft:f.head});
  assert.equal((await inFlight).state,'confirmed');assert.equal(f.writes.length,1);
});
