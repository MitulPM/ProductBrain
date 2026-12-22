import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {ObservedBuildReports} from './observed-build-reports';

type Scope={product:string;case_id:string};
type Live={state:'accepted';receipt:string;version:number};
type Preview={state:'review_required';review_digest:string;baseline_receipt:string;baseline_version:number;expected_comment:boolean;expected_seats:number};
type Recorded={state:'reviewed_checks';baseline_receipt:string;baseline_version:number;check_receipt:string;
  expected_comment:boolean;expected_seats:number};
const ID=/^[a-f0-9]{32}$/;
const HASH=/^[a-f0-9]{64}$/;

export function ReviewBuildExpectations({scope,onClose}:{scope:Scope;onClose:()=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),summary=useRef<HTMLHeadingElement>(null),active=useRef(false);
  const [baseline,setBaseline]=useState<Live|'pending'|'unavailable'>('pending');
  const [comment,setComment]=useState(''),[seats,setSeats]=useState(''),[error,setError]=useState('');
  const [pending,setPending]=useState(false),worker=useRef(false),attempt=useRef<string|undefined>(undefined);
  const [preview,setPreview]=useState<Preview>(),[done,setDone]=useState<Recorded>();
  const [receiptVisible,setReceiptVisible]=useState(false);
  const [reports,setReports]=useState(false),reportOpener=useRef<HTMLButtonElement>(null),returns=useRef(false);
  useLayoutEffect(()=>{if(!reports&&returns.current){returns.current=false;reportOpener.current?.focus();}},[reports]);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useLayoutEffect(()=>{if(preview||done)summary.current?.focus();},[preview,done]);
  useEffect(()=>{
    active.current=true;
    setReceiptVisible(false);
    const now=new Date().toISOString();
    async function resume(){
      try{
        const approved=await invoke<Live|{state:'unavailable'}>('edit_draft',{operation:'read_baseline',value:{...scope,recorded_at:now,effective_at:now}});
        if(!active.current)return;
        if(approved?.state!=='accepted'||!ID.test(approved.receipt)||!Number.isSafeInteger(approved.version)){
          setBaseline('unavailable');return;
        }
        const current=await invoke<Recorded|{state:'unavailable'}>('edit_draft',{operation:'read_current_build_checks',
          value:{...scope,baseline_receipt:approved.receipt}});
        if(!active.current)return;
        if(current?.state==='reviewed_checks'&&ID.test(current.check_receipt)&&current.baseline_receipt===approved.receipt&&
          current.baseline_version===approved.version&&typeof current.expected_comment==='boolean'&&Number.isSafeInteger(current.expected_seats))setDone(current);
        setBaseline(approved);
      }catch{if(active.current)setBaseline('unavailable');}
    }
    void resume();
    return ()=>{active.current=false;};
  },[scope.product,scope.case_id]);

  async function prepare(){
    if(worker.current||typeof baseline==='string')return;
    const expected_seats=Number(seats),expected_comment=comment==='true';
    if(!['true','false'].includes(comment)||!/^\d{1,6}$/.test(seats)||!Number.isSafeInteger(expected_seats)||expected_seats>999999){
      setError('Choose the expected comment outcome and enter a whole paid-seat count from 0 to 999,999.');return;
    }
    worker.current=true;setPending(true);setError('');
    try{
      const item=await invoke<Preview|{state:'unavailable'}>('edit_draft',{operation:'prepare_build_checks',value:{...scope,
          baseline_receipt:baseline.receipt,expected_comment,expected_seats}});
      if(!active.current)return;
      if(item?.state!=='review_required'||!HASH.test(item.review_digest)||item.baseline_receipt!==baseline.receipt||
           item.baseline_version!==baseline.version||item.expected_comment!==expected_comment||item.expected_seats!==expected_seats)
        throw Error();
      attempt.current=item.review_digest.slice(0,32);setPreview(item);
    }catch{if(active.current)setError('The current approved baseline could not be checked.');}
    finally{worker.current=false;if(active.current)setPending(false);}
  }

  async function approve(){
    if(worker.current||!preview||!attempt.current||done)return;
    worker.current=true;setPending(true);setError('');
    try{
      const value=await invoke<Recorded|{state:'unavailable'}>('edit_draft',{operation:'approve_build_checks',value:{...scope,
        baseline_receipt:preview.baseline_receipt,expected_comment:preview.expected_comment,expected_seats:preview.expected_seats,
        choice:'approve_checks',attempt:attempt.current,review_digest:preview.review_digest}});
      if(!active.current)return;
      if(value?.state!=='reviewed_checks'||!ID.test(value.check_receipt)||value.baseline_receipt!==preview.baseline_receipt||
        value.baseline_version!==preview.baseline_version||value.expected_comment!==preview.expected_comment||
        value.expected_seats!==preview.expected_seats)throw Error();
      setDone(value);
    }catch{
      // The same exact idempotent attempt is retained on ambiguity. A retry
      // of this specific selection cannot write another check receipt.
      if(active.current)setError('The check could not be confirmed. Retrying this exact review won’t create another check.');
    }finally{worker.current=false;if(active.current)setPending(false);}
  }

  if(reports&&done)return <ObservedBuildReports scope={{...scope,baseline_receipt:done.baseline_receipt,check_receipt:done.check_receipt}}
    onClose={()=>{returns.current=true;setReports(false);}}/>;
  return <section className="draft-verification"  aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();if(!pending)onClose();}
  }}>
    <h4 id={id} tabIndex={-1} ref={heading}>Build expectations</h4>
    {baseline==='pending'?<p role="status">Reading the approved baseline…</p>:baseline==='unavailable'?
      <p role="status">No current approved baseline is available for this case.</p>:<>
        <p>Baseline {baseline.version}. Expectations do not verify a build.</p>
        {done?<><h5 tabIndex={-1} ref={summary}>Checks approved</h5><p>A build needs two independent proofs: a comment read-back and a billing record.</p>
          <button className="quiet" type="button" aria-expanded={receiptVisible} aria-controls={id+'-check-receipt'}
            onClick={()=>setReceiptVisible(value=>!value)}>{receiptVisible?'Hide':'Show'} check receipt</button>
          <p id={id+'-check-receipt'} hidden={!receiptVisible}><code>{done.check_receipt}</code></p>
          <button className="quiet" type="button" ref={reportOpener} onClick={()=>setReports(true)}>Open observed build results</button></>:
          preview?<><h5 tabIndex={-1} ref={summary}>Review these two checks</h5><dl>
            <dt>Guest comment</dt><dd>{preview.expected_comment?'Persisted':'Not persisted'}</dd>
            <dt>Expected paid seats</dt><dd>{preview.expected_seats}</dd>
          </dl><button type="button" onClick={()=>void approve()} disabled={pending}>Approve these checks</button>
          <button type="button" className="quiet" disabled={pending} onClick={()=>{setPreview(undefined);setError('');}}>Back to edit</button></>:
          <form onSubmit={event=>{event.preventDefault();void prepare();}}>
            <fieldset disabled={pending}>
              <legend>What the build should do</legend>
              <div className="draft-field">
              <label id={id+'-comment-label'} htmlFor={id+'-comment'}>Guest comment outcome</label>
              <select id={id+'-comment'} aria-labelledby={id+'-comment-label'} value={comment} onChange={event=>setComment(event.target.value)}>
                <option value="">Choose the expected result</option><option value="true">Comment persists</option>
                <option value="false">Comment does not persist</option>
              </select></div>
              <div className="draft-field">
                <label id={id+'-seats-label'} htmlFor={id+'-seats'}>Expected paid seats</label>
                <input id={id+'-seats'} aria-labelledby={id+'-seats-label'} inputMode="numeric" maxLength={6} value={seats} onChange={event=>setSeats(event.target.value)}/></div>
              <button type="submit">Review build checks</button>
            </fieldset>
          </form>}
      </>}
    {error&&<p role="alert">{error}</p>}
    <button type="button" className="quiet" disabled={pending} onClick={onClose}>Close build expectations</button>
  </section>;
}
