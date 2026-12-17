import { SourceUpdatePlan } from "./SourceUpdatePlan";
import { useCanonical } from "./CanonicalKnowledge";
import { useEffect, useMemo, useRef, useState, type FormEvent, type MouseEvent } from 'react';
import { Link, useLocation, useNavigate, useNavigationType, useParams, useSearchParams } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef, type SortingState } from '@tanstack/react-table';
import { revisionDiff, type RevisionRow } from '../lib/revisionDiff';
import { ArrowLeft, ListFilter, Maximize2, Minimize2, Upload } from 'lucide-react';
import { api, citationHref, messageOf, type Source } from '../lib/api';
import { copyText } from '../lib/browser';
import { useMediaQuery, recorded } from '../lib/scope';
import { resourceKey, useResource } from '../lib/useResource';
import { ActionLink, Button, ChoiceSelect, FilterActions, FilterPopover, Page, Status } from '../components/ui';
import { DataTable } from '../components/DataTable';
import { InspectorFrame } from '../components/InspectorFrame';
import { Badge } from '../components/ui/badge';
import { Input } from '../components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '../components/ui/dialog';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs';
import './sources.css';

type SourceDetail = Source & { text: string };
type Scope = {q:string; type:string; origin:string; sort:string; dir:string; versions:string; view:string; page:string};
const defaults:Scope = {q:'',type:'',origin:'',sort:'recorded',dir:'',versions:'latest',view:'table',page:''};
const sourceFilters={type:'',origin:'',versions:'latest',view:'table'};
const sourceFilterLabels={type:'Type',origin:'Origin',versions:'Versions',view:'Layout'};
const sourceFilterOptions={
  origin:[['','All origins'],['synthetic','Synthetic'],['agent','Agent snapshots'],['import','Record imports']],
  versions:[['latest','Latest versions'],['all','All versions']],
  view:[['table','Table'],['cards','Cards']],
} satisfies Record<string,[string,string][]>;
function sourceType(kind:string) {
  return kind.replace(/[_-]+/g,' ').replace(/^./,letter=>letter.toUpperCase());
}
const origin = (row:Source) => row.provenance?.relative_path ? 'Agent snapshot' : 'Record import';
const rowDate = (date?:string|null) => date ? new Intl.DateTimeFormat(undefined,{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(date)) : 'Unknown';
const recordedDate = (date?:string) => date ? rowDate(date) : 'Unknown';
const pageSize = 20;
const libraryPositions = new Map<string,{scroll:number;focus:string}>();
const twoColumns = '(min-width:1280px)';

function Choice({label,value,onChange,options}:{label:string;value:string;onChange:(value:string)=>void;options:[string,string][]}) {
  return <ChoiceSelect showLabel label={label} value={value} onChange={onChange} options={options.map(([value,label])=>({value,label}))}/>;
}

type CanonicalPassage = {source_id:string;version_id:string;recorded_at:string;quote:string|null;
  lineage:{kind:string;subject:string;related:string}[];lineage_incomplete:boolean};
type CanonicalSource = {title:string|null;source_id:string;version_id:string;recorded_at:string;
  previous_version_id:string|null;text:string};
export default function Sources() {
  const [params,setParams]=useSearchParams();
  const product=params.get("product");
  const evidence=params.get("evidence")??"";
  const version=params.get("version")??"";
  const scoped=product!==null&&!!(evidence||version);
  const passage=useCanonical<CanonicalPassage>("passage",{product:product??"",evidence},scoped&&!!evidence);
  const source=useCanonical<CanonicalSource>("source",{product:product??"",version},scoped&&!!version);
  if(!scoped)return <LegacySources/>;
  return <Page title="Canonical source" actions={<ActionLink href="/sources">Back to evidence library</ActionLink>}>
    <section className="v7-reader">
      {(passage.isFetching||source.isFetching)&&<Status kind="loading">Resolving immutable source…</Status>}
      {(passage.error||source.error)&&<Status kind="error">{messageOf(passage.error??source.error)}</Status>}
      {passage.data&&<>
        <h2>{passage.data.source_id}</h2><p>Recorded {passage.data.recorded_at}</p>
        <blockquote className="whitespace-pre-wrap">{passage.data.quote}</blockquote>
        <Button onClick={()=>setParams({product,version:passage.data!.version_id})}>Open exact source revision</Button>
        {passage.data.lineage.map(row=><Button key={row.subject+row.related+row.kind} onClick={()=>setParams({
          product,evidence:row.subject===evidence?row.related:row.subject
        })}>{row.kind.replaceAll("_"," ")} · Compare cited passage</Button>)}
        {passage.data.lineage_incomplete&&<Status>Lineage results are incomplete.</Status>}
      </>}
      {source.data&&<>
        <h2>{source.data.title??source.data.source_id}</h2>
        <p>Recorded {source.data.recorded_at} · {source.data.version_id}</p>
        <SourceUpdatePlan key={source.data.version_id} product={product}
          source={source.data.source_id} version={source.data.version_id}/>
        <pre className="whitespace-pre-wrap break-words">{source.data.text}</pre>
        {source.data.previous_version_id&&<Button onClick={()=>setParams({
          product,version:source.data!.previous_version_id!
        })}>Open previous source revision</Button>}
      </>}
    </section>
  </Page>;
}
function LegacySources() {
  const route = useLocation();
  const navigate = useNavigate();
  const navigationType = useNavigationType();
  const [params,setParams] = useSearchParams();
  const {version} = useParams();
  // The workbench may mount the view directly instead of declaring a nested route.
  const sourceVersion = version ?? route.pathname.split('/')[2];
  const span = params.get('span') || 'text';
  const sourceScope = Object.fromEntries(Object.entries(defaults).map(([key,value])=>[key,params.get(key) || value])) as Scope;
  const wide = useMediaQuery(twoColumns);
  const mobile = useMediaQuery('(max-width: 767px)');
  const history = useResource<{records:Source[]}>('/api/v1/history');
  const rows = history.data?.records ?? [];
  const [expanded,setExpanded] = useState(false);
  const [filtersOpen,setFiltersOpen] = useState(false);
  const [draft,setDraft] = useState(sourceFilters);

  function change(values:Partial<Scope>,resetPage=true) {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      const updates = resetPage ? {page:'',...values} : values;
      for (const key of Object.keys(updates) as (keyof Scope)[]) {
        const value = updates[key];
        if (value && value !== defaults[key]) next.set(key,value); else next.delete(key);
      }
      return next;
    },{replace:true,preventScrollReset:true,state:route.state});
  }
  function scopedHref(row:Source) {
    const next = new URLSearchParams(params);
    next.set('span','text');
    return '/sources/'+encodeURIComponent(row.version_id)+'?'+next;
  }
  const libraryParams = new URLSearchParams(params);
  libraryParams.delete('span');
  const libraryHref = '/sources'+(libraryParams.size ? '?'+libraryParams : '');
  const originRoute = typeof route.state?.returnTo === 'string' ? route.state.returnTo : '';
  const originPath = originRoute.split('?')[0];
  const returnLabel = ({'/chat':'Return to conversation','/graph':'Return to graph','/timeline':'Return to timeline','/jobs':'Return to graph updates','/evaluation':'Return to evaluation'} as Record<string,string>)[originPath] ?? 'Back to sources';
  function openSource(event:MouseEvent<HTMLAnchorElement>,row:Source) {
    if (sourceVersion || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if(libraryPositions.size>=48) libraryPositions.delete(libraryPositions.keys().next().value!);
    libraryPositions.set(libraryHref,{scroll:window.scrollY,focus:row.version_id});
  }
  function goBack() {
    if (originRoute) navigate(-1);
    else navigate(libraryHref,{replace:true});
  }

  const latest = new Map<string,Source>();
  for (const row of rows) {
    const prior=latest.get(row.id);
    if (!prior || prior.recorded_at<=row.recorded_at) latest.set(row.id,row);
  }
  const filtered=(sourceScope.versions==='all' ? rows : [...latest.values()]).filter(row =>
    (!sourceScope.type || sourceScope.type===row.kind) &&
    (!sourceScope.origin || (sourceScope.origin==='agent' && row.provenance?.relative_path) ||
      (sourceScope.origin==='import' && !row.provenance?.relative_path) || (sourceScope.origin==='synthetic' && row.synthetic)) &&
    [row.title,row.id,row.provenance?.relative_path].join(' ').toLowerCase().includes(sourceScope.q.toLowerCase().trim()));
  const sorting:SortingState=[{id:sourceScope.sort,desc:sourceScope.dir ? sourceScope.dir==='desc' : sourceScope.sort==='recorded'}];
  const pageCount=Math.max(1,Math.ceil(filtered.length/pageSize));
  const page=Math.min(pageCount-1,Math.max(0,Number.parseInt(sourceScope.page,10)||0));
  const kinds=[...new Set(rows.map(row=>row.kind).concat(sourceScope.type ? [sourceScope.type]:[]))].sort();
  const showOrigin=new Set(filtered.map(origin)).size>1;
  const allSynthetic=filtered.length>0 && filtered.every(row=>row.synthetic);

  useEffect(()=>{
    if (sourceVersion || !history.data || (navigationType!=='POP' && !libraryPositions.has(libraryHref))) return;
    const previous=libraryPositions.get(libraryHref);
    if (!previous) return;
    libraryPositions.delete(libraryHref);
    const frame=requestAnimationFrame(()=>{
      window.scrollTo(0,previous.scroll);
      document.querySelector<HTMLAnchorElement>(`[data-source-version="${CSS.escape(previous.focus)}"]`)?.focus({preventScroll:true});
    });
    return ()=>cancelAnimationFrame(frame);
  },[sourceVersion,navigationType,libraryHref,history.data]);

  function rowLink(row:Source,selected=false) {
    return <Link to={scopedHref(row)} replace={Boolean(sourceVersion)} state={{returnTo:sourceVersion ? originRoute : libraryHref}} onClick={event=>openSource(event,row)}
      className="v7-record-link" aria-current={selected?'page':undefined} data-source-version={row.version_id}>{row.title}</Link>;
  }
  const columns:ColumnDef<Source>[]=[
    {id:'title',accessorKey:'title',header:'Source',cell:({row})=><>{rowLink(row.original)}
      {row.original.provenance?.relative_path && <small className="v7-source-path">{row.original.provenance.relative_path}</small>}
      {!allSynthetic && row.original.synthetic && <small className="v7-source-path">Synthetic</small>}</>},
    {id:'type',accessorKey:'kind',header:'Type',cell:({row})=><span className="v7-source-kind">{sourceType(row.original.kind)}</span>},
    {id:'effective',accessorFn:row=>row.date??undefined,sortUndefined:'last',header:'Effective',cell:({row})=><span className="v7-source-date">{rowDate(row.original.date)}</span>},
    {id:'recorded',accessorKey:'recorded_at',header:'Recorded',cell:({row})=><time className="v7-source-date" dateTime={row.original.recorded_at} title={recorded(row.original.recorded_at)}>{recordedDate(row.original.recorded_at)}</time>},
    ...(showOrigin ? [{id:'origin',accessorFn:origin,header:'Origin'} satisfies ColumnDef<Source>] : []),
  ];
  const alternateRows=useReactTable({data:filtered,columns,state:{sorting},getCoreRowModel:getCoreRowModel(),getSortedRowModel:getSortedRowModel(),autoResetPageIndex:false});
  const ordered=alternateRows.getSortedRowModel().rows.map(row=>row.original);


  if(sourceVersion) {
    const compact=<nav className="v7-source-rail" aria-label="Evidence library">
      <h2>Evidence library</h2>
      <Input aria-label="Search library" type="search" placeholder="Find a source" value={sourceScope.q} onChange={event=>change({q:event.target.value})}/>
      {history.loading && <Status kind="loading">Loading library…</Status>}
      {history.error && <Status kind="error">{history.error}</Status>}
      {!ordered.length && !history.loading && !history.error && <p>No matching sources.</p>}
      <ul>{ordered.slice(page*pageSize,(page+1)*pageSize).map(row=><li key={row.version_id}>
        {rowLink(row,row.version_id===sourceVersion)}<small>{sourceType(row.kind)} · {rowDate(row.date)}</small>
      </li>)}</ul>
      {pageCount>1 && <div className="v7-source-paging"><Button disabled={page===0} onClick={()=>change({page:String(page-1)},false)}>Previous</Button>
        <Button disabled={page===pageCount-1} onClick={()=>change({page:String(page+1)},false)}>Next</Button></div>}
    </nav>;
    return <div className="page v7-sources">
      <div className="v7-source-reader-tools">
        <Button variant="ghost" onClick={goBack}><ArrowLeft size={16} aria-hidden="true"/>{returnLabel}</Button>
        {wide && <Button variant="ghost" onClick={()=>setExpanded(!expanded)}>{expanded?<Minimize2 size={16}/>:<Maximize2 size={16}/>}
          {expanded ? 'Show library':'Expand reader'}</Button>}
      </div>
      <InspectorFrame main={<Reader key={sourceVersion+':'+span} version={sourceVersion} span={span} rows={rows} href={scopedHref}/>}
        detail={wide&&!expanded ? compact : undefined} mode="docked" detailFirst title="Evidence library" onClose={()=>setExpanded(true)}/>
    </div>;
  }

  const options={...sourceFilterOptions,type:[['','All types'] as [string,string],...kinds.map(kind=>[kind,sourceType(kind)] as [string,string])]};
  const filterKeys=(Object.keys(sourceFilters) as (keyof typeof sourceFilters)[]);
  const activeFilters=filterKeys.filter(key=>sourceScope[key]!==sourceFilters[key]);
  function resetFilters() {
    change({...sourceFilters,q:''});
    setFiltersOpen(false);
  }
  return <Page title="Sources" actions={<ImportRecords onChange={()=>change({page:''},false)}/>}>
    <div className="v7-source-toolbar">
      <label className="field v7-source-search">Search sources<Input type="search" placeholder="Title, source ID or path" value={sourceScope.q}
        onChange={event=>change({q:event.target.value})}/></label>
      <Choice label="Sort by" value={sourceScope.sort} onChange={sort=>change({sort,dir:''})}
        options={showOrigin || sourceScope.sort==='origin' ? [['recorded','Recorded'],['title','Title'],['effective','Effective'],['type','Type'],['origin','Origin']] : [['recorded','Recorded'],['title','Title'],['effective','Effective'],['type','Type']]}/>
      <FilterPopover label="Source filters" open={filtersOpen} onOpenChange={open=>{
        if(open) setDraft({type:sourceScope.type,origin:sourceScope.origin,versions:sourceScope.versions,view:sourceScope.view});
        setFiltersOpen(open);
      }} trigger={<Button variant="ghost"><ListFilter size={16} aria-hidden="true"/> Filters{activeFilters.length ? ` (${activeFilters.length})` : ''}</Button>}>
        <form onSubmit={event=>{
          event.preventDefault();
          if(filterKeys.some(key=>draft[key]!==sourceScope[key])) change(draft);
          setFiltersOpen(false);
        }}>
          {filterKeys.map(key=><Choice key={key} label={sourceFilterLabels[key]} value={draft[key]} options={options[key]}
            onChange={value=>setDraft(previous=>({...previous,[key]:value}))}/>)}
          <FilterActions onCancel={()=>setFiltersOpen(false)} onReset={resetFilters}/>
        </form>
      </FilterPopover>
    </div>
    {(activeFilters.length>0 || sourceScope.q) && <div className="v7-source-scopes" aria-label="Active filters">{activeFilters.map(key=><Button key={key} variant="ghost" onClick={()=>change({[key]:sourceFilters[key]})}
      aria-label={`Remove ${key} filter`}>{options[key].find(([value])=>value===sourceScope[key])?.[1] ?? sourceScope[key]} ×</Button>)}<Button variant="ghost" onClick={resetFilters}>Reset filters</Button></div>}
    {history.loading && <Status kind="loading">Loading source library…</Status>}
    {history.error && <Status kind="error">{history.data ? "The source library could not refresh. Showing the last loaded versions." : "The source library could not load."} <Button onClick={history.retry}>Retry source library</Button></Status>}
    {!history.loading && <Status>{filtered.length} source versions{allSynthetic ? ' · Synthetic corpus' : ''}{history.refreshing ? ' · Refreshing…':''}</Status>}
    {!filtered.length && !history.loading && !history.error && <p>{rows.length ? <>No source versions match these filters. <Button onClick={resetFilters}>Reset filters</Button></>
      : <>No evidence has been imported. <ActionLink href="/jobs">Review graph updates</ActionLink></>}</p>}
    {filtered.length>0 && (mobile || sourceScope.view==='cards'
      ? <><ul className="v7-source-cards">{ordered.slice(page*pageSize,(page+1)*pageSize).map(row=><li key={row.version_id}>
          {rowLink(row)}<small>{sourceType(row.kind)} · {rowDate(row.date)}{showOrigin ? ' · '+origin(row):''}{!allSynthetic&&row.synthetic?' · Synthetic':''}</small>
        </li>)}</ul>{pageCount>1 && <div className="v7-source-paging"><span>{page+1} of {pageCount}</span><Button disabled={page===0} onClick={()=>change({page:String(page-1)},false)}>Previous</Button>
          <Button disabled={page===pageCount-1} onClick={()=>change({page:String(page+1)},false)}>Next</Button></div>}</>
      : <DataTable rows={filtered} columns={columns} label="Source versions" rowId={row=>row.version_id} sorting={sorting} page={page} pageSize={pageSize}
          onSort={next=>change({sort:next[0]?.id || 'recorded',dir:next[0] ? (next[0].desc?'desc':'asc'):''})} onPage={value=>change({page:String(value)},false)}/>)}
  </Page>;
}

