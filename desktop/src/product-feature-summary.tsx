import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ChevronRight} from 'lucide-react';

export type FeatureSelection={feature:string;receipt:string;title:string};
type FeatureRow={feature:string;receipt:string;recorded_title:string;state:'needs_review'|'unknown'}|
 {feature:string;receipt:string;recorded_title:string;state:'current';reviewed_cases:2;case_scopes:string[];
  open_question:'conflicting_reports'|'no_reports';promise:'unknown';measured_outcome:'not_checked'};
type Summary={state:'feature_understanding';product:string;request:string;rows:FeatureRow[];partial:boolean};
export const featureKey=(selection:{feature:string;receipt:string})=>selection.feature+':'+selection.receipt;

export function ProductFeatureSummary({product,returnFeature,onRestored,onOpen}:{product:string;returnFeature?:string;
 onRestored?:()=>void;onOpen:(selection:FeatureSelection)=>void}){
 const id=useId(),heading=useRef<HTMLHeadingElement>(null),buttons=useRef(new Map<string,HTMLButtonElement>());
 const [view,setView]=useState<Summary>(),[loading,setLoading]=useState(true),[attempt,setAttempt]=useState(0);
 useEffect(()=>{
  let active=true;
  setView(undefined);setLoading(true);
  const request=crypto.randomUUID().replaceAll('-','');
  void invoke<Summary>('edit_draft',{operation:'read_overview',value:{scope:'current-feature-understanding',request}})
    .then(result=>{
      if(!active)return;
      if(result?.state==='feature_understanding'&&result.product===product&&result.request===request&&
        Array.isArray(result.rows)&&result.rows.length<=5&&typeof result.partial==='boolean')setView(result);
      setLoading(false);
    }).catch(()=>{if(active)setLoading(false);});
  return ()=>{active=false;};
 },[product,attempt]);
 useLayoutEffect(()=>{
  if(!returnFeature||loading)return;
  (buttons.current.get(returnFeature)??heading.current)?.focus();
  onRestored?.();
 },[returnFeature,loading,view]);
 return <section className="product-feature-summary" aria-labelledby={id}>
  <h3 id={id} tabIndex={-1} ref={heading}>Reviewed features</h3>
  {loading?<p role="status">Checking feature records…</p>:!view?<><p role="status">Feature records could not be checked.</p>
    <button type="button" className="quiet" onClick={()=>setAttempt(a=>a+1)}>Refresh feature list</button></>:
   !view.rows.length?<p>No reviewed feature membership recorded.</p>:<>
    <ul>{view.rows.map(row=>{
     const key=featureKey(row);
     return <li key={key}>
      <button ref={node=>{if(node)buttons.current.set(key,node);else buttons.current.delete(key);}} type="button"
       className="quiet product-feature-summary__link" aria-label={'Open feature: '+row.recorded_title}
       onClick={()=>onOpen({feature:row.feature,receipt:row.receipt,title:row.recorded_title})}>
       <span>{row.recorded_title}</span><ChevronRight size={16} aria-hidden="true"/></button>
      {row.state==='current'?<>
       <p className="product-feature-summary__scopes">{row.case_scopes.map((scope,index)=><span key={index}>{scope}</span>)}</p>
       <p className="product-feature-summary__state">{row.open_question==='no_reports'?'Two reviewed cases · No observational evidence linked.':'Two reviewed cases · Conflicting reports; policy unchanged.'}</p>
      </>:<p className="product-feature-summary__state">{row.state==='needs_review'?'Recorded membership needs review. Current feature wording is withheld.':'Recorded membership could not be verified. Current feature knowledge is unknown.'}</p>}
     </li>;
    })}</ul>
    {view.partial&&<p>Some records may not be listed. Open product features for the catalog.</p>}
   </>}
 </section>;
}
