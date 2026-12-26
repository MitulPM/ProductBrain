import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {FeatureDetail} from './feature-detail';
import {FeatureScopedSearch} from './feature-scoped-search';
import {ClaimConflict} from './claim-conflict';
import {type ConflictPair,type ConflictOriginal,type ConflictHandle,handleKey} from './claim-conflict-model';
import type {FeatureView} from './feature-detail-model';
import {readExactEvidence} from './evidence';
import './local-feature-membership.css';
import type {FeatureSelection} from './product-feature-summary';

type Endpoint={case_id:string;baseline_receipt:string;name:string;conditions:Record<string,string>[];outcome:string};
type Source={reference:string;source_id:string;caption:string};
type Item=FeatureSelection;
type Catalog={state:'feature_catalog';product:string;cases:Endpoint[];sources:Source[];features:Item[];partial:boolean};
type Locator={reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string};
type Report={reference:string;first:string;last:string;statement:string};
type FeatureReply={state:'feature';feature:string;receipt:string;view:FeatureView;conflict:ConflictPair|{state:'no_reports';policy_changed:false}; report_contexts:{revision:string;predicate:string;cohort:string[];start:string;end:string;unit:string;polarity:boolean}[];
  case_locators:Locator[];report_locators:Locator[]};
type Request={product:string;title:string;general:{case_id:string;baseline_receipt:string};exception:{case_id:string;baseline_receipt:string};reports:unknown[]};
const emptyReport=():Report=>({reference:'',first:'1',last:'1',statement:''});
async function call<T>(operation:string,value:unknown):Promise<T>{
  return invoke<T>('edit_draft',{operation,value});
}
const canonical=(value:unknown):string=>Array.isArray(value)?'['+value.map(canonical).join(',')+']':
  value!==null&&typeof value==='object'?'{' + Object.entries(value).sort(([a],[b])=>a.localeCompare(b))
    .map(([key,item])=>JSON.stringify(key)+':'+canonical(item)).join(',')+'}':JSON.stringify(value);
const shortScope=(caseRow:Endpoint)=>caseRow.conditions.map(group=>Object.entries(group).map(([key,value])=>key+': '+value).join(' · ')).join(' or ');
export function ExactContextCitation({locator,recheck,onVerified,label="Exact original feature citation"}:{locator:Locator|undefined;recheck:()=>Promise<boolean>;onVerified?:(digest:string)=>void;label?:string}){
  const [text,setText]=useState<string|null>(null),[caption,setCaption]=useState(''),[failed,setFailed]=useState(false);
  useLayoutEffect(()=>{
    let active=true;setText(null);setCaption('');setFailed(false);
    void (async()=>{
      if(!locator)throw Error();
      const result=await readExactEvidence({reference:locator.reference,startLine:locator.start_line??undefined,endLine:locator.end_line??undefined},locator.source_id);
      if(result.state!=='passage')throw Error();
      const bytes=Uint8Array.from(atob(result.exact.source.bytes),c=>c.charCodeAt(0));
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),byte=>byte.toString(16).padStart(2,'0')).join('');
      if(hash!==locator.digest||!await recheck())throw Error();
      if(active){setCaption(result.exact.source.caption);setText(result.exact.exact);onVerified?.(locator.digest);}
    })().catch(()=>{if(active)setFailed(true);});
    return()=>{active=false;};
  },[locator]);
  return failed?<p role="alert">This exact source is unavailable. No revision was substituted.</p>:
    text===null?<p role="status">Reading exact source…</p>:<><h4>{caption}</h4><pre role="region" tabIndex={0} aria-label={label}>{text}</pre></>;
}

