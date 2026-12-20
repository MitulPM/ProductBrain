import test from 'node:test';
import assert from 'node:assert/strict';
import {comparisonBasis,comparisonBrief,crossedTrigger,scopeComparison} from '../src/opportunity-comparison-model.ts';

const scope={product:'a',authority:'epoch-2',snapshot:'r1',knownAt:'2026-12-18T00:00:00Z',effectiveAt:'2026-12-17T00:00:00Z'};
const context={unit:'tickets',cohort:'Pilot',window:'December',denominator:'pilot incidents',aggregation:'count',event:'support ticket',timezone:'UTC'};
const record=(id,productScope=scope,overrides={})=>({scope:productScope,id,revision:'1',title:'Same-name opportunity',problem:{text:'Known problem',sources:['known']},
  goal:null,cohorts:[],alternatives:[],tradeoffs:[],nextQuestion:null,impact:null,effort:null,trigger:null,...overrides});
const source=(ref, productScope=scope,label=ref)=>({ref,scope:productScope,label});
const allowed=(productScope=scope)=>({scope:productScope,canReadCandidate:()=>true,canReadSource:item=>item.ref!=='denied'});
const estimate=(value,ref='known')=>({...context,metric:'Requests',basis:'observed',lower:value,upper:value,source:ref});
test('unknown effort stays unknown; safe same-unit estimates are never ranked',()=>{
  const view=scopeComparison(scope,['left','right'],[record('left'),record('right')],[source('known')],allowed());
  const brief=comparisonBrief(view);
  assert.equal(comparisonBasis(view.candidates.map(row=>row.effort)),'missing');
  assert.equal(brief.match(/Not estimated; do not assume zero/g).length,2);
  assert.match(brief,/No priority was assigned or approved/);
  assert.equal(comparisonBasis([estimate(6),estimate(7)]),'matching');
  for(const field of ['unit','cohort','window','denominator','aggregation','event','timezone','basis']){
    assert.equal(comparisonBasis([estimate(6),{...estimate(7),[field]:'not-the-same'}]),'incomparable',field);
  }
  assert.equal(comparisonBasis([estimate(-2),null]),'missing');
  const explicit=scopeComparison(scope,['left','right'],[record('left',scope,{effort:estimate(0)}),record('right',scope,{effort:estimate(-4)})],
    [source('known')],allowed());
  assert.equal(explicit.candidates[0].effort.lower,0);
  assert.equal(explicit.candidates[1].effort,null);
});

test('same-named products, foreign revisions, stale grants and denied source metadata do not share a comparison',()=>{
  const other={...scope,product:'b'};
  const rows=[record('left',scope,{tradeoffs:[{text:'Secret assumption',sources:['denied']}]}),
    record('right'),record('left',other,{title:'Foreign title'})];
  const view=scopeComparison(scope,['left','right'],rows,[source('known'),source('denied',scope,'Private label'),
    source('foreign',other,'Foreign label'),source('unused',scope,'Unused metadata')],allowed());
  assert.ok(view);
  assert.doesNotMatch(comparisonBrief(view),/Secret|Private|Foreign|Unused|denied/);
  assert.equal(scopeComparison(scope,['left','left'],rows,[source('known')],allowed()),null);
  assert.equal(scopeComparison({...scope,snapshot:'r2'},['left','right'],rows,[source('known')],allowed()),null);
  assert.equal(scopeComparison(scope,['left','right'],rows,[source('known')],{...allowed(),canReadCandidate:item=>item.id==='left'}),null);
});

test('reconsideration requires a scoped observed threshold crossing, not a newer date, estimate or straddling interval',()=>{
  const newer={...scope,snapshot:'r2',knownAt:'2026-12-19T00:00:00Z'};
  const trigger={metric:'Requests',source:'threshold',context,threshold:12,direction:'at-least'};
  const old=record('left',scope,{impact:estimate(8),trigger});
  const latest=record('left',newer,{impact:estimate(14,'new'),trigger});
  const refs=new Map([['threshold',source('threshold',newer)],['new',source('new',newer)],['known',source('known',newer)]]);
  assert.equal(crossedTrigger(old,latest,refs),true);
  assert.equal(crossedTrigger(old,{...latest,impact:{...latest.impact,lower:9}},refs),false);
  assert.equal(crossedTrigger(old,{...latest,impact:{...latest.impact,basis:'estimate'}},refs),false);
  assert.equal(crossedTrigger(old,{...latest,scope:{...newer,product:'other'}},refs),false);
  assert.equal(crossedTrigger(old,{...latest,scope:{...newer,knownAt:'2026-12-16T00:00:00Z'}},refs),false);
  assert.equal(crossedTrigger(old,latest,new Map()),false);
  refs.delete('known');
  assert.equal(crossedTrigger(old,latest,refs),false);
});

test('brief order and numbered references are deterministic; irrelevant metadata is excluded',()=>{
  const rows=[record('left',scope,{goal:{text:'Goal',sources:['z','a']}}), record('right')];
  const sources=[source('known'),source('a'),source('z')];
  const project=entries=>scopeComparison(scope,['right','left'],rows,entries,allowed());
  const text=comparisonBrief(project(sources));
  assert.equal(text,comparisonBrief(project([...sources].reverse())));
  assert.match(text,/Goal fit: Goal \[3\] \[1\]/);
  assert.match(text,/Exact sources\n\[1\] a · a\n\[2\] known · known\n\[3\] z · z/);
});
