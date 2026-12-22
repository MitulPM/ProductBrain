import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {PendingOutcomeComparison,type PendingOutcomeProjection,type PendingOutcomeReview} from './pending-outcome-comparison';
import type {ImplementationPacketSelection} from './implementation-packet-preview';

type Selection={packet:ImplementationPacketSelection;packet_digest:string};
type Result=PendingOutcomeProjection|PendingOutcomeReview;
type Reply=Result|{state:'unavailable'|'no-pasted-proposal'};
export type PastedAdoptionInput={selection:Selection;reviewDigest:string;outcome:string};
type Stage={state:'pending-review';origin:'owner-pasted-unverified';outcome:string;receipt:string}|{state:'unavailable'};

export function PastedOutcomeReview({name,selection,onClose,onUsePastedOutcome}:{name:string;selection:Selection;onClose:()=>void;onUsePastedOutcome?:(ticket:PastedAdoptionInput)=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),generation=useRef(0),busy=useRef(false);
  const [state,setState]=useState<'loading'|'form'|'submitting'|'unavailable'|Result>('loading');
  const [outcome,setOutcome]=useState(''),[notice,setNotice]=useState('');
  const key=JSON.stringify(selection);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useLayoutEffect(()=>{
    const token=++generation.current;
    void read(token,false);
    return ()=>{++generation.current;};
  },[key]);

  async function read(token:number,afterAttempt:boolean,expected?:string){
    try {
      const reply=await invoke<Reply>('edit_draft',{operation:'review_pasted_proposal',value:{selection}});
      if(token!==generation.current)return;
      const result=reply?.state==='draft-review-required'?reply.comparison:reply;
      if(result?.state==='pending-proposal-comparison'&&result.approved.version===selection.packet.baseline_version&&
        result.proposal.status==='not-approved'){
        if(expected&&result.proposal.outcome!==expected)setNotice('Different wording is already staged for this selection. Your pasted wording was not used.');
        setState(reply.state==='draft-review-required'?reply:result);return;
      }
      if(!afterAttempt&&result?.state==='no-pasted-proposal'){setState('form');return;}
    }catch{ /* No claim about whether the reply was recorded. */ }
    if(token!==generation.current)return;
    if(afterAttempt)setNotice('Couldn’t confirm the wording was staged. Reopen this packet to check the saved wording before trying again.');
    setState('unavailable');
  }
  async function stage(){
    if(busy.current||state!=='form'||notice||!outcome.trim()||outcome.length>1024||outcome.includes('\0'))return;
    const token=++generation.current;
    busy.current=true;setState('submitting');
    try{
      await invoke<Stage>('edit_draft',{operation:'stage_pasted_proposal',value:{
        selection,submission:{choice:'stage_pasted_wording',outcome}}});
    }catch{ /* Always reconcile once through the owner read before offering another action. */ }
    await read(token,true,outcome);
    if(token===generation.current)busy.current=false;
  }

  if(typeof state!=='string'&&state.state==='draft-review-required'&&onUsePastedOutcome&&!notice)
    return <PendingOutcomeComparison name={name} origin="owner-pasted" result={state} onClose={onClose}
      onUseInDraft={({review_digest})=>onUsePastedOutcome({selection,reviewDigest:review_digest,outcome:state.comparison.proposal.outcome})}/>;
  if(typeof state!=='string')return <>
    {notice&&<p role="status">{notice}</p>}
    <PendingOutcomeComparison name={name} origin="owner-pasted" result={state.state==='draft-review-required'?state.comparison:state} onClose={onClose}/>
  </>;
  return <section className="implementation-packet" aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();if(!busy.current)onClose();}
  }}>
    <header className="implementation-packet__heading"><h4 id={id} ref={heading} tabIndex={-1}>{state==='unavailable'?'Proposal unavailable':'Review pasted wording'}</h4><p>{name}</p></header>
    <p>Paste only the proposed customer outcome. Its source won’t be verified. Nothing is sent, approved, or applied to the draft.</p>
    {state==='loading'?<p role="status">Checking for staged wording…</p>:state==='unavailable'?<p role="status">This packet can’t be reviewed for the current saved case. Reopen the case to check the latest approval.</p>:<form onSubmit={e=>{e.preventDefault();void stage();}}>
      <div className="draft-field">
        <label id={id+'-outcome-label'} htmlFor={id+'-outcome'}>Proposed outcome</label>
        <textarea id={id+'-outcome'} aria-labelledby={id+'-outcome-label'} value={outcome} onChange={e=>setOutcome(e.target.value)}
          maxLength={1024} rows={4} readOnly={state==='submitting'||Boolean(notice)}/></div>
      <button type="submit" aria-disabled={state==='submitting'||Boolean(notice)||!outcome.trim()}>Stage wording for review</button>
      {state==='submitting'&&<p role="status">Checking the staged wording…</p>}
    </form>}
    {notice&&<p role="alert">{notice}</p>}
    <button type="button" className="quiet" disabled={state==='submitting'} onClick={onClose}>Back to implementation packet</button>
  </section>;
}
