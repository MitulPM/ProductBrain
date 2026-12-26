import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import './onboarding-flow.css';

type SourceRow = { file: string; state: string; suggestions?: string[] };
type Preview = { state: 'preview'; selection: string; folder: string; files: SourceRow[]; truncated: boolean; file_limit?: number; total_limit?: number };
type Step = { state: 'staging'; files: SourceRow[]; done: boolean };
type FolderReply = Preview | { state: 'cancelled' | 'unavailable' | 'ingestion_paused' };
type Ambiguity = { name: string; files: string[] };
type Destination = 'start' | 'sample' | 'connect' | 'import' | 'review';
type Entry = 'empty' | 'import';
type Launcher = 'sample' | 'connect' | 'import';
export type OnboardingOperations = {
  choose: () => Promise<FolderReply>;
  stage: (selection: string) => Promise<Step | { state: 'unavailable' | 'ingestion_paused' }>;
};

export const nativeOnboardingOperations: OnboardingOperations = {
  choose: () => invoke('choose_discovery_folder'),
  stage: selection => invoke('edit_draft', { operation: 'discover_step', value: { selection } }),
};

export function firstSourceAmbiguity(rows: SourceRow[]): Ambiguity | undefined {
  const byName = new Map<string, Ambiguity>();
  // Only compare actual unflagged source suggestions, never infer that a repeated
  // label represents one object. A duplicate inside one source isn't a collision.
  for (const row of rows) {
    if (row.state !== 'staged' && row.state !== 'unchanged') continue;
    for (const name of row.suggestions ?? []) {
      const key = name.normalize('NFKC').trim().toLowerCase();
      if (!key) continue;
      const match = byName.get(key);
      if (!match) byName.set(key, { name, files: [row.file] });
      else if (!match.files.includes(row.file)) match.files.push(row.file);
    }
  }
  return [...byName.values()].find(match => match.files.length > 1);
}

const completionKey = (profile: string) => 'productbrain.onboarding.v1.' + encodeURIComponent(profile);
export function onboardingCompleted(profile: string): boolean {
  try { return localStorage.getItem(completionKey(profile)) === 'complete'; }
  catch { return false; }
}
function markCompleted(profile: string) {
  try { localStorage.setItem(completionKey(profile), 'complete'); }
  catch { /* A denied preference must not stop opening the local product. */ }
}

const exclusions: Record<string, string> = {
  selected: 'Ready', unsafe_type: 'Unsupported file or link', excluded_name: 'Excluded name',
  not_text: 'Not text or Markdown', byte_limit: 'Over size limit', unavailable: 'Unavailable',
  depth_limit: 'Folder too deep', changed: 'Changed during preview', flagged: 'Needs review',
  staged: 'Staged', unchanged: 'Already staged', skipped: 'Unreadable or changed',
};

