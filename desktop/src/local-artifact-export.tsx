import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import type {prepareSavedCaseArtifact} from './saved-case-artifact-model';

type Context=Parameters<typeof prepareSavedCaseArtifact>[0];
type Format='html'|'markdown';
type Display={title:string;rows:{kind:string;wording:string;protected:boolean;source:boolean}[];
  provenance:{label:string;locator:string;excerpt:string}};
type Review={state:'document_preview';ticket:string;digest:string;format:Format;audience:'qa'|'engineering';document:string;preview_text:string;display:Display};
function validDisplay(value:unknown):value is Display{
  const candidate=value as Display;
  return !!candidate&&typeof candidate.title==='string'&&candidate.title.length<=120&&Array.isArray(candidate.rows)&&
    candidate.rows.length>0&&candidate.rows.length<=100&&candidate.rows.every(row=>!!row&&
      ['Behavior','Qualifier','Open question','Rejected alternative'].includes(row.kind)&&typeof row.wording==='string'&&
      row.wording.length>0&&row.wording.length<=16000&&typeof row.protected==='boolean'&&typeof row.source==='boolean')&&
    !!candidate.provenance&&typeof candidate.provenance.label==='string'&&candidate.provenance.label.length<=220&&
    typeof candidate.provenance.locator==='string'&&candidate.provenance.locator.length<=320&&
    typeof candidate.provenance.excerpt==='string'&&candidate.provenance.excerpt.length<=6000;
}
const isHex=(value:unknown,length:number):value is string=>typeof value==='string'&&value.length===length&&/^[a-f0-9]+$/.test(value);
async function digest(value:string){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value))),byte=>byte.toString(16).padStart(2,'0')).join('');}
function revoke(ticket:string){void invoke('edit_draft',{operation:'cancel_local_artifact_document',value:{ticket}}).catch(()=>{});}

