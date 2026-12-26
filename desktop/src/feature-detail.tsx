import React,{useEffect,useId,useRef,useState,type ReactNode} from 'react';
import {baselineKey,type Baseline,type FeatureRow,type FeatureView,type Kind} from './feature-detail-model';

type Props={view:FeatureView|null; readExact:(ref:string)=>ReactNode; prepareWhatIf:(basis:Baseline)=>void; onBack:()=>void; objectReader?:ReactNode; sourceLabel?:(row:FeatureRow,index:number)=>string;backLabel?:string; reportEmpty?:string};
export function FeatureDetail({view,objectReader,onBack,...props}:Props) {
  if(!view)return <section aria-label="Feature unavailable"><p>This feature is unavailable in the current scope.</p>
    <button type="button" onClick={onBack}>Back</button>{objectReader}</section>;
  return <FeatureViewBody key={baselineKey(view.baseline)} view={view} onBack={onBack} {...props}/>;
}
function FeatureViewBody({view,readExact,prepareWhatIf,onBack,sourceLabel,backLabel,reportEmpty}:Omit<Props,'view'|'objectReader'>&{view:FeatureView}) {
  const id=useId(), title=useRef<HTMLHeadingElement>(null), sourceTitle=useRef<HTMLHeadingElement>(null);
  const trigger=useRef<HTMLButtonElement|null>(null), [source,setSource]=useState<string|null>(null);
  const visibleSource=source&&view.rows.some(row=>row.evidence?.includes(source))?source:null;
  useEffect(()=>{title.current?.focus();},[]);
  useEffect(()=>{if(visibleSource)sourceTitle.current?.focus();},[visibleSource]);

  function rows(kind:Kind, empty:string) {
    const found=view.rows.filter(row=>row.kind===kind);
    return found.length?<ul className="feature-record-list" role="list">{found.map((row:FeatureRow)=><li key={JSON.stringify([row.kind,row.id,row.revision])}>
      <h4>{row.cohort}</h4><p>{row.statement}</p>
      {row.window?<p>{row.window}</p>:kind==='report'&&<p>Observation window not recorded.</p>}
      {row.evidence?.length?<ul className="feature-source-list" role="list" aria-label="Exact sources">{row.evidence.map((ref,index)=><li key={ref}><button className="quiet" type="button"
        aria-label={sourceLabel?.(row,index)??`Open original source ${index+1} for ${row.cohort} ${row.revision}`}
        onClick={event=>{trigger.current=event.currentTarget;setSource(ref);}}>Open original source {index+1}</button></li>)}</ul>
        :<p>No accessible source for this record.</p>}
    </li>)}</ul>:<p>{empty}</p>;
  }
  const sections:readonly [Kind,string,string][]=[
    ['behavior','Accepted behavior','No accepted behavior is available in this scope.'],
    ['protection','What must stay true','No protection is available in this scope.'],
    ['report','Reported behavior',reportEmpty??'No comparable observations are available.'],
    ['decision','Linked decisions','No decision is available in this scope.'],
    ['metric','Measurements','No measurement is available for this baseline.'],
    ['effect','Dependencies and effects','The downstream effect is unknown.'],
    ['version','Versions','No earlier version is available in this scope.'],
  ];
  return <section aria-labelledby={id} className="feature-detail">
    <button className="quiet" type="button" onClick={onBack}>{backLabel??'Back'}</button>
    {view.fixture&&<p>Example feature · fictional records</p>}
    <h2 id={id} ref={title} tabIndex={-1}>{view.title}</h2>
    <p>{view.promise??'The feature promise is not recorded in this view.'}</p>
    {view.coverage==='partial'&&<p>Partial view. More records may exist.</p>}
    {view.mayPrepareWhatIf&&<button type="button" onClick={()=>prepareWhatIf(view.baseline)}>Explore a change</button>}
    {sections.map(([kind,label,empty])=>kind==='behavior'||kind==='protection'||kind==='report'
      ? <section key={kind}><h3>{label}</h3>{kind==='report'&&view.rows.some(row=>row.kind===kind)&&<p>Reports are observations. They do not change accepted behavior.</p>}{rows(kind,empty)}</section>
      : <details key={kind}><summary>{label}</summary>{rows(kind,empty)}</details>)}
    {visibleSource&&<section aria-label="Original source"><h3 ref={sourceTitle} tabIndex={-1}>Original source</h3>
      {readExact(visibleSource)}<button type="button" onClick={()=>{setSource(null);requestAnimationFrame(()=>(trigger.current?.isConnected?trigger.current:title.current)?.focus());}}>Back to feature</button></section>}
  </section>;
}
