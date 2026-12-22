import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';
import {ProductStatementHistory} from "./product-statement-history";

type Category='purpose'|'goal';
type Source={reference:string;source_id:string;caption:string;lines:number};
type Citation=Omit<Source,'lines'>&{start_line:number;end_line:number;digest:string;revision_digest:string;quote:string};
type Current={state:'unknown'}|{state:'needs_review'|'revoked';receipt:string}|
 {state:'approved_statement';receipt:string;category:Category;citation:Citation;effective_from:string;recorded_at:string;reason:string;measured_outcome:'not_checked'};
type View={state:'product_statements';product:string;purpose:Current;goal:Current};
type Sources={state:'statement_sources';product:string;rows:Source[];partial:boolean};
type Review={state:'review_required';review_digest:string;decision:{product:string;category:Category;operation:'approve'|'supersede'|'revoke';previous:string|null;reason:string;effective_from:string;citation:Citation|null}};
type Edit={category:Category;operation:Review['decision']['operation'];previous:string|null;source:string;start:string;end:string;reason:string;effective:string};
type Exact={category:Category;receipt:string;citation:Citation;effective:string;recorded:string;reason:string;ready:boolean;failed?:boolean};
const displayUtc=(value:string)=>value.replace('T',' · ').replace(/Z$/,' UTC');
const title=(category:Category)=>category==='purpose'?'Purpose':'Goal';
const nonce=()=>crypto.randomUUID().replaceAll('-','');
async function owner<T>(operation:string,value:unknown):Promise<T|undefined>{
 try{return await invoke<T>('edit_draft',{operation,value});}catch{return;}
}
async function current(product:string){
 const view=await owner<View>('read_product_statements',{product});
 if(view?.state==='product_statements'&&view.product===product&&view.purpose&&view.goal)return view;
}
const same=(view:View|undefined,category:Category,receipt:string,citation:Citation)=>{
 const row=view?.[category];return row?.state==='approved_statement'&&row.receipt===receipt&&
 row.citation.reference===citation.reference&&row.citation.source_id===citation.source_id&&
 row.citation.start_line===citation.start_line&&row.citation.end_line===citation.end_line&&
 row.citation.digest===citation.digest;
};

