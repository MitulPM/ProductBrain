import React, { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { PinnedEvidence } from './read-first-canvas-model';

type Passage = { reference: string; caption: string; bytes: string; lines: number; prior?: string | null };
type Exact = { source: Passage; exact: string; start: number | null; end: number | null };
function decode(source: Passage, start: number | null = null, end: number | null = null): Exact {
  const bytes = Uint8Array.from(atob(source.bytes), ch => ch.charCodeAt(0));
  return { source, start, end, exact: new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes) };
}
type Reply =
  | { state: 'added'; reference: string }
  | { state: 'passage'; passage: Passage }
  | { state: 'invalid' | 'invalid_locator' | 'missing' | 'damaged' | 'unavailable' };

const capacity = 128 * 1024;
const messages: Partial<Record<Reply['state'], string>> = {
  invalid: 'Choose a UTF-8 text or Markdown file, up to 128 KB.',
  invalid_locator: 'The citation or line range is invalid. Check the exact reference.',
  missing: 'This exact revision is unavailable in this workspace. No other version was opened.',
  damaged: 'The source bytes couldn’t be verified. No quote was substituted.',
  unavailable: 'The workspace couldn’t complete this evidence request.',
};

function toBase64(buf: Uint8Array) {
  let raw = '';
  for (let index = 0; index < buf.length; index += 16384)
    raw += String.fromCharCode(...buf.subarray(index, index + 16384));
  return btoa(raw);
}

