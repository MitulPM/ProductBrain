import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './baseline-history.css';
import { HistoricalCitations, validHistoricalCitations, type HistoricalCitation } from './historical-citations';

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

type Items={state:'recorded'|'none'|'unknown';items:string[]};
type Snapshot={state:'historical_decision';product:string;case_id:string;receipt:string;version:number;
  outcome:string;conditions:Record<string,string>[];protections:Items;exclusions:Items;questions:Items;citations:HistoricalCitation[]};
function RecordedItems({title,value}:{title:string;value:Items}){
  return <><dt>{title}</dt><dd>{value.state==='recorded'?<ul>{value.items.map((text,index)=><li key={index}>{text}</li>)}</ul>:
    value.state==='none'?'The owner recorded none.':'Not established.'}</dd></>;
}

function validItems(value:Items){
  return value&&['recorded','none','unknown'].includes(value.state)&&
    Array.isArray(value.items)&&value.items.every(item=>typeof item==='string');
}

function readRecorded(product:string,caseId:string,row:HistoryRow){
  return invoke<Snapshot|{state:'unavailable'}>('edit_draft',{operation:'read_historical_decision',
      value:{product,case_id:caseId,receipt:row.receipt}}).then(reply=>
    reply?.state==='historical_decision'&&reply.product===product&&reply.case_id===caseId&&
      reply.receipt===row.receipt&&reply.version===row.version&&typeof reply.outcome==='string'&&
      Array.isArray(reply.conditions)&&reply.conditions.every(group=>group&&typeof group==='object'&&
        !Array.isArray(group)&&Object.values(group).every(value=>typeof value==='string'))&&
      [reply.protections,reply.exclusions,reply.questions].every(validItems)&&
      validHistoricalCitations(reply.citations)?reply:null);
}

function RecordedDecision({state}:{state:Snapshot}){
  return <><dl><dt>Approved outcome</dt><dd>{state.outcome}</dd>
    <dt>When it was meant to apply</dt><dd>{state.conditions.map((group,index)=><p key={index}>
      {Object.entries(group).map(([key,value])=>key==='condition'?value:`${key}: ${value}`).join(' · ')}</p>)}</dd>
    <RecordedItems title="Protected behavior" value={state.protections}/>
    <RecordedItems title="Excluded" value={state.exclusions}/>
    <RecordedItems title="Open questions" value={state.questions}/>
  </dl><HistoricalCitations key={state.receipt} version={state.version} citations={state.citations}/></>;
}

function HistoricalComparison({product,caseId,row,previous,onClose}:{
  product:string;caseId:string;row:HistoryRow;previous:HistoryRow;onClose:()=>void;
}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [pair,setPair]=useState<[Snapshot,Snapshot]|'pending'|'unavailable'>('pending');
  useEffect(()=>{
    heading.current?.focus();
    let active=true;
    void Promise.all([readRecorded(product,caseId,previous),readRecorded(product,caseId,row)])
      .then(([earlier,later])=>{if(active)setPair(earlier&&later?[earlier,later]:'unavailable');})
      .catch(()=>{if(active)setPair('unavailable');});
    return ()=>{active=false;};
  },[product,caseId,previous,row]);
  return <section aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){
      event.preventDefault();event.stopPropagation();onClose();
    }
  }}>
    <h6 id={id} ref={heading} tabIndex={-1}>Compare recorded baselines</h6>
    <p>Both decisions are historical. This comparison does not establish what applies now.</p>
    {pair==='pending'?<p role="status">Reading both recorded decisions…</p>:pair==='unavailable'?
      <p role="status">Both exact recorded decisions are needed. No comparison is shown.</p>:
      <div className="baseline-history__pair">{pair.map((item,index)=><section aria-label={`Recorded baseline ${item.version}`} key={item.receipt}>
        <h6>{index===0?'Previous':'Selected'} baseline {item.version}</h6>
        <RecordedDecision state={item}/>
      </section>)}</div>}
    <button className="quiet" type="button" onClick={onClose}>Back to recorded decision</button>
  </section>;
}

