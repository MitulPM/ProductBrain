import test from 'node:test';
import assert from 'node:assert/strict';
import { accessibleSnapshot, allowedReturn, exactEvidenceRequest, exactSavedDecisionRequest,savedDecisionRoute,keptEvidenceRoute, parseWorkspacePath, scopedPins, workspacePath } from '../src/workspace-navigation.ts';

test('legacy review, decisions and reader map explicitly to three routes', () => {
  for (const [input, expected] of [
    ['/review', '/p/a/home?filter=review'],
    ['#/p/a/decisions/decision-2?case=renewal&revision=3', '/p/a/product/decision/decision-2?case=renewal&revision=3'],
    ['/decisions?q=guest&sort=newest', '/p/a/product?q=guest&sort=newest&kind=decision'],
    ['/p/a/reader/call-2?revision=5&locator=00%3A13', '/p/a/evidence/call-2?revision=5&locator=00%3A13'],
  ]) assert.equal(workspacePath(parseWorkspacePath(input, 'a')), expected);
});

test('legacy launch probes, unsupported object types and unsafe link forms are not intercepted', () => {
  for (const input of ['#draft-focus-smoke', '/p/a/product/unknown/x', '/p/a/reader', '//example.net',
    '/p/a%2Fb/home', '/p/a/product/%E0%A4%A', '/p/a/home/extra']) assert.equal(parseWorkspacePath(input, 'a'), null);
});

test('kept evidence search results only open exact local product, source and revision',()=>{
  const product='a'.repeat(32),version='b'.repeat(32),source='c'.repeat(32);
  const result={kind:'evidence',id:version+'#text',exactSource:source};
  const route=keptEvidenceRoute(product,result);
  assert.deepEqual(exactEvidenceRequest(route),{reference:result.id,source,start:null,end:null});
  for(const item of [{...result,id:'latest'},{...result,exactSource:undefined},{...result,exactSource:'outside/source'},
    {...result,kind:'decision'}])assert.equal(keptEvidenceRoute(product,item),null);
  assert.equal(keptEvidenceRoute('outside/product',result),null);
});

test('equal labels cannot accept a late cross-product or prior-epoch read', () => {
  const permits = new Set(['a', 'b']);
  const mine = { product: 'b', epoch: 2, title: 'Renewals' };
  assert.equal(accessibleSnapshot({ ...mine, product: 'a' }, mine, permits), null);
  assert.equal(accessibleSnapshot({ ...mine, epoch: 1 }, mine, permits), null);
  assert.equal(accessibleSnapshot(mine, mine, new Set(['a'])), null);
  assert.equal(accessibleSnapshot(mine, mine, permits), mine);
});

test('same-name products do not share pins, selected case, scroll or focus frames', () => {
  const a = parseWorkspacePath('/p/a/product/decision/renewal?case=prev');
  const b = parseWorkspacePath('/p/b/product/decision/renewal?case=next');
  const permits = new Set(['a','b']);
  const first = { route: a, scroll: 48, selectedCase: 'prev', focusOwner: 'first' };
  const second = { route: b, scroll: 350, selectedCase: 'next', focusOwner: 'second' };
  assert.deepEqual(scopedPins([{ route: a, label: 'Renewals' }, { route: b, label: 'Renewals' }], 'b'),
    [{ route: b, label: 'Renewals' }]);
  assert.equal(allowedReturn([first], 'b', permits), undefined);
  assert.equal(allowedReturn([second], 'b', new Set(['a'])), undefined);
  assert.equal(allowedReturn([second], 'b', permits), second);
});

test('evidence target binds exact source, revision and bounded locator without a fallback', () => {
  const source = 'a'.repeat(32), version = 'b'.repeat(32);
  const route = parseWorkspacePath('/p/a/evidence/' + source + '?revision=' + version + '&locator=L5-L8');
  assert.deepEqual(exactEvidenceRequest(route), { reference: version + '#text', source, start: 5, end: 8 });
  assert.equal(exactEvidenceRequest({ ...route, locator: 'L8-L5' }), null);
  assert.equal(exactEvidenceRequest({ ...route, locator: 'L5-L20001' }), null);
  assert.equal(exactEvidenceRequest({ ...route, revision: 'latest' }), null);
  assert.deepEqual(exactEvidenceRequest(parseWorkspacePath('/p/a/reader/' + version)),
    { reference: version + '#text', source: undefined, start: null, end: null });
});

test('saved decision links carry only stable case id and exact numbered revision, never a receipt',()=>{
  const product='a'.repeat(32),id='b'.repeat(32);
  const route=savedDecisionRoute(product,{kind:'decision',id,savedRevision:2});
  assert.equal(workspacePath(route),'/p/'+product+'/product/decision/'+id+'?revision=2');
  assert.deepEqual(exactSavedDecisionRequest(parseWorkspacePath(workspacePath(route))),{product,case_id:id,revision:2});
  assert.deepEqual(exactSavedDecisionRequest(parseWorkspacePath('/p/'+product+'/decisions/'+id)),{product,case_id:id,revision:undefined});
  for(const bad of [{...route,revision:'latest'},{...route,revision:'0'},{...route,revision:'01'},{...route,object:'name'},{...route,caseId:'c'.repeat(32)},{...route,locator:'x'}])
    assert.equal(exactSavedDecisionRequest(bad),null);
  assert.equal(savedDecisionRoute(product,{kind:'decision',id}),null);
  assert.equal(parseWorkspacePath(workspacePath(route)+'&revision=3'),null);
});