export function EvidenceReader({ onClose, pinned, onPin }: {
  onClose: () => void; pinned?: PinnedEvidence; onPin?: (evidence: PinnedEvidence) => void;
}) {
  const citationInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [prior, setPrior] = useState('');
  const [citation, setCitation] = useState(pinned?.id ?? '');
  const [lineStart, setLineStart] = useState(pinned?.start == null ? '' : String(pinned.start));
  const [lineEnd, setLineEnd] = useState(pinned?.end == null ? '' : String(pinned.end));
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [passage, setPassage] = useState<Exact | null>(null);
  const [earlier, setEarlier] = useState<Exact | null>(null);
  const compareHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => { citationInput.current?.focus(); }, []);
  useEffect(() => { if (earlier) compareHeading.current?.focus(); }, [earlier]);

  async function attach() {
    if (pending || !file) return;
    setError('');
    if (file.size > capacity) { setError(messages.invalid!); return; }
    setPending(true);
    try {
      const bytes = toBase64(new Uint8Array(await file.arrayBuffer()));
      const reply = await invoke<Reply>('edit_draft', {
        operation: 'add_evidence', value: { caption: file.name, bytes, replaces: prior.trim() || null },
      });
      if (reply.state === 'added') {
        setCitation(reply.reference);
        setStatus(prior.trim() ? 'The new revision was attached. The old citation still points to its original bytes.' : 'Source attached with its own exact citation.');
      } else setError(messages[reply.state] ?? 'Couldn’t attach this source.');
    } catch { setError('Couldn’t attach this source. Your draft is unchanged.'); }
    finally { setPending(false); }
  }

  async function open() {
    if (pending || !citation.trim()) return;
    setError('');
    setPassage(null);
    setEarlier(null);
    setPending(true);
    try {
      const start = lineStart === '' ? null : Number(lineStart);
      const end = lineEnd === '' ? null : Number(lineEnd);
      const reply = await invoke<Reply>('edit_draft', {
        operation: 'read_evidence', value: { reference: citation.trim(), start_line: start,
          end_line: end, include_prior: true },
      });
      if (reply.state === 'passage') {
        setPassage(decode(reply.passage, start, end));
        setStatus('Exact cited bytes opened.');
      } else setError(messages[reply.state] ?? 'Couldn’t open this citation.');
    } catch { setError('Couldn’t open this citation. Your draft is unchanged.'); }
    finally { setPending(false); }
  }

  async function compare() {
    const priorRef = passage?.source.prior;
    const revisedRef = passage?.source.reference;
    if (pending || !priorRef || !revisedRef) return;
    setError('');
    setEarlier(null);
    setPending(true);
    try {
      const request = (ref: string) => invoke<Reply>('edit_draft', {
        operation: 'read_evidence', value: { reference: ref, start_line: null, end_line: null },
      });
      const [before, after] = await Promise.all([request(priorRef), request(revisedRef)]);
      if (before.state !== 'passage' || after.state !== 'passage') {
        setError('One exact revision is unavailable. No other source was substituted.');
        return;
      }
      setPassage({ ...decode(after.passage), source: { ...after.passage, prior: priorRef } });
      setEarlier(decode(before.passage));
      setStatus('Two revisions of one source. This is not another independent report.');
    } catch { setError('Couldn’t compare these exact revisions. Your draft is unchanged.'); }
    finally { setPending(false); }
  }

  return <section className="evidence-reader" aria-labelledby="evidence-heading">
    <h2 id="evidence-heading">Read the original evidence</h2>
    <fieldset disabled={pending}>
      <legend>Open an exact citation</legend>
      <label>Citation<input ref={citationInput} value={citation} onChange={ev => setCitation(ev.target.value)} placeholder="version#text" /></label>
      <div className="evidence-range">
        <label>First line<input type="number" min={1} max={20000} value={lineStart} onChange={ev => setLineStart(ev.target.value)} /></label>
        <label>Last line<input type="number" min={1} max={20000} value={lineEnd} onChange={ev => setLineEnd(ev.target.value)} /></label>
      </div>
      <p>Leave both line fields blank to open the whole source.</p>
      <button disabled={!citation.trim()} onClick={() => void open()}>Open citation</button>
    </fieldset>
    {passage && (earlier ? <section aria-labelledby="comparison-title">
      <h3 id="comparison-title" ref={compareHeading} tabIndex={-1}>Compare revisions</h3>
      <div className="evidence-comparison">
        {([[earlier, 'Earlier wording'], [passage, 'Revised wording']] as const).map(([version,label]) =>
          <article className="passage" key={version.source.reference} aria-label={label}>
            <h4>{label}</h4><p>{version.source.caption}</p>
            <p><code>{version.source.reference}</code></p>
            <pre tabIndex={0}>{version.exact}</pre>
          </article>)}
      </div>
    </section> : <div className="passage">
      <h3>{passage.source.caption}</h3>
      <p><code>{passage.source.reference}</code></p>
      <pre tabIndex={0}>{passage.exact}</pre>
      {onPin && (passage.exact.length <= 2000
        ? <button className="quiet" type="button" onClick={() => {
            const {source, exact, start, end} = passage;
            onPin({ id: source.reference, label: source.caption, excerpt: exact,
              version: source.reference, locator: start === null ? 'Full source' : `Lines ${start}–${end}`,
              start, end });
          }}>Pin this passage</button>
        : <p>Choose a shorter exact line range to pin it in the draft.</p>)}
      {passage.source.prior && <button className="quiet" disabled={pending}
        onClick={() => void compare()}>Compare with previous revision</button>}
    </div>)}
    <details>
      <summary>Attach a text or Markdown source</summary>
      <fieldset disabled={pending}>
        <legend>Explicit file selection · up to 128 KB</legend>
        <label>Source file<input type="file" accept=".txt,.md,text/plain,text/markdown" onChange={ev => setFile(ev.target.files?.[0] ?? null)} /></label>
        <label>Previous citation, only if this is a revision<input value={prior} onChange={ev => setPrior(ev.target.value)} /></label>
        <button disabled={!file} onClick={() => void attach()}>Attach selected file</button>
      </fieldset>
    </details>
    {error && <p role="alert">{error}</p>}
    <p role="status">{pending ? 'Checking the source…' : status}</p>
    <button className="quiet" onClick={onClose}>Return to draft</button>
  </section>;
}
