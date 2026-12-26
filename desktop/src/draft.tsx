import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { EvidenceReader } from './evidence';
import { InvestigationPreview } from './investigation-preview';
import {PendingInvestigations} from './pending-investigations';
import { WorkspaceEvidence } from './workspace-evidence';
import { ProductOverview } from './overview';
import { SavedCaseReview } from './saved-case-review';
import { ReadFirstCanvas } from './read-first-canvas';
import { UnsavedDraftCopy } from './unsaved-draft-copy';
import { captureInteractionReturn, restoreInteractionReturn, type InteractionReturn } from './interaction-return';
import { verifyReadFirstCanvas } from './read-first-canvas-smoke';
import { committedSave, type CanvasBody, type CanvasRevision, type PinnedEvidence, type SessionEvidencePin } from './read-first-canvas-model';

import {createDraftAdoptionReconciler,readDraftAdoptionRecord,sameDraftAdoptionBody,type DraftAdoptionCurrent,type DraftAdoptionTicket} from './draft-adoption-reconciliation';

type Case = { id: string; name: string; condition: string; outcome: string | null };
type Body = { title: string; active_case: string; cases: Case[] };
type Draft = { product: string; draft: string; revision: number; receipt: string | null; body: Body };
type Reply =
  | { state: 'draft'; record: Draft }
  | { state: 'saved'; revision: number; receipt: string }
  | { state: 'conflict'; revision: number }
  | { state: 'invalid' | 'unavailable' };

type Investigation =
  | { state: 'prepared'; case: string; question: string; packet: string; revision: number; id:string; receipt:string }
  | { state: 'conflict' | 'too_large' | 'incomplete' | 'invalid' | 'unavailable' };

