import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './observed-build-reports.css';
import {comparisonChoices,recheckComparison} from './build-comparison';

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

type FindingReply={state:'not_started'|'pending'|'leased'|'cancelled'|'failed';id:string;can_resume?:boolean}|
  {state:'finding';id:string;receipt:string;result:{kind:string;scope:Scope;assertion:string;original:Run;selected:Run;
    baseline:{receipt:string;version:number;pins:{reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string}[]};
    finding:string;cause:string;deployment:string;replacement:string;policy_changed:boolean}}|{state:'unavailable'};

function canonical(value:unknown):string {
  if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
  if(value&&typeof value==='object')return '{'+Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0)
    .map(([key,item])=>JSON.stringify(key)+':'+canonical(item)).join(',')+'}';
  return JSON.stringify(value);
}
function LocalFinding({scope,original,selected,assertion}:{scope:Scope;original:Run;selected:Run;assertion:string}){
  const payload=JSON.stringify({...scope,original:{run:original.run,receipt:original.receipt},
    selected:{run:selected.run,receipt:selected.receipt},assertion});
  const [reply,setReply]=useState<FindingReply|undefined>();
  const [busy,setBusy]=useState(false);
  const epoch=useRef(0);
  const title=useRef<HTMLHeadingElement>(null),run=useRef<HTMLButtonElement>(null),moveFocus=useRef(false);
  useLayoutEffect(()=>{
    if(!busy&&moveFocus.current){moveFocus.current=false;
      if(reply?.state==='pending'&&reply.can_resume)run.current?.focus();
      else title.current?.focus();
    }
  },[reply,busy]);
  function valid(value:FindingReply):boolean{
    if(!value||value.state==='unavailable')return false;
    if(!/^build-find-[0-9a-f]{64}$/.test(value.id))return false;
    if(value.state==='finding') {
      const r=value.result;
      return id64.test(value.receipt)&&r?.kind==='recorded-build-comparison-v1'&&
        Object.keys(scope).every(key=>r.scope[key as keyof Scope]===scope[key as keyof Scope])&&
        r.assertion===assertion&&canonical(r.original)===canonical(original)&&canonical(r.selected)===canonical(selected)&&
        r.baseline?.receipt===scope.baseline_receipt&&Number.isSafeInteger(r.baseline.version)&&r.baseline.version>0&&
        Array.isArray(r.baseline.pins)&&r.baseline.pins.length>0&&r.baseline.pins.length<=16&&r.baseline.pins.every(p=>typeof p.reference==='string'&&id64.test(p.digest))&&
        r.finding==='selected_build_check_matched'&&r.cause==='unknown'&&r.deployment==='unknown'&&r.replacement==='not_established'&&r.policy_changed===false;
    }
    return ['not_started','pending','leased','cancelled','failed'].includes(value.state)&&
      (!['pending','leased'].includes(value.state)||typeof value.can_resume==='boolean');
  }
  async function submit(operation:string,userInitiated=false){
    const request=++epoch.current;setBusy(true);
    if(userInitiated||operation!=='read_build_investigation')moveFocus.current=true;
    try{
      const value=await invoke<FindingReply>('edit_draft',{operation,value:JSON.parse(payload)});
      if(request===epoch.current)setReply(valid(value)?value:{state:'unavailable'});
    }catch{if(request===epoch.current)setReply({state:'unavailable'});}
    finally{if(request===epoch.current)setBusy(false);}
  }
  useEffect(()=>{setReply(undefined);void submit('read_build_investigation');return ()=>{epoch.current++;};},[payload]);
  const state=reply?.state;
  return <section aria-label="Saved local investigation">
    <h6 ref={title} tabIndex={-1}>Keep this finding</h6>
    <p>Preserve the comparison with both recorded builds. Nothing is sent, and neither the original mismatch nor the approved policy changes.</p>
    {state==='not_started'&&<button type="button" disabled={busy} onClick={()=>void submit('prepare_build_investigation')}>Prepare local finding</button>}
    {(state==='pending'||state==='leased')&&<>
      <p role="status">{state==='pending'?'Prepared locally. It will stay here until run or cancelled.':'Work was interrupted. Resume when its previous lease expires.'}</p>
      <button ref={run} type="button" disabled={busy||!reply||!("can_resume" in reply)||!reply.can_resume} onClick={()=>void submit('run_build_investigation')}>Run or resume finding</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>void submit('read_build_investigation',true)}>Refresh finding status</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>void submit('cancel_build_investigation')}>Cancel local finding</button>
    </>}
    {state==='finding'&&reply?.state==='finding'&&<>
      <p role="status">Finding saved. The selected build matched the reviewed {assertion==='billing'?'paid-seat':'comment'} check. The cause, current deployment and replacement remain unknown.</p>
      <dl><dt>Other reviewed check in selected build</dt><dd>{selected.checks.filter(c=>c.id!==assertion).map(c=>FEEDBACK[c.id]+': '+LABEL[c.status]).join(' · ')}</dd>
      <dt>Finding receipt</dt><dd><code>{reply.receipt}</code></dd></dl>
      <details><summary>Accepted evidence for this finding</summary>
        <p>Baseline {reply.result.baseline.version} · Approval <code>{reply.result.baseline.receipt}</code></p>
        <ul>{reply.result.baseline.pins.map((pin,index)=><li key={index}><code>{pin.reference}</code>{pin.start_line!==null? ' · lines '+pin.start_line+'–'+pin.end_line:' · entire source'}</li>)}</ul>
      </details>
      <button type="button" className="quiet" disabled={busy} onClick={()=>void submit('read_build_investigation',true)}>Reopen saved finding</button>
    </>}
    {(state==='cancelled'||state==='failed')&&<p role="status">{state==='cancelled'?'Work was cancelled. No finding was recorded.':'The local retry limit was reached. No finding was recorded.'}</p>}
    {state==='unavailable'&&<><p role="status">The exact recorded comparison is unavailable. No substitute was used.</p><button type="button" className="quiet" disabled={busy} onClick={()=>void submit('read_build_investigation',true)}>Retry finding lookup</button></>}
    {!reply&&<p role="status">Looking for a saved finding…</p>}
  </section>;
}

