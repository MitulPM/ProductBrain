import React,{useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';

type Scope={product:string;feature:string;receipt:string};
type Pin={reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string};
type Case={id:string;revision:string;cohort:string};
type Hit=Pin&{case_id:string;baseline_receipt:string;caption:string;rank:number};
type Reply=Scope&{state:'feature_passage_matches';case_id:string;hits:Hit[];withheld_cases:number;truncated:boolean};
const samePin=(a:Pin,b:Pin)=>a.reference===b.reference&&a.source_id===b.source_id&&a.start_line===b.start_line&&a.end_line===b.end_line&&a.digest===b.digest;
const exact=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);

export function FeatureScopedSearch({scope,cases,pins}:{scope:Scope;cases:Case[];pins:Pin[]}){
  const [open,setOpen]=useState(false),[selected,setSelected]=useState(''),[query,setQuery]=useState('');
  const [reply,setReply]=useState<Reply>(),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const [source,setSource]=useState<{hit:Hit;text?:string}>();
  const epoch=useRef(0),launch=useRef<HTMLButtonElement>(null),heading=useRef<HTMLHeadingElement>(null),sourceHeading=useRef<HTMLHeadingElement>(null),row=useRef<HTMLButtonElement|null>(null);
  useLayoutEffect(()=>()=>{epoch.current++;},[]);
  useLayoutEffect(()=>{if(source)sourceHeading.current?.focus();},[!!source]);
  function clear(){epoch.current++;setReply(undefined);setSource(undefined);setBusy(false);setMessage('');}
  function close(){clear();setOpen(false);requestAnimationFrame(()=>launch.current?.focus());}
  async function lookup(caseId:string,words:string):Promise<Reply|undefined>{
    const r=await invoke<Reply>('edit_draft',{operation:'search_feature_approved_passages',value:{...scope,case_id:caseId,query:words}});
    if(r?.state!=='feature_passage_matches'||r.product!==scope.product||r.feature!==scope.feature||r.receipt!==scope.receipt||r.case_id!==caseId||
      !Array.isArray(r.hits)||r.hits.length>12||typeof r.truncated!=='boolean'||r.truncated&&r.hits.length!==12||
      !Number.isSafeInteger(r.withheld_cases)||r.withheld_cases<0||r.withheld_cases>cases.length||
      r.hits.some(h=>!h||!cases.some(c=>c.id===h.case_id&&c.revision===h.baseline_receipt)||!pins.some(p=>samePin(h,p))||
        typeof h.caption!=='string'||h.caption.length>512||!Number.isSafeInteger(h.rank)||h.rank<1||h.rank>84))return;
    return r;
  }
  async function search(){
    if(!selected||!query.trim()||busy)return;
    const ticket=++epoch.current;setReply(undefined);setSource(undefined);setBusy(true);setMessage('');
    try{const result=await lookup(selected,query.trim());if(ticket===epoch.current){setReply(result);if(!result)setMessage('The exact reviewed feature or applicable scope is unavailable. No other passages were searched.');}}
    catch{if(ticket===epoch.current)setMessage('The exact reviewed feature or applicable scope is unavailable. No other passages were searched.');}
    finally{if(ticket===epoch.current)setBusy(false);}
  }
  function closeSource(){epoch.current++;setSource(undefined);setBusy(false);requestAnimationFrame(()=>row.current?.focus());}
  async function inspect(hit:Hit,button:HTMLButtonElement){
    if(!reply||busy)return;
    const ticket=++epoch.current,original=reply;row.current=button;setBusy(true);setSource({hit});
    const fail=()=>{if(ticket===epoch.current){setReply(undefined);setSource(undefined);setMessage('The exact search scope or passage changed. Run the search again.');requestAnimationFrame(()=>heading.current?.focus());}};
    try{
      if(!exact(original,await lookup(selected,query.trim()))||ticket!==epoch.current)return fail();
      const found=await readExactEvidence({reference:hit.reference,startLine:hit.start_line??undefined,endLine:hit.end_line??undefined},hit.source_id);
      if(found.state!=='passage'||ticket!==epoch.current)return fail();
      const text=found.exact.exact;
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),n=>n.toString(16).padStart(2,'0')).join('');
      if(digest!==hit.digest||!exact(original,await lookup(selected,query.trim()))||ticket!==epoch.current)return fail();
      setSource({hit,text});
    }catch{fail();}finally{if(ticket===epoch.current)setBusy(false);}
  }
  if(!open)return <button className="quiet" type="button" ref={launch} onClick={()=>{setOpen(true);requestAnimationFrame(()=>heading.current?.focus());}}>Search reviewed feature evidence</button>;
  return <section aria-label="Reviewed feature evidence search" className="approved-diff__section feature-scoped-search" onKeyDown={event=>{
    if(event.key==='Escape'){event.preventDefault();event.stopPropagation();source?closeSource():close();}
  }}>
    <h4 tabIndex={-1} ref={heading}>Search reviewed feature evidence</h4>
    <div hidden={!!source}>
      <p>Search current approval citations for a recorded case with matching conditions and no exclusions. This does not predict customer effects.</p>
      <form onSubmit={event=>{event.preventDefault();void search();}}>
        <label>Recorded case scope<select aria-label="Recorded case scope" value={selected} onChange={event=>{clear();setSelected(event.target.value);}}>
          <option value="">Choose a reviewed case</option>{cases.map(c=><option key={c.id} value={c.id}>{c.cohort.split(" · ",1)[0]}</option>)}
        </select></label>
        {selected&&<p className="feature-scoped-search__condition" aria-label="Selected recorded condition">{cases.find(c=>c.id===selected)?.cohort}</p>}
        <label>Terms in reviewed evidence<input aria-label="Terms in reviewed evidence" value={query} maxLength={192} onChange={event=>{clear();setQuery(event.target.value);}}/></label>
        <button type="submit" disabled={busy||!selected||!query.trim()}>Find reviewed passages</button>
      </form>
      {busy&&<p role="status">Checking recorded scope and ranking admitted passages…</p>}
      {message&&<p role="status">{message}</p>}
      {reply&&<>
        <p role="status">{reply.truncated?'Showing the 12 highest-ranked matching approved passages.':reply.hits.length===0?'No lexical matches in this admitted feature scope.':reply.hits.length===1?'One matching approved passage.':`${reply.hits.length} matching approved passages.`}</p>
        {reply.withheld_cases>0&&<p>Other reviewed scope is outside or unconfirmed. Its passages were not ranked.</p>}
        <ol role="list" className="feature-scoped-search__matches">{reply.hits.map((hit,index)=><li key={JSON.stringify([hit.case_id,hit.reference,hit.start_line,hit.end_line])}>
          <p><strong><span aria-hidden="true" className="feature-scoped-search__rank">{index+1}. </span>{hit.caption}</strong><small>{cases.find(c=>c.id===hit.case_id)?.cohort}</small></p>
          <button type="button" className="quiet" aria-label={`Read approved passage ${index+1}: ${hit.caption}`} onClick={e=>void inspect(hit,e.currentTarget)}>Read exact passage</button>
        </li>)}</ol>
      </>}
      <button type="button" className="quiet" onClick={close}>Close reviewed evidence search</button>
    </div>
    {source&&<section aria-label="Exact approved search passage"><h5 ref={sourceHeading} tabIndex={-1}>{source.hit.caption}</h5>
      {source.text===undefined?<p role="status">Checking exact immutable bytes…</p>:
        <pre role="region" aria-label="Exact approved search passage text" tabIndex={0} className="historical-citation__quote">{source.text}</pre>}
      <button type="button" className="quiet" onClick={closeSource}>Return to reviewed passage matches</button>
    </section>}
  </section>;
}
