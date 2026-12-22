import React,{useState,useRef,useEffect,useId} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Scope={product:string;draft:string;revision:number;receipt:string;case_id:string};
type Locator={reference:string;start_line:number|null;end_line:number|null};
type Row={case_id:string;alias:string;receipt:string;current_name:string};
type Review={state:'alias_review';review_digest:string;review:{alias:string;current_name:string;previous_revision:number;previous_receipt:string;baseline_receipt:string;reason:string;withdraws:string|null}};
const op=<T,>(operation:string,value:unknown)=>invoke<T>('edit_draft',{operation,value});

export function LocalCaseAlias({scope,citation,onClose}:{scope:Scope;citation:Locator;onClose:()=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),ticket=useRef(0),busy=useRef(false);
  const [active,setActive]=useState<Row>();
  const [reason,setReason]=useState('');
  const [review,setReview]=useState<Review>();
  const [referencesOpen,setReferencesOpen]=useState(false);
  const [waiting,setWaiting]=useState(true),[message,setMessage]=useState('');
  const {case_id,...searchScope}=scope;
  async function reload(){
    const token=++ticket.current;setWaiting(true);
    try{
      const reply=await op<{state:string;rows?:Row[]}>('read_case_aliases',searchScope);
      if(token!==ticket.current)return;
      if(reply.state!=='case_aliases'||!Array.isArray(reply.rows)||reply.rows.length>100)throw Error();
      const matches=reply.rows.filter(row=>row.case_id===case_id);
      if(matches.length>1)throw Error();
      setActive(matches[0]);setMessage('');
    }catch{if(token===ticket.current){setActive(undefined);setMessage('Current alias access is unavailable. No changes were made.');}}
    finally{if(token===ticket.current)setWaiting(false);}
  }
  useEffect(()=>{heading.current?.focus();void reload();return()=>{ticket.current++;};},[]);
  async function prepare(event:React.FormEvent){
    event.preventDefault();if(waiting||busy.current)return;
    busy.current=true;setWaiting(true);setReview(undefined);setReferencesOpen(false);
    const token=++ticket.current;
    try{
      const reply=await op<Review>(active?'review_case_alias_withdrawal':'review_case_alias',
        {...scope,citation,reason,...(active?{target:active.receipt}:{})});
      if(token!==ticket.current)return;
      if(reply.state!=='alias_review'||!reply.review_digest)throw Error();
      setReview(reply);setMessage('');
    }catch{if(token===ticket.current)setMessage('Review unavailable. A distinct previous saved name and an exact current approved citation are required.');}
    finally{if(token===ticket.current){setWaiting(false);busy.current=false;}}
  }
  async function commit(){
    if(!review||waiting||busy.current)return;
    busy.current=true;setWaiting(true);
    const token=++ticket.current;
    try{
      const reply=await op<{state:string}>(active?'withdraw_case_alias':'record_case_alias',
        {...scope,citation,reason,...(active?{target:active.receipt}:{}),choice:active?'withdraw_alias':'retain_alias',
          attempt:crypto.randomUUID().replaceAll('-',''),review_digest:review.review_digest});
      if(token!==ticket.current)return;
      if(reply.state!=='alias_recorded')throw Error();
      setReview(undefined);setReferencesOpen(false);setReason('');busy.current=false;await reload();
    }catch{if(token===ticket.current){setWaiting(false);busy.current=false;setReview(undefined);setReferencesOpen(false);setMessage('The reviewed alias changed or was unavailable. Review again.');}}
  }
  return <section aria-labelledby={id} onKeyDown={event=>{if(event.key==='Escape'&&!waiting){event.stopPropagation();onClose();}}}>
    <h4 id={id} tabIndex={-1} ref={heading}>Previous case name</h4>
    <p>Make the exact previous saved name searchable. This does not merge identities or approve product knowledge.</p>
    {active&&<p>Search alias: {active.alias}</p>}
    {message&&<p role="status">{message}</p>}
    <form onSubmit={prepare}><label id={id+'-reason-label'} htmlFor={id+'-reason'}>Alias review reason</label>
      <input id={id+'-reason'} aria-labelledby={id+'-reason-label'} disabled={waiting} required maxLength={300} value={reason}
        onChange={event=>{setReason(event.target.value);setReview(undefined);setReferencesOpen(false);}}/>
      <button disabled={waiting||!reason.trim()} type="submit">{active?'Review withdrawal':'Review previous name'}</button>
    </form>
    {review&&<div><p>Previous name: {review.review.alias}</p><p>Current saved case: {review.review.current_name}</p>
      <p>Earlier saved revision: {review.review.previous_revision}. Search only; no policy change.</p>
      <p>Review reason: {review.review.reason}</p>
      <button type="button" className="quiet" aria-expanded={referencesOpen} aria-controls={id+'-references'}
        onClick={()=>setReferencesOpen(open=>!open)}>Review exact references</button>
      <section id={id+'-references'} role="region" aria-label="Exact alias references" hidden={!referencesOpen}>
        <p>Earlier saved receipt: {review.review.previous_receipt}</p>
        <p>Current approved receipt: {review.review.baseline_receipt}</p>
        <p>Exact citation: {citation.reference}{citation.start_line!==null?' · Lines '+citation.start_line+'–'+citation.end_line:' · Whole source'}</p>
      </section>
      <button type="button" disabled={waiting} onClick={()=>void commit()}>{active?'Withdraw reviewed alias':'Retain reviewed alias'}</button></div>}
    <button type="button" className="quiet" disabled={waiting} onClick={onClose}>Close previous name</button>
  </section>;
}
