import React,{useId,useLayoutEffect,useRef,useState,useEffect} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {type HistoricalCitation,validHistoricalCitations} from './historical-citations';

type Quote=HistoricalCitation&{caption:string;text:string};
type Correction={original:Quote;replacement:Quote;links:number};
type Reply={state:'historical_corrections_now';product:string;case_id:string;receipt:string;version:number;corrections:Correction[]};
type Scope={product:string;case_id:string;receipt:string;version:number;citations:HistoricalCitation[]};
const key=(pin:HistoricalCitation)=>JSON.stringify([pin.reference,pin.source_id,pin.start_line,pin.end_line,pin.digest]);
const encoded=new TextEncoder();
const exactKeys=(value:object,expected:string[])=>Object.keys(value).sort().join(',')===[...expected].sort().join(',');
async function exact(quote:Quote){
  if(!validHistoricalCitations([quote])||!exactKeys(quote,['reference','source_id','start_line','end_line','digest','caption','text'])||
      typeof quote.caption!=='string'||!quote.caption.length||encoded.encode(quote.caption).length>512||
      typeof quote.text!=='string'||encoded.encode(quote.text).length>4096)return false;
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoded.encode(quote.text))),n=>n.toString(16).padStart(2,'0')).join('');
  return digest===quote.digest;
}

async function read(scope:Scope){
  const reply=await invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_historical_decision',
    value:{product:scope.product,case_id:scope.case_id,receipt:scope.receipt,context:'linked_corrections_now'}});
  if(reply?.state!=='historical_corrections_now'||reply.product!==scope.product||reply.case_id!==scope.case_id||
      reply.receipt!==scope.receipt||reply.version!==scope.version||!exactKeys(reply,['state','product','case_id','receipt','version','corrections'])||
      !Array.isArray(reply.corrections)||reply.corrections.length>4)return null;
  const pins=new Set(scope.citations.map(key)),seen=new Set<string>();
  let displayed=0;
  for(const row of reply.corrections){
    if(!row?.original||!row.replacement||!exactKeys(row,['original','replacement','links'])||!Number.isSafeInteger(row.links)||row.links<1||row.links>8||
        !pins.has(key(row.original))||seen.has(key(row.original))||
        row.original.source_id!==row.replacement.source_id||row.original.reference===row.replacement.reference||
        row.replacement.start_line!==null||row.replacement.end_line!==null||
        !await exact(row.original)||!await exact(row.replacement))return null;
    displayed+=encoded.encode(row.original.text).length+encoded.encode(row.replacement.text).length;
    if(displayed>32768)return null;
    seen.add(key(row.original));
  }
  return reply.corrections;
}

export function HistoricalCorrections({scope}:{scope:Scope}){
  const [open,setOpen]=useState(false),[state,setState]=useState<Correction[]|'checking'|'unavailable'>('checking');
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),opener=useRef<HTMLButtonElement>(null);
  const restore=useRef(false),epoch=useRef(0);
  useEffect(()=>()=>{epoch.current++;},[]);
  useLayoutEffect(()=>{
    if(open)heading.current?.focus();
    else if(restore.current){restore.current=false;opener.current?.focus();}
  },[open]);
  async function refresh(){
    const ticket=++epoch.current;setState('checking');
    try{const rows=await read(scope);if(ticket===epoch.current)setState(rows??'unavailable');}
    catch{if(ticket===epoch.current)setState('unavailable');}
  }
  function begin(){setOpen(true);void refresh();}
  function close(){epoch.current++;restore.current=true;setOpen(false);setState('checking');}
  if(!open)return <button className="quiet" type="button" ref={opener} onClick={begin}>Inspect linked corrections for baseline {scope.version}</button>;
  return <section aria-labelledby={id} className="historical-corrections" onKeyDown={event=>{
    if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}
  }}>
    <h6 id={id} ref={heading} tabIndex={-1}>Linked source corrections for baseline {scope.version}</h6>
    <p>Linked revisions known at this check, not part of the selected historical cutoff. Their revision dates and materiality are unknown. The recorded decision is unchanged.</p>
    {state==='checking'?<p role="status">Checking exact linked source revisions…</p>:state==='unavailable'?
      <p role="status">Linked revisions could not be verified. No correction wording is shown.</p>:state.length===0?
      <p role="status">No explicit correction is linked to the verified recorded citations.</p>:state.map((row,i)=><article key={key(row.original)}>
      <h6>Linked correction {i+1}{row.links>1?' · '+row.links+' explicit revisions':''}</h6>
      <p>Original approved citation · {row.original.caption}{row.original.start_line!==null?' · lines '+row.original.start_line+'–'+row.original.end_line:''}</p>
      <pre role="region" tabIndex={0} className="historical-citation__quote" aria-label={'Original linked citation '+(i+1)}>{row.original.text}</pre>
      <p>Latest linked revision · {row.replacement.caption}</p>
      <pre role="region" tabIndex={0} className="historical-citation__quote" aria-label={'Latest linked revision '+(i+1)}>{row.replacement.text}</pre>
      <details><summary>Exact source references</summary><dl><dt>Original</dt><dd><code>{row.original.reference}</code></dd>
        <dt>Linked revision</dt><dd><code>{row.replacement.reference}</code></dd></dl></details>
    </article>)}
    <button className="quiet" type="button" disabled={state==='checking'} onClick={()=>void refresh()}>Refresh linked revisions</button>
    <button className="quiet" type="button" onClick={close}>Return to recorded baseline {scope.version}</button>
  </section>;
}
