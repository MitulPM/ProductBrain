import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Result={state:string;source?:string;selection?:string;fetch_attempts?:number};
const messages:Record<string,string>={
  unselected:'No local source has been selected for refresh. Discover and keep a copy, then return here.',
  eligible:'This kept source is available for a separate, ten-minute local read permission. No background reads.',
  active:'Local read permission active. Queue a refresh when needed; earlier evidence is retained.',
  queued:'One local refresh is queued. It has not read the file yet. You can revoke access before running it.',
  revoked:'Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here.',
  expired:'Permission expired. Select and keep the source again before granting another local read.',
  unavailable:'Local source access unavailable. Review and keep the source again; earlier evidence is unchanged.',
};
function result(value:unknown):Result{
  if(!value||typeof value!=='object'||!('state'in value)||typeof value.state!=='string'||!Object.hasOwn(messages,value.state))return {state:'unavailable'};
  const row=value as Result;
  if(['eligible','active','queued'].includes(row.state)&&(!/^[a-f0-9]{32}$/.test(row.selection??'')||typeof row.source!=='string'||!row.source||row.source.length>512))return {state:'unavailable'};
  return row;
}
export function LocalSourceAccess(){
  const [status,setStatus]=useState<Result>({state:'unselected'});
  const [busy,setBusy]=useState(false);
  const heading=useRef<HTMLHeadingElement>(null);
  const epoch=useRef(0);
  async function refresh(operation='read_local_connector',value:Record<string,string>={}){
    const generation=++epoch.current;
    setBusy(true);
    try{
      const reply=result(await invoke('edit_draft',{operation,value}));
      if(epoch.current!==generation)return;
      setStatus(reply);
    }catch{if(epoch.current===generation)setStatus({state:'unavailable'});}
    finally{
      if(epoch.current===generation){setBusy(false);if(operation!=='read_local_connector')heading.current?.focus();}
    }
  }
  useEffect(()=>{void refresh();return()=>{epoch.current++;};},[]);
  const selection=status.selection;
  function command(operation:string){
    if(!selection||busy)return;
    void refresh(operation,operation==='authorize_local_connector'?{selection,choice:'authorize_one_local_source'}:{selection});
  }
  return <div className="pb-local-source-access">
    <h4 ref={heading} tabIndex={-1}>Local source access</h4>
    {status.source&&<p>{status.source}</p>}
    <p role="status">{busy?'Checking local source access…':messages[status.state]}</p>
    {typeof status.fetch_attempts==='number'&&<p>Refresh reads attempted: {status.fetch_attempts}</p>}
    {status.state==='eligible'&&<button type="button" disabled={busy} onClick={()=>command('authorize_local_connector')}>Authorize this local source</button>}
    {status.state==='active'&&<button type="button" disabled={busy} onClick={()=>command('queue_local_connector')}>Queue local refresh</button>}
    {status.state==='queued'&&<button type="button" disabled={busy} onClick={()=>command('run_local_connector')}>Run queued refresh</button>}
    {['active','queued'].includes(status.state)&&<button className="quiet" type="button" disabled={busy} onClick={()=>command('revoke_local_connector')}>Revoke local source access</button>}
  </div>;
}