export function DraftEditor({ evidenceLibrary = false, visible = true, enableAdoptionCandidate = false }: { evidenceLibrary?: boolean; visible?:boolean; enableAdoptionCandidate?:boolean } = {}) {
  const fieldId = useId();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [body, setBody] = useState<Body | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');
  const [recovery, setRecovery] = useState(false);
  const [note, setNote] = useState('');
  const [investigation, setInvestigation] = useState<(Extract<Investigation, { state: 'prepared' }> & { scopeKey: string }) | null>(null);
  const investigationEpoch = useRef<object | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [investigationStatus, setInvestigationStatus] = useState('');
  const prepareButton = useRef<HTMLButtonElement>(null);
  const packetField = useRef<HTMLTextAreaElement>(null);
  const packetTitle = useRef<HTMLHeadingElement>(null);
  const [reviewOpen,setReviewOpen]=useState(false);
  const [reviewCitation,setReviewCitation]=useState<PinnedEvidence>();
  const [canvasReload,setCanvasReload]=useState(0);
  const currentReview=useRef<{draft:Draft;clean:boolean} | null>(null);
  // Owned by the editor, not the packet view (which navigation may unmount).
  const [adoptionGate,setAdoptionGate]=useState<'ready'|'pending'|'refresh'>('ready');
  const adoptionBusy=useRef(false), adoptionEpoch=useRef<object>({});
  const adoptionLive=useRef<DraftAdoptionCurrent|null>(null);
  const adoptionVisible=useRef(false);
  const adoptedOutcomeField=useRef<HTMLTextAreaElement>(null);
  const adoptionFocusPending=useRef(false);
  useLayoutEffect(()=>{
    if(adoptionGate==='ready'&&visible&&adoptionFocusPending.current&&adoptedOutcomeField.current){
      adoptionFocusPending.current=false;adoptedOutcomeField.current.focus();
    }
  },[adoptionGate,visible]);
  const [reconcileAdoption]=useState(()=>createDraftAdoptionReconciler({
    current:()=>adoptionLive.current,
    adopt:value=>invoke('edit_draft',{operation:'adopt_pasted_proposal',value}),
    latest:value=>invoke('edit_draft',{operation:'read_draft',value}),
  }));
  const reviewReturn=useRef<InteractionReturn | undefined>(undefined);
  const reviewButton=useRef<HTMLButtonElement>(null);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [readFirst, setReadFirst] = useState(false);
  const [canvasSmoke, setCanvasSmoke] = useState(false);
  const canvasFixtureFail = useRef(false);
  const canvasReplayStarted = useRef(false);
  const draftRoot = useRef<HTMLDivElement>(null);
  const workingCopy = useRef<HTMLFieldSetElement>(null);
  useLayoutEffect(()=>{
    // The compact shell moves the working copy from a scrolling outlet to
    // page flow. A focused editor can remain focused but leave the viewport
    // after a native resize, making both keyboard and accessibility editing
    // unusable. Reveal only the same currently focused editable control.
    let frame=0;
    const reveal=()=>{
      cancelAnimationFrame(frame);
      const field=document.activeElement;
      if(!(field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) ||
         !workingCopy.current?.contains(field) || field.disabled || field.readOnly)return;
      frame=requestAnimationFrame(()=>{
        if(document.activeElement!==field || !field.isConnected || !workingCopy.current?.contains(field) ||
           field.closest('[hidden], [inert]') || field.disabled || field.readOnly)return;
        const bounds=field.getBoundingClientRect();
        let top=0,bottom=window.innerHeight,left=0,right=window.innerWidth;
        for(let parent=field.parentElement;parent&&parent!==document.body;parent=parent.parentElement){
          const style=getComputedStyle(parent),clip=parent.getBoundingClientRect();
          if(/^(auto|scroll|overlay|hidden|clip)$/.test(style.overflowY)){
            top=Math.max(top,clip.top);bottom=Math.min(bottom,clip.bottom);
          }
          if(/^(auto|scroll|overlay|hidden|clip)$/.test(style.overflowX)){
            left=Math.max(left,clip.left);right=Math.min(right,clip.right);
          }
        }
        if(bounds.top<top || bounds.bottom>bottom || bounds.left<left || bounds.right>right)
          field.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
      });
    };
    if(visible)window.addEventListener('resize',reveal);
    return ()=>{window.removeEventListener('resize',reveal);cancelAnimationFrame(frame);};
  },[visible]);

  const [canvasBusy, setCanvasBusy] = useState(false);
  const [pinned, setPinned] = useState<SessionEvidencePin>();
  const [canvasCase, setCanvasCase] = useState<string>();
  const [exactReopen, setExactReopen] = useState<PinnedEvidence>();
  const previewOverview = window.location.hash === "#product-overview-smoke";
  const [overviewOpen, setOverviewOpen] = useState(previewOverview);
  const caseName = useRef<HTMLInputElement>(null);
  // Keep the form mounted while inspecting evidence. Return focus to the
  // field actually in use (or the opener), not merely the top of the page.
  const lastField = useRef<HTMLElement | null>(null);
  const lastEditedField = useRef<{field:HTMLElement; draft:typeof draft; caseId:string}|null>(null);
  const evidenceButton = useRef<HTMLButtonElement>(null);
  const overviewButton = useRef<HTMLButtonElement>(null);
  const evidenceReturn = useRef<InteractionReturn | undefined>(undefined);
  function openEvidence(opener: HTMLElement, resumeField: boolean) {
    // A pinned citation returns to its own button, not a detached editor from
    // an earlier case. The general inspector can still resume the last field.
    const edited=lastEditedField.current;
    const workingEdit=edited?.draft===draft && edited?.caseId===body?.active_case && !readFirst &&
      draft && body && JSON.stringify(body)!==JSON.stringify(draft.body) && edited?.field.isConnected
      ? edited.field : undefined;
    evidenceReturn.current = captureInteractionReturn(opener, resumeField ? workingEdit ?? lastField.current ?? undefined : undefined);
    setEvidenceOpen(true);
  }
  function closeEvidence() {
    setEvidenceOpen(false);
  }
  useLayoutEffect(() => {
    if (evidenceOpen || !evidenceReturn.current) return;
    const frame=evidenceReturn.current;
    evidenceReturn.current=undefined;
    restoreInteractionReturn(frame,evidenceButton.current);
  }, [evidenceOpen]);

  useLayoutEffect(()=>{
    currentReview.current=draft&&body&&reviewOpen&&visible ? {
      draft,clean:!saving&&!preparing&&!canvasBusy&&JSON.stringify(body)===JSON.stringify(draft.body),
    } : null;
    return ()=>{currentReview.current=null;};
  },[draft,body,reviewOpen,visible,saving,preparing,canvasBusy]);

  useLayoutEffect(()=>{
    adoptionVisible.current=visible;
    adoptionLive.current=draft?.receipt&&body&&enableAdoptionCandidate ? {
      epoch:adoptionEpoch.current,saved:{...draft,receipt:draft.receipt},edited:body,
      ready:!saving&&!preparing&&!canvasBusy&&!readFirst,
    } : null;
    return ()=>{adoptionLive.current=null;};
  },[draft,body,visible,enableAdoptionCandidate,saving,preparing,canvasBusy,readFirst]);

  function installAdoptionHead(next:NonNullable<ReturnType<typeof readDraftAdoptionRecord>>,confirmed:boolean) {
    adoptionFocusPending.current=adoptionVisible.current;
    setDraft(next);setBody(next.body);
    setPinned(undefined);setExactReopen(undefined);setCanvasCase(undefined);setCanvasReload(value=>value+1);
    setInvestigation(null);setInvestigationStatus('');setRecovery(false);setProblem('');
    setNote(confirmed?`Saved to draft · revision ${next.revision}. Not approved.`:
      `Loaded saved revision ${next.revision}. The proposed save wasn’t confirmed.`);
  }
  async function acceptPastedOutcome(input:Omit<DraftAdoptionTicket,'expected'>) {
    const live=adoptionLive.current;
    if(!currentReview.current?.clean||!adoptionVisible.current||!live?.ready||adoptionBusy.current||adoptionGate!=='ready')return;
    const expected=live.saved;
    adoptionBusy.current=true;setAdoptionGate('pending');setProblem('');
    reviewReturn.current=undefined;setReviewCitation(undefined);setReviewOpen(false);
    try {
      const result=await reconcileAdoption({...input,expected});
      if(!adoptionLive.current)return;
      // Do not replace a switched/dirty editor even if the server was able to finish.
      if(result.state==='confirmed')installAdoptionHead(result.record,true);
      else if(result.state==='unconfirmed'&&result.observed)installAdoptionHead(result.observed,false);
      else if(result.state==='context-changed'||result.state==='unconfirmed'){
        setAdoptionGate('refresh');return;
      }
      else setNote('No proposal was applied from this review.');
      setAdoptionGate('ready');
    }finally{adoptionBusy.current=false;}
  }
  async function refreshAfterAdoption() {
    const live=adoptionLive.current;
    if(!live?.ready||!adoptionVisible.current||adoptionBusy.current||!sameDraftAdoptionBody(live.saved.body,live.edited))return;
    const {product,draft,revision,receipt}=live.saved;
    adoptionBusy.current=true;setAdoptionGate('pending');
    try {
      const read=readDraftAdoptionRecord(await invoke('edit_draft',{operation:'read_draft',value:{product,draft,mode:'latest_saved'}}));
      const current=adoptionLive.current;
      if(read&&current?.epoch===live.epoch&&current.saved.product===product&&current.saved.draft===draft&&
        current.saved.revision===revision&&current.saved.receipt===receipt&&sameDraftAdoptionBody(live.saved.body,current.edited)&&
        read.product===product&&read.draft===draft&&(read.revision>revision||
          (read.revision===revision&&read.receipt===receipt&&sameDraftAdoptionBody(read.body,live.saved.body)))){
        installAdoptionHead(read,false);setAdoptionGate('ready');return;
      }
    }catch{/* Stay quarantined rather than edit a possibly stale head. */}
    finally{adoptionBusy.current=false;}
    if(adoptionLive.current)setAdoptionGate('refresh');
  }

  function acceptLatestSaved(expected:Draft,next:Draft) {
    const latest=currentReview.current;
    if (!latest?.clean || latest.draft!==expected || next.product!==expected.product ||
        next.draft!==expected.draft || next.revision<=expected.revision || !next.receipt) return false;
    setDraft(next);setBody(next.body);
    setPinned(undefined);setExactReopen(undefined);setCanvasCase(undefined);setCanvasReload(value=>value+1);
    setInvestigation(null);setInvestigationStatus('');setRecovery(false);setProblem('');
    setNote(`Loaded saved revision ${next.revision}`);
    setReviewCitation(undefined);setReviewOpen(false);
    return true;
  }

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

  useLayoutEffect(() => {
    if (reviewOpen || !reviewReturn.current) return;
    const frame=reviewReturn.current;
    reviewReturn.current=undefined;
    restoreInteractionReturn(frame,reviewButton.current);
  }, [reviewOpen]);

  useEffect(() => {
    let active = true, requested = false;
    const checkFixture = () => {
      if (requested || window.location.hash !== '#draft-read-first-canvas-smoke') return;
      requested = true;
      void invoke<boolean>('read_first_canvas_probe').then(allowed => {
        if (allowed && active) {
          canvasFixtureFail.current = true;
          setReadFirst(true);
          setCanvasSmoke(true);
        }
      }).catch(() => {});
    };
    checkFixture();
    window.addEventListener('hashchange',checkFixture);
    return () => { active = false; window.removeEventListener('hashchange',checkFixture); };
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

  const investigationScope = draft && body && visible && !reviewOpen && !evidenceOpen && !overviewOpen &&
    !canvasBusy && JSON.stringify(body) === JSON.stringify(draft.body)
    ? JSON.stringify([draft.product,draft.draft,draft.revision,draft.receipt,body.active_case]) : null;
  useLayoutEffect(() => {
    investigationEpoch.current = investigationScope === null ? null : {};
    setInvestigation(null);
    setInvestigationStatus('');
    setPreparing(false);
    return () => { investigationEpoch.current = null; };
  }, [investigationScope]);
  useLayoutEffect(() => {
    if (investigation && investigation.scopeKey === investigationScope && document.activeElement===prepareButton.current)
      packetTitle.current?.focus();
  }, [investigation,investigationScope]);

  async function prepareInvestigation() {
    const epoch=investigationEpoch.current;
    if (!draft || !body || !investigationScope || !epoch || preparing || draft.revision < 1) return;
    setPreparing(true);
    setInvestigationStatus('');
    try {
      const reply = await invoke<Investigation>('edit_draft', {
        operation: 'prepare_investigation',
        value: { product: draft.product, draft: draft.draft, revision: draft.revision, case: body.active_case },
      });
      if (investigationEpoch.current !== epoch) return;
      if (reply.state === 'prepared') {
        if (reply.revision === draft.revision) setInvestigation({...reply,scopeKey:investigationScope});
        else setInvestigationStatus('This case changed. Reopen the saved draft.');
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
      if (investigationEpoch.current === epoch) setInvestigationStatus('Could not prepare the local packet. Nothing was sent.');
    } finally {
      if (investigationEpoch.current === epoch) setPreparing(false);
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

  if(adoptionGate!=='ready')return <section className="draft" aria-label="Draft recovery">
    <h2 tabIndex={-1} ref={node=>{if(node&&visible)node.focus();}}>Decision draft</h2>
    {adoptionGate==='pending'?<p role="status">Checking the saved draft…</p>:<>
      <p role="status">The proposed save wasn’t confirmed. Reload the saved draft before editing.</p>
      {draft&&body&&!sameDraftAdoptionBody(draft.body,body)?
        <label>Unsaved draft copy<textarea readOnly rows={6} value={JSON.stringify({
          format:'productbrain-draft-copy-v1',based_on_revision:draft.revision,body},null,2)}/></label>:
        <button type="button" onClick={()=>void refreshAfterAdoption()}>Reload saved draft</button>}
    </>}
  </section>;
  if (!body || !draft) return loading ? <p role="status">Opening your draft…</p> : <p role="alert">{problem}</p>;
  const selected = body.cases.find(row => row.id === body.active_case);
  if (!selected) return <p role="alert">Couldn’t find the selected case.</p>;
  const dirty = JSON.stringify(body) !== JSON.stringify(draft.body);
  const canReview=Boolean(evidenceLibrary && draft.revision>0 && draft.receipt && !dirty && !saving && !preparing && !canvasBusy);
  const explainReviewUnavailable=evidenceLibrary && !canReview
    ? (dirty || draft.revision<1 ? 'Save the draft before comparing this source with a case.' : 'Return to the draft before comparing this source.')
    : undefined;
  function compareOpenedCitation(locator:PinnedEvidence) {
    if (!canReview || !evidenceOpen) return;
    const frame=evidenceReturn.current;
    reviewReturn.current=frame && {...frame,preferredField:undefined};
    evidenceReturn.current=undefined;
    // Close the old reader; returning must not redisplay a quote that the review may reject.
    setEvidenceOpen(false);
    setReviewCitation(locator);
    setReviewOpen(true);
  }
  return <div className="draft" ref={draftRoot}>
    <div hidden={evidenceOpen || overviewOpen || reviewOpen} onFocus={event => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) {
        lastField.current = event.target;
      }
    }} onInputCapture={event=>{
      const field=event.target;
      if(!readFirst && (field instanceof HTMLTextAreaElement || (field instanceof HTMLInputElement && field.type==='text')) &&
          !field.readOnly && !field.disabled){
        lastEditedField.current={field,draft,caseId:body.active_case};
      }
    }}>
    <header className="draft-heading"><h2>Decision draft</h2><span>{draft.revision > 0 ? `Revision ${draft.revision}` : 'Not yet saved'}</span></header>
    <button type="button" className="quiet" aria-pressed={readFirst} disabled={dirty || canvasBusy || saving || preparing}
      onClick={() => { setProblem(''); setRecovery(false); setCanvasCase(undefined); setReadFirst(value => !value); }}>
      {readFirst ? 'Use standard editor' : 'Read-first view'}
    </button>
    {readFirst ? <ReadFirstCanvas key={canvasReload} initial={draft} reference={pinned} onEditing={setCanvasBusy} onSelectCase={setCanvasCase} save={saveCanvas}
      openReference={(reference,opener) => { setExactReopen(reference); openEvidence(opener,false); }} /> : <>
    <fieldset ref={workingCopy} disabled={saving || preparing}>
      <legend>Working copy</legend>
      <div className="draft-field">
        <label id={`${fieldId}-title-label`} htmlFor={`${fieldId}-title`}>Decision title</label>
        <input id={`${fieldId}-title`} aria-labelledby={`${fieldId}-title-label`} maxLength={512}
          value={body.title} onChange={e => setBody({ ...body, title: e.target.value })} />
      </div>
      <div className="draft-field">
        <label id={`${fieldId}-case-label`} htmlFor={`${fieldId}-case`}>Case</label>
        <select id={`${fieldId}-case`} aria-labelledby={`${fieldId}-case-label`} value={body.active_case}
          onChange={e => setBody({ ...body, active_case: e.target.value })}>
          {body.cases.map((row, i) => <option key={row.id} value={row.id}>{row.name || `Case ${i + 1}`}</option>)}
        </select>
      </div>
      <div className="draft-field">
        <label id={`${fieldId}-name-label`} htmlFor={`${fieldId}-name`}>Case name</label>
        <input id={`${fieldId}-name`} aria-labelledby={`${fieldId}-name-label`} ref={caseName} maxLength={512}
          value={selected.name} onChange={e => change({ name: e.target.value })} />
      </div>
      <div className="draft-field">
        <label id={`${fieldId}-condition-label`} htmlFor={`${fieldId}-condition`}>When</label>
        <textarea id={`${fieldId}-condition`} aria-labelledby={`${fieldId}-condition-label`} maxLength={4096}
          value={selected.condition} onChange={e => change({ condition: e.target.value })} />
      </div>
      <div className="draft-field">
        <label id={`${fieldId}-outcome-label`} htmlFor={`${fieldId}-outcome`}>Expected outcome</label>
        <textarea id={`${fieldId}-outcome`} ref={adoptedOutcomeField} aria-labelledby={`${fieldId}-outcome-label`} maxLength={4096}
          value={selected.outcome ?? ''} onChange={e => change({ outcome: e.target.value || null })} />
      </div>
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
    {recovery && <UnsavedDraftCopy buffer={JSON.stringify({ format: 'productbrain-draft-copy-v1', based_on_revision: draft.revision, body }, null, 2)} />}
    </>}
    <button className="quiet" ref={evidenceButton} onClick={event => { setExactReopen(undefined); openEvidence(event.currentTarget,true); }}>Inspect evidence</button>
    <button className="quiet" ref={overviewButton} onClick={() => setOverviewOpen(true)}>Product overview</button>
    {evidenceLibrary && draft.revision>0 && draft.receipt && <button type="button" className="quiet" ref={reviewButton}
      disabled={!canReview} onClick={event=>{
        setReviewCitation(undefined);
        reviewReturn.current=captureInteractionReturn(event.currentTarget);
        setReviewOpen(true);
      }}>Review saved case</button>}
    <button className="quiet" ref={prepareButton} onClick={() => void prepareInvestigation()}
      disabled={saving || dirty || canvasBusy || draft.revision < 1} aria-disabled={preparing||undefined}>
      {preparing ? 'Preparing…' : 'Prepare investigation'}
    </button>
    {investigationStatus && <p role="alert">{investigationStatus}</p>}
    {evidenceLibrary&&!investigation&&!preparing&&investigationScope&&draft.receipt&&draft.revision>0&&
      <PendingInvestigations key={investigationScope} scope={{product:draft.product,draft:draft.draft,
        revision:draft.revision,receipt:draft.receipt,case:body.active_case}}/>}

    {investigation && investigation.scopeKey === investigationScope &&
      <InvestigationPreview title={investigation.case} packet={investigation.packet} titleRef={packetTitle} packetRef={packetField}
        context={`Saved case · Revision ${investigation.revision}`} task={investigation.question}
        exportScope={draft.receipt&&evidenceLibrary?{product:draft.product,draft:draft.draft,case:body.active_case,revision:draft.revision,receipt:draft.receipt,id:investigation.id,packet_receipt:investigation.receipt}:undefined}
        onClose={() => { setInvestigation(null); prepareButton.current?.focus(); }} />}
    </div>
    {reviewOpen && <SavedCaseReview basis={draft} transferred={reviewCitation} visible={visible}
      onReviseCorrection={caseId=>{
        if(!canReview||draft.body.active_case!==caseId||body.active_case!==caseId)return false;
        reviewReturn.current=undefined;setReviewOpen(false);setReviewCitation(undefined);
        requestAnimationFrame(()=>requestAnimationFrame(()=>adoptedOutcomeField.current?.focus()));
        return true;
      }}
      onUsePastedOutcome={enableAdoptionCandidate&&!readFirst?acceptPastedOutcome:undefined} onReload={next=>acceptLatestSaved(draft,next)} onClose={()=>{setReviewOpen(false);setReviewCitation(undefined);}} />}
    {evidenceOpen && (evidenceLibrary && !readFirst ? <WorkspaceEvidence product={draft.product} onReturn={closeEvidence} callerLabel="draft" visible={visible}
      onCompareSavedCase={canReview ? compareOpenedCitation : undefined} compareUnavailable={explainReviewUnavailable} /> :
      <EvidenceReader onClose={closeEvidence}
        citation={exactReopen ? { reference:exactReopen.reference, startLine:exactReopen.start ?? undefined, endLine:exactReopen.end ?? undefined } : undefined}
        expectedSource={exactReopen?.sourceId} readOnly={Boolean(exactReopen)}
        onCompareSavedCase={canReview && !exactReopen ? compareOpenedCitation : undefined}
        compareUnavailable={!exactReopen ? explainReviewUnavailable : undefined}
        onPin={readFirst && !exactReopen ? locator => {
          setPinned({product:draft.product, draft:draft.draft, revision:draft.revision,
            caseId:canvasCase ?? draft.body.active_case, locator});
          closeEvidence();
        } : undefined} />)}
    {overviewOpen && <ProductOverview visible={visible} preview={previewOverview} onClose={() => {
      setOverviewOpen(false);
      requestAnimationFrame(() => overviewButton.current?.focus());
    }} />}
  </div>;
}
