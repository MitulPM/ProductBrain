import React,{useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {createProductIndex,emptyFilters,type ProductRecord,type Sort} from './product-explorer-index';
import './product-explorer.css';

type Binding={product:string;draft:string;revision:number;receipt:string};
type Row={id:string;name:string;alias:string|null};
type Browse={state:'saved_case_browse';request:string;product:string;binding:Binding|null;rows:Row[];query:string;partial:boolean;snapshot:string};
type Pin={reference:string;source_id:string;digest:string;caption:string;start_line:number|null;end_line:number|null};
type Review={case_id:string;name:string;state:'approved'|'needs_review'|'unknown'|'detail_unavailable';conditions?:{condition:string}[];outcome?:string;citations?:Pin[];proposal_state?:string;protected?:{coverage:string;rows:{text:string}[]};excluded?:{coverage:string;rows:{text:string}[]};open_questions?:{coverage:string;rows:{text:string}[]}};
type Detail={state:'saved_case_detail';request:string;binding:Binding;case:{id:string;name:string;condition:string;outcome:string|null};review:Review};
type Passage={state:string;passage?:{reference:string;source_id:string;bytes:string;caption:string}};
const opaque=(value:unknown)=>typeof value==='string'&&/^[0-9a-f]{32}$/.test(value);
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
const call=async<T,>(value:Record<string,unknown>)=>{
  const request=crypto.randomUUID().replaceAll('-','');
  const reply=await invoke<T&{request:string}>('edit_draft',{operation:'read_overview',value:{...value,request}});
  if(reply.request!==request)throw Error('Unexpected response');
  return reply;
};
function browseRecords(data:Browse):ProductRecord[]{
  // The presentation index sorts and pages only the owner-scoped matching
  // names. It never represents draft text as current product knowledge.
  const missing={state:'missing',evidence:[]};
  return data.rows.map(row=>({id:row.id,revision:String(data.binding?.revision??0),label:row.name||'Untitled case',type:'decision',
    perspectives:{observed:missing,intended:missing,implemented:missing,verified:missing,measured:missing}}));
}

const REFRESHED_RESULTS='Saved results changed. Showing the first page of the current search.';
const REQUESTED_UNAVAILABLE='The saved case changed or is unavailable. Return to Search and select it again.';
class BrowseScopeChanged extends Error {}

export function LocalCaseBrowse({product,visible,onClose,requested}:{product:string;visible:boolean;onClose:()=>void;requested?:{caseId:string;receipt:string}}){
  const [data,setData]=useState<Browse>();
  const [draft,setDraft]=useState('');
  const [query,setQuery]=useState('');
  const [sort,setSort]=useState<Sort>('name-a-z');
  const [pages,setPages]=useState<(string|null)[]>([null]);
  const [selected,setSelected]=useState<Detail>();
  const [source,setSource]=useState<{pin:Pin;text:string}>();
  const [last,setLast]=useState<string>();
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState('');
  const serial=useRef(0), heading=useRef<HTMLHeadingElement>(null), results=useRef<HTMLDivElement>(null);
  const requestedOpened=useRef(false);
  const returnTo=useRef<'row'|'results'|'heading'|'source'|null>(null),sourceReturn=useRef<string|undefined>(undefined);
  const index=useMemo(()=>data?createProductIndex(browseRecords(data),JSON.stringify([data.product,data.snapshot,data.query])):null,[data]);
  const page=index?.read(emptyFilters,sort,pages.at(-1)??null);
  const rows=page?.state==='page'?page.rows:[];
  const next=page?.state==='page'?page.next:null;
  const current=(ticket:number)=>serial.current===ticket;
  async function read(search:string){
    const reply=await call<Browse>({scope:'current-case-browse',product,query:search});
    if(reply.state!=='saved_case_browse'||reply.product!==product||reply.query!==search||!Array.isArray(reply.rows)||reply.rows.length>50||
      new Set(reply.rows.map(r=>r.id)).size!==reply.rows.length||reply.rows.some(r=>!opaque(r.id)||typeof r.name!=='string'||(r.alias!==null&&typeof r.alias!=='string'))||
      !/^[0-9a-f]{64}$/.test(reply.snapshot)||typeof reply.partial!=='boolean'||(reply.binding!==null&&(!opaque(reply.binding.draft)||!opaque(reply.binding.receipt)||
      reply.binding.product!==product||!Number.isSafeInteger(reply.binding.revision)||reply.binding.revision<1))||(reply.binding===null&&reply.rows.length))throw Error('Invalid Browse scope');
    return reply;
  }
  async function detail(id:string,binding:Binding){
    const reply=await call<Detail>({scope:'current-case-browse-detail',...binding,case_id:id});
    if(reply.state!=='saved_case_detail'||!same(reply.binding,binding)||reply.case.id!==id||reply.review.case_id!==id||reply.review.name!==reply.case.name)throw Error('Invalid case scope');
    return reply;
  }
  function clear(message:string){setData(undefined);setPages([null]);setSelected(undefined);setSource(undefined);setLast(undefined);setMessage(message);}
  function accept(fresh:Browse,search:string,reset:boolean){
    if(reset||data?.snapshot!==fresh.snapshot){setData(fresh);setPages([null]);setLast(undefined);}
    setQuery(search);setMessage('');
  }
  async function search(value:string,reset=true){
    const ticket=++serial.current;setBusy(true);
    try{const fresh=await read(value);if(current(ticket))accept(fresh,value,reset);}
    catch{if(current(ticket))clear(requested?REQUESTED_UNAVAILABLE:'Could not read current saved cases. Try again.');}
    finally{if(current(ticket))setBusy(false);}
  }
  useEffect(()=>{
    if(visible){void search(query,false);}
    else{requestedOpened.current=false;setData(undefined);setPages([null]);setLast(undefined);setSelected(undefined);setSource(undefined);setBusy(false);returnTo.current=null;}
    return ()=>{serial.current++;};
    // Opening a hidden surface rechecks the same query before showing old results.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[product,visible]);
  useLayoutEffect(()=>{if(visible)heading.current?.focus();},[visible]);
  useLayoutEffect(()=>{
    if(!visible||busy||!returnTo.current)return;
    const action=returnTo.current;returnTo.current=null;
    if(action==='heading')heading.current?.focus();
    else if(action==='results')results.current?.focus();
    else if(action==='row'){
      const row=Array.from(results.current?.querySelectorAll('button[data-identity]')??[]).find(e=>(e as HTMLElement).dataset.identity===last) as HTMLElement|undefined;
      (row??results.current??heading.current)?.focus();
    }else{
      const button=Array.from(document.querySelectorAll<HTMLButtonElement>('.local-case-browse button[data-citation]')).find(e=>e.dataset.citation===sourceReturn.current);
      (button??heading.current)?.focus();
    }
  },[selected,source,pages,data,busy,visible,last]);
  async function checked(ticket:number){
    if(!data)throw Error('No current scope');
    const fresh=await read(query);
    if(!current(ticket))throw Error('Superseded');
    if(fresh.snapshot!==data.snapshot){
      returnTo.current=requested?'heading':'results';accept(fresh,query,true);setSelected(undefined);setSource(undefined);setMessage(requested?REQUESTED_UNAVAILABLE:REFRESHED_RESULTS);
      throw new BrowseScopeChanged();
    }
    return fresh;
  }
  async function move(to:(string|null)[]){
    const ticket=++serial.current;setBusy(true);setMessage('');
    try{await checked(ticket);if(current(ticket)){returnTo.current='results';setPages(to);setLast(undefined);}}
    catch(error){if(current(ticket)&&!(error instanceof BrowseScopeChanged))clear('Could not recheck the saved results. Try again.');}
    finally{if(current(ticket))setBusy(false);}
  }
  async function open(id:string){
    const ticket=++serial.current;setBusy(true);setMessage('');
    try{const fresh=await checked(ticket);if(!fresh.binding||!fresh.rows.some(r=>r.id===id)||(requested&&fresh.binding.receipt!==requested.receipt))throw Error('Case unavailable');
      const reply=await detail(id,fresh.binding);if(reply.case.name!==fresh.rows.find(r=>r.id===id)?.name)throw Error('Case name changed');await checked(ticket);
      if(current(ticket)){returnTo.current='heading';setSelected(reply);setLast(id);}}
    catch(error){if(current(ticket)&&!(error instanceof BrowseScopeChanged))clear(requested?REQUESTED_UNAVAILABLE:'Could not recheck the selected case. Try again.');}
    finally{if(current(ticket))setBusy(false);}
  }
  async function back(){
    const ticket=++serial.current;setBusy(true);setSource(undefined);setMessage('');
    try{await checked(ticket);if(current(ticket)){returnTo.current='row';setSelected(undefined);}}
    catch(error){if(current(ticket)&&!(error instanceof BrowseScopeChanged))clear('Could not recheck the saved results. Try again.');}
    finally{if(current(ticket))setBusy(false);}
  }
  async function inspect(pin:Pin){
    if(!selected)return;
    const ticket=++serial.current;setBusy(true);setMessage('');
    try{await checked(ticket);
      const reply=await invoke<Passage>('edit_draft',{operation:'read_evidence',value:{reference:pin.reference,start_line:pin.start_line,end_line:pin.end_line}});
      const p=reply.passage;
      if(reply.state!=='passage'||!p||p.reference!==pin.reference||p.source_id!==pin.source_id||p.caption!==pin.caption)throw Error('Exact citation unavailable');
      const bytes=Uint8Array.from(atob(p.bytes),c=>c.charCodeAt(0));
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
      const fresh=await detail(selected.case.id,selected.binding);await checked(ticket);
      if(digest!==pin.digest||!same(fresh.review,selected.review)||!same(fresh.case,selected.case))throw Error('Citation changed');
      if(current(ticket)){returnTo.current='heading';sourceReturn.current=JSON.stringify(pin);setSource({pin,text:new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)});}
    }catch(error){if(current(ticket)&&!(error instanceof BrowseScopeChanged)){setSelected(undefined);setSource(undefined);setMessage('The exact current citation changed or is unavailable. No other source was opened.');returnTo.current='row';}}
    finally{if(current(ticket))setBusy(false);}
  }
  async function closeSource(){
    if(!selected)return;const ticket=++serial.current;setBusy(true);setMessage('');
    try{await checked(ticket);const refreshed=await detail(selected.case.id,selected.binding);await checked(ticket);
      if(!same(refreshed.review,selected.review)||!same(refreshed.case,selected.case))throw Error('Review changed');
      if(current(ticket)){returnTo.current='source';setSource(undefined);}}
    catch(error){if(current(ticket)&&!(error instanceof BrowseScopeChanged)){setSelected(undefined);setSource(undefined);setMessage('The case or citation changed. Reopen the saved case to review it.');returnTo.current='row';}}
    finally{if(current(ticket))setBusy(false);}
  }
  useEffect(()=>{
    if(!visible||!requested||requestedOpened.current||!data||busy)return;
    requestedOpened.current=true;
    if(data.binding?.receipt!==requested.receipt||!data.rows.some(row=>row.id===requested.caseId)){
      setMessage(REQUESTED_UNAVAILABLE);
      heading.current?.focus();
      return;
    }
    void open(requested.caseId);
  },[visible,requested,data,busy]);
  function closeRequested(){serial.current++;setSelected(undefined);setSource(undefined);onClose();}
  return <section className="pb-product-explorer local-case-browse" aria-labelledby="local-browse-title">
    <div className="explorer-heading"><h2 id="local-browse-title" ref={heading} tabIndex={-1}>{source?source.pin.caption:selected?selected.case.name||'Untitled case':requested?'Saved product case':'Product overview'}</h2></div>
    {busy&&<p role="status">Checking current saved cases…</p>}{message&&<p role={message===REFRESHED_RESULTS?'status':'alert'}>{message}</p>}
    {!selected&&requested&&<>{!message&&!busy&&<p role="status">Opening saved case…</p>}<button className="quiet" onClick={closeRequested}>Return to previous view</button></>}
    {!selected&&!requested&&<>
      <form className="explorer-filter" onSubmit={e=>{e.preventDefault();void search(draft);}}>
        <div><label id="local-browse-search-label" htmlFor="local-browse-search">Search saved cases</label><input id="local-browse-search" aria-labelledby="local-browse-search-label" value={draft} onChange={e=>setDraft(e.target.value)} placeholder="Name or reviewed alias" maxLength={160}/></div>
        <button type="submit" className="quiet" disabled={busy}>Apply filters</button>
        <button type="button" className="quiet" disabled={busy} onClick={()=>{setDraft('');void search('');}}>Reset filters</button>
      </form>
      <div className="explorer-toolbar"><label id="local-browse-sort-label" htmlFor="local-browse-sort">Sort</label><select id="local-browse-sort" aria-labelledby="local-browse-sort-label" disabled={busy} value={sort} onChange={e=>{setSort(e.target.value as Sort);setPages([null]);setLast(undefined);}}><option value="name-a-z">Name A–Z</option><option value="name-z-a">Name Z–A</option></select></div>
      {data?.query&&<p className="explorer-unknown">Search: {data.query}</p>}
      {data?.partial&&<p role="status">Reviewed aliases could not be fully checked. Name matches only.</p>}
      {data&&<div ref={results} role="region" tabIndex={-1} aria-label="Product search results" className="explorer-results">
        <p role="status">{rows.length?`Page ${pages.length} · ${rows.length} saved cases${next?' · more results available':''}`:'No saved cases match this search.'}</p>
        <ul className="explorer-records">{rows.map(({record})=>{const row=data.rows.find(r=>r.id===record.id)!;return <li key={record.id}>
          <button disabled={busy} className="quiet" aria-label={record.label+' · Saved case'+(row.alias?' · Reviewed alias: '+row.alias:'')} data-identity={record.id} aria-current={last===record.id||undefined} onClick={()=>void open(record.id)}><strong>{record.label}</strong><span>Saved case{row.alias?' · Reviewed alias: '+row.alias:''}</span></button>
        </li>;})}</ul>
      </div>}
      <nav aria-label="Result pages" className="explorer-pages"><button className="quiet" disabled={busy||pages.length<2} onClick={()=>void move(pages.slice(0,-1))}>Previous page</button><button className="quiet" disabled={busy||!next} onClick={()=>next&&void move([...pages,next])}>Next page</button></nav>
      <button className="quiet" onClick={()=>{serial.current++;setSelected(undefined);setSource(undefined);onClose();}}>Return to workspace</button>
    </>}
    {selected&&!source&&<article className="explorer-detail">
      <h3>Saved draft · not an approval</h3><dl><dt>Condition</dt><dd>{selected.case.condition||'Not recorded.'}</dd><dt>Proposed outcome</dt><dd>{selected.case.outcome||'Not recorded.'}</dd></dl>
      {selected.review.state==='approved'?<><h3>Approved baseline</h3><dl><dt>Approved conditions</dt><dd>{selected.review.conditions?.map((c,i)=><p key={i}>{c.condition}</p>)}</dd><dt>Approved outcome</dt><dd>{selected.review.outcome}</dd><dt>Protection fulfillment</dt><dd>Unverified.</dd></dl>
        <p>{selected.review.proposal_state==='outcome_changed'?'The saved outcome differs from the approved baseline.':selected.review.proposal_state==='unknown'?'The draft cannot be compared with this baseline.':'The saved outcome matches the approved baseline.'}</p>
        {([['Protected behavior',selected.review.protected],['Exclusions',selected.review.excluded],['Open questions',selected.review.open_questions]] as const).map(([label,group])=><section key={label} aria-label={label}><h4>{label}</h4>{group?.rows.length?group.rows.map((row,i)=><p key={i}>{row.text}</p>):<p>{group?.coverage==='none'?'None recorded.':'Not established.'}</p>}</section>)}
        {selected.review.citations?.map(pin=><button key={JSON.stringify(pin)} data-citation={JSON.stringify(pin)} className="quiet" disabled={busy} onClick={()=>void inspect(pin)}>Read source: {pin.caption}</button>)}
      </>:<p role="status">{selected.review.state==='needs_review'?'Earlier approval needs review. Old intent and citations withheld.':selected.review.state==='detail_unavailable'?'Reviewed detail exceeds this view’s limit.':'No current approved baseline was established for this case.'}</p>}
      <button className="quiet" disabled={busy} onClick={()=>requested?closeRequested():void back()}>{requested?'Return to previous view':'Back to results'}</button>
    </article>}
    {selected&&source&&<section className="explorer-proof" aria-label="Exact approved source"><pre role="region" tabIndex={0} aria-label="Exact approved source text">{source.text}</pre><button className="quiet" disabled={busy} onClick={()=>void closeSource()}>Back to product record</button></section>}
  </section>;
}
