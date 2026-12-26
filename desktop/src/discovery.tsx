import React, { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import './discovery-review.css';

type FileRow = { file: string; state: string; size?: number; suggestions?: string[]; staged?: string };
type Preview = { state: 'preview'; selection: string; folder: string; files: FileRow[];
  file_limit: number; total_limit: number; truncated: boolean };
type Stage = { state: 'staging'; files: FileRow[]; done: boolean };
type Reply = Preview | Stage | { state: 'cancelled' | 'unavailable' | 'discarded' | 'ingestion_paused' };

type StagedWording = { file: string; text: string; lines: number; staged:string; canRetain:boolean };

function verifiedWording(reply: unknown, expected: { file: string; staged: string }): StagedWording | undefined {
  if (!reply || typeof reply !== 'object' || !('state' in reply) || reply.state !== 'staged_passage' ||
      !('passage' in reply) || !reply.passage || typeof reply.passage !== 'object') return;
  const value = reply.passage as Record<string, unknown>;
  if (value.file !== expected.file || value.staged !== expected.staged || value.encoding !== 'utf-8' ||
      value.start_line !== null || value.end_line !== null ||
      typeof value.lines !== 'number' || !Number.isSafeInteger(value.lines) || value.lines < 0 || value.lines > 20000 ||
      typeof value.bytes !== 'string' || value.bytes.length > 174764) return;
  try {
    const raw = Uint8Array.from(atob(value.bytes), c => c.charCodeAt(0));
    if (raw.length > 131072 || raw.includes(0)) return;
    const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw);
    return {file:expected.file,text,lines:value.lines,staged:expected.staged,
      canRetain:'can_retain' in reply && reply.can_retain===true};
  } catch { return; }
}

const labels: { [key: string]: string } = {
  selected: 'Ready to stage', unsafe_type: 'Link or unsupported file type', excluded_name: 'Excluded name',
  not_text: 'Not text or Markdown', byte_limit: 'Size limit', unavailable: 'Unavailable', depth_limit: 'Too deep',
  changed: 'Changed during preview', flagged: 'Instruction-like text. No suggestions extracted.',
  staged: 'Staged', unchanged: 'Already staged', skipped: 'Skipped: unreadable or changed',
};

