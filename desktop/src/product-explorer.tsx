import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { functionalUpdate, useReactTable } from '@tanstack/react-table';
import { ProductCorrection } from './product-explorer-correction';
import { productTableOptions, readProductSort, readProductFilters, controlledProductSort, controlledProductFilters } from './product-explorer-table';
import { invoke } from '@tauri-apps/api/core';
import { createProductIndex, emptyFilters, perspectives, productSummary, rowsFromDimensions } from './product-explorer-index';
import type { Dimensions, Filters, IndexedRow, ProductRecord, Proof, Sort } from './product-explorer-index';
import './product-explorer.css';
import type {SavedDecisionSnapshot} from './saved-decision-route';
import {savedDecisionRoute,type WorkspaceRoute} from './workspace-navigation';
import { FeatureDetail } from './feature-detail';
import { exactScopedFeature, fromScopedOverview } from './feature-detail-model';

type Overview = { state: 'overview'; scope: string; request: string; product: string; dimensions: Dimensions };
type Candidate = Omit<Overview, 'request' | 'state'> & { revision?: string };
type SourceReply = { state:'passage'; passage:{ reference:string; caption:string; bytes:string } } | { state:string };
type Props = {
  scope?: string;
  expectedProduct?: string;
  load?: (scope: string) => Promise<Candidate>;
  onClose: () => void;
  onSource?: (record: ProductRecord, proof: Proof) => void;
  useNativeList?: boolean;
  initialFilters?: Partial<Filters>;
  initialFeature?: { id:string; revision?:string };
  useFeatureView?: boolean;
  visible?: boolean;
  returning?: boolean;
  loadSavedCases?:()=>Promise<SavedDecisionSnapshot|undefined>;
  openSavedCase?:(route:WorkspaceRoute)=>boolean;
};
const basisLabels = { observed:'Observed', intended:'Approved intent', implemented:'Implemented', verified:'Verified', measured:'Measured' };
const proofStates: Record<string,string> = { stale:'Out of date', conflicting:'Conflicting', inapplicable:'Not applicable' };
const noRows: IndexedRow[] = [];
const sortOptions: [Sort,string][] = [['name-a-z','Name A–Z'],['name-z-a','Name Z–A'],['type','Type, then name']];
const kind = (value: string) => value.replaceAll('_', ' ');
function candidateKey(value: Candidate) {
  // Older overview API has no snapshot revision. A complete, bounded
  // response is committed as one immutable adapter snapshot, never mixed.
  return value.revision || JSON.stringify(value.dimensions);
}
async function loadOverview(scope: string): Promise<Candidate> {
  const request = crypto.randomUUID().replaceAll('-', '');
  const reply = await invoke<Overview | { state: 'unavailable' }>('edit_draft', {
    operation: 'read_overview', value: { scope, request },
  });
  if (reply.state !== 'overview' || reply.scope !== scope || reply.request !== request) throw new Error('Product overview unavailable');
  return reply;
}

export function ProductExplorer(props: Props) {
  return <ProductWorkspace key={JSON.stringify([props.scope ?? 'current', props.expectedProduct ?? null, props.initialFeature?.id, props.initialFeature?.revision])} {...props} />;
}

