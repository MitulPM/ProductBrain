import {useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Scope={product:string;draft:string;revision:number;case:string;receipt:string};
type Description={id:string;receipt:string;state:'pending'|'cancelled';saved_receipt:string;case_name:string;description:{
  selection:{product:string;draft:string;case:string;revision:number};question:string;packet_digest:string;destination:'manual'}};
type Review={state:'drain_review';review:string;pending:number;descriptions:Description[]};
type Drained={state:'drained';cancelled:number;descriptions:Description[]};
const hex=(v:unknown,n:number)=>typeof v==='string'&&v.length===n&&/^[0-9a-f]+$/.test(v);
function validRows(rows:unknown,scope:Scope):rows is Description[]{
  if(!Array.isArray(rows)||rows.length>50)return false;
  return new Set(rows.map(r=>r?.id)).size===rows.length&&rows.every(r=>{
    const d=r?.description,s=d?.selection;
    return r&&typeof r.id==='string'&&r.id==='investigation-'+d?.packet_digest&&hex(r.receipt,64)&&hex(r.saved_receipt,32)&&
      typeof r.case_name==='string'&&r.case_name.trim().length>0&&['pending','cancelled'].includes(r.state)&&hex(d?.packet_digest,64)&&d.destination==='manual'&&typeof d.question==='string'&&
      s?.product===scope.product&&s?.draft===scope.draft&&hex(s.case,32)&&Number.isSafeInteger(s.revision)&&s.revision>=1&&s.revision<=scope.revision;
  });
}
export function LocalInvestigationDrain({scope,onDrained}:{scope:Scope;onDrained:()=>void}){
  const [review,setReview]=useState<Review>(),[retained,setRetained]=useState<Description[]>(),[busy,setBusy]=useState(false),[message,setMessage]=useState('');
  const [showExact,setShowExact]=useState(false);
  const serial=useRef(0),pendingField=useRef<HTMLTextAreaElement>(null),field=useRef<HTMLTextAreaElement>(null),launcher=useRef<HTMLButtonElement>(null);
  useEffect(()=>()=>{serial.current++;},[]);
  async function inspect(){
    const token=++serial.current;setBusy(true);setReview(undefined);setRetained(undefined);setShowExact(false);setMessage('');
    try{
      const r=await invoke<Review>('edit_draft',{operation:'review_investigation_drain',value:scope});
      if(token!==serial.current)return;
      if(r?.state!=='drain_review'||!hex(r.review,64)||!validRows(r.descriptions,scope)||r.pending!==r.descriptions.filter(x=>x.state==='pending').length)throw Error();
      setReview(r);setRetained(r.descriptions.filter(row=>row.state==='cancelled'));
    }catch{if(token===serial.current)setMessage('The complete local job inventory could not be verified. Nothing was cancelled.');}
    finally{if(token===serial.current)setBusy(false);}
  }
  async function confirm(){
    if(!review||!review.pending||busy)return;
    const token=++serial.current,exact=review;setBusy(true);setMessage('');
    try{
      const r=await invoke<Drained>('edit_draft',{operation:'confirm_investigation_drain',value:{...scope,review:exact.review,choice:'cancel_pending'}});
      if(token!==serial.current)return;
      if(r?.state!=='drained'||r.cancelled!==exact.pending||!validRows(r.descriptions,scope)||
        JSON.stringify(r.descriptions)!==JSON.stringify(exact.descriptions.map(row=>({...row,state:'cancelled'}))))throw Error();
      setReview(undefined);setShowExact(false);setRetained(r.descriptions);setMessage('Pending investigations cancelled. Their private descriptions remain available. Nothing was sent.');onDrained();
    }catch{if(token===serial.current){setReview(undefined);setRetained(undefined);setMessage('Cancellation was not confirmed. Review the current inventory again.');}}
    finally{if(token===serial.current)setBusy(false);}
  }
  return <section aria-label="Manage pending work">
    <button type="button" className="quiet" ref={launcher} disabled={busy} onClick={()=>void inspect()}>Review cancellation of pending work</button>
    {review&&<><p>{review.pending} pending local investigations across this workspace, including other saved cases. Cancelling does not run or send them.</p>
      {review.pending>0&&<><ul aria-label="Pending investigations to cancel">
        {review.descriptions.filter(row=>row.state==='pending').map(row=><li key={row.id}><strong>{row.case_name}</strong>{' · Saved revision '+row.description.selection.revision}{' · '+(row.description.selection.case===scope.case?'Selected case':'Other saved case')}
          <p>{row.description.question}</p></li>)}
      </ul>
      <button type="button" className="quiet" aria-expanded={showExact} onClick={()=>setShowExact(!showExact)}>Inspect exact pending descriptions</button>
      {showExact&&<><p>Private job descriptors, not a runnable packet or authorization to transfer.</p>
        <textarea aria-label="Exact pending job descriptions" readOnly ref={pendingField} rows={5} value={JSON.stringify({version:1,purpose:'local cancellation review; not runnable or authorized for transfer',descriptions:review.descriptions.filter(row=>row.state==='pending')},null,2)}/>
        <button type="button" className="quiet" onClick={()=>{pendingField.current?.focus();pendingField.current?.select();}}>Select exact pending descriptions</button></>}
      <button type="button" disabled={busy} onClick={()=>void confirm()}>Cancel all reviewed pending investigations</button></>}
      <button type="button" className="quiet" disabled={busy} onClick={()=>{setReview(undefined);setRetained(undefined);setShowExact(false);launcher.current?.focus();}}>Close cancellation review</button></>}
    {message&&<p role="status">{message}</p>}
    {!!retained?.length&&<><p>Private retained descriptions · not a runnable packet or current context.</p>
      <textarea aria-label="Retained private job descriptions" readOnly ref={field} rows={8} value={JSON.stringify({version:1,purpose:'local cancellation history; not runnable or authorized for transfer',descriptions:retained},null,2)}/>
      <button type="button" className="quiet" onClick={()=>{field.current?.focus();field.current?.select();}}>Select private descriptions</button>
    </>}
  </section>;
}
