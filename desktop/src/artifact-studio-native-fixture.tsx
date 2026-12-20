import React,{useEffect,useRef} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ArtifactStudio} from './artifact-studio';
import {specimen} from './artifact-studio-fixture-data';

export function ArtifactStudioNativeFixture() {
  const root=useRef<HTMLElement>(null);
  useEffect(()=>{if(root.current)void verify(root.current);},[]);
  return <main ref={root} aria-label="Disposable Artifact Studio replay">
    <ArtifactStudio source={specimen} fixture />
  </main>;
}

async function verify(root:HTMLElement) {
  const result:Record<string,boolean>={};
  let step='setup';
  const button=(text:string)=>[...root.querySelectorAll('button')].find(node=>node.textContent?.trim()===text&&!node.disabled);
  const textarea=()=>root.querySelector<HTMLTextAreaElement>('.artifact-studio textarea');
  const previewHeading=()=>root.querySelector('.artifact-studio__preview h3');
  const select=(label:string)=>[...root.querySelectorAll('select')].find(node=>node.closest('label')?.firstChild?.textContent===label);
  function choose(node:HTMLSelectElement,value:string) {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value')?.set?.call(node,value);
    node.dispatchEvent(new Event('change',{bubbles:true}));
  }
  async function need<T>(phase:string,read:()=>T|null|undefined|false):Promise<T> {
    step=phase;
    for(let i=0;i<80;i++) {
      const ready=read();
      if(ready)return ready;
      await new Promise(resolve=>setTimeout(resolve,35));
    }
    throw new Error('Fixture phase incomplete.');
  }
  const privateWords=/QA-PB-PRIVATE|Alder|private-decision|#text|fixture-linux|19%|17 workspaces|9–12 July/;
  try {
    choose(await need('setup',()=>select('Audience')),'qa');
    await need('setup',()=>select('Recipient')?.value==='qa-review-a');
    root.querySelectorAll<HTMLInputElement>('input[type=checkbox]').forEach(box=>box.click());
    (await need('qa-preview',()=>button('Build local preview'))).click();
    const qa=await need('qa-preview',textarea);
    result.qaExact=qa.readOnly&&qa.value.includes('QA-PB-PRIVATE-017')&&qa.value.includes('Alder asked for 12 extra seats');
    await need('qa-focus',()=>document.activeElement===previewHeading());
    (await need('select-text',()=>button('Select preview text'))).click();
    result.selectText=await need('select-text',()=>document.activeElement===qa&&qa.selectionStart===0&&qa.selectionEnd===qa.value.length);

    choose(await need('invalidate',()=>select('Audience')),'investor');
    result.invalidated=await need('invalidate',()=>!textarea()&&select('Recipient')?.value==='investor-review-a');
    (await need('investor-preview',()=>button('Build local preview'))).click();
    const investor=await need('investor-preview',textarea);
    const output=investor.value;
    result.redacted=investor.readOnly&&!privateWords.test(output)
      &&output.includes('No externally approved outcome is available.')
      &&!!root.querySelector('.artifact-studio details')?.textContent?.includes('Unapproved observations and forecasts');
    result.protected=output.includes('Guest comments must not add a paid seat.')
      &&output.includes('Existing paid editors keep editing access.')
      &&output.includes('Earlier invitations retain their current access until the exception is decided.')
      &&output.includes('Whether earlier invitations qualify has not been decided.');
    result.noEffect=output.includes('No release is authorized.')
      &&!!root.querySelector('.artifact-studio__preview')?.textContent?.includes('Nothing sent')
      &&![...root.querySelectorAll('button')].some(node=>/^(send|save|download|export|approve|release)\b/i.test(node.textContent?.trim()??''));

    choose(await need('recipient-denied',()=>select('Recipient')),'investor-unreviewed');
    await need('recipient-denied',()=>!textarea());
    (await need('recipient-denied',()=>button('Build local preview'))).click();
    result.blocked=await need('recipient-denied',()=>!textarea()&&
      !!root.querySelector('[role=alert]')?.textContent?.includes('No reviewed preview scope is available for this recipient.'));
    choose(await need('return-focus',()=>select('Recipient')),'investor-review-a');
    await need('return-focus',()=>!root.querySelector('[role=alert]')&&select('Recipient')?.value==='investor-review-a');
    (await need('return-focus',()=>button('Build local preview'))).click();
    await need('return-focus',()=>!!textarea()&&document.activeElement===previewHeading());
    previewHeading()?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    result.returnFocus=await need('return-focus',()=>!textarea()
      &&document.activeElement===button('Build local preview')&&root.querySelectorAll('input[type=checkbox]:checked').length===2);
    step='done';
  } catch {
    // Pass categorical progress only, never the brief or source contents.
  } finally { await invoke('artifact_studio_observed',{result,step}).catch(()=>{}); }
}
