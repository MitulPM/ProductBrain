import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ChevronRight} from 'lucide-react';
import {InvestigationPreview} from './investigation-preview';
import {LocalInvestigationDrain} from './local-investigation-drain';
import './pending-investigations.css';
type Scope={product:string;draft:string;revision:number;case:string;receipt:string};
type Row={id:string;receipt:string;revision:number;case:string;state:'current'|'historical'};
type Packet=Row&{packet:string;question:string;packet_sha256:string};
type List={state:'pending_investigations';request:string;binding:Scope;partial:boolean;rows:Row[]};
type Detail={state:'pending_investigation';request:string;binding:Scope;partial:false;packet:Packet};
const QUESTION='Find the most consequential gap in this case and name one behavior that should stay unchanged. If there is no gap, say so. Treat the draft as context, not approval.';
const scopeKeys=['product','draft','revision','case','receipt'] as const;
const exactKeys=(value:object,keys:readonly string[])=>Object.keys(value).sort().join(',')===[...keys].sort().join(',');
const isRow=(value:Row,scope:Scope)=>!!value&&/^investigation-[0-9a-f]{64}$/.test(value.id)&&/^[0-9a-f]{64}$/.test(value.receipt)&&
  typeof value.case==='string'&&value.case.length>0&&new TextEncoder().encode(value.case).length<=512&&
  Number.isSafeInteger(value.revision)&&value.revision>=1&&value.revision<=scope.revision&&
  value.state===(value.revision===scope.revision?'current':'historical');
