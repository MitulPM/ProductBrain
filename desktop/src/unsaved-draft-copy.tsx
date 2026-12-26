import React,{useRef,useState,useEffect} from 'react';
import {invoke} from '@tauri-apps/api/core';

export function UnsavedDraftCopy({buffer,label='Portable copy'}:{buffer:string;label?:string}){
  const [pending,setPending]=useState(false),[message,setMessage]=useState('');
  const epoch=useRef(0);
  useEffect(()=>{epoch.current++;setPending(false);setMessage('');},[buffer]);
  useEffect(()=>()=>{epoch.current++;},[]);
  async function save(){
    if(pending)return;const turn=++epoch.current;setPending(true);setMessage('');
    try{
      const result=await invoke<{state:string;filename?:string}>('save_unsaved_draft_copy',{buffer});
      if(turn!==epoch.current)return;
      if(result.state==='saved_private_copy'&&result.filename==='ProductBrain-unsaved-draft.json')
        setMessage('Private draft copy saved. It is not an approved or saved product revision.');
      else if(result.state==='cancelled')setMessage('No copy saved. Your unsaved text is still here.');
      else setMessage('Copy was not confirmed. Check the destination or choose a different private folder. Existing files are not replaced.');
    }catch{if(turn===epoch.current)setMessage('Copy was not confirmed. Check the destination or choose a different private folder. Your unsaved text is still here.');}
    finally{if(turn===epoch.current)setPending(false);}
  }
  return <div className="unsaved-draft-copy">
    <label>{label}<textarea aria-label={label} readOnly rows={6} value={buffer}/></label>
    <button type="button" className="quiet" disabled={pending} onClick={()=>void save()}>Save private draft copy</button>
    {pending&&<p role="status">Saving exact unsaved text locally…</p>}
    {message&&<p role="status">{message}</p>}
  </div>;
}
