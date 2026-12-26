import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Review={state:'backup_verified';ticket:string;fingerprint:string;folder:string;active_count:number;historical_count:number;
  destination_name:'ProductBrain-recovered';authority_restored:false};
const hex=(v:unknown,size:number):v is string=>typeof v==='string'&&v.length===size&&/^[0-9a-f]+$/.test(v);
function valid(value:unknown,wanted:string):value is Review{
  const r=value as Review;
  return !!r&&r.state==='backup_verified'&&hex(r.ticket,32)&&r.fingerprint===wanted&&typeof r.folder==='string'&&
    r.folder.length>0&&r.folder.length<=255&&Number.isSafeInteger(r.active_count)&&r.active_count>=1&&r.active_count<=2&&
    Number.isSafeInteger(r.historical_count)&&r.historical_count>=0&&r.historical_count<=7&&
    r.destination_name==='ProductBrain-recovered'&&r.authority_restored===false;
}
export function LocalBackupRecovery(){
  const id=useId(),opener=useRef<HTMLButtonElement>(null),input=useRef<HTMLInputElement>(null),heading=useRef<HTMLHeadingElement>(null),statusRef=useRef<HTMLParagraphElement>(null);
  const epoch=useRef(0),active=useRef(false),returnFocus=useRef(false);
  const [opened,setOpened]=useState(false),[fingerprint,setFingerprint]=useState(''),[review,setReview]=useState<Review>();
  const [pending,setPending]=useState<'inspect'|'restore'|null>(null),[status,setStatus]=useState('');
  const clear=()=>{epoch.current++;if(active.current)void invoke('edit_draft',{operation:'close_local_backup',value:null}).catch(()=>{});active.current=false;};
  useLayoutEffect(()=>()=>clear(),[]);
  useLayoutEffect(()=>{if(opened)input.current?.focus();else if(returnFocus.current){returnFocus.current=false;opener.current?.focus();}},[opened]);
  useLayoutEffect(()=>{if(!pending){if(review)heading.current?.focus();else if(status)statusRef.current?.focus();}},[pending,review,status]);
  function close(){clear();setFingerprint('');setReview(undefined);setStatus('');setPending(null);returnFocus.current=true;setOpened(false);}
  async function inspect(){
    const wanted=fingerprint.trim().toLowerCase();if(pending||!hex(wanted,64))return;
    const turn=++epoch.current;active.current=true;setReview(undefined);setPending('inspect');setStatus('');
    try{
      const value=await invoke<unknown>('choose_local_backup',{fingerprint:wanted});
      if(turn!==epoch.current)return;
      if(valid(value,wanted))setReview(value);
      else setStatus((value as {state?:string})?.state==='cancelled'?'No backup selected.':'Backup could not be verified. Check the independently retained fingerprint and sealed folder. Nothing was restored.');
    }catch{if(turn===epoch.current)setStatus('Backup check unavailable. Nothing was restored.');}
    finally{if(turn===epoch.current)setPending(null);}
  }
  async function restore(){
    if(!review||pending)return;
    const selected=review,turn=++epoch.current;setReview(undefined);setPending('restore');setStatus('');
    try{
      const value=await invoke<{state:string;folder?:string;fingerprint?:string;authority_restored?:boolean}>('choose_backup_recovery_destination',
        {review:{ticket:selected.ticket,fingerprint:selected.fingerprint}});
      if(turn!==epoch.current)return;
      if(value.state==='recovered_without_authority'&&value.folder===selected.destination_name&&value.fingerprint===selected.fingerprint&&value.authority_restored===false)
        setStatus('Private recovery copy created in ProductBrain-recovered. Historical approvals are not active. Your current workspace is unchanged.');
      else if(value.state==='cancelled')setStatus('Recovery cancelled. Inspect the backup again before restoring.');
      else setStatus('Recovery was not confirmed. Check the chosen parent for ProductBrain-recovered before retrying. No existing folder will be overwritten.');
    }catch{if(turn===epoch.current)setStatus('Recovery was not confirmed. Check the chosen parent for ProductBrain-recovered before retrying. No existing folder will be overwritten.');}
    finally{if(turn===epoch.current)setPending(null);}
  }
  return <section className="local-backup-recovery" aria-labelledby={id}
    onKeyDown={event=>{if(event.key==='Escape'&&opened&&!pending){event.preventDefault();event.stopPropagation();close();}}}>
    <h4 id={id}>Verify and recover a backup</h4>
    {!opened?<button ref={opener} type="button" className="quiet" onClick={()=>setOpened(true)}>Check a backup</button>:<>
      <p>Use the fingerprint you saved separately when creating the backup, not one taken from the copy you’re checking. Already-kept source staging is sealed as history, not reopened; unreviewed staging is unsupported.</p>
      <label htmlFor={id+'-fingerprint'}>Retained manifest fingerprint</label>
      <input ref={input} id={id+'-fingerprint'} value={fingerprint} disabled={!!pending} spellCheck={false} autoComplete="off" maxLength={64}
        onChange={event=>{clear();setFingerprint(event.target.value);setReview(undefined);setStatus('');}} placeholder="64 hexadecimal characters"/>
      <button type="button" className="quiet" disabled={!!pending||!hex(fingerprint.trim().toLowerCase(),64)} onClick={()=>void inspect()}>Choose sealed backup</button>
      {review&&<article className="backup-review" aria-labelledby={id+'-review'}>
        <h5 id={id+'-review'} ref={heading} tabIndex={-1}>Backup integrity verified</h5>
        <p><strong>{review.folder}</strong></p>
        <dl><div><dt>Saved data files</dt><dd>{review.active_count}</dd></div><div><dt>Historical records</dt><dd>{review.historical_count}</dd></div></dl>
        <p>Restore to a new private folder. Your current workspace stays unchanged; previous approvals, verification, source staging and grants stay inactive.</p>
        <button type="button" onClick={()=>void restore()}>Choose recovery destination</button>
      </article>}
      {pending&&<p role="status">{pending==='inspect'?'Verifying inventory, bytes and database integrity…':'Verifying again and recovering to a new private folder…'}</p>}
      {status&&<p ref={statusRef} tabIndex={-1} role="status">{status}</p>}
      <button type="button" className="quiet" disabled={!!pending} onClick={close}>Close backup recovery</button>
    </>}
  </section>;
}
