export type ComparisonTask='pricing'|'permissions'|'journey'|'opportunity';
export type MatrixLayout=ComparisonTask|'fixed';
export type ComparisonScope=Readonly<{product:string;decision:string;revision:string;authority:string}>;
export type ExactRef=Readonly<{scope:ComparisonScope;ref:string;label:string}>;
export type FactField='baseline'|'option'|'population'|'actor'|'condition'|'step'|'goal'|'effort';
export type Quantity=Readonly<{amount:number;metric:string;unit:string;currency:string|null;interval:string;population:string}>;
export type FactValue=Readonly<
  |{state:'known';text:string}
  |{state:'known';quantity:Quantity}
  |{state:'missing'}
  |{state:'unknown';why:string}
>;
export type Fact=Readonly<{id:string;field:FactField;value:FactValue;references:readonly string[]}>;
export type ComparedCase=Readonly<{scope:ComparisonScope;id:string;label:string;exclusion:Fact|null;facts:readonly Fact[]}>;
export type ProtectedEffect=Readonly<{scope:ComparisonScope;caseId:string;fact:Fact}>;
export type ComparisonView=Readonly<{
  scope:ComparisonScope;cases:readonly ComparedCase[];protections:readonly ProtectedEffect[];
  sources:ReadonlyMap<string,ExactRef>;
}>;
export type MatrixPlan=Readonly<{
  layout:MatrixLayout;rationale:string;columns:readonly FactField[];
  cases:readonly ComparedCase[];protections:readonly ProtectedEffect[];sources:ReadonlyMap<string,ExactRef>;
}>;
const fields:readonly FactField[]=['baseline','option','population','actor','condition','step','goal','effort'];
export const matrixLabels={fixed:'Fixed behavior comparison',pricing:'Pricing matrix',permissions:'Permissions matrix',
  journey:'Journey matrix',opportunity:'Opportunity matrix'} as const;
export const comparisonScopeKey=(scope:ComparisonScope)=>JSON.stringify([scope.product,scope.decision,scope.revision,scope.authority]);
export const comparisonFieldLabels:Readonly<Record<FactField,string>>={
  baseline:'Current',option:'Alternative',population:'Affected population',actor:'Actor',condition:'Eligibility / rule',
  step:'Journey step',goal:'Goal fit',effort:'Effort',
};
const emphasis:Readonly<Record<MatrixLayout,readonly FactField[]>>={
  fixed:['baseline','option','actor','condition','population','step','goal','effort'],
  pricing:['population','condition','baseline','option','effort','actor','step','goal'],
  permissions:['actor','condition','population','baseline','option','step','goal','effort'],
  journey:['step','actor','condition','baseline','option','population','goal','effort'],
  opportunity:['goal','population','baseline','option','effort','actor','condition','step'],
};
const explanations:Readonly<Record<MatrixLayout,string>>={
  fixed:'Default when the task is unclear, or when you want the same before-and-after order every time.',
  pricing:'Puts billing population and eligibility first. Currency and interval stay attached to each amount.',
  permissions:'Puts the actor and eligibility rule next to the current and proposed behavior.',
  journey:'Puts the step and actor first so you can see where the behavior changes.',
  opportunity:'Puts the goal, affected population and effort in view without ranking the alternatives.',
};
const matchScope=(left:ComparisonScope,right:ComparisonScope)=>comparisonScopeKey(left)===comparisonScopeKey(right);
const validText=(text:unknown,limit:number)=>typeof text==='string'&&text.trim().length>0&&text.length<=limit;
const validAmount=(amount:Quantity)=>Number.isFinite(amount.amount)&&validText(amount.unit,70)&&validText(amount.metric,100)
  &&validText(amount.interval,100)&&validText(amount.population,100)
  && (amount.currency===null || /^[A-Z]{3}$/.test(amount.currency));
const exactId=(text:unknown)=>typeof text==='string'&&/^[\w.:-]{1,128}$/u.test(text);
const exactRef=(text:unknown)=>typeof text==='string'&&/^[A-Za-z0-9:_-]{1,128}#text$/.test(text);

function readValue(value:FactValue):FactValue|null {
  if(value.state==='missing')return {state:'missing'};
  if(value.state==='unknown')return validText(value.why,1200)?{state:'unknown',why:value.why}:null;
  if(value.state!=='known')return null;
  if('text' in value)return validText(value.text,1200)?{state:'known',text:value.text}:null;
  return value.quantity&&validAmount(value.quantity)?{state:'known',quantity:{...value.quantity}}:null;
}

/** The owner adapter supplies the current grant and exact, pre-approved scopes.
 * This view never promotes an observation or manufactures a missing quantity.
 */
