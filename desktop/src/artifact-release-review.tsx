import React,{useEffect,useRef,useState} from 'react';
import {audienceLabel} from './artifact-studio-model';
import {matchesScope,releaseBindingId,syntheticEligibility,verifyOwnerReview,
  type OwnerReleaseSnapshot,type ReleaseContext,type ReviewRefusal,type SyntheticOutcome,type SyntheticReleaseLedger}
  from './artifact-release-model';
import './artifact-release-review.css';

type Props={
  snapshot:OwnerReleaseSnapshot;
  context:ReleaseContext;
  clock?:()=>number;
  rehearsal?:{ledger:SyntheticReleaseLedger; outcome:'received'|'uncertain'};
  onReturn:()=>void;
};
const reasons:Record<ReviewRefusal,string>={
  stale:'The scope, recipient, destination or revision changed. Prepare a new review.',
  damaged:'The exact reviewed text could not be verified.',
  sensitive:'The outgoing fields still contain a restricted identifier. Review the wording again.',
  disabled:'Outbound transmission is disabled.',
  'not-authorized':'This content is not authorized for this recipient and destination.',
  expired:'The rehearsal authorization expired. It cannot be reused.',
  revoked:'The rehearsal authorization was revoked. It cannot be reused.',
};

export function ArtifactReleaseReview(props:Props) {
  return <FixedOwnerReview key={JSON.stringify([props.snapshot.digest,releaseBindingId(props.snapshot.binding)])} {...props}/>;
}
function FixedOwnerReview({snapshot,context,clock=Date.now,rehearsal,onReturn}:Props) {
  const live=useRef(context);
  live.current=context;
  const active=useRef(true);
  const output=useRef<HTMLTextAreaElement>(null);
  const [verified,setVerified]=useState<'pending'|'valid'|'invalid'>('pending');
  const [busy,setBusy]=useState(false);
  const [result,setResult]=useState<SyntheticOutcome>();
  const scopeMatches=matchesScope(snapshot,context);
  useEffect(()=>{
    active.current=true;
    return ()=>{active.current=false;};
  },[]);
  useEffect(()=>{
    let current=true;
    if(scopeMatches)void verifyOwnerReview(snapshot,context).then(check=>{
      if(current)setVerified(check.state==='verified'?'valid':'invalid');
    }).catch(()=>{if(current)setVerified('invalid');});
    return()=>{current=false;};
  },[snapshot,scopeMatches]);

  if(!scopeMatches)return <section className="artifact-release" aria-label="Owner release review">
    <h2>Review the exact artifact</h2><p role="alert">{reasons.stale}</p>
    <button type="button" className="quiet" onClick={onReturn}>Back to preparation</button>
  </section>;
  const eligible=syntheticEligibility(snapshot,context,clock());
  const binding=snapshot.binding;
  async function record() {
    if(!rehearsal||busy||verified!=='valid'||result?.state==='outcome-unknown')return;
    setBusy(true);setResult(undefined);
    try {
      const observed=await rehearsal.ledger.record(snapshot,()=>live.current,clock,rehearsal.outcome);
      if(active.current)setResult(observed);
    } catch {
      if(active.current)setResult({state:'denied',reason:'damaged'});
    } finally {if(active.current)setBusy(false);}
  }
  return <section className="artifact-release" aria-label="Owner release review">
    <header><div><p className="eyebrow">{rehearsal?'Synthetic release rehearsal':'Fixed owner review'}</p>
      <h2>Review the exact artifact</h2></div>
      <button type="button" className="quiet" onClick={onReturn}>Back to preparation</button>
    </header>
    {verified==='pending'?<p role="status">Checking the reviewed bytes…</p>:
      verified==='invalid'?<p role="alert">{reasons.damaged}</p>:<>
        <dl className="artifact-release__manifest">
          <div><dt>Product and decision</dt><dd>{binding.product} · {binding.decision}</dd></div>
          <div><dt>Decision revision</dt><dd>{binding.revision}</dd></div>
          <div><dt>Selection and template</dt><dd>{binding.selectionRevision} · {binding.templateRevision}</dd></div>
          <div><dt>Disclosure rules</dt><dd>{binding.policyRevision}</dd></div>
          <div><dt>Audience</dt><dd>{audienceLabel[binding.audience]}</dd></div>
          <div><dt>Recipient</dt><dd>{binding.recipientLabel}</dd></div>
          <div><dt>Destination</dt><dd>{binding.destinationLabel}</dd></div>
        </dl>
        <h3>Redactions</h3>
        {snapshot.redactions.length>0?<ul>{snapshot.redactions.map((item,i)=><li key={i}>{item}</li>)}</ul>:<p>No redactions are recorded.</p>}
        <h3>Exact outgoing fields</h3>
        <ul className="artifact-release__fields">{snapshot.fields.map(row=><li key={row.key}>{row.label}</li>)}</ul>
        <label>Exact reviewed text<textarea ref={output} rows={14} value={snapshot.exactText} readOnly /></label>
        <p>Reviewed digest (SHA-256): <code>{snapshot.digest}</code></p>
        <section className="artifact-release__boundary" aria-label="Local preparation">
          <h3>Local preparation</h3>
          <p>Selecting this copy does not save a file, authorize release, or send anything.</p>
          <button type="button" className="quiet" onClick={()=>{output.current?.focus();output.current?.select();}}>Select private copy</button>
        </section>
        <section className="artifact-release__boundary" aria-label="Transmission">
          <h3>Transmission</h3>
          <p>Outbound adapters are disabled. No real transmission is available.</p>
          {rehearsal&&eligible.state==='denied'&&<p role="status">{reasons[eligible.reason]}</p>}
          {rehearsal&&eligible.state==='verified'&&result?.state!=='recorded'&&result?.state!=='outcome-unknown'&&
            <button type="button" disabled={busy} onClick={()=>{void record();}}>Record rehearsal receipt</button>}
          {result?.state==='denied'&&<p role="alert">{reasons[result.reason]}</p>}
          {result?.state==='recorded'&&<p role="status">Synthetic receipt {result.receipt}. Nothing sent.</p>}
          {result?.state==='outcome-unknown'&&<p role="status">Rehearsal outcome unknown · {result.attempt}. Do not resend.</p>}
        </section>
      </>}
  </section>;
}