function MismatchReview({scope,source,onBack}:{scope:Scope;source:Run;onBack:(reload:boolean)=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [run,setRun]=useState<Run|'pending'|'unavailable'>('pending');
  const [candidates,setCandidates]=useState<Run[]>([]);
  const [selection,setSelection]=useState('');
  const [brief,setBrief]=useState<'billing'|'comment'>();
  const [briefPending,setBriefPending]=useState(false);
  const briefEpoch=useRef(0);
  const [compared,setCompared]=useState<{run:Run;assertion:string}>();
  const [compareState,setCompareState]=useState<'idle'|'pending'|'unavailable'>('idle');
  const compareEpoch=useRef(0);
  useEffect(()=>()=>{compareEpoch.current++;briefEpoch.current++;},[scope,source]);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useEffect(()=>{
    let alive=true;
    void invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_build_verification_history',value:scope})
      .then(value=>{
        if(!alive)return;
        const match=value?.state==='build_reports'&&current(value)?
          value.runs.find(row=>row.run===source.run&&row.receipt===source.receipt):undefined;
        setRun(match&&mismatch(match)&&JSON.stringify(match)===JSON.stringify(source)?match:'unavailable');
        if(value?.state==='build_reports'&&current(value))setCandidates(value.runs);
      }).catch(()=>{if(alive)setRun('unavailable');});
    return ()=>{alive=false;};
  },[scope,source]);
  const choices=typeof run==='string'?[]:run.checks.flatMap(check=>comparisonChoices(run,candidates,check.id)
    .map(candidate=>({candidate,assertion:check.id,key:check.id+':'+candidate.receipt})));
  async function previewBrief(assertion:'billing'|'comment'){
    if(briefPending||typeof run==='string')return;
    if(brief===assertion){setBrief(undefined);return;}
    const failed=run.checks.find(check=>check.id===assertion&&check.status==='mismatch');
    if(!failed||!failed.observations.length||failed.more_observations)return;
    const epoch=++briefEpoch.current;
    setBrief(undefined);setBriefPending(true);
    try{
      const fresh=await invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_build_verification_history',value:scope});
      if(epoch!==briefEpoch.current)return;
      const candidates=fresh?.state==='build_reports'&&current(fresh)?fresh.runs.filter(row=>row.run===run.run||row.receipt===run.receipt):[];
      if(candidates.length===1&&JSON.stringify(candidates[0])===JSON.stringify(run))setBrief(assertion);
      else{setRun('unavailable');setCandidates([]);}
    }catch{if(epoch===briefEpoch.current){setRun('unavailable');setCandidates([]);}}
    finally{if(epoch===briefEpoch.current)setBriefPending(false);}
  }
  async function compare(){
    const choice=choices.find(row=>row.key===selection);
    if(!choice||typeof run==='string'||compareState==='pending')return;
    const epoch=++compareEpoch.current;
    setCompared(undefined);setCompareState('pending');
    try {
      const fresh=await invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_build_verification_history',value:scope});
      if(epoch!==compareEpoch.current)return;
      const match=fresh?.state==='build_reports'&&current(fresh)?
        recheckComparison(run,choice.candidate,choice.assertion,fresh.runs):undefined;
      if(match){setCompared({run:match,assertion:choice.assertion});setCompareState('idle');}
      else {setCompareState('unavailable');setRun('unavailable');setCandidates([]);}
    } catch {if(epoch===compareEpoch.current){setCompareState('unavailable');setRun('unavailable');setCandidates([]);}}
  }
  return <section className="observed-build-reports" aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onBack(typeof run==='string');}
  }}>
    <h4 id={id} ref={heading} tabIndex={-1}>Investigate build mismatch</h4>
    {run==='pending'?<p role="status">Checking the original result…</p>:
      run==='unavailable'?<p role="status">The exact result is no longer available for these checks. Reopen build results.</p>:<>
      <p>{run.environment} · Report recorded <time dateTime={new Date(run.recorded_at).toISOString()}>{date.format(run.recorded_at)} UTC</time></p>
      {run.checks.filter(check=>check.status==='mismatch').map(check=><div key={check.id} className="observed-build-reports__run">
        <h5>{FEEDBACK[check.id]}</h5>
        <p>Expected {display(check.expected)} · Observed {[...new Set(check.observations.map(row=>display(row.value)))].join(', ')}</p>
        <p>{check.id==='billing'?'Check why this build changed the paid-seat count. Confirm billing independently on the replacement build.':
          'Check whether the comment survives reopening. Confirm persistence independently on the replacement build.'}</p>
        <details><summary>Prior proof for {FEEDBACK[check.id]}</summary>
          <ul>{check.observations.map((observation,i)=><li key={i}>
            {display(observation.value)} · <time dateTime={new Date(observation.observed_at).toISOString()}>{new Date(observation.observed_at).toISOString()}</time> · Source <code>{observation.source}</code>
          </li>)}</ul>
          {check.more_observations&&<p>Additional observations exist; this view cannot prepare a complete repair brief.</p>}
        </details>
        <button type="button" className="quiet" disabled={!check.observations.length||check.more_observations} aria-disabled={briefPending||undefined}
          aria-expanded={brief===check.id}
          onClick={()=>void previewBrief(check.id)}>{brief===check.id?'Hide':'Preview'} repair brief for {FEEDBACK[check.id]}</button>
        {briefPending&&<p role="status">Rechecking the original receipt…</p>}
        {brief===check.id&&<section aria-label={'Local repair brief for '+FEEDBACK[check.id]}>
          <h6>Local repair brief · not sent</h6>
          <p>Investigate {FEEDBACK[check.id].toLowerCase()} in the exact original build. The cause is not established.</p>
          <dl>
            <dt>Approved baseline receipt</dt><dd><code>{scope.baseline_receipt}</code></dd>
            <dt>Reviewed checks receipt</dt><dd><code>{scope.check_receipt}</code></dd>
            <dt>Original verification receipt</dt><dd><code>{run.receipt}</code></dd>
            <dt>Original run and artifact</dt><dd><code>{run.run}</code> · <code>{run.artifact_digest}</code></dd>
            <dt>Environment</dt><dd>{run.environment}</dd>
            <dt>Expected invariant</dt><dd>{display(check.expected)} {check.unit}</dd>
            <dt>Independent prior proof</dt>{check.observations.map((observation,i)=><dd key={i}>{display(observation.value)} · {new Date(observation.observed_at).toISOString()} · Source <code>{observation.source}</code></dd>)}
            <dt>Other reviewed invariant to preserve</dt>{run.checks.filter(other=>other.id!==check.id).map(other=><dd key={other.id}>{FEEDBACK[other.id]} · Expected {display(other.expected)} · {LABEL[other.status]}</dd>)}
          </dl>
          <p>Confirm both invariants independently on an explicitly reviewed new build. No replacement, investigation resolution or build chronology is established here.</p>
        </section>}
      </div>)}
      <p>The cause is unknown. A replacement result won’t change this original record.</p>
      {choices.length>0&&<form onSubmit={event=>{event.preventDefault();void compare();}}>
        <label>Compare another recorded build<select aria-label="Compare another recorded build" value={selection} onChange={event=>{
          compareEpoch.current++;setSelection(event.target.value);setCompared(undefined);setCompareState('idle');
        }}>
          <option value="">Choose a build and check</option>
          {choices.map(({key,candidate,assertion})=><option key={key} value={key}>
            {FEEDBACK[assertion]} · {date.format(candidate.recorded_at)} UTC · {candidate.run}
          </option>)}
        </select></label>
        <button type="submit" disabled={!selection} aria-disabled={compareState==='pending'||undefined}>Compare selected build</button>
      </form>}
      {compareState==='pending'&&<p role="status">Rechecking both recorded builds…</p>}
      {compared&&<section aria-label="Selected build comparison">
        <h5>Selected comparison · not a confirmed replacement</h5>
        <p>This comparison does not resolve the investigation or change either build record.</p>
        <dl>
          {[{caption:'Original mismatch',record:run},{caption:'Selected build',record:compared.run}].map(({caption,record})=><div key={record.receipt}>
            <dt>{caption} · {record.environment}</dt>
            <dd>Run <code>{record.run}</code> · Receipt <code>{record.receipt}</code></dd>
            <dd>Build digest <code>{record.artifact_digest}</code></dd>
            <dd>Report recorded <time dateTime={new Date(record.recorded_at).toISOString()}>{date.format(record.recorded_at)} UTC</time> · Build time not reported</dd>
            {record.checks.map(check=><dd key={check.id}>
              <strong>{FEEDBACK[check.id]}:</strong> {LABEL[check.status]} · Expected {display(check.expected)}
              {check.id===compared.assertion&&check.observations.map((row,i)=><p key={i}>
                {'Observed '+display(row.value)+' · '+new Date(row.observed_at).toISOString()+' · Source '+row.source}
              </p>)}
            </dd>)}
          </div>)}
        </dl>
        <LocalFinding key={compared.run.receipt+':'+compared.assertion} scope={scope} original={run} selected={compared.run} assertion={compared.assertion}/>
      </section>}

      <details><summary>Original build and receipt</summary><dl>
        <dt>Exact build digest</dt><dd><code>{run.artifact_digest}</code></dd>
        <dt>Verification receipt</dt><dd><code>{run.receipt}</code></dd>
              <dt>Build time</dt><dd>Not reported</dd>
      </dl></details>
    </>}
    <button type="button" className="quiet" onClick={()=>onBack(typeof run==='string')}>Back to observed builds</button>
  </section>;
}

