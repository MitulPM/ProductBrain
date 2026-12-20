import { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import './what-if-fixture.css';

type Case = {id: string; baseline: string | null; outcome: string | null; state: string; reason: string | null};
type Variant = {cases: Case[]};
type Reply =
  | {state:'what_if_fixture'; comparison:{first:Variant; second:Variant; differing:string[]}}
  | {state:'draft_preview'; authority:'preview_only'; selected:string[]}
  | {state:'portable_variant'; copy:string; discard_token:string}
  | {state:'what_if_discarded'; original_unchanged:boolean; surviving:Variant}
  | {state:'unavailable'};

const labels: Record<string, string> = {
  'new-guest':'New guest', enterprise:'Enterprise guest', 'paid-editor':'Paid editor',
  offline:'Unknown guest cohort', 'bulk-invite':'Bulk invitation',
};
const explain: Record<string, string> = {
  'accepted_control':'Protected control', 'cohort_not_recorded':'Cohort not recorded',
  'simulated_only':'Simulated', expired:'Exception expired', excluded:'Excluded from this alternative',
  'different_extent':'Outside the action scope',
};
const show = (value: string | null | undefined) => value ?? 'Unknown';
async function request(action: string, offered?: string) {
  return invoke<Reply>('edit_draft', {operation:'private_alternatives_fixture',
    value: offered ? {action, offered} : {action}});
}

export function WhatIfFixture() {
  const [reply, setReply] = useState<Reply | null>(null);
  const [copy, setCopy] = useState<{text:string; token:string}>();
  const [choice, setChoice] = useState<'before'|'expire'>('before');
  const [preview, setPreview] = useState(false);
  const [pending, setPending] = useState(true);
  const root = useRef<HTMLDivElement>(null);
  const started = useRef(false);

  useEffect(() => {
    let active = true;
    void request('start').then(result => { if (active) setReply(result); },
      () => { if (active) setReply({state:'unavailable'}); })
      .finally(() => { if (active) setPending(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (reply?.state !== 'what_if_fixture' || !root.current || started.current) return;
    started.current = true;
    void verifyWhatIf(root.current);
  }, [reply]);

  async function advance(action: string) {
    if (pending) return;
    setPending(true);
    try {
      const result = await request(action, action === 'discard' ? copy?.token : undefined);
      if (result.state === 'portable_variant') setCopy({text:result.copy, token:result.discard_token});
      else if (result.state === 'draft_preview' && result.authority === 'preview_only') setPreview(true);
      else {
        setPreview(false);
        setReply(result);
        if (action === 'discard') setCopy(undefined);
        if (action === 'before' || action === 'expire') setChoice(action);
      }
    } catch {
      setReply({state:'unavailable'});
    } finally { setPending(false); }
  }

  // Neither a typed URL nor a rejected native request can present study data.
  if (reply === null || reply.state === 'unavailable') return null;
  const comparison = reply.state === 'what_if_fixture' ? reply.comparison : undefined;
  return <div ref={root} className="what-if-fixture" aria-label="What if example" data-time={choice}>
    <header><h2>What if guests could comment?</h2><p>Fictional example · simulated outcomes</p></header>
    <p>Guest comments must not add a paid seat. Paid editors keep their existing access.</p>
    {comparison && <>
      <div className="what-if-fixture__actions" aria-label="Simulated time">
        <button type="button" className="quiet" aria-pressed={choice === 'before'} disabled={pending}
          onClick={() => void advance('before')}>Before expiry</button>
        <button type="button" className="quiet" aria-pressed={choice === 'expire'} disabled={pending}
          onClick={() => void advance('expire')}>At expiry</button>
      </div>
      <ul className="what-if-fixture__cases">{comparison.first.cases.map(row => <li key={row.id} data-case={row.id}>
        <h3>{labels[row.id] ?? row.id}</h3>
        <dl>
          <div><dt>Baseline</dt><dd>{show(row.baseline)}</dd></div>
          <div><dt>A · Guest comments</dt><dd>{show(row.outcome)}</dd></div>
          <div><dt>B · Read only</dt><dd>{show(comparison.second.cases.find(other => other.id === row.id)?.outcome)}</dd></div>
        </dl>
        {row.reason && <p>{explain[row.reason] ?? 'No supported prediction.'}</p>}
      </li>)}</ul>
      <div className="what-if-fixture__actions">
        <button type="button" onClick={() => void advance('preview')} disabled={pending || choice === 'expire'}>Preview guest draft edit</button>
        <button type="button" className="quiet" onClick={() => void advance('export')} disabled={pending}>Export alternative A</button>
      </div>
      {preview && <p role="status">Draft preview only. No approved decision or receipt changed.</p>}
      {copy && <>
        <label>Local copy of alternative A<textarea readOnly value={copy.text} rows={5} /></label>
        <button type="button" className="quiet" onClick={() => void advance('discard')} disabled={pending}>Discard alternative A</button>
      </>}
    </>}
    {reply.state === 'what_if_discarded' && <p role="status">Alternative A discarded. Alternative B and the original remain.</p>}
  </div>;
}

async function verifyWhatIf(root: HTMLDivElement) {
  const row = (id:string) => root.querySelector<HTMLElement>(`[data-case="${id}"]`)?.innerText ?? '';
  const button = (label:string) => [...root.querySelectorAll('button')].find(b => !b.disabled && b.textContent?.trim() === label);
  const done = (step:string, ok = false) => invoke('what_if_observed', {step, ok}).catch(() => {});
  const wait = async (test:() => boolean) => {
    for (let i=0; i<75; i++) {
      if (test()) return true;
      await new Promise(resolve => setTimeout(resolve, 35));
    }
    return false;
  };
  try {
    if (!row('new-guest').includes('Can comment') || !row('enterprise').includes('Excluded from this alternative')
        || !row('offline').includes('Unknown') || !row('paid-editor').includes('Protected control')
        || !row('bulk-invite').includes('Outside the action scope')) return await done('initial');
    if (!await wait(() => !!button('At expiry'))) return await done('expiry');
    button('At expiry')?.click();
    if (!await wait(() => root.dataset.time === 'expire' && row('new-guest').includes('Exception expired')
        && !row('new-guest').includes('Can comment'))) return await done('expiry');
    button('Before expiry')?.click();
    if (!await wait(() => root.dataset.time === 'before' && !!button('Preview guest draft edit'))) return await done('preview');
    button('Preview guest draft edit')?.click();
    if (!await wait(() => root.innerText.includes('Draft preview only.') && !!button('Export alternative A'))) return await done('preview');
    button('Export alternative A')?.click();
    if (!await wait(() => !!root.querySelector<HTMLTextAreaElement>('textarea')?.value.includes('productbrain-private-variant-v1')
        && !!button('Discard alternative A'))) return await done('export');
    button('Discard alternative A')?.click();
    if (!await wait(() => root.innerText.includes('Alternative B and the original remain.'))) return await done('discard');
    return await done('discard', true);
  } catch {
    return await done('exception');
  }
}
