import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { EvidenceReader } from './evidence';
import { WorkspaceEvidence } from './workspace-evidence';
import { ProductOverview } from './overview';
import { ReadFirstCanvas } from './read-first-canvas';
import { verifyReadFirstCanvas } from './read-first-canvas-smoke';
import { committedSave, type CanvasBody, type CanvasRevision, type PinnedEvidence } from './read-first-canvas-model';

type Case = { id: string; name: string; condition: string; outcome: string | null };
type Body = { title: string; active_case: string; cases: Case[] };
type Draft = { product: string; draft: string; revision: number; receipt: string | null; body: Body };
type Reply =
  | { state: 'draft'; record: Draft }
  | { state: 'saved'; revision: number; receipt: string }
  | { state: 'conflict'; revision: number }
  | { state: 'invalid' | 'unavailable' };

type Investigation =
  | { state: 'prepared'; case: string; question: string; packet: string; revision: number }
  | { state: 'conflict' | 'too_large' | 'incomplete' | 'invalid' | 'unavailable' };

export function DraftEditor({ evidenceLibrary = false }: { evidenceLibrary?: boolean } = {}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [body, setBody] = useState<Body | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');
  const [recovery, setRecovery] = useState(false);
  const [note, setNote] = useState('');
  const [investigation, setInvestigation] = useState<Extract<Investigation, { state: 'prepared' }> | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [investigationStatus, setInvestigationStatus] = useState('');
  const prepareButton = useRef<HTMLButtonElement>(null);
  const packetField = useRef<HTMLTextAreaElement>(null);
  const packetTitle = useRef<HTMLHeadingElement>(null);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [readFirst, setReadFirst] = useState(false);
  const [canvasSmoke, setCanvasSmoke] = useState(false);
  const canvasFixtureFail = useRef(false);
  const canvasReplayStarted = useRef(false);
  const draftRoot = useRef<HTMLDivElement>(null);
  const [canvasBusy, setCanvasBusy] = useState(false);
  const [pinned, setPinned] = useState<PinnedEvidence>();
  const [exactReopen, setExactReopen] = useState(false);
  const previewOverview = window.location.hash === "#product-overview-smoke";
  const [overviewOpen, setOverviewOpen] = useState(previewOverview);
  const caseName = useRef<HTMLInputElement>(null);
  // Keep the form mounted while inspecting evidence. Return focus to the
  // field actually in use (or the opener), not merely the top of the page.
  const lastField = useRef<HTMLElement | null>(null);
  const evidenceButton = useRef<HTMLButtonElement>(null);
  const overviewButton = useRef<HTMLButtonElement>(null);
  const returnField = useRef<HTMLElement | null>(null);
  const restoreEvidenceFocus = useRef(false);
  function openEvidence() {
    // The opener can take browser focus before click; keep the editing field
    // independently of that button and of focus elsewhere in the reader.
    returnField.current = lastField.current;
    setEvidenceOpen(true);
  }
  function closeEvidence() {
    restoreEvidenceFocus.current = true;
    setEvidenceOpen(false);
  }
  useLayoutEffect(() => {
    if (evidenceOpen || !restoreEvidenceFocus.current) return;
    restoreEvidenceFocus.current = false;
    const destination = returnField.current?.isConnected ? returnField.current : evidenceButton.current;
    destination?.focus({preventScroll:true});
    if (document.activeElement !== destination) evidenceButton.current?.focus();
  }, [evidenceOpen]);

  useEffect(() => {
    let current = true;
    invoke<Reply>('edit_draft', { operation: 'read_draft', value: null }).then(reply => {
      if (!current) return;
      if (reply.state === 'draft') {
        setDraft(reply.record);
        setBody(reply.record.body);
      } else {
        setProblem('Couldn’t read the saved draft. Return to the workspace picker and try again.');
      }
    }).catch(() => {
      if (current) setProblem('Couldn’t reach the workspace. Reopen it and try again.');
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, []);

  useLayoutEffect(() => {
    if (!body?.active_case || !caseName.current) return;
    caseName.current.focus();
    if (window.location.hash === '#draft-focus-smoke' && draft) {
      const active = body.cases.find(row => row.id === body.active_case);
      if (active) void invoke('draft_focus_observed', {
        caseId: active.id, caseName: active.name, outcome: active.outcome ?? '',
        revision: draft.revision, focused: document.activeElement === caseName.current,
      }).catch(() => {});
    }
  }, [body?.active_case]);

  useEffect(() => {
    if (window.location.hash !== '#draft-read-first-canvas-smoke') return;
    let active = true;
    void invoke<boolean>('read_first_canvas_probe').then(allowed => {
      if (allowed && active) {
        canvasFixtureFail.current = true;
        setReadFirst(true);
        setCanvasSmoke(true);
      }
    }).catch(() => {});
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (canvasSmoke && draft && draftRoot.current && !canvasReplayStarted.current) {
      canvasReplayStarted.current = true;
      void verifyReadFirstCanvas(draftRoot.current);
    }
  }, [canvasSmoke, draft]);

  function change(patch: Partial<Case>) {
    setBody(old => old && { ...old, cases: old.cases.map(row => row.id === old.active_case ? { ...row, ...patch } : row) });
  }

  useLayoutEffect(() => {
    if (investigation) packetTitle.current?.focus();
  }, [investigation]);

  async function prepareInvestigation() {
    if (!draft || !body || preparing || draft.revision < 1 || canvasBusy || JSON.stringify(body) !== JSON.stringify(draft.body)) return;
    setPreparing(true);
    setInvestigationStatus('');
    try {
      const reply = await invoke<Investigation>('edit_draft', {
        operation: 'prepare_investigation',
        value: { product: draft.product, draft: draft.draft, revision: draft.revision, case: body.active_case },
      });
      if (reply.state === 'prepared') {
        setInvestigation(reply);
      } else {
        setInvestigationStatus({
          conflict: 'This case changed. Reopen the saved draft before preparing it again.',
          too_large: 'This case does not fit in one handoff. Shorten the draft first.',
          incomplete: 'Add a case name and condition, then save the draft.',
          invalid: 'Could not prepare this case.',
          unavailable: 'Could not prepare the local packet. Nothing was sent.',
        }[reply.state]);
      }
    } catch {
      setInvestigationStatus('Could not prepare the local packet. Nothing was sent.');
    } finally {
      setPreparing(false);
    }
  }

  async function save() {
    if (!draft || !body || saving) return;
    setSaving(true);
    setProblem('');
    try {
      const reply = await invoke<Reply>('edit_draft', { operation: 'save_draft', value: { revision: draft.revision, body } });
      if (reply.state === 'saved') {
        setDraft({ ...draft, body, revision: reply.revision, receipt: reply.receipt });
        setNote(`Saved locally · revision ${reply.revision}`);
      } else if (reply.state === 'conflict') {
        setProblem(`Another window saved revision ${reply.revision}. Your unsaved edits are still here; copy them before reopening.`);
      } else {
        setProblem('Couldn’t save the draft. Your edits are still here.');
      }
    } catch {
      setProblem('Couldn’t confirm the save. Your edits are still here. Copy them before reopening to check the saved revision.');
    } finally { setSaving(false); }
  }

  async function saveCanvas(expected: CanvasRevision, next: CanvasBody) {
    // DraftStore v1 has no action field. Fail closed rather than silently dropping authored text.
    if (!draft || expected.product !== draft.product || expected.draft !== draft.draft ||
        expected.revision !== draft.revision || next.cases.some(row => Object.hasOwn(row, 'action'))) {
      return {state: 'unavailable'} as const;
    }
    if (canvasFixtureFail.current) {
      // Exercise recovery before touching the journal, only in the marked disposable replay.
      canvasFixtureFail.current = false;
      return {state: 'unavailable'} as const;
    }
    const nativeBody: Body = {...next, cases: [...next.cases]};
    const reply = await invoke<Reply>('edit_draft', {
      operation: 'save_draft', value: {revision: expected.revision, body: nativeBody},
    });
    if (reply.state === 'conflict') return {state: 'conflict'} as const;
    if (reply.state !== 'saved') return {state: 'unavailable'} as const;
    const record: Draft = {...draft, body: nativeBody, revision: reply.revision, receipt: reply.receipt};
    if (!committedSave(expected, next, record)) return {state: 'unavailable'} as const;
    setDraft(record);
    setBody(record.body);
    setNote(`Saved locally · revision ${record.revision}`);
    return {state: 'saved', record} as const;
  }

  if (!body || !draft) return loading ? <p role="status">Opening your draft…</p> : <p role="alert">{problem}</p>;
  const selected = body.cases.find(row => row.id === body.active_case);
  if (!selected) return <p role="alert">Couldn’t find the selected case.</p>;
  const dirty = JSON.stringify(body) !== JSON.stringify(draft.body);
  return <div className="draft" ref={draftRoot}>
    <div hidden={evidenceOpen || overviewOpen} onFocus={event => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) {
        lastField.current = event.target;
      }
    }}>
    <header className="draft-heading"><h2>Decision draft</h2><span>{draft.revision > 0 ? `Revision ${draft.revision}` : 'Not yet saved'}</span></header>
    <button type="button" className="quiet" aria-pressed={readFirst} disabled={dirty || canvasBusy || saving || preparing}
      onClick={() => { setProblem(''); setRecovery(false); setReadFirst(value => !value); }}>
      {readFirst ? 'Use standard editor' : 'Read-first view'}
    </button>
    {readFirst ? <ReadFirstCanvas initial={draft} reference={pinned} onEditing={setCanvasBusy} save={saveCanvas}
      openReference={() => { setExactReopen(true); openEvidence(); }} /> : <>
    <fieldset disabled={saving || preparing}>
      <legend>Working copy</legend>
      <label>Decision title<input maxLength={512} value={body.title} onChange={e => setBody({ ...body, title: e.target.value })} /></label>
      <label>Case<select value={body.active_case} onChange={e => setBody({ ...body, active_case: e.target.value })}>
        {body.cases.map((row, i) => <option key={row.id} value={row.id}>{row.name || `Case ${i + 1}`}</option>)}
      </select></label>
      <label>Case name<input ref={caseName} maxLength={512} value={selected.name} onChange={e => change({ name: e.target.value })} /></label>
      <label>When<textarea maxLength={4096} value={selected.condition} onChange={e => change({ condition: e.target.value })} /></label>
      <label>Expected outcome<textarea maxLength={4096} value={selected.outcome ?? ''} onChange={e => change({ outcome: e.target.value || null })} /></label>
      <p>Leave the outcome blank if it’s undecided. Saving a draft doesn’t approve a change.</p>
      {body.cases.length < 50 && <button className="quiet" onClick={() => {
        const id = crypto.randomUUID().replaceAll('-', '');
        setBody({ ...body, active_case: id, cases: [...body.cases, { id, name: '', condition: '', outcome: null }] });
      }}>Add a case</button>}
    </fieldset>
    {problem && <p role="alert">{problem}</p>}
    <p role="status">{saving ? 'Saving…' : dirty ? 'Unsaved changes' : note}</p>
    <button onClick={() => void save()} disabled={saving || preparing || (!dirty && draft.revision > 0)}>Save draft</button>
    <button className="quiet" onClick={() => setRecovery(!recovery)}>{recovery ? 'Hide portable copy' : 'Show portable copy'}</button>
    {recovery && <label>Portable copy<textarea readOnly rows={6} value={JSON.stringify({ format: 'productbrain-draft-copy-v1', based_on_revision: draft.revision, body }, null, 2)} /></label>}
    </>}
    <button className="quiet" ref={evidenceButton} onClick={() => { setExactReopen(false); openEvidence(); }}>Inspect evidence</button>
    <button className="quiet" ref={overviewButton} onClick={() => setOverviewOpen(true)}>Product overview</button>
    <button className="quiet" ref={prepareButton} onClick={() => void prepareInvestigation()}
      disabled={saving || preparing || dirty || canvasBusy || draft.revision < 1}>
      {preparing ? 'Preparing…' : 'Prepare investigation'}
    </button>
    {investigationStatus && <p role="alert">{investigationStatus}</p>}
    {investigation && !dirty && !canvasBusy && investigation.revision === draft.revision &&
      <aside className="investigation-preview" aria-labelledby="investigation-title">
        <header>
          <p className="eyebrow">Nothing sent</p>
          <h3 id="investigation-title" ref={packetTitle} tabIndex={-1}>{investigation.case}</h3>
        </header>
        <p>{investigation.question}</p>
        <p className="investigation-meta">Saved case · Revision {investigation.revision} · No linked evidence · No agent launched or billed</p>
        <details open>
          <summary>Review the handoff</summary>
          <textarea aria-label="Investigation Markdown" ref={packetField} readOnly rows={8} value={investigation.packet} />
          <p className="investigation-meta">Select the Markdown, then copy it to a destination you trust.</p>
        </details>
        <footer>
          <button onClick={() => { packetField.current?.focus(); packetField.current?.select(); }}>Select Markdown</button>
          <button className="quiet" onClick={() => { setInvestigation(null); prepareButton.current?.focus(); }}>Close preview</button>
        </footer>
      </aside>}
    </div>
    {evidenceOpen && (evidenceLibrary && !readFirst ? <WorkspaceEvidence product={draft.product} onReturn={closeEvidence} callerLabel="draft" /> :
      <EvidenceReader onClose={closeEvidence}
        citation={exactReopen && pinned ? { reference:pinned.id, startLine:pinned.start ?? undefined, endLine:pinned.end ?? undefined } : undefined}
        onPin={readFirst ? evidence => { setPinned(evidence); closeEvidence(); } : undefined} />)}
    {overviewOpen && <ProductOverview preview={previewOverview} onClose={() => {
      setOverviewOpen(false);
      requestAnimationFrame(() => overviewButton.current?.focus());
    }} />}
  </div>;
}
