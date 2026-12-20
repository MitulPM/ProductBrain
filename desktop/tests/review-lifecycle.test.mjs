import test from 'node:test';
import assert from 'node:assert/strict';
import {createActor} from 'xstate';
import {reviewLifecycle} from '../src/review-lifecycle.ts';

const scope = {workspace:'local',product:'firline',subject:'guest-policy',reviewId:'review1',authorityEpoch:'epoch1'};
const basis = {revision:1,dependency:'source-r1'};
const pin = {...basis,fingerprint:'fp1',choices:['include-earlier','keep-unchanged']};
const actor = (input={}) => createActor(reviewLifecycle,{input:{scope,basis,...input}}).start();
const state = a => a.getSnapshot().value;
const fromPreview = a => {
  a.send({type:'REQUEST_PREVIEW'});
  a.send({type:'PREVIEW_READY',scope,pin,sequence:a.getSnapshot().context.sequence});
  assert.equal(state(a),'preview');
};
const send = (a,id='attempt1') => a.send({type:'CONFIRM',id,choice:'keep-unchanged'});

test('cancellation and Ctrl+C equivalent cannot implicitly confirm or revive an old response', () => {
  const a = actor();
  a.send({type:'REQUEST_PREVIEW'});
  a.send({type:'INTERRUPT'});
  assert.equal(state(a),'dirty');
  a.send({type:'REQUEST_PREVIEW'});
  a.send({type:'PREVIEW_READY',scope,pin,sequence:1});
  assert.equal(state(a),'computing');
  a.send({type:'PREVIEW_READY',scope:{...scope,authorityEpoch:'crossed'},pin,sequence:2});
  assert.equal(state(a),'computing');
  a.send({type:'PREVIEW_READY',scope,pin,sequence:2});
  assert.equal(state(a),'preview');
  a.send({type:'CANCEL'});
  send(a);
  assert.equal(state(a),'dirty');
  assert.equal(a.getSnapshot().context.pending,undefined);
  a.stop();
});

test('editing dependency invalidates the preview and needs a matching fresh basis', () => {
  const a = actor();
  fromPreview(a);
  a.send({type:'BASE_CHANGED',basis:{revision:2,dependency:'source-r2'}});
  send(a);
  assert.equal(state(a),'stale');
  a.send({type:'REQUEST_PREVIEW'});
  a.send({type:'PREVIEW_READY',scope,pin,sequence:2});
  assert.equal(state(a),'computing');
  a.send({type:'PREVIEW_BLOCKED',scope,basis:{revision:2,dependency:'source-r2'},sequence:2});
  assert.equal(state(a),'blocked');
  a.stop();
});

test('lost commit reply locks mutation until lookup returns exact original receipt', () => {
  const a = actor();
  fromPreview(a);
  send(a); send(a,'duplicate');
  const pending=a.getSnapshot().context.pending;
  assert.equal(pending.id,'attempt1');
  a.send({type:'TRANSPORT_LOST'});
  assert.equal(state(a),'receiptLookup');
  a.send({type:'LOOKUP_UNKNOWN',attempt:pending});
  assert.equal(state(a),'outcomeUnknown');
  send(a,'duplicate'); a.send({type:'EDIT'}); a.send({type:'CANCEL'});
  assert.equal(a.getSnapshot().context.pending.id,'attempt1');
  a.send({type:'RETRY_LOOKUP'});
  a.send({type:'RECEIPT',receipt:{id:'old',attempt:{...pending,scope:{...scope,workspace:'other'}}}});
  assert.equal(state(a),'receiptLookup');
  a.send({type:'RECEIPT',receipt:{id:'correct',attempt:pending}});
  assert.equal(state(a),'recorded');
  assert.equal(a.getSnapshot().context.receipt.id,'correct');
  a.stop();
});

test('only exact terminal no-write permits fresh comparison', () => {
  const a = actor();
  fromPreview(a);
  send(a);
  const pending=a.getSnapshot().context.pending;
  a.send({type:'INTERRUPT'});
  a.send({type:'ATTEMPT_TERMINAL_NOT_COMMITTED',attempt:{...pending,id:'wrong'},terminal:'closed_no_write'});
  assert.equal(state(a),'receiptLookup');
  a.send({type:'ATTEMPT_TERMINAL_NOT_COMMITTED',attempt:pending,terminal:'unknown'});
  assert.equal(state(a),'receiptLookup');
  a.send({type:'ATTEMPT_TERMINAL_NOT_COMMITTED',attempt:pending,terminal:'closed_no_write'});
  assert.equal(state(a),'stale');
  send(a,'too-early');
  assert.equal(a.getSnapshot().context.pending,undefined);
  a.stop();
});

test('reopening resumes matching pending, locks crossed scope, and revoke never resends', () => {
  const pending={id:'attempt1',scope,pin,choice:'keep-unchanged'};
  const same=actor({pending,basis:{revision:2,dependency:'source-r2'}});
  assert.equal(state(same),'receiptLookup');
  same.send({type:'REVOKED'});
  assert.equal(state(same),'locked');
  assert.equal(same.getSnapshot().context.pending,undefined);
  const crossed=actor({scope:{...scope,authorityEpoch:'epoch2'},pending});
  assert.equal(state(crossed),'locked');
  crossed.send({type:'REQUEST_PREVIEW'}); send(crossed);
  assert.equal(state(crossed),'locked');
  const malformed=actor({pending:{id:'attempt2'}});
  assert.equal(state(malformed),'locked');
  const nullRestore=actor({pending:null});
  assert.equal(state(nullRestore),'locked');
  same.stop(); crossed.stop(); malformed.stop(); nullRestore.stop();
});