export function OnboardingFlow({
  profile, localReady, prepareLocal, onEnter, operations = nativeOnboardingOperations,
}: {
  profile: string;
  localReady: boolean;
  prepareLocal: () => Promise<boolean>;
  onEnter: (entry: Entry) => void;
  operations?: OnboardingOperations;
}) {
  const [view, setView] = useState<Destination>('start');
  const [returning] = useState(() => onboardingCompleted(profile));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [results, setResults] = useState<SourceRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [staging, setStaging] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const returnTo = useRef<Launcher | null>(null);
  const sampleButton = useRef<HTMLButtonElement>(null);
  const connectButton = useRef<HTMLButtonElement>(null);
  const importButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const startButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);
  const mounted = useRef(true);
  const pending = useRef(false);
  const pauseRequested = useRef(false);
  const reselectButton=useRef<HTMLButtonElement>(null);
  const recoveryMessageId=useId();
  const recoveryHeading=useRef<HTMLHeadingElement>(null);
  const singleBatchButton=useRef<HTMLButtonElement>(null);
  const stageButton=useRef<HTMLButtonElement>(null);
  const focusReselect=useRef(false);
  useLayoutEffect(()=>{
    if(busy || !focusReselect.current) return;
    focusReselect.current=false;
    if(view==='import' && !preview && (document.activeElement===document.body || document.activeElement===document.documentElement)) recoveryHeading.current?.focus();
  },[busy,preview,view]);

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    if (view === 'start' && returnFocus.current) {
      // The old launcher node unmounts when the destination opens. Resolve
      // its logical identity against the newly committed start view.
      const name = returnTo.current;
      const target = name === 'sample' ? sampleButton.current
        : name === 'connect' ? connectButton.current : name === 'import' ? importButton.current : startButton.current;
      (target && !target.disabled ? target : heading.current)?.focus();
      returnFocus.current = false;
    } else heading.current?.focus();
  }, [view]);

  function show(next: Destination) {
    if (view === 'start' && (next === 'sample' || next === 'connect' || next === 'import')) returnTo.current = next;
    if (next === 'start') returnFocus.current = true;
    setError(''); setNotice(''); setView(next);
  }

  async function run(work: () => Promise<void>) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true); setError(''); setNotice('');
    try { await work(); }
    catch { if (mounted.current) setError('ProductBrain couldn’t finish that step. Try again or open your product without importing.'); }
    finally {
      pending.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  function complete(entry: Entry) {
    markCompleted(profile);
    onEnter(entry);
  }

  async function openEmpty() {
    if (!(await prepareLocal())) {
      if (mounted.current) setError('The local product couldn’t open. Try again when it’s available.');
      return;
    }
    if (mounted.current) complete('empty');
  }

  async function choose() {
    if (!(await prepareLocal())) {
      if (mounted.current) setError('The local product couldn’t open. No folder was read.');
      return;
    }
    if (!mounted.current) return;
    const reply = await operations.choose();
    if (!mounted.current) return;
    if (reply.state === 'preview') { setPreview(reply); setResults([]); }
    else if (reply.state === 'cancelled') setNotice(preview ? 'Folder selection cancelled. The previous preview is unchanged.' : 'No folder selected.');
    else {
      setPreview(null); setResults([]);
      setError(reply.state==='ingestion_paused'?'New evidence is paused. Open your product without importing, then resume in Settings → Sources.':'This folder can’t be read. Try a folder you own. Your other settings are unchanged.');
    }
  }

  async function stage(oneBatch=false) {
    if (!preview) return;
    let files = results;
    const startedWithStageFocus=document.activeElement===stageButton.current || document.activeElement===singleBatchButton.current;
    pauseRequested.current = false;
    setStaging(true);
    setNotice('Staging your reviewed files…');
    try { while (mounted.current) {
      let reply: Step | { state: 'unavailable' | 'ingestion_paused' };
      try { reply = await operations.stage(preview.selection); }
      catch { reply = { state: 'unavailable' }; }
      // A missing IPC reply cannot prove whether the last batch committed.
      // Require a fresh selection; never discard persisted staging here.
      if (!mounted.current) return;
      if (!reply || reply.state !== 'staging' || !Array.isArray(reply.files) || typeof reply.done !== 'boolean' || (!reply.done && reply.files.length === 0)) {
        // A failed selection cannot be retried from this preview. Staged bytes
        // stay in the owner store and can resume after an explicit reselection.
        focusReselect.current = document.activeElement === stageButton.current || document.activeElement === singleBatchButton.current || (startedWithStageFocus &&
          (document.activeElement===document.body || document.activeElement===document.documentElement));
        setPreview(null); setResults([]);
        setNotice('');
        setError(reply?.state==='ingestion_paused'?'New evidence is paused. Staged files remain saved locally. Open your product, then resume in Settings → Sources.':'The folder is unavailable or changed. Choose it again to review what can be resumed.');
        return;
      }
      files = [...files, ...reply.files];
      setResults(files);
      if (reply.done) {
        if (files.some(file => ['staged', 'unchanged', 'flagged'].includes(file.state))) show('review');
        else {
          setNotice('');
          setError('No files could be staged. Preview this folder again or choose a different one.');
        }
        return;
      }
      if (oneBatch || pauseRequested.current) { setNotice('Paused. Staged files are saved locally.'); return; }
    } } finally { if (mounted.current) setStaging(false); }
  }

  const ambiguity = firstSourceAmbiguity(results);
  const readyFiles = preview?.files.filter(file => file.state === 'selected').length ?? 0;
  const title = {
    start: returning ? 'Pick up where you left off.' : 'Start with a decision.',
    sample: 'Would free comments change billing?',
    connect: 'Connect an agent',
    import: 'Bring in your product notes',
    review: ambiguity ? 'Does this name refer to the same thing?' : 'Your notes are staged',
  }[view];

  return <div className="pb-onboarding">
    {view !== 'start' && <button type="button" data-pb-onboarding="back" className="pb-onboarding-back quiet" disabled={busy}
      onClick={() => show('start')}>← Starting points</button>}
    <h1 id="title" tabIndex={-1} ref={heading}>{title}</h1>

    {view === 'start' && <>
      <p className="pb-onboarding-lede">Open your product, bring in a note, or see how a decision works.</p>
      <ul className="pb-onboarding-options">
        <li><button type="button" data-pb-onboarding="open" disabled={!localReady || busy} ref={startButton} onClick={() => void run(openEmpty)}>
          <strong>Open my product</strong><span>Start locally. No files or accounts needed.</span>
        </button></li>
        <li><button type="button" className="quiet" disabled={!localReady || busy}
          ref={importButton} onClick={() => show('import')}>
          <strong>Import product notes</strong><span>Review text and Markdown from a folder you choose.</span>
        </button></li>
        <li><button type="button" className="quiet" disabled={busy} ref={connectButton} onClick={() => show('connect')}>
          <strong>Connect an agent</strong><span>See what’s available before granting access.</span>
        </button></li>
      </ul>
      <p className="pb-onboarding-example"><button type="button" data-pb-onboarding="sample" className="quiet" disabled={busy}
        ref={sampleButton} onClick={() => show('sample')}>Explore a fictional example</button></p>
    </>}

    {view === 'sample' && <aside aria-label="Fictional example" className="pb-onboarding-note">
      <p>Guests can comment. Existing editors keep their access. A comment must not add a paid seat.</p>
      <p>This example is read-only. Nothing from it is added to your product.</p>
      <button type="button" disabled={!localReady || busy} onClick={() => void run(openEmpty)}>Leave example and open my product</button>
    </aside>}

    {view === 'connect' && <>
      <p>Agent connection isn’t available from this screen. No host was detected or contacted, and nothing has been shared.</p>
      <p>Before an agent can receive context, you’ll need to review the destination and exactly what it may read.</p>
      <button type="button" disabled={!localReady || busy} onClick={() => void run(openEmpty)}>Open my product without an agent</button>
    </>}

    {view === 'import' && <>
      <p>Choose a folder to preview text and Markdown for your local product. Files aren’t staged until you confirm the preview. ProductBrain won’t follow links, watch the folder, or send the files anywhere.</p>
      {!preview && <div role="group" aria-labelledby={error ? recoveryMessageId : undefined}>
        {error && <h2 id={recoveryMessageId} tabIndex={-1} ref={recoveryHeading} className="pb-recovery-heading">{error}</h2>}
        <button type="button" ref={reselectButton} aria-describedby={error ? recoveryMessageId : undefined}
          disabled={!localReady || busy} onClick={() => void run(choose)}>Choose a folder to preview</button>
      </div>}
      {preview && <div className="pb-onboarding-note">
        <h2>{preview.folder || 'Selected folder'}</h2>
        <p>{readyFiles} ready · {preview.files.length - readyFiles} excluded</p>
        {preview.truncated && <p role="alert">This folder exceeds the preview limit. Choose a smaller folder to review every file.</p>}
        <details open>
          <summary>Files in this preview</summary>
          {typeof preview.file_limit === 'number' && typeof preview.total_limit === 'number' &&
            <p>Text and Markdown only. Up to {preview.file_limit / 1024} KiB per file and {preview.total_limit / 1024} KiB per scan.</p>}
          <ul>{preview.files.map(file => <li key={file.file}>{file.file}: <small>{exclusions[file.state] ?? 'Not available'}</small></li>)}</ul>
        </details>
        <div className="pb-onboarding-actions">
          <button type="button" ref={stageButton} aria-disabled={busy || undefined} disabled={!readyFiles || preview.truncated}
            onClick={() => void run(()=>stage())}>{results.length ? 'Resume staging' : 'Stage reviewed files'}</button>
          <button type="button" className="quiet" ref={singleBatchButton} aria-disabled={busy || undefined}
            disabled={!readyFiles || preview.truncated} onClick={() => void run(()=>stage(true))}>Stage and pause after one batch</button>
          {staging && <button type="button" className="quiet" onClick={() => { pauseRequested.current = true; }}>Pause after this batch</button>}
          <button type="button" className="quiet" disabled={busy} onClick={() => void run(choose)}>Choose another folder</button>
        </div>
      </div>}
      <p><button type="button" className="quiet" disabled={!localReady || busy}
        onClick={() => void run(openEmpty)}>Open my product without importing</button></p>
    </>}

    {view === 'review' && <>
      {ambiguity ? <div className="pb-onboarding-note">
        <p><strong>{ambiguity.name}</strong> appears in more than one file. The files are still separate; no product knowledge was approved.</p>
        <ul>{ambiguity.files.map(file => <li key={file}>{file}</li>)}</ul>
      </div> : <p>No product knowledge was approved. Your notes are available for review as separate sources.</p>}
      {results.some(file => file.state === 'flagged') && <p>Some notes contain text that needs review. No suggestions were extracted from those notes.</p>}
      <section aria-label="Staging results">
        <h2>Staging results</h2>
        <ul>{results.map(file => <li key={file.file}>{file.file}: {exclusions[file.state] ?? 'Not available'}</li>)}</ul>
      </section>
      {results.some(file => file.suggestions?.length) && <section aria-label="Suggested headings">
        <h2>Suggested headings to review</h2>
        <ul>{results.flatMap(file => (file.suggestions ?? []).map((name,i) =>
          <li key={file.file+i}>{name} <small>{file.file}</small></li>))}</ul>
      </section>}
      <button type="button" onClick={() => complete('import')}>{ambiguity ? 'Keep separate and open my product' : 'Open my product'}</button>
    </>}
    {error && !(view === 'import' && !preview) && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {busy && !notice && <p role="status">Working locally…</p>}
  </div>;
}
