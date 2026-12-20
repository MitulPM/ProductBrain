import React, {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {SignatureDiff} from './signature-diff';
import type {DiffEvidence,DiffResult} from './signature-diff-model';

type Original = DiffEvidence & {state:'fixture_evidence';caption:string;text:string};
export type SignatureFixturePacket = {
  state:'signature_fixture'; compact:boolean; comparison:DiffResult & {fixture:true};
  refreshed:DiffResult & {fixture:true}; fixed_rows:{id:string}[]; originals:Original[];
};
const key = (target:DiffEvidence) => JSON.stringify([target.reference,target.start_line,target.end_line]);
type Trace = Partial<Record<
  'fourCases'|'layout'|'protections'|'exactOriginal'|'evidenceFocus'|'stalePreview'|'selectionUnapproved'|'fixedFallback'|'callerFocus',boolean
>>;

export function SignatureReviewNativeFixture({packet}:{packet:SignatureFixturePacket}) {
  const [opened,setOpened]=useState(false), [updated,setUpdated]=useState(false), [fixed,setFixed]=useState(false);
  const launcher=useRef<HTMLButtonElement>(null), root=useRef<HTMLElement>(null), restore=useRef(false);
  useLayoutEffect(() => { if (!opened && restore.current) launcher.current?.focus(); },[opened]);
  useEffect(() => { if (root.current) void verify(root.current,packet); },[packet]);

  return <main ref={root} className="signature-native-smoke" aria-label="Disposable signature review replay">
    <p>Installed smoke fixture · fictional inputs. No live product or approval adapter.</p>
    {opened ? <>
      <SignatureDiff fixture authorityKey="disposable-signature" diff={updated?packet.refreshed:packet.comparison}
        layout={fixed?'semantic':'adaptive'} question="Which guests should be able to comment?" scope="Firline · guest invitations"
        onReturn={()=>{restore.current=true;setOpened(false);}}
        readExact={async (locator,signal)=>{
          if (signal.aborted) return {state:'unavailable'};
          const exact=packet.originals.find(item=>item.state==='fixture_evidence' && key(item)===key(locator));
          return exact ? {state:'exact',locator:exact,caption:exact.caption,text:exact.text} : {state:'missing'};
        }} />
      <button type="button" onClick={()=>setUpdated(true)}>Fixture: Policy changed in another session</button>
      <button type="button" onClick={()=>setFixed(true)}>Fixture: Use fixed table</button>
    </> : <button ref={launcher} type="button" onClick={()=>setOpened(true)}>Review guest commenting</button>}
  </main>;
}

async function verify(root:HTMLElement,packet:SignatureFixturePacket) {
  const result:Trace={};
  const button = (label:string) => [...root.querySelectorAll('button')].find(item=>item.textContent?.trim()===label);
  const until = async (condition:()=>unknown) => {
    for (let n=0;n<90;n++) {
      if (condition()) return true;
      await new Promise<void>(resolve=>setTimeout(resolve,35));
    }
    return false;
  };
  try {
    if (packet.state!=='signature_fixture' || packet.comparison.fixture!==true || packet.refreshed.fixture!==true ||
        packet.comparison.authority!=='comparison_only' || packet.refreshed.authority!=='comparison_only') return;
    button('Review guest commenting')?.click();
    const table=()=>root.querySelector<HTMLElement>('[role=table]');
    if (!await until(()=>table() && (packet.compact ? window.innerWidth<=336 : window.innerWidth>720))) return;
    result.fourCases=root.querySelectorAll('[role=rowheader]').length===4
      && ['New guests','Earlier invitations','Paid editors','Workspace admins'].every(label=>
        [...root.querySelectorAll('[role=rowheader]')].some(item=>item.textContent?.includes(label)));
    result.layout=table()!==null && getComputedStyle(table()!).display===(packet.compact?'block':'table')
      && document.documentElement.scrollWidth<=document.documentElement.clientWidth+2;
    const protections=root.querySelector<HTMLElement>('[aria-label="Protected effects"]');
    const protection=protections?.querySelector<HTMLElement>('li');
    protection?.focus();
    result.protections=document.activeElement===protection
      && !!protections?.innerText.includes('Paid editors keep editing access')
      && !!protections?.innerText.includes('Guest comments must not add a paid seat')
      && !!root.querySelector('[aria-label="Blocking requirements"]')?.textContent?.includes('The outcome was not recorded');
    const source=protections?.querySelector<HTMLButtonElement>('[aria-label^="Read original evidence for Guest comments"]');
    source?.focus(); source?.click();
    result.exactOriginal=await until(()=>root.querySelector('pre')?.textContent==='Guest commenting must not add a paid seat.\n');
    const evidence=root.querySelector<HTMLElement>('.signature-diff__evidence');
    result.evidenceFocus=document.activeElement===evidence?.querySelector('h3');
    evidence?.querySelector('h3')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    result.evidenceFocus=result.evidenceFocus && await until(()=>!root.querySelector('.signature-diff__evidence') && document.activeElement===source);
    const newGuest=[...root.querySelectorAll('fieldset')].find(field=>field.querySelector('legend')?.textContent==='Choice for New guests');
    newGuest?.querySelectorAll('input')[1]?.click();
    button('Review selection')?.click();
    result.selectionUnapproved=await until(()=>root.innerText.includes('Included: New guests')
      && root.innerText.includes('Nothing has been applied or approved.')
      && ![...root.querySelectorAll('button')].some(item=>/confirm approval|apply proposal/i.test(item.textContent??'')));
    button('Fixture: Policy changed in another session')?.click();
    result.stalePreview=await until(()=>root.querySelector('[role=alert]')?.textContent?.includes('The revision changed')
      && !root.querySelector('.signature-diff__preview')
      && !!protections?.innerText.includes('Paid editors keep editing access'));
    button('Fixture: Use fixed table')?.click();
    result.fixedFallback=await until(()=>root.querySelector('[data-layout=semantic]') &&
      table() && getComputedStyle(table()!).display==='table'
      && packet.fixed_rows.length===root.querySelectorAll('[role=rowheader]').length);
    button('Back to review list')?.click();
    result.callerFocus=await until(()=>button('Review guest commenting')===document.activeElement);
  } finally { await invoke('signature_review_observed',{result}).catch(()=>{}); }
}
