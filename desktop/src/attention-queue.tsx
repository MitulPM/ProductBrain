import { useId } from 'react';
import './attention-queue.css';

export type AttentionSource = { source: string; revision: string; span: string };
export type AttentionWork = {
  cause: string;
  revision: number;
  question: string;
  consequence: number;
  blocked: readonly string[];
  sources: readonly AttentionSource[];
  reactivated?: 'review_date' | 'material_change';
  previous_deferral?: { revision: number; recorded: number; until: number | null; note: string };
};
export type AttentionView = {
  coverage: 'not_checked' | 'verified' | 'partial' | 'failed' | 'stale';
  last_verified: number | null;
  quiet: boolean;
  work: readonly AttentionWork[];
  deferred: readonly AttentionWork[];
};
type Props = {
  value: AttentionView;
  preview?: boolean;
  onReview: (item: AttentionWork) => void;
  onDefer: (item: AttentionWork) => void;
  onEvidence: (source: AttentionSource) => void;
  sourceLabel: (source: AttentionSource) => string;
};

const coverageCopy: Record<AttentionView['coverage'], string> = {
  not_checked: 'Sources haven’t been checked yet.',
  verified: '',
  partial: 'Some sources couldn’t be checked. Showing saved work.',
  failed: 'The last check failed. Showing saved work.',
  stale: 'The last successful check is out of date. Showing saved work.',
};

const timestamp = (seconds: number) => {
  const value = new Date(seconds * 1000);
  if (!Number.isFinite(value.getTime())) return null;
  return <time dateTime={value.toISOString()}>{value.toLocaleString(undefined, {
    dateStyle: 'medium', timeStyle: 'short',
  })}</time>;
};

export function AttentionQueue({ value, preview, onReview, onDefer, onEvidence, sourceLabel }: Props) {
  const heading = useId();
  const last = value.last_verified === null ? null : timestamp(value.last_verified);
  return <div className="attention-queue" aria-labelledby={heading} role="region">
    <header>
      <h2 id={heading}>{value.work.length>0?'Needs your judgment':'Attention'}</h2>
      {preview && <p>Example workspace</p>}
    </header>
    <div role="status">
      {value.coverage !== 'verified' && <p>{coverageCopy[value.coverage]}</p>}
      {value.coverage === 'verified' && value.quiet && value.work.length === 0 && <p>No decisions waiting.</p>}
      {last && <p className="attention-queue__meta">Last successful check: {last}</p>}
    </div>
    {value.work.length > 0 && <ul className="attention-queue__list">
      {value.work.map(item => <li key={item.cause}>
        {item.reactivated && <p className="attention-queue__return">{
          item.reactivated === 'material_change' ? 'Back for review: the decision changed.' : 'Back for review: your review date arrived.'
        }</p>}
        <h3>{item.question}</h3>
        {item.blocked.length > 0 && <p className="attention-queue__meta">{
          item.blocked.length === 1 ? '1 item can’t proceed until you decide.' :
            `${item.blocked.length} items can’t proceed until you decide.`
        }</p>}
        {item.previous_deferral && <details><summary>Earlier deferral</summary>
          <p>{item.previous_deferral.note}</p>
        </details>}
        <details>
          <summary>Evidence ({item.sources.length})</summary>
          <ul>
            {item.sources.map(source => <li key={JSON.stringify(source)}>
              <button type="button" className="quiet" onClick={() => onEvidence(source)}>{sourceLabel(source)}</button>
            </li>)}
          </ul>
        </details>
        <div className="attention-queue__actions">
          <button type="button" onClick={() => onReview(item)} aria-label={`Review: ${item.question}`}>Review</button>
          <button type="button" className="quiet" onClick={() => onDefer(item)} aria-label={`Defer: ${item.question}`}>Defer</button>
        </div>
      </li>)}
    </ul>}
    {value.deferred.length > 0 && <details className="attention-queue__deferred">
      <summary>Deferred ({value.deferred.length})</summary>
      <ul>{value.deferred.map(item => <li key={item.cause}>
        <h3>{item.question}</h3>
        <p>{item.previous_deferral?.note}</p>
        <p className="attention-queue__meta">{item.previous_deferral?.until == null
          ? 'Back when the decision changes.'
          : <>Back on {timestamp(item.previous_deferral.until)} or if the decision changes.</>}</p>
        <button type="button" className="quiet" onClick={() => onReview(item)} aria-label={`Review anyway: ${item.question}`}>Review anyway</button>
      </li>)}</ul>
    </details>}
  </div>;
}