export function ObservedBuildReports(props:{scope:Scope;onClose:()=>void}){
  const {scope}=props;
  return <ScopedObservedBuildReports key={JSON.stringify([scope.product,scope.case_id,scope.baseline_receipt,scope.check_receipt])} {...props}/>;
}

function ScopedObservedBuildReports({scope,onClose}:{scope:Scope;onClose:()=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<Reply|'pending'|'unavailable'>('pending');
  const [expanded,setExpanded]=useState<string>();
  const [investigating,setInvestigating]=useState<Run>();
  const [refresh,setRefresh]=useState(0);
  const focusedRun=useRef<string|undefined>(undefined),openers=useRef(new Map<string,HTMLButtonElement>());
  useLayoutEffect(()=>{
    if(investigating||!focusedRun.current)return;
    const active=document.activeElement;
    if(active&&active!==document.body&&active!==heading.current){
      focusedRun.current=undefined;return;
    }
    if(state==='pending'){heading.current?.focus();return;}
    (openers.current.get(focusedRun.current)??heading.current)?.focus();
    focusedRun.current=undefined;
  },[investigating,state]);
  useEffect(()=>{
    let alive=true;
    void invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'read_build_verification_history',value:scope})
      .then(value=>{if(alive)setState(value?.state==='build_reports'&&current(value)?value:'unavailable');})
      .catch(()=>{if(alive)setState('unavailable');});
    return ()=>{alive=false;};
  },[scope.product,scope.case_id,scope.baseline_receipt,scope.check_receipt,refresh]);
  useEffect(()=>{heading.current?.focus();},[]);
  if(investigating)return <MismatchReview scope={scope} source={investigating} onBack={reload=>{if(reload){setState('pending');setRefresh(value=>value+1);}setInvestigating(undefined);}}/>;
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
            <p>{run.environment} · Report recorded <time dateTime={new Date(run.recorded_at).toISOString()}>{date.format(run.recorded_at)} UTC</time></p>
            <dl>
              {[...run.checks].sort((a,b)=>a.id==='comment'?-1:b.id==='comment'?1:0).map(check=><div key={check.id}>
                <dt>{FEEDBACK[check.id]}</dt>
                <dd><span data-result={check.status}>{LABEL[check.status]}</span> · Expected {display(check.expected)} · Observed {
                  check.observations.length?[...new Set(check.observations.map(row=>display(row.value)))].join(', '):'No qualifying observation'
                }</dd>
              </div>)}
            </dl>
            {mismatch(run)&&<button className="quiet" type="button"
              ref={button=>{if(button)openers.current.set(run.run,button);else openers.current.delete(run.run);}}
              onClick={()=>{focusedRun.current=run.run;setInvestigating(run);}}>Investigate mismatch in run {index+1}</button>}
            <button className="quiet" type="button" aria-expanded={isOpen} aria-controls={details}
              onClick={()=>setExpanded(isOpen?undefined:run.run)}>{isOpen?'Hide':'Show'} build details for run {index+1}</button>
            <dl hidden={!isOpen} id={details}>
              <dt>Exact build digest</dt><dd><code>{run.artifact_digest}</code></dd>
              <dt>Verification receipt</dt><dd><code>{run.receipt}</code></dd>
              <dt>Build time</dt><dd>Not reported</dd>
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