export function LocalArtifactExport({context,audience,recheck}:{context:Context;audience:'qa'|'engineering';recheck:(signal:AbortSignal)=>Promise<boolean>}){
  const id=useId();
  const [format,setFormat]=useState<Format>('html'),[quote,setQuote]=useState(false);
  const [review,setReview]=useState<Review>(),[pending,setPending]=useState(false),[status,setStatus]=useState('');
  const ticket=useRef<string|undefined>(undefined),active=useRef<AbortController|null>(null),heading=useRef<HTMLHeadingElement>(null);
  const clear=()=>{active.current?.abort();active.current=null;if(ticket.current)revoke(ticket.current);ticket.current=undefined;};
  useLayoutEffect(()=>()=>clear(),[]);
  useLayoutEffect(()=>{if(review)heading.current?.focus();},[review]);
  function reset(){clear();setReview(undefined);setStatus('');setPending(false);}
  async function prepare(){
    if(active.current||!context.receipt)return;
    reset();
    const operation=new AbortController();active.current=operation;setPending(true);
    let receivedTicket:string|undefined;
    try{
      if(!await recheck(operation.signal)||operation.signal.aborted)return;
      const now=new Date().toISOString();
      const baseline=await invoke<{state:string;receipt:string;version:number}>('edit_draft',{
        operation:'read_baseline',value:{product:context.product,case_id:context.saved.id,recorded_at:now,effective_at:now}});
      if(operation.signal.aborted)return;
      if(baseline.state!=='accepted'||!isHex(baseline.receipt,32)||!Number.isSafeInteger(baseline.version)||baseline.version<1){
        setStatus('An exact current owner-approved decision is needed.');return;
      }
      const candidate=await invoke<Partial<Review>>('edit_draft',{operation:'prepare_local_artifact_document',value:{
        product:context.product,case_id:context.saved.id,draft:context.draft,revision:context.revision,receipt:context.receipt,
        baseline_receipt:baseline.receipt,baseline_version:baseline.version,citation:{reference:context.locator.reference,
          start_line:context.locator.startLine??null,end_line:context.locator.endLine??null},audience,format,include_quote:quote}});
      const freshTicket=isHex(candidate.ticket,32)?candidate.ticket:undefined;
      receivedTicket=freshTicket;
      if(operation.signal.aborted){if(freshTicket)revoke(freshTicket);return;}
      if(candidate.state!=='document_preview'||!freshTicket||!isHex(candidate.digest,64)||candidate.format!==format||candidate.audience!==audience
        ||typeof candidate.document!=='string'||typeof candidate.preview_text!=='string'||!validDisplay(candidate.display)
        ||new TextEncoder().encode(candidate.document).length>65536||new TextEncoder().encode(candidate.preview_text).length>65536
        ||await digest(candidate.document)!==candidate.digest||(format==='markdown'&&candidate.document!==candidate.preview_text)
        ||!await recheck(operation.signal)||operation.signal.aborted){
        if(freshTicket)revoke(freshTicket);
        if(!operation.signal.aborted)setStatus('The exact approved document is unavailable. Review the current saved decision and citation.');return;
      }
      ticket.current=freshTicket;setReview(candidate as Review);
    }catch{if(receivedTicket)revoke(receivedTicket);if(!operation.signal.aborted)setStatus('Could not prepare this exact document.');}
    finally{if(active.current===operation){active.current=null;setPending(false);}}
  }
  async function save(){
    if(!review||active.current)return;
    const operation=new AbortController();active.current=operation;setPending(true);
    try{
      if(!await recheck(operation.signal)||operation.signal.aborted){
        if(!operation.signal.aborted){revoke(review.ticket);ticket.current=undefined;setReview(undefined);setStatus('This review changed. Prepare it again.');}return;
      }
      const response=await invoke<{state:string;filename?:string;digest?:string}>('choose_local_artifact_destination',
        {review:{ticket:review.ticket,digest:review.digest,format:review.format}});
      if(operation.signal.aborted)return;
      ticket.current=undefined;setReview(undefined);
      const filename=review.format==='html'?'ProductBrain-brief.html':'ProductBrain-brief.md';
      if(response.state==='saved_private_copy'&&response.filename===filename&&response.digest===review.digest)
        setStatus('Saved '+filename+' in the selected private folder. Nothing was sent.');
      else if(response.state==='write_unconfirmed'&&response.filename===filename&&response.digest===review.digest)
        setStatus('A local copy may exist, but the save could not be confirmed. Inspect the selected folder before retrying.');
      else if(response.state==='cancelled')setStatus('No file saved.');
      else setStatus('No confirmed copy. Choose an empty private folder and prepare the current review again.');
    }catch{if(!operation.signal.aborted){revoke(review.ticket);ticket.current=undefined;setReview(undefined);setStatus('The save could not be confirmed. Check the selected folder before retrying.');}}
    finally{if(active.current===operation){active.current=null;setPending(false);}}
  }
  return <section className="local-artifact-export" aria-labelledby={id}>
    <h5 id={id}>Save an approved decision</h5>
    <div className="artifact-export-controls">
      <label htmlFor={id+'-format'}>Document format<select id={id+'-format'} aria-label="Document format" value={format} disabled={pending} onChange={event=>{
        reset();setFormat(event.target.value==='markdown'?'markdown':'html');
      }}><option value="html">HTML · offline</option><option value="markdown">Markdown</option></select></label>
      <label className="artifact-export-quote"><input type="checkbox" checked={quote} disabled={pending} onChange={event=>{reset();setQuote(event.target.checked);}}/> Include source quotation in file</label>
    </div>
    {!review?<button type="button" disabled={pending} onClick={()=>void prepare()}>Prepare approved document</button>:
      <div className="artifact-export-preview">
        <h6 ref={heading} tabIndex={-1}>Review private {format==='html'?'HTML':'Markdown'} document</h6>
        <p>The copy contains only the exact approved intent and selected citation. It does not establish implementation or release.</p>
        <div className="artifact-export-paper" tabIndex={0} role="region" aria-label="Reviewed document contents">
          <header><span>ProductBrain · Local preview</span><h6>{review.display.title}</h6></header>
          <p className="artifact-export-section-label">Decision and boundaries</p>
          <ul>{review.display.rows.map((row,index)=><li key={index} className={row.protected?'artifact-export-protected':undefined}>
            {row.protected&&<span className="artifact-export-section-label">Protected</span>}
            <p>{row.wording}</p>
            {row.source&&<span className="artifact-export-citation">Source 1 · {review.display.provenance.label}</span>}
          </li>)}</ul>
          <footer>
            <p className="artifact-export-section-label">Evidence and provenance</p>
            <strong>{review.display.provenance.label}</strong>
            <p>{review.display.provenance.locator}</p>
            {review.display.provenance.excerpt&&<blockquote>{review.display.provenance.excerpt}</blockquote>}
          </footer>
        </div>
        <p>Choose a folder only you can access. Existing files are never replaced.</p>
        <div className="artifact-export-actions">
          <button type="button" disabled={pending} onClick={()=>void save()}>Save reviewed copy…</button>
          <button type="button" className="quiet" disabled={pending} onClick={reset}>Discard document preview</button>
        </div>
      </div>}
    {pending&&<p role="status">Checking the exact approved document…</p>}
    {status&&<p role="status">{status}</p>}
  </section>;
}
