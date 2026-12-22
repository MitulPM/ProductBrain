import React, { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { EvidenceLibrary, type EvidenceLibraryProps, type EvidenceLocator, type EvidenceSnapshot } from './evidence-library';
import { locatorKey } from './evidence-library-model';
import type { PinnedEvidence } from './read-first-canvas-model';
import { EvidenceAttachmentSearch, type SearchableAttachment } from './evidence-attachment-search';
import { EvidenceReader, readExactEvidence, type OpenedEvidence } from './evidence';
import {EvidenceLineage} from './evidence-lineage';

type Props = {
  product: string; onReturn: () => void; callerLabel: string; citation?: EvidenceLocator; expectedSource?: string; visible?:boolean;
  onCompareSavedCase?: (locator:PinnedEvidence)=>void; compareUnavailable?: string;
};

const limit = 32;

type Retained={rows:OpenedEvidence[];partial:boolean};
export async function listRetained(product:string):Promise<Retained|undefined>{
  try {
    const reply=await invoke<{state:string;product?:string;rows?:OpenedEvidence[];partial?:boolean}>('edit_draft',{
      operation:'list_retained_sources',value:{product},
    });
    if(reply.state!=='retained_sources'||reply.product!==product||typeof reply.partial!=='boolean'
      ||!Array.isArray(reply.rows)||reply.rows.length>20||!reply.rows.every(row=>
        /^[0-9a-f]{32}#text$/.test(row.reference)&&/^[0-9a-f]{32}$/.test(row.source_id)
        &&typeof row.caption==='string'&&row.caption.length<=512))return;
    return {rows:reply.rows,partial:reply.partial};
  } catch {return;}
}

type Cursor={rowid:number;reference:string};
type PagedRetained=Retained&{next:Cursor|null;checkedAt:string;checkedByReference:Record<string,string>};
async function listRetainedPage(product:string,cursor:Cursor|null):Promise<PagedRetained|undefined>{
  try{
    const reply=await invoke<{state:string;product?:string;rows?:OpenedEvidence[];next?:Cursor|null;checked_at?:string}>('edit_draft',{
      operation:'list_retained_sources',value:{product,cursor},
    });
    if(reply.state!=='retained_sources_page'||reply.product!==product||!Array.isArray(reply.rows)||reply.rows.length>20||
      (cursor!==null&&!reply.rows.length)||typeof reply.checked_at!=='string'||!Number.isFinite(Date.parse(reply.checked_at))||
      !reply.rows.every(row=>/^[0-9a-f]{32}#text$/.test(row.reference)&&/^[0-9a-f]{32}$/.test(row.source_id)&&
        typeof row.caption==='string'&&row.caption.length<=512)||
      new Set(reply.rows.map(row=>row.reference)).size!==reply.rows.length)return;
    const next=reply.next;
    if(next!==null&&(!next||!Number.isSafeInteger(next.rowid)||next.rowid<=0||reply.rows.length!==20||
        next.reference!==reply.rows.at(-1)?.reference||(cursor!==null&&next.rowid>=cursor.rowid)))return;
    return {rows:reply.rows,next,partial:next!==null,checkedAt:reply.checked_at,
      checkedByReference:Object.fromEntries(reply.rows.map(row=>[row.reference,reply.checked_at!]))};
  }catch{return;}
}

// Retained discovery sources and this visit's explicit links, never a filesystem search.
export function WorkspaceEvidence(props: Props) {
  return <OwnerEvidence key={JSON.stringify([props.product,props.expectedSource ?? null,props.citation ?? null])} {...props} />;
}

function OwnerEvidence({ product, onReturn, callerLabel, citation, expectedSource, visible=true, onCompareSavedCase, compareUnavailable }: Props) {
  const [visit, setVisit] = useState<OpenedEvidence[]>([]);
  const [retained,setRetained]=useState<PagedRetained>();
  const [pageStatus,setPageStatus]=useState<'idle'|'pending'|'unavailable'>('idle');
  const [pageReturn,setPageReturn]=useState(0);
  const pageButton=useRef<HTMLButtonElement>(null);
  const [retainedUnavailable,setRetainedUnavailable]=useState(false);
  const [lastChecked,setLastChecked]=useState<string>();
  const known = useRef(new Map<string, OpenedEvidence>());
  const retainedEpoch = useRef(0);
  const retainedRead = useRef(0);
  const pagePending = useRef<number|null>(null);
  useLayoutEffect(()=>{
    const epoch=++retainedEpoch.current;
    pagePending.current=null;
    setRetained(undefined);setRetainedUnavailable(false);setLastChecked(undefined);setPageStatus('idle');
    if(!visible||citation)return;
    const request=++retainedRead.current;
    let active=true;
    void listRetainedPage(product,null).then(result=>{
      if(active&&epoch===retainedEpoch.current&&request===retainedRead.current){setRetained(result);setRetainedUnavailable(!result);setLastChecked(result?.checkedAt);}
    });
    return ()=>{active=false;};
  },[product,visible,citation]);
  const register = useCallback((source: OpenedEvidence) => {
    const key = locatorKey(source);
    const current = known.current.get(key);
    if (current?.caption === source.caption && current.source_id === source.source_id && current.prior === source.prior) return;
    known.current.delete(key);
    known.current.set(key, source);
    if (known.current.size > limit) {
      const oldest = known.current.keys().next();
      if (!oldest.done) known.current.delete(oldest.value);
    }
    setVisit([...known.current.values()]);
  }, []);

  async function loadMore(){
    if(!visible||!retained?.next||pagePending.current!==null||retained.rows.length>=100)return;
    const base=retained,epoch=retainedEpoch.current,request=++retainedRead.current;
    pagePending.current=request;setPageStatus('pending');
    const next=await listRetainedPage(product,base.next);
    if(pagePending.current===request)pagePending.current=null;
    if(epoch!==retainedEpoch.current||request!==retainedRead.current)return;
    if(!next||next.rows.some(row=>base.rows.some(prior=>prior.reference===row.reference))){
      setPageStatus('unavailable');return;
    }
    // The terminal control disappears after a successful continuation.
    // Do not leave keyboard focus on a detached WebKit accessible; return
    // to the listing heading only if the owner stayed on that control.
    if((!next.next||base.rows.length+next.rows.length>=100)&&document.activeElement===pageButton.current)
      setPageReturn(value=>value+1);
    setRetained({rows:[...base.rows,...next.rows],next:next.next,partial:next.partial,
      checkedAt:base.checkedAt,checkedByReference:{...base.checkedByReference,...next.checkedByReference}});
    setPageStatus('idle');
  }

  const refresh: NonNullable<EvidenceLibraryProps['refresh']> = async signal => {
    const epoch=retainedEpoch.current,request=++retainedRead.current;
    const obsolete=()=>signal.aborted||epoch!==retainedEpoch.current||request!==retainedRead.current;
    pagePending.current=null;setPageStatus('idle');
    const verified: OpenedEvidence[] = [];
    let interrupted = false;
    for (const source of [...known.current.values()]) {
      if (obsolete()) return { status:'unavailable' };
      const result = await readExactEvidence({ reference: source.reference, startLine:source.startLine, endLine:source.endLine }, source.source_id);
      if (obsolete()) return { status:'unavailable' };
      // A specific owner response outranks a transient connection failure from
      // another source. Only a completely verified list may replace the snapshot.
      if (result.state === 'unavailable') { interrupted = true; continue; }
      if (result.state !== 'passage') return { status:'inaccessible' };
      const {reference, source_id, caption, prior} = result.exact.source;
      verified.push({...source,reference,source_id,caption,prior});
    }
    const selected=await listRetainedPage(product,null);
    if(obsolete())return {status:'unavailable'};
    if (interrupted||!selected){setRetained(undefined);setRetainedUnavailable(true);return { status:'unavailable' };}
    const checked=selected.checkedAt;
    for(const item of verified)known.current.set(locatorKey(item),item);
    setVisit([...known.current.values()]);setLastChecked(checked);
    setRetained(selected);setRetainedUnavailable(false);
    return { status:'ready', snapshot:toSnapshot([...known.current.values()], selected.rows, checked,selected.checkedByReference) };
  };
  // A range opened in a reader does not create another searchable revision.
  // Keep the registry at exactly the same per-visit boundary as the library.
  const unique=new Map<string,SearchableAttachment>();
  for(const {reference,source_id,caption,prior} of [...(retained?.rows??[]),...visit])
    unique.set(reference,{reference,source_id,caption,prior});
  const sources=[...unique.values()].sort((a,b)=>a.reference.localeCompare(b.reference));
  const snapshot=useMemo(()=>toSnapshot(visit,retained?.rows??[],lastChecked,retained?.checkedByReference),[visit,retained,lastChecked]);
  return <EvidenceLibrary authorityKey={product} visible={visible} snapshot={retained||visit.length?snapshot:undefined}
    scopeLabel={retainedUnavailable?'Kept sources couldn’t be checked.':!retained?'Checking kept sources…':retained.partial?
      'Showing part of the kept evidence, plus sources opened during this visit.':
      'Sources kept from discovery and sources opened during this visit.'}
    moreSources={Boolean(retained?.next)} pageReturn={pageReturn}
    pagination={retained?.next&&<section aria-label="Kept source pages">
      {retained.rows.length>=100?<p>Showing the first 100 kept sources. Refresh or open an exact citation to inspect more.</p>:<>
        <button type="button" className="quiet" ref={pageButton} aria-disabled={pageStatus==='pending'} onClick={()=>void loadMore()}>{pageStatus==='unavailable'?'Retry next kept source page':'Load more kept sources'}</button>
        {pageStatus==='pending'&&<p role="status">Checking next kept source page…</p>}
        {pageStatus==='unavailable'&&<p role="status">The next kept source page could not be checked. Previous results retain their original check times; no new results were verified.</p>}
      </>}
    </section>}
    librarySupplement={visible&&!citation?<EvidenceLineage product={product}/>:undefined}
    refresh={!citation ? refresh : undefined} initialCitation={citation} callerLabel={callerLabel} onReturn={onReturn}
    renderAttachmentSearch={visible&&!citation&&sources.length>0?props=><EvidenceAttachmentSearch
      key={JSON.stringify([product,sources])} product={product} sources={sources} {...props} />:undefined}
    renderReader={({ citation: target, boundSource, correction, onClose, returnLabel, refreshing }) => <EvidenceReader
      citation={target} correction={correction}
      expectedSource={expectedSource ?? boundSource ?? (target ?
        known.current.get(locatorKey(target))?.source_id??retained?.rows.find(row=>row.reference===target.reference)?.source_id : undefined)}
      onCompareSavedCase={refreshing ? undefined : onCompareSavedCase} compareUnavailable={compareUnavailable}
      readOnly={Boolean(citation || boundSource)} onOpened={register} onClose={onClose} returnLabel={returnLabel} />} />

}

function toSnapshot(sources: readonly OpenedEvidence[], retained:readonly OpenedEvidence[], lastChecked?: string, checkedByReference:Record<string,string>={}): EvidenceSnapshot {
  const retainedIds=new Set(retained.map(item=>item.reference));
  const rows=new Map([...retained,...[...sources].reverse()].map(source=>[locatorKey(source),source]));
  return {lastChecked, rows: [...rows.values()].map(source => ({
    reference:source.reference, startLine:source.startLine, endLine:source.endLine, title:source.caption,
    source:retainedIds.has(source.reference)?'Kept from discovery':'Local attachment', corrects:source.prior ?? undefined,
    checkedAt:checkedByReference[source.reference],
  }))};
}
