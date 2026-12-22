import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import type {DeclaredValue,OwnerBaselinePreview} from './baseline-owner-review-model';

export type BaselineReceipt={state:'recorded';receipt:string;version:number;recorded_at:string};
type Prepared={state:'review_required';review_digest:string;selection:{metadata?:{conditions:unknown};basis:{product:string;draft:string;case_id:string;draft_revision:number;draft_receipt:string;
  draft_case?:{name:string;condition:string;outcome:string|null};pins:{reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string}[]}}};
const disclosure=(value:DeclaredValue)=>({state:value.kind,items:value.kind==='recorded'?[value.text]:[]});
const id=/^[a-f0-9]{32}$/;
const hash=/^[a-f0-9]{64}$/;
function isReceipt(value:unknown):value is BaselineReceipt{
  if(!value||typeof value!=='object')return false;
  const item=value as Partial<BaselineReceipt>;
  return item.state==='recorded'&&typeof item.receipt==='string'&&id.test(item.receipt)&&
    Number.isSafeInteger(item.version)&&item.version!>0&&typeof item.recorded_at==='string'&&Number.isFinite(Date.parse(item.recorded_at));
}
const rejected='This exact draft or citation could not be rechecked. Return to review before approving.';

export function BaselineApprovalAction({preview,onRecorded,onBusy,onSetAside}:{
  preview:OwnerBaselinePreview;onRecorded:(receipt:BaselineReceipt)=>void;onBusy:(busy:boolean)=>void;onSetAside?:()=>void;
}){
  const [preparation,setPreparation]=useState<Prepared>();
  const [message,setMessage]=useState('');
  const [ready,setReady]=useState(false),[pending,setPending]=useState(false);
  const mounted=useRef(false),inFlight=useRef(false),recovery=useRef(false);
  const {basis,protections,exclusions,questions,effectiveFrom,effectiveUntil}=preview;
  const scope={product:basis.product,case_id:basis.saved.id};
  const locator={reference:basis.evidence.reference,start_line:basis.evidence.startLine??null,end_line:basis.evidence.endLine??null};
  const data={...scope,draft:basis.draft,draft_revision:basis.revision,draft_receipt:basis.receipt,locators:[locator],
    metadata:{conditions:[preview.structuredConditions??{condition:basis.saved.condition}],outcome:basis.saved.outcome,protections:disclosure(protections),
      exclusions:disclosure(exclusions),questions:disclosure(questions),effective_from:effectiveFrom,
      effective_end:effectiveUntil.kind==='date'?{state:'at',at:effectiveUntil.utc}:{state:effectiveUntil.kind}}};
  useEffect(()=>{
    mounted.current=true;
    async function prepare(){
      try{
        const reply=await invoke<Prepared|BaselineReceipt|{state:'unavailable'}>('edit_draft',{operation:'prepare_baseline',value:data});
        if(!mounted.current)return;
        if(isReceipt(reply)){onRecorded(reply);return;}
        if(reply.state!=='review_required'||!hash.test(reply.review_digest))throw Error();
        const exact=reply.selection.basis, [pin]=exact.pins;
        const raw=new TextEncoder().encode(basis.evidence.quote);
        const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
        if(preview.structuredConditions){
          const groups=reply.selection.metadata?.conditions;
          if(!Array.isArray(groups)||groups.length!==1||!groups[0]||typeof groups[0]!=='object'||Array.isArray(groups[0])||
             JSON.stringify(Object.entries(groups[0]).sort())!==JSON.stringify(Object.entries(preview.structuredConditions).sort())||
             exact.draft_case?.condition!==basis.saved.condition||exact.draft_case?.name!==basis.saved.name||
             exact.draft_case?.outcome!==basis.saved.outcome)throw Error();
        }
        if(exact.product!==scope.product||exact.case_id!==scope.case_id||exact.draft!==basis.draft||
          exact.draft_revision!==basis.revision||exact.draft_receipt!==basis.receipt||
          exact.pins.length!==1||pin.reference!==locator.reference||pin.source_id!==basis.evidence.sourceId||
          pin.start_line!==locator.start_line||pin.end_line!==locator.end_line||pin.digest!==digest)throw Error();
        if(mounted.current){setPreparation(reply);setReady(true);}
      }catch{if(mounted.current)setMessage(rejected);}
    }
    void prepare();
    return ()=>{mounted.current=false;if(inFlight.current)onBusy(false);};
    // The parent mounts one action per immutable preview and does not reuse it on form edits.
  },[preview]);
  async function approve(){
    if(!ready||!preparation||inFlight.current)return;
    inFlight.current=true;setPending(true);onBusy(true);setMessage('');
    const attempt=preparation.review_digest.slice(0,32);
    try{
      if(recovery.current){
        const saved=await invoke<BaselineReceipt|{state:'unavailable'}>('edit_draft',{
          operation:'recover_baseline_receipt',value:{...scope,attempt}});
        if(!mounted.current)return;
        if(isReceipt(saved)){onRecorded(saved);return;}
        recovery.current=false;
        setMessage('No receipt was found. Review the current selection before trying again.');
        setReady(false);return;
      }
      recovery.current=true;
      const result=await invoke<BaselineReceipt|{state:'unavailable'|'review_again'}>('edit_draft',{operation:'approve_baseline',
        value:{...data,choice:'approve_selected',review_digest:preparation.review_digest,attempt}});
      if(!mounted.current)return;
      if(isReceipt(result)){onRecorded(result);return;}
      if(result?.state==='review_again'){
        recovery.current=false;setReady(false);setMessage(rejected);
      }else{
        setMessage('The result is unclear. Check for a receipt before trying again.');
      }
    }catch{
      if(mounted.current)setMessage('The result is unclear. Check for a receipt before trying again.');
    }finally{
      inFlight.current=false;
      if(mounted.current){setPending(false);onBusy(false);}
    }
  }
  return <>
    {!ready&&!message&&<p role="status">Checking the saved case and exact evidence…</p>}
    {message&&<p role="status">{message}</p>}
    {ready&&<button type="button" disabled={pending} onClick={()=>void approve()}>
      {pending?'Checking…':recovery.current?'Check for approval receipt':'Approve this baseline'}
    </button>}
    {ready&&!pending&&!recovery.current&&onSetAside&&<button className="quiet" type="button" onClick={onSetAside}>Set aside and open another review</button>}
  </>;
}