function Reader({version,span,rows,href}:{version:string;span:string;rows:Source[];href:(row:Source)=>string}) {
  const resource=useResource<SourceDetail>('/api/v1/sources/'+encodeURIComponent(version));
  const source=resource.data;
  const {state}=useLocation();
  const excerpt=useRef<HTMLQuoteElement>(null);
  const [notice,setNotice]=useState('');
  useEffect(()=>{if(source && span==='text') excerpt.current?.focus({preventScroll:true});},[source,span]);
  async function copy(value:string,label:string) {
    try {await copyText(value);setNotice(label);}
    catch {setNotice('Could not copy to the clipboard.');}
  }
  if(!source) return <section className="v7-reader"><h1>Source version</h1>
    {resource.loading ? <Status kind="loading">Loading source version…</Status>
      : <Status kind="error">{resource.error || 'Source unavailable.'} <Button onClick={resource.retry}>Retry source</Button></Status>}
  </section>;
  const provenance=source.provenance;
  const revisions=rows.filter(row=>row.id===source.id&&row.version_id!==source.version_id).sort((a,b)=>b.recorded_at.localeCompare(a.recorded_at));
  const citation=new URL(citationHref({...source,span_id:span}),location.origin).href;
  return <article className="v7-reader">
    <header><h1>{source.title}</h1><p className="v7-source-meta"><Badge variant="secondary">{sourceType(source.kind)}</Badge>{source.synthetic?' · Synthetic · ': ' · '}
      Effective <time dateTime={source.date||undefined}>{rowDate(source.date)}</time> · Recorded <time dateTime={source.recorded_at} title={recorded(source.recorded_at)}>{recordedDate(source.recorded_at)}</time></p></header>
    <Tabs defaultValue="read">
      <TabsList aria-label="Source sections"><TabsTrigger value="read">Read</TabsTrigger><TabsTrigger value="related">Related</TabsTrigger>
        <TabsTrigger value="versions">Versions</TabsTrigger><TabsTrigger value="details">Details</TabsTrigger></TabsList>
      <TabsContent value="read" className="v7-reader-content">
        {span==='text' ? <>
          <div className="v7-source-excerpt-title"><h2>Cited excerpt</h2><Button variant="ghost" onClick={()=>void copy(citation,'Citation link copied.')}>Copy citation</Button></div>
          <p className="v7-source-meta">{provenance?.start_line ? `Lines ${provenance.start_line}–${provenance.end_line}`:'Stored text span'}</p>
          <blockquote tabIndex={-1} id="source-excerpt" className="v7-reader-excerpt" ref={excerpt}><mark>{source.text}</mark></blockquote>
          {provenance?.snapshot && provenance.snapshot!==source.text && <details><summary>Full source snapshot</summary><pre>{provenance.snapshot}</pre></details>}
        </> : <Status kind="error">The requested citation span is unavailable. <ActionLink href={href(source)} replace state={state}>Open the stored excerpt</ActionLink></Status>}
      </TabsContent>
      <TabsContent value="related" className="v7-reader-content">
        {!Object.keys(source.entities||{}).length && !source.edges?.length && <p>No relationships are recorded for this version.</p>}
        {Object.entries(source.entities||{}).map(([id,name])=><p key={id}><ActionLink href={'/graph?node='+encodeURIComponent(id)}>{name}</ActionLink> · <ActionLink href={'/timeline?decision='+encodeURIComponent(id)}>Timeline</ActionLink></p>)}
        {source.edges?.length>0 && <ul>{source.edges.map(edge=><li key={`${edge.from}-${edge.to}-${edge.type}`}>{source.entities[edge.from]||edge.from} → {edge.type.replaceAll('_',' ')} → {source.entities[edge.to]||edge.to}</li>)}</ul>}
      </TabsContent>
      <TabsContent value="versions" className="v7-reader-content"><Revisions source={source} revisions={revisions} href={href}/></TabsContent>
      <TabsContent value="details" className="v7-reader-content">
        <dl className="v7-source-details"><dt>Source ID</dt><dd><code>{source.id}</code></dd><dt>Version</dt><dd><code>{source.version_id}</code> <Button variant="ghost" onClick={()=>void copy(source.version_id,'Version copied.')}>Copy version</Button></dd>
          <dt>Recorded</dt><dd><time dateTime={source.recorded_at}>{recorded(source.recorded_at)} · {source.recorded_at}</time></dd>
          <dt>Origin</dt><dd>{origin(source)}{provenance?.relative_path ? ' · '+provenance.relative_path:''}</dd>
          <dt>{provenance?.sha256?'Snapshot SHA-256':'Record hash'}</dt><dd><code>{provenance?.sha256||source.version_id}</code> <Button variant="ghost" onClick={()=>void copy(provenance?.sha256||source.version_id,'Hash copied.')}>Copy hash</Button></dd>
          <dt>Evidence status</dt><dd>{provenance?.epistemic_status?.replaceAll('_',' ')||source.state||'Source record'}</dd></dl>
      </TabsContent>
    </Tabs>
    <p role="status">{notice}</p>
  </article>;
}