const sameScope=(value:Scope,scope:Scope)=>!!value&&exactKeys(value,scopeKeys)&&scopeKeys.every(key=>value[key]===scope[key]);
export function PendingInvestigations({scope}:{scope:Scope}){
  const [opened,setOpened]=useState(false),[list,setList]=useState<List|'checking'|'unavailable'>('checking');
  const [selected,setSelected]=useState<Packet|'checking'|'unavailable'|null>(null);
  const [selectedId,setSelectedId]=useState('');
  const id=useId(),opener=useRef<HTMLButtonElement>(null),heading=useRef<HTMLHeadingElement>(null),packetHead=useRef<HTMLHeadingElement>(null);
  const rowButtons=useRef(new Map<string,HTMLButtonElement>()),epoch=useRef(0),restore=useRef<'opener'|'row'|null>(null);
  useEffect(()=>()=>{epoch.current++;},[]);
  useLayoutEffect(()=>{
    const present=(node:HTMLElement|null)=>{if(node){node.focus({preventScroll:true});node.scrollIntoView({block:'start',inline:'nearest'});}};
    if(!opened&&restore.current==='opener'){restore.current=null;opener.current?.focus();}
    else if(opened&&selected===null){
      if(restore.current==='row'){restore.current=null;(rowButtons.current.get(selectedId)??heading.current)?.focus();}
      else if(document.activeElement===opener.current||list==='checking')present(heading.current);
    }
    else if(opened&&selected==='checking')present(heading.current);
    else if(opened&&selected!==null&&document.activeElement===heading.current)present(packetHead.current);
  },[opened,selected,list,selectedId]);
  async function load(){
    const ticket=++epoch.current,request=crypto.randomUUID().replaceAll('-','');
    setList('checking');setSelected(null);
    try{
      const reply=await invoke<List>('edit_draft',{operation:'read_overview',value:{scope:'pending-investigations',request,...scope}});
      if(ticket!==epoch.current)return;
      setList(reply?.state==='pending_investigations'&&reply.request===request&&sameScope(reply.binding,scope)&&
        typeof reply.partial==='boolean'&&Array.isArray(reply.rows)&&reply.rows.length<=20&&
        reply.rows.every(row=>isRow(row,scope)&&exactKeys(row,['id','receipt','revision','case','state']))&&
        new Set(reply.rows.map(row=>row.id)).size===reply.rows.length?reply:'unavailable');
    }catch{if(ticket===epoch.current)setList('unavailable');}
  }
  async function inspect(row:Row){
    const ticket=++epoch.current,request=crypto.randomUUID().replaceAll('-','');
    setSelectedId(row.id);setSelected('checking');
    try{
      const reply=await invoke<Detail>('edit_draft',{operation:'read_overview',value:{scope:'pending-investigation',request,...scope,id:row.id}});
      if(ticket!==epoch.current)return;
      const p=reply?.packet;
      if(!(reply?.state==='pending_investigation'&&reply.request===request&&sameScope(reply.binding,scope)&&reply.partial===false&&
        isRow(p,scope)&&exactKeys(p,['id','receipt','revision','case','state','packet','question','packet_sha256'])&&
        (Object.keys(row) as (keyof Row)[]).every(key=>row[key]===p[key])&&p.question===QUESTION&&
        typeof p.packet==='string'&&/^[0-9a-f]{64}$/.test(p.packet_sha256)&&new TextEncoder().encode(p.packet).length<=12000)){
        setSelected('unavailable');return;
      }
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(p.packet))),n=>n.toString(16).padStart(2,'0')).join('');
      if(ticket===epoch.current)setSelected(digest===p.packet_sha256?p:'unavailable');
    }catch{if(ticket===epoch.current)setSelected('unavailable');}
  }
  function close(){epoch.current++;restore.current='opener';setOpened(false);setSelected(null);setList('checking');}
  function back(){epoch.current++;restore.current='row';setSelected(null);}
  if(!opened)return <button className="quiet" type="button" ref={opener} onClick={()=>{setOpened(true);void load();}}>Pending local investigations</button>;
  return <section aria-labelledby={id} className="pending-investigations" onKeyDown={event=>{
      if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();selected!==null?back():close();}
    }}>
    <h3 id={id} ref={heading} tabIndex={-1}>Pending local investigations</h3>
    {selected===null&&<p className="investigation-meta">Saved locally, nothing sent. Direct launch is unavailable.</p>}
    {selected==='checking'?<p role="status">Reopening exact saved packet…</p>:selected==='unavailable'?<>
      <h4 ref={packetHead} tabIndex={-1}>Packet unavailable</h4><p role="status">This exact saved packet could not be verified.</p>
      <button className="quiet" type="button" onClick={back}>Back to pending investigations</button></>:
    selected?.state==='current'?<InvestigationPreview title={selected.case} context={`Saved case · Revision ${selected.revision}`}
      titleRef={packetHead} packet={selected.packet} task={selected.question} onClose={back}
      exportScope={{...scope,id:selected.id,packet_receipt:selected.receipt}}/>:
    selected?.state==='historical'?<>
      <h4 ref={packetHead} tabIndex={-1}>{selected.case} · Earlier saved revision {selected.revision}</h4>
      <p>Historical local packet. It is not current context. Prepare a fresh investigation before any transfer.</p>
      <pre role="region" aria-label="Earlier investigation Markdown" tabIndex={0} className="historical-citation__quote">{selected.packet}</pre>
      <button className="quiet" type="button" onClick={back}>Back to pending investigations</button>
    </>:list==='checking'?<p role="status">Checking saved local packets…</p>:list==='unavailable'?<>
      <p role="status">The retained local packets could not be verified.</p><button className="quiet" type="button" onClick={()=>void load()}>Try again</button>
    </>:<>
      {list.rows.length===0?<p>No pending local investigations for this saved case.</p>:<ul className="pending-investigations__list">{list.rows.map(row=><li key={row.id}>
        <button className="quiet" type="button" ref={node=>{if(node)rowButtons.current.set(row.id,node);else rowButtons.current.delete(row.id);}}
          onClick={()=>void inspect(row)}><span>{row.state==='current'?'Reopen local packet':'Read earlier local packet'} · Revision {row.revision}</span><ChevronRight size={16} aria-hidden="true"/></button>
      </li>)}</ul>}
      {list.partial&&<p>Showing up to 20 recent retained packets. Earlier packets remain stored.</p>}
    </>}
    {selected===null&&<LocalInvestigationDrain scope={scope} onDrained={()=>void load()}/>}
    {selected===null&&<button className="quiet" type="button" onClick={close}>Close pending investigations</button>}
  </section>;
}