export function SourceDiscovery({primary=false}:{primary?:boolean}={}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [results, setResults] = useState<FileRow[]>([]);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [review, setReview] = useState<StagedWording | null>(null);
  const [reviewBusy, setReviewBusy] = useState('');
  const [reviewError, setReviewError] = useState(false);
  const [retaining,setRetaining]=useState(false);
  const [retained,setRetained]=useState('');
  const [retentionError,setRetentionError]=useState('');
  const paused = useRef(false);
  const reviewGeneration = useRef(0);
  const reviewOpener = useRef<HTMLButtonElement | null>(null);
  const reviewTitle = useRef<HTMLHeadingElement | null>(null);
  useEffect(() => () => {
    paused.current = true;
    reviewGeneration.current += 1;
  }, []);
  useEffect(() => { if (review) reviewTitle.current?.focus(); }, [review]);

  function clearReview(restoreFocus = false) {
    reviewGeneration.current += 1;
    setReviewBusy(''); setReview(null); setReviewError(false);
    setRetaining(false);setRetained('');setRetentionError('');
    if (restoreFocus) reviewOpener.current?.focus();
  }

  async function inspect(row: FileRow, button: HTMLButtonElement) {
    if (!preview || busy || !row.staged || !/^[0-9a-f]{32}$/.test(row.staged)) return;
    const generation = ++reviewGeneration.current;
    const staged = row.staged;
    setReview(null); setReviewError(false); setReviewBusy(staged);
    setRetaining(false);setRetained('');setRetentionError('');
    reviewOpener.current = button;
    try {
      const reply = await invoke<unknown>('edit_draft', {
        operation: 'inspect_staged_source',
        value: {selection: preview.selection, staged, start_line: null, end_line: null},
      });
      if (generation !== reviewGeneration.current) return;
      const exact = verifiedWording(reply, {file:row.file, staged});
      if (exact) setReview(exact);
      else setReviewError(true);
    } catch {
      if (generation === reviewGeneration.current) setReviewError(true);
    } finally {
      if (generation === reviewGeneration.current) setReviewBusy('');
    }
  }

  async function retain() {
    if (!preview||!review?.canRetain||retaining||retained) return;
    const generation=reviewGeneration.current;
    setRetaining(true);setRetentionError('');
    try {
      const reply=await invoke<{state:string;reference?:string}>('edit_draft',{
        operation:'retain_staged_source',
        value:{selection:preview.selection,staged:review.staged,choice:'keep_as_evidence'},
      });
      if (generation!==reviewGeneration.current) return;
      if (reply.state==='retained_evidence'&&/^[0-9a-f]{32}#text$/.test(reply.reference??''))
        setRetained(reply.reference!);
      else setRetentionError(reply.state==='ingestion_paused'?'New evidence is paused. Resume in Settings → Sources.':'Couldn’t confirm that this source was kept. You can try again.');
    } catch {if (generation===reviewGeneration.current) setRetentionError('Couldn’t confirm that this source was kept. You can try again.');}
    finally {if (generation===reviewGeneration.current) setRetaining(false);}
  }

  async function choose() {
    if (busy) return;
    setBusy(true);
    try {
      const reply = await invoke<Reply>('choose_discovery_folder');
      if (reply.state === 'preview') {
        clearReview(); setPreview(reply); setResults([]); setDone(false); setStatus('');
      } else if (reply.state === 'ingestion_paused') setStatus('New evidence is paused. Resume in Settings → Sources.');
      else if (reply.state !== 'cancelled') setStatus('Couldn’t preview this folder. Choose it again.');
    } catch { setStatus('Couldn’t open the folder picker.'); }
    finally { setBusy(false); }
  }

  async function stage() {
    if (!preview || busy) return;
    paused.current = false;
    setBusy(true);
    setStatus('Staging selected text…');
    try {
      for (;;) {
        const reply = await invoke<Reply>('edit_draft', {
          operation: 'discover_step', value: { selection: preview.selection },
        });
        if (reply.state !== 'staging') { setStatus(reply.state==='ingestion_paused'?'New evidence is paused. Existing staged copies remain available. Resume in Settings → Sources.':'Couldn’t continue. Preview this folder again.'); break; }
        setResults(previous => [...previous, ...reply.files]);
        if (reply.done) { setDone(true); setStatus('Sources staged. No product knowledge was approved.'); break; }
        if (paused.current) { setStatus('Paused. Resume when you’re ready.'); break; }
        await new Promise(resolve => setTimeout(resolve, 70));
      }
    } catch { setStatus('Couldn’t finish staging. Your earlier progress is saved locally.'); }
    finally { setBusy(false); }
  }

  async function discard() {
    if (!preview || busy) return;
    clearReview();
    setBusy(true);
    try {
      const reply = await invoke<Reply>('edit_draft', {
        operation: 'discover_discard', value: { selection: preview.selection },
      });
      if (reply.state === 'discarded') {
        setPreview(null); setResults([]); setDone(false); setStatus('Uncommitted staging for this folder was discarded.');
      } else setStatus('Staging was not discarded. Retry from this folder.');
    } catch { setStatus('Staging was not discarded.'); }
    finally { setBusy(false); }
  }

  const eligible = preview?.files.filter(row => row.state === 'selected').length ?? 0;
  return <div className="source-discovery">
    {!preview && <button className={primary?undefined:"quiet"} disabled={busy} onClick={() => void choose()}>Preview a source folder</button>}
    {preview && <>
      <h3>{preview.folder}</h3>
      <p>{eligible} eligible · {preview.files.length - eligible} excluded</p>
      {preview.truncated && <p role="alert">Preview stopped at its scan limit. Choose a smaller folder to review every file.</p>}
      <details open={!results.length}>
        <summary>Review files and exclusions</summary>
        <p>Text and Markdown only. Up to {preview.file_limit / 1024} KiB per file and {preview.total_limit / 1024} KiB per scan.</p>
        <ul>{preview.files.map((row, i) => <li key={row.file + i}>{row.file}: {labels[row.state] ?? row.state}</li>)}</ul>
      </details>
      {results.length > 0 && <details open>
        <summary>Staged files</summary>
        <p>Staging keeps the original text. It doesn’t verify the product claims in it.</p>
        <ul>{results.map((row, i) => <li key={row.file + i}>
          {row.file}: {labels[row.state] ?? row.state}
          {row.staged && <button className="quiet" type="button" disabled={busy || reviewBusy === row.staged}
            aria-label={'Review staged wording: ' + row.file}
            onClick={event => void inspect(row, event.currentTarget)}>Review wording</button>}
        </li>)}</ul>
        {reviewBusy && <p role="status">Opening staged wording…</p>}
        {reviewError && <p role="status">Couldn’t verify this staged copy. No other version was opened.</p>}
        {review && <section className="staged-wording" aria-label="Staged wording" onKeyDown={event => {
          if (event.key === 'Escape') { event.stopPropagation(); clearReview(true); }
        }}>
          <h4 ref={reviewTitle} tabIndex={-1}>{review.file}</h4>
          <p>Staged copy · {review.lines} {review.lines === 1 ? 'line' : 'lines'} · Not approved</p>
          {review.text ? <pre tabIndex={0} role="region" aria-label="Original staged wording">{review.text}</pre> : <p>This file is empty.</p>}
          {review.canRetain&&<button type="button" aria-disabled={retaining||Boolean(retained)}
            onClick={()=>void retain()}>{retained?'Kept as evidence':retaining?'Keeping source…':'Keep as evidence'}</button>}
          {retained&&<p role="status">Source is in Evidence. Its claims are not approved.</p>}
          {retentionError&&<p role="alert">{retentionError}</p>}
          <button className="quiet" type="button" onClick={() => clearReview(true)}>Close staged wording</button>
        </section>}
      </details>}
      {results.some(row => row.suggestions?.length) && <details>
        <summary>Suggested headings to review</summary>
        <ul>{results.flatMap(row => (row.suggestions ?? []).map((text, index) =>
          <li key={row.file + index}>{text} <small>{row.file}</small></li>))}</ul>
      </details>}
      <p className="source-actions">
        {!done && <button disabled={!eligible || busy || preview.truncated} onClick={() => void stage()}>
          {results.length ? 'Resume staging' : 'Stage reviewed files'}
        </button>}
        {busy && !done && <button className="quiet" onClick={() => { paused.current = true; }}>Pause after this batch</button>}
        <button className="quiet" disabled={busy} onClick={() => void choose()}>Preview another folder</button>
        <button className="quiet" disabled={busy} onClick={() => void discard()}>Discard uncommitted staging</button>
      </p>
    </>}
    {status && <p role="status">{status}</p>}
  </div>;
}
