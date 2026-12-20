import React, { useId, useLayoutEffect, useRef, useState } from 'react';
import { assessSelection, comparisonIdentity, diffReason, exactDiffEvidence, selectable,
  type DiffCase, type DiffEvidence, type DiffResult, type Selection } from './signature-diff-model';
import './signature-diff.css';

type ExactSource =
  | { state: 'exact'; locator: DiffEvidence; caption: string; text: string }
  | { state: 'missing'|'damaged'|'unavailable' };
type Props = {
  diff: DiffResult;
  authorityKey: string;
  question: string;
  scope: string;
  fixture?: boolean;
  readExact?: (locator: DiffEvidence, signal: AbortSignal) => Promise<ExactSource>;
  onReturn: () => void;
  layout?: 'adaptive'|'semantic';
};
const labels = {added:'New outcome', removed:'Removed outcome', changed:'Behavior changes',
  unchanged:'Unchanged', unknown:'Unresolved', wording_only:'Wording only'} as const;

export function SignatureDiff(props: Props) {
  const {product,feature}=props.diff;
  return <ScopedDiff key={JSON.stringify([product,feature,props.authorityKey])} {...props}/>;
}

function ScopedDiff({diff, question, scope, fixture, readExact, onReturn, layout = 'adaptive'}: Props) {
  const heading = useId(), previewId = useId(), evidenceId = useId();
  const [choices, setChoices] = useState<Selection>({});
  const [preview, setPreview] = useState<string>();
  const [opened, setOpened] = useState<{
    identity: string; citation: DiffEvidence; result?: ExactSource;
  }>();
  const controller = useRef<AbortController|null>(null);
  const previewButton = useRef<HTMLButtonElement>(null);
  const previewTitle = useRef<HTMLHeadingElement>(null);
  const evidenceTitle = useRef<HTMLHeadingElement>(null);
  const evidenceButton = useRef<HTMLButtonElement|null>(null);
  const identity = comparisonIdentity(diff);
  const result = assessSelection(diff,choices);
  const stale = preview !== undefined && preview !== identity;
  const active = opened?.identity === identity ? opened : undefined;

  useLayoutEffect(() => {
    return () => { controller.current?.abort(); };
  }, [identity]);
  useLayoutEffect(() => { if (preview === identity) previewTitle.current?.focus(); }, [preview,identity]);
  useLayoutEffect(() => { if (active) evidenceTitle.current?.focus(); }, [Boolean(active)]);

  function dismissEvidence() {
    controller.current?.abort();
    setOpened(undefined);
    evidenceButton.current?.focus({preventScroll:true});
  }
  function dismissPreview() {
    setPreview(undefined);
    previewButton.current?.focus();
  }
  async function inspect(citation: DiffEvidence, trigger: HTMLButtonElement) {
    if (!readExact || !exactDiffEvidence(citation)) return;
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    evidenceButton.current = trigger;
    setOpened({identity,citation});
    try {
      const source = await readExact(citation,request.signal);
      if (request.signal.aborted) return;
      const matches = source.state !== 'exact' || (
        source.locator.reference === citation.reference && source.locator.start_line === citation.start_line
        && source.locator.end_line === citation.end_line
      );
      setOpened({identity,citation,result:matches ? source : {state:'damaged'}});
    } catch { if (!request.signal.aborted) setOpened({identity,citation,result:{state:'unavailable'}}); }
  }
  function evidenceLinks(items: DiffEvidence[], label: string) {
    if (!items?.length) return <small className="signature-diff__muted">No exact citation attached.</small>;
    return <ul className="signature-diff__sources">{items.map((item,i) => {
      const line = item.start_line === null ? 'full source' : `lines ${item.start_line}–${item.end_line}`;
      return <li key={JSON.stringify([item,i])}>{readExact && exactDiffEvidence(item)
        ? <button className="signature-diff__link" type="button" aria-label={`Read original evidence for ${label}, ${line}, citation ${i+1}`}
            onClick={event => { void inspect(item,event.currentTarget); }}>Read original · {line}</button>
        : <small>Exact reader unavailable · {line}</small>}</li>;
    })}</ul>;
  }
  function caseValue(value: DiffCase|null, label: string, side: string, absent: boolean) {
    if (!value) return <p>{absent ? 'Not present in this revision.' : 'No outcome established for this revision.'}</p>;
    return <>
      <p className="signature-diff__outcome">{value.outcome ?? 'Outcome not established.'}</p>
      {value.cohort && <p className="signature-diff__muted">{value.cohort}</p>}
      {value.action && <p><strong>Action:</strong> {value.action}</p>}
      {value.conditions?.length ? <ul className="signature-diff__qualifiers">{value.conditions.map((condition,i) =>
        <li key={i}>{condition}</li>)}</ul> : value.conditions === null ? <p>Conditions not established.</p> : null}
      {value.forbidden_effects?.length ? <ul className="signature-diff__qualifiers">{value.forbidden_effects.map((effect,i) =>
        <li key={i}><strong>Must not:</strong> {effect}</li>)}</ul> : value.forbidden_effects === null ? <p>Protected effects not established.</p> : null}
      {evidenceLinks(value.evidence,`${label}, ${side}`)}
    </>;
  }
  function close() { controller.current?.abort(); onReturn(); }

  return <article className="signature-diff" data-layout={layout} aria-labelledby={heading}
    onKeyDown={event => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (active) { event.preventDefault(); dismissEvidence(); }
      else if (preview) { event.preventDefault(); dismissPreview(); }
    }}>
    <header className="signature-diff__header">
      <div><p className="signature-diff__eyebrow">{fixture ? 'Fictional comparison' : 'Product comparison'}</p>
        <h2 id={heading}>{question}</h2>
        <p>{scope} · Revision {diff.base_revision} → {diff.proposal_revision}</p>
      </div>
      <button type="button" className="quiet" onClick={close}>Back to review list</button>
    </header>
    {!result.valid ? <p role="alert">{result.unresolved[0]}</p> : <>
      {result.unresolved.length > 0 && <section aria-label="Blocking requirements" className="signature-diff__blockers">
        <h3>What still needs a decision or proof</h3>
        <ul>{result.unresolved.map(reason => <li key={reason}>{reason}</li>)}</ul>
      </section>}
      {active && <section className="signature-diff__evidence" aria-labelledby={evidenceId}>
        <h3 id={evidenceId} ref={evidenceTitle} tabIndex={-1}>{active.result?.state === 'exact'
          ? active.result.caption : 'Read original evidence'}</h3>
        <p><code>{active.citation.reference}</code>{active.citation.start_line !== null &&
          <> · lines {active.citation.start_line}–{active.citation.end_line}</>}</p>
        {!active.result ? <p role="status">Checking the exact passage…</p> :
          active.result.state === 'exact' ? <pre tabIndex={0}>{active.result.text}</pre> :
          <p role="status">{active.result.state === 'damaged' ? 'The original passage could not be verified.' :
            active.result.state === 'missing' ? 'This exact revision is missing.' : 'The exact reader is unavailable.'} No substitute was opened.</p>}
        <button type="button" className="quiet" onClick={dismissEvidence}>Return to comparison</button>
      </section>}
      <table role="table" className="signature-diff__matrix" aria-label="Customer outcomes by revision">
        <thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">Customer case</th><th role="columnheader" scope="col">Existing outcome</th><th role="columnheader" scope="col">Proposed outcome</th></tr></thead>
        <tbody role="rowgroup">{diff.rows.map(row => <tr role="row" key={row.id}>
          <th role="rowheader" scope="row">
            <div className="signature-diff__case">{row.label}</div><p className="signature-diff__tag">{labels[row.classification]}</p>
            {row.reason && <p>{diffReason(row.reason)}</p>}
            {row.dependencies.length > 0 && <p className="signature-diff__muted">Depends on: {row.dependencies.map(id =>
              diff.rows.find(item=>item.id===id)?.label ?? 'a missing case').join(', ')}.</p>}
          </th>
          <td role="cell"><p className="signature-diff__mobile-label">Existing outcome · {row.label}</p>{caseValue(row.before,row.label,'existing outcome',row.classification==='added')}</td>
          <td role="cell"><p className="signature-diff__mobile-label">Proposed outcome · {row.label}</p>{caseValue(row.after,row.label,'proposed outcome',row.classification==='removed')}
            {selectable(row) && <fieldset><legend>Choice for {row.label}</legend>
              {(['current','proposed'] as const).map((choice,i) => <label key={choice}>
                <input type="radio" name={JSON.stringify([heading,row.id])} checked={choices[row.id]===choice}
                  onChange={() => { setChoices(old=>({...old,[row.id]:choice})); setPreview(undefined); }} />
                {i===0 ? 'Keep existing' : 'Include proposal'}</label>)}
            </fieldset>}
          </td>
        </tr>)}</tbody>
      </table>
      {diff.controls.length > 0 && <section aria-label="Protected effects" className="signature-diff__protections">
        <h3>Protections</h3><ul>{diff.controls.map(control => <li key={control.id} tabIndex={0}>
          <strong>{control.label}</strong> · {control.state === 'preserved' ? 'Unchanged in this comparison' :
            control.state === 'violated' ? 'Violated by the proposal' : 'Unresolved'}
          {control.forbidden_effect && <p>Must not: {control.forbidden_effect}</p>}
          {evidenceLinks(control.evidence,control.label)}
        </li>)}</ul>
      </section>}
      {stale && <p role="alert">The revision changed. Choices are tentative. Review the updated outcomes before comparing the selection again.</p>}
      {preview === identity && <section aria-labelledby={previewId} className="signature-diff__preview">
        <h3 id={previewId} ref={previewTitle} tabIndex={-1}>Selection preview</h3>
        <p>{result.included.length ? 'Included: ' + result.included.map(item=>item.label).join(', ') : 'No proposed outcomes selected.'}</p>
        {result.omitted.length > 0 && <p>Left unchanged: {result.omitted.map(item=>item.label).join(', ')}</p>}
        {result.unresolved.length > 0 && <p>This selection has unresolved requirements.</p>}
        <p>Nothing has been applied or approved.</p>
        <button className="quiet" type="button" onClick={dismissPreview}>Cancel preview</button>
      </section>}
      <footer className="signature-diff__footer">
        <p role="status">{result.unresolved.length ? `${result.unresolved.length} unresolved ${result.unresolved.length===1?'requirement':'requirements'} · ` : ''}Comparison only</p>
        <button type="button" ref={previewButton} onClick={() => setPreview(identity)}>
          {stale ? 'Compare selection again' : 'Review selection'}</button>
      </footer>
    </>}
  </article>;
}
