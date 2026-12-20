import React, { useId, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { readExactEvidence } from './evidence';
import type { PinnedEvidence } from './read-first-canvas-model';
import type { EvidenceLocator } from './evidence-library';
import './saved-case-review.css';

type SavedCase = { id: string; name: string; condition: string; outcome: string | null };
export type SavedCaseReviewBasis = {
  product: string; draft: string; revision: number; receipt: string | null;
  body: { cases: SavedCase[]; title: string };
};
type Preview = { saved: SavedCase; locator: EvidenceLocator; caption: string; quote: string };

function locatorInput(reference:string, first:string, last:string):EvidenceLocator | undefined {
  const exact=reference.trim();
  if (!/^[a-f0-9]{32}#text$/.test(exact)) return;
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
        current.receipt!==expected.receipt || current.title!==expected.body.title) return 'stale';
    const row=current.case;
    if (row?.id!==selected.id || row.name!==selected.name || row.condition!==selected.condition ||
        row.outcome!==selected.outcome) return 'stale';
    return row;
  } catch { return 'unavailable'; }
}

export function SavedCaseReview({basis,transferred,onClose}:{basis:SavedCaseReviewBasis;transferred?:PinnedEvidence;onClose:()=>void}) {
  const id=useId();
  const heading=useRef<HTMLHeadingElement>(null), previewHeading=useRef<HTMLHeadingElement>(null);
  const error=useRef<HTMLParagraphElement>(null), selector=useRef<HTMLSelectElement>(null);
  const inputReturn=useRef(false);
  const request=useRef(0);
  const [selected,setSelected]=useState('');
  const [citation,setCitation]=useState(transferred?.reference??'');
  const [start,setStart]=useState(transferred?.start?.toString()??'');
  const [end,setEnd]=useState(transferred?.end?.toString()??'');
  const [sourceId,setSourceId]=useState(transferred?.sourceId);
  const [message,setMessage]=useState('');
  const [pending,setPending]=useState(false);
  const [preview,setPreview]=useState<Preview>();
  useLayoutEffect(()=>{heading.current?.focus();return ()=>{request.current++;};},[]);
  useLayoutEffect(()=>{
    if(preview)previewHeading.current?.focus();
    else if(message)error.current?.focus();
    else if(inputReturn.current){inputReturn.current=false;selector.current?.focus();}
  },[preview,message]);

  function clear() {setPreview(undefined);setMessage('');}
  function close() {request.current++;onClose();}
  async function review() {
    const row=basis.body.cases.find(item=>item.id===selected);
    const locator=locatorInput(citation,start,end);
    if (pending || !row || !basis.receipt || basis.revision<1) return;
    clear();
    if (!locator){setMessage('Use an exact #text citation. Enter both line numbers or leave both blank.');return;}
    const operation=++request.current;
    setPending(true);
    const fail=(reason:'unavailable'|'stale')=>setMessage(reason==='stale'
      ?'The saved draft changed. Reopen ProductBrain to load the current draft before reviewing again.'
      :'The workspace couldn’t read this saved revision. Close the review and try again.');
    try {
      const before=await sameSavedCase(basis,row);
      if (operation!==request.current) return;
      if (typeof before==='string'){fail(before);return;}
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
      if (typeof after==='string'){fail(after);return;}
      setPreview({saved:after,locator,caption:passage.exact.source.caption,quote:passage.exact.exact});
    } finally {if(operation===request.current)setPending(false);}
  }

  return <section aria-labelledby={id} className="saved-case-review"
    onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();close();}}}>
    <header className="draft-heading">
      <h2 ref={heading} tabIndex={-1} id={id}>Review saved case</h2>
      <span>Unapproved draft · Revision {basis.revision}</span>
    </header>
    {!preview&&<p>Choose a case and citation to compare.</p>}
    {!preview&&<form onSubmit={event=>{event.preventDefault();void review();}}>
      <fieldset disabled={pending}>
        <legend>Case and evidence</legend>
        <label>Saved case<select ref={selector} value={selected} onChange={event=>{clear();setSelected(event.target.value);}}>
          <option value="" disabled>Choose a case</option>
          {basis.body.cases.map((row,index)=><option key={row.id} value={row.id}>{row.name ? (basis.body.cases.some(other=>other.id!==row.id&&other.name===row.name) ? `${row.name} · Case ${index+1}` : row.name) : `Case ${index+1}`}</option>)}
        </select></label>
        <label>Exact citation<input maxLength={37} value={citation}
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
    {pending&&<p role="status">Checking the saved revision and citation…</p>}
    {message&&<p tabIndex={-1} ref={error} role="alert">{message}</p>}
    {preview&&<section aria-labelledby={id+'-preview'}>
      <h3 tabIndex={-1} ref={previewHeading} id={id+'-preview'}>{preview.saved.name||'Unnamed case'}</h3>
      <div className="saved-case-review__comparison">
        <div>
          <h4>What the draft says</h4>
          <dl>
            <dt>Saved condition</dt><dd>{preview.saved.condition.trim() ? preview.saved.condition : 'Not recorded'}</dd>
            <dt>Saved expected outcome</dt><dd>{preview.saved.outcome?.trim() ? preview.saved.outcome : 'Not recorded'}</dd>
          </dl>
        </div>
        <article className="passage" aria-label="Exact cited wording">
          <h4>What the source says</h4>
          <p className="saved-case-review__source">{preview.caption}
            {preview.locator.startLine!==undefined ? ` · Lines ${preview.locator.startLine}–${preview.locator.endLine}` : ' · Whole source'}</p>
          <p className="saved-case-review__reference"><code>{preview.locator.reference}</code></p>
          <pre tabIndex={0}>{preview.quote}</pre>
        </article>
      </div>
      <p>Protections and build evidence were not checked.</p>
    </section>}
    <div className="saved-case-review__actions">
      {preview&&<button type="button" className="quiet" onClick={()=>{inputReturn.current=true;clear();}}>Choose another case or citation</button>}
      <button type="button" className="quiet" onClick={close}>Return to draft</button>
    </div>
  </section>;
}
