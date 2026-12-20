import { useEffect, useRef, useState } from 'react';
import { createActor, type ActorRefFrom, type SnapshotFrom } from 'xstate';
import { invoke } from '@tauri-apps/api/core';
import { reviewLifecycle, type Attempt, type Basis, type Pin, type ReviewScope } from './review-lifecycle';

const scope: ReviewScope = {workspace:'fixture-local', product:'fixture-firline', subject:'fixture-guests',
  reviewId:'fixture-review', authorityEpoch:'fixture-owner'};
const startingBasis: Basis = {revision:1,dependency:'fixture-r1'};
const updatedBasis: Basis = {revision:2,dependency:'fixture-r2'};
const choices = ['include-earlier','keep-unchanged'] as const;
const prompt = { 'include-earlier':'Include earlier invitations',
  'keep-unchanged':'Keep earlier invitations unchanged' };
type Choice = typeof choices[number];
type ReviewActor = ActorRefFrom<typeof reviewLifecycle>;
type Snapshot = SnapshotFrom<typeof reviewLifecycle>;

function boot(basis: Basis, pending?: Attempt) {
  return createActor(reviewLifecycle,{input:{scope,basis,pending}}).start();
}

// Explicitly synthetic dispatch only. No IPC command ever submits a decision.
export function ReviewLifecycleFixture() {
  const [initialActor] = useState(() => boot(startingBasis));
  const actor = useRef<ReviewActor>(initialActor);
  const [snapshot,setSnapshot] = useState<Snapshot>(initialActor.getSnapshot());
  const [choice,setChoice] = useState<Choice>();
  const [attempts,setAttempts] = useState(0);
  const [lookups,setLookups] = useState(0);
  const [restart,setRestart] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const executed = useRef(false);
  const notices: Partial<Record<string,string>> = {
    read:'Read the decision.', dirty:'Preview canceled. No choice was submitted.', stale:'The decision changed. Preview it again.',
    preview:'Preview ready. Nothing has been submitted.', committing:'Example attempt is waiting for a reply.',
    receiptLookup:'Checking the original simulated attempt.', outcomeUnknown:'Outcome unknown. Only receipt lookup is available.',
    recorded:'Original simulated receipt recovered.', locked:'This review is unavailable.',
  };

  useEffect(() => () => actor.current.stop(), []);
  useEffect(() => {
    if (root.current && !executed.current) {
      executed.current = true;
      void verifyLifecycle(root.current);
    }
  }, []);

  function act(event: Parameters<ReviewActor['send']>[0]) {
    actor.current.send(event);
    const next = actor.current.getSnapshot();
    setSnapshot(next);
    return next;
  }
  function prepare() {
    const next = act({type:'REQUEST_PREVIEW'});
    if (!next.matches('computing')) return;
    const current = next.context.basis;
    const pin: Pin = {...current,fingerprint:`fixture-preview-${current.revision}`,choices};
    act({type:'PREVIEW_READY',scope,sequence:next.context.sequence,pin});
  }
  function confirm() {
    if (!choice || !actor.current.getSnapshot().matches('preview')) return;
    const next = act({type:'CONFIRM',id:'fixture-attempt-1',choice});
    if (next.matches('committing')) setAttempts(value=>value+1);
  }
  function loseReply() {
    const next = act({type:'TRANSPORT_LOST'});
    if (next.matches('receiptLookup') && next.context.pending)
      act({type:'LOOKUP_UNKNOWN',attempt:next.context.pending});
  }
  function reopen() {
    const previous = actor.current.getSnapshot();
    if (!previous.matches('outcomeUnknown') || !previous.context.pending) return;
    // Roundtrip only the pending attempt, the contract a real journal would restore.
    // This is not an installed SQLite durability test.
    const pending: Attempt = JSON.parse(JSON.stringify(previous.context.pending));
    actor.current.stop();
    actor.current = boot(previous.context.basis,pending);
    setSnapshot(actor.current.getSnapshot());
    setRestart(true);
  }
  function lookup(crossed: boolean) {
    const current = actor.current.getSnapshot();
    const pending = current.context.pending;
    if (!pending || !current.matches('receiptLookup')) return;
    setLookups(value=>value+1);
    const attempt = crossed ? {...pending,scope:{...pending.scope,product:'unrelated-product'}} : pending;
    act({type:'RECEIPT',receipt:{id:crossed ? 'unrelated-receipt' : 'simulated-receipt',attempt}});
  }

  return <div className="material-review" ref={root} data-review-state={String(snapshot.value)}
      data-attempts={attempts} data-lookups={lookups} data-rehydrated={restart ? 'yes' : 'no'}
      onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); act({type:'INTERRUPT'}); } }}>
    <header><h1>Recover a review</h1><p>Fictional replay · no approval or policy write.</p></header>
    <p>Do earlier invitations follow the new guest rule?</p>
    <fieldset disabled={snapshot.matches('committing') || snapshot.matches('receiptLookup')
        || snapshot.matches('outcomeUnknown') || snapshot.matches('recorded')}>
      <legend>Example choices</legend>
      {choices.map(value => <label key={value}><input type="radio" name="fixture-review-choice"
        value={value} checked={choice===value} onChange={()=>setChoice(value)} />{prompt[value]}</label>)}
    </fieldset>
    {(snapshot.matches('read') || snapshot.matches('dirty') || snapshot.matches('stale')) &&
      <button type="button" onClick={prepare}>Preview example choice</button>}
    {snapshot.matches('preview') && <>
      <button type="button" disabled={!choice} onClick={confirm}>Submit simulated attempt</button>
      <button type="button" className="quiet"
        onClick={()=>act({type:'BASE_CHANGED',basis:updatedBasis})}>Simulate a concurrent edit</button>
    </>}
    {snapshot.matches('committing') && <button type="button" className="quiet"
      onClick={loseReply}>Simulate a lost reply</button>}
    {snapshot.matches('outcomeUnknown') && <button type="button" className="quiet"
      onClick={reopen}>Reopen review</button>}
    {snapshot.matches('receiptLookup') && <>
      <button type="button" className="quiet" onClick={()=>lookup(true)}>Check a mismatched receipt</button>
      <button type="button" onClick={()=>lookup(false)}>Find the original receipt</button>
    </>}
    <p role="status">{notices[String(snapshot.value)]}</p>
  </div>;
}

