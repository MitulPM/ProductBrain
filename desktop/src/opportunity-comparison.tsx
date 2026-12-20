import React,{useLayoutEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import { comparisonBasis,comparisonBrief,crossedTrigger,estimateText,opportunityScopeKey,triggerText,
  type Candidate,type CitedText,type CompareScope,type ScopedComparison,type Source } from './opportunity-comparison-model';
import './opportunity-comparison.css';

export function OpportunityComparison({scope,view,previous,openSource,onBack,fixture}:{
  scope:CompareScope;view:ScopedComparison|null;previous?:ScopedComparison;
  openSource?:(source:Source)=>void;onBack:()=>void;fixture?:boolean;
}){
  if(!view||opportunityScopeKey(view.scope)!==opportunityScopeKey(scope))return <section aria-label="Comparison unavailable">
    <p role="status">These opportunities aren’t available in the current product scope.</p>
    <button type="button" className="quiet" onClick={onBack}>Back to Product</button>
  </section>;
  const key=JSON.stringify([opportunityScopeKey(scope),...view.candidates.map(row=>[row.id,row.revision])]);
  return <ComparisonBody key={key} view={view} previous={previous} openSource={openSource} onBack={onBack} fixture={fixture} />;
}

function ComparisonBody({view,previous,openSource,onBack,fixture}:{
  view:ScopedComparison;previous?:ScopedComparison;openSource?:(source:Source)=>void;onBack:()=>void;fixture?:boolean;
}){
  const [brief,setBrief]=useState(false);
  const [reopened,setReopened]=useState(false);
  const heading=useRef<HTMLHeadingElement>(null),briefField=useRef<HTMLTextAreaElement>(null);
  const briefToggle=useRef<HTMLButtonElement>(null), nextQuestion=useRef<HTMLTableCellElement>(null);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useLayoutEffect(()=>{if(brief)briefField.current?.focus();},[brief]);
  const closeBrief=()=>{
    setBrief(false);requestAnimationFrame(()=>briefToggle.current?.focus());
  };
  const changing=useMemo(()=>view.candidates.filter(row=>{
    const prior=previous?.candidates.find(record=>record.id===row.id);
    return !!prior&&crossedTrigger(prior,row,view.sources);
  }),[view,previous]);
  const affected=useMemo(()=>new Set(changing.map(row=>row.id)),[changing]);

  function refs(values:readonly string[]){
    const authorized=values.flatMap(ref=>{const source=view.sources.get(ref);return source?[source]:[];});
    if(!authorized.length)return null;
    return <ul className="pb-opportunity-refs" aria-label="Exact sources">{authorized.map(item=><li key={item.ref}>
      {openSource?<button type="button" className="quiet" title={item.ref}
        onClick={()=>openSource(item)}>{item.label}</button>:<span><strong>{item.label}</strong> <code>{item.ref}</code></span>}
    </li>)}</ul>;
  }
  function claim(value:CitedText|null,missing:string):ReactNode {
    return value?.text?<><p>{value.text}</p>{value.sources.length?refs(value.sources):<small>Source not recorded.</small>}</>:<p className="pb-opportunity-muted">{missing}</p>;
  }
  function claims(values:readonly CitedText[],missing:string){
    return values.length?<ul className="pb-opportunity-notes">{values.map((item,i)=><li key={i}>{claim(item,missing)}</li>)}</ul>
      :<p className="pb-opportunity-muted">{missing}</p>;
  }
  function estimate(row:Candidate,field:'impact'|'effort'){
    const value=row[field];
    return value?<><p className="pb-opportunity-estimate">{estimateText(value)}</p>{refs([value.source])}</>
      :<p className="pb-opportunity-muted">{field==='effort'?'Effort not estimated.':'No comparable impact estimate recorded.'}</p>;
  }
  const impact=comparisonBasis(view.candidates.map(row=>row.impact));
  const effort=comparisonBasis(view.candidates.map(row=>row.effort));
  const basisNote=(status:ReturnType<typeof comparisonBasis>, field:string)=> status==='missing'
    ? field==='effort'?'Missing effort is unknown, not zero.':'Some inputs are missing.'
    : status==='incomparable'?'Shown separately. Units, cohort, timeframe or basis do not match.':'Reported inputs use the same basis.';
  const rows:{id:string;label:string;note?:string;render:(row:Candidate)=>ReactNode}[]=[
    {id:'problem',label:'Problem',render:row=>claim(row.problem,'Problem not recorded.')},
    {id:'goal',label:'Goal fit',render:row=>claim(row.goal,'No goal link established.')},
    {id:'cohorts',label:'Affected cohorts',render:row=>claims(row.cohorts,'No affected cohort established.')},
    {id:'impact',label:'Impact',note:basisNote(impact,'impact'),render:row=>estimate(row,'impact')},
    {id:'effort',label:'Effort',note:basisNote(effort,'effort'),render:row=>estimate(row,'effort')},
    {id:'alternatives',label:'Alternatives',render:row=>claims(row.alternatives,'No alternative recorded.')},
    {id:'tradeoffs',label:'Tradeoffs',render:row=>claims(row.tradeoffs,'No tradeoff recorded.')},
    {id:'question',label:'What to investigate',render:row=>claim(row.nextQuestion,'No next question recorded.')},
    {id:'trigger',label:'When to reconsider',render:row=><><p>{triggerText(row.trigger)}</p>{row.trigger&&refs([row.trigger.source])}</>},
  ];
  return <section className="pb-opportunity" aria-labelledby="pb-opportunity-heading">
    <header className="pb-opportunity-header">
      <button type="button" className="quiet" onClick={onBack}>Back to Product</button>
      {fixture&&<p className="pb-opportunity-kicker">Fictional workspace · comparison exercise</p>}
      <h2 id="pb-opportunity-heading" ref={heading} tabIndex={-1}>Where should we investigate next?</h2>
      <p>Compare the evidence and the open questions. This view doesn’t rank or approve opportunities.</p>
    </header>
    {changing.length>0&&<aside className="pb-opportunity-trigger" aria-label="Reconsideration">
      <p>{reopened?'Reopened for investigation only. No priority changed.':`New evidence crossed a recorded threshold for ${changing.map(row=>row.title).join(', ')}.`}</p>
      {!reopened&&<button className="quiet" type="button" onClick={()=>{
        setReopened(true);requestAnimationFrame(()=>nextQuestion.current?.focus());
      }}>Reopen comparison</button>}
    </aside>}
    <div className="pb-opportunity-grid-wrap">
      <table role="table" className="pb-opportunity-grid" aria-label="Opportunity comparison">
        <thead role="rowgroup"><tr role="row"><th scope="col">What we know</th>
          {view.candidates.map((candidate,i)=><th scope="col" key={candidate.id} id={'pb-opp-'+i}>
            <span>{candidate.title}</span><small>Revision {candidate.revision}</small>
          </th>)}</tr></thead>
        <tbody role="rowgroup">{rows.map(row=><tr role="row" key={row.id}>
          <th id={'pb-opp-row-'+row.id} scope="row" tabIndex={row.id==='question'?-1:undefined}
            ref={row.id==='question'?nextQuestion:undefined}>{row.label}{row.note&&<small>{row.note}</small>}</th>
          {view.candidates.map((candidate,i)=><td role="cell" key={candidate.id}
            headers={`pb-opp-${i} pb-opp-row-${row.id}`} data-reconsider={reopened&&affected.has(candidate.id)&&row.id==='question'||undefined}>
            <span aria-hidden="true" className="pb-opportunity-paired-name">{candidate.title}</span>{row.render(candidate)}
          </td>)}
        </tr>)}</tbody>
      </table>
    </div>
    <div className="pb-opportunity-brief">
      <button type="button" className="quiet" ref={briefToggle} aria-expanded={brief}
        aria-controls={brief?'pb-opportunity-brief':undefined}
        onClick={()=>setBrief(old=>!old)}>{brief?'Hide cited brief':'Preview cited brief'}</button>
      {brief&&<div id="pb-opportunity-brief" onKeyDown={event=>{
        if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeBrief();}
      }}>
        <label>Working brief <textarea ref={briefField} aria-label="Working brief" readOnly rows={14} value={comparisonBrief(view)} /></label>
        <p>Nothing was saved, sent or approved.</p><button type="button" className="quiet" onClick={closeBrief}>Close preview</button>
      </div>}
    </div>
  </section>;
}
