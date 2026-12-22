import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { AttentionQueue, type AttentionSource, type AttentionView, type AttentionWork } from './attention-queue';
import {AttentionObservations} from './attention-observations';
import { verifyAttentionHome } from './attention-home-smoke';

type Correction = {state:'review_needed';correction:'linked_source_correction';event:string;pin:string;deferred:boolean;change?:'different_linked_revision_or_approval';earlier_deferral?:{receipt:string;recorded:string;until:string|null}}
  | {state:'review_needed';correction:'unknown'} | {state:'unavailable'};
type DeferralReply = {state:'recorded';receipt:string}|{state:'review_again'|'unavailable'};

function CorrectionDeferral(){
  const [view,setView]=useState<Correction|null>(null);
  const [confirm,setConfirm]=useState(false);
  const [pending,setPending]=useState(false);
  const [notice,setNotice]=useState('');
  const alive=useRef(false);
  const group=useRef<HTMLDivElement>(null);
  const busy=useRef(false);
  async function refresh(){
    try{const next=await invoke<Correction>('edit_draft',{operation:'read_current_correction_deferral'});
      if(alive.current)setView(next);
    }catch{if(alive.current)setView({state:'unavailable'});}
  }
  useEffect(()=>{alive.current=true;void refresh();return()=>{alive.current=false;};},[]);
  async function defer(){
    if(busy.current||!confirm||view?.state!=='review_needed'||view.correction!=='linked_source_correction'||view.deferred)return;
    busy.current=true;setPending(true);setNotice('');
    try{
      const result=await invoke<DeferralReply>('edit_draft',{operation:'defer_current_correction',value:{
        choice:'defer',event:view.event,pin:view.pin,attempt:crypto.randomUUID().replaceAll('-',''),until:null
      }});
      if(alive.current)setNotice(result.state==='recorded'?'Correction deferral recorded.':'Could not confirm this deferral. Review the current correction again.');
    } catch{if(alive.current)setNotice('Deferral result unavailable. Reopen the current correction before retrying.');}
    finally{busy.current=false;if(alive.current){setPending(false);setConfirm(false);group.current?.focus();await refresh();}}
  }
  const earlierNotice=view?.state==='review_needed'&&view.correction==='linked_source_correction'&&
    view.change==='different_linked_revision_or_approval'&&view.earlier_deferral
    ? `The linked correction no longer matches the earlier deferral recorded at ${view.earlier_deferral.recorded}. Review the latest revision; whether it materially changes the decision is unknown.`
    : null;
  return <div aria-label="Correction deferral" ref={group} tabIndex={-1}>
    {view?.state==='review_needed'&&view.correction==='linked_source_correction'&&
      (view.deferred?<p role="status">This exact correction is deferred until it changes. The approved decision still needs review.</p>:
        confirm?<div><p>Defer only this linked correction until it changes? This does not approve any change or clear review.</p>
          <button type="button" disabled={pending} onClick={()=>void defer()}>Confirm correction deferral</button>
          <button type="button" disabled={pending} onClick={()=>{setConfirm(false);group.current?.focus();}}>Cancel</button></div>:
          <button type="button" className="quiet" onClick={()=>setConfirm(true)}>Defer this correction</button>)}
    {earlierNotice&&<p role="status" aria-label={earlierNotice}>{earlierNotice}</p>}
    {notice&&<p role="status">{notice}</p>}
  </div>;
}

const fixtureHash = '#draft-attention-home-smoke';
type Step = 'seed' | 'defer' | 'repeat' | 'change' | 'fail';
type Reply = { state: 'attention' | 'attention_fixture'; view: AttentionView; current_decision?:'review_needed'; current_reason?:'linked_source_correction';current_measurement_watch?:{metric:string;operator:'gt'|'gte'|'lt'|'lte';threshold:number;reason:string;episode:string} } | { state: 'unavailable' };

function fixtureStep(action: Step) {
  return invoke<Reply>('edit_draft', { operation: 'attention_fixture', value: { action } });
}
const sourceLabel = (source: AttentionSource) => source.source === 'guest-policy'
  ? 'Guest policy' : source.source === 'renewal-record' ? 'Renewal record' : 'Open evidence';

