import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {LocalSourceAccess} from './local-source-access';

type Policy={state:'ingestion_policy';product:string;generation:number;paused:boolean};
function checked(value:unknown):Policy|undefined{
  if(!value||typeof value!=='object')return;
  const row=value as Policy;
  if(Object.keys(row).sort().join(',')!=='generation,paused,product,state'||
     row.state!=='ingestion_policy'||!/^[a-f0-9]{32}$/.test(row.product)||
     !Number.isSafeInteger(row.generation)||row.generation<0||
     typeof row.paused!=='boolean'||(row.generation===0&&row.paused))return;
  return row;
}

export function IngestionPolicy(){
  const [policy,setPolicy]=useState<Policy>();
  const [choice,setChoice]=useState<Policy>();
  const [busy,setBusy]=useState(true);
  const [feedback,setFeedback]=useState('');
  const epoch=useRef(0);
  const heading=useRef<HTMLHeadingElement>(null);
  const confirm=useRef<HTMLButtonElement>(null);
  const opener=useRef<HTMLButtonElement>(null);
  async function read(){
    const seq=++epoch.current;
    setChoice(undefined);setPolicy(undefined);setBusy(true);
    try{
      const result=checked(await invoke('edit_draft',{operation:'read_ingestion_policy',value:{}}));
      if(seq===epoch.current)setPolicy(result);
    }catch{/* Unavailable is explicit; don't offer a resume or grant. */}
    finally{if(seq===epoch.current)setBusy(false);}
  }
  useEffect(()=>{void read();return()=>{epoch.current++;};},[]);
  useEffect(()=>{if(choice)confirm.current?.focus();},[choice]);
  function cancel(){setChoice(undefined);requestAnimationFrame(()=>opener.current?.focus());}
  async function change(){
    if(!choice||busy)return;
    const reviewed=choice,seq=++epoch.current,paused=!reviewed.paused;
    setBusy(true);setChoice(undefined);setPolicy(undefined);setFeedback('');
    heading.current?.focus();
    try{
      const result=checked(await invoke('edit_draft',{operation:'change_ingestion_policy',
        value:{product:reviewed.product,generation:reviewed.generation,choice:paused?'pause_new_ingestion':'resume_new_ingestion'}}));
      if(seq!==epoch.current)return;
      if(result?.product===reviewed.product&&result.generation===reviewed.generation+1&&result.paused===paused){
        setPolicy(result);
        setFeedback(paused?'Pause confirmed. Queued reads and prior local permissions cannot resume.':'Resume confirmed. Previous local read permissions were not restored.');
      }else setFeedback('The change could not be confirmed. Recheck the current setting before trying again.');
    }catch{if(seq===epoch.current)setFeedback('The change could not be confirmed. Recheck the current setting before trying again.');}
    finally{if(seq===epoch.current)setBusy(false);}
  }
  return <section className="pb-local-source-access" aria-label="New evidence">
    <h4 ref={heading} tabIndex={-1}>New evidence</h4>
    <p role="status">{busy?'Checking new evidence setting…':!policy?'New evidence setting unavailable. No new source permission can be granted here.':
      policy.paused?'Paused · Existing citations can still be opened.':'Enabled · New evidence requires a deliberate source action.'}</p>
    {feedback&&<p role="status">{feedback}</p>}
    {!busy&&!policy&&<button type="button" className="quiet" onClick={()=>void read()}>Recheck new evidence setting</button>}
    {policy&&(!choice?<button ref={opener} type="button" className="quiet" onClick={()=>{setFeedback('');setChoice(policy);}}>
      {policy.paused?'Resume new evidence':'Pause new evidence'}</button>:
      <section aria-label="Confirm evidence setting" onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();cancel();}}}>
        <p>{choice.paused?'Allow new evidence again? Local reads will require fresh selection and permission.':
          'Stop new source attachments, discovery staging and local refreshes? Queued reads and existing local read permissions will be cancelled. Previously kept evidence remains accessible.'}</p>
        <button ref={confirm} type="button" onClick={()=>void change()}>{choice.paused?'Confirm resume new evidence':'Confirm pause new evidence'}</button>
        <button type="button" className="quiet" onClick={cancel}>Cancel</button>
      </section>)}
    {policy&&!policy.paused&&!choice&&<LocalSourceAccess key={policy.product+':'+policy.generation}/>}
  </section>;
}