export function scopedComparison(scope:ComparisonScope, rows:readonly ComparedCase[], protections:readonly ProtectedEffect[],
  sources:readonly ExactRef[], authority:{scope:ComparisonScope;canReadCase:(item:ComparedCase)=>boolean;
    canReadSource:(item:ExactRef)=>boolean;canReadProtection:(item:ProtectedEffect)=>boolean}):ComparisonView|null {
  if(!matchScope(scope,authority.scope)||!rows.length||rows.length>64||protections.length>32||sources.length>256)return null;
  const permitted=new Map<string,ExactRef>();
  for(const source of sources)if(matchScope(scope,source.scope)&&authority.canReadSource(source)
    &&exactRef(source.ref)&&validText(source.label,160)){
    if(permitted.has(source.ref)&&permitted.get(source.ref)?.label!==source.label)return null;
    permitted.set(source.ref,source);
  }
  const used=new Set<string>();
  const claimed=new Set<string>();
  const redacted=(fact:Fact,mandatory=false):Fact|null=>{
    if(!exactId(fact.id)||!fields.includes(fact.field)||!Array.isArray(fact.references)||fact.references.length>32
      ||fact.references.some(ref=>!exactRef(ref)))return null;
    const value=readValue(fact.value);
    if(!value)return null;
    const references=[...new Set(fact.references.filter(ref=>permitted.has(ref)))];
    if(mandatory&&((value.state==='known'&&!references.length)||references.length!==new Set(fact.references).size))return null;
    if(fact.references.length&&!references.length)return {id:fact.id,field:fact.field,value:{state:'missing'},references:[]};
    references.forEach(ref=>used.add(ref));
    return {id:fact.id,field:fact.field,value,references};
  };
  const distinct=new Set<string>(),cases:ComparedCase[]=[];
  for(const row of rows){
    if(!matchScope(scope,row.scope)||!authority.canReadCase(row))continue;
    if(!exactId(row.id)||distinct.has(row.id)||!validText(row.label,180)||row.facts.length>fields.length)return null;
    distinct.add(row.id);
    const seen=new Set<FactField>(),facts:Fact[]=[];
    for(const fact of row.facts){
      const part=redacted(fact);
      if(!part||seen.has(part.field)||claimed.has(part.id))return null;
      claimed.add(part.id);seen.add(part.field);facts.push(part);
    }
    const exclusion=row.exclusion?redacted(row.exclusion,true):null;
    if(row.exclusion&&(!exclusion||exclusion.value.state!=='known'))return null;
    if(exclusion){
      if(claimed.has(exclusion.id))return null;
      claimed.add(exclusion.id);
    }
    cases.push({scope,id:row.id,label:row.label,exclusion,facts});
  }
  if(!cases.length)return null;
  const safe:ProtectedEffect[]=[];
  for(const item of protections){
    if(!matchScope(scope,item.scope))continue;
    if(!distinct.has(item.caseId)||!authority.canReadProtection(item))return null;
    const proof=redacted(item.fact,true);
    if(!proof||claimed.has(proof.id)||proof.value.state!=='known')return null;
    claimed.add(proof.id);
    safe.push({caseId:item.caseId,scope,fact:proof});
  }
  if(!safe.length)return null;
  return {scope,cases,protections:safe,sources:new Map([...permitted].filter(([ref])=>used.has(ref)))};
}

function meaningful(task:ComparisonTask,view:ComparisonView){
  return view.cases.some(row=>row.facts.some(fact=>fact.value.state==='known'&&(
    task==='pricing'?('quantity' in fact.value&&fact.value.quantity.currency!==null):
    task==='permissions'?fact.field==='actor'||fact.field==='condition':
    task==='journey'?fact.field==='step':fact.field==='goal'||fact.field==='effort')));
}
export function comparisonPlan(view:ComparisonView,task:ComparisonTask|undefined,layout?:MatrixLayout,enableTasks=true):MatrixPlan{
  const choice=enableTasks?(layout??task??'fixed'):'fixed';
  const effective:MatrixLayout=choice==='fixed'||(Object.hasOwn(emphasis,choice)&&meaningful(choice,view))?choice:'fixed';
  const visible=new Set<FactField>(['baseline','option',...view.cases.flatMap(row=>row.facts.map(fact=>fact.field))]);
  if(effective==='opportunity')visible.add('effort');
  if(effective==='permissions'){visible.add('actor');visible.add('condition');}
  if(effective==='journey')visible.add('step');
  if(effective==='pricing'){visible.add('population');visible.add('condition');}
  return {layout:effective,rationale:explanations[effective],columns:emphasis[effective].filter(field=>visible.has(field)),
    cases:view.cases,protections:view.protections,sources:view.sources};
}

export function numericParity(left:FactValue|undefined,right:FactValue|undefined) {
  if(!left||!right||left.state==='missing'||right.state==='missing')return 'missing';
  if(left.state==='unknown'||right.state==='unknown')return 'unknown';
  if(!('quantity' in left)||!('quantity' in right))return 'not-numeric';
  const {quantity:a}=left,{quantity:b}=right;
  return a.metric===b.metric&&a.currency===b.currency&&a.interval===b.interval&&a.population===b.population&&a.unit===b.unit
    ?'matching':'incomparable';
}
