import test from 'node:test';
import assert from 'node:assert/strict';
import { matchScoped,formerName,lookupFromScopedRows,searchMatchStatus } from '../src/command-search.ts';
const scope={product:'p',cohort:'guest',authority:'epoch-2'};
const row=(id,label,aliases=[],other={})=>({...scope,id,label,aliases,kind:'evidence',...other});
const records=[row('a','Guest Evidence',['Earlier invitations']),row('b','Guest Policy',['Earlier invitations']),
  row('c','Private scope',['Earlier invitations'],{authority:'epoch-1'})];
test('missing or incomplete evidence does not claim a complete negative search',()=>{
  assert.equal(searchMatchStatus(0,true),'No matches in available sources. Some kept sources couldn’t be checked.');
  assert.match(searchMatchStatus(1,true),/^1 match in available/);
  assert.equal(searchMatchStatus(0,false),'No matches in this scope.');
});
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
test('server-indexed exact prior labels preserve casefolded ambiguity without partial alias expansion',()=>{
  const query='STRASSE PLAN';
  const matched=[row('x','Renamed one',[],{exactAliasQuery:query}),row('y','Renamed two',[],{exactAliasQuery:query}),
    row('foreign','Different product',[],{product:'elsewhere',exactAliasQuery:query})];
  assert.deepEqual(matchScoped(scope,matched,query).map(r=>r.id),['x','y']);
  assert.equal(formerName(matched[0],query),true);
  assert.deepEqual(matchScoped(scope,matched,'STRASSE'),[]);
  assert.equal(formerName(matched[0],'STRASSE'),false);
});
