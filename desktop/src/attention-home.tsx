import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { AttentionQueue, type AttentionSource, type AttentionView, type AttentionWork } from './attention-queue';
import { verifyAttentionHome } from './attention-home-smoke';

const fixtureHash = '#draft-attention-home-smoke';
type Step = 'seed' | 'defer' | 'repeat' | 'change' | 'fail';
type Reply = { state: 'attention' | 'attention_fixture'; view: AttentionView; current_decision?:'review_needed' } | { state: 'unavailable' };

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
      <button type="button" className="quiet" onClick={onReviewDecision}>Review in Product</button>
    </section>}
    <AttentionQueue value={result.view} preview={fixture}
      onReview={review} onDefer={() => void advance('defer')}
      onEvidence={source => setInspecting(`${sourceLabel(source)} · ${source.revision} · ${source.span}`)}
      sourceLabel={sourceLabel} />
    {fixture && <div aria-label="Example controls">
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('repeat')}>Repeat scan</button>
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('change')}>Change example policy</button>
      <button className="quiet" type="button" disabled={pending} onClick={() => void advance('fail')}>Simulate failed scan</button>
      <output>{inspecting}</output>
    </div>}
  </div>;
}
