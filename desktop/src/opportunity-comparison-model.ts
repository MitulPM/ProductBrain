export type CompareScope=Readonly<{product:string;authority:string;snapshot:string;knownAt:string;effectiveAt:string}>;
export type CitedText=Readonly<{text:string; sources:readonly string[]}>;
export type Estimate=Readonly<{
  metric:string; unit:string; cohort:string; window:string; denominator:string; aggregation:string; event:string; timezone:string;
  basis:'estimate'|'observed'; lower:number; upper:number; source:string;
}>;
export type Trigger=Readonly<{metric:string;context:Pick<Estimate,'unit'|'cohort'|'window'|'denominator'|'aggregation'|'event'|'timezone'>;
  direction:'at-least'|'at-most'; threshold:number; source:string}>;
export type Candidate=Readonly<{
  scope:CompareScope;id:string;revision:string;title:string; problem:CitedText;
  cohorts:readonly CitedText[]; goal:CitedText|null; alternatives:readonly CitedText[];
  tradeoffs:readonly CitedText[]; nextQuestion:CitedText|null; impact:Estimate|null; effort:Estimate|null; trigger:Trigger|null;
}>;
export type Source=Readonly<{ref:string;label:string; scope:CompareScope}>;
export type ScopedComparison=Readonly<{
  scope:CompareScope; candidates:readonly Candidate[]; sources:ReadonlyMap<string,Source>;
}>;
export type Authority=Readonly<{scope:CompareScope; canReadCandidate:(candidate:Candidate)=>boolean; canReadSource:(source:Source)=>boolean}>;

export const opportunityScopeKey=(s:CompareScope)=>JSON.stringify([s.product,s.authority,s.snapshot,s.knownAt,s.effectiveAt]);
const context=(v:Pick<Estimate,'unit'|'cohort'|'window'|'denominator'|'aggregation'|'event'|'timezone'>)=>
  [v.unit,v.cohort,v.window,v.denominator,v.aggregation,v.event,v.timezone];
const match=(a:string[],b:string[])=>a.length===b.length&&a.every((value,i)=>value&&value===b[i]);
const valid=(value:Estimate)=>Number.isFinite(value.lower)&&Number.isFinite(value.upper)&&value.lower<=value.upper
  && context(value).every(Boolean)&&!!value.metric;

export function scopeComparison(scope:CompareScope, ids:readonly string[], candidates:readonly Candidate[],
  sources:readonly Source[], authority:Authority):ScopedComparison|null {
  const key=opportunityScopeKey(scope);
  if(key!==opportunityScopeKey(authority.scope)||ids.length<2||ids.length>10||new Set(ids).size!==ids.length
    ||ids.some(id=>!id))return null;
  const byId=new Map<string,Candidate>();
  // No titles, source labels or counts observed until the scope and grant match.
  for(const record of candidates){
    if(opportunityScopeKey(record.scope)!==key||!ids.includes(record.id)||!authority.canReadCandidate(record))continue;
    if(byId.has(record.id))return null;
    byId.set(record.id,record);
  }
  if(byId.size!==ids.length)return null;
  const permitted=new Map<string,Source>();
  for(const source of sources){
    if(opportunityScopeKey(source.scope)===key&&authority.canReadSource(source)&&source.ref)
      permitted.set(source.ref,source);
  }
  function text(claim:CitedText):CitedText {
    const refs=[...new Set(claim.sources.filter(ref=>permitted.has(ref)))];
    // No metadata from a restricted-only claim is released. A claim
    // explicitly supplied without sources remains visible as an open question.
    return {text:claim.sources.length&&!refs.length?'':claim.text,sources:refs};
  }
  const records=ids.map(id=>{
    const row=byId.get(id)!;
    const estimate=(value:Estimate|null)=>value&&permitted.has(value.source)&&valid(value)?value:null;
    const group=(entries:readonly CitedText[])=>entries.map(text).filter(item=>!!item.text);
    return {...row,problem:text(row.problem),goal:row.goal?text(row.goal):null,cohorts:group(row.cohorts),
      alternatives:group(row.alternatives),tradeoffs:group(row.tradeoffs),nextQuestion:row.nextQuestion?text(row.nextQuestion):null,
      impact:estimate(row.impact),effort:row.effort&&row.effort.lower>=0?estimate(row.effort):null,
      trigger:row.trigger&&permitted.has(row.trigger.source)&&Number.isFinite(row.trigger.threshold)
        &&!!row.trigger.metric&&context(row.trigger.context).every(Boolean)?row.trigger:null};
  });
  const refs=new Set<string>();
  for(const row of records){
    for(const claim of [row.problem,row.goal,row.nextQuestion,...row.cohorts,...row.alternatives,...row.tradeoffs]){
      claim?.sources.forEach(ref=>refs.add(ref));
    }
    [row.effort,row.impact,row.trigger].forEach(value=>{if(value)refs.add(value.source);});
  }
  return {scope,candidates:records,sources:new Map([...permitted].filter(([ref])=>refs.has(ref)))};
}