async function verifyLifecycle(root: HTMLDivElement) {
  const button = (text:string) => [...root.querySelectorAll('button')].find(b=>b.textContent===text && !b.disabled);
  const state = (value:string) => root.dataset.reviewState===value;
  const wait = async (condition:()=>boolean) => {
    for (let i=0; i<65; i++) {
      if (condition()) return true;
      await new Promise(resolve=>setTimeout(resolve,30));
    }
    return false;
  };
  const result = (step:string,ok=false) => invoke('review_lifecycle_observed',{step,ok}).catch(()=>{});
  try {
    if (!await wait(()=>state('read')) || root.querySelector('input:checked')) return await result('choice');
    const control = root.querySelector<HTMLInputElement>('input[value="keep-unchanged"]');
    control?.focus();
    control?.click();
    button('Preview example choice')?.click();
    if (!await wait(()=>state('preview') && !!button('Submit simulated attempt'))) return await result('choice');
    control?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    if (!await wait(()=>state('dirty') && root.dataset.attempts==='0')) return await result('interrupt');

    button('Preview example choice')?.click();
    if (!await wait(()=>state('preview'))) return await result('stale');
    button('Simulate a concurrent edit')?.click();
    if (!await wait(()=>state('stale') && !button('Submit simulated attempt') && root.dataset.attempts==='0')) return await result('stale');

    button('Preview example choice')?.click();
    if (!await wait(()=>state('preview') && !!button('Submit simulated attempt'))) return await result('submit');
    const submit = button('Submit simulated attempt');
    submit?.click();
    submit?.click();
    if (!await wait(()=>state('committing') && root.dataset.attempts==='1')) return await result('submit');
    button('Simulate a lost reply')?.click();
    if (!await wait(()=>state('outcomeUnknown') && !button('Submit simulated attempt'))) return await result('loss');
    button('Reopen review')?.click();
    if (!await wait(()=>state('receiptLookup') && root.dataset.rehydrated==='yes')) return await result('rehydration');
    button('Check a mismatched receipt')?.click();
    if (!await wait(()=>state('receiptLookup') && root.dataset.lookups==='1')) return await result('lookup');
    button('Find the original receipt')?.click();
    if (!await wait(()=>state('recorded') && root.dataset.lookups==='2' && root.dataset.attempts==='1'
        && root.innerText.includes('Original simulated receipt recovered.'))) return await result('lookup');
    return await result('lookup',true);
  } catch {
    return await result('exception');
  }
}
