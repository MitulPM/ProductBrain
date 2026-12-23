import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './baseline-history.css';
import { HistoricalCitations, validHistoricalCitations, type HistoricalCitation } from './historical-citations';
import {HistoricalMemos} from './historical-memos';
import {HistoricalCorrections} from './historical-corrections';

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
  </dl><HistoricalCitations key={state.receipt} version={state.version} citations={state.citations}/>
    <HistoricalCorrections key={state.receipt} scope={state}/></>;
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
  return <div className="baseline-history__decision" role="region" aria-label={`Recorded decision for baseline ${state.version}`}>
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

type Cutoffs={recorded_at:string;effective_at:string};
type AsOfReply=Reply&{cutoffs:Cutoffs;historical_applicability:'unknown'|'not_applicable'|'recorded_interval'};
function exactUTC(text:string){
  const match=/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z$/.exec(text);
  return match&&Number.isFinite(Date.parse(text))?match[1]+'.'+(match[2]??'').padEnd(6,'0')+'Z':null;
}
function HistoricalCutoffs({product,caseId,onClose}:{product:string;caseId:string;onClose:(receipt?:string)=>void}){
  const [recorded,setRecorded]=useState(''),[effective,setEffective]=useState('');
  const [result,setResult]=useState<AsOfReply|'pending'|'unavailable'|null>(null);
  const token=useRef(0),id=useId(),heading=useRef<HTMLHeadingElement>(null),lastValid=useRef<string|undefined>(undefined);
  useEffect(()=>{heading.current?.focus();return ()=>{token.current++;};},[]);
  function clear(){token.current++;setResult(null);}
  async function run(){
    const recorded_at=exactUTC(recorded),effective_at=exactUTC(effective);
    const own=++token.current;
    if(!recorded_at||!effective_at){setResult('unavailable');return;}
    setResult('pending');
    try{
      const reply=await invoke<AsOfReply>('edit_draft',{operation:'read_baseline_history',
        value:{product,case_id:caseId,recorded_at,effective_at}});
      if(own!==token.current)return;
      const accepted=reply?.state==='approval_history'&&reply.product===product&&reply.case_id===caseId&&
        reply.cutoffs?.recorded_at===recorded_at&&reply.cutoffs?.effective_at===effective_at&&
        Array.isArray(reply.versions)&&reply.versions.length===1&&reply.versions.every(valid)&&
        ['unknown','not_applicable','recorded_interval'].includes(reply.historical_applicability)?reply:'unavailable';
      if(accepted!=='unavailable')lastValid.current=accepted.versions[0].receipt;
      setResult(accepted);
    }catch{if(own===token.current)setResult('unavailable');}
  }
  return <section aria-labelledby={id} className="baseline-history__cutoffs">
    <h5 id={id} ref={heading} tabIndex={-1}>Historical cutoffs</h5>
    <p>Enter both exact UTC timestamps (YYYY-MM-DDTHH:mm:ssZ). The recorded cutoff excludes later decisions; the effective cutoff considers when a decision was meant to apply.</p>
    <label htmlFor={id+"-recorded"}>Recorded cutoff (UTC)</label><input id={id+"-recorded"} aria-label="Recorded cutoff (UTC)" type="text" value={recorded} onChange={e=>{setRecorded(e.target.value);clear();}}/>
    <label htmlFor={id+"-effective"}>Effective cutoff (UTC)</label><input id={id+"-effective"} aria-label="Effective cutoff (UTC)" type="text" value={effective} onChange={e=>{setEffective(e.target.value);clear();}}/>
    <button className="quiet" type="button" disabled={!exactUTC(recorded)||!exactUTC(effective)} onClick={()=>void run()}>Read historical cutoff</button>
    {result==='pending'?<p role="status">Reading exact historical interval…</p>:result==='unavailable'?
      <p role="status">No matching recorded approval is available for these cutoffs.</p>:result&&<>
      <p role="status">{result.historical_applicability==='recorded_interval'?'Recorded interval includes the effective cutoff.':
        result.historical_applicability==='unknown'?'Applicability at this cutoff is unknown.':'The recorded interval had ended at this cutoff.'}</p>
      <p className="history-event-kind">Owner approval</p><p>Recorded baseline {result.versions[0].version}</p><p><code>{result.versions[0].receipt}</code></p>
      <HistoricalDecision key={result.versions[0].receipt} product={product} caseId={caseId} row={result.versions[0]}/>
    </>}
    <button className="quiet" type="button" onClick={()=>onClose(lastValid.current)}>Return to approval history</button>
  </section>;
}

