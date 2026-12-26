import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

import {type WorkspaceProfile,validProfile,readProfiles} from './workspace-profile-model';
import './workspace-profile-choice.css';
export function WorkspaceProfileChoice({selected,onSelect,onBusy,disabled}:{selected:WorkspaceProfile;
  onSelect:(profile:WorkspaceProfile)=>void;onBusy:(busy:boolean)=>void;disabled:boolean}){
  const [open,setOpen]=useState(false),[rows,setRows]=useState<WorkspaceProfile[]>([]),[label,setLabel]=useState('');
  const [unavailable,setUnavailable]=useState(0),[catalogReady,setCatalogReady]=useState(false);
  const [catalogFailure,setCatalogFailure]=useState<'native'|'invalid'|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const id=useId();
  const pending=useRef(false),alive=useRef(true),launcher=useRef<HTMLButtonElement>(null);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  async function run(operation:()=>Promise<void>){
    if(pending.current||disabled)return;
    pending.current=true;setBusy(true);onBusy(true);setError('');
    try{await operation();}catch{if(alive.current)setError('Couldn’t choose that private workspace. Your selected workspace is unchanged.');}
    finally{pending.current=false;if(alive.current){setBusy(false);onBusy(false);}}
  }
  async function show(){
    setOpen(true);setRows([]);setCatalogReady(false);setUnavailable(0);setCatalogFailure(null);
    let raw:unknown;
    try{raw=await invoke<unknown>('list_workspace_profiles');}
    catch{if(alive.current)setCatalogFailure('native');throw Error();}
    const response=readProfiles(raw);
    if(!response){if(alive.current)setCatalogFailure('invalid');throw Error();}
    if(alive.current){setRows(response.profiles);setUnavailable(response.unavailable);setCatalogReady(true);}
  }
  function selectedDone(profile:WorkspaceProfile){if(alive.current){onSelect(profile);setOpen(false);setLabel('');requestAnimationFrame(()=>launcher.current?.focus());}}
  return <div className="pb-onboarding-note pb-profile-choice" aria-label="Workspace selection">
    <p>Workspace: <strong>{selected.label}</strong></p>
    <button type="button" className="quiet" ref={launcher} disabled={disabled} aria-disabled={disabled||busy}
      aria-expanded={open} aria-controls={id+'-panel'} onClick={()=>{
        if(disabled||pending.current)return;
        if(open){setOpen(false);setError('');}else void run(show);
      }}>
      {open?'Close workspace chooser':'Choose a workspace'}
    </button>
    {open&&<section id={id+'-panel'} aria-label="Choose your private workspace">
      <p>Choose before opening ProductBrain. To change workspaces later, save your draft, quit, then reopen the app.</p>
      <p role="status">{
        catalogReady ? busy ? 'Updating private workspace selection…' : unavailable>0 ? 'Private workspace list partially available.' : 'Private workspace list ready. New workspace creation available.'
          : catalogFailure==='native' ? 'Private workspace list unavailable. Native request failed.'
          : catalogFailure==='invalid' ? 'Private workspace list unavailable. Response could not be verified.'
          : 'Loading private workspace list…'
      }</p>
      {rows.map(p=><button type="button" className="quiet" key={p.id} disabled={busy||disabled} aria-pressed={selected.id===p.id}
        onClick={()=>void run(async()=>{const id=await invoke<unknown>('select_workspace_profile',{id:p.id});if(id!==p.id)throw Error();selectedDone(p);})}>
        {p.label}{p.id===selected.id?' · Selected':''}
      </button>)}
      {unavailable>0&&<p role="status">{unavailable} private {unavailable===1?'workspace entry is':'workspace entries are'} unavailable. Healthy workspaces are still accessible; creating new workspaces is disabled until the catalog is intact.</p>}
      <div className="pb-profile-name">
        <label id={id+'-name-label'} htmlFor={id+'-name'}>New workspace name</label>
        <input id={id+'-name'} type="text" aria-labelledby={id+'-name-label'} value={label} disabled={busy||disabled||!catalogReady||unavailable>0}
          maxLength={80} onChange={e=>setLabel(e.target.value)}/>
      </div>
      <button type="button" disabled={busy||disabled||!catalogReady||unavailable>0||!label.trim()}
        onClick={()=>void run(async()=>{const result=await invoke<unknown>('create_workspace_profile',{label:label.trim()});if(!validProfile(result)||result.id==='local-default')throw Error();selectedDone(result);})}>
        Create private workspace
      </button>
      <p>New workspaces start empty. Agent setup and command-line access remain limited to the default workspace.</p>
    </section>}
    {error&&<p role="alert">{error}</p>}
  </div>;
}
