import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Result={state:string;source?:string;selection?:string;fetch_attempts?:number;health?:'checked_local'|'not_current';expires_at_utc?:string|null;last_success_utc?:string|null;remaining_ms?:number;mode?:'notifications';pending_ms?:number;metadata?:{last_checked_utc:string|null;next_eligible_ms:number|null};staged_change?:{reference:string;cases:{name:string;condition:string;active:boolean}[]}};
const messages:Record<string,string>={
  unselected:'No local source has been selected for refresh. Discover and keep a copy, then return here.',
  eligible:'This kept source is available for a separate local read permission. Choose the duration. No background reads.',
  active:'Local read permission active. Queue a refresh when needed; earlier evidence is retained.',
  queued:'One local refresh is queued. It has not read the file yet. You can revoke access before running it.',
  revoked:'Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here.',
  expired:'Permission expired. Queued work was cancelled. Select and keep the source again before granting another local read.',
  resume_review_required:'ProductBrain detected a resume. Queued refreshes were cancelled. Review and keep the source again before authorizing access.',
  unavailable:'Local source access unavailable. Review and keep the source again; earlier evidence is unchanged.',
  ingestion_paused:'New evidence is paused. Resume in Settings → Sources, then select and grant access to the source again.',
  stale_source:'This kept revision has a linked correction. Select and review the current source before granting access.',
  foreground_paused:'This check was not sent. When ProductBrain is visible, check access status to recheck the current permission.',
};
function utc(value:unknown):value is string{
  return typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)&&Number.isFinite(Date.parse(value));
}
function result(value:unknown):Result{
  if(!value||typeof value!=='object'||!('state'in value)||typeof value.state!=='string'||!Object.hasOwn(messages,value.state)||value.state==='foreground_paused')return {state:'unavailable'};
  const row=value as Result;
  if(['eligible','active','queued'].includes(row.state)&&(!/^[a-f0-9]{32}$/.test(row.selection??'')||typeof row.source!=='string'||!row.source||row.source.length>512))return {state:'unavailable'};
  if(['active','queued'].includes(row.state)&&(row.health!=='checked_local'||!utc(row.expires_at_utc)||!utc(row.last_success_utc)
      ||!Number.isSafeInteger(row.remaining_ms)||row.remaining_ms!<=0||row.remaining_ms!>600000))return {state:'unavailable'};
  if(row.mode!==undefined&&(row.mode!=='notifications'||!['active','queued'].includes(row.state)))return {state:'unavailable'};
  if(row.mode==='notifications'){
    const meta=row.metadata;
    if(!meta||!(meta.last_checked_utc===null||utc(meta.last_checked_utc))||
       !(meta.next_eligible_ms===null||Number.isSafeInteger(meta.next_eligible_ms)&&meta.next_eligible_ms>=0&&meta.next_eligible_ms<=2000))return {state:'unavailable'};
  }else if(row.metadata!==undefined)return {state:'unavailable'};
  if(row.pending_ms!==undefined&&(row.mode!=='notifications'||row.state!=='queued'||!Number.isSafeInteger(row.pending_ms)||row.pending_ms<0||row.pending_ms>5000))return {state:'unavailable'};
  const changed=row.staged_change;
  if(changed!==undefined&&(!changed||!/^[a-f0-9]{32}#text$/.test(changed.reference)||!Array.isArray(changed.cases)
    ||changed.cases.length>50||!changed.cases.every(item=>item&&typeof item.name==='string'&&item.name.length<=512&&typeof item.condition==='string'&&item.condition.length<=4096&&typeof item.active==='boolean')))return {state:'unavailable'};
  return row;
}
export function LocalSourceAccess(){
  const [status,setStatus]=useState<Result>({state:'unselected'});
  const [busy,setBusy]=useState(false);
  const [rechecking,setRechecking]=useState(false);
  const heading=useRef<HTMLHeadingElement>(null);
  const epoch=useRef(0);
  const pending=useRef(false);
  async function refresh(operation='read_local_connector',value:Record<string,string|number>={},expiry=false,silent=false){
    // One authoritative status recheck at the known expiry; no source read,
    // watcher polling, timers to run work, or automatic grant renewal.
    if((expiry||silent)&&pending.current)return;
    const generation=++epoch.current;
    pending.current=true;if(!silent){setBusy(true);setRechecking(expiry);}
    try{
      const reply=result(await invoke('edit_draft',{operation,value}));
      if(epoch.current!==generation)return;
      setStatus(reply);
    }catch(error){if(epoch.current===generation)setStatus({state:error==='Local source checks are available only while the product window is visible.'?'foreground_paused':'unavailable'});}
    finally{
      if(epoch.current===generation){pending.current=false;if(!silent){setBusy(false);setRechecking(false);}if(operation!=='read_local_connector')heading.current?.focus();}
    }
  }
  useEffect(()=>{void refresh();return()=>{epoch.current++;};},[]);
  useEffect(()=>{
    if(!['active','queued'].includes(status.state)||!status.remaining_ms)return;
    const timer=window.setTimeout(()=>void refresh('read_local_connector',{},true),Math.max(1,status.remaining_ms));
    const visible=()=>{if(document.visibilityState==='visible')void refresh('read_local_connector',{},true);};
    document.addEventListener('visibilitychange',visible);
    window.addEventListener('focus',visible);
    return()=>{window.clearTimeout(timer);document.removeEventListener('visibilitychange',visible);window.removeEventListener('focus',visible);};
  },[status]);
  useEffect(()=>{
    // Only an explicit notifications grant, only while this Settings view
    // is mounted and document visible. This drains metadata hints, never
    // invokes run_local_connector or reads the source automatically.
    if(status.mode!=='notifications'||!['active','queued'].includes(status.state))return;
    const handle=window.setInterval(()=>{if(document.visibilityState==='visible')void refresh('read_local_connector',{},false,true);},500);
    return()=>window.clearInterval(handle);
  },[status.mode,status.state]);
  const selection=status.selection;
  function command(operation:string,duration?:60|600,notifications=false){
    if(!selection||busy)return;
    void refresh(operation,operation==='authorize_local_connector'?{selection,choice:notifications?'watch_one_local_source':'authorize_one_local_source',duration_seconds:duration??600}:{selection});
  }
  return <div className="pb-local-source-access">
    <h4 ref={heading} tabIndex={-1}>Local source access</h4>
    {status.source&&<p>{status.source}</p>}
    <p role="status">{busy?'Checking local source access…':status.mode==='notifications'&&status.state==='queued'
      ?(status.pending_ms? 'File edit detected or refresh requested. Waiting for edits to settle.':'A local refresh is queued. This refresh has not read the selected file yet.')
      :status.mode==='notifications'&&status.state==='active'?'Notifications active for this selected file. After initial verification, content is read only when you run a refresh.':messages[status.state]}</p>
    <dl>
      <div><dt>Read health</dt><dd>{!busy&&!rechecking&&status.health==='checked_local'?'Last local check succeeded · not live monitoring':'Not current'}</dd></div>
      <div><dt>Permission expiry (UTC)</dt><dd>{utc(status.expires_at_utc)?<time dateTime={status.expires_at_utc}>{status.expires_at_utc}</time>:'No active expiry'}</dd></div>
      <div><dt>Last verified content (UTC)</dt><dd>{utc(status.last_success_utc)?<time dateTime={status.last_success_utc}>{status.last_success_utc}</time>:'No successful check in this session'}</dd></div>
      {status.mode==='notifications'&&status.metadata&&<><div><dt>Last metadata check (UTC)</dt><dd>{utc(status.metadata.last_checked_utc)?<time dateTime={status.metadata.last_checked_utc}>{status.metadata.last_checked_utc}</time>:'Not checked yet'}</dd></div>
      <div><dt>Next metadata recheck</dt><dd>{status.metadata.next_eligible_ms===null?'Permission expires before the next periodic check':status.metadata.next_eligible_ms===0?'Eligible now while Settings is visible':`Eligible within ${Math.ceil(status.metadata.next_eligible_ms/1000)}s while Settings is visible`}</dd></div></>}

    </dl>
    {typeof status.fetch_attempts==='number'&&<p>Refresh reads attempted: {status.fetch_attempts}</p>}
    {status.state==='eligible'&&<>
      <button type="button" disabled={busy} onClick={()=>command('authorize_local_connector',600)}>Authorize this local source</button>
      <button className="quiet" type="button" disabled={busy} onClick={()=>command('authorize_local_connector',60)}>Authorize for one minute</button>
      <button className="quiet" type="button" disabled={busy} onClick={()=>command('authorize_local_connector',600,true)}>Watch this local source for edits</button>
      <p>First and watch options last ten minutes; the short option lasts one minute. Authorization verifies the kept source once; watch mode then receives file-edit hints only. All require a new review after expiry.</p>
    </>}
    {['active','queued'].includes(status.state)&&<p>Running a refresh keeps a changed revision as unapproved evidence. It never approves product knowledge.</p>}
    {status.state==='active'&&<button type="button" disabled={busy} onClick={()=>command('queue_local_connector')}>Queue local refresh</button>}
    {status.state==='queued'&&<button type="button" disabled={busy||Boolean(status.pending_ms)} onClick={()=>command('run_local_connector')}>Run queued refresh</button>}
    {status.staged_change&&<section aria-label="Staged local source change">
      <p role="status">A changed source revision was kept as evidence. No product knowledge was approved.</p>
      {status.staged_change.cases.length?<>
        <p>Exact linked decisions that need review:</p>
        <ul>{status.staged_change.cases.map((item,index)=><li key={index}>
          <div role="group" aria-label={item.name+' · '+item.condition}>
            <h5>{item.name}</h5><p>{item.condition}</p>
          </div>
        </li>)}</ul>
        {status.staged_change.cases.some(item=>item.active)&&<p>Home shows the selected decision's review.</p>}
      </>:<p>No linked decision was verified for this revision.</p>}
    </section>}
    {['active','queued'].includes(status.state)&&<button className="quiet" type="button" disabled={busy} onClick={()=>command('revoke_local_connector')}>Revoke local source access</button>}
    <button className="quiet" type="button" disabled={busy} onClick={()=>void refresh()}>Check access status</button>
  </div>;
}