function ProductWorkspace({
  scope = 'current', expectedProduct, load = loadOverview, onClose, onSource, useNativeList = false, initialFilters, initialFeature, useFeatureView = true, visible = true, returning=false, loadSavedCases,openSavedCase,
}: Props) {
  const [savedCases,setSavedCases]=useState<SavedDecisionSnapshot>();
  const [checkingCases,setCheckingCases]=useState(false);
  const savedButtons=useRef(new Map<string,HTMLButtonElement>());
  const casesPending=useRef(false);
  const savedReturn=useRef<{caseId:string;revision:number}|undefined>(undefined);
  const [snapshot, setSnapshot] = useState<Candidate | null>(null);
  const [waiting, setWaiting] = useState<Candidate | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState(initialFilters || useNativeList ? 'index' : 'overview');
  const [draftFilters, setDraftFilters] = useState<Filters>({...emptyFilters, ...initialFilters});
  const [filters, setFilters] = useState<Filters>({...emptyFilters, ...initialFilters});
  const [sort, setSort] = useState<Sort>('name-a-z');
  const [pages, setPages] = useState<(string | null)[]>([null]);
  const [selected, setSelected] = useState<ProductRecord | null>(null);
  const [legacyFeature, setLegacyFeature] = useState(false);
  const [last, setLast] = useState<string | null>(null);
  const [sourcePanel, setSourcePanel] = useState<{ref:string; text?:string; caption?:string; missing?:boolean} | null>(null);
  const sourceHeading = useRef<HTMLHeadingElement>(null);
  const sourceReturn = useRef<HTMLButtonElement>(null);
  const sourceTicket = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const results = useRef<HTMLDivElement>(null);
  const origin = useRef<HTMLButtonElement | null>(null);
  const browse = useRef<HTMLButtonElement>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const focusTitle = () => requestAnimationFrame(() => heading.current?.focus());

  useEffect(() => {
    mounted.current = true;
    let active = true;
    load(scope).then(value => {
      if (!active) return;
      if (value.scope !== scope || (expectedProduct && value.product !== expectedProduct)) {
        setSnapshot(null); setUnavailable(true); return;
      }
      setSnapshot(value); setUnavailable(false);
      if (initialFeature) {
        setSelected(exactScopedFeature(Object.values(value.dimensions).flat(), initialFeature));
      }
    }).catch(() => { if (active) setUnavailable(true); });
    return () => { active = false; mounted.current = false; };
  }, [scope, expectedProduct, load, retry, initialFeature?.id, initialFeature?.revision]);
  useEffect(() => { if(visible&&(!returning||!savedReturn.current)) heading.current?.focus(); }, [mode, selected, visible]);
  useLayoutEffect(()=>{
    let current=true;
    if(visible&&loadSavedCases){
      casesPending.current=true;setCheckingCases(true);setSavedCases(undefined);
      void loadSavedCases().then(result=>{
        if(current){casesPending.current=false;setSavedCases(result?.product===expectedProduct?result:undefined);setCheckingCases(false);}
      }).catch(()=>{if(current){casesPending.current=false;setSavedCases(undefined);setCheckingCases(false);}});
    }
    return()=>{current=false;};
  },[visible,loadSavedCases,expectedProduct]);
  useLayoutEffect(()=>{
    if(!visible||casesPending.current||checkingCases||!savedReturn.current)return;
    const target=savedReturn.current;savedReturn.current=undefined;
    if(returning&&savedCases?.revision===target.revision){
      (savedButtons.current.get(target.caseId)??heading.current)?.focus();
    }
  },[visible,checkingCases,savedCases,returning]);
  const caseRows=(savedCases?.body.cases??[]).map((row,index)=>({row,index})).filter(({row})=>
    mode==='overview'||((!filters.type||filters.type==='decision')&&!filters.cohort&&
      (!filters.query.trim()||row.name.normalize('NFKC').toLowerCase().includes(filters.query.normalize('NFKC').trim().toLowerCase())||
        row.id===filters.query.trim()))).sort((a,b)=>{
    const order=a.row.name.localeCompare(b.row.name)||a.row.id.localeCompare(b.row.id);return sort==='name-z-a'?-order:order;
  });
  function savedCaseList(){
    if(!loadSavedCases||!openSavedCase)return null;
    return <section className="explorer-saved-cases" aria-label="Saved draft cases">
      <h3>Saved cases</h3>
      <p>Unapproved draft wording, separate from accepted product knowledge.</p>
      {checkingCases?<p role="status">Checking saved cases…</p>:!savedCases?<p>No saved revision is available.</p>:
        !caseRows.length?<p>No saved cases match these filters.</p>:
        <ul className="explorer-records">{caseRows.map(({row,index})=>{
          const route=savedDecisionRoute(savedCases.product,{kind:'decision',id:row.id,savedRevision:savedCases.revision});
          if(!route)return null;
          const duplicate=savedCases.body.cases.some(other=>other.id!==row.id&&other.name===row.name);
          const title=row.name.trim()?row.name:'Unnamed case';
          return <li key={row.id}><button type="button" className="quiet explorer-record-title"
            ref={node=>{if(node)savedButtons.current.set(row.id,node);else savedButtons.current.delete(row.id);}}
            onClick={()=>{savedReturn.current={caseId:row.id,revision:savedCases.revision};if(!openSavedCase(route))savedReturn.current=undefined;}}>
            {duplicate||!row.name.trim()?title+' · Case '+(index+1):title}</button>
            <small>Saved draft · Revision {savedCases.revision}</small></li>;
        })}</ul>}
    </section>;
  }

  const index = useMemo(() => snapshot ? createProductIndex(rowsFromDimensions(snapshot.dimensions), candidateKey(snapshot)) : null, [snapshot]);
  const summary = useMemo(() => snapshot ? productSummary(snapshot.dimensions) : [], [snapshot]);
  const page = useMemo(() => index?.read(filters, sort, pages[pages.length - 1]), [index, filters, sort, pages]);
  const activeRows = page?.state === 'page' ? page.rows : noRows;
  const sorting = controlledProductSort(sort);
  const columnFilters = controlledProductFilters(filters);
  const table = useReactTable(productTableOptions(activeRows, sorting, columnFilters, updater=>{
    const next = readProductSort(functionalUpdate(updater, sorting));
    if (next !== sort) { setSort(next); setPages([null]); setLast(null); }
  }, updater=>{
    setFilters(readProductFilters(functionalUpdate(updater, columnFilters)));
    setPages([null]); setLast(null);
  }));
  const renderedRows = useNativeList ? activeRows : table.getRowModel().rows.map(row=>row.original);
  const next = page?.state === 'page' ? page.next : null;

  function show(record: ProductRecord, trigger: HTMLButtonElement) {
    origin.current = trigger;
    setLast(record.id); setSelected(record); setLegacyFeature(false);
  }

  function back() {
    if (initialFeature) { onClose(); return; }
    setSelected(null);
    requestAnimationFrame(() => {
      const original = origin.current;
      const fallback = [...(results.current?.querySelectorAll('button') ?? [])].find(row => row.dataset.identity === last);
      (original?.isConnected ? original : fallback ?? heading.current)?.focus();
    });
  }

  async function move(to: (string | null)[]) {
    if (!snapshot || waiting || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const updated = await load(scope);
      if (!mounted.current) return;
      if (updated.scope !== scope || updated.product !== snapshot.product) {
        // Clear records on permission/scope change instead of retaining a
        // private previous product while a new grant is being resolved.
        origin.current = null; setUnavailable(true); setSnapshot(null); setPages([null]); setLast(null);
        return;
      }
      if (candidateKey(updated) !== candidateKey(snapshot)) { setWaiting(updated); return; }
      setPages(to); setLast(null);
      requestAnimationFrame(() => results.current?.focus());
    } catch {
      if (mounted.current) {
        // A failed adapter call can represent a revoked grant. Hide the old
        // snapshot rather than continuing to render previous permissions.
        origin.current = null; setUnavailable(true); setSnapshot(null); setPages([null]); setLast(null);
      }
    } finally { inFlight.current = false; if (mounted.current) setBusy(false); }
  }

  function rebase() {
    if (!waiting) return;
    setPages([null]); setSnapshot(waiting); setWaiting(null); setLast(null);
    requestAnimationFrame(() => results.current?.focus());
  }

  async function inspectSource(record: ProductRecord, proof: Proof, trigger: HTMLButtonElement) {
    if (onSource) { onSource(record, proof); return; }
    const ticket = ++sourceTicket.current;
    sourceReturn.current = trigger;
    setSourcePanel({ref:proof.ref});
    requestAnimationFrame(() => sourceHeading.current?.focus());
    try {
      const reply = await invoke<SourceReply>('edit_draft', { operation:'read_evidence',
        value:{ reference:proof.ref, start_line:null, end_line:null } });
      if (!mounted.current || sourceTicket.current !== ticket) return;
      if (reply.state === 'passage' && 'passage' in reply && reply.passage.reference === proof.ref) {
        const bytes = Uint8Array.from(atob(reply.passage.bytes), c => c.charCodeAt(0));
        const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
        setSourcePanel({ref:proof.ref, text, caption:reply.passage.caption});
        return;
      }
    } catch { /* Exact source unavailable; never substitute a different record. */ }
    if (mounted.current && sourceTicket.current === ticket) setSourcePanel({ref:proof.ref, missing:true});
  }

  function source(record: ProductRecord, proof: Proof) {
    return <button type="button" className="quiet explorer-source"
      onClick={event => void inspectSource(record, proof, event.currentTarget)}>Source: {proof.ref}</button>;
  }

  const feature = snapshot && selected && !legacyFeature && useFeatureView
    ? fromScopedOverview(selected, snapshot.product) : null;
  if (snapshot && initialFeature && !selected) return <section aria-label="Requested feature">
    <p role="status">This exact feature is unavailable. No other record was opened.</p>
    <button type="button" className="quiet" onClick={onClose}>Return to previous view</button>
  </section>;
  const correction = snapshot && selected ? <ProductCorrection
    key={JSON.stringify([snapshot.product,selected.id,selected.revision])}
    product={snapshot.product} id={selected.id} revision={selected.revision} /> : null;
  if (feature) return <div className="pb-product-explorer">
    <FeatureDetail view={feature} readExact={()=>null} prepareWhatIf={()=>{}}
      onBack={back}/>
    {correction}
    <button type="button" className="quiet" onClick={()=>setLegacyFeature(true)}>Open original product record</button>
  </div>;
  const title = selected ? selected.label : mode === 'overview' ? 'Product overview' : 'Browse product records';
  return <section className="pb-product-explorer" aria-labelledby="pb-product-title">
    <div className="explorer-heading">
      <h2 id="pb-product-title" ref={heading} tabIndex={-1}>{title}</h2>
      {!selected && !sourcePanel && mode === 'overview' && <button type="button" className="quiet" ref={browse}
        onClick={() => setMode('index')}>Browse all records</button>}
    </div>
    {unavailable ? <>
      <p role="alert">Couldn’t read this product. Try again or return to your workspace.</p>
      <button type="button" onClick={() => { setUnavailable(false); setRetry(retry + 1); focusTitle(); }}>Try again</button>
    </> : !snapshot ? <p role="status">Reading product records…</p> : null}

    {sourcePanel && <section className="explorer-proof" aria-label="Original source">
      <h3 ref={sourceHeading} tabIndex={-1}>{sourcePanel.caption ?? 'Original source'}</h3>
      <p><small>{sourcePanel.ref}</small></p>
      {sourcePanel.missing ? <p role="alert">This exact source can’t be opened here. No other revision was substituted.</p>
        : sourcePanel.text === undefined ? <p role="status">Opening the exact source…</p>
        : <pre tabIndex={0}>{sourcePanel.text}</pre>}
      <button type="button" className="quiet" onClick={() => {
        sourceTicket.current++; setSourcePanel(null);
        requestAnimationFrame(() => (sourceReturn.current?.isConnected ? sourceReturn.current : heading.current)?.focus());
      }}>Back to product record</button>
    </section>}
    {snapshot && mode === 'overview' && !selected && <div className="explorer-summary" hidden={!!sourcePanel}>
      {summary.map(({key, title, rows}) => <article key={key}>
        <h3>{title}</h3>
        {!rows.length ? <p className="explorer-unknown">Not recorded.</p> : <ul>{rows.slice(0, 3).map(({record, proof, basis}, i) => <li key={record.id + proof.ref + i}>
          <button type="button" className="quiet explorer-record-title" onClick={event => show(record, event.currentTarget)}>{record.label}</button>
          <p>{proof.text}</p>
          <small>{basisLabels[basis]}{proofStates[proof.state] ? ' · ' + proofStates[proof.state] : ''}</small>
          {source(record, proof)}
        </li>)}</ul>}
        {rows.length > 3 && <button type="button" className="quiet" onClick={() => setMode('index')}>Browse the remaining records</button>}
      </article>)}
    </div>}

    {snapshot && mode === 'overview' && !selected&&!sourcePanel&&savedCaseList()}
    {snapshot && mode === 'index' && !selected && <>
      <form className="explorer-filter" onSubmit={event => {
        event.preventDefault(); table.setColumnFilters(controlledProductFilters(draftFilters));
      }}>
        <label>Search<input aria-label="Search" value={draftFilters.query} onChange={e => setDraftFilters({...draftFilters, query:e.target.value})}
          placeholder="Name or alias" maxLength={160} /></label>
        <label>Type<select value={draftFilters.type} onChange={e => setDraftFilters({...draftFilters, type:e.target.value})}>
          <option value="">All types</option>{[...new Set([...(index?.facets.types ?? []), ...(draftFilters.type ? [draftFilters.type] : []),...(loadSavedCases?['decision']:[])])]
            .map(type => <option key={type} value={type}>{kind(type)}</option>)}
        </select></label>
        {!!(index?.facets.cohorts.length || draftFilters.cohort) && <label>Cohort<select value={draftFilters.cohort}
          onChange={e => setDraftFilters({...draftFilters, cohort:e.target.value})}>
          <option value="">All cohorts</option>{[...new Set([...(index?.facets.cohorts ?? []), ...(draftFilters.cohort ? [draftFilters.cohort] : [])])]
            .map(cohort => <option key={cohort}>{cohort}</option>)}
        </select></label>}
        <button type="submit" className="quiet" disabled={busy || !!waiting}>Apply filters</button>
        <button type="button" className="quiet" disabled={busy || !!waiting}
          onClick={() => { setDraftFilters(emptyFilters); table.setColumnFilters([]); }}>Reset filters</button>
      </form>
      <div className="explorer-toolbar">
        <label>Sort<select value={sort} onChange={e => { table.setSorting(controlledProductSort(e.target.value as Sort)); }}
          disabled={busy || !!waiting}>
          {sortOptions.map(([id, label]) => <option value={id} key={id}>{label}</option>)}
        </select></label>
        <div aria-label="Applied filters" className="explorer-chips">
          {(Object.keys(filters) as (keyof Filters)[]).filter(key => filters[key]).map(key =>
            <button type="button" className="quiet" key={key} disabled={busy || !!waiting} aria-label={`Remove ${key} filter: ${filters[key]}`}
              onClick={() => {
                setDraftFilters({...draftFilters, [key]:''}); table.setColumnFilters(controlledProductFilters({...filters, [key]:''}));
              }}>{filters[key]} ×</button>)}
        </div>
      </div>
      {waiting && <p role="alert">Product records changed. Refresh to keep your filters and sort while starting again at page one.
        <button type="button" className="quiet" onClick={rebase}>Refresh results</button></p>}
      {page?.state === 'stale' && !waiting && <p role="alert">This page is no longer available.
        <button type="button" className="quiet" onClick={() => { setPages([null]); setLast(null); }}>Return to page one with these filters</button></p>}
      {savedCaseList()}
      <div ref={results} tabIndex={-1} aria-label="Product search results" className="explorer-results">
        <p role="status">{busy ? 'Checking for changed records…' : !activeRows.length ? (loadSavedCases?'No reviewed product records match these filters.':'No records match these filters.')
          : `Page ${pages.length} · ${activeRows.length} records${next ? ' · more results available' : ''}`}</p>
        <ul className="explorer-records" data-product-renderer={useNativeList ? 'native-list' : 'tanstack-table'}>
          {renderedRows.map(({record, match}) => <li key={record.id}>
            <button type="button" data-identity={record.id} className="quiet" aria-current={last === record.id || undefined}
              disabled={busy || !!waiting} onClick={event => show(record, event.currentTarget)}>
              <strong>{record.label}</strong>
              <span>{kind(record.type)} · {record.id}{record.cohort ? ' · ' + record.cohort : ''}{match ? ' · Alias: ' + match : ''}</span>
            </button>
          </li>)}
        </ul>
      </div>
      <nav aria-label="Result pages" className="explorer-pages">
        <button type="button" className="quiet" disabled={pages.length < 2 || busy || !!waiting}
          onClick={() => void move(pages.slice(0, -1))}>Previous page</button>
        <button type="button" className="quiet" disabled={!next || busy || !!waiting}
          onClick={() => { if (next) void move([...pages, next]); }}>Next page</button>
      </nav>
      {!useNativeList && <button type="button" className="quiet" disabled={busy} onClick={() => {
        setMode('overview'); requestAnimationFrame(() => browse.current?.focus());
      }}>Back to overview</button>}
    </>}

    {snapshot && selected && <article className="explorer-detail" hidden={!!sourcePanel}>
      <p><small>{kind(selected.type)} · {selected.id} · Revision {selected.revision}</small></p>
      <dl>{perspectives.map(perspective => <div key={perspective}>
        <dt>{basisLabels[perspective]}</dt>
        <dd>{selected.perspectives[perspective].evidence.length ? selected.perspectives[perspective].evidence.map((proof, i) =>
          <div key={proof.ref + i}><p>{proof.text}</p>{proofStates[proof.state] && <small>{proofStates[proof.state]}</small>}{source(selected, proof)}</div>)
          : 'Not recorded.'}</dd>
      </div>)}</dl>
      {correction}
      <button type="button" className="quiet" onClick={back}>Back to {mode === 'overview' ? 'overview' : 'results'}</button>
    </article>}
    {!selected && !sourcePanel && <button type="button" className="quiet" disabled={busy} onClick={onClose}>Return to workspace</button>}
  </section>;
}