export function comparisonBasis(values:readonly (Estimate|null)[]) {
  if(values.length<2||values.some(value=>!value||!valid(value)))return 'missing' as const;
  const [first,...rest]=values as readonly Estimate[];
  return rest.every(value=>value.metric===first.metric&&value.basis===first.basis&&match(context(value),context(first)))
    ? 'matching' as const : 'incomparable' as const;
}

export function estimateText(value:Estimate|null,missing='Not estimated') {
  if(!value)return missing;
  return `${value.lower}${value.upper===value.lower?'':'–'+value.upper} ${value.unit} · ${value.cohort} · ${value.window} (${value.basis==='estimate'?'estimate':'observed'})`;
}
export function triggerText(trigger:Trigger|null) {
  return trigger?`Reconsider if ${trigger.metric} is ${trigger.direction==='at-least'?'at least':'at most'} ${trigger.threshold} ${trigger.context.unit} for ${trigger.context.cohort} in ${trigger.context.window}.`
    :'No reconsideration condition recorded.';
}

export function crossedTrigger(previous:Candidate,next:Candidate,currentSources:ReadonlyMap<string,Source>):boolean {
  const trigger=previous.trigger, afterTrigger=next.trigger, first=previous.impact, second=next.impact;
  if(previous.id!==next.id||previous.scope.product!==next.scope.product||previous.scope.authority!==next.scope.authority
    ||previous.scope.effectiveAt!==next.scope.effectiveAt||previous.scope.snapshot===next.scope.snapshot
    ||!Number.isFinite(Date.parse(previous.scope.knownAt))||!Number.isFinite(Date.parse(next.scope.knownAt))
    ||Date.parse(next.scope.knownAt)<Date.parse(previous.scope.knownAt)
    ||!trigger||!afterTrigger||!first||!second||first.basis!=='observed'||second.basis!=='observed'
    ||first.metric!==trigger.metric||second.metric!==trigger.metric||afterTrigger.metric!==trigger.metric
    ||afterTrigger.threshold!==trigger.threshold||afterTrigger.direction!==trigger.direction
    ||!match(context(first),context(trigger.context))||!match(context(second),context(trigger.context))
    ||!match(context(afterTrigger.context),context(trigger.context))
    ||!currentSources.has(first.source)||!currentSources.has(second.source)||!currentSources.has(afterTrigger.source))return false;
  // Reopen only when the entire interval moves from below to above the
  // threshold (or vice versa). An interval straddling it stays uncertain.
  return trigger.direction==='at-least'
    ? first.upper<trigger.threshold&&second.lower>=trigger.threshold
    : first.lower>trigger.threshold&&second.upper<=trigger.threshold;
}

export function comparisonBrief(view:ScopedComparison):string {
  const refs=[...view.sources.keys()].sort();
  const cite=(ids:readonly string[])=>ids.filter(ref=>view.sources.has(ref)).map(ref=>'['+(refs.indexOf(ref)+1)+']').join(' ');
  const excerpt=(claim:CitedText|null,missing:string)=>{
    if(!claim?.text)return missing;
    const marked=cite(claim.sources);
    return claim.text+(marked?' '+marked:' (source not recorded)');
  };
  const notes=(values:readonly CitedText[],missing:string)=>values.length?values.map(value=>excerpt(value,missing)).join(' / '):missing;
  const estimate=(value:Estimate|null,missing:string)=>value?estimateText(value)+' '+cite([value.source]):missing;
  const headlines=[
    'Opportunity comparison – working brief', 'No priority was assigned or approved.',
    'Impact: '+comparisonBasis(view.candidates.map(row=>row.impact))+'; effort: '+comparisonBasis(view.candidates.map(row=>row.effort))+'.',
    '',
  ];
  const rows=view.candidates.flatMap(item=>[
    item.title+' · revision '+item.revision,
    'Problem: '+excerpt(item.problem,'Not recorded.'),
    'Goal fit: '+excerpt(item.goal,'Not established.'),
    'Affected cohorts: '+notes(item.cohorts,'Not established.'),
    'Impact: '+estimate(item.impact,'Not estimated.'),
    'Effort: '+estimate(item.effort,'Not estimated; do not assume zero.'),
    'Alternatives: '+notes(item.alternatives,'Not recorded.'),
    'Tradeoffs: '+notes(item.tradeoffs,'Not recorded.'),
    'Next question: '+excerpt(item.nextQuestion,'Not recorded.'),
    triggerText(item.trigger)+(item.trigger?' '+cite([item.trigger.source]):''), '',
  ]);
  return [...headlines,...rows,...(refs.length?['Exact sources',...refs.map((ref,i)=>'['+(i+1)+'] '+view.sources.get(ref)!.label+' · '+ref)]:[])].join('\n');
}