// Match the persisted projection partition when opening the existing legacy reader.
function legacyProduct(source:Source) {
  const provenance=source.provenance;
  return provenance?.review_status==='accepted' && provenance.product_id &&
    ['entities','claims','relations'].includes(provenance.category??'') ? provenance.product_id : '';
}

function Revisions({source,revisions,href}:{source:SourceDetail;revisions:Source[];href:(row:Source)=>string}) {
  const {state}=useLocation();
  const [selected,setSelected]=useState('');
  const [compare,setCompare]=useState(false);
  const id=selected||revisions[0]?.version_id||'';
  return <>
    <h2>Compare revisions</h2>
    {!revisions.length?<p>No other versions are stored for this source.</p>:<>
    <p>Compare a stored revision with the open version.</p>
    <div className="v7-source-tools"><Choice label="Compare with" value={id} onChange={value=>{setSelected(value);setCompare(false);}}
      options={revisions.map(row=>[row.version_id,`${recorded(row.recorded_at)} · ${row.version_id.slice(0,8)}`])}/>
      <Button onClick={()=>setCompare(true)}>Compare versions</Button></div>
    {compare && <RevisionDiff key={id} source={source} version={id} href={href}/>}
    <details><summary>Stored versions</summary><ul>{revisions.map(row=><li key={row.version_id}><ActionLink href={href(row)} replace state={state}>{recorded(row.recorded_at)} · {row.version_id.slice(0,8)}</ActionLink></li>)}</ul></details></>}
    <SourceUpdatePlan key={source.version_id} product={legacyProduct(source)}
      source={source.id} version={source.version_id}/>
  </>;
}

