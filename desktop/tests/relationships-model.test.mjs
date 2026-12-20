import test from 'node:test';
import assert from 'node:assert/strict';
import {mergeRelationshipPage,relationshipElements,pageFromAuthorizedTrace,traceAddress} from '../src/relationships-model.ts';
import {graphFixtureScope as scope,graphFixtureRoot as root,graphFixtureRead} from '../src/relationships-fixture-model.ts';
const signal=new AbortController().signal;
test('two bounded hub expansions keep graph and list directed paths equivalent and disclose omission',async()=>{
  const model=graphFixtureRead(50000);
  let page=null;
  for(let i=0;i<3;i++){
    const request={scope,root,cursor:page?.next,limit:24,signal};
    assert.ok(i===0||page.next);
    page=mergeRelationshipPage(page,await model.read(request),request);
  }
  assert.deepEqual(model.stats(),{requests:3,examined:72});
  const {nodes,edges}=relationshipElements(page);
  assert.equal(nodes.length,new Set(nodes.map(n=>n.id)).size);
  assert.equal(edges.length,71);
  assert.equal(edges.length,new Set(page.paths.flatMap(path=>path.hops.map(hop=>hop.id))).size);
  assert.ok(!edges.some(e=>e.id.startsWith('cycle')));
  assert.equal(page.next,undefined);
  assert.equal(page.incomplete,true);
  assert.equal(page.omitted,49928);
  assert.ok(page.paths.some(path=>path.hops[0].citation==='fixture-seat#text'));
});
test('reject stale grant and cursors before reading private labels',async()=>{
  const get=graphFixtureRead().read;
  const request={scope,root,limit:24,signal};
  const first=await get(request);
  const saved=mergeRelationshipPage(null,first,request);
  assert.equal(mergeRelationshipPage(null,{...first,scope:{...scope,authority:'old'}},request),null);
  assert.equal(mergeRelationshipPage(saved,first,{...request,cursor:'wrong'}),null);
  assert.equal(mergeRelationshipPage(null,{...first,nodes:[...first.nodes,{...first.nodes[0],label:'different'}]},request),null);
});
test('PRB049 incoming traversal retains stored direction, exact pinned revision and only entitled nodes',()=>{
  const node={identity:'seat',revision:'one'},subject={identity:'billing',revision:'four'};
  const us=traceAddress(node),them=traceAddress(subject);
  const hop={edge:'billing_to_seat',source:subject,target:node,predicate:'DEPENDS_ON',reference:'example#text',assertion_revision:'r17'};
  const trace={state:'trace',direction:'downstream',known_at:scope.knownAt,effective_at:scope.effectiveAt,snapshot:3,partial:false,cycle:false,omitted_frontier:[],paths:[{
    classification:'direct_dependency',node:subject,length:1,hops:[hop]}]};
  const scoped={...scope,snapshot:'3'};
  const labels=new Map([[us,{id:us,label:'Seat',kind:'Rule'}],[them,{id:them,label:'Billing',kind:'Outcome'}]]);
  const page=pageFromAuthorizedTrace(trace,scoped,node,labels);
  assert.equal(page.paths[0].direction,'incoming');
  const result=mergeRelationshipPage(null,page,{scope:scoped,root:us});
  assert.equal(relationshipElements(result).edges[0].from,them);
  assert.equal(relationshipElements(result).edges[0].to,us);
  assert.equal(pageFromAuthorizedTrace(trace,{...scoped,snapshot:'4'},node,labels),null);
  assert.equal(pageFromAuthorizedTrace(trace,{...scoped,effectiveAt:'2026-12-18T03:04:05Z'},node,labels),null);
  labels.delete(them);
  const denied=pageFromAuthorizedTrace(trace,scoped,node,labels);
  assert.equal(denied.paths.length,0);
  assert.equal(denied.incomplete,true);
  assert.doesNotMatch(JSON.stringify(denied),/billing/);
});
