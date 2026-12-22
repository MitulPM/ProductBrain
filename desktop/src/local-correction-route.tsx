import {useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string};
type Earlier={reference:string;start_line:number|null;end_line:number|null;text:string};
type Latest={reference:string;text:string};
type Deferral={event:string;pin:string;deferred:boolean;earlier_deferral?:{recorded:string}};
type Route={state:'correction_route';scope:Scope;previous_receipt:string;approved_recorded_at:string;
 original:Earlier;replacement:Latest;source_revision_dates:'not_recorded';materiality:'unknown';
 related:{id:string;name:string;prior_receipt:string;approved_recorded_at:string;original_lines:{start_line:number|null;end_line:number|null}}[];
 scope_partial:boolean;current_draft_case:boolean;deferral:Deferral|null};

const receipt=(value:unknown)=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value);
const hex=(value:unknown)=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const utc=(value:string)=>value.replace('T',' · ').replace(/Z$/,' UTC');
type Input={scope:Scope;original:Earlier;replacement:Latest;onRevise?:()=>boolean};
async function read(input:Input):Promise<Route|undefined>{
 try{
  const r=await invoke<Route>('edit_draft',{operation:'read_correction_route',value:input.scope});
  if(r?.state!=='correction_route'||!Object.entries(input.scope).every(([k,v])=>r.scope?.[k as keyof Scope]===v)||
   !receipt(r.previous_receipt)||typeof r.approved_recorded_at!=='string'||
   r.materiality!=='unknown'||r.source_revision_dates!=='not_recorded'||!Array.isArray(r.related)||r.related.length>10||
   Object.entries(input.original).some(([k,v])=>r.original?.[k as keyof Earlier]!==v)||
   Object.entries(input.replacement).some(([k,v])=>r.replacement?.[k as keyof Latest]!==v)||
   r.related.some(row=>!receipt(row.id)||!receipt(row.prior_receipt)||row.id===input.scope.case_id||
                      typeof row.name!=='string'||typeof row.approved_recorded_at!=='string'||!row.original_lines)||
   (r.deferral!==null&&(!r.current_draft_case||!hex(r.deferral.event)||!hex(r.deferral.pin)||typeof r.deferral.deferred!=='boolean')))return;
  return r;
 }catch{return;}
}

export function LocalCorrectionRoute(input:Input){
 const [state,setState]=useState<Route>(),[loading,setLoading]=useState(true),[confirm,setConfirm]=useState(false),
  [pending,setPending]=useState(false),[feedback,setFeedback]=useState('');
 const epoch=useRef(0),busy=useRef(false);
 useEffect(()=>{
  const key=++epoch.current;
  void read(input).then(reply=>{if(key===epoch.current){setState(reply);setLoading(false);}});
  return ()=>{epoch.current++;};
 },[]);
 async function decide(choice:'revise'|'defer'){
  if(!state||busy.current||!state.current_draft_case||(choice==='defer'&&(!confirm||!state.deferral||state.deferral.deferred)))return;
  const key=++epoch.current;
  busy.current=true;setPending(true);setFeedback('');
  try{
   const fresh=await read(input);
   if(key!==epoch.current)return;
   if(!fresh||fresh.previous_receipt!==state.previous_receipt||!fresh.current_draft_case){
    setState(undefined);setFeedback('This correction changed. Reopen Product Diff to review the exact latest source.');return;
   }
   if(choice==='revise'){
    if(!input.onRevise?.())setFeedback('The saved case changed. Open its current draft before editing.');
    return;
   }
   const event=state.deferral;
   if(!event||fresh.deferral?.event!==event.event||fresh.deferral?.pin!==event.pin||fresh.deferral.deferred){
    setState(undefined);setFeedback('The correction changed. Nothing was deferred.');return;
   }
   const result=await invoke<{state:string}>('edit_draft',{operation:'defer_current_correction',
    value:{choice:'defer',event:event.event,pin:event.pin,attempt:crypto.randomUUID().replaceAll('-',''),until:null}});
   if(key!==epoch.current)return;
   const current=await read(input);
   if(key!==epoch.current)return;
   setState(current);
   setFeedback(result.state==='recorded'&&current?.deferral?.deferred
    ?'Correction deferral recorded. The prior approval still needs review.'
    :'Could not verify this deferral. Review the current correction before retrying.');
  }catch{if(key===epoch.current)setFeedback('Could not verify this action. Reopen the correction before retrying.');}
  finally{busy.current=false;if(key===epoch.current){setPending(false);setConfirm(false);}}
 }
 if(loading)return <p role="status">Checking the linked decisions…</p>;
 return <section aria-label="Exact correction routing">
  {feedback&&<p role="status">{feedback}</p>}
  {!state?<p>Exact case links are unavailable. Whether other cases are affected is unknown.</p>:<>
   <p>Earlier approval recorded <time dateTime={state.approved_recorded_at}>{utc(state.approved_recorded_at)}</time>. Source revision dates were not recorded.</p>
   <p>Whether the correction changes the decision is unknown. A citation link is not proof of impact.</p>
   <details><summary>Previous approval receipt</summary><code>{state.previous_receipt}</code></details>
   {state.related.length>0&&<section aria-label="Other saved cases that cited this source">
    <h5>Other saved cases that cited this source</h5>
    <ul>{state.related.map(row=><li key={row.id}><strong>{row.name||'Unnamed saved case'}</strong>
     {row.original_lines.start_line!==null&&<> · original lines {row.original_lines.start_line}–{row.original_lines.end_line}</>}
     <details><summary>Historical approval</summary>
      <time dateTime={row.approved_recorded_at}>{utc(row.approved_recorded_at)}</time> · <code>{row.prior_receipt}</code>
     </details></li>)}</ul>
   </section>}
   <p>{state.scope_partial?'Only the first 10 other saved cases were checked. ':''}No conclusion about unlisted customer groups.</p>
   {!state.current_draft_case?<p>Open this case as the active saved draft before revising or deferring.</p>:<>
    {input.onRevise&&<button type="button" className="quiet" disabled={pending} onClick={()=>void decide('revise')}>Open saved draft to revise</button>}
    {state.deferral?.deferred?<p>This exact correction is deferred until it changes. The prior approval still needs review.</p>:
     state.deferral&&(confirm?<><p>Defer this exact correction until it changes? Nothing is approved.</p>
      <button type="button" disabled={pending} onClick={()=>void decide('defer')}>Confirm deferral in comparison</button>
      <button type="button" disabled={pending} onClick={()=>setConfirm(false)}>Cancel deferral</button></>:
      <button type="button" className="quiet" disabled={pending} onClick={()=>setConfirm(true)}>Defer linked correction</button>)}
   </>}
  </>}
 </section>;
}
