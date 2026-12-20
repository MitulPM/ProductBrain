import test from 'node:test';
import assert from 'node:assert/strict';
import { candidates, plan } from '../src/adaptive-catalog.ts';

const scope = {workspace:'w',product:'p',revision:'r4',authority:'epoch1',role:'reviewer'};
const frame = {
  scope, caseLabel:'Earlier invitations',
  qualifier:'Only eligible new guests may comment.', protections:['Paid editors retain access.','Comments add no paid seat.'],
  blockers:['Earlier invitations remain unresolved.'],citations:['owner-policy-r4#text'],
};
const scenario = (root, active=scope, additional={}) => JSON.stringify({schema:1,scope:active,root,...additional});
const leaf = (view, handle='h1') => ({kind:'view',view,handle});
const group = (...children) => ({kind:'group',children});
const known = kind => ({text:'Local exact text.',list:['Local observation'],count:2,number:0,currency:'USD',entitlement:'forbidden'}[kind]);
const localValues = view => Object.fromEntries(Object.entries(candidates[view].fields).map(([key,kind])=>[key,known(kind)]));
const state = (entries, extra={}) => {
  let reads=0;
  const map = new Map(entries);
  const context = {enabled:true,qualifiedViews:[...map.values()], scope, frame, allowed:map,
    currentScope:()=>scope, resolve:(asked,handle) => {
      reads++;
      return {scope:asked,handle,view:map.get(handle),values:localValues(map.get(handle))};
    }, ...extra};
  return {context,reads:()=>reads};
};

test('all 20 ZIP05 view candidates have static local-only schemas and retain authored baseline', () => {
  assert.deepEqual(Object.keys(candidates), ['ProductSummary','FeatureSummary','CustomerCase','BehaviorComparison','ImpactMatrix',
    'PermissionMatrix','PricingMatrix','JourneyComparison','OpportunityComparison','EvidenceExcerpt','EvidenceGroup','ContradictionPair',
    'AssumptionSummary','MetricDelta','ExperimentResult','HistoricalComparison','DependencyPath','CoverageSummary','OpenQuestion','VerificationSummary']);
  for (const view of Object.keys(candidates)) {
    const {context,reads}=state([['h1',view]]);
    const proposal=scenario(leaf(view));
    const baseline=plan(proposal,{...context,enabled:false});
    const adaptive=plan(proposal,context);
    assert.equal(adaptive.mode,'adaptive',view);
    assert.equal(baseline.mode,'baseline');
    assert.equal(reads(),1);
    assert.deepEqual(adaptive.frame,baseline.frame);
    assert.deepEqual(adaptive.frame.protections,['Paid editors retain access.','Comments add no paid seat.']);
    assert.deepEqual(adaptive.content.fields.map(row=>row.label),Object.keys(candidates[view].fields));
    assert(!JSON.stringify(adaptive.content).includes('Comments add no paid seat'));
    assert(!JSON.stringify(adaptive.content).includes('onClick'));
  }
});

test('deterministic hostile descriptions fail closed before a source lookup', () => {
  const {context,reads}=state([['h1','MetricDelta']]);
  const failures = [
    '{', JSON.stringify({schema:2,scope,root:leaf('MetricDelta')}),
    scenario(leaf('MetricDelta'),scope,{approval:true}),
    scenario({...leaf('MetricDelta'),html:'<button>Approve</button>'}),
    scenario({...leaf('MetricDelta'),metric:67}),
    scenario({...leaf('MetricDelta'),intent:'confirm-policy'}),
    scenario({...leaf('MetricDelta'),src:'https://invalid.example/pixel'}),
    scenario(leaf('OpenTrustedApproval')), scenario(leaf('MetricDelta','https://invalid.example/fetch')),
    scenario(leaf('MetricDelta','h2')), scenario(leaf('MetricDelta'),{...scope,product:'foreign'}),
    scenario(leaf('MetricDelta')).replace('"schema":1','"schema":0,"schema":1'),
    scenario(leaf('MetricDelta'))+' ',
    scenario(group(group(group(leaf('MetricDelta'))))),
    scenario(group(leaf('MetricDelta'),leaf('MetricDelta'))),
    'x'.repeat(9000),
  ];
  let seed = 9042;
  for (let i=0;i<300;i++) {
    seed = (Math.imul(seed,1664525) + 1013904223) >>> 0;
    const mutation = 'remote_' + seed;
    failures.push(i % 3 === 0 ? scenario({...leaf('MetricDelta'),[mutation]: i})
      : i % 3 === 1 ? scenario(leaf('MetricDelta'),{...scope,authority:mutation})
      : scenario(group(leaf('MetricDelta'),leaf('MetricDelta',mutation))));
  }
  for (const proposal of failures) {
    const actual = plan(proposal,context);
    assert.equal(actual.mode,'baseline',proposal.slice(0,120));
    assert.deepEqual(actual.frame,frame);
  }
  assert.equal(reads(),0);
});

