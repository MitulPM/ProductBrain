import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './observed-build-reports.css';

type Status='pass'|'mismatch'|'missing'|'conflicting'|'stale';
type Check={id:'billing'|'comment';expected:boolean|number;unit:string;status:Status;
  observations:{value:boolean|number;observed_at:number;source:string}[];more_observations:boolean};
type Run={run:string;receipt:string;recorded_at:number;environment:string;artifact_digest:string;checks:Check[];all_pass:boolean};
type Reply={state:'build_reports';runs:Run[];more:boolean};
type Scope={product:string;case_id:string;baseline_receipt:string;check_receipt:string};
const LABEL:Record<Status,string>={pass:'Matched',mismatch:'Mismatch',missing:'Unverified',conflicting:'Conflicting',stale:'Out of date'};
const FEEDBACK={billing:'Paid seats',comment:'Guest comment'};
const display=(value:boolean|number)=>typeof value==='boolean'?(value?'Persisted':'Did not persist'):String(value);
const id32=/^[a-f0-9]{32}$/;
const id64=/^[a-f0-9]{64}$/;
const mismatch=(run:Run)=>run.checks.some(check=>check.status==='mismatch');
const date=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:'UTC'});
function current(value:Reply):boolean{
  return Array.isArray(value.runs)&&value.runs.length<=16&&value.runs.every(row=>
    id32.test(row.run)&&id32.test(row.receipt)&&id64.test(row.artifact_digest)&&typeof row.environment==='string'&&
    Number.isFinite(new Date(row.recorded_at).getTime())&&row.checks?.length===2&&
    row.checks.every(check=>(check.id==='billing'||check.id==='comment')&&Object.hasOwn(LABEL,check.status)&&
      (typeof check.expected==='boolean'||typeof check.expected==='number')&&Array.isArray(check.observations)&&check.observations.length<=6&&
      check.observations.every(row=>row&&typeof row.source==='string'&&typeof row.observed_at==='number'&&
        Number.isFinite(new Date(row.observed_at).getTime())&&
        (check.id==='comment'?typeof row.value==='boolean':typeof row.value==='number'&&Number.isFinite(row.value)))));
}

export function ObservedBuildReports({scope,onClose}:{scope:Scope;onClose:()=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<Reply|'pending'|'unavailable'>('pending');
  const [expanded,setExpanded]=useState<string>();
  useEffect(()=>{
    let alive=true;
    void invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_build_verification_history',value:scope})
      .then(value=>{if(alive)setState(value?.state==='build_reports'&&current(value)?value:'unavailable');})
      .catch(()=>{if(alive)setState('unavailable');});
    return ()=>{alive=false;};
  },[scope.product,scope.case_id,scope.baseline_receipt,scope.check_receipt]);
  useEffect(()=>{heading.current?.focus();},[]);
  const mismatchCount=typeof state==='string'?0:state.runs.filter(mismatch).length;
  const ordered=typeof state==='string'?[]:[...state.runs].sort((a,b)=>Number(mismatch(b))-Number(mismatch(a))||b.recorded_at-a.recorded_at);
  return <section className="observed-build-reports" aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <h4 id={id} ref={heading} tabIndex={-1}>Observed builds</h4>
    {state==='pending'?<p role="status">Reading independent build observations…</p>:
      state==='unavailable'?<p role="status">The approved checks or their build observations are unavailable.</p>:
      !state.runs.length?<p role="status">No runs have been recorded for these approved checks.</p>:<>
        <p>Results describe the recorded build and environment, not the current deployment.</p>
        {mismatchCount>0&&<p className="observed-build-reports__attention">
          {mismatchCount===1?'One recorded run has a mismatch.':`${mismatchCount} recorded runs have mismatches.`}
        </p>}
        {ordered.map((run,index)=>{
          const summary=run.checks.some(c=>c.status==='mismatch')?'Mismatch':run.checks.every(c=>c.status==='pass')?'All checks matched':'Unverified';
          const title=id+'-run-'+index,details=title+'-details',isOpen=expanded===run.run;
          return <section className="observed-build-reports__run" key={run.run} aria-labelledby={title}>
            <h5 id={title}>{summary}</h5>
            <p>{run.environment} · <time dateTime={new Date(run.recorded_at).toISOString()}>{date.format(run.recorded_at)} UTC</time></p>
            <dl>
              {[...run.checks].sort((a,b)=>a.id==='comment'?-1:b.id==='comment'?1:0).map(check=><div key={check.id}>
                <dt>{FEEDBACK[check.id]}</dt>
                <dd><span data-result={check.status}>{LABEL[check.status]}</span> · Expected {display(check.expected)} · Observed {
                  check.observations.length?[...new Set(check.observations.map(row=>display(row.value)))].join(', '):'No qualifying observation'
                }</dd>
              </div>)}
            </dl>
            <button className="quiet" type="button" aria-expanded={isOpen} aria-controls={details}
              onClick={()=>setExpanded(isOpen?undefined:run.run)}>{isOpen?'Hide':'Show'} build details for run {index+1}</button>
            <dl hidden={!isOpen} id={details}>
              <dt>Exact build digest</dt><dd><code>{run.artifact_digest}</code></dd>
              <dt>Verification receipt</dt><dd><code>{run.receipt}</code></dd>
              {run.checks.map(check=><React.Fragment key={check.id}><dt>{FEEDBACK[check.id]} proof</dt>
                {check.observations.length?check.observations.map((observation,i)=><dd key={i}>Observed {display(observation.value)} · <time dateTime={new Date(observation.observed_at).toISOString()}>
                  {new Date(observation.observed_at).toISOString()}</time> · Source <code>{observation.source}</code></dd>):
                  <dd>No qualifying proof</dd>}
                {check.more_observations&&<dd>More qualifying observations were recorded.</dd>}
              </React.Fragment>)}
            </dl>
          </section>;
        })}
        {state.more&&<p>Showing the 16 most recent runs.</p>}
      </>}
    <button className="quiet" type="button" onClick={onClose}>Close observed builds</button>
  </section>;
}
