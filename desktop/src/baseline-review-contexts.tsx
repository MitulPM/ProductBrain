import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {BaselineOwnerReview} from './baseline-owner-review';
import {BaselineApprovalAction,type BaselineReceipt} from './baseline-approval-action';
import type {OwnerBaselineBasis} from './baseline-owner-review-model';

/** Two explicitly opened, independent presentations; one owner and one serialized writer.
 * A set-aside selection is not updated by the second review. The owner must
 * validate its original digest again before any effect. No hidden writes.
 */
export function BaselineReviewContexts({basis,busy,onBusy,onClose}:{
  basis:OwnerBaselineBasis;busy:boolean;onBusy:(value:boolean)=>void;onClose:()=>void;
}){
  const [second,setSecond]=useState(false);
  const [active,setActive]=useState<1|2>(1);
  const heading=useRef<HTMLHeadingElement>(null);
  const switching=useRef(false);
  useLayoutEffect(()=>{
    if(switching.current){switching.current=false;heading.current?.focus();}
  },[active,second]);
  function switchReview(next:1|2){
    if(busy)return;
    switching.current=true;
    if(next===2)setSecond(true);
    setActive(next);
  }
  return <>
    {second&&<section aria-label="Review contexts">
      <h4 tabIndex={-1} ref={heading}>Review {active} of 2</h4>
      <p>Each review has its own unsubmitted selection and exact approval check. Recording one does not approve the other.</p>
      <button type="button" className="quiet" disabled={busy} onClick={()=>switchReview(active===1?2:1)}>
        {active===1?'Return to second review':'Return to earlier review'}
      </button>
    </section>}
    <div hidden={active!==1}><ReviewContext basis={basis} busy={busy} onBusy={onBusy} onClose={onClose}
      onSetAside={second?undefined:()=>switchReview(2)}/></div>
    {second&&<div hidden={active!==2}><ReviewContext basis={basis} busy={busy} onBusy={onBusy} onClose={onClose}/></div>}
  </>;
}

function ReviewContext({basis,busy,onBusy,onClose,onSetAside}:{
  basis:OwnerBaselineBasis;busy:boolean;onBusy:(value:boolean)=>void;onClose:()=>void;onSetAside?:()=>void;
}){
  const [receipt,setReceipt]=useState<BaselineReceipt>();
  const [show,setShow]=useState(false);
  const receiptId=useId();
  const heading=useRef<HTMLHeadingElement>(null);
  useLayoutEffect(()=>{if(receipt)heading.current?.focus();},[receipt]);
  return receipt?<section className="baseline-owner-review" aria-label="Approved baseline">
    <h4 ref={heading} tabIndex={-1}>Baseline approved</h4>
    <p>Recorded as baseline {receipt.version}. No build or customer outcome has been verified.</p>
    <button className="quiet" type="button" aria-expanded={show} aria-controls={receiptId} onClick={()=>setShow(!show)}>{show?'Hide approval receipt':'Show approval receipt'}</button>
    <p id={receiptId} hidden={!show}><code>{receipt.receipt}</code></p>
    <button type="button" className="quiet" onClick={onClose}>Back to comparison</button>
  </section>:<BaselineOwnerReview basis={basis} pendingApproval={busy} onClose={onClose}
      renderApprovalAction={candidate=><BaselineApprovalAction preview={candidate} onBusy={onBusy}
        onSetAside={onSetAside} onRecorded={result=>{onBusy(false);setReceipt(result);}}/>}/>;
}
