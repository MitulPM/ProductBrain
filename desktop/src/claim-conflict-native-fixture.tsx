import React,{useCallback,useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ClaimConflict} from './claim-conflict';
import {handleKey,type ConflictHandle,type ConflictOriginal,type ConflictResult} from './claim-conflict-model';

const keys=['opposite','disjoint','unknown','same','fallback','denied'] as const;
type Scenario=typeof keys[number];
export type ConflictFixturePacket={
  state:'claim_conflict_fixture'; originals:ConflictOriginal[]; scenarios:Record<Scenario,ConflictResult>;
};
export function ClaimConflictNativeFixture({packet}:{packet:ConflictFixturePacket}) {
  const [scenario,setScenario]=useState<Scenario>('opposite');
  const root=useRef<HTMLElement>(null);
  const read=useCallback(async (handle:ConflictHandle,signal:AbortSignal)=>
    signal.aborted?null:packet.originals.find(row=>handleKey(row)===handleKey(handle))??null,[packet]);
  useEffect(()=>{if(root.current)void verify(root.current);},[packet]);
  return <main ref={root} aria-label="Disposable conflict replay">
    <p>Installed smoke fixture · Fictional records only. No live case or investigation sender.</p>
    <div aria-label="Disposable comparison controls">{keys.map(key=><button type="button" className="quiet" key={key}
      onClick={()=>setScenario(key)}>Fixture: {key}</button>)}</div>
    <ClaimConflict fixture scopeKey={'fixture-firline:'+scenario} comparison={packet.scenarios[scenario]} readExact={read}/>
  </main>;
}

async function verify(root:HTMLElement) {
  const result:Record<string,boolean>={};
  const button=(label:string)=>[...root.querySelectorAll('button')].find(item=>item.textContent?.trim()===label);
  const rendered=()=>root.querySelector<HTMLElement>('.claim-conflict');
  async function until(test:()=>unknown) {
    for(let i=0;i<85;i++) {
      if(test())return true;
      await new Promise(resolve=>setTimeout(resolve,35));
    }
    return false;
  }
  try {
    await until(()=>rendered() && button('Preview investigation'));
    const originals=()=>[...root.querySelectorAll('.claim-conflict__passages pre')].map(node=>node.textContent);
    result.originals=JSON.stringify(originals())===JSON.stringify(['Annual guests can comment.\r\n','Annual guests cannot comment.\n']);
    result.sharedOrigin=!!rendered()?.textContent?.includes('Repetition does not settle the disagreement.')
      && !!rendered()?.textContent?.includes('Approved rule at that revision') && !!rendered()?.textContent?.includes('Observation');
    button('Preview investigation')?.click();
    await until(()=>document.activeElement===root.querySelector('.investigation-preview h3'));
    const preview=root.querySelector('.investigation-preview textarea') as HTMLTextAreaElement|null;
    result.previewOnly=!!preview?.value.includes('fixture-guest-a#text')&&!!preview?.value.includes('fixture-guest-b#text')
      && !!preview?.value.includes('This preview has not been sent.') && !button('Launch agent');
    root.querySelector('.investigation-preview h3')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    result.focus=await until(()=>document.activeElement===button('Preview investigation')&&!root.querySelector('.investigation-preview'));
    const paths=[
      ['disjoint','disjoint','Different audiences or conditions','Enterprise guests cannot comment.\n'],
      ['unknown','unresolved','We can’t establish whether these claims conflict','Some guests cannot comment.\n'],
      ['same','same','These claims agree','Annual guests can comment.\n'],
      ['fallback','fallback','Original passages · not compared','Annual guests cannot comment.\n'],
    ] as const;
    for(const [scenario,reportKey,heading,excerpt] of paths) {
      button('Fixture: '+scenario)?.click();
      result[reportKey]=await until(()=>rendered()?.querySelector('h2')?.textContent===heading && !button('Preview investigation')
        && originals().includes(excerpt) && originals().length===2 && !root.querySelector('.investigation-preview'));
    }
    button('Fixture: denied')?.click();
    result.denied=await until(()=>root.querySelector('.claim-conflict--unavailable') &&
      !root.querySelector('.claim-conflict__passages')&&!root.querySelector('.investigation-preview'));
  } finally { await invoke('claim_conflict_observed',{result}).catch(()=>{}); }
}
