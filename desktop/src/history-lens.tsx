import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { canonicalUtc, displaySelection, matchesView, scopeKey } from './history-lens-model';
import type { Corrections, HistoryCuts, HistoryRow, HistoryScope, HistoryView, Version } from './history-lens-model';
import './history-lens.css';

type Props = {
  scope: HistoryScope;
  current: HistoryCuts;
  enabled: boolean;
  load: (scope:HistoryScope, cuts:HistoryCuts, abort:AbortSignal) => Promise<HistoryView>;
  loadExact: (scope:HistoryScope, revision:string, abort:AbortSignal) => Promise<Version>;
  loadCorrections?: (scope:HistoryScope, cutoff:string, now:string, abort:AbortSignal) => Promise<Corrections>;
  openSource: (scope:HistoryScope, row:HistoryRow, trigger:HTMLButtonElement) => void;
  onBack: () => void;
};
export function HistoryLens(props: Props) {
  return <ScopedHistory key={scopeKey(props.scope)} {...props} />;
}

const asLocal = (value: string) => value.slice(0,-1);
const utcLabel = (value: string) => value.replace('T',' ').replace(/Z$/,' UTC');

function ScopedHistory({scope,current,enabled,load,loadExact,loadCorrections,openSource,onBack}: Props) {
  const [cuts, setCuts] = useState(current);
  const [form, setForm] = useState({effective:asLocal(current.effective),recorded:asLocal(current.recorded)});
  const [view, setView] = useState<HistoryView | null>(null);
  const [failed, setFailed] = useState('');
  const [selection, setSelection] = useState<string | null>(null);
  const preferred = useRef<string | null>(null);
  const [exact, setExact] = useState<HistoryRow | null>(null);
  const [revision, setRevision] = useState('');
  const [exactError, setExactError] = useState('');
  const [busyExact, setBusyExact] = useState(false);
  const [late, setLate] = useState<Corrections | null>(null);
  const [lateFailed, setLateFailed] = useState(false);
  const [busyLate, setBusyLate] = useState(false);
  const exactRequest = useRef<AbortController | null>(null);
  const correctionsRequest = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const exactHeading = useRef<HTMLHeadingElement>(null);
  const revisionInput = useRef<HTMLInputElement>(null);
  const contextKey = scopeKey(scope);
  const latest = cuts.effective === current.effective && cuts.recorded === current.recorded;

  useEffect(() => {
    heading.current?.focus();
    return () => { exactRequest.current?.abort(); correctionsRequest.current?.abort(); };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    if (!enabled) return () => controller.abort();
    setView(null); setFailed('');
    load(scope, cuts, controller.signal).then(reply => {
      if (controller.signal.aborted) return;
      if (!matchesView(reply,scope,cuts)) { setFailed('This reply does not match the selected product or dates.'); return; }
      setView(reply); setSelection(displaySelection(reply,preferred.current));
    }).catch(() => { if (!controller.signal.aborted) setFailed('Couldn’t read the selected dates.'); });
    return () => controller.abort();
  }, [contextKey,cuts.effective,cuts.recorded,enabled,load]);

  useLayoutEffect(() => { if (exact) exactHeading.current?.focus(); }, [exact]);

  function move(next: HistoryCuts) {
    correctionsRequest.current?.abort(); setBusyLate(false); setLate(null); setLateFailed(false);
    setCuts(next); setForm({effective:asLocal(next.effective),recorded:asLocal(next.recorded)});
  }

  async function openExact(id: string) {
    if (!id.trim()) return;
    exactRequest.current?.abort();
    const controller = new AbortController(); exactRequest.current = controller;
    setExact(null); setExactError(''); setBusyExact(true);
    try {
      const result = await loadExact(scope,id.trim(),controller.signal);
      if (controller.signal.aborted) return;
      if (result.state !== 'exact' || scopeKey(result.scope) !== contextKey || result.row.revision !== id.trim()
          || (result.row.cohort !== 'all' && result.row.cohort !== scope.cohort) || result.row.recorded_at > current.recorded
          || (result.row.receipt && result.row.receipt.received_at > current.recorded)) throw new Error('Unauthorized version');
      setExact(result.row);
    } catch { if (!controller.signal.aborted) setExactError('This version isn’t available in your current scope. No other version was substituted.'); }
    finally { if (!controller.signal.aborted) setBusyExact(false); }
  }

  async function showCorrections() {
    if (!loadCorrections || cuts.recorded > current.recorded) return;
    correctionsRequest.current?.abort();
    const controller = new AbortController(); correctionsRequest.current = controller;
    setLate(null); setLateFailed(false); setBusyLate(true);
    try {
      const result = await loadCorrections(scope,cuts.recorded,current.recorded,controller.signal);
      if (controller.signal.aborted) return;
      if (scopeKey(result.scope) !== contextKey || result.separate_from !== cuts.recorded || result.known_at !== current.recorded
          || result.rows.some(row => row.recorded_at <= cuts.recorded || row.recorded_at > current.recorded
            || (row.cohort !== 'all' && row.cohort !== scope.cohort) || row.event_type !== 'replacement'
            || (row.receipt && row.receipt.received_at > current.recorded))) throw new Error('Wrong correction view');
      setLate(result);
    } catch { if (!controller.signal.aborted) setLateFailed(true); }
    finally { if (!controller.signal.aborted) setBusyLate(false); }
  }

  const active = enabled && view && matchesView(view,scope,cuts) ? view : null;
  const selected = active?.events.find(row => row.revision === selection);
  const position = active?.events.findIndex(row => row.revision === selection) ?? -1;
  const select = (id: string) => { preferred.current = id; setSelection(id); };
  const details = (row: HistoryRow) => <dl>
    <dt>Recorded</dt><dd>{utcLabel(row.recorded_at)}</dd>
    <dt>Document date</dt><dd>{row.document_at ? utcLabel(row.document_at) : 'Not recorded'}</dd>
    <dt>Effective window</dt><dd>{row.effective_from ? utcLabel(row.effective_from) : 'Start unknown'} to {
      row.effective_until ? utcLabel(row.effective_until) : row.effective_end === 'open' ? 'open-ended' : 'end unknown'}</dd>
    <dt>Named receipt</dt><dd>{row.receipt
      ? <>{row.receipt.recipient} · {utcLabel(row.receipt.received_at)}. This receipt only identifies that recipient.</>
      : 'Not recorded for this view.'}</dd>
  </dl>;

  return <section className="pb-history-lens" aria-labelledby="pb-history-title"
    data-history-state={!enabled ? 'disabled' : failed ? 'error' : active ? 'ready' : 'loading'}>
    <h2 id="pb-history-title" ref={heading} tabIndex={-1}>Product history</h2>
    {enabled ? <>
      <form className="pb-history-controls" onSubmit={event => {
        event.preventDefault();
        const effective = canonicalUtc(form.effective), recorded = canonicalUtc(form.recorded);
        if (!effective || !recorded) { setFailed('Enter two valid dates and times in UTC.'); return; }
        setFailed(''); move({effective,recorded});
      }}>
        <label>Effective at (UTC)<input type="datetime-local" step="1" required value={form.effective} onChange={e => setForm({...form,effective:e.target.value})}/></label>
        <label>Recorded by (UTC)<input type="datetime-local" step="1" required value={form.recorded} onChange={e => setForm({...form,recorded:e.target.value})}/></label>
        <button type="submit">Apply dates</button>
        <button type="button" className="quiet" disabled={latest} onClick={() => move(current)}>Return to now</button>
      </form>
      {failed ? <p role="alert">{failed}</p> : !active && <p role="status">Reading this history…</p>}
      {active && <>
        <p>Read-only view. Effective dates and recording dates answer different questions.</p>
        <ul>
          <li>Applicable: {active.applicable.length ? active.applicable.map(row => row.revision).join(', ') : 'None recorded here.'}</li>
          <li>Validity unknown: {active.unknown.length ? active.unknown.map(row => row.revision).join(', ') : 'None recorded here.'}</li>
        </ul>
        {active.applicable.length > 1 && <p>Multiple rules are applicable. This view doesn’t decide which one takes precedence.</p>}
        {active.truncated && <p>This history is bounded. Earlier revisions may not be shown.</p>}
        <ol className="pb-history-events">
          {active.events.map(row => <li key={row.revision}><button type="button" className="quiet"
            data-history-event={row.revision} aria-current={row.revision === selection || undefined} onClick={() => select(row.revision)}>
            {row.event_type === 'replacement' ? 'Replacement recorded' : 'Revision recorded'} · {row.revision} · {utcLabel(row.recorded_at)}
          </button></li>)}
        </ol>
        {selected && <article>
          <h3 data-history-selection={selected.revision}>Selected revision: {selected.revision}</h3>
          {details(selected)}
          <div className="pb-history-controls">
            <button type="button" className="quiet" disabled={position >= active.events.length - 1}
              onClick={() => select(active.events[position + 1].revision)}>Previous event</button>
            <button type="button" className="quiet" disabled={position < 1}
              onClick={() => select(active.events[position - 1].revision)}>Next event</button>
            {selected.previous_revision && <button type="button" className="quiet" disabled={busyExact}
              onClick={() => void openExact(selected.previous_revision!)}>Read previous revision</button>}
            <button type="button" className="quiet" onClick={event => openSource(scope,selected,event.currentTarget)}>Open original citation</button>
          </div>
        </article>}
        {!latest && loadCorrections && <aside>
          <button type="button" className="quiet" disabled={busyLate} onClick={() => void showCorrections()}>Show later corrections separately</button>
          {lateFailed && <p role="alert">Couldn’t read later corrections.</p>}
          {late && <><h3>Recorded after this cutoff</h3>
            <p>These did not change the selected historical view.</p>
            {late.rows.length ? <ul>{late.rows.map(row => <li key={row.revision}>{row.revision} · {utcLabel(row.recorded_at)}
              <button type="button" className="quiet" disabled={busyExact} onClick={() => void openExact(row.revision)}>Open correction {row.revision}</button></li>)}</ul>
              : <p>No authorized later correction is recorded.</p>}
            {late.truncated && <p>More corrections may exist.</p>}
          </>}
        </aside>}
      </>}
    </> : <p>Time filters are off. You can still open an exact revision.</p>}
    <form className="pb-history-controls" onSubmit={event => { event.preventDefault(); void openExact(revision); }}>
      <label>Exact revision<input ref={revisionInput} value={revision} required maxLength={120} onChange={e => setRevision(e.target.value)}/></label>
      <button type="submit" className="quiet" disabled={busyExact}>Read exact version</button>
    </form>
    {exactError && <p role="alert">{exactError}</p>}
    {exact && <article className="pb-history-exact">
      <h3 tabIndex={-1} ref={exactHeading}>Exact version: {exact.revision}</h3>
      <p>This version is separate from your date filters.</p>
      {details(exact)}
      <button type="button" className="quiet" onClick={event => openSource(scope,exact,event.currentTarget)}>Open exact citation</button>
      <button type="button" className="quiet" onClick={() => { setExact(null); revisionInput.current?.focus(); }}>Close exact version</button>
    </article>}
    <button type="button" className="quiet" onClick={onBack}>Back to product</button>
  </section>;
}