test('capability, budgets, role and stale revision do not widen access', () => {
  const {context,reads}=state([['h1','OpenQuestion']]);
  assert.equal(plan(scenario(leaf('OpenQuestion')),{...context,enabled:undefined}).reason,'disabled');
  assert.equal(plan(scenario(leaf('OpenQuestion')),{...context,qualifiedViews:[]}).reason,'not-qualified');
  const reader = {...scope,role:'reader'};
  assert.equal(plan(scenario(leaf('OpenQuestion'),reader),{...context,scope:reader,currentScope:()=>reader,
    frame:{...frame,scope:reader}}).reason,'not-qualified');
  const newScope = {...scope,revision:'r5'};
  const newest = {...frame,scope:newScope, qualifier:'Earlier invitation handling is still undecided.'};
  const stale = plan(scenario(leaf('OpenQuestion')),{...context,scope:newScope,frame:newest,currentScope:()=>newScope});
  assert.equal(stale.reason,'wrong-scope');
  assert.deepEqual(stale.frame,newest);
  assert.equal(reads(),0);
  const legal = Array.from({length:13},(_,i)=>['id'+i,'OpenQuestion']);
  const over = state(legal);
  const leaves=legal.map(([id,view])=>leaf(view,id));
  assert.equal(plan(scenario(group(group(...leaves.slice(0,7)),group(...leaves.slice(7)))),over.context).reason,'bad-description');
  assert.equal(over.reads(),0);
});

test('verified local values remain typed; unknown cannot derive a metric or hide unresolved controls', () => {
  const {context}=state([['h1','CoverageSummary']]);
  const raw=scenario(leaf('CoverageSummary'));
  const unknown=plan(raw,{...context,resolve:()=>({scope,handle:'h1',view:'CoverageSummary',values:{checked:1,total:null,missing:['Provider unavailable']}})});
  assert.equal(unknown.mode,'adaptive');
  assert.equal(unknown.content.fields.find(item=>item.label==='total').value,null);
  for (const values of [{checked:40,total:2,missing:[]},{checked:'33',total:90,missing:[]},
                        {checked:1,total:90,missing:[],derivedMetric:'fake'}]) {
    const response=plan(raw,{...context,resolve:()=>({scope,handle:'h1',view:'CoverageSummary',values})});
    assert.equal(response.reason,'unavailable-fact');
    assert.deepEqual(response.frame.blockers,frame.blockers);
  }
  const other=plan(raw,{...context,resolve:()=>({scope:{...scope,product:'foreign'},handle:'h1',
    view:'CoverageSummary',values:{checked:1,total:null,missing:[]}})});
  assert.equal(other.reason,'unavailable-fact');
  let live=scope;
  const denied=plan(raw,{...context,currentScope:()=>live,resolve:()=>{live=null;return {
    scope,handle:'h1',view:'CoverageSummary',values:{checked:1,total:null,missing:[]},
  };}});
  assert.equal(denied.reason,'scope-unavailable');
  assert.equal(denied.frame,null);
  live=scope;
  const failedDuringRevoke=plan(raw,{...context,currentScope:()=>live,resolve:()=>{live=null;return null;}});
  assert.equal(failedDuringRevoke.frame,null);
});
