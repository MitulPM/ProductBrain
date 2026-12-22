import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';

type Citation={reference:string;source_id:string;digest:string;start_line:number|null;end_line:number|null;caption:string};
type Disclosure={coverage:string;rows:{text:string}[]};
type CaseRow={case_id:string;name:string;state:'unknown'|'needs_review'|'detail_unavailable'}|
 {case_id:string;name:string;state:'approved';approved_name:string;receipt:string;version:number;
  conditions:Record<string,string>[];outcome:string;proposal_state:string;protected:Disclosure;
  excluded:Disclosure;open_questions:Disclosure;citations:Citation[]};
type Snapshot={state:'case_understanding';product:string;request:string;rows:CaseRow[];total:number;active_case:string|null;partial:boolean};
type Approved=Extract<CaseRow,{state:'approved'}>;
type Reader={row:Approved;citation:Citation;key:string;status:'loading'|'unavailable'|'ready';quote?:string};
const isApproved=(row:CaseRow):row is Approved=>row.state==='approved';
const marker=(row:Approved,pin:Citation)=>JSON.stringify([row.case_id,pin.reference,pin.start_line,pin.end_line,pin.source_id]);
const condition=(entry:Record<string,string>)=>Object.entries(entry).map(([key,value])=>key==='condition'?value:key.charAt(0).toUpperCase()+key.slice(1)+': '+value).join(' · ');

async function loadSnapshot(product:string):Promise<Snapshot|undefined>{
 const request=crypto.randomUUID().replaceAll('-','');
 try{
  const reply=await invoke<Snapshot|{state:'unavailable'}>('edit_draft',{operation:'read_overview',value:{scope:'current-case-understanding',request}});
  if(reply.state!=='case_understanding'||reply.product!==product||reply.request!==request||!Array.isArray(reply.rows)||reply.rows.length>10||
    !Number.isSafeInteger(reply.total)||reply.total<reply.rows.length||typeof reply.partial!=='boolean')return;
  return reply;
 }catch{return;}
}
function samePin(view:Snapshot|undefined,row:Approved,pin:Citation){
 const live=view?.rows.find(r=>r.case_id===row.case_id);
 return !!live&&isApproved(live)&&live.receipt===row.receipt&&live.version===row.version&&
  live.citations.some(p=>marker(live,p)===marker(row,pin)&&p.digest===pin.digest);
}