export function LocalFeatureMembership({product,visible,initialSelection,onReturnSelected}:{product:string;visible:boolean;initialSelection?:FeatureSelection;onReturnSelected?:()=>void}){
  const [inspect,setInspect]=useState(false),[unranked,setUnranked]=useState(false);
  const inspectOpener=useRef<HTMLButtonElement>(null),inspectHeading=useRef<HTMLHeadingElement>(null);
  const [catalog,setCatalog]=useState<Catalog>(),[mode,setMode]=useState<'list'|'edit'|'detail'>('list');
  const [item,setItem]=useState<Item>(),[detail,setDetail]=useState<FeatureReply>(),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const [title,setTitle]=useState(''),[general,setGeneral]=useState(''),[exception,setException]=useState('');
  const [reports,setReports]=useState([emptyReport(),emptyReport()]),[noReports,setNoReports]=useState(false);
  const [audience,setAudience]=useState(''),[start,setStart]=useState(''),[end,setEnd]=useState(''),[predicate,setPredicate]=useState(''),[unit,setUnit]=useState('');
  const [verified,setVerified]=useState<string[]>([]);
  const [prepared,setPrepared]=useState<{request:Request;digest:string;proofs:Locator[]}>(),[attempt,setAttempt]=useState('');
  const heading=useRef<HTMLHeadingElement>(null),opener=useRef<HTMLButtonElement|null>(null),epoch=useRef(0),inflight=useRef(false);
  const reset=()=>{setVerified([]);setPrepared(undefined);setAttempt('');setTitle('');setGeneral('');setException('');setReports([emptyReport(),emptyReport()]);setNoReports(false);setAudience('');setStart('');setEnd('');setPredicate('');setUnit('');};
  async function refresh(ticket:number){
    try{const result=await call<Catalog>('list_features',{product});
      if(result.state!=='feature_catalog'||result.product!==product)throw Error();
      if(epoch.current===ticket)setCatalog(result);
    }catch{if(epoch.current===ticket){setCatalog(undefined);setMessage('Couldn’t read feature records.');}}
  }
  useEffect(()=>{const ticket=++epoch.current;setCatalog(undefined);setDetail(undefined);setMode('list');setInspect(false);setUnranked(false);setBusy(false);inflight.current=false;setMessage('');reset();
    if(visible&&initialSelection)void open(initialSelection);else if(visible)void refresh(ticket);return()=>{epoch.current++;};},[product,visible,initialSelection]);
  useEffect(()=>{if(visible&&mode!=='list')heading.current?.focus();},[mode,visible]);
  useEffect(()=>{
    if(!inspect||!item||!detail)return;
    const ticket=epoch.current;
    const recheck=()=>{if(document.visibilityState!=='visible')return;void exactRead(item).then(fresh=>{
      if(epoch.current===ticket&&canonical([fresh.conflict,fresh.report_contexts,fresh.report_locators,fresh.case_locators,fresh.view.rows])!==
        canonical([detail.conflict,detail.report_contexts,detail.report_locators,detail.case_locators,detail.view.rows]))throw Error();
    }).catch(()=>{if(epoch.current===ticket){setInspect(false);setDetail(undefined);setMessage('The exact feature needs review or is unavailable.');}});};
    window.addEventListener('focus',recheck);document.addEventListener('visibilitychange',recheck);
    return()=>{window.removeEventListener('focus',recheck);document.removeEventListener('visibilitychange',recheck);};
  },[inspect,item,detail]);
  async function exactRead(selected:Item){
    const reply=await call<FeatureReply>('read_current_feature',{product,feature:selected.feature,receipt:selected.receipt});
    if(reply.state!=='feature'||reply.feature!==selected.feature||reply.receipt!==selected.receipt||
      reply.view.baseline.product!==product||reply.view.baseline.feature!==selected.feature||reply.view.baseline.revision!==selected.receipt||
      !(reply.conflict.state==='open_question'&&reply.report_locators.length===2||reply.conflict.state==='no_reports'&&reply.report_locators.length===0&&reply.report_contexts.length===0)||reply.conflict.policy_changed!==false)throw Error();
    return reply;
  }
  async function open(selected:Item,trigger?:HTMLButtonElement){
    if(inflight.current)return;const ticket=++epoch.current;inflight.current=true;setBusy(true);setMessage('');setDetail(undefined);setItem(selected);setMode('detail');setInspect(false);setUnranked(false);
    if(trigger)opener.current=trigger;
    try{const result=await exactRead(selected);if(ticket===epoch.current)setDetail(result);}
    catch{if(ticket===epoch.current)setMessage('This feature needs review or is unavailable. No other record was opened.');}
    finally{if(ticket===epoch.current){setBusy(false);inflight.current=false;}}
  }
  const back=()=>{if(initialSelection&&onReturnSelected){++epoch.current;onReturnSelected();return;}++epoch.current;setMode('list');setDetail(undefined);setItem(undefined);setMessage('');setBusy(false);inflight.current=false;reset();void refresh(epoch.current);
    requestAnimationFrame(()=>opener.current?.focus());};
  async function prepare(){
    if(inflight.current||!catalog)return;
    const selectedGeneral=catalog.cases.find(row=>row.case_id===general),selectedException=catalog.cases.find(row=>row.case_id===exception);
    if(!selectedGeneral||!selectedException||general===exception||!title.trim())return;
    const endpoint=({case_id,baseline_receipt}:Endpoint)=>({case_id,baseline_receipt});
    const request:Request={product,title,general:endpoint(selectedGeneral),exception:endpoint(selectedException),reports:noReports?[]:reports.map((r,index)=>({
      citation:{reference:r.reference,start_line:Number(r.first),end_line:Number(r.last)},statement:r.statement,
      cohort:[audience],start,end,predicate,unit,polarity:index===0,
    }))};
    const ticket=epoch.current;inflight.current=true;setBusy(true);setMessage('');
    try{
      const response=await call<{state:string;review_digest:string;selection:{request:Request;reports:{proof:Locator}[];comparison:{state:string;policy_changed:boolean}}}>('prepare_feature',request);
      if(response.state!=='review_required'||!(/^[a-f0-9]{64}$/).test(response.review_digest)||canonical(response.selection.request)!==canonical(request)||
        response.selection.comparison.state!==(noReports?'no_reports':'open_question')||response.selection.comparison.policy_changed!==false)throw Error();
      if(ticket===epoch.current){setVerified([]);setPrepared({request,digest:response.review_digest,proofs:response.selection.reports.map(r=>r.proof)});setAttempt(response.review_digest.slice(0,32));requestAnimationFrame(()=>heading.current?.focus());}
    }catch{if(ticket===epoch.current)setMessage('Couldn’t prepare this exact membership. Choose independently accepted general and narrower cases and either no reports or two different comparable reports.');}
    finally{if(ticket===epoch.current){setBusy(false);inflight.current=false;}}
  }
  async function approve(){
    if(inflight.current||!prepared||!prepared.proofs.every(proof=>verified.includes(proof.digest)))return;
    const ticket=epoch.current;inflight.current=true;setBusy(true);setMessage('');
    try{
      const receipt=await call<{state:string;feature:string;receipt:string;selection:{request:Request}}>('approve_feature',{...prepared.request,
        choice:'approve_feature_membership',attempt,review_digest:prepared.digest});
      if(receipt.state!=='recorded'||canonical(receipt.selection.request)!==canonical(prepared.request))throw Error();
      if(ticket===epoch.current){inflight.current=false;setBusy(false);await open({feature:receipt.feature,receipt:receipt.receipt,title});}
    }catch{if(ticket===epoch.current)setMessage('Membership could not be confirmed. Retry this exact review, or return to edit. Existing policies were not changed.');}
    finally{if(ticket===epoch.current){setBusy(false);inflight.current=false;}}
  }
  const backLabel=initialSelection?"Back to Product summary":"Back to features";
  if(!visible)return null;
  if(mode==='detail'&&detail&&item&&inspect&&detail.conflict.state!=='no_reports'){
    const context=detail.report_contexts?.[0];
    const matching=detail.report_contexts?.length===2&&context&&detail.report_contexts.every(r=>
      canonical([r.predicate,r.cohort,r.start,r.end,r.unit])===canonical([context.predicate,context.cohort,context.start,context.end,context.unit]));
    const reference=detail.conflict;
    const comparison=unranked?{...reference,state:'unranked' as const,comparison:undefined,next:null}:reference;
    const ticket=epoch.current;
    const same=async()=>{if(epoch.current!==ticket)return false;try{
      const fresh=await exactRead(item);
      const ok=canonical([fresh.conflict,fresh.report_contexts,fresh.report_locators,fresh.case_locators,fresh.view.rows])===
        canonical([detail.conflict,detail.report_contexts,detail.report_locators,detail.case_locators,detail.view.rows]);
      if(ok&&epoch.current===ticket)return true;
    }catch{/* exact scope no longer available */}
      if(epoch.current===ticket){setInspect(false);setDetail(undefined);setMessage('The exact feature needs review or is unavailable.');}return false;
    };
    const read=async(handle:ConflictHandle,signal:AbortSignal):Promise<ConflictOriginal|null>=>{
      const loc=detail.report_locators.find(l=>l.reference===handle.reference&&l.start_line===handle.start_line&&l.end_line===handle.end_line);
      if(!loc||!reference.passages.some(p=>handleKey(p)===handleKey(handle)))return null;
      const result=await readExactEvidence({reference:loc.reference,startLine:loc.start_line!,endLine:loc.end_line!},loc.source_id);
      if(result.state!=='passage'||signal.aborted)return null;
      const bytes=Uint8Array.from(atob(result.exact.source.bytes),c=>c.charCodeAt(0));
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
      if(digest!==loc.digest||signal.aborted||!await same())return null;
      return {...handle,caption:result.exact.source.caption,text:result.exact.exact};
    };
    return <section className="local-feature-membership">
      <h3 ref={inspectHeading} tabIndex={-1}>Competing reports</h3>
      <button type="button" className="quiet" onClick={()=>{setInspect(false);setUnranked(false);requestAnimationFrame(()=>inspectOpener.current?.focus());}}>Back to feature reports</button>
      <button type="button" className="quiet" aria-pressed={unranked} onClick={()=>setUnranked(x=>!x)}>{unranked?'Compare reports':'Show original passages without comparison'}</button>
      {matching&&context?<ClaimConflict comparison={comparison} scopeKey={JSON.stringify([product,item.feature,item.receipt,unranked])}
        context={{...context,scopeLabel:JSON.stringify({product,feature:item.feature,feature_receipt:item.receipt,accepted_cases:detail.view.rows.filter(r=>r.kind==='behavior').map(r=>({id:r.id,approval_receipt:r.revision}))})}}
        beforePreview={same} readExact={read}/>:<p role="status">Exact comparison context unavailable. No substitute was shown.</p>}
    </section>;
  }
  if(mode==='detail')return <section className="local-feature-membership local-feature-membership--read">
    {!detail?<><h3 tabIndex={-1} ref={heading}>{item?.title??'Feature'}</h3>{busy?<p role="status">Checking exact feature…</p>:<p role="alert">{message}</p>}<button type="button" onClick={back}>{backLabel}</button></>:
      <>{detail.conflict.state==='no_reports'?null:<><p role="status">Open question · Reports differ; accepted policy remains unchanged. {detail.conflict.source_independence==='unknown'?'Source independence is unknown.':detail.conflict.source_independence==='shared'?'Reports share a recorded origin.':'Reports have distinct recorded origins.'}</p>
      <button type="button" className="quiet" ref={inspectOpener} onClick={()=>{setInspect(true);setUnranked(false);requestAnimationFrame(()=>inspectHeading.current?.focus());}}>Inspect competing reports</button></>}
      {item&&<FeatureScopedSearch key={item.receipt} scope={{product,feature:item.feature,receipt:item.receipt}}
        cases={detail.view.rows.filter(row=>row.kind==='behavior')} pins={detail.case_locators}/>}
      <FeatureDetail view={detail.view} reportEmpty={detail.conflict.state==='no_reports'?'No observational evidence is linked to this feature.':undefined} backLabel={backLabel} onBack={back} prepareWhatIf={()=>{}}
        sourceLabel={(row,index)=>`Open original source ${index+1} for ${row.kind==='report'?row.statement:row.cohort+' · '+row.kind}`}
        readExact={ref=>{const matches=[...detail.case_locators,...detail.report_locators].filter(l=>l.reference===ref);
          const locator=matches.length&&matches.every(l=>canonical(l)===canonical(matches[0]))?matches[0]:undefined;
          return <ExactContextCitation key={ref} locator={locator} recheck={async()=>{try{const result=await exactRead(item!);
            const same=canonical(result.view.rows)===canonical(detail.view.rows)&&canonical(result.report_locators)===canonical(detail.report_locators)&&canonical(result.case_locators)===canonical(detail.case_locators);
            if(!same){setDetail(undefined);setMessage('The exact feature changed. Review is required.');}return same;
          }catch{setDetail(undefined);setMessage('The exact feature needs review or is unavailable.');return false;}}}/>;
        }}/></>}
    </section>;
  if(mode==='edit')return <section className="local-feature-membership">
    <h3 ref={heading} tabIndex={-1}>{prepared?'Review feature membership':'Define a feature'}</h3>
    {message&&<p role="alert">{message}</p>}
    {prepared?<><p>Connect the chosen cases{prepared.proofs.length?' and conflicting reports':' without observational evidence'}. This does not approve, replace or change either case.</p>
      <dl><dt>Feature</dt><dd>{title}</dd><dt>General case</dt><dd>{catalog?.cases.find(c=>c.case_id===general)?.name} · {shortScope(catalog!.cases.find(c=>c.case_id===general)!)}</dd>
        <dt>Narrower exception</dt><dd>{catalog?.cases.find(c=>c.case_id===exception)?.name} · {shortScope(catalog!.cases.find(c=>c.case_id===exception)!)}</dd>
        {prepared.proofs.length>0&&<><dt>Comparable context</dt><dd>{audience} · {start} – {end} · {predicate} ({unit})</dd></>}</dl>
      {prepared.proofs.map((proof,index)=><section key={proof.reference}><h4>{reports[index].statement}</h4>
        <ExactContextCitation locator={proof} recheck={async()=>true} onVerified={digest=>setVerified(old=>old.includes(digest)?old:[...old,digest])}/></section>)}
      <button type="button" disabled={busy||!prepared.proofs.every(proof=>verified.includes(proof.digest))} onClick={()=>void approve()}>Confirm feature membership</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>{setPrepared(undefined);setMessage('');}}>Back to edit</button></>:
      <form onSubmit={event=>{event.preventDefault();void prepare();}}>
        <label>Feature name<input required maxLength={160} value={title} onChange={e=>setTitle(e.target.value)}/></label>
        {([['General accepted case',general,setGeneral],['Narrower accepted exception',exception,setException]] as const).map(([label,value,set])=><label key={label}>{label}
          <select aria-label={label} required value={value} onChange={e=>set(e.target.value)}><option value="">Choose accepted case</option>
            {catalog?.cases.map(row=><option key={row.case_id} value={row.case_id}>{row.name} · {shortScope(row)}</option>)}</select></label>)}
        <label><input type="checkbox" checked={noReports} onChange={event=>setNoReports(event.target.checked)}/>No observational evidence to link</label>
        {!noReports&&<><fieldset><legend>Shared report context</legend>
          <label>Customer cohort<input required maxLength={120} value={audience} onChange={e=>setAudience(e.target.value)}/></label>
          <label>Window start (UTC ISO)<input required placeholder="2026-01-01T00:00:00Z" value={start} onChange={e=>setStart(e.target.value)}/></label>
          <label>Window end (UTC ISO)<input required placeholder="2026-01-02T00:00:00Z" value={end} onChange={e=>setEnd(e.target.value)}/></label>
          <label>Observed predicate<input required value={predicate} onChange={e=>setPredicate(e.target.value)}/></label>
          <label>Measurement unit<input required value={unit} onChange={e=>setUnit(e.target.value)}/></label>
        </fieldset>
        {reports.map((r,index)=><fieldset key={index}><legend>{index===0?'Reported outcome occurred':'Reported outcome did not occur'}</legend>
          {(['reference','first','last','statement'] as const).map(key=>{
            const label=({reference:'Original report',first:'First line',last:'Last line',statement:'Reported observation'})[key]+' '+(index+1);
            const update=(value:string)=>setReports(rows=>rows.map((row,i)=>i===index?{...row,[key]:value}:row));
            return <label key={key}>{label}{key==='reference'?<select aria-label={label} required value={r[key]} onChange={e=>update(e.target.value)}><option value="">Choose exact attached source</option>{catalog?.sources.map((src,i)=><option key={src.reference} value={src.reference}>{src.caption} · source {i+1}</option>)}</select>:
              key==='statement'?<textarea aria-label={label} required maxLength={2048} value={r[key]} onChange={e=>update(e.target.value)}/>:<input aria-label={label} required inputMode="numeric" pattern="[0-9]+" value={r[key]} onChange={e=>update(e.target.value)}/>}</label>;
          })}</fieldset>)}</>}
        <button type="submit" disabled={busy}>Review feature membership</button>
      </form>}
    <button className="quiet" type="button" disabled={busy} onClick={back}>Cancel feature</button>
  </section>;
  return <section className="local-feature-membership" aria-label="Product features">
    <h3>Features</h3>
    {message&&<p role="alert">{message}</p>}
    {catalog?.partial&&<p>Partial catalog · More records may exist.</p>}
    {catalog?.features.map(feature=><button className="quiet" type="button" key={feature.feature} onClick={e=>void open(feature,e.currentTarget)}>{feature.title}</button>)}
    {catalog&&!catalog.features.length&&<p>No reviewed feature membership recorded.</p>}
    {catalog&&catalog.cases.length>=2&&<button type="button" onClick={e=>{opener.current=e.currentTarget;setMode('edit');}}>Define a feature</button>}
    {catalog&&catalog.cases.length<2&&<p>Record two accepted cases before defining a feature.</p>}
    {!catalog&&<button type="button" className="quiet" onClick={()=>void refresh(epoch.current)}>Refresh features</button>}
  </section>;
}