function RevisionDiff({source,version,href}:{source:SourceDetail;version:string;href:(row:Source)=>string}) {
  const {state}=useLocation();
  const previous=useResource<SourceDetail>('/api/v1/sources/'+encodeURIComponent(version));
  const wide=useMediaQuery('(min-width: 1024px)');
  const other=previous.data;
  const changes=useMemo(()=>{
    if(!other || source.id!==other.id || source.text.length+other.text.length>160_000) return undefined;
    return revisionDiff(other.text,source.text);
  },[other,source]);
  if(previous.loading) return <Status kind="loading">Loading comparison…</Status>;
  if(!other) return <Status kind="error">{previous.error || 'Comparison unavailable.'} <Button onClick={previous.retry}>Retry</Button></Status>;
  if(source.id!==other.id) return <Status kind="error">These versions belong to different sources.</Status>;
  const lineView=(line: RevisionRow["before"])=>line && <div className={`v7-diff-${line.kind}`}>
    <small title={`Line ${line.number}`}>{line.number} {line.kind==='added'?'+':line.kind==='removed'?'−':''}</small>
    {line.kind!=='same' && <span className="sr-only">{line.kind==='added'?'Added: ':'Removed: '}</span>}
    <span className="v7-diff-prose">{line.words ? line.words.map((word,index)=>word.added||word.removed ?
      <mark key={index} className={word.added?'v7-word-added':'v7-word-removed'}>{word.value}</mark>:word.value) : line.text}</span>
  </div>;
  return <section className="v7-revision" aria-label="Stored excerpt comparison">
    <div className="v7-revision-originals"><ActionLink href={href(other)} replace state={state}>View comparison original</ActionLink><ActionLink href={href(source)} replace state={state}>View open original</ActionLink></div>
    {!changes ? <p>These excerpts exceed the comparison limits. Open each original to read it.</p>
      : other.text===source.text ? <p>Both cited excerpts have identical text.</p>
      : !changes.some(row=>row.before?.kind==='removed'||row.after?.kind==='added') ? <p>Only the final line ending differs.</p>
      : <div className={wide?'v7-diff-split':'v7-diff-unified'} aria-label={wide?'Side-by-side diff':'Unified diff'}>
        {wide && <><strong>Comparison version</strong><strong>Open version</strong></>}
        {changes.map((row,index)=>wide ?
          <div className="v7-diff-row" key={index}>{lineView(row.before)||<span/>}{lineView(row.after)||<span/>}</div> :
          <div key={index}>{row.before?.kind==='removed'&&lineView(row.before)}{lineView(row.after)}</div>)}
      </div>}
  </section>;
}

