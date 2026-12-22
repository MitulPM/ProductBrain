import React,{lazy,Suspense,useEffect,useLayoutEffect,useRef,useState} from 'react';
import {mergeRelationshipPage,relationshipPageSize,scopeKey,type GraphScope,type ReadRelationships,type RelationshipPage,type RelatedEdge} from './relationships-model';
import './relationships.css';

const Graph=lazy(()=>import('./relationships-graph').then(module=>({default:module.RelationshipGraph})));
class GraphFallback extends React.Component<{children:React.ReactNode},{failed:boolean}> {
  state={failed:false};
  static getDerivedStateFromError(){return {failed:true};}
  render(){return this.state.failed?<p role="status">The graph could not open. Ordered paths are still available below.</p>:this.props.children;}
}
type Props={scope:GraphScope;root:string;read:ReadRelationships;onBack:()=>void;onCitation?:(ref:string,edge:RelatedEdge)=>void;
  fixture?:boolean; enableGraph?:boolean; pageSize?:number; fixedCurrentScope?:boolean};
function dateValue(value:string) {return /^\d{4}-\d\d-\d\d/.test(value)?value.slice(0,10):'';}
export function Relationships(props:Props) {
  return <RelationshipWorkspace key={JSON.stringify([scopeKey(props.scope),props.root])} {...props} />;
}
function RelationshipWorkspace({scope,root,read,onBack,onCitation,fixture,enableGraph=true,pageSize=relationshipPageSize,fixedCurrentScope=false}:Props){
  const [scopeChoice,setScopeChoice]=useState(scope);
  const [known,setKnown]=useState(dateValue(scope.knownAt)), [effective,setEffective]=useState(dateValue(scope.effectiveAt));
  const [mode,setMode]=useState<'list'|'graph'>('list');
  const [page,setPage]=useState<RelationshipPage|null>(null);
  const [busy,setBusy]=useState(false),[status,setStatus]=useState('');
  const [pinned,setPinned]=useState<ReadonlySet<string>>(new Set());
  const [selected,setSelected]=useState(root);
  const toggle=useRef<HTMLButtonElement>(null);
  const heading=useRef<HTMLHeadingElement>(null);
  const pathsHeading=useRef<HTMLHeadingElement>(null);
  const active=useRef<AbortController|null>(null);
  const requestedCursors=useRef(new Set<string>());
  const graphChoice=useRef(false);
  const moreButton=useRef<HTMLButtonElement>(null);
  const expansionFocus=useRef<{controller:AbortController;opener:HTMLButtonElement;page?:RelationshipPage;cancelled:boolean;dispose:()=>void}|null>(null);
  function clearExpansionFocus(){expansionFocus.current?.dispose();expansionFocus.current=null;}
  const result=page&&scopeKey(page.scope)===scopeKey(scopeChoice)?page:null;
  const labels=new Map((result?.nodes??[]).map(node=>[node.id,node]));
  const node=labels.get(selected);

  async function load(current:GraphScope, prior:RelationshipPage|null, opener?:HTMLButtonElement) {
    clearExpansionFocus();
    active.current?.abort();
    const controller=new AbortController();
    active.current=controller;
    if(opener&&document.activeElement===opener){
      const intent={controller,opener,page:undefined as RelationshipPage|undefined,cancelled:false,dispose:()=>{}};
      // Do not steal focus when the owner navigates or clicks elsewhere while loading.
      const moved=(event:Event)=>{if(event.target!==opener&&event.target!==document.body)intent.cancelled=true;};
      const clicked=(event:Event)=>{if(event.target!==opener)intent.cancelled=true;};
      const tabbed=(event:KeyboardEvent)=>{if(event.key==='Tab'||event.key==='Escape')intent.cancelled=true;};
      document.addEventListener('focusin',moved);document.addEventListener('pointerdown',clicked);document.addEventListener('keydown',tabbed);
      intent.dispose=()=>{document.removeEventListener('focusin',moved);document.removeEventListener('pointerdown',clicked);document.removeEventListener('keydown',tabbed);};
      expansionFocus.current=intent;
    }
    const cursor=prior?.next;
    if(cursor&&requestedCursors.current.has(cursor)){setStatus('No additional paths could be opened. Existing paths are incomplete.');
      clearExpansionFocus();setPage(prior?{...prior,next:undefined,incomplete:true}:null);return;}
    setBusy(true);setStatus('');
    try{
      const report=await read({scope:current,root,cursor,limit:pageSize,signal:controller.signal});
      if(controller.signal.aborted)return;
      const merged=mergeRelationshipPage(prior,report,{scope:current,root,cursor});
      if(!merged){clearExpansionFocus();setPage(null);setStatus('The relationship scope changed or is unavailable. No previous paths are shown.');return;}
      if(cursor)requestedCursors.current.add(cursor);
      if(expansionFocus.current?.controller===controller)expansionFocus.current.page=merged;
      setPage(merged);
    }catch{
      if(!controller.signal.aborted){
        clearExpansionFocus();setPage(null);
        setStatus('Couldn’t open relationship paths. No previous paths are shown.');
      }
    }finally{if(!controller.signal.aborted)setBusy(false);}
  }
  useLayoutEffect(()=>{
    const intent=expansionFocus.current;
    if(!intent||busy||!intent.page||page!==intent.page)return;
    const destination=page.next?(moreButton.current===intent.opener&&intent.opener.isConnected?intent.opener:null):pathsHeading.current;
    const owned=document.activeElement===intent.opener||document.activeElement===document.body;
    const permitted=!intent.cancelled&&!intent.controller.signal.aborted&&active.current===intent.controller&&owned;
    clearExpansionFocus();
    if(!permitted||!destination?.isConnected)return;
    // Appending long paths moves the still-focused button beyond the scroll
    // viewport. Restore actual visibility to that exact control after commit.
    destination.focus({preventScroll:true});destination.scrollIntoView({block:'nearest',inline:'nearest'});
  },[page,busy]);
  useEffect(()=>{
    heading.current?.focus();
    void load(scope,null);
    return()=>{clearExpansionFocus();active.current?.abort();};
  },[read]);
  useEffect(()=>{
    const narrow=matchMedia('(max-width: 48rem)');
    const limit=()=>{if(narrow.matches){setMode('list');if(document.activeElement===toggle.current)pathsHeading.current?.focus();}};
    narrow.addEventListener('change',limit);
    return()=>narrow.removeEventListener('change',limit);
  },[]);
  useEffect(()=>{if(graphChoice.current){graphChoice.current=false;toggle.current?.focus();}},[mode]);

  function apply(){
    const changed={...scopeChoice,
      knownAt:known===dateValue(scopeChoice.knownAt)?scopeChoice.knownAt:known?known+'T23:59:59.999Z':scope.knownAt,
      effectiveAt:effective===dateValue(scopeChoice.effectiveAt)?scopeChoice.effectiveAt:effective?effective+'T23:59:59.999Z':scope.effectiveAt};
    if(scopeKey(changed)===scopeKey(scopeChoice))return;
    requestedCursors.current.clear();setScopeChoice(changed);setPage(null);
    setSelected(root);setPinned(new Set());setMode('list');void load(changed,null);
  }

  return <section className="pb-relationships" aria-label="Relationships">
    <button className="quiet" type="button" onClick={onBack}>Back to previous view</button>
    <h2 ref={heading} tabIndex={-1}>Relationship paths</h2>
    {fixture&&<p>Graph exercise · fictional records</p>}
    {!fixedCurrentScope&&<form onSubmit={event=>{event.preventDefault();apply();}} className="pb-relationship-time">
      <label>Recorded through (UTC)<input type="date" value={known} onChange={e=>setKnown(e.target.value)} /></label>
      <label>Effective on (UTC)<input type="date" value={effective} onChange={e=>setEffective(e.target.value)} /></label>
      <button type="submit" disabled={busy}>Apply dates</button>
    </form>}
    {fixedCurrentScope&&<p>Current accepted records · Explicit owner-reviewed dependencies only.</p>}
    {status&&<p role="status">{status} <button type="button" className="quiet" onClick={()=>{requestedCursors.current.clear();void load(scopeChoice,null);}}>Retry</button></p>}
    {busy&&!result&&<p role="status">Opening scoped paths…</p>}
    {result&&<>
      {result.mode==='direct_only'&&<p>Inferred paths are disabled. This view does not infer downstream impact.</p>}
      <p role="status">{result.paths.length} loaded {result.paths.length===1?'path':'paths'} · {result.nodes.length} loaded {result.nodes.length===1?'record':'records'}
        {result.incomplete?' · Incomplete view':''}{result.omitted!==undefined?' · '+result.omitted+' omitted from this page': ''}.</p>
      {enableGraph&&<button className="quiet pb-relationship-toggle" ref={toggle} type="button"
        onClick={()=>{graphChoice.current=true;setMode(old=>old==='list'?'graph':'list');}}>{mode==='list'?'Show graph with paths':'Hide graph'}</button>}
      {node&&<div className="pb-relationship-selection"><p>Selected: <strong>{node.label}</strong> · {node.kind}</p>
        <button type="button" className="quiet" aria-pressed={pinned.has(node.id)} onClick={()=>setPinned(old=>{
          const next=new Set(old);if(next.has(node.id))next.delete(node.id);else next.add(node.id);return next;
        })}>{pinned.has(node.id)?'Unpin record':'Pin record'}</button></div>}
      {pinned.size>0&&<nav aria-label="Pinned relationships">{[...pinned].map(id=>labels.has(id)&&<button type="button" className="quiet"
        key={id} onClick={()=>setSelected(id)}>{labels.get(id)!.label}</button>)}</nav>}
      {mode==='graph'&&enableGraph&&<GraphFallback><Suspense fallback={<p role="status">Opening graph… Your paths are available below.</p>}>
        <Graph page={result} selected={selected} pins={pinned} onSelect={setSelected} />
      </Suspense></GraphFallback>}
      <h3 ref={pathsHeading} tabIndex={-1}>Ordered paths</h3>
      {result.paths.length>0?<ol aria-label="Ordered relationship paths">{result.paths.map((path,i)=><li key={JSON.stringify([path.direction,...path.hops.map(hop=>hop.id)])}>
        <h4>Path {i+1} <small>· {path.hops.length} {path.hops.length===1?'step':'steps'}</small></h4>
        <ol>{path.hops.map(hop=><li key={hop.id}>
          <button type="button" className="quiet" aria-pressed={selected===hop.from} onClick={()=>setSelected(hop.from)}>{labels.get(hop.from)?.label}</button>
          <span> {hop.label} </span>
          <button type="button" className="quiet" aria-pressed={selected===hop.to} onClick={()=>setSelected(hop.to)}>{labels.get(hop.to)?.label}</button>
          {hop.wording&&<p>{hop.wording}</p>}
          {hop.citation&&onCitation?<button type="button" className="quiet"
            onClick={()=>onCitation(hop.citation!,hop)}>Read exact evidence</button>:<span className="pb-relationship-muted"> · No source opened</span>}
        </li>)}</ol>
      </li>)}</ol>:<p>{result.incomplete?'No paths are visible in this incomplete result.':'No paths are recorded in this scope.'}</p>}
      {result.next&&<button ref={moreButton} type="button" aria-disabled={busy} onClick={event=>{if(!busy)void load(scopeChoice,result,event.currentTarget);}}>Load more paths</button>}
    </>}
  </section>;
}
