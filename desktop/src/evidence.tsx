import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { EvidenceCitationDetails } from './evidence-citation-details';
import { evidenceCaption } from './evidence-library-model';
import type { PinnedEvidence } from './read-first-canvas-model';
import { EvidenceWordComparison, type EvidenceLocator } from './evidence-library';

type Passage = { reference: string; source_id: string; caption: string; bytes: string; lines: number; prior?: string | null };
type Exact = { source: Passage; exact: string; target: EvidenceLocator };
export type OpenedEvidence = Pick<Passage,'source_id'|'caption'|'prior'> & EvidenceLocator;
type Failure = 'invalid' | 'invalid_locator' | 'missing' | 'damaged' | 'unavailable';
type Reply = { state: 'added'; reference: string } | { state: 'passage'; passage: Passage } | { state: Failure | 'ingestion_paused' };
const capacity = 128 * 1024;
const messages: Record<Failure, string> = {
  invalid: 'Choose a UTF-8 text or Markdown file, up to 128 KB.',
  invalid_locator: 'The citation or line range is invalid. Check the exact reference.',
  missing: 'This exact revision is unavailable in this workspace. No other version was opened.',
  damaged: 'The source bytes couldn’t be verified. No quote was substituted.',
  unavailable: 'The workspace couldn’t complete this evidence request.',
};
type ExactReply = { state: 'passage'; exact: Exact } | { state: Failure };

export async function readExactEvidence(target: EvidenceLocator, expectedSource?: string): Promise<ExactReply> {
  let reply: Reply;
  try {
    reply = await invoke<Reply>('edit_draft', {
      operation: 'read_evidence', value: {
        reference: target.reference, start_line: target.startLine ?? null, end_line: target.endLine ?? null,
        include_prior: true,
      },
    });
  } catch { return { state:'unavailable' }; }
  if (reply?.state !== 'passage') {
    const state = reply?.state;
    return { state: state === 'missing' || state === 'damaged' || state === 'invalid' || state === 'invalid_locator' ||
      state === 'unavailable' ? state : 'damaged' };
  }
  const { passage } = reply;
  if (!passage || passage.reference !== target.reference || typeof passage.source_id !== 'string' ||
      (expectedSource && expectedSource !== passage.source_id) || typeof passage.caption !== 'string' ||
      typeof passage.bytes !== 'string') return { state: 'damaged' };
  try {
    const bytes = Uint8Array.from(atob(passage.bytes), ch => ch.charCodeAt(0));
    return { state: 'passage', exact: {
      source: passage, target, exact: new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes),
    } };
  } catch { return { state:'damaged' }; }
}

function toBase64(buf: Uint8Array) {
  let raw = '';
  for (let index = 0; index < buf.length; index += 16384)
    raw += String.fromCharCode(...buf.subarray(index, index + 16384));
  return btoa(raw);
}

function metadata(source: Passage, target?: EvidenceLocator): OpenedEvidence {
  const { reference, source_id, caption, prior } = source;
  return { reference, source_id, caption, prior, startLine:target?.startLine, endLine:target?.endLine };
}

type ReaderProps = {
  onClose: () => void; returnLabel?: string; citation?: EvidenceLocator;
  correction?: EvidenceLocator; expectedSource?: string; confirmExact?: () => Promise<boolean>;
  onOpened?: (source: OpenedEvidence) => void; readOnly?: boolean; onPin?: (pin: PinnedEvidence) => void;
  onCompareSavedCase?: (locator: PinnedEvidence) => void; compareUnavailable?: string;
};

