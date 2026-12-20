import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ArtifactReleaseReview} from './artifact-release-review';
import {prepareOwnerReview,releaseBindingId,SyntheticReleaseLedger,type OwnerReleaseSnapshot,type ReleaseContext}
  from './artifact-release-model';
import {releaseFixture} from './artifact-release-fixture-data';

type Setups={first:OwnerReleaseSnapshot; revised:OwnerReleaseSnapshot};
export function ArtifactReleaseNativeFixture() {
  const [setups,setSetups]=useState<Setups>();
  const [snapshot,setSnapshot]=useState<OwnerReleaseSnapshot>();
  const [context,setContext]=useState<ReleaseContext>();
  const [open,setOpen]=useState(false), [uncertain,setUncertain]=useState(false);
  const root=useRef<HTMLElement>(null), trigger=useRef<HTMLButtonElement>(null), restore=useRef(false);
  const ledger=useRef(new SyntheticReleaseLedger());
  const consents=useRef(0);
  useEffect(()=>{
    let mounted=true;
    const revision={...releaseFixture,fields:releaseFixture.fields.map(row=>row.key==='unknowns'?
      {...row,text:row.text+' Rehearsal: another proof gap was added.'}:row)};
    void Promise.all([prepareOwnerReview(releaseFixture),prepareOwnerReview(revision)]).then(([first,revised])=>{
      if(!first||!revised||first.digest===revised.digest)throw Error('Invalid fixture snapshots.');
      if(mounted)setSetups({first,revised});
    }).catch(()=>{if(mounted) void invoke('artifact_release_observed',{result:{},step:'fixture-preparation'}).catch(()=>{});});
    return()=>{mounted=false;};
  },[]);
  useEffect(()=>{if(root.current&&setups)void observe(root.current,ledger.current);},[setups]);
  useLayoutEffect(()=>{if(!open&&restore.current)trigger.current?.focus();},[open]);

  return <main ref={root} aria-label="Disposable owner review replay">
    {!open? <button type="button" ref={trigger} disabled={!setups}
      onClick={()=>{if(setups){setSnapshot(setups.first);setContext({binding:setups.first.binding,mayInspect:true});setOpen(true);}}}>
      Prepare fictional owner review
    </button>: snapshot&&context&&setups&& <>
      <ArtifactReleaseReview snapshot={snapshot} context={context} clock={()=>200}
        rehearsal={{ledger:ledger.current,outcome:uncertain?'uncertain':'received'}}
        onReturn={()=>{restore.current=true;setOpen(false);}}/>
      <div aria-label="Fictional rehearsal controls">
        <button type="button" onClick={()=>setContext({...context,consent:{
          owner:true,mode:'synthetic-only',state:'active',id:'fixture-rehearsal-'+String(++consents.current),
          bindingId:releaseBindingId(context.binding),digest:snapshot.digest,expiresAt:250,
        }})}>Fixture: authorize rehearsal</button>
        <button type="button" onClick={()=>setContext({...context,binding:{...context.binding,
          recipientId:'fixture-reviewer-b',recipientLabel:'Different fictional reviewer'}})}>Fixture: change recipient</button>
        <button type="button" onClick={()=>setContext({...context,binding:setups.first.binding})}>Fixture: restore recipient</button>
        <button type="button" onClick={()=>setSnapshot(setups.revised)}>Fixture: revise exact text</button>
        <button type="button" aria-pressed={uncertain} onClick={()=>setUncertain(value=>!value)}>Fixture: uncertain response</button>
      </div>
    </>}
  </main>;
}

async function observe(root:HTMLElement,ledger:SyntheticReleaseLedger) {
  const result:Record<string,boolean>={};
  let step='open';
  const button=(label:string)=>[...root.querySelectorAll('button')].find(node=>node.textContent?.trim()===label&&!node.disabled);
  const panel=()=>root.querySelector<HTMLElement>('.artifact-release');
  const text=()=>panel()?.querySelector<HTMLTextAreaElement>('textarea');
  const digest=()=>panel()?.querySelector('code')?.textContent;
  const complete=()=>panel()?.textContent??'';
  async function need<T>(phase:string,read:()=>T|false|null|undefined):Promise<T> {
    step=phase;
    for(let i=0;i<85;i++){
      const found=read();if(found)return found;
      await new Promise(resolve=>setTimeout(resolve,35));
    }
    throw Error('Rehearsal phase incomplete.');
  }
  const click=async(phase:string,label:string)=>(await need(phase,()=>button(label))).click();
  try {
    await click('open','Prepare fictional owner review');
    const field=await need('review',text);
    const firstDigest=await need('review',digest);
    result.review=/^[a-f0-9]{64}$/.test(firstDigest)&&field.readOnly&&
      field.value.includes('Guest comments must not add a paid seat.')&&
      complete().includes('Fictional investor reviewer')&&complete().includes('Disposable rehearsal inbox')
      &&complete().includes('Private customer identifiers removed.');
    await click('local-preparation','Select private copy');
    result.localOnly=await need('local-preparation',()=>document.activeElement===field&&field.selectionStart===0&&
      field.selectionEnd===field.value.length&&!button('Record rehearsal receipt')&&ledger.attempts===0);
    result.noTransport=complete().includes('No real transmission is available.')&&
      ![...panel()!.querySelectorAll('button')].some(node=>/^(save|send|download|release|export)\b/i.test(node.textContent?.trim()??''));
    await click('synthetic-receipt','Fixture: authorize rehearsal');
    await click('synthetic-receipt','Record rehearsal receipt');
    result.receipt=await need('synthetic-receipt',()=>complete().includes('Synthetic receipt SYNTHETIC-1. Nothing sent.')
      &&!button('Record rehearsal receipt')&&ledger.attempts===1);

    await click('changed-recipient','Fixture: change recipient');
    result.recipient=await need('changed-recipient',()=>!text()&&
      !!panel()?.querySelector('[role=alert]')?.textContent?.includes('recipient')&&!button('Record rehearsal receipt'));
    await click('changed-digest','Fixture: restore recipient');
    await need('changed-digest',()=>digest()===firstDigest);
    await click('changed-digest','Fixture: revise exact text');
    result.digest=await need('changed-digest',()=>!!digest()&&digest()!==firstDigest&&
      !!text()?.value.includes('another proof gap')&&complete().includes('not authorized for this recipient')&&
      !button('Record rehearsal receipt')&&ledger.attempts===1);

    await click('uncertain','Fixture: uncertain response');
    await click('uncertain','Fixture: authorize rehearsal');
    await click('uncertain','Record rehearsal receipt');
    await need('uncertain',()=>complete().includes('Rehearsal outcome unknown · SYNTHETIC-2. Do not resend.'));
    await click('uncertain','Fixture: uncertain response');
    await click('uncertain','Fixture: authorize rehearsal');
    result.uncertain=await need('uncertain',()=>complete().includes('Do not resend.')&&!button('Record rehearsal receipt')&&ledger.attempts===2);
    await click('return-focus','Back to preparation');
    result.focus=await need('return-focus',()=>!panel()&&document.activeElement===button('Prepare fictional owner review'));
    step='done';
  } catch {
    // Only fixed phase labels and booleans leave the fixture.
  } finally {
    await invoke('artifact_release_observed',{result,step}).catch(()=>{});
  }
}
