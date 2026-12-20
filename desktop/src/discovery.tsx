import React, { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';

type FileRow = { file: string; state: string; size?: number; suggestions?: string[] };
type Preview = { state: 'preview'; selection: string; folder: string; files: FileRow[];
  file_limit: number; total_limit: number; truncated: boolean };
type Stage = { state: 'staging'; files: FileRow[]; done: boolean };
type Reply = Preview | Stage | { state: 'cancelled' | 'unavailable' | 'discarded' };

const labels: { [key: string]: string } = {
  selected: 'Ready to stage', unsafe_type: 'Link or unsupported file type', excluded_name: 'Excluded name',
  not_text: 'Not text or Markdown', byte_limit: 'Size limit', unavailable: 'Unavailable', depth_limit: 'Too deep',
  changed: 'Changed during preview', flagged: 'Instruction-like text. No suggestions extracted.',
  staged: 'Staged', unchanged: 'Already staged', skipped: 'Skipped: unreadable or changed',
};

export function SourceDiscovery() {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [results, setResults] = useState<FileRow[]>([]);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const paused = useRef(false);
  useEffect(() => () => { paused.current = true; }, []);

  async function choose() {
    if (busy) return;
    setBusy(true);
    try {
      const reply = await invoke<Reply>('choose_discovery_folder');
      if (reply.state === 'preview') {
        setPreview(reply); setResults([]); setDone(false); setStatus('');
      } else if (reply.state !== 'cancelled') setStatus('Couldn’t preview this folder. Choose it again.');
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
        if (reply.state !== 'staging') { setStatus('Couldn’t continue. Preview this folder again.'); break; }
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
    {!preview && <button className="quiet" disabled={busy} onClick={() => void choose()}>Preview a source folder</button>}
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
        <ul>{results.map((row, i) => <li key={row.file + i}>{row.file}: {labels[row.state] ?? row.state}</li>)}</ul>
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
        <button className="quiet" disabled={busy} onClick={() => void discard()}>Discard uncommitted staging</button>
      </p>
    </>}
    {status && <p role="status">{status}</p>}
  </div>;
}
