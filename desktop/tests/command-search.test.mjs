import test from 'node:test';
import assert from 'node:assert/strict';
import { matchScoped,formerName,lookupFromScopedRows } from '../src/command-search.ts';
const scope={product:'p',cohort:'guest',authority:'epoch-2'};
const row=(id,label,aliases=[],other={})=>({...scope,id,label,aliases,kind:'evidence',...other});
const records=[row('a','Guest Evidence',['Earlier invitations']),row('b','Guest Policy',['Earlier invitations']),
  row('c','Private scope',['Earlier invitations'],{authority:'epoch-1'})];
test('search stays scoped, preserves ambiguous aliases and prefers exact IDs',()=>{
  assert.deepEqual(matchScoped(scope,records,'earlier invitations').map(r=>r.id),['a','b']);
  assert.deepEqual(matchScoped(scope,records,'Guest policy').map(r=>r.id),['b']);
  assert.deepEqual(matchScoped(scope,records,'a').map(r=>r.id),['a']);
  assert.ok(formerName(records[0],'Earlier invitations'));
  assert.deepEqual(matchScoped(scope,records,'...'),[]);
});
test('superseded requests have no results', async()=>{
  assert.deepEqual(await lookupFromScopedRows(records)(scope,'Guest',AbortSignal.abort()),[]);
});
