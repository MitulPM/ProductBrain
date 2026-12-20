import { EvidenceCitationDetails } from './evidence-citation-details';
import { evidenceCaption } from './evidence-library-model';
import React, { useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { EvidenceLocator } from './evidence-library';

export type SearchableAttachment = {reference:string; source_id:string; caption:string; prior?:string|null};
type Hit = {reference:string; source_id:string; start_line:number; end_line:number};
type Matched = {state:'matches'; hits:Hit[]; truncated:boolean};
type SearchResult = Matched | {state:'invalid'|'unavailable'};
type Props = {
  product:string; sources:readonly SearchableAttachment[]; readerPinned:boolean;
  openExact:(hit:EvidenceLocator, sourceId:string, opener:HTMLElement)=>void;
};

const maxSources=6;
const maxHits=12;

function decode(input:unknown, selected:readonly SearchableAttachment[]):SearchResult {
  if (!input || typeof input!=='object') return {state:'unavailable'};
  const result=input as Partial<Matched> & {state?:string};
  if (result.state!=='matches') return {state:(input as {state?:string}).state==='invalid'?'invalid':'unavailable'};
  if (!Array.isArray(result.hits) || result.hits.length>maxHits || typeof result.truncated!=='boolean' ||
      (result.truncated&&result.hits.length!==maxHits)) return {state:'unavailable'};
  const scope=new Map(selected.map(source=>[source.reference,source.source_id]));
  const seen=new Set<string>();
  for(const row of result.hits) {
    if(!row||typeof row.reference!=='string'||typeof row.source_id!=='string'||
        scope.get(row.reference)!==row.source_id||!Number.isSafeInteger(row.start_line)||
        row.start_line<1||row.start_line>20000||row.start_line!==row.end_line) return {state:'unavailable'};
    const key=JSON.stringify([row.reference,row.start_line]);
    if(seen.has(key))return {state:'unavailable'};
    seen.add(key);
  }
  return {state:'matches',hits:result.hits,truncated:result.truncated};
}

export function EvidenceAttachmentSearch({product,sources,readerPinned,openExact}:Props) {
  const [query,setQuery]=useState('');
  const [selections,setSelections]=useState<string[]>([]);
  const [result,setResult]=useState<SearchResult>();
  const [loading,setLoading]=useState(false);
  const searchEpoch=useRef(0);
  const pending=useRef(false);
  useLayoutEffect(()=>()=>{searchEpoch.current++;pending.current=false;},[]);

  function resetResults(){
    searchEpoch.current++;
    pending.current=false;
    setLoading(false);
    setResult(undefined);
  }

  async function search() {
    const value=query.trim();
    if(!value||!selections.length||pending.current||selections.length>maxSources) return;
    const scope=selections.map(id=>sources.find(source=>source.reference===id));
    if(!scope.every((source):source is SearchableAttachment=>Boolean(source))) return;
    const epoch=++searchEpoch.current;
    pending.current=true;
    setResult(undefined);
    setLoading(true);
    try {
      const answer=await invoke('edit_draft',{operation:'search_evidence_attachments',value:{
        product,query:value,selections:scope.map(({reference,source_id})=>({reference,source_id})),
      }});
      if(epoch===searchEpoch.current)setResult(decode(answer,scope));
    } catch { if(epoch===searchEpoch.current)setResult({state:'unavailable'}); }
    finally {
      if(epoch===searchEpoch.current){pending.current=false;setLoading(false);}
    }
  }

  function revisionLabel(source:SearchableAttachment) {
    const caption=evidenceCaption(source.caption,source.reference);
    const same=sources.filter(item=>evidenceCaption(item.caption,item.reference)===caption);
    if(same.length<=1)return caption;
    if(same.length===2) {
      const other=same.find(item=>item.reference!==source.reference);
      if(source.prior===other?.reference)return caption+' · corrected';
      if(other?.prior===source.reference)return caption+' · earlier';
    }
    return caption+' · entry '+(same.findIndex(item=>item.reference===source.reference)+1);
  }
  return <details className="evidence-attachment-search" onToggle={event=>{
    if(!event.currentTarget.open){resetResults();setQuery('');setSelections([]);}
  }}>
    <summary>Find wording in selected sources</summary>
    <form onSubmit={event=>{event.preventDefault();void search();}}>
      <label>Words to find<input value={query} maxLength={192}
        onChange={event=>{resetResults();setQuery(event.target.value);}} /></label>
      <fieldset>
        <legend>Revisions to search (up to six)</legend>
        {sources.map(source=>{
          const checked=selections.includes(source.reference);
          return <div key={source.reference}><label>
            <input type="checkbox" checked={checked} disabled={!checked&&selections.length===maxSources}
              onChange={()=>{resetResults();setSelections(checked?selections.filter(item=>item!==source.reference):[...selections,source.reference]);}} />
            <span>{revisionLabel(source)}</span>
          </label><EvidenceCitationDetails reference={source.reference} /></div>;
        })}
      </fieldset>
      <button type="submit" aria-disabled={loading||!selections.length||!query.trim()}>Find matching lines</button>
    </form>
    <p role="status">{loading?'Searching selected revisions…':result?.state==='matches'?
      (result.hits.length? (result.truncated?'Showing the first 12 matching lines. Narrow your search.':
        (result.hits.length===1?'One matching line.':result.hits.length+' matching lines.')):'No matching lines in these revisions.'):null}</p>
    {result?.state==='invalid'&&<p role="alert">Search couldn’t use those terms. Try up to 12 words.</p>}
    {result?.state==='unavailable'&&<p role="alert">The selected revisions couldn’t be checked. No other sources were searched.</p>}
    {result?.state==='matches'&&result.hits.length>0&&<ul className="evidence-library__rows">{result.hits.map(hit=>{
      const source=sources.find(item=>item.reference===hit.reference)!;
      return <li key={JSON.stringify([hit.reference,hit.start_line])}>
        <button type="button" className="quiet" disabled={readerPinned} onClick={event=>openExact({
          reference:hit.reference,startLine:hit.start_line,endLine:hit.end_line,
        },hit.source_id,event.currentTarget)}>{revisionLabel(source)} · line {hit.start_line}</button>
        <EvidenceCitationDetails reference={hit.reference} />
      </li>;
    })}</ul>}
  </details>;
}
