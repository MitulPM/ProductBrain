import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
type Receipt={version:string;host:string;project:string;files:Record<string,string>};
type Preview={state:'preview'|'uninstall_preview';ticket:string;confirmation:string;choice:'install'|'uninstall';
  version:string;legacy_unchanged:string[];legacy_uninspected?:string[];diff:Record<string,string>;project:string;project_name:string;
  data_access_granted:false;host_settings_changed:false;receipt?:Receipt};
const names=['.agents/skills/productbrain/SKILL.md','.agents/skills/productbrain/references/read.md',
  '.agents/skills/productbrain/references/unavailable.md','.agents/skills/productbrain/.productbrain-install.json'].sort();
const hex=(value:unknown,size:number):value is string=>typeof value==='string'&&value.length===size&&/^[0-9a-f]+$/.test(value);
function validReceipt(value:Receipt|undefined,project:string):value is Receipt{
  return !!value&&value.version==='1'&&value.host==='codex'&&value.project===project&&!!value.files&&
    Object.keys(value.files).sort().join('|')===['SKILL.md','references/read.md','references/unavailable.md'].sort().join('|')&&
    Object.values(value.files).every(item=>hex(item,64));
}
function validPreview(value:unknown):value is Preview{
  const result=value as Preview;
  return !!result&&['preview','uninstall_preview'].includes(result.state)&&
    result.choice===(result.state==='preview'?'install':'uninstall')&&hex(result.ticket,32)&&hex(result.confirmation,64)&&
    result.version==='1'&&typeof result.project==='string'&&result.project.startsWith('/')&&result.project.length<=4096&&
    typeof result.project_name==='string'&&result.project_name.length>0&&result.project_name.length<=256&&
    result.data_access_granted===false&&result.host_settings_changed===false&&Array.isArray(result.legacy_unchanged)&&
    result.legacy_unchanged.length<=3&&result.legacy_unchanged.every(name=>typeof name==='string'&&name.endsWith('/productbrain-graph'))&&
    (result.legacy_uninspected===undefined||Array.isArray(result.legacy_uninspected)&&result.legacy_uninspected.length<=3&&result.legacy_uninspected.every(name=>typeof name==='string'&&name.endsWith('/productbrain-graph')))&&
    !!result.diff&&Object.keys(result.diff).sort().join('|')===names.join('|')&&
    Object.values(result.diff).every(diff=>typeof diff==='string'&&diff.length<=65536)&&
    (result.state==='preview'||validReceipt(result.receipt,result.project));
}
export function ProjectSkillSetup(){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),opener=useRef<HTMLButtonElement>(null),active=useRef(false),epoch=useRef(0);
  const [open,setOpen]=useState(false),[pending,setPending]=useState(false),[preview,setPreview]=useState<Preview>(),[diff,setDiff]=useState(false);
  const [status,setStatus]=useState(''),[installed,setInstalled]=useState<Receipt>();
  const clear=()=>{epoch.current++;if(active.current)void invoke('edit_draft',{operation:'close_project_skill',value:null}).catch(()=>{});active.current=false;};
  useLayoutEffect(()=>()=>clear(),[]);
  useLayoutEffect(()=>{if(preview)heading.current?.focus();},[preview]);
  async function inspect(choose:boolean){
    if(pending)return;const current=++epoch.current;setPending(true);setPreview(undefined);setDiff(false);setStatus('');
    setInstalled(undefined);if(choose){active.current=true;}
    try{
      const answer=choose?await invoke<unknown>('choose_project_skill_folder'):await invoke<unknown>('edit_draft',{operation:'inspect_project_skill',value:null});
      if(current!==epoch.current)return;
      if(validPreview(answer)){setPreview(answer);if(answer.state==='uninstall_preview')setInstalled(answer.receipt);}
      else if((answer as {state?:string})?.state==='cancelled'){active.current=false;setStatus('No project selected.');}
      else setStatus('This project or its existing skill could not be checked. No files were changed.');
    }catch{if(current===epoch.current)setStatus('Could not inspect the selected project.');}
    finally{if(current===epoch.current)setPending(false);}
  }
  async function apply(){
    if(!preview||!diff||pending)return;
    const current=++epoch.current;setPending(true);setStatus('');
    try{
      const answer=await invoke<{state:string;receipt?:Receipt;data_access_granted?:boolean;host_settings_changed?:boolean}>('edit_draft',{operation:'apply_project_skill',
        value:{ticket:preview.ticket,confirmation:preview.confirmation,choice:preview.choice}});
      if(current!==epoch.current)return;setPreview(undefined);setDiff(false);
      if(preview.choice==='install'&&answer.state==='installed'&&validReceipt(answer.receipt,preview.project)&&answer.data_access_granted===false&&answer.host_settings_changed===false){
        setInstalled(answer.receipt);setStatus('ProductBrain skill installed in this project. No host settings or data access changed.');
      }else if(preview.choice==='uninstall'&&answer.state==='uninstalled'&&answer.data_access_granted===false&&answer.host_settings_changed===false){
        setInstalled(undefined);setStatus('ProductBrain skill removed. Other project skills and settings are unchanged.');
      }else {setInstalled(undefined);setStatus('The exact change could not be confirmed. Inspect this project again before retrying.');}
    }catch{if(current===epoch.current){setPreview(undefined);setDiff(false);setInstalled(undefined);setStatus('The change could not be confirmed. Inspect this project again.');}}
    finally{if(current===epoch.current)setPending(false);}
  }
  function close(){clear();setOpen(false);setPreview(undefined);setInstalled(undefined);setPending(false);setDiff(false);setStatus('');requestAnimationFrame(()=>opener.current?.focus());}
  return <section className="project-skill-setup" aria-labelledby={id}
    onKeyDown={event=>{if(event.key==='Escape'&&open&&!pending){event.preventDefault();event.stopPropagation();close();}}}>
    <h4 id={id}>Codex project skill</h4>
    {!open?<button type="button" ref={opener} className="quiet" onClick={()=>setOpen(true)}>Set up Codex project skill</button>:<>
      <p>Install the local workflow for one project. This does not connect an account, launch an agent, or grant access to ProductBrain data.</p>
      <button type="button" className={active.current?'quiet':undefined} disabled={pending} onClick={()=>void inspect(true)}>{active.current?'Choose another project':'Choose Codex project folder'}</button>
      {preview&&<article className="project-skill-review">
        <h5 ref={heading} tabIndex={-1}>{preview.choice==='install'?'Review skill installation':'Review skill removal'}</h5>
        <p><strong>{preview.project_name}</strong> · Skill version {preview.version}</p>
        <details><summary>Selected project location</summary><code>{preview.project}</code></details>
        {preview.legacy_unchanged.length?<p>Existing graph skill detected. It stays unchanged and retains its own triggers.</p>:<p>No existing graph skill detected in the checked locations.</p>}
        {!!preview.legacy_uninspected?.length&&<p>Some other skill locations could not be inspected; nothing in them will change.</p>}
        <button type="button" className="quiet" aria-expanded={diff} disabled={pending} onClick={()=>setDiff(value=>!value)}>{diff?'Hide file differences':'Review exact file differences'}</button>
        {diff&&<div className="project-skill-diff" tabIndex={0} role="region" aria-label="Exact project skill differences">
          {Object.entries(preview.diff).map(([path,text])=><div key={path}><h6>{path}</h6><pre>{text}</pre></div>)}
        </div>}
        <button type="button" disabled={!diff||pending} onClick={()=>void apply()}>{preview.choice==='install'?'Install project skill':'Remove unchanged project skill'}</button>
      </article>}
      {installed&&<details><summary>Installed version receipt</summary><p>ProductBrain skill version {installed.version} · Codex</p>
        <p>{installed.project}</p><ul>{Object.entries(installed.files).map(([file,hash])=><li key={file}>{file}<br/><code>{hash}</code></li>)}</ul></details>}
      {active.current&&!preview&&!pending&&<button type="button" className="quiet" onClick={()=>void inspect(false)}>Inspect selected project again</button>}
      {pending&&<p role="status">Checking exact local project files…</p>}
      {status&&<p role="status">{status}</p>}
      <button type="button" className="quiet" disabled={pending} onClick={close}>Close project skill setup</button>
    </>}
  </section>;
}
