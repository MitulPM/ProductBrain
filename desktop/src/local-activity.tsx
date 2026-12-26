import React,{useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readLocalActivity,type LocalActivity as Observation} from './local-activity-model';

const windows={visible:'Window visible',minimized:'Window minimized',hidden:'Window hidden',unknown:'Window state unknown'};
const actions={none:'No minimize requested',minimize_requested:'Minimize requested',focused_after_minimize:'Window focused again after minimize request'};
const sleep={no_resume_observed:'No resume observed between available checks',resume_observed:'Resume observed during this session',unknown:'Sleep and resume state unknown'};
const links={local_link:'Active local link observed (Internet not checked)',no_active_link:'No active local link observed (Internet not checked)',unknown:'Local link unknown (Internet not checked)'};
export function LocalActivity(){
  const [observation,setObservation]=useState<Observation|null>(null),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
  const pending=useRef(false);
  async function run(name:'inspect_local_lifecycle'|'minimize_product_window'){
    if(pending.current)return;
    pending.current=true;setBusy(true);setNotice('');setObservation(null);
    try{
      const reply=await invoke<unknown>(name);
      if(name==='inspect_local_lifecycle'){
        const next=readLocalActivity(reply);
        if(!next)throw Error();
        setObservation(next);
      }else setNotice('Minimize requested. Return through your system taskbar or window switcher.');
    }catch{setNotice(name==='inspect_local_lifecycle'?'Local activity could not be checked. No background work was started.':'Could not minimize the window. Your local session is unchanged.');}
    finally{pending.current=false;setBusy(false);}
  }
  return <div className="pb-local-activity">
    <p>Minimize keeps your local session open in the system taskbar. Close the window or Quit to end it.</p>
    <button type="button" className="quiet" disabled={busy} onClick={()=>void run('inspect_local_lifecycle')}>Check local activity</button>
    <button type="button" className="quiet" disabled={busy} onClick={()=>void run('minimize_product_window')}>Minimize ProductBrain</button>
    {notice&&<p role="status">{notice}</p>}
    {observation&&<dl aria-label="Local activity checked">
      <div><dt>Window</dt><dd>{windows[observation.window]}</dd></div>
      <div><dt>Last window action</dt><dd>{actions[observation.window_action]}</dd></div>
      <div><dt>Sleep and resume</dt><dd>{sleep[observation.sleep]}</dd></div>
      <div><dt>Local link</dt><dd>{links[observation.local_link]}</dd></div>
      <div><dt>Last local activity check</dt><dd>{observation.checked_at_ms===null?'Not recorded':new Date(observation.checked_at_ms).toISOString()}</dd></div>
    </dl>}
    <p>Next scheduled scope: None. Selected-file checks stay in Sources.</p>
  </div>;
}
