import assert from 'node:assert/strict';
import test from 'node:test';
import {emptyBaselineForm,prepareOwnerBaseline} from '../src/baseline-owner-review-model.ts';

const basis={product:'a'.repeat(32),draft:'b'.repeat(32),revision:1,receipt:'c'.repeat(32),
  saved:{id:'d'.repeat(32),name:'Earlier invitations',condition:'Invited before the policy date.',outcome:'Keep read access.'},
  evidence:{sourceId:'e'.repeat(32),reference:'f'.repeat(32)+'#text',startLine:2,endLine:2,caption:'Policy note',quote:'Keep read access.\r\n'}};
const form={protections:{kind:'recorded',text:' Paid editors still edit. '},exclusions:{kind:'none',text:'Do not keep abandoned input.'},
  questions:{kind:'unknown',text:''},startDate:'2026-12-20T11:40:20',ends:'date',endDate:'2026-12-21T07:30'};

test('explicit boundaries preserve exact evidence and literal wording without minting authority',()=>{
  const value=prepareOwnerBaseline(basis,form);
  assert.equal(value.ok,true);
  assert.deepEqual(value.preview,{
    basis,protections:{kind:'recorded',text:' Paid editors still edit. '},exclusions:{kind:'none'},questions:{kind:'unknown'},
    effectiveFrom:'2026-12-20T11:40:20Z',effectiveUntil:{kind:'date',utc:'2026-12-21T07:30:00Z'},
  });
  assert.equal('approvalReceipt' in value.preview,false);
  assert.equal(prepareOwnerBaseline(basis,{...form,ends:'open'}).preview.effectiveUntil.kind,'open');
  assert.equal(prepareOwnerBaseline(basis,{...form,ends:'unknown'}).preview.effectiveUntil.kind,'unknown');
});
test('empty choice, empty written protections, unknown outcome, malformed range and invalid times block preview',()=>{
  assert.equal(prepareOwnerBaseline(basis,emptyBaselineForm).field,'protections');
  assert.equal(prepareOwnerBaseline(basis,{...form,protections:{kind:'recorded',text:' '}}).field,'protections');
  assert.equal(prepareOwnerBaseline({...basis,saved:{...basis.saved,outcome:null}},form).field,'basis');
  assert.equal(prepareOwnerBaseline({...basis,evidence:{...basis.evidence,endLine:undefined}},form).field,'basis');
  assert.equal(prepareOwnerBaseline(basis,{...form,startDate:'2026-02-30T00:00'}).field,'starts');
  assert.equal(prepareOwnerBaseline(basis,{...form,endDate:form.startDate}).field,'ends');
});

test('structured scope is optional, explicit and not parsed from condition wording',()=>{
  const free=prepareOwnerBaseline(basis,form);
  assert.equal(free.ok,true); assert.equal(free.preview.structuredConditions,undefined);
  const explicit=prepareOwnerBaseline(basis,{...form,structuredConditions:{role:'guest',plan:'enterprise'}});
  assert.equal(explicit.ok,true); assert.deepEqual(explicit.preview.structuredConditions,{role:'guest',plan:'enterprise'});
  assert.equal(explicit.preview.basis.saved.condition,basis.saved.condition);
  assert.equal(prepareOwnerBaseline(basis,{...form,structuredConditions:{role:' guest '}}).field,'conditions');
  assert.equal(prepareOwnerBaseline(basis,{...form,structuredConditions:{arbitrary:'guest'}}).field,'conditions');
});
