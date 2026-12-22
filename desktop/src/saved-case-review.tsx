import type {PastedAdoptionInput} from './pasted-outcome-review';
import React, { useId, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { DraftVerificationCheck } from './draft-verification-check';
import { SavedCaseArtifact } from './saved-case-artifact';
import { readExactEvidence } from './evidence';
import { EvidenceCitationDetails } from './evidence-citation-details';
import { PendingOutcomeComparison,type PendingOutcomeProjection,type PendingOutcomeReview,type PendingOutcomeChoice } from './pending-outcome-comparison';
import { ApprovedProductDiff } from './approved-product-diff';
import { BaselineHistory } from './baseline-history';
import { ReviewBuildExpectations } from './review-build-expectations';
import { BaselineReviewContexts } from './baseline-review-contexts';
import type { PinnedEvidence } from './read-first-canvas-model';
import type { EvidenceLocator } from './evidence-library';
import './saved-case-review.css';
import { compareSavedDraftText } from './saved-draft-comparison';

type SavedCase = { id: string; name: string; condition: string; outcome: string | null };
export type SavedCaseReviewBasis = {
  product: string; draft: string; revision: number; receipt: string | null;
  body: { cases: SavedCase[]; title: string; active_case:string };
};
type Preview = {
  saved: SavedCase; locator: EvidenceLocator; caption: string; quote: string; sourceId: string; prior?: string;
};
type Previous = { reference: string; caption: string; quote: string };
const staleMessage='The saved draft changed. Load the latest saved draft to review it again.';
const unavailableMessage='The workspace couldn’t read this saved revision. Close the review and try again.';
const exactReference=/^[a-f0-9]{32}#text$/;

function locatorInput(reference:string, first:string, last:string):EvidenceLocator | undefined {
  const exact=reference.trim();
  if (!exactReference.test(exact)) return;
  if (!first && !last) return {reference:exact};
  if (!/^\d{1,5}$/.test(first) || !/^\d{1,5}$/.test(last)) return;
  const startLine=Number(first), endLine=Number(last);
  if (startLine<1 || endLine<startLine || endLine>20000) return;
  return {reference:exact,startLine,endLine};
}

// Non-null read_draft is the scoped, query-only persisted check. Never fall back to draft initialization.
async function sameSavedCase(expected:SavedCaseReviewBasis, selected:SavedCase):Promise<'unavailable'|'stale'|SavedCase> {
  try {
    const reply=await invoke<{state:'saved_case';record:{
      product:string;draft:string;revision:number;receipt:string;title:string;case:SavedCase;
    }}|{state:'stale'|'unavailable'|'invalid'}>('edit_draft',{
      operation:'read_draft',value:{product:expected.product,draft:expected.draft,
        revision:expected.revision,receipt:expected.receipt,case_id:selected.id},
    });
    if (reply?.state==='stale') return 'stale';
    if (reply?.state!=='saved_case' || !reply.record) return 'unavailable';
    const current=reply.record;
    if (current.product!==expected.product || current.draft!==expected.draft || current.revision!==expected.revision ||
        current.receipt!==expected.receipt || current.title!==expected.body.title) return 'unavailable';
    const row=current.case;
    if (row?.id!==selected.id || row.name!==selected.name || row.condition!==selected.condition ||
        row.outcome!==selected.outcome) return 'unavailable';
    return row;
  } catch { return 'unavailable'; }
}

type PreviousSaved = { revision:number; title:string; case:SavedCase };
type SavedHistoryReply =
  | {state:'previous_saved_case';current:SavedCaseReviewBasisIdentity;previous:PreviousSaved}
  | {state:'no_previous_saved_case';current:SavedCaseReviewBasisIdentity}
  | {state:'stale'|'unavailable'|'invalid'};
type SavedCaseReviewBasisIdentity = Omit<SavedCaseReviewBasis,'body'> & {title:string;case:SavedCase};

function SavedRevision({basis, row, blocked, onStale}: {
  basis:SavedCaseReviewBasis;row:SavedCase;blocked:boolean;onStale:()=>void;
}) {
  const id=useId(), revisionHeading=useRef<HTMLHeadingElement>(null), opener=useRef<HTMLButtonElement>(null);
  const token=useRef(0), pendingRef=useRef(false), restoreFocus=useRef(false);
  const [pending,setPending]=useState(false);
  const [older,setOlder]=useState<PreviousSaved>();
  const [notice,setNotice]=useState('');
  useLayoutEffect(()=>()=>{token.current++;},[]);
  useLayoutEffect(()=>{
    if(older)revisionHeading.current?.focus();
    else if(restoreFocus.current){restoreFocus.current=false;opener.current?.focus();}
  },[older]);
  async function readPrevious() {
    if(blocked||pendingRef.current||older||!basis.receipt||basis.revision<2) return;
    const issued=++token.current;
    pendingRef.current=true;setPending(true);setNotice('');
    try {
      const result=await invoke<SavedHistoryReply>('edit_draft',{operation:'read_draft',value:{
        mode:'previous_saved_case',product:basis.product,draft:basis.draft,revision:basis.revision,
        receipt:basis.receipt,case_id:row.id,
      }});
      if(token.current!==issued)return;
      if(result?.state==='stale'){onStale();return;}
      if(result?.state!=='previous_saved_case'&&result?.state!=='no_previous_saved_case') throw new Error();
      const current=result.current;
      if(current?.revision!==basis.revision||current.product!==basis.product||current.draft!==basis.draft||
        current.receipt!==basis.receipt||current.title!==basis.body.title||current.case?.id!==row.id||
        current.case.name!==row.name||current.case.condition!==row.condition||current.case.outcome!==row.outcome) throw new Error();
      const stillCurrent=await sameSavedCase(basis,row);
      if(token.current!==issued)return;
      if(stillCurrent==='stale'){onStale();return;}
      if(stillCurrent==='unavailable')throw new Error();
      if(result.state==='no_previous_saved_case') {
        setNotice('This case isn’t available in the previous saved draft.');return;
      }
      const previous=result.previous;
      if(previous?.revision!==basis.revision-1||typeof previous.title!=='string'||previous.case?.id!==row.id||
        typeof previous.case.name!=='string'||typeof previous.case.condition!=='string'||
        (previous.case.outcome!==null&&typeof previous.case.outcome!=='string'))throw new Error();
      setOlder(previous);
    } catch {
      if(token.current===issued)setNotice('Couldn’t read the previous saved draft. Try again.');
    } finally {
      if(token.current===issued){pendingRef.current=false;setPending(false);}
    }
  }
  if(basis.revision<2)return null;
  const rows=older && compareSavedDraftText(older.case,row);
  return <div className="saved-case-review__previous">
    {!older?<button type="button" className="quiet" ref={opener} aria-disabled={blocked||pending}
      onClick={()=>void readPrevious()}>Read previous saved draft</button>:
      <section aria-labelledby={id}>
        <h3 id={id} tabIndex={-1} ref={revisionHeading}>Saved draft revision {older.revision}</h3>
        <p>Unapproved draft · Save date not recorded</p>
        <p>Compare wording only. Customer impact and protections haven’t been checked.</p>
        {rows?.map(({field,earlier,latest,status})=><div key={field}>
          <h4>{field==='name'?'Case name':field==='condition'?'Condition':'Expected outcome'}</h4>
          <div className="saved-case-review__comparison">
            <dl><dt>Earlier saved draft</dt><dd>{earlier??'Not recorded'}</dd></dl>
            <dl><dt>Current saved draft</dt><dd>{latest??'Not recorded'}</dd></dl>
          </div>
          {status==='changed_text'&&<p>{field==='name'?'Renamed':'Wording differs'}</p>}
        </div>)}
        <button className="quiet" type="button" onClick={()=>{restoreFocus.current=true;setOlder(undefined);}}>Hide previous saved draft</button>
      </section>}
    {pending&&<p role="status">Reading the previous saved draft…</p>}
    {notice&&<p role="status">{notice}</p>}
  </div>;
}

export type PendingOutcomeScope = {product:string;draft:string;revision:number;receipt:string;case_id:string};
export type PendingOutcomeHandoff = {
  scope:PendingOutcomeScope;
  /** Stable within one authenticated snapshot; replace on any authority/basis change. */
  result:PendingOutcomeProjection|PendingOutcomeReview;
  saving?:boolean;
  /** Owner adapter revalidates current clean draft and authority before a revision-checked save. */
  onUseInDraft?:(scope:PendingOutcomeScope,choice:PendingOutcomeChoice)=>void;
};

export function SavedCaseReview({basis,transferred,visible,onClose,onReload,pendingOutcome,onUsePastedOutcome,lockedCaseId,availableSources=[],readOnlyRoute=false}:{
  lockedCaseId?:string;availableSources?:readonly {reference:string;source_id:string;caption:string}[];readOnlyRoute?:boolean;
  basis:SavedCaseReviewBasis;transferred?:PinnedEvidence;visible:boolean;pendingOutcome?:PendingOutcomeHandoff;onUsePastedOutcome?:(ticket:PastedAdoptionInput)=>void;
  onClose:()=>void;onReload:(saved:SavedCaseReviewBasis)=>boolean;
}) {
  const id=useId();
  const heading=useRef<HTMLHeadingElement>(null), previewHeading=useRef<HTMLHeadingElement>(null);
  const error=useRef<HTMLParagraphElement>(null), selector=useRef<HTMLSelectElement>(null),citationInput=useRef<HTMLInputElement>(null);
  const inputReturn=useRef(false);
  const previousHeading=useRef<HTMLHeadingElement>(null), previousButton=useRef<HTMLButtonElement>(null);
  const previousReturn=useRef(false);
  const checkButton=useRef<HTMLButtonElement>(null), checkReturn=useRef(false);
  const [checkOpen,setCheckOpen]=useState(false);
  const artifactButton=useRef<HTMLButtonElement>(null), artifactReturn=useRef(false);
  const [artifactOpen,setArtifactOpen]=useState(false);
  const baselineButton=useRef<HTMLButtonElement>(null), baselineReturn=useRef(false);
  const [baselineOpen,setBaselineOpen]=useState(false),[baselineBusy,setBaselineBusy]=useState(false);
  const diffButton=useRef<HTMLButtonElement>(null),diffReturn=useRef(false);
  const [diffOpen,setDiffOpen]=useState(false);
  useLayoutEffect(()=>{if(!diffOpen&&diffReturn.current){diffReturn.current=false;diffButton.current?.focus();}},[diffOpen]);
  const historyButton=useRef<HTMLButtonElement>(null),historyReturn=useRef(false);
  const [historyOpen,setHistoryOpen]=useState(false);
  useLayoutEffect(()=>{if(!historyOpen&&historyReturn.current){historyReturn.current=false;historyButton.current?.focus();}},[historyOpen]);
  const buildButton=useRef<HTMLButtonElement>(null),buildReturn=useRef(false);
  const [buildOpen,setBuildOpen]=useState(false);
  useLayoutEffect(()=>{if(!buildOpen&&buildReturn.current){buildReturn.current=false;buildButton.current?.focus();}},[buildOpen]);
  const proposalButton=useRef<HTMLButtonElement>(null),proposalReturn=useRef(false);
  const [openedProposal,setOpenedProposal]=useState<PendingOutcomeHandoff['result']>();
  useLayoutEffect(()=>{
    if(!openedProposal&&proposalReturn.current){proposalReturn.current=false;(proposalButton.current??previewHeading.current)?.focus();}
  },[openedProposal]);
  const toolOpen=Boolean(openedProposal)||checkOpen||artifactOpen||baselineOpen||diffOpen||historyOpen||buildOpen;
  const request=useRef(0);
  const [selected,setSelected]=useState(()=>lockedCaseId&&basis.body.cases.some(row=>row.id===lockedCaseId)?lockedCaseId:transferred?.sourceId&&basis.body.cases.length===1?basis.body.cases[0].id:'');
  const [citation,setCitation]=useState(transferred?.reference??'');
  const [start,setStart]=useState(transferred?.start?.toString()??'');
  const [end,setEnd]=useState(transferred?.end?.toString()??'');
  const [sourceId,setSourceId]=useState(transferred?.sourceId);
  const [message,setMessage]=useState('');
  const [pending,setPending]=useState(false);
  const [stale,setStale]=useState(false);
  const [reloading,setReloading]=useState(false);
  const [reloadError,setReloadError]=useState('');
  const [preview,setPreview]=useState<Preview>();
  const [previous,setPrevious]=useState<Previous>();
  const [previousNotice,setPreviousNotice]=useState('');
  const [previousPending,setPreviousPending]=useState(false);
  useLayoutEffect(()=>{heading.current?.focus();return ()=>{request.current++;};},[]);
  useLayoutEffect(()=>{
    if(visible) return;
    // Keep the user's explicit selection, not a previously disclosed passage.
    // Returning to this mounted review requires a new scoped case/citation read.
    setPreview(undefined);setPrevious(undefined);setPreviousNotice('');
    request.current++; proposalReturn.current=false;setOpenedProposal(undefined); setPending(false); setPreviousPending(false); setReloading(false); setCheckOpen(false); setArtifactOpen(false); setBaselineOpen(false); setDiffOpen(false); setHistoryOpen(false); setBuildOpen(false);
  },[visible]);
  useLayoutEffect(()=>{
    if(preview)previewHeading.current?.focus();
    else if(message)error.current?.focus();
    else if(inputReturn.current){inputReturn.current=false;(selector.current??citationInput.current)?.focus();}
  },[preview,message]);

  useLayoutEffect(()=>{
    if(previous)previousHeading.current?.focus();
    else if(previousReturn.current){previousReturn.current=false;previousButton.current?.focus();}
  },[previous]);

  useLayoutEffect(()=>{
    if(!checkOpen&&checkReturn.current){checkReturn.current=false;checkButton.current?.focus();}
  },[checkOpen]);

  useLayoutEffect(()=>{
    if(!artifactOpen&&artifactReturn.current){artifactReturn.current=false;artifactButton.current?.focus();}
  },[artifactOpen]);

  useLayoutEffect(()=>{
    if(!baselineOpen&&baselineReturn.current){baselineReturn.current=false;baselineButton.current?.focus();}
  },[baselineOpen]);
  function closeBaseline() {
    if(baselineBusy)return;
    baselineReturn.current=true;setBaselineOpen(false);
  }
  function clear() {setOpenedProposal(undefined);setCheckOpen(false);setArtifactOpen(false);setBaselineOpen(false);setDiffOpen(false);setHistoryOpen(false);setBuildOpen(false);setPreview(undefined);setMessage('');setPrevious(undefined);setPreviousNotice('');}
  function denyBasis(reason:'unavailable'|'stale') {
    clear();setStale(reason==='stale');setMessage(reason==='stale'?staleMessage:unavailableMessage);
  }
  async function reload() {
    if (!visible || !stale || reloading) return;
    const operation=++request.current;
    setReloadError('');setReloading(true);
    try {
      const reply=await invoke<{state:'draft';record:SavedCaseReviewBasis}|{state:'unavailable'|'invalid'}>(
        'edit_draft',{operation:'read_draft',value:{product:basis.product,draft:basis.draft,mode:'latest_saved'}});
      if(operation!==request.current) return;
      const updated=reply?.state==='draft' ? reply.record : undefined;
      if(!updated || updated.product!==basis.product || updated.draft!==basis.draft ||
        !Number.isSafeInteger(updated.revision) || updated.revision<=basis.revision ||
        !/^[a-f0-9]{32}$/.test(updated.receipt??'') ||
        !updated.body || typeof updated.body.title!=='string' || !Array.isArray(updated.body.cases) ||
        !updated.body.cases.some(row=>row?.id===updated.body.active_case) || !onReload(updated)) {
        setReloadError('Couldn’t load a newer saved draft. Try again or return to your draft. No edits were replaced.');
      }
    } catch {
      if(operation===request.current)setReloadError('Couldn’t reach the saved draft. Try again or return to your draft.');
    } finally {if(operation===request.current)setReloading(false);}
  }
  function close() {request.current++;onClose();}
  async function review() {
    const row=basis.body.cases.find(item=>item.id===selected);
    const locator=locatorInput(citation,start,end);
    if (stale || pending || !row || !basis.receipt || basis.revision<1) return;
    clear();
    if (!locator){setMessage('Use an exact #text citation. Enter both line numbers or leave both blank.');return;}
    const operation=++request.current;
    setPending(true);
    try {
      const before=await sameSavedCase(basis,row);
      if (operation!==request.current) return;
      if (typeof before==='string'){denyBasis(before);return;}
      const passage=await readExactEvidence(locator,sourceId);
      if (operation!==request.current) return;
      if (passage.state!=='passage') {
        setMessage(passage.state==='unavailable'?'Couldn’t reach this citation. Try again.':
          'The exact citation couldn’t be read. No other source or revision was opened.');
        return;
      }
      // Do not render a passage from an in-flight read if the saved basis changed in the meantime.
      const after=await sameSavedCase(basis,row);
      if (operation!==request.current) return;
      if (typeof after==='string'){denyBasis(after);return;}
      const {source,exact}=passage.exact;
      const prior=source.prior && source.prior!==locator.reference && exactReference.test(source.prior) ? source.prior : undefined;
      setPreview({saved:after,locator,caption:source.caption,quote:exact,sourceId:source.source_id,prior});
    } finally {if(operation===request.current)setPending(false);}
  }

  async function inspectPrevious() {
    if (!preview?.prior || previousPending) return;
    const current=preview, reference=preview.prior;
    const operation=++request.current;
    const isCurrent=()=>operation===request.current;
    const gone=()=>{clear();setMessage('The current citation couldn’t be rechecked. Read it again before opening an earlier version.');};
    const unlinked=()=>{setPreview({...current,prior:undefined});setPreviousNotice('The current citation no longer links to that earlier version.');};
    const earlierUnavailable=()=>setPreviousNotice('The linked earlier version couldn’t be read. The current citation is unchanged.');
    setPreviousNotice('');
    setPreviousPending(true);
    try {
      const before=await sameSavedCase(basis,current.saved);
      if (!isCurrent()) return;
      if (typeof before==='string'){denyBasis(before);return;}

      const present=await readExactEvidence(current.locator,current.sourceId);
      if (!isCurrent()) return;
      if (present.state!=='passage' || present.exact.exact!==current.quote){gone();return;}
      if (present.exact.source.prior!==reference){
        const scope=await sameSavedCase(basis,current.saved);
        if (!isCurrent()) return;
        if (typeof scope==='string'){denyBasis(scope);return;}
        unlinked();return;
      }

      // A line range belongs to its exact revision. Do not infer corresponding lines.
      const earlier=await readExactEvidence({reference},current.sourceId);
      if (!isCurrent()) return;
      const confirmed=await readExactEvidence(current.locator,current.sourceId);
      if (!isCurrent()) return;
      const after=await sameSavedCase(basis,current.saved);
      if (!isCurrent()) return;
      if (typeof after==='string'){denyBasis(after);return;}
      if (confirmed.state!=='passage' || confirmed.exact.exact!==current.quote){gone();return;}
      if (confirmed.exact.source.prior!==reference){unlinked();return;}
      if (earlier.state!=='passage'){earlierUnavailable();return;}
      setPrevious({reference,caption:earlier.exact.source.caption,quote:earlier.exact.exact});
    } finally {if(isCurrent())setPreviousPending(false);}
  }

  async function recheckReviewed(signal:AbortSignal, tool:'check'|'brief') {
    if(!visible||!(tool==='check'?checkOpen:artifactOpen)||!preview||signal.aborted)return false;
    const reviewed=preview;
    const before=await sameSavedCase(basis,reviewed.saved);
    if(signal.aborted)return false;
    if(typeof before==='string'){denyBasis(before);return false;}
    const source=await readExactEvidence(reviewed.locator,reviewed.sourceId);
    if(signal.aborted)return false;
    const after=await sameSavedCase(basis,reviewed.saved);
    if(signal.aborted)return false;
    if(typeof after==='string'){denyBasis(after);return false;}
    if(source.state!=='passage'||source.exact.exact!==reviewed.quote||
      (tool==='brief'&&source.exact.source.caption!==reviewed.caption)) {
      clear();setMessage(tool==='check'? 'The exact citation couldn’t be rechecked. Reopen it before drafting a verification check.':
        'The exact citation couldn’t be rechecked. Reopen it before preparing a brief.');
      return false;
    }
    return true;
  }

  const scope=pendingOutcome?.scope;
  const matched=!readOnlyRoute&&visible&&!stale&&preview&&scope&&basis.receipt&&
    scope.product===basis.product&&scope.draft===basis.draft&&scope.revision===basis.revision&&
    scope.receipt===basis.receipt&&scope.case_id===preview.saved.id ? pendingOutcome : undefined;
  const openMatch=openedProposal&&matched?.result===openedProposal?matched:undefined;
  const closeProposal=()=>{proposalReturn.current=true;setOpenedProposal(undefined);};
  const useProposal=openMatch?.onUseInDraft;
  const selectedCase=basis.body.cases.find(row=>row.id===selected);
  return <section aria-labelledby={id} className="saved-case-review"
    onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();if(baselineOpen)closeBaseline();else close();}}}>
    <header className="draft-heading">
      <h2 ref={heading} tabIndex={-1} id={id}>Review saved case</h2>
      <span>Unapproved draft · Revision {basis.revision}</span>
      {readOnlyRoute&&<p>Reviewing the exact saved wording only. Any unsaved draft edits remain separate.</p>}
    </header>
    {!preview&&!stale&&<p>{lockedCaseId?'Read the saved case alongside a citation you choose.':transferred?.sourceId&&selectedCase?'Read the saved case alongside this citation.':'Choose a case and citation to compare.'}</p>}
    {lockedCaseId&&!preview&&!stale&&selectedCase&&<section aria-label="Exact saved wording">
      <h3>{selectedCase.name||'Unnamed case'}</h3>
      <dl><dt>When it applies</dt><dd>{selectedCase.condition.trim()||'Not recorded'}</dd>
        <dt>Expected outcome</dt><dd>{selectedCase.outcome?.trim()||'Not recorded'}</dd></dl>
      <p>Saved draft wording is not approved product knowledge.</p>
    </section>}
    {!preview&&!stale&&<form onSubmit={event=>{event.preventDefault();void review();}}>
      <fieldset disabled={pending}>
        <legend>Case and evidence</legend>
        {!lockedCaseId&&<label>Saved case<select aria-label="Saved case" ref={selector} value={selected} onChange={event=>{clear();setSelected(event.target.value);}}>
          <option value="" disabled>Choose a case</option>
          {basis.body.cases.map((row,index)=><option key={row.id} value={row.id}>{row.name ? (basis.body.cases.some(other=>other.id!==row.id&&other.name===row.name) ? `${row.name} · Case ${index+1}` : row.name) : `Case ${index+1}`}</option>)}
        </select></label>}
        {lockedCaseId&&availableSources.length>0&&<label>Choose kept evidence (not linked to this case)
          <select aria-label="Choose kept evidence" value={sourceId&&availableSources.some(row=>row.reference===citation&&row.source_id===sourceId)?citation:''}
            onChange={event=>{clear();const row=availableSources.find(item=>item.reference===event.target.value);
              setCitation(row?.reference??'');setSourceId(row?.source_id);setStart('');setEnd('');}}>
            <option value="">Choose an exact source</option>
            {availableSources.map((row,index)=><option key={row.reference} value={row.reference}>{row.caption||'Untitled source'} · source {index+1}</option>)}
          </select></label>}
        <label>Exact citation<input ref={citationInput} aria-label="Exact citation"  maxLength={37} value={citation}
          onChange={event=>{clear();setSourceId(undefined);setCitation(event.target.value);}} placeholder="version#text" /></label>
        {sourceId&&<p>Editing the citation or range starts a fresh exact lookup.</p>}
        <div className="evidence-range">
          <label>First line (optional)<input type="number" min={1} max={20000} value={start}
            onChange={event=>{clear();setSourceId(undefined);setStart(event.target.value);}} /></label>
          <label>Last line (optional)<input type="number" min={1} max={20000} value={end}
            onChange={event=>{clear();setSourceId(undefined);setEnd(event.target.value);}} /></label>
        </div>
        <button type="submit" disabled={!selected || !citation.trim()}>Read case and citation</button>
      </fieldset>
    </form>}
    {visible&&!stale&&!preview&&!pending&&selectedCase&&
      <SavedRevision key={`${basis.product}:${basis.draft}:${basis.revision}:${basis.receipt}:${selectedCase.id}`}
        basis={basis} row={selectedCase} blocked={pending} onStale={()=>denyBasis('stale')} />}
    {pending&&<p role="status">Checking the saved revision and citation…</p>}
    {message&&<p tabIndex={-1} ref={error} role="alert">{message}</p>}
    {preview&&<section aria-labelledby={id+'-preview'}>
      <header className="saved-case-review__case-header" hidden={Boolean(openedProposal)||diffOpen||historyOpen||buildOpen}>
        <h3 tabIndex={-1} ref={previewHeading} id={id+'-preview'}>{preview.saved.name||'Unnamed case'}</h3>
        <p>Protections and build evidence were not checked.</p>
      </header>
      <div className="saved-case-review__comparison saved-case-review__case-comparison" hidden={Boolean(openedProposal)||diffOpen||historyOpen||buildOpen}>
        <div>
          <h4>What the draft says</h4>
          <dl>
            <dt>Expected outcome</dt><dd className="saved-case-review__outcome">{preview.saved.outcome?.trim() ? preview.saved.outcome : 'Not recorded'}</dd>
            <dt>When it applies</dt><dd>{preview.saved.condition.trim() ? preview.saved.condition : 'Not recorded'}</dd>
          </dl>
        </div>
        <article className="passage" aria-label="Exact cited wording">
          <h4>What the source says</h4>
          <p className="saved-case-review__source">{preview.caption}
            {preview.locator.startLine!==undefined ? (preview.locator.startLine===preview.locator.endLine ? ` · Line ${preview.locator.startLine}` : ` · Lines ${preview.locator.startLine}–${preview.locator.endLine}`) : ' · Whole source'}</p>
          <pre tabIndex={0} role="region" aria-label="Current cited source text">{preview.quote}</pre>
          <EvidenceCitationDetails reference={preview.locator.reference} />
          {preview.prior&&!previous&&<button className="quiet" type="button" ref={previousButton} aria-disabled={previousPending||toolOpen}
            onClick={()=>{if(!toolOpen)void inspectPrevious();}}>Read previous version</button>}
          {previousPending&&<p role="status">Checking the linked version…</p>}
          {previousNotice&&<p role="status">{previousNotice}</p>}
          {previous&&<div className="saved-case-review__previous" aria-labelledby={id+'-previous'}>
            <h5 id={id+'-previous'} ref={previousHeading} tabIndex={-1}>Earlier wording from the same source</h5>
            <p className="saved-case-review__source">{previous.caption} · Whole source</p>
            <pre tabIndex={0}>{previous.quote}</pre>
            <EvidenceCitationDetails reference={previous.reference} label="Earlier exact citation" />
            <button type="button" className="quiet" onClick={()=>{previousReturn.current=true;setPrevious(undefined);}}>Hide earlier wording</button>
          </div>}
        </article>
      </div>
      {!readOnlyRoute&&baselineOpen && preview.saved.outcome?.trim() && basis.receipt ? <BaselineReviewContexts basis={{product:basis.product,draft:basis.draft,revision:basis.revision,receipt:basis.receipt,
          saved:preview.saved,evidence:{...preview.locator,sourceId:preview.sourceId,caption:preview.caption,quote:preview.quote}}}
          onClose={closeBaseline} busy={baselineBusy} onBusy={setBaselineBusy} />
      : !readOnlyRoute&&openedProposal ? (openMatch?.result.state==='draft-review-required'
        ? <PendingOutcomeComparison name={preview.saved.name} result={openMatch.result} saving={openMatch.saving} onClose={closeProposal}
          onUseInDraft={useProposal?choice=>useProposal(openMatch.scope,choice):undefined}/>
        : <PendingOutcomeComparison name={preview.saved.name} result={openMatch?.result??{state:'unavailable'}} onClose={closeProposal}/>)
      : diffOpen && basis.receipt ? <ApprovedProductDiff readOnlyRoute={readOnlyRoute} onUsePastedOutcome={readOnlyRoute?undefined:onUsePastedOutcome} name={preview.saved.name}
        citation={{reference:preview.locator.reference,start_line:preview.locator.startLine??null,end_line:preview.locator.endLine??null}} scope={{product:basis.product,draft:basis.draft,revision:basis.revision,
        receipt:basis.receipt,case_id:preview.saved.id}} onClose={()=>{diffReturn.current=true;setDiffOpen(false);}}/>
      : !readOnlyRoute&&historyOpen ? <BaselineHistory product={basis.product} caseId={preview.saved.id}
        onClose={()=>{historyReturn.current=true;setHistoryOpen(false);}}/>
      : !readOnlyRoute&&buildOpen ? <ReviewBuildExpectations scope={{product:basis.product,case_id:preview.saved.id}}
        onClose={()=>{buildReturn.current=true;setBuildOpen(false);}}/>
      : checkOpen ? <DraftVerificationCheck savedCase={preview.saved} revision={basis.revision} locator={preview.locator}
        recheck={signal=>recheckReviewed(signal,'check')} onClose={()=>{checkReturn.current=true;setCheckOpen(false);}} /> :
       artifactOpen ? <SavedCaseArtifact context={{product:basis.product,draft:basis.draft,revision:basis.revision,
          saved:preview.saved,locator:preview.locator,caption:preview.caption,quote:preview.quote}}
          recheck={signal=>recheckReviewed(signal,'brief')} onClose={()=>{artifactReturn.current=true;setArtifactOpen(false);}} /> :
        <div className="saved-case-review__actions">
          {matched&&<button type="button" className="quiet" ref={proposalButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setOpenedProposal(matched.result);}}>Review proposed outcome</button>}
          <button type="button" className="quiet" ref={diffButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setDiffOpen(true);}}>Compare with approved baseline</button>
          {!readOnlyRoute&&<button type="button" className="quiet" ref={historyButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setHistoryOpen(true);}}>Approval history</button>}
          {!readOnlyRoute&&<button type="button" className="quiet" ref={buildButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setBuildOpen(true);}}>Review build expectations</button>}
          {!readOnlyRoute&&!!(preview.saved.name.trim() && preview.saved.condition.trim() && preview.saved.outcome?.trim())&&
            <button type="button" className="quiet" ref={baselineButton} disabled={previousPending}
              onClick={()=>{setPrevious(undefined);setPreviousNotice('');setBaselineOpen(true);}}>Prepare a baseline</button>}
          <button type="button" className="quiet" ref={checkButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setCheckOpen(true);}}>Draft a verification check</button>
          <button type="button" className="quiet" ref={artifactButton} disabled={previousPending}
            onClick={()=>{setPrevious(undefined);setPreviousNotice('');setArtifactOpen(true);}}>Preview a brief</button>
        </div>}
    </section>}
    {reloadError&&<p role="alert">{reloadError}</p>}
    {reloading&&<p role="status">Loading the saved draft…</p>}
    <div className="saved-case-review__actions">
      {stale&&!readOnlyRoute&&<button type="button" aria-disabled={reloading} onClick={()=>void reload()}>Load latest saved draft</button>}
      {preview&&<button type="button" className="quiet" disabled={previousPending||toolOpen} onClick={()=>{inputReturn.current=true;clear();}}>{lockedCaseId?'Choose another citation':'Choose another case or citation'}</button>}
      <button type="button" className="quiet" disabled={baselineBusy||openMatch?.saving} onClick={close}>{readOnlyRoute?'Return to previous view':'Return to draft'}</button>
    </div>
  </section>;
}
