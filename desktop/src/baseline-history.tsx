import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './baseline-history.css';

type HistoryRow={version:number;receipt:string;recorded_at:string;draft_revision:number;effective_from:string;
  effective_end:{state:'open'|'unknown'}|{state:'at';at:string}};
type Reply={state:'approval_history';product:string;case_id:string;versions:HistoryRow[];more:boolean};
const utc=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:'UTC'});
function format(value:string){
  const instant=new Date(value);
  return Number.isFinite(instant.getTime())?utc.format(instant)+' UTC':'Date unavailable';
}
function DateTime({value}:{value:string}){return <time dateTime={value}>{format(value)}</time>;}
function valid(entry:HistoryRow){
  return entry&&Number.isSafeInteger(entry.version)&&entry.version>0&&Number.isSafeInteger(entry.draft_revision)&&
    entry.draft_revision>0&&/^[a-f0-9]{32}$/.test(entry.receipt)&&
    Number.isFinite(Date.parse(entry.recorded_at))&&Number.isFinite(Date.parse(entry.effective_from))&&
    (entry.effective_end?.state==='open'||entry.effective_end?.state==='unknown'||
      (entry.effective_end?.state==='at'&&Number.isFinite(Date.parse(entry.effective_end.at))));
}

export function BaselineHistory({product,caseId,onClose}:{product:string;caseId:string;onClose:()=>void}){
  const label=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<Reply|'pending'|'unavailable'>('pending');
  const [revealed,setRevealed]=useState<string>();
  useEffect(()=>{
    let active=true;
    invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_baseline_history',value:{product,case_id:caseId}})
      .then(result=>{
        if(!active)return;
        if(result?.state!=='approval_history'||result.product!==product||result.case_id!==caseId||
            !Array.isArray(result.versions)||!result.versions.length||result.versions.length>20||
            !result.versions.every(valid)){setState('unavailable');return;}
        setState(result);
      }).catch(()=>{if(active)setState('unavailable');});
    return ()=>{active=false;};
  },[product,caseId]);
  useEffect(()=>{heading.current?.focus();},[]);
  return <section className="baseline-history" aria-labelledby={label} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <header><h4 id={label} ref={heading} tabIndex={-1}>Approval history</h4></header>
    {state==='pending'?<p role="status">Reading approval history…</p>:state==='unavailable'?
      <p role="status">No approval history is available for this case.</p>:<>
      <p>Past approvals are kept here even if their evidence changes. This list does not establish what applies now.</p>
      <ol>{state.versions.map(row=>{
        const detail=label+'-revision-'+row.version, expanded=revealed===row.receipt,n='baseline '+row.version;
        return <li key={row.receipt}>
          <h5>Approved {n}</h5>
          <p>Recorded <DateTime value={row.recorded_at}/> · Draft {row.draft_revision}</p>
          <p>Applies from <DateTime value={row.effective_from}/>{row.effective_end.state==='at'?
            <> to <DateTime value={row.effective_end.at}/></>:row.effective_end.state==='unknown'?' · End unknown':' · No planned end'}</p>
          <button className="quiet" type="button" aria-controls={detail} aria-expanded={expanded}
            onClick={()=>setRevealed(expanded?undefined:row.receipt)}>{expanded?'Hide':'Show'} receipt for {n}</button>
          <p id={detail} hidden={!expanded}><code>{row.receipt}</code></p>
        </li>;
      })}</ol>
      {state.more&&<p>Only the 20 most recent approvals are shown.</p>}
    </>}
    <button className="quiet" type="button" onClick={onClose}>Close approval history</button>
  </section>;
}
