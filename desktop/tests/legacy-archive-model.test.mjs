import test from 'node:test';
import assert from 'node:assert/strict';
import {archiveSelection,isArchiveRechecked,readArchiveSummary,readArchiveRecord} from '../src/legacy-archive-model.ts';
const token='a'.repeat(32),digest='b'.repeat(64),ref='c'.repeat(64)+'#text';
const raw={state:'historical_archive',selection:token,format:'released-v2',archive_sha256:digest,source_count:2,receipt_count:1,current_authority:'none',native_knowledge:'not_inspected'};
const summary=readArchiveSummary(raw);
test('only bounded historical snapshots with zero current authority are accepted',()=>{
  assert.equal(summary.selection,token);
  assert.equal(archiveSelection(raw),token);
  for(const change of [{current_authority:'approved'},{source_count:2001},{receipt_count:-1},{selection:'path'},{native_knowledge:'not_present'},{format:'latest'}]) assert.equal(readArchiveSummary({...raw,...change}),null);
});
test('archive reads are revision/token/kind/index bound and exact bytes remain text',()=>{
  const source={state:'historical_record',selection:token,archive_sha256:digest,current_authority:'none',kind:'source',index:0,record:{reference:ref,source_id:'source',recorded_at:'2026-01-01',text:'Original\r\n₹\n'}};
  assert.equal(readArchiveRecord(source,summary,'source',0).text,'Original\r\n₹\n');
  for(const change of [{selection:'d'.repeat(32)},{archive_sha256:'0'.repeat(64)},{kind:'receipt'},{current_authority:'approved'},{index:2}]) assert.equal(readArchiveRecord({...source,...change},summary,'source',0),null);
  assert.equal(readArchiveRecord({...source,record:{...source.record,reference:'other'}},summary,'source',0),null);
});
test('raw receipt remains explicitly historical and cannot become current approval',()=>{
  const receipt={state:'historical_record',selection:token,archive_sha256:digest,current_authority:'none',kind:'receipt',index:0,record:{namespace:'native-v2',proposal_id:'old-proposal',digest:'c'.repeat(64),receipt_json:'{"old":true}',product_id:'old-product'}};
  assert.deepEqual(readArchiveRecord(receipt,summary,'receipt',0),{kind:'receipt',...receipt.record});
  assert.equal(readArchiveRecord({...receipt,record:{...receipt.record,product_id:undefined}},summary,'receipt',0),null);
});

test('integrity recheck matches the current token and immutable fingerprint without authority',()=>{
  const reply={state:'historical_archive_rechecked',selection:token,archive_sha256:digest,current_authority:'none'};
  assert.equal(isArchiveRechecked(reply,summary),true);
  for(const change of [{selection:'c'.repeat(32)},{archive_sha256:'0'.repeat(64)},{current_authority:'approved'},{state:'unavailable'}])assert.equal(isArchiveRechecked({...reply,...change},summary),false);
});
