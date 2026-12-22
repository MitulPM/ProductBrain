import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import "./history-lens.css";

type Category='purpose'|'goal';
type Row={receipt:string;previous:string|null;operation:'approve'|'supersede'|'revoke';reason:string;
  effective_from:string;recorded_at:string;has_source:boolean};
type Scope={product:string;category:Category};
type List=Scope&{state:'product_statement_history';rows:Row[];partial:boolean};
type Source=Scope&{state:'product_statement_history_source';row:Row;source_state:'linked_correction'|'original_retained';
  citation:{reference:string;source_id:string;caption:string;digest:string;revision_digest:string;start_line:number;end_line:number;quote:string}};
const utc=(time:string)=>time.replace('T',' · ').replace(/Z$/,' UTC');
const decision={approve:'Recorded',supersede:'Replaced',revoke:'Withdrawn'} as const;
const hex=(value:unknown,n=32)=>typeof value==='string'&&value.length===n&&/^[a-f0-9]+$/.test(value);
function valid(row:Row){
 return row&&hex(row.receipt)&&(row.previous===null||hex(row.previous))&&Object.hasOwn(decision,row.operation)&&
  typeof row.reason==='string'&&typeof row.effective_from==='string'&&typeof row.recorded_at==='string'&&typeof row.has_source==='boolean';
}
async function read<T>(product:string,category:Category,receipt:string|null){
 try{return await invoke<T>('edit_draft',{operation:'read_product_statement_history',value:{product,category,receipt}});}
 catch{return;}
}
export function ProductStatementHistory({product,category}:{product:string;category:Category}){
 const title=category==='goal'?'Goal':'Purpose';
 const headingId=useId(), sourceHeadingId=useId(),opener=useRef<HTMLButtonElement>(null),historyTitle=useRef<HTMLHeadingElement>(null),
  sourceTitle=useRef<HTMLHeadingElement>(null),sourceOpener=useRef<HTMLButtonElement|null>(null);
 const epoch=useRef(0),returnTo=useRef<'overview'|'history'|undefined>(undefined);
 const [open,setOpen]=useState(false),[list,setList]=useState<List>(),[selected,setSelected]=useState<Row>(),
  [source,setSource]=useState<Source>(),[failed,setFailed]=useState(false);
 useLayoutEffect(()=>()=>{epoch.current++;},[product,category]);
 useLayoutEffect(()=>{
  if(returnTo.current==='overview'&&!open){returnTo.current=undefined;opener.current?.focus();}
  else if(returnTo.current==='history'&&open&&!selected){returnTo.current=undefined;if(sourceOpener.current?.isConnected)sourceOpener.current.focus();else historyTitle.current?.focus();}
  else if(open&&selected)sourceTitle.current?.focus();
  else if(open)historyTitle.current?.focus();
 },[open,selected]);
 async function enter(){
  const ticket=++epoch.current;setList(undefined);setFailed(false);setOpen(true);
  const reply=await read<List>(product,category,null);
  if(ticket!==epoch.current)return;
  if(reply?.state!=='product_statement_history'||reply.product!==product||reply.category!==category||
   !Array.isArray(reply.rows)||reply.rows.length>20||typeof reply.partial!=='boolean'||reply.rows.some((row,i)=>
    !valid(row)||(i+1<reply.rows.length&&row.previous!==reply.rows[i+1].receipt))||
   new Set(reply.rows.map(row=>row.receipt)).size!==reply.rows.length){setFailed(true);return;}
  setList(reply);
 }
 async function openSource(row:Row,trigger:HTMLButtonElement){
  const ticket=++epoch.current;sourceOpener.current=trigger;setSelected(row);setSource(undefined);setFailed(false);
  const reply=await read<Source>(product,category,row.receipt);
  if(ticket!==epoch.current)return;
  const c=reply?.citation;
  if(reply?.state!=='product_statement_history_source'||reply.product!==product||reply.category!==category||
    !valid(reply.row)||Object.keys(row).some(key=>row[key as keyof Row]!==reply.row[key as keyof Row])||
    !c||!hex(c.source_id)||!hex(c.digest,64)||!hex(c.revision_digest,64)||!(/^[a-f0-9]{32}#text$/.test(c.reference))||
    typeof c.caption!=='string'||typeof c.quote!=='string'||!Number.isSafeInteger(c.start_line)||c.start_line<1||
    !Number.isSafeInteger(c.end_line)||c.end_line<c.start_line||c.end_line>20000||
    (reply.source_state!=='linked_correction'&&reply.source_state!=='original_retained')){setFailed(true);return;}
  try{
   const bytes=new TextEncoder().encode(c.quote);
   if(!bytes.length||bytes.length>4096)throw Error();
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
   if(ticket!==epoch.current)return;
   if(digest!==c.digest)throw Error();
   setSource(reply);
  }catch{if(ticket===epoch.current)setFailed(true);}
 }
 function close(){
  epoch.current++;setFailed(false);setSource(undefined);
  if(selected){returnTo.current='history';setSelected(undefined);}
  else{returnTo.current='overview';setOpen(false);setList(undefined);}
 }
 if(!open)return <button type="button" className="quiet" ref={opener} onClick={()=>void enter()}>{title} history</button>;
 return <section className="pb-history-lens" aria-labelledby={selected?sourceHeadingId:headingId} onKeyDown={event=>{
  if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}
 }}>
  <div hidden={!!selected}>
   <h4 id={headingId} tabIndex={-1} ref={historyTitle}>{title} history</h4>
   <p>Read-only owner decisions. Earlier wording does not become current again.</p>
   {failed?<p role="alert">This statement history could not be checked.</p>:!list?<p role="status">Reading decisions…</p>:<>
    {list.partial&&<p>Latest 20 decisions only. Earlier receipts are not shown.</p>}
    {!list.rows.length?<p>No owner decisions recorded.</p>:<ol className="pb-history-events">
     {list.rows.map((row,index)=><li key={row.receipt}>
      <h5>{decision[row.operation]} · Event {index+1}</h5>
      <p>{row.reason}</p>
      <dl><dt>Effective from</dt><dd><time dateTime={row.effective_from}>{utc(row.effective_from)}</time></dd>
       <dt>Recorded at</dt><dd><time dateTime={row.recorded_at}>{utc(row.recorded_at)}</time></dd></dl>
      <details><summary>Receipt link</summary><dl><dt>Receipt</dt><dd><code>{row.receipt}</code></dd>
       <dt>Previous receipt</dt><dd>{row.previous?<code>{row.previous}</code>:'None'}</dd></dl></details>
      {row.has_source&&<button type="button" className="quiet" onClick={event=>void openSource(row,event.currentTarget)}>
       Read original event {index+1} source</button>}
     </li>)}
    </ol>}
   </>}
   <button type="button" className="quiet" onClick={close}>Close {category} history</button>
  </div>
  {selected&&<section aria-label="Original statement history evidence">
   <h4 id={sourceHeadingId} tabIndex={-1} ref={sourceTitle}>Original {category} wording</h4>
   {failed?<p role="alert">The exact original source is unavailable. No replacement was opened.</p>:!source?<p role="status">Checking original source…</p>:<>
    {source.source_state==='linked_correction'&&<p>The original source has a linked correction. This is the original wording, not the correction.</p>}
    <p>{source.citation.caption} · lines {source.citation.start_line}–{source.citation.end_line}</p>
    <pre role="region" tabIndex={0} aria-label="Exact historical statement text">{source.citation.quote}</pre>
    <details><summary>Source revision</summary><code>{source.citation.reference}</code></details>
   </>}
   <button type="button" className="quiet" onClick={close}>Return to {category} history</button>
  </section>}
 </section>;
}
