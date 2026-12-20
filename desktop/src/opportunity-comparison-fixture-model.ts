import {scopeComparison,type Candidate,type CompareScope,type Estimate,type Source} from './opportunity-comparison-model';

const context={unit:'tickets',cohort:'Growth teams',window:'December pilot',denominator:'pilot support requests',
  aggregation:'count',event:'guest invite support request',timezone:'UTC'};
export function opportunityFixtureScope(product:string,updated:boolean):CompareScope{
  return {product,authority:'fixture-only',snapshot:updated?'fixture-b':'fixture-a',
    knownAt:updated?'2026-12-19T18:00:00Z':'2026-12-18T18:00:00Z',effectiveAt:'2026-12-18T18:00:00Z'};
}
const note=(text:string,...sources:string[])=>({text,sources});
export function opportunityFixtureRecords(scope:CompareScope){
  const productA=scope.product==='firline-billing', updated=scope.snapshot==='fixture-b';
  const common={scope,goal:null,cohorts:[],alternatives:[],tradeoffs:[],nextQuestion:null,impact:null,effort:null,trigger:null};
  const initialImpact:Estimate={...context,metric:'Invite support requests',basis:'observed',lower:updated?14:8,upper:updated?14:8,
    source:updated?'fixture-week2#text':'fixture-week1#text'};
  const variants:Candidate[]= productA?[
    {...common,id:'invite',revision:updated?'r2':'r1', title:'Clarify guest invitations',
      problem:note('Teams can’t tell whether a guest invitation will create a paid seat.','fixture-interview#text'),
      goal:note('Reduce avoidable billing questions without removing guest access.','fixture-goal#text'),
      cohorts:[note('Growth teams inviting occasional reviewers.','fixture-week1#text')],
      alternatives:[note('Show the billing effect before an admin sends the invite.','fixture-interview#text')],
      tradeoffs:[note('A warning could slow experienced admins down.'),note('Embargoed pricing assumption','private-pricing#text')],
      nextQuestion:note('Do admins need the warning at invite time, or only when upgrading somebody?','fixture-interview#text'),
      impact:initialImpact,trigger:{context,direction:'at-least',threshold:12,metric:initialImpact.metric,source:'fixture-threshold#text'}},
    {...common,id:'roles',revision:'r1',title:'Simplify role names',
      problem:note('People confuse guest reviewers with billable members.','fixture-role-study#text'),
      goal:note('Make collaboration permissions easier to explain.','fixture-goal#text'),
      cohorts:[note('Enterprise admins onboarding a new team.','fixture-role-study#text')],
      alternatives:[note('Keep role names and explain them on demand.')],
      tradeoffs:[note('New labels may make existing documentation harder to follow.','fixture-role-study#text')],
      nextQuestion:note('Which labels do admins misread when setting up a team?','fixture-role-study#text'),
      impact:{...context,metric:'Role comprehension',unit:'percentage points',cohort:'Enterprise administrators',
        window:'Guided design session',denominator:'session completion answers',aggregation:'rate difference',event:'role label interpreted correctly',
        basis:'estimate',lower:4,upper:9,source:'fixture-role-study#text'}},
  ]:[
    {...common,id:'invite',revision:'r1',title:'Make permission requests easier',
      problem:note('Some administrators miss requests to review access.')},
    {...common,id:'roles',revision:'r1',title:'Clarify workspace ownership',
      problem:note('New teams can’t tell who handles ownership changes.')},
  ];
  const sourcePairs=productA?[
    ['fixture-interview#text','Interview notes'],['fixture-goal#text','Goal note'],['fixture-week1#text','First pilot snapshot'],
    ['fixture-week2#text','Revised pilot snapshot'],['fixture-role-study#text','Role comprehension study'],
    ['fixture-threshold#text','Pilot threshold note'],['private-pricing#text','Restricted pricing draft'],
  ]:[];
  const sources:Source[]=sourcePairs.map(([ref,label])=>({scope,ref,label}));
  return {variants,sources};
}
export function opportunityFixtureView(scope:CompareScope){
  const {variants,sources}=opportunityFixtureRecords(scope);
  return scopeComparison(scope,['invite','roles'],variants,sources,{scope,canReadCandidate:()=>true,
    canReadSource:source=>source.ref!=='private-pricing#text'});
}
