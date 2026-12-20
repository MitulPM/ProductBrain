import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {WorkspaceShell} from './workspace-shell';
import {WorkspaceSettings} from './workspace-settings';
import {redactDiagnostics,type Background,type BackupStatus,type Grant} from './workspace-settings-model';

const fixtureProduct='settings-fixture';
const products=[{id:fixtureProduct,pickerLabel:'Recovery exercise'}];
const fixed=Date.parse('2026-12-20T04:00:00Z');
const grant:Grant={label:'Disposable read grant',expiresAt:'2026-12-21T04:00:00Z',lastProbeAt:'2026-12-19T04:00:00Z',availability:'active'};
const expired:Grant={label:'Expired connector example',expiresAt:'2026-12-19T04:00:00Z',lastProbeAt:'2026-12-18T04:00:00Z',availability:'active'};
const view=async(id:string)=>({product:id,title:'Recovery exercise'});
const pause=(ms:number)=>new Promise(resolve=>setTimeout(resolve,ms));
const button=(label:string)=>[...document.querySelectorAll<HTMLButtonElement>('button')]
  .find(node=>node.textContent?.trim()===label&&!node.closest('[hidden]')&&!node.disabled);
async function wait<T>(check:()=>T) {
  for(let i=0;i<70;i++) {const value=check();if(value)return value;await pause(35);}
  throw new Error('Settings fixture control did not appear');
}
export function WorkspaceSettingsFixture() {
  const [background,setBackground]=useState<Background>('enabled');
  const [grants,setGrants]=useState<Grant[]>([grant,expired]);
  const granted=useRef(true);
  const deniedCheck=useRef(false);
  const fetches=useRef(0);
  const settled=useRef(false);
  const checkBackup=async():Promise<BackupStatus>=>{
    if(!deniedCheck.current){deniedCheck.current=true;return 'denied';}
    // The retry only demonstrates recovery messaging. It does not claim
    // correctness of a backup verifier or import any grant from the copy.
    return 'unverified';
  };
  useEffect(()=>{
    async function replay() {
      const report={verified:false,expired:false,revoked:false,backgroundOff:false,denialSafe:false,retrySafe:false,redacted:false,focus:false,localDraft:false};
      try{
        const draft=await wait(()=>document.querySelector<HTMLInputElement>('input[aria-label="Local draft fixture"]'));
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set?.call(draft,'Unrelated local work');
        draft.dispatchEvent(new Event('input',{bubbles:true}));
        const opener=await wait(()=>button('Settings'));
        opener.focus();opener.click();
        const pane=await wait(()=>document.querySelector<HTMLElement>('#pb-workspace-settings'));
        await wait(()=>document.activeElement===pane.querySelector('h2'));
        report.expired=[...pane.querySelectorAll('li')].some(item=>item.textContent?.includes(expired.label)
          && item.textContent.includes('Expired')&&!item.textContent.includes('Probe succeeded'));
        (await wait(()=>button('Turn off background work'))).click();
        report.backgroundOff=await wait(()=>pane.querySelector('[role="status"]')?.textContent?.trim()==='Off');
        (await wait(()=>button('Revoke future access'))).click();
        const confirm=await wait(()=>button('Confirm revoke'));
        const queued=pause(140).then(()=>{if(granted.current)fetches.current++;settled.current=true;});
        confirm.focus();confirm.click();
        await queued;
        report.revoked=settled.current&&fetches.current===0&&pane.textContent!.includes('Revoked');
        (await wait(()=>button('Check backup integrity'))).click();
        report.denialSafe=await wait(()=>pane.textContent?.includes('Your workspace is unchanged.')&&pane.textContent.includes('Backup location could not be read'));
        (await wait(()=>button('Try backup check again'))).click();
        report.retrySafe=await wait(()=>pane.textContent?.includes('Backup integrity not verified')&&!granted.current&&!button('Restore'));
        (await wait(()=>button('Preview redacted diagnostics'))).click();
        report.redacted=await wait(()=>pane.textContent?.includes('0.0.3')&&!/hidden-token|private-folder|private-product/.test(pane.innerHTML));
        pane.querySelector('h2')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
        report.focus=await wait(()=>document.activeElement===opener&&!document.getElementById('pb-workspace-settings'));
        report.localDraft=draft.isConnected&&draft.value==='Unrelated local work';
        report.verified=Object.entries(report).every(([key,value])=>key==='verified'||value===true);
      }catch{/* failing marker only */}
      await invoke('workspace_settings_observed',{result:report});
    }
    void replay();
  },[]);
  return <main className="welcome-shell welcome-shell--workspace">
    <WorkspaceShell enabled fixture fallback={null} products={products} initialProduct={fixtureProduct} readProduct={view}
      render={()=> <label>Unrelated local draft<input aria-label="Local draft fixture" /></label>}
      settings={<WorkspaceSettings now={fixed} fixture state={{background,grants,backup:'unverified'}}
        stopBackground={()=>setBackground('off')} revoke={index=>{
          if(index===0)granted.current=false;
          setGrants(old=>old.map((entry,i)=>i===index?{...entry,availability:'revoked'}:entry));
        }} checkBackup={checkBackup}
        readDiagnostics={async()=>redactDiagnostics({state:'ready',app_version:'0.0.3',engine_version:'0.0.3',protocol_version:1,
          token:'hidden-token',directory:'private-folder',product:'private-product'})} />} />
  </main>;
}
