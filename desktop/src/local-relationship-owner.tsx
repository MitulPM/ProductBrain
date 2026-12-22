import React,{useCallback,useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {Relationships} from './relationships';
import {scopeKey,type GraphScope,type ReadRelationships,type RelationshipPage,type RelatedEdge} from './relationships-model';
import {ExactContextCitation} from './local-feature-membership';
import './local-feature-membership.css';

type Case={case_id:string;baseline_receipt:string;name:string;conditions:Record<string,string>[]};
type Source={reference:string;source_id:string;caption:string};
type Catalog={state:'relationship_context';product:string;cases:Case[];sources:Source[];partial:boolean};
type Locator={reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string};
type View={state:'relationship_view';scope:GraphScope;root:string};
type Endpoint=Pick<Case,'case_id'|'baseline_receipt'>;
type Request={product:string;source:Endpoint;target:Endpoint;kind:'DEPENDS_ON';wording:string;
  citation:{reference:string;start_line:number|null;end_line:number|null};effective_from:string;effective_end:{state:'open'}};
type Stored={state:'recorded';receipt:string;selection:{request:Request}};
const hex=/^[a-f0-9]{32}$/;
const hash=/^[a-f0-9]{64}$/;
const canonical=(value:unknown):string=>Array.isArray(value)?'['+value.map(canonical).join(',')+']':
  value!==null&&typeof value==='object'?'{' + Object.entries(value).sort(([a],[b])=>a.localeCompare(b))
    .map(([key,item])=>JSON.stringify(key)+':'+canonical(item)).join(',')+'}':JSON.stringify(value);
const call=<T,>(operation:string,value:unknown)=>invoke<T>('edit_draft',{operation,value});
const scopeLabel=({conditions}:Case)=>conditions.map(group=>Object.entries(group).map(([k,v])=>k+': '+v).join(' · ')).join(' or ');
const endpoint=({case_id,baseline_receipt}:Case)=>({case_id,baseline_receipt});
const address=({case_id,baseline_receipt}:Case)=>JSON.stringify([case_id,baseline_receipt]);
export function LocalRelationshipOwner({product,visible}:{product:string;visible:boolean}){
  const [catalog,setCatalog]=useState<Catalog>(),[mode,setMode]=useState<'list'|'edit'|'graph'>('list');
  const [rootChoice,setRootChoice]=useState(''),[source,setSource]=useState(''),[target,setTarget]=useState(''),[citation,setCitation]=useState('');
  const [wording,setWording]=useState(''),[first,setFirst]=useState(''),[last,setLast]=useState(''),[start,setStart]=useState('');
  const [review,setReview]=useState<{request:Request;digest:string;proof:Locator}>(),[verified,setVerified]=useState('');
  const [view,setView]=useState<View>(),[proof,setProof]=useState<{locator:Locator;edge:RelatedEdge}>();
  const [message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const heading=useRef<HTMLHeadingElement>(null),epoch=useRef(0),inFlight=useRef(false),returnFocus=useRef<"graph"|"edit"|undefined>(undefined);
  const openPaths=useRef<HTMLButtonElement>(null),addRelation=useRef<HTMLButtonElement>(null),sourceTrigger=useRef<HTMLElement|null>(null);
  const reset=()=>{setSource('');setTarget('');setCitation('');setWording('');setFirst('');setLast('');setStart('');setReview(undefined);setVerified('');};
  async function refresh(ticket:number){
    try{
      const result=await call<Catalog>('list_relationship_context',{product});
      if(result.state!=='relationship_context'||result.product!==product||!Array.isArray(result.cases)||result.cases.length>20||
        !Array.isArray(result.sources)||result.sources.length>32)throw Error();
      if(ticket===epoch.current)setCatalog(result);
    }catch{if(ticket===epoch.current){setCatalog(undefined);setMessage('Relationship context is unavailable.');}}
  }
  useEffect(()=>{const ticket=++epoch.current;setMode('list');setView(undefined);setProof(undefined);setCatalog(undefined);setRootChoice('');
    setBusy(false);setMessage('');inFlight.current=false;reset();if(visible)void refresh(ticket);
    return()=>{epoch.current++;};
  },[product,visible]);
  useLayoutEffect(()=>{if(mode==='edit'||proof)heading.current?.focus();
    if(mode==='list'&&returnFocus.current){const prior=returnFocus.current;returnFocus.current=undefined;
      (prior==='graph'?openPaths.current:addRelation.current)?.focus();}
  },[mode,proof,review]);
  function back(){
    const prior=mode;if(prior!=='list')returnFocus.current=prior;++epoch.current;setMode('list');setView(undefined);setProof(undefined);setMessage('');setBusy(false);inFlight.current=false;reset();void refresh(epoch.current);

  }
  async function open(selected:Case){
    if(inFlight.current)return;
    const ticket=++epoch.current;inFlight.current=true;setBusy(true);setMessage('');
    try{
      const result=await call<View>('prepare_relationship_view',{product,...endpoint(selected)});
      if(result.state!=='relationship_view'||result.scope.product!==product||result.root!==address(selected)||
          !hash.test(result.scope.authority)||!hash.test(result.scope.snapshot))throw Error();
      if(ticket===epoch.current){setRootChoice(selected.case_id);setView(result);setMode('graph');}
    }catch{if(ticket===epoch.current)setMessage('This exact accepted case is no longer available. Refresh the context.');}
    finally{if(ticket===epoch.current){setBusy(false);inFlight.current=false;}}
  }
  const read:ReadRelationships=useCallback(async(request)=>{
    if(!view||request.signal.aborted||request.root!==view.root||scopeKey(request.scope)!==scopeKey(view.scope))throw Error();
    const response=await call<RelationshipPage&{state:string}>('read_relationship_page',{
      scope:request.scope,root:request.root,cursor:request.cursor??null,limit:request.limit});
    if(request.signal.aborted||response.state!=='relationship_page')throw Error();
    return response;
  },[view]);
  async function readCitation(edge:RelatedEdge){
    if(!view||inFlight.current)return;
    const ticket=epoch.current; const checked=view;inFlight.current=true;setBusy(true);setMessage('');
    sourceTrigger.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
    try{
      const result=await call<{state:string;receipt:string;proof:Locator}>('read_relationship_citation',{scope:checked.scope,root:checked.root,receipt:edge.id});
      if(result.state!=='relationship_citation'||result.receipt!==edge.id||result.proof.reference!==edge.citation)throw Error();
      if(ticket===epoch.current)setProof({locator:result.proof,edge});
    }catch{if(ticket===epoch.current){setProof(undefined);setView(undefined);setMode('list');setMessage('The relationship changed. No previous paths are shown. Reopen the exact case.');}}
    finally{if(ticket===epoch.current){setBusy(false);inFlight.current=false;}}
  }
  function closeCitation(){setProof(undefined);requestAnimationFrame(()=>sourceTrigger.current?.focus());}
  async function prepare(){
    const a=catalog?.cases.find(row=>row.case_id===source),b=catalog?.cases.find(row=>row.case_id===target);
    if(!a||!b||a===b||inFlight.current)return;
    const request:Request={product,source:endpoint(a),target:endpoint(b),kind:'DEPENDS_ON',wording,
      citation:{reference:citation,start_line:first?Number(first):null,end_line:last?Number(last):null},
      effective_from:start,effective_end:{state:'open'}};
    const ticket=epoch.current;inFlight.current=true;setBusy(true);setMessage('');
    try{
      const reply=await call<{state:string;review_digest:string;selection:{request:Request;proof:Locator}}>('prepare_relationship',request);
      if(reply.state!=='review_required'||!hash.test(reply.review_digest)||canonical(reply.selection.request)!==canonical(request))throw Error();
      if(ticket===epoch.current){setVerified('');setReview({request,digest:reply.review_digest,proof:reply.selection.proof});}
    }catch{if(ticket===epoch.current)setMessage('Review requires two exact current case receipts with equal customer conditions, current source evidence and a valid effective start.');}
    finally{if(ticket===epoch.current){setBusy(false);inFlight.current=false;}}
  }
  async function confirm(){
    if(!review||verified!==review.proof.digest||inFlight.current)return;
    const ticket=epoch.current;inFlight.current=true;setBusy(true);setMessage('');
    try{
      const reply=await call<Stored>('approve_relationship',{...review.request,choice:'approve_dependency',
        attempt:review.digest.slice(0,32),review_digest:review.digest});
      if(reply.state!=='recorded'||!hex.test(reply.receipt)||canonical(reply.selection.request)!==canonical(review.request))throw Error();
      const selected=catalog?.cases.find(row=>row.case_id===source&&row.baseline_receipt===review.request.source.baseline_receipt);
      if(!selected)throw Error();
      if(ticket===epoch.current){setBusy(false);inFlight.current=false;reset();await open(selected);}
    }catch{if(ticket===epoch.current)setMessage('The exact dependency could not be confirmed. Retry this same review or return to edit.');}
    finally{if(ticket===epoch.current){setBusy(false);inFlight.current=false;}}
  }
  if(!visible)return null;
  if(mode==='graph'&&view)return <div className="local-feature-membership">
    <div hidden={!!proof}><Relationships scope={view.scope} root={view.root} read={read} pageSize={4} fixedCurrentScope
      onBack={back} onCitation={(_,edge)=>void readCitation(edge)}/></div>
    {proof&&<section aria-label="Original relationship evidence">
      <h3 ref={heading} tabIndex={-1}>Original dependency evidence</h3>
      <ExactContextCitation locator={proof.locator} label="Exact original dependency citation" recheck={async()=>{
        try{
          const reply=await call<{state:string;proof:Locator;receipt:string}>('read_relationship_citation',{
            scope:view.scope,root:view.root,receipt:proof.edge.id});
          const same=reply.state==='relationship_citation'&&reply.receipt===proof.edge.id&&canonical(reply.proof)===canonical(proof.locator);
          if(!same){setProof(undefined);setView(undefined);setMode('list');setMessage('The selected relationship changed. Reopen the case.');}
          return same;
        }catch{setProof(undefined);setView(undefined);setMode('list');setMessage('The selected relationship is unavailable. Reopen the case.');return false;}
      }}/>
      <button type="button" onClick={closeCitation}>Back to relationship paths</button>
    </section>}
  </div>;
  if(mode==='edit')return <section className="local-feature-membership">
    <h3 ref={heading} tabIndex={-1}>{review?'Review dependency':'Record a dependency'}</h3>
    {message&&<p role="alert">{message}</p>}
    {review?<><p>This records only the explicit directed dependency. It does not change the approved case behaviors or establish downstream impact.</p>
      <dl><dt>Depends on</dt><dd>{catalog?.cases.find(row=>row.case_id===source)?.name} → {catalog?.cases.find(row=>row.case_id===target)?.name}</dd>
        <dt>Applicable conditions</dt><dd>{scopeLabel(catalog!.cases.find(row=>row.case_id===source)!)}</dd>
        <dt>Exact relationship wording</dt><dd>{wording}</dd><dt>Effective from (UTC)</dt><dd>{start}</dd></dl>
      <ExactContextCitation locator={review.proof} label="Exact original dependency citation" recheck={async()=>true} onVerified={setVerified}/>
      <button type="button" disabled={busy||verified!==review.proof.digest} onClick={()=>void confirm()}>Confirm dependency</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>{setReview(undefined);setVerified('');setMessage('');}}>Back to edit</button></>:
      <form onSubmit={e=>{e.preventDefault();void prepare();}}>
        {([['Dependent accepted case',source,setSource],['Required accepted case',target,setTarget]] as const).map(([label,value,set])=><label key={label}>{label}
          <select aria-label={label} required value={value} onChange={e=>set(e.target.value)}><option value="">Choose exact accepted case</option>
          {catalog?.cases.map(row=><option key={row.case_id} value={row.case_id}>{row.name} · {scopeLabel(row)}</option>)}</select></label>)}
        <label>Dependency wording<textarea required maxLength={2048} value={wording} onChange={e=>setWording(e.target.value)}/></label>
        <label>Original dependency source<select aria-label="Original dependency source" required value={citation} onChange={e=>setCitation(e.target.value)}>
          <option value="">Choose exact attached source</option>{catalog?.sources.map((row,i)=><option key={row.reference} value={row.reference}>{row.caption} · source {i+1}</option>)}</select></label>
        <label>First line (optional)<input inputMode="numeric" pattern="[0-9]+" value={first} onChange={e=>setFirst(e.target.value)}/></label>
        <label>Last line (optional)<input inputMode="numeric" pattern="[0-9]+" value={last} onChange={e=>setLast(e.target.value)}/></label>
        <label>Effective from (UTC ISO)<input required placeholder="2026-01-01T00:00:00Z" value={start} onChange={e=>setStart(e.target.value)}/></label>
        <p>No planned end. Both selected cases must have an applicable open interval.</p>
        <button type="submit" disabled={busy}>Review dependency</button>
      </form>}
    <button className="quiet" type="button" disabled={busy} onClick={back}>Cancel dependency</button>
  </section>;
  return <section className="local-feature-membership" aria-label="Product relationships">
    <h3>Relationships</h3>
    {message&&<p role="alert">{message}</p>}
    {catalog?.partial&&<p>Partial catalog · more records may exist.</p>}
    {catalog&&catalog.cases.length>0?<>
      <label>Accepted case to explore<select required aria-label="Accepted case to explore" value={rootChoice} onChange={e=>setRootChoice(e.target.value)}>
        <option value="">Choose an accepted case</option>{catalog.cases.map(row=><option key={row.case_id} value={row.case_id}>{row.name} · {scopeLabel(row)}</option>)}</select></label>
      <button type="button" ref={openPaths} disabled={busy||!rootChoice} onClick={()=>{const selected=catalog.cases.find(row=>row.case_id===rootChoice);if(selected)void open(selected);}}>Explore relationships</button>
      {catalog.cases.length>=2&&catalog.sources.length>0&&<button type="button" ref={addRelation} onClick={()=>{setMode('edit');setSource(rootChoice);}}>Record dependency</button>}
    </>:catalog?<p>No current accepted cases are available. Relationships are unknown.</p>:<button type="button" onClick={()=>void refresh(epoch.current)}>Refresh relationships</button>}
  </section>;
}