export function EvidenceReader({ onClose, returnLabel = 'Return to draft', citation: initial, correction, expectedSource,
  onOpened, confirmExact, readOnly = false, onPin, onCompareSavedCase, compareUnavailable }: ReaderProps) {
  const headingId = useId(), comparisonId = useId(), fieldId = useId();
  const citationInput = useRef<HTMLInputElement>(null);
  const sourceInput = useRef<HTMLInputElement>(null);
  const readerHeading = useRef<HTMLHeadingElement>(null);
  const passageHeading = useRef<HTMLHeadingElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [prior, setPrior] = useState('');
  const [citation, setCitation] = useState(initial?.reference ?? '');
  const [lineStart, setLineStart] = useState(initial?.startLine === undefined ? '' : String(initial.startLine));
  const [lineEnd, setLineEnd] = useState(initial?.endLine === undefined ? '' : String(initial.endLine));
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const errorNotice = useRef<HTMLParagraphElement>(null);
  const [pending, setPending] = useState(Boolean(initial));
  const [passage, setPassage] = useState<Exact | null>(null);
  const [comparison, setComparison] = useState<{ before: Exact; after: Exact } | null>(null);
  const compareHeading = useRef<HTMLHeadingElement>(null);
  const request = useRef(0);

  useEffect(() => {
    if (initial) {
      readerHeading.current?.focus();
      void openCitation(initial);
    } else citationInput.current?.focus();
    return () => { request.current++; };
    // All callers key the reader by exact locator and authority.
  }, []);
  useEffect(() => {
    if (comparison) compareHeading.current?.focus();
    else if (passage) passageHeading.current?.focus();
  }, [comparison, passage]);

  useLayoutEffect(() => {
    const notice = errorNotice.current;
    // The read disables its fieldset; native and browser focus can fall
    // back to the document when the active control becomes disabled. Give
    // a failed exact read a keyboard target inside its own reader, without
    // stealing focus from another control or a hidden/previous route.
    if (!pending && error && notice?.getClientRects().length &&
        !notice.closest('[hidden],[inert]') && document.activeElement === document.body)
      notice.focus();
  }, [error, pending]);

  async function attach() {
    if (pending || !file || readOnly) return;
    setError('');
    if (file.size > capacity) { setError(messages.invalid); return; }
    setPending(true);
    const seq = ++request.current;
    try {
      const bytes = toBase64(new Uint8Array(await file.arrayBuffer()));
      if (seq !== request.current) return;
      const reply = await invoke<Reply>('edit_draft', {
        operation: 'add_evidence', value: { caption: file.name, bytes, replaces: prior.trim() || null },
      });
      if (seq !== request.current) return;
      if (reply.state === 'added') {
        if (onOpened) {
          const verified = await readExactEvidence({ reference: reply.reference }, expectedSource);
          if (seq !== request.current) return;
          if (verified.state === 'passage') onOpened(metadata(verified.exact.source));
        }
        setCitation(reply.reference);
        setStatus(prior.trim() ? 'The new revision was attached. The old citation still points to its original bytes.' : 'Source attached with its own exact citation.');
      } else setError(reply.state === 'ingestion_paused' ? 'New evidence is paused. Resume in Settings → Sources. Existing citations remain available.' : reply.state === 'passage' ? 'Couldn’t attach this source.' : messages[reply.state]);
    } catch { if (seq === request.current) setError('Couldn’t attach this source. Your draft is unchanged.'); }
    finally { if (seq === request.current) setPending(false); }
  }

  async function openCitation(target: EvidenceLocator) {
    const seq = ++request.current;
    setError(''); setStatus(''); setPassage(null); setComparison(null); setPending(true);
    const confirm = async () => {
      let valid=false;
      try {valid=await confirmExact!();} catch { /* no current approval */ }
      if (seq===request.current&&!valid) {
        setError('This citation is no longer available for the current packet. Reopen the comparison to review it.');
        setPending(false);
      }
      return valid&&seq===request.current;
    };
    if (confirmExact&&!await confirm()) return;
    const reply = await readExactEvidence(target, expectedSource);
    if (seq !== request.current||(confirmExact&&reply.state==='passage'&&!await confirm())) return;
    if (reply.state === 'passage') {
      setPassage(reply.exact);
      onOpened?.(metadata(reply.exact.source, target));
      setStatus('Exact cited bytes opened.');
    } else setError(messages[reply.state]);
    setPending(false);
  }

  async function compare(direction: 'before' | 'after') {
    const cited = passage?.source;
    if (pending || !cited || (direction === 'after' && cited.reference !== initial?.reference)) return;
    const beforeRef = direction === 'after' ? cited.reference : cited.prior;
    const afterRef = direction === 'after' ? correction?.reference : cited.reference;
    if (!beforeRef || !afterRef || beforeRef === afterRef) return;
    const seq = ++request.current;
    setError(''); setStatus(''); setComparison(null); setPending(true);
    const [before, after] = await Promise.all([
      readExactEvidence({ reference: beforeRef }, cited.source_id),
      readExactEvidence({ reference: afterRef }, cited.source_id),
    ]);
    if (seq !== request.current) return;
    if (before.state !== 'passage') setError(messages[before.state]);
    else if (after.state !== 'passage') setError(messages[after.state]);
    else if (after.exact.source.prior !== beforeRef) setError('These versions are not a verified revision pair. The citation is unchanged.');
    else {
      setComparison({ before: before.exact, after: after.exact });
      setStatus('Two revisions of one source. This is not another independent report.');
    }
    setPending(false);
  }

  return <section className="evidence-reader" aria-labelledby={headingId} onKeyDown={event=>{
    if(comparison&&event.key==='Escape'&&!event.defaultPrevented){
      event.preventDefault();event.stopPropagation();setComparison(null);
    }
  }}>
    <h2 id={headingId} ref={readerHeading} tabIndex={-1}>Read the original evidence</h2>
    {!readOnly && <fieldset disabled={pending}>
      <legend>Open an exact citation</legend>
      <div className="evidence-field">
        <label id={fieldId+'-citation-label'} htmlFor={fieldId+'-citation'}>Citation</label>
        <input id={fieldId+'-citation'} aria-labelledby={fieldId+'-citation-label'} ref={citationInput}
          value={citation} onChange={ev => setCitation(ev.target.value)} placeholder="version#text" />
      </div>
      <div className="evidence-range">
        <div className="evidence-field">
          <label id={fieldId+'-start-label'} htmlFor={fieldId+'-start'}>First line</label>
          <input id={fieldId+'-start'} aria-labelledby={fieldId+'-start-label'} type="number" min={1} max={20000}
            value={lineStart} onChange={ev => setLineStart(ev.target.value)} />
        </div>
        <div className="evidence-field">
          <label id={fieldId+'-end-label'} htmlFor={fieldId+'-end'}>Last line</label>
          <input id={fieldId+'-end'} aria-labelledby={fieldId+'-end-label'} type="number" min={1} max={20000}
            value={lineEnd} onChange={ev => setLineEnd(ev.target.value)} />
        </div>
      </div>
      <p>Leave both line fields blank to open the whole source.</p>
      <button disabled={!citation.trim()} onClick={() => void openCitation({ reference: citation.trim(),
        startLine: lineStart === '' ? undefined : Number(lineStart),
        endLine: lineEnd === '' ? undefined : Number(lineEnd),
      })}>Open citation</button>
    </fieldset>}
    {passage && (comparison ? <section aria-labelledby={comparisonId}>
      <h3 id={comparisonId} data-evidence-comparison ref={compareHeading} tabIndex={-1}>Compare revisions</h3>
      <EvidenceWordComparison original={{...comparison.before.source, exact: comparison.before.exact}}
        correction={{...comparison.after.source, exact: comparison.after.exact}} />
      <button type="button" className="quiet" onClick={() => setComparison(null)}>Back to the exact citation</button>
    </section> : <div className="passage">
      <h3 ref={passageHeading} tabIndex={-1}>{evidenceCaption(passage.source.caption,passage.source.reference)}</h3>
      {passage.target.startLine!==undefined && <p>Lines {passage.target.startLine}–{passage.target.endLine}</p>}
      <EvidenceCitationDetails key={passage.source.reference} reference={passage.source.reference} />
      <pre tabIndex={0} role="region"
        aria-label="Cited source text">{passage.exact}</pre>
      {onPin && <button className="quiet" type="button" onClick={() => {
        const { source, target } = passage;
        onPin({ reference:source.reference, sourceId:source.source_id,
          start:target.startLine ?? null, end:target.endLine ?? null });
      }}>Pin this reference for this session</button>}
      {onCompareSavedCase && <button type="button" className="quiet" disabled={pending} onClick={() => {
        const {source,target}=passage;
        onCompareSavedCase({reference:source.reference,sourceId:source.source_id,
          start:target.startLine??null,end:target.endLine??null});
      }}>Compare with a saved case</button>}
      {compareUnavailable && <p>{compareUnavailable}</p>}
      {!confirmExact && passage.source.prior && <button className="quiet" disabled={pending}
        onClick={() => void compare('before')}>Compare with previous revision</button>}
      {!confirmExact && correction && passage.source.reference === initial?.reference && <button className="quiet" disabled={pending}
        onClick={() => void compare('after')}>Compare with corrected revision</button>}
    </div>)}
    {!readOnly && <details>
      <summary>Attach a text or Markdown source</summary>
      <fieldset disabled={pending}>
        <legend>Explicit file selection · up to 128 KB</legend>
        <input ref={sourceInput} hidden type="file" accept=".txt,.md,text/plain,text/markdown"
          onChange={ev => setFile(ev.target.files?.[0] ?? null)} />
        <button type="button" aria-describedby={fieldId+'-file-status'}
          onClick={() => sourceInput.current?.click()}>Choose source file</button>
        <p id={fieldId+'-file-status'} role="status">{file?.name ?? 'No file selected'}</p>
        <div className="evidence-field">
          <label id={fieldId+'-prior-label'} htmlFor={fieldId+'-prior'}>Previous citation, only if this is a revision</label>
          <input id={fieldId+'-prior'} aria-labelledby={fieldId+'-prior-label'} value={prior} onChange={ev => setPrior(ev.target.value)} />
        </div>
        <button disabled={!file} onClick={() => void attach()}>Attach selected file</button>
      </fieldset>
    </details>}
    {error && <p role="alert" ref={errorNotice} tabIndex={-1}>{error}</p>}
    <p role="status">{pending ? 'Checking the source…' : status}</p>
    <button className="quiet" onClick={onClose}>{returnLabel}</button>
  </section>;
}