export function ProductCaseSummary({product,activeDecision}:{product:string;activeDecision?:{state:string;version?:number}|null}){
 const id=useId(),heading=useRef<HTMLHeadingElement>(null),readerHeading=useRef<HTMLHeadingElement>(null);
 const buttons=useRef(new Map<string,HTMLButtonElement>()),returnKey=useRef<string|undefined>(undefined);
 const epoch=useRef(0);
 const [view,setView]=useState<Snapshot>(),[bad,setBad]=useState(false),[reader,setReader]=useState<Reader>(),[attempt,setAttempt]=useState(0);
 useEffect(()=>{
  const seq=++epoch.current;setView(undefined);setBad(false);
  void loadSnapshot(product).then(result=>{if(seq===epoch.current){setView(result);setBad(!result);}});
  return ()=>{epoch.current++;};
 },[product,attempt]);
 useLayoutEffect(()=>{if(reader?.status==='loading')readerHeading.current?.focus();},[reader?.status]);
 useLayoutEffect(()=>{
  if(reader||!returnKey.current||(!view&&!bad))return;
  const key=returnKey.current;returnKey.current=undefined;(buttons.current.get(key)??heading.current)?.focus();
 },[reader,view,bad]);
 async function openPin(row:Approved,citation:Citation){
  const seq=++epoch.current,key=marker(row,citation);
  const seed:Reader={row,citation,key,status:'loading'};setReader(seed);
  const fail=()=>{if(seq===epoch.current)setReader({...seed,status:'unavailable'});};
  if(!samePin(await loadSnapshot(product),row,citation)||seq!==epoch.current)return fail();
  const exact=await readExactEvidence({reference:citation.reference,startLine:citation.start_line??undefined,endLine:citation.end_line??undefined},citation.source_id);
  if(seq!==epoch.current||exact.state!=='passage')return fail();
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(exact.exact.exact))),b=>b.toString(16).padStart(2,'0')).join('');
  if(seq!==epoch.current||digest!==citation.digest||!samePin(await loadSnapshot(product),row,citation)||seq!==epoch.current)return fail();
  setReader({...seed,status:'ready',quote:exact.exact.exact});
 }
 function closePin(){
  if(!reader)return;
  epoch.current++;returnKey.current=reader.key;
  if(reader.status==='unavailable'){setView(undefined);setAttempt(a=>a+1);}
  setReader(undefined);
 }
 const sourceButtons=(row:Approved)=><ul className="product-understanding__sources">{row.citations.map((pin,index)=>{
  const key=marker(row,pin);
  return <li key={key}><button className="quiet" type="button" ref={node=>{if(node)buttons.current.set(key,node);else buttons.current.delete(key);}}
   onClick={()=>void openPin(row,pin)}>{'Read source for '+(row.approved_name||'Recorded case')+': '+pin.caption+(row.citations.length>1?' · citation '+(index+1):'')}</button></li>;
 })}</ul>;
 return <section className="product-understanding" aria-labelledby={id}>
  <h3 id={id} ref={heading} tabIndex={-1}>Product understanding</h3>
  {reader?<section aria-label="Exact product citation" onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closePin();}}}>
   <h4 ref={readerHeading} tabIndex={-1}>Exact source for {reader.row.approved_name||'recorded case'}</h4>
   {reader.status==='loading'?<p role="status">Checking the exact source and approval…</p>:reader.status==='unavailable'?
    <p role="status">This exact approved citation is no longer available. No other wording was opened.</p>:<>
      <p>{reader.citation.caption}{reader.citation.start_line!==null?' · lines '+reader.citation.start_line+'–'+reader.citation.end_line:''}</p>
      <pre aria-label="Exact approved source text" style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{reader.quote}</pre>
    </>}
   <button type="button" className="quiet" onClick={closePin}>Return to product understanding</button>
  </section>:<>
   {bad?<><p role="status">The current product decisions could not be checked.</p><button type="button" className="quiet" onClick={()=>setAttempt(a=>a+1)}>Refresh product understanding</button></>:
    !view?<p role="status">Checking recorded decisions…</p>:<>
     <p>Customer conditions below are approved case intent, not a customer catalog or observed outcomes.</p>
     {view.total===0?<p>No saved cases to summarize.</p>:<>
      <p>{view.rows.length} of {view.total} saved {view.total===1?'case':'cases'} checked{view.partial?' · Partial overview':''}.</p>
      <ul className="product-understanding__cases">{view.rows.map(row=>{
       const selected=row.case_id===view.active_case;
       if(selected&&isApproved(row)){
        const matched=activeDecision?.state==='approved'&&activeDecision.version===row.version;
        return <li key={row.case_id} className="product-understanding__case">
         <h4>Selected case evidence</h4>
         {matched?sourceButtons(row):<p>The selected approval changed during this overview. Reopen Product to check its current citation.</p>}
        </li>;
       }
       if(selected&&row.state==='needs_review')return null;
       if(!isApproved(row))return <li key={row.case_id} className="product-understanding__case">
        <h4>{row.name||'Unnamed saved case'}</h4>
        <p>{row.state==='needs_review'?'This recorded decision needs review. Current approval wording is withheld.':row.state==='detail_unavailable'?'Exact reviewed context exceeds this overview. Open the saved case review.':'Saved draft only. No current approved outcome is established.'}</p>
       </li>;
       return <li key={row.case_id} className="product-understanding__case">
        <h4>{row.approved_name||'Recorded case'}</h4>
        <p className="product-understanding__outcome">{row.outcome}</p>
        <p>Applies when: {row.conditions.map(condition).join(' or ')}</p>
        <dl>{([['Must keep',row.protected],['Outside this decision',row.excluded],['Still open',row.open_questions]] as const).map(([label,group])=><div key={label}><dt>{label}</dt><dd>{group.rows.length?group.rows.map((r,i)=><p key={i}>{r.text}</p>):group.coverage==='none'?'None recorded for this case.':'Not specified.'}</dd></div>)}</dl>
        {row.proposal_state!=='outcome_unchanged'&&<p>Saved proposal differs or cannot be compared. It is not approved by this record.</p>}
        <p>Recorded baseline {row.version} · Implementation and protection fulfillment not verified.</p>
        {sourceButtons(row)}
       </li>;
      })}</ul>
     </>}
    </>}
  </>}
 </section>;
}