export function ProductStatements({product}:{product:string}){
 const id=useId(),head=useRef<HTMLHeadingElement>(null),detail=useRef<HTMLHeadingElement>(null);
 const epoch=useRef(0),pending=useRef<Review|undefined>(undefined),returnTo=useRef<string|null>(null),openers=useRef(new Map<string,HTMLButtonElement>());
 const [view,setView]=useState<View>(),[loading,setLoading]=useState(true),[edit,setEdit]=useState<Edit>(),
 [sources,setSources]=useState<Sources>(),[review,setReview]=useState<Review>(),[exact,setExact]=useState<Exact>(),
 [busy,setBusy]=useState(false),[message,setMessage]=useState('');
 const [attempt,setAttempt]=useState(0);
 const reload=()=>{setView(undefined);setLoading(true);setAttempt(x=>x+1);};
 const declineReview=(candidate:Review)=>owner<{state:string}>('decline_product_statement',
   {product,category:candidate.decision.category,review_digest:candidate.review_digest});
 useEffect(()=>{
  const seq=++epoch.current;
  void current(product).then(result=>{if(seq===epoch.current){setView(result);setLoading(false);}});
  return ()=>{epoch.current++;if(pending.current){void declineReview(pending.current);pending.current=undefined;}};
 },[product,attempt]);
 useLayoutEffect(()=>{if(edit||review||exact)detail.current?.focus();},[Boolean(edit),Boolean(review),Boolean(exact)]);
 useLayoutEffect(()=>{if(!edit&&!exact&&!loading&&returnTo.current){
  const key=returnTo.current;returnTo.current=null;(openers.current.get(key)??head.current)?.focus();
 }},[edit,exact,loading,view]);
 const openerRef=(key:string)=>(node:HTMLButtonElement|null)=>{if(node)openers.current.set(key,node);else openers.current.delete(key);};
 async function begin(category:Category,operation:Edit['operation']){
  const row=view?.[category];if(!row)return;
  returnTo.current=category+(operation==='revoke'?':revoke':':record');setMessage('');setSources(undefined);
  const seed:Edit={category,operation,previous:'receipt' in row?row.receipt:null,source:'',start:'1',end:'1',
    reason:'',effective:new Date().toISOString()};setEdit(seed);
  if(operation==='revoke')return;
  const seq=++epoch.current;
  const result=await owner<Sources>('list_product_statement_sources',{product});
  if(seq!==epoch.current)return;
  if(result?.state==='statement_sources'&&result.product===product&&Array.isArray(result.rows)&&result.rows.length<=20)setSources(result);
  else setMessage('Saved sources could not be checked.');
 }
 async function leave(){
  if(busy)return;
  epoch.current++;
  if(pending.current){const candidate=pending.current;pending.current=undefined;void declineReview(candidate);}
  setReview(undefined);setEdit(undefined);setExact(undefined);setMessage('');reload();
 }
 async function prepare(){
  if(!edit||busy)return;
  const selected=sources?.rows.find(s=>s.reference===edit.source);
  const start=Number(edit.start),end=Number(edit.end);
  const locator=edit.operation==='revoke'?null:selected?{reference:selected.reference,source_id:selected.source_id,start_line:start,end_line:end}:undefined;
  if(locator===undefined||locator!==null&&(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<1||end<start||end>(selected?.lines??0))
    ||!edit.reason.trim()||!edit.effective.trim()){setMessage('Choose exact source lines, a reason and an effective UTC time.');return;}
  const seq=++epoch.current;setBusy(true);setMessage('');
  const reply=await owner<Review>('prepare_product_statement',{product,category:edit.category,operation:edit.operation,
     previous:edit.previous,reason:edit.reason,effective_from:edit.effective,locator});
  if(seq!==epoch.current){if(reply?.state==='review_required')void declineReview(reply);return;}
  setBusy(false);
  if(reply?.state!=='review_required'||reply.decision.product!==product||reply.decision.category!==edit.category||
     reply.decision.operation!==edit.operation||reply.decision.previous!==edit.previous||
     reply.decision.reason!==edit.reason||reply.decision.effective_from!==edit.effective||
     (locator===null?reply.decision.citation!==null:!reply.decision.citation||
      reply.decision.citation.reference!==locator.reference||reply.decision.citation.source_id!==locator.source_id||
      reply.decision.citation.start_line!==locator.start_line||reply.decision.citation.end_line!==locator.end_line)){
    setMessage('This review is no longer available. Reopen Product and check the current source.');return;
  }
  pending.current=reply;setReview(reply);
 }
 async function confirm(){
  if(!review||busy)return;
  const seq=++epoch.current;setBusy(true);setMessage('');
  const reply=await owner<{state:string;receipt?:string}>('confirm_product_statement',{
    product,category:review.decision.category,review_digest:review.review_digest,attempt:nonce(),
    choice:'confirm_reviewed_product_statement'});
  if(seq!==epoch.current)return;
  pending.current=undefined;setBusy(false);setReview(undefined);setEdit(undefined);
  setMessage(reply?.state==='recorded'?'Owner decision recorded.':'Could not confirm this review. Check current product intent before trying again.');
  reload();
 }
 async function openSource(category:Category,row:Extract<Current,{state:'approved_statement'}>){
  returnTo.current=category+':source';setMessage('');const seq=++epoch.current;
  const seed:Exact={category,receipt:row.receipt,citation:row.citation,effective:row.effective_from,recorded:row.recorded_at,reason:row.reason,ready:false};setExact(seed);
  const fail=()=>{if(seq===epoch.current)setExact({...seed,failed:true});};
  if(!same(await current(product),category,row.receipt,row.citation)||seq!==epoch.current)return fail();
  const c=row.citation;
  const result=await readExactEvidence({reference:c.reference,startLine:c.start_line,endLine:c.end_line},c.source_id);
  if(seq!==epoch.current||result.state!=='passage')return fail();
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(result.exact.exact))),x=>x.toString(16).padStart(2,'0')).join('');
  if(hash!==c.digest||result.exact.exact!==c.quote||!same(await current(product),category,row.receipt,c)||seq!==epoch.current)return fail();
  setExact({...seed,ready:true});
 }
 return <section className="product-statements" aria-labelledby={id} onKeyDown={event=>{
  if(event.key==='Escape'&&(edit||exact)){event.preventDefault();event.stopPropagation();void leave();}
 }}>
  <h3 id={id} ref={head} tabIndex={-1}>Product intent</h3>
  {message&&<p role="status">{message}</p>}
  {exact?<section aria-label="Exact product statement source">
    <h4 tabIndex={-1} ref={detail}>{title(exact.category)} source</h4>
    {exact.failed?<p role="status">The current source or owner receipt changed. No replacement wording was opened.</p>:
      !exact.ready?<p role="status">Checking source and approval…</p>:<>
       <p>{exact.citation.caption} · lines {exact.citation.start_line}–{exact.citation.end_line}</p>
       <pre role="region" tabIndex={0} aria-label="Exact product statement text">{exact.citation.quote}</pre>
       <details className="product-statements__receipt"><summary>Owner approval</summary>
        <dl><dt>Reason</dt><dd>{exact.reason}</dd><dt>Effective from</dt><dd><time dateTime={exact.effective}>{displayUtc(exact.effective)}</time></dd>
         <dt>Recorded at</dt><dd><time dateTime={exact.recorded}>{displayUtc(exact.recorded)}</time></dd><dt>Receipt</dt><dd><code>{exact.receipt}</code></dd></dl>
       </details>
      </>}
    <button type="button" className="quiet" onClick={()=>void leave()}>Return to product intent</button>
  </section>:edit?<section aria-label={review?'Review product statement':'Prepare product statement'}>
    <h4 ref={detail} tabIndex={-1}>{review?'Review '+title(edit.category).toLowerCase():edit.operation==='revoke'?'Withdraw '+title(edit.category).toLowerCase():'Record '+title(edit.category).toLowerCase()}</h4>
    {review?<><p>{review.decision.category==='goal'?'Goal · not a measured result':'Purpose · approved wording only'}</p>
      {review.decision.citation?<><p>{review.decision.citation.caption} · lines {review.decision.citation.start_line}–{review.decision.citation.end_line}</p>
       <pre role="region" tabIndex={0} aria-label="Proposed exact source wording">{review.decision.citation.quote}</pre></>:<p>Withdraw this exact recorded statement from current product intent. Its original history is kept.</p>}
      <dl><dt>Reason</dt><dd><span role="group" aria-label="Reviewed statement reason">{review.decision.reason}</span></dd>
        <dt>Effective from (UTC)</dt><dd><span role="group" aria-label="Reviewed effective UTC"><time dateTime={review.decision.effective_from}>{displayUtc(review.decision.effective_from)}</time></span></dd></dl>
      <p>Does not change case approvals or establish an observed outcome.</p>
      <div className="product-statements__actions product-statements__review-actions"><button type="button" disabled={busy} onClick={()=>void confirm()}>Confirm {review.decision.operation==='revoke'?'withdrawal':'product statement'}</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>void leave()}>Decline review</button></div>
    </>:<form onSubmit={event=>{event.preventDefault();void prepare();}}>
      {edit.operation!=='revoke'&&<>
       <label>Saved source<select aria-label="Saved source" disabled={!sources||!sources.rows.length} value={edit.source} onChange={e=>setEdit({...edit,source:e.target.value,start:'1',end:'1'})} required>
        <option value="">Choose exact retained source</option>
        {sources?.rows.map((source,index)=><option key={source.reference} value={source.reference}>{source.caption} · source {index+1} · {source.lines} lines</option>)}
       </select></label>
       {sources?.partial&&<p>Recent checked sources only. Older, corrected or unavailable revisions are not listed.</p>}
       <div className="product-statements__range"><label>Start line<input aria-label="Start line" type="number" min="1" required value={edit.start} onChange={e=>setEdit({...edit,start:e.target.value})}/></label>
       <label>End line<input aria-label="End line" type="number" min="1" required value={edit.end} onChange={e=>setEdit({...edit,end:e.target.value})}/></label></div>
      </>}
      <label>Reason for {edit.operation==='revoke'?'withdrawal':'recording'}<textarea aria-label={edit.operation==='revoke'?'Reason for withdrawal':'Reason for recording'} required maxLength={512} value={edit.reason} onChange={e=>setEdit({...edit,reason:e.target.value})}/></label>
      <label>Effective from (UTC)<input aria-label="Effective from (UTC)" required value={edit.effective} onChange={e=>setEdit({...edit,effective:e.target.value})}/></label>
      <div className="product-statements__actions"><button type="submit" disabled={busy}>Review {edit.operation==='revoke'?'withdrawal':'exact statement'}</button>
      <button type="button" className="quiet" disabled={busy} onClick={()=>void leave()}>Cancel</button></div>
    </form>}
  </section>:loading?<p role="status">Checking current product intent…</p>:!view?<><p role="status">Product intent could not be checked.</p><button type="button" className="quiet" onClick={reload}>Refresh product intent</button></>:
  <div className="product-statements__rows">{(['purpose','goal'] as const).map(category=>{
   const row=view[category];return <article key={category}><h4>{title(category)}</h4>
    {row.state==='approved_statement'?<><p className="product-statements__quote">{row.citation.quote}</p>
      <p>{category==='goal'?'Owner-recorded goal · no observed result established':'Owner-recorded purpose'}</p>
      </>:
     <p>{row.state==='needs_review'?'Source changed or could not be verified. Current wording is unknown.':row.state==='revoked'?'Withdrawn. No current statement established.':'Not recorded.'}{category==='goal'?' No observed result established.':''}</p>}
    <div className="product-statements__actions">
     {row.state==='approved_statement'&&<button type="button" className="quiet" aria-label={'Read '+category+' source'} ref={openerRef(category+':source')} onClick={()=>void openSource(category,row)}>Read source</button>}
     <button type="button" className="quiet" aria-label={(row.state==='unknown'?'Record ':'Review new ')+category} ref={openerRef(category+':record')} onClick={()=>void begin(category,row.state==='unknown'?'approve':'supersede')}>
      {row.state==='unknown'?'Record '+category:'Review change'}</button>
     {row.state!=='unknown'&&row.state!=='revoked'&&<button type="button" className="quiet" aria-label={'Withdraw '+category} ref={openerRef(category+':revoke')} onClick={()=>void begin(category,'revoke')}>Withdraw</button>}
    </div>
    {row.state!=='unknown'&&<ProductStatementHistory product={product} category={category}/>}
   </article>;
  })}</div>}
 </section>;
}