export function AttentionHome({visible=true,onReviewDecision}:{
  visible?:boolean;onReviewDecision?:()=>void;
}={}) {
  const [result, setResult] = useState<Reply | null>(null);
  const [pending, setPending] = useState(false);
  const [stage, setStage] = useState<Step>('seed');
  const [inspecting, setInspecting] = useState('');
  const [wantFixture, setWantFixture] = useState(location.hash === fixtureHash);
  const [retry, setRetry] = useState(0);
  const running = useRef(false);
  const parent = useRef<HTMLDivElement>(null);
  const queryEpoch=useRef(0);
  const fixture = result?.state === 'attention_fixture';
  useEffect(() => {
    const checkHash = () => setWantFixture(location.hash === fixtureHash);
    window.addEventListener('hashchange', checkHash);
    return () => window.removeEventListener('hashchange', checkHash);
  }, []);

  useLayoutEffect(()=>{queryEpoch.current++;setResult(null);},[visible,wantFixture]);
  useEffect(() => {
    if(!visible)return;
    let current = true;
    const epoch=queryEpoch.current;
    const valid=()=>current&&epoch===queryEpoch.current;
    async function read() {
      try {
        if (wantFixture) {
          const granted = await fixtureStep('seed');
          if (granted.state === 'attention_fixture') {
            if (valid()) setResult(granted);
            return;
          }
        }
        const reply = await invoke<Reply>('edit_draft', { operation: 'read_attention' });
        if (valid()) setResult(reply);
      } catch {
        if (valid()) setResult({state:'unavailable'});
      }
    }
    void read();
    return () => { current = false; };
  }, [wantFixture, retry,visible]);

  useEffect(() => {
    if (fixture && wantFixture && parent.current && !running.current) {
      running.current = true;
      void verifyAttentionHome(parent.current);
    }
  }, [fixture, wantFixture]);

  async function advance(action: Step) {
    if (!fixture || pending) return;
    setPending(true);
    try {
      const reply = await fixtureStep(action);
      if (reply.state === 'attention_fixture') setStage(action);
      setResult(reply);
    } catch {
      setResult({state:'unavailable'});
    } finally {
      setPending(false);
    }
  }

  if (result === null) return <p role="status">Opening your work list…</p>;
  if (result.state === 'unavailable') return <div>
    <p role="status">Couldn’t open the work list.</p>
    <button type="button" className="quiet" onClick={() => setRetry(count => count+1)}>Try again</button>
  </div>;
  const review = (row: AttentionWork) => setInspecting(row.question);
  return <div ref={parent} data-attention-step={fixture ? stage : undefined}>
    {!fixture&&result.current_decision==='review_needed'&&onReviewDecision&&<section aria-label="Selected decision">
      <h3>An approved decision needs review</h3>
      {result.current_reason==='linked_source_correction'&&<><p>A cited source has a linked correction. Review whether it changes this decision.</p><CorrectionDeferral /></>}
      <button type="button" className="quiet" onClick={onReviewDecision}>Review in Product</button>
    </section>}
    {!fixture&&result.current_measurement_watch&&<section aria-label="Measurement review episode">
      <h3>Measurement needs review</h3>
      <p>{result.current_measurement_watch.metric} crossed the reviewed count threshold ({({gt:'greater than',gte:'at least',lt:'less than',lte:'at most'} as const)[result.current_measurement_watch.operator]} {result.current_measurement_watch.threshold}).</p>
      <p>{result.current_measurement_watch.reason}</p>
      <p>Review the retained observation in the saved-case Measurements. No product decision has changed.</p>
    </section>}
    <AttentionQueue value={result.view} preview={fixture}
      onReview={review} onDefer={() => void advance('defer')}
      onEvidence={source => setInspecting(`${sourceLabel(source)} · ${source.revision} · ${source.span}`)}
      sourceLabel={sourceLabel} />
    {!fixture&&visible&&<AttentionObservations />}
    {fixture && <div aria-label="Example controls">
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('repeat')}>Repeat scan</button>
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('change')}>Change example policy</button>
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('fail')}>Simulate failed scan</button>
      <output>{inspecting}</output>
    </div>}
  </div>;
}
