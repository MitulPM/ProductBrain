import test from 'node:test';
import assert from 'node:assert/strict';
import { projectFeature, fromScopedOverview, exactScopedFeature } from '../src/feature-detail-model.ts';
const baseline={workspace:'local',product:'p1',feature:'comments',revision:'r4',knownAt:'2026-12-20',effectiveAt:'2026-12-19',authority:'epoch4'};
const row=(id,kind,cohort,statement,extras={})=>({kind,id,cohort,statement,revision:'r4',...extras});
const rows=[
  row('old','behavior','General','Guest comments are available.'),
  row('enterprise','behavior','Enterprise','An approved, separate Enterprise limit applies.'),
  row('keep','protection','Paid editors','Existing edit rights remain.'),
  row('report-1','report','Enterprise','A customer reported a blocked comment.',{window:'Dec 17',evidence:['authorized#text','private#text']}),
  row('report-2','report','Enterprise','Another customer reported successful comments.',{window:'Dec 19'}),
  row('private-title','report','Restricted','Unshareable material',{evidence:['private#text']}),
];
const record={baseline,title:'Guest comments',promise:'Retain editor access.',rows,coverage:'complete'};
const authority={baseline,mayReadFeature:true,mayReadRow:x=>x.id!=='private-title',mayReadExactEvidence:x=>x==='authorized#text',mayPrepareWhatIf:true};

test('approved scope and contradictory reports coexist without promotion',()=>{
  const visible=projectFeature(record,authority);
  assert.deepEqual(visible.rows.filter(r=>r.kind==='behavior').map(r=>r.cohort),['General','Enterprise']);
  assert.deepEqual(visible.rows.filter(r=>r.kind==='report').map(r=>r.window),['Dec 17','Dec 19']);
  assert.match(visible.rows.find(r=>r.kind==='protection').statement,/rights remain/);
});
test('old grant or denied feature is unavailable; denied metadata does not survive projection',()=>{
  const visible=projectFeature(record,authority);
  assert.doesNotMatch(JSON.stringify(visible),/private-title|Unshareable|private#text/);
  assert.deepEqual(visible.rows.find(r=>r.id==='report-1').evidence,['authorized#text']);
  assert.equal(projectFeature(record,{...authority,baseline:{...baseline,authority:'rotated'}}),null);
  assert.equal(projectFeature(record,{...authority,mayReadFeature:false}),null);
});
test('authorized cap is marked partial and missing promises stay missing',()=>{
  const expanded={...record,promise:null,rows:Array.from({length:103},(_,i)=>row('report'+i,'report','General','Observation'))};
  const visible=projectFeature(expanded,authority);
  assert.equal(visible.coverage,'partial');assert.equal(visible.rows.length,100);assert.equal(visible.promise,null);
});

test('ordinary overview preserves only explicitly scoped basis and never invents metadata or access',()=>{
  const proof=(text,state,ref='restricted#text')=>({state,text,ref});
  const item={id:'a',revision:'r3',label:'Guest comments',type:'feature',perspectives:{
    intended:{state:'present',evidence:[proof('Accepted text','present'), proof('Disputed policy','conflicting')]},
    observed:{state:'conflicting',evidence:[proof('Yes','present'),proof('No','conflicting'),proof('Private','restricted')]},
    measured:{state:'denied',evidence:[proof('Do not show','present')]},
  }};
  const result=fromScopedOverview(item,'local-id');
  assert.equal(result.baseline.product,'local-id');
  assert.equal(result.baseline.revision,'r3');
  assert.equal(result.promise,null);
  assert.equal(result.coverage,'partial');
  assert.equal(result.mayPrepareWhatIf,false);
  assert.deepEqual(result.rows.map(x=>[x.kind,x.statement]),[['behavior','Accepted text'],['report','Yes'],['report','No']]);
  assert.doesNotMatch(JSON.stringify(result),/Restricted|restricted|Private|Do not show|Disputed policy/);
  assert.equal(fromScopedOverview({...item,type:'requirement'},'local-id'),null);
});

test('exact feature links deduplicate dimension fan-out without mixing distinct revisions',()=>{
  const a={id:'x',revision:'r1',type:'feature',text:'first'};
  const b={...a,revision:'r2',text:'second'};
  assert.deepEqual(exactScopedFeature([a,{...a},b],{id:'x',revision:'r1'}),a);
  assert.equal(exactScopedFeature([a,b],{id:'x'}),null);
  assert.equal(exactScopedFeature([a,{...a,text:'conflict'}],{id:'x',revision:'r1'}),null);
  assert.equal(exactScopedFeature([a],{id:'different',revision:'r1'}),null);
});