export function BaselineHistory(props:{product:string;caseId:string;onClose:()=>void}){
  return <ScopedHistory key={JSON.stringify([props.product,props.caseId])} {...props}/>;
}

function ScopedHistory({product,caseId,onClose}:{product:string;caseId:string;onClose:()=>void}){
  const label=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<Reply|'pending'|'unavailable'>('pending');
  const [reloadEpoch,setReloadEpoch]=useState(0);
  const [revealed,setRevealed]=useState<string>();
  const [decision,setDecision]=useState<string>();
  const [cutoffs,setCutoffs]=useState(false),cutoffOpener=useRef<HTMLButtonElement>(null),restoreCutoff=useRef(false);
  useLayoutEffect(()=>{
    if(!cutoffs&&restoreCutoff.current&&state!=='pending'){
      restoreCutoff.current=false;
      (cutoffOpener.current??heading.current)?.focus();
    }
  },[cutoffs,state]);
  function returnToNow(receipt?:string){
    // Returning changes the time view, not the owner decision. Do not
    // redisplay a stale list that was loaded before the cutoff inspection.
    restoreCutoff.current=true;setCutoffs(false);setState('pending');
    if(receipt)setDecision(receipt);
    setReloadEpoch(value=>value+1);
  }
  useEffect(()=>{
    let active=true;
    invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_baseline_history',value:{product,case_id:caseId}})
      .then(result=>{
        if(!active)return;
        if(result?.state!=='approval_history'||result.product!==product||result.case_id!==caseId||
            !Array.isArray(result.versions)||!result.versions.length||result.versions.length>20||
            !result.versions.every(valid)){setState('unavailable');return;}
        setDecision(value=>result.versions.some(row=>row.receipt===value)?value:undefined);
        setState(result);
      }).catch(()=>{if(active)setState('unavailable');});
    return ()=>{active=false;};
  },[product,caseId,reloadEpoch]);
  useEffect(()=>{heading.current?.focus();},[]);
  return <section className="baseline-history" aria-labelledby={label} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <header><h4 id={label} ref={heading} tabIndex={-1}>Approval history</h4></header>
    {state==='pending'?<p role="status">Reading approval history…</p>:state==='unavailable'?
      <p role="status">No approval history is available for this case.</p>:<>
      <p>Past approvals are kept here even if their evidence changes. This list does not establish what applies now.</p>
      {cutoffs?<HistoricalCutoffs product={product} caseId={caseId} onClose={returnToNow}/>:<>
      <button className="quiet" type="button" ref={cutoffOpener} onClick={()=>setCutoffs(true)}>Select historical cutoffs</button>
      <ol>{state.versions.map((row,index)=>{
        const candidate=state.versions[index+1];
        const previous=candidate?.version===row.version-1&&candidate.receipt!==row.receipt?candidate:undefined;
        const detail=label+'-revision-'+row.version, expanded=revealed===row.receipt,n='baseline '+row.version;
        return <li key={row.receipt}>
          <h5>Approved {n}</h5>
          <p className="history-event-kind">Owner approval</p><p>Recorded <DateTime value={row.recorded_at}/> · Draft {row.draft_revision}</p>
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
    </>}
    <HistoricalMemos product={product} caseId={caseId}/>
    <button className="quiet" type="button" onClick={onClose}>Close approval history</button>
  </section>;
}