function HistoricalDecision({product,caseId,row,previous}:{product:string;caseId:string;row:HistoryRow;previous?:HistoryRow}){
  const [state,setState]=useState<Snapshot|'pending'|'unavailable'>('pending');
  const [compare,setCompare]=useState(false);
  const opener=useRef<HTMLButtonElement>(null);
  const returnFocus=useRef(false);
  useEffect(()=>{
    let active=true;
    void readRecorded(product,caseId,row)
      .then(reply=>{if(active)setState(reply??'unavailable');})
      .catch(()=>{if(active)setState('unavailable');});
    return ()=>{active=false;};
  },[product,caseId,row]);
  useEffect(()=>{
    if(!compare&&returnFocus.current){
      returnFocus.current=false;opener.current?.focus();
    }
  },[compare]);
  if(state==='pending')return <p role="status">Reading the recorded decision…</p>;
  if(state==='unavailable')return <p role="status">This exact recorded decision could not be read.</p>;
  return <div className="baseline-history__decision">
    {compare&&previous?<HistoricalComparison product={product} caseId={caseId} row={row} previous={previous}
      onClose={()=>{returnFocus.current=true;setCompare(false);}}/>:<>
      <p>Historical decision. It does not establish what applies now.</p>
      <RecordedDecision state={state}/>
      {previous&&<button className="quiet" type="button" ref={opener} onClick={()=>setCompare(true)}>
        Compare with previous recorded baseline
      </button>}
    </>}
  </div>;
}

export function BaselineHistory(props:{product:string;caseId:string;onClose:()=>void}){
  return <ScopedHistory key={JSON.stringify([props.product,props.caseId])} {...props}/>;
}

function ScopedHistory({product,caseId,onClose}:{product:string;caseId:string;onClose:()=>void}){
  const label=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<Reply|'pending'|'unavailable'>('pending');
  const [revealed,setRevealed]=useState<string>();
  const [decision,setDecision]=useState<string>();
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
      <ol>{state.versions.map((row,index)=>{
        const candidate=state.versions[index+1];
        const previous=candidate?.version===row.version-1&&candidate.receipt!==row.receipt?candidate:undefined;
        const detail=label+'-revision-'+row.version, expanded=revealed===row.receipt,n='baseline '+row.version;
        return <li key={row.receipt}>
          <h5>Approved {n}</h5>
          <p>Recorded <DateTime value={row.recorded_at}/> · Draft {row.draft_revision}</p>
          <p>Applies from <DateTime value={row.effective_from}/>{row.effective_end.state==='at'?
            <> to <DateTime value={row.effective_end.at}/></>:row.effective_end.state==='unknown'?' · End unknown':' · No planned end'}</p>
          <button className="quiet" type="button" aria-controls={detail} aria-expanded={expanded}
            onClick={()=>setRevealed(expanded?undefined:row.receipt)}>{expanded?'Hide':'Show'} receipt for {n}</button>
          <p id={detail} hidden={!expanded}><code>{row.receipt}</code></p>
          <button className="quiet" type="button" aria-controls={detail+'-decision'} aria-expanded={decision===row.receipt}
            onClick={()=>setDecision(value=>value===row.receipt?undefined:row.receipt)}>
            {decision===row.receipt?'Hide decision for':'Read decision for'} {n}
          </button>
          <div id={detail+'-decision'} hidden={decision!==row.receipt}>{decision===row.receipt&&
            <HistoricalDecision key={row.receipt} product={product} caseId={caseId} row={row} previous={previous}/>}</div>
        </li>;
      })}</ol>
      {state.more&&<p>Only the 20 most recent approvals are shown.</p>}
    </>}
    <button className="quiet" type="button" onClick={onClose}>Close approval history</button>
  </section>;
}
