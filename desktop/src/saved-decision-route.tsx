import React,{useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {SavedCaseReview,type SavedCaseReviewBasis} from './saved-case-review';
import {readDraftAdoptionRecord,sameDraftAdoptionBody} from './draft-adoption-reconciliation';
import {listRetained} from './workspace-evidence';
import {exactSavedDecisionRequest,type WorkspaceRoute} from './workspace-navigation';

export type SavedDecisionSnapshot=NonNullable<ReturnType<typeof readDraftAdoptionRecord>>;

export async function readScopedSavedDraft(product:string,draft:string):Promise<SavedDecisionSnapshot|undefined>{
  try{
    const response=readDraftAdoptionRecord(await invoke('edit_draft',{operation:'read_draft',value:{product,draft,mode:'latest_saved'}}));
    if(response?.product!==product||response.draft!==draft||response.body.cases.length>50)return;
    return response;
  }catch{return;}
}
/** The route is a locator, not authority. Resolve only this current saved
 * draft, never a historical revision or another similarly named case. */
export async function readExactSavedDecision(route:WorkspaceRoute,draft:string,signal:AbortSignal):Promise<SavedDecisionSnapshot|undefined>{
  const target=exactSavedDecisionRequest(route);
  if(!target||signal.aborted)return;
  const current=await readScopedSavedDraft(target.product,draft);
  if(!current||signal.aborted||(target.revision!==undefined&&target.revision!==current.revision))return;
  const selected=current.body.cases.find(row=>row.id===target.case_id);
  if(!selected)return;
  const expected={product:target.product,draft,revision:current.revision,receipt:current.receipt,case_id:target.case_id};
  try{
    const result=await invoke<{state:string;record?:{product:string;draft:string;revision:number;receipt:string;title:string;
      case:typeof selected}}>('edit_draft',{operation:'read_draft',value:expected});
    if(signal.aborted||result.state!=='saved_case'||!result.record)return;
    const saved=result.record,row=saved.case;
    if(saved.product!==expected.product||saved.draft!==expected.draft||saved.revision!==expected.revision||
      saved.receipt!==expected.receipt||saved.title!==current.body.title||row?.id!==selected.id||
      row.name!==selected.name||row.condition!==selected.condition||row.outcome!==selected.outcome)return;
    return current;
  }catch{return;}
}

export function RequestedDecision({route,draft,visible,onClose}:{route:WorkspaceRoute;draft:string;visible:boolean;onClose:()=>void}){
  const [basis,setBasis]=useState<SavedCaseReviewBasis>(),[sources,setSources]=useState<NonNullable<Awaited<ReturnType<typeof listRetained>>>['rows']>([]);
  const [state,setState]=useState<'loading'|'ready'|'unavailable'>('loading');
  const heading=useRef<HTMLHeadingElement>(null);
  useLayoutEffect(()=>{
    const controller=new AbortController();
    setBasis(undefined);setSources([]);setState('loading');
    if(visible){
      heading.current?.focus();
      void (async()=>{
        const first=await readExactSavedDecision(route,draft,controller.signal);
        if(controller.signal.aborted)return;
        if(!first){setState('unavailable');return;}
        const retained=await listRetained(route.product);
        if(controller.signal.aborted)return;
        // No late evidence or newly saved revision can authorize the old case
        // merely because the user's original search result is still rendered.
        const confirmed=await readExactSavedDecision({...route,revision:String(first.revision)},draft,controller.signal);
        if(controller.signal.aborted)return;
        if(!confirmed||confirmed.receipt!==first.receipt||!sameDraftAdoptionBody(confirmed.body,first.body)){
          setState('unavailable');return;
        }
        setSources(retained?.rows??[]);setBasis(confirmed);setState('ready');
      })().catch(()=>{if(!controller.signal.aborted)setState('unavailable');});
    }
    return()=>controller.abort();
  },[route.product,route.object,route.revision,route.caseId,route.locator,draft,visible]);
  if(!visible)return null;
  if(state==='ready'&&basis&&route.object)return <SavedCaseReview basis={basis} lockedCaseId={route.object}
    readOnlyRoute availableSources={sources} visible={visible} onClose={onClose} onReload={()=>false}/>;
  return <section aria-label="Requested saved case">
    <h2 ref={heading} tabIndex={-1}>Saved case</h2>
    <p role={state==='unavailable'?'alert':'status'}>{state==='unavailable'
      ?'This exact saved case or revision is unavailable. No other case was opened.'
      :'Checking the exact saved case…'}</p>
    <button type="button" className="quiet" onClick={onClose}>Return to previous view</button>
  </section>;
}