function ImportRecords({onChange}:{onChange:()=>void}) {
  const query=useQueryClient();
  const file=useRef<HTMLInputElement>(null);
  const form=useRef<HTMLFormElement>(null);
  const [open,setOpen]=useState(false);
  const mutation=useMutation({
    mutationFn:async (uploaded:File)=>{
      const records=JSON.parse(await uploaded.text()) as unknown;
      if(!Array.isArray(records)) throw new Error('The file must contain an array of ProductBrain records.');
      return api<{imported:number;duplicates:number;errors:{index:number;message:string}[]}>('/api/v1/import',{body:{records}});
    },
    retry:false,
    onSuccess:result=>{
      if(!result.imported) return;
      for(const prefix of ['/api/v1/history','/api/v1/sources/','/api/v2/graph','/api/v2/timeline']) {
        void query.invalidateQueries({predicate:entry=>entry.queryKey[0]===resourceKey('')[0]&&entry.queryKey[1]===resourceKey('')[1]&&typeof entry.queryKey[2]==='string'&&entry.queryKey[2].startsWith(prefix)});
      }
      if(!result.errors.length) form.current?.reset();
      onChange();
    }
  });
  function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(file.current?.files?.[0] && !mutation.isPending) mutation.mutate(file.current.files[0]);
  }
  return <Dialog open={open} onOpenChange={value=>{if(!mutation.isPending) setOpen(value);}}>
    <DialogTrigger asChild><Button><Upload size={16}/> Import records</Button></DialogTrigger>
    <DialogContent><DialogTitle>Import records</DialogTitle><DialogDescription>Choose a JSON array of ProductBrain records.</DialogDescription>
      <form ref={form} onSubmit={submit} className="v7-source-import">
        <label className="field">JSON record file<Input ref={file} type="file" accept=".json,application/json" required disabled={mutation.isPending}/></label>
        <Button variant="primary" type="submit" disabled={mutation.isPending}>{mutation.isPending?'Importing…':'Import records'}</Button>
      </form>
      {mutation.data && <Status>{mutation.data.imported} imported · {mutation.data.duplicates} duplicate records</Status>}
      {mutation.data?.errors.map(item=><Status kind="error" key={item.index}>Item {item.index+1}: {item.message}</Status>)}
      {mutation.error && <Status kind="error">{mutation.error instanceof SyntaxError ? "The file is not valid JSON. Choose a corrected file and import again." : messageOf(mutation.error)}</Status>}
    </DialogContent>
  </Dialog>;
}
