import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Configuration={state:'recovery_configuration';request:string;command:'--workspace-recovery';
  manifest_format:number;database_limit_bytes:number;active_files:string[];historical_files:string[];
  source:'closed_workspace_only';destination:'new_private_directory';restore_authority:'none';unsupported_inventory:'refused'};
const expectedActive=['drafts-v1.sqlite3','evidence-v1.sqlite3'];
const expectedHistory=['local-approvals-v1.sqlite3','reviewed-checks-v1.sqlite3','local-build-verification-v1.sqlite3',
  'correction-attention-v1.sqlite3','owner-pasted-proposals-v1.sqlite3','product-statements-v1.sqlite3','discovery-staging-v1.sqlite3','local-build-investigations-v1.sqlite3'];
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function valid(value:Configuration,request:string){
  return value?.state==='recovery_configuration'&&value.request===request&&
    Object.keys(value).sort().join(',')===['state','request','command','manifest_format','database_limit_bytes',
      'active_files','historical_files','source','destination','restore_authority','unsupported_inventory'].sort().join(',')&&
    value.command==='--workspace-recovery'&&value.manifest_format===1&&
    Number.isSafeInteger(value.database_limit_bytes)&&value.database_limit_bytes===128*1024*1024&&
    same(value.active_files,expectedActive)&&same(value.historical_files,expectedHistory)&&
    value.source==='closed_workspace_only'&&value.destination==='new_private_directory'&&
    value.restore_authority==='none'&&value.unsupported_inventory==='refused';
}

export function RecoveryConfiguration(){
  const [opened,setOpened]=useState(false),[config,setConfig]=useState<Configuration|'checking'|'unavailable'>('checking');
  const title=useId(),head=useRef<HTMLHeadingElement>(null),opener=useRef<HTMLButtonElement>(null),epoch=useRef(0),restore=useRef(false);
  useEffect(()=>()=>{epoch.current++;},[]);
  useLayoutEffect(()=>{
    if(opened)head.current?.focus();
    else if(restore.current){restore.current=false;opener.current?.focus();}
  },[opened]);
  async function read(){
    const ticket=++epoch.current,request=crypto.randomUUID().replaceAll('-','');
    setConfig('checking');
    try{
      const value=await invoke<Configuration>('edit_draft',{operation:'read_overview',value:{scope:'recovery-configuration',request}});
      if(ticket===epoch.current)setConfig(valid(value,request)?value:'unavailable');
    }catch{if(ticket===epoch.current)setConfig('unavailable');}
  }
  function close(){epoch.current++;restore.current=true;setOpened(false);setConfig('checking');}
  if(!opened)return <button className="quiet" type="button" ref={opener} onClick={()=>{setOpened(true);void read();}}>Read local recovery configuration</button>;
  return <section className="pb-recovery-configuration" aria-labelledby={title} onKeyDown={event=>{
    if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}
  }}>
    <h4 id={title} ref={head} tabIndex={-1}>Local recovery configuration</h4>
    {config==='checking'?<p role="status">Checking the installed recovery contract…</p>:config==='unavailable'?<>
      <p role="status">The installed recovery configuration could not be verified.</p>
      <button className="quiet" type="button" onClick={()=>void read()}>Try again</button>
    </>:<>
      <p role="status">Read-only configuration. No workspace or backup was inspected.</p>
      <dl><dt>Supported format</dt><dd>Manifest format {config.manifest_format}</dd>
        <dt>Per database file limit</dt><dd>{config.database_limit_bytes/1024/1024} MiB</dd>
        <dt>Source</dt><dd>Closed workspace only</dd><dt>Destination</dt><dd>New private directory only</dd>
        <dt>Existing approvals and grants</dt><dd>No current authority is restored.</dd></dl>
      <p>Saved drafts and evidence are supported. Historical approval, verification and already-kept source staging stay separate. Unreviewed staging or unsupported workspace files cause refusal; never remove them to force a backup.</p>
      <h5>Local command-line recovery</h5>
        <p>Use the installed engine executable for this version. The read-only configuration request is:</p>
        <pre role="region" tabIndex={0} aria-label="Read-only recovery command">{`printf '%s\\n' '{"choice":"inspect_configuration"}' | /path/to/productbrain-engine ${config.command}`}</pre>
        <p>The offline create_backup request requires source and destination. restore_backup also requires the independently retained manifest_sha256. Close the source workspace; use a new private destination. This configuration view does not execute these actions. Use the separate backup recovery workflow to inspect and recover a reviewed sealed copy.</p>
        <details><summary>Supported store inventory</summary>
          <p>Active recovery files:</p><ul>{config.active_files.map(name=><li key={name}><code>{name}</code></li>)}</ul>
          <p>Sealed history only:</p><ul>{config.historical_files.map(name=><li key={name}><code>{name}</code></li>)}</ul>
        </details>
    </>}
    <button className="quiet" type="button" onClick={close}>Close recovery configuration</button>
  </section>;
}
