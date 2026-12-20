import test from 'node:test';
import assert from 'node:assert/strict';
import {comparisonPlan,numericParity,scopedComparison} from '../src/fixed-comparison-model.ts';

const scope={product:'same-name-product-a',decision:'guest',revision:'r7',authority:'approved-v1'};
const other={...scope,product:'same-name-product-b'};
const fact=(id,field,value,refs=['approved#text'])=>({id,field,value,references:refs});
const known=(text)=>({state:'known',text});
const base={amount:0,metric:'Seat charge',unit:'per seat',currency:'USD',interval:'next invoice',population:'New guests'};
const quantity=(q)=>({state:'known',quantity:{...base,...q}});
const budget=fact('baseline-price','baseline',quantity({}));
const option=fact('option-price','option',quantity({amount:12,currency:'EUR',interval:'annual',population:'Enterprise'}));
const cards=[
  {scope,id:'guest',label:'Fictional guest',facts:[budget,option,
    fact('actor','actor',known('New guest')),
    fact('step','step',known('Open review')),
    fact('goal','goal',known('Reduce review friction')),
    fact('effort','effort',{state:'unknown',why:'No approved estimate'},[])],exclusion:null},
  {scope,id:'enterprise',label:'Fictional Enterprise',
    facts:[fact('enterprise-effort','effort',{state:'missing'},[])],
    exclusion:fact('enterprise-excluded','condition',known('Enterprise is deliberately excluded.'))},
];
const guarded={scope,caseId:'guest',fact:fact('no-seat','condition',known('Guest comments never add a paid seat.'))};
const handles=[
  {scope,ref:'approved#text',label:'Approved fixture note'},
  {scope,ref:'denied#text',label:'Denied metadata'},
  {scope:other,ref:'foreign#text',label:'Other project metadata'},
];
const authority={scope,canReadCase:()=>true,canReadSource:record=>record.ref!=='denied#text',canReadProtection:()=>true};
const fixture=()=>scopedComparison(scope,cards,[guarded],handles,authority);
const flatten=plan=>plan.cases.map(row=>[row.id,row.exclusion?.id,row.facts.map(item=>[item.id,item.value,item.references])]);

test('default per task emphasizes familiar fields yet every scoped fact, number, exclusion and protection remains identical',()=>{
  const view=fixture();
  const fallback=comparisonPlan(view,undefined);
  assert.equal(fallback.layout,'fixed');
  for(const [task,first] of Object.entries({pricing:'population',permissions:'actor',journey:'step',opportunity:'goal'})){
    const plan=comparisonPlan(view,task);
    assert.equal(plan.layout,task);
    assert.equal(plan.columns[0],first);
    assert.ok(plan.rationale.length>30);
    assert.deepEqual(flatten(plan),flatten(fallback));
    assert.equal(plan.cases,fallback.cases);
    assert.equal(plan.protections,fallback.protections);
    assert.deepEqual([...plan.sources.keys()],['approved#text']);
    assert.ok(plan.columns.includes('effort'));
  }
  assert.equal(comparisonPlan(view,'pricing','fixed').layout,'fixed');
  assert.equal(comparisonPlan(view,'pricing','journey',false).layout,'fixed');
  assert.equal(comparisonPlan(view,'unknown-untrusted-layout').layout,'fixed');
});
test('unknown, missing and explicit zero differ; different units, populations and intervals never become comparable',()=>{
  const view=fixture(), accepted=view.cases[0].facts[0];
  assert.equal(accepted.value.quantity.amount,0);
  const fields=view.cases.map(row=>row.facts.find(f=>f.field==='effort').value);
  assert.deepEqual(fields.map(value=>value.state),['unknown','missing']);
  assert.equal(numericParity(quantity({}),quantity({amount:10})),'matching');
  for(const different of [{currency:'EUR'},{interval:'annual'},{population:'Enterprise'},{unit:'per account'},{metric:'Fee'}])
    assert.equal(numericParity(quantity({}),quantity(different)),'incomparable');
  assert.equal(numericParity(quantity({}),{state:'unknown',why:'Missing observations'}),'unknown');
  assert.equal(numericParity(quantity({}),{state:'missing'}),'missing');
  assert.equal(numericParity(quantity({}),known('No charge mentioned')),'not-numeric');
});
test('deny crossed scope and suppress private metadata; unavailable protection/exclusion blocks the view',()=>{
  const foreign={...cards[0],scope:other,label:'Foreign workspace title'};
  const privateFact=fact('private-goal','condition',known('Sensitive statement'),['denied#text','foreign#text']);
  const safe={...cards[0],facts:[...cards[0].facts,privateFact]};
  const view=scopedComparison(scope,[foreign,safe,cards[1]],[guarded],handles,authority);
  assert.ok(view);
  assert.equal(view.cases[0].facts.at(-1).value.state,'missing');
  assert.doesNotMatch(JSON.stringify(flatten(comparisonPlan(view,'permissions'))),/Sensitive|foreign#text|denied#text/);
  assert.equal(scopedComparison(scope,cards,[guarded],handles,{...authority,scope:other}),null);
  const unsupported={...guarded,fact:fact('moved','condition',known('Private guard text'),['denied#text'])};
  assert.equal(scopedComparison(scope,cards,[unsupported],handles,authority),null);
  const unknown={...cards[1],exclusion:fact('alleged','condition',{state:'unknown',why:'Scope not established'})};
  assert.equal(scopedComparison(scope,[cards[0],unknown],[guarded],handles,authority),null);
});
test('duplicate case, fact or source identities cannot choose an arbitrary comparison row',()=>{
  assert.equal(scopedComparison(scope,[cards[0],cards[0]],[guarded],handles,authority),null);
  assert.equal(scopedComparison(scope,[{...cards[0],facts:[budget,budget]}],[guarded],handles,authority),null);
  assert.equal(scopedComparison(scope,cards,[guarded],[...handles,{...handles[0],label:'An unrelated caption'}],authority),null);
});
