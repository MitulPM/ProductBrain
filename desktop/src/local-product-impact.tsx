import {useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';

type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string;baseline_receipt:string};
type Pin={reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string};
type Boundary={coverage:'recorded'|'none'|'unknown';rows:{text:string}[]};
type Link={receipt:string;direction:'incoming'|'outgoing';case_id:string;name:string;wording:string;source:Pin};
type View={state:'product_impact_basis';scope:Scope;unaffected:'not_established';proposal:{
 status:'outcome_changed'|'outcome_unchanged'|'unknown';reason:string|null};
 protected:Boundary;excluded:Boundary;questions:Boundary;baseline_sources:Pin[];baseline_sources_partial:boolean;
 direct_links:Link[];link_coverage:'unavailable'|'bounded_partial'|'direct_checked'};

const id=(value:unknown)=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value);
function pin(value:Pin){
 return !!value&&id(value.source_id)&&(/^[a-f0-9]{32}#text$/.test(value.reference))&&
  (/^[a-f0-9]{64}$/.test(value.digest))&&((value.start_line===null&&value.end_line===null)||
  (Number.isSafeInteger(value.start_line)&&Number.isSafeInteger(value.end_line)&&
   value.start_line!>=1&&value.end_line!>=value.start_line!&&value.end_line!<=20000));
}
function boundary(value:Boundary){
 return !!value&&['recorded','none','unknown'].includes(value.coverage)&&Array.isArray(value.rows)&&
   value.rows.length<=50&&value.rows.every(row=>row&&typeof row.text==='string');
}
async function read(scope:Scope){
 try{
  const r=await invoke<View>('edit_draft',{operation:'read_product_impact',value:scope});
  if(r?.state!=='product_impact_basis'||r.unaffected!=='not_established'||
    !Object.keys(scope).every(k=>r.scope?.[k as keyof Scope]===scope[k as keyof Scope])||
    !['outcome_changed','outcome_unchanged','unknown'].includes(r.proposal?.status)||
    !boundary(r.protected)||!boundary(r.excluded)||!boundary(r.questions)||
    !Array.isArray(r.baseline_sources)||r.baseline_sources.length>4||!r.baseline_sources.every(pin)||
    !Array.isArray(r.direct_links)||r.direct_links.length>4||r.direct_links.some(v=>!id(v.receipt)||!id(v.case_id)||
      v.case_id===scope.case_id||!['incoming','outgoing'].includes(v.direction)||typeof v.name!=='string'||
      typeof v.wording!=='string'||!pin(v.source))||
    !['unavailable','direct_checked','bounded_partial'].includes(r.link_coverage))return;
  return r;
 }catch{return;}
}
const same=(left:View,right:View|undefined)=>JSON.stringify(left)===JSON.stringify(right);
export function LocalProductImpact({scope}:{scope:Scope}){
 const [open,setOpen]=useState(false),[view,setView]=useState<View>(),[loading,setLoading]=useState(false),
  [original,setOriginal]=useState<{title:string;text?:string;failed?:boolean}>();
 const toggle=useRef<HTMLButtonElement>(null),heading=useRef<HTMLHeadingElement>(null),sourceHeading=useRef<HTMLHeadingElement>(null);
 const exactOpener=useRef<HTMLButtonElement|null>(null),returnSource=useRef(false),epoch=useRef(0);
 useLayoutEffect(()=>()=>{epoch.current++;},[]);
 useLayoutEffect(()=>{
  if(original)sourceHeading.current?.focus();
  else if(returnSource.current){returnSource.current=false;(exactOpener.current?.isConnected?exactOpener.current:heading.current)?.focus();}
  else if(open)heading.current?.focus();
 },[open,Boolean(original)]);
 async function show(){
  const key=++epoch.current;
  setOpen(true);setLoading(true);setView(undefined);
  const result=await read(scope);
  if(key===epoch.current){setView(result);setLoading(false);}
 }
 function close(){
  epoch.current++;
  if(original){returnSource.current=true;setOriginal(undefined);return;}
  setOpen(false);setView(undefined);setLoading(false);
  requestAnimationFrame(()=>toggle.current?.focus());
 }
 async function source(value:Pin,title:string,trigger:HTMLButtonElement){
  if(!view)return;
  const snapshot=view;const key=++epoch.current;exactOpener.current=trigger;
  setOriginal({title});
  const fail=()=>{if(key===epoch.current){setView(undefined);setOriginal({title,failed:true});}};
  try{
   if(!same(snapshot,await read(scope))||key!==epoch.current)return fail();
   const evidence=await readExactEvidence({reference:value.reference,startLine:value.start_line??undefined,endLine:value.end_line??undefined},value.source_id);
   if(evidence.state!=='passage'||key!==epoch.current)return fail();
   const bytes=new TextEncoder().encode(evidence.exact.exact);
   if(!bytes.length||bytes.length>65536)return fail();
   const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
   if(hash!==value.digest||!same(snapshot,await read(scope))||key!==epoch.current)return fail();
   setOriginal({title,text:evidence.exact.exact});
  }catch{fail();}
 }
 return <section className="approved-diff__section" aria-label="Product Diff impact review"
  onKeyDown={e=>{if(e.key==='Escape'&&open){e.preventDefault();e.stopPropagation();close();}}}>
  {!open?<button type="button" className="quiet" ref={toggle} onClick={()=>void show()}>Review impact basis</button>:<>
    <div hidden={!!original}>
     <h4 ref={heading} tabIndex={-1}>Impact review · exact saved case</h4>
     {loading?<p role="status">Checking the approved case and reviewed links…</p>:!view?<p role="status">The exact impact basis could not be checked. No effects have been classified.</p>:<>
      <dl className="approved-diff__impact-basis">
       <dt>Proposed effect</dt><dd>{view.proposal.status==='outcome_changed'?'Saved outcome wording changes under the same recorded condition. Customer effects are not verified.':
        view.proposal.status==='outcome_unchanged'?'Wording matches. This does not establish that any customer is unaffected.':'The saved condition or outcome cannot be compared exactly.'}</dd>
       <dt>Protected in the approved baseline</dt><dd>{view.protected.coverage==='recorded'?<>
        <ul>{view.protected.rows.map((item,i)=><li key={i}>{item.text}</li>)}</ul><p>Fulfillment by this proposal is not verified.</p>
       </>:view.protected.coverage==='none'?'None recorded by the owner.':'Protections are unknown.'}</dd>
       <dt>Unaffected</dt><dd>Not established for any customer group.</dd>
       <dt>Unresolved</dt><dd>{view.excluded.coverage==='recorded'&&<>
        <p>Recorded exclusions are not proof of no effect:</p><ul>{view.excluded.rows.map((item,i)=><li key={i}>{item.text}</li>)}</ul>
       </>}{view.questions.coverage==='recorded'&&<ul>{view.questions.rows.map((item,i)=><li key={i}>{item.text}</li>)}</ul>}
        <p>Dependencies and unreviewed effects remain unknown.</p></dd>
      </dl>
      {view.baseline_sources.length>0&&<div aria-label="Current approval evidence">
       {view.baseline_sources.map((item,i)=><button key={i} className="quiet" type="button"
        onClick={event=>void source(item,'Approved source '+(i+1),event.currentTarget)}>Read approved source {i+1}</button>)}
       {view.baseline_sources_partial&&<p>Only the first four approval citations are shown.</p>}
      </div>}
      <h5>Direct reviewed links</h5>
      <p>{view.link_coverage==='unavailable'?'Direct links could not be checked.':
       view.link_coverage==='bounded_partial'?'Only the visible current direct links are shown. Some links are outside this result.':
       view.direct_links.length?'These directions describe the approved baseline, not the proposal. They do not predict downstream effects.':'No current direct link is available in this exact view. Other effects remain unknown.'}</p>
      {view.direct_links.length>0&&<ul>{view.direct_links.map((edge,i)=><li key={edge.receipt}>
       <strong>{edge.name||'Unnamed saved case'}</strong> · {edge.direction==='incoming'?'Depends on this case':'This case depends on it'}
       <p>{edge.wording}</p><button type="button" className="quiet"
        onClick={event=>void source(edge.source,'Reviewed relationship source '+(i+1),event.currentTarget)}>Read reviewed link {i+1} source</button>
      </li>)}</ul>}
     </>}
     <button type="button" className="quiet" onClick={close}>Close impact review</button>
    </div>
    {original&&<section aria-label="Original impact review source">
     <h5 tabIndex={-1} ref={sourceHeading}>{original.title}</h5>
     {original.failed?<p role="status">The exact source or review basis changed. No other source was shown.</p>:original.text===undefined?
      <p role="status">Checking the exact original…</p>:<pre role="region" aria-label="Exact impact source text">{original.text}</pre>}
     <button className="quiet" type="button" onClick={close}>Return to impact review</button>
    </section>}
  </>}
 </section>;
}
