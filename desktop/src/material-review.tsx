import React, { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { checkMaterialReview } from './material-review-smoke';

type Answer = 'include-earlier-invitations' | 'exclude-earlier-invitations';
type Preview = {
  state: 'review'; preview: string; enabled: boolean; blocked: string[];
  previous: { answer: Answer; receipt: string } | null;
  review: { revision: number; unchanged: string[] };
};
type Reply = Preview | { state: 'pending' | 'resolved' | 'unavailable' };
const answers: Record<Answer, string> = {
  'include-earlier-invitations': 'Include earlier invitations',
  'exclude-earlier-invitations': 'Apply it to new invitations only',
};

export function MaterialReviewFixture() {
  const [model, setModel] = useState<Preview | null>(null);
  const [choice, setChoice] = useState<Answer | null>(null);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);

  async function refresh(notice = '') {
    setBusy(true);
    setChoice(null);
    try {
      const reply = await invoke<Reply>('material_review_probe', { value: { action: 'preview' } });
      setModel(reply.state === 'review' ? reply : null);
      setStatus(reply.state === 'review' ? notice : 'This review is unavailable.');
    } catch {
      setModel(null);
      setStatus('This review is unavailable.');
    } finally { setBusy(false); }
  }

  async function choose(answer: Answer | 'leave-open') {
    if (!model || busy) return;
    setBusy(true);
    try {
      const reply = await invoke<Reply>('material_review_probe', {
        value: { action: 'choose', preview: model.preview, answer },
      });
      if (reply.state === 'unavailable') {
        await refresh('The saved draft changed or confirmation is unavailable. Review it again.');
      } else if (reply.state === 'resolved') {
        await refresh('Choice recorded. No other policy changed.');
      } else if (reply.state === 'pending') {
        await refresh('Left open. Only the related work stays blocked.');
      }
    } catch {
      setStatus('Couldn’t confirm the choice. Nothing was applied.');
    } finally { setBusy(false); }
  }

  useEffect(() => { void refresh(); void checkMaterialReview(); }, []);

  if (!model) return <p role="status">{status || 'Opening review…'}</p>;
  const safe = model.review.unchanged.includes('existing-paid-editors')
    && model.review.unchanged.includes('no-new-paid-seat');
  return <article className="material-review" aria-labelledby="material-question">
    <p className="eyebrow">Fictional review · Revision {model.review.revision}</p>
    <h2 id="material-question">Should earlier invitations let guests comment?</h2>
    {safe && <section aria-label="What stays the same">
      <h3>What stays the same</h3>
      <p>Paid editors keep edit access. Guest comments don’t add a paid seat.</p>
    </section>}
    {model.previous ? <p role="status">{answers[model.previous.answer]}</p> :
      <fieldset disabled={busy || !model.enabled}>
        <legend>Choose what applies</legend>
        {(Object.entries(answers) as [Answer, string][]).map(([key, label]) =>
          <label key={key}><input type="radio" name="invitation-choice" checked={choice === key}
            onChange={() => setChoice(key)} /> {label}</label>)}
      </fieldset>}
    {model.blocked.length > 0 && <p>Invite implementation and testing wait for this choice. Editor testing can continue.</p>}
    <p role="status">{status}</p>
    {!model.previous && <footer>
      <button disabled={busy || !model.enabled || !choice}
        onClick={() => { if (choice) void choose(choice); }}>Confirm choice</button>
      <button className="quiet" disabled={busy || !model.enabled} onClick={() => void choose('leave-open')}>Leave open</button>
    </footer>}
  </article>;
}
