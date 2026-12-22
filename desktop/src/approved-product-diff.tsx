import type {PastedAdoptionInput} from './pasted-outcome-review';
import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './approved-product-diff.css';
import {LocalWhatIf} from './local-what-if';
import {ImplementationPacketPreview} from './implementation-packet-preview';

type Boundary={coverage:'recorded'|'none'|'unknown'; rows:{text:string}[]};
type Projection={state:'draft_comparison';product:string;case_id:string;coverage:'partial';
  accepted:{receipt:string;version:number};draft:{revision:number};
  outcomes:[{status:'outcome_changed'|'outcome_unchanged'|'unknown';reason:string|null;
    accepted:{outcome:string;conditions:Record<string,string>[]};proposed:{condition:string;outcome:string|null}}];
  protected:Boundary;excluded:Boundary;open_questions:Boundary;
  gaps:{kind:'dependencies'|'proposal_evidence'|'other_customer_outcomes';status:string}[]};
type SourceCorrection={draft:string;draft_receipt:string;original:{reference:string;start_line:number|null;end_line:number|null;text:string};replacement:{reference:string;text:string}};
type NeedsReview={source_correction?:SourceCorrection;state:'baseline_needs_review';product:string;case_id:string;draft_revision:number};
type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string};
const gaps={
  dependencies:'Dependencies and potential consequences have not been mapped.',
  proposal_evidence:'Evidence for the proposed outcome has not been verified.',
  other_customer_outcomes:'Other customer outcomes have not been classified.',
};
function DisclosedBoundary({value,heading,unknown,note,none}:{value:Boundary;heading:string;unknown:string;note:string;none?:string}){
  if(value.coverage==='none'&&!none)return null;
  return <section className="approved-diff__section"><h4>{heading}</h4>
    {value.coverage==='none'?<p>{none}</p>:value.coverage==='unknown'?<p>{unknown}</p>:<><ul>{value.rows.map((row,index)=><li key={index}>{row.text}</li>)}</ul>
      {note&&<p className="approved-diff__note">{note}</p>}</>}
  </section>;
}

type Citation={reference:string;start_line:number|null;end_line:number|null};
type Props={scope:Scope;name:string;citation:Citation;onClose:()=>void;onUsePastedOutcome?:(ticket:PastedAdoptionInput)=>void};

export function ApprovedProductDiff(props:Props){
  const {scope,citation}=props;
  // Nothing from the old comparison (including a nested draft action) is
  // visible while the next exact case, saved revision, or citation loads.
  const selection=JSON.stringify([scope.product,scope.draft,scope.case_id,scope.revision,scope.receipt,
    citation.reference,citation.start_line,citation.end_line]);
  return <SelectedProductDiff key={selection} {...props}/>;
}

type OtherCaseRow={case_id:string;name:string;state:'unknown'|'needs_review'|'compared';outcome?:Projection['outcomes'][0];protected?:Boundary};
type OtherCases={state:'other_saved_cases';product:string;draft:string;case_id:string;revision:number;receipt:string;total:number;rows:OtherCaseRow[]};
function OtherSavedCases({scope,baselineReceipt}:{scope:Scope;baselineReceipt:string}){
  const [state,setState]=useState<OtherCases|'pending'|'unavailable'>();
  const epoch=useRef(0);
  useEffect(()=>()=>{epoch.current++;},[]);
  async function load(){
    if(state){epoch.current++;setState(undefined);return;}
    const current=++epoch.current;
    setState('pending');
    try{
      const reply=await invoke<OtherCases|{state:'unavailable'}>('edit_draft',{operation:'read_other_saved_cases',value:{...scope,baseline_receipt:baselineReceipt}});
      if(epoch.current!==current)return;
      setState(reply.state==='other_saved_cases'&&reply.product===scope.product&&reply.draft===scope.draft&&reply.case_id===scope.case_id&&reply.revision===scope.revision&&reply.receipt===scope.receipt&&reply.rows.length<=10&&reply.total>=reply.rows.length?reply:'unavailable');
    }catch{if(epoch.current===current)setState('unavailable');}
  }
  return <section className="approved-diff__section">
    <button type="button" className="quiet" aria-expanded={!!state} onClick={()=>void load()}>{state?'Hide':'Compare'} other saved cases</button>
    {state==='pending'?<p role="status">Checking exact saved cases…</p>:state==='unavailable'?<p role="status">Current case comparisons are unavailable. No customer group has been classified.</p>:state&&<>
      <p>{state.rows.length} of {state.total} other saved cases. Matching wording does not verify unaffected customers or fulfilled protections.</p>
      {state.rows.map(row=><section key={row.case_id}><h5>{row.name.trim()||'Unnamed saved case'}</h5>
        {row.state==='compared'&&row.outcome&&row.protected?<><p>{row.outcome.status==='outcome_changed'?'Outcome wording changed.':row.outcome.status==='outcome_unchanged'?'Outcome wording unchanged; applicability unverified.':'Conditions or outcome not exactly comparable.'}</p>
          <dl className="approved-diff__pair"><div><dt>Approved outcome</dt><dd>{row.outcome.accepted.outcome}</dd></div><div><dt>Saved proposal</dt><dd>{row.outcome.proposed.outcome||'Not recorded'}</dd></div></dl>
          <DisclosedBoundary value={row.protected} heading="Recorded protections" unknown="Protections are unknown." none="No protections recorded for this baseline." note="Fulfillment is unverified."/>
        </>:<p>{row.state==='needs_review'?'Prior approval needs review.':'No verified matching approval. Effects unknown.'}</p>}
      </section>)}
    </>}
  </section>;
}

function SelectedProductDiff({scope,name,citation,onClose,onUsePastedOutcome}:Props){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const packetOpener=useRef<HTMLButtonElement>(null),returnToOpener=useRef(false);
  const [openPacket,setOpenPacket]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [correction,setCorrection]=useState<{key:string;source:SourceCorrection}>();
  const scopeKey=JSON.stringify([scope.product,scope.draft,scope.case_id,scope.revision,scope.receipt,refresh]);

  const [state,setState]=useState<Projection|'pending'|'unavailable'|'needs_review'>('pending');
  useLayoutEffect(()=>{
    if(openPacket||!returnToOpener.current)return;
    if(state==='pending'){heading.current?.focus();return;}
    returnToOpener.current=false;
    if(document.activeElement===heading.current)packetOpener.current?.focus();
  },[openPacket,state]);
  useEffect(()=>{
    let active=true;
    setCorrection(undefined);
    void invoke<Projection|NeedsReview|{state:'unavailable'}>('edit_draft',{operation:'read_local_product_diff',value:scope}).then(result=>{
      if(!active)return;
      if(result?.state==='baseline_needs_review'&&result.product===scope.product&&
        result.case_id===scope.case_id&&result.draft_revision===scope.revision){
        setState('needs_review');
        void invoke<NeedsReview>('edit_draft',{operation:'preview_diff_source_correction',value:scope}).then(detail=>{
          if(active&&detail?.state==='baseline_needs_review'&&detail.product===scope.product&&
            detail.case_id===scope.case_id&&detail.draft_revision===scope.revision&&
            detail.source_correction?.draft===scope.draft&&detail.source_correction.draft_receipt===scope.receipt)
            setCorrection({key:scopeKey,source:detail.source_correction});
        }).catch(()=>{}); // Compatible engines can show the original recovery message.
        return;
      }
      setState(result?.state==='draft_comparison'&&result.product===scope.product&&result.case_id===scope.case_id&&
        result.draft.revision===scope.revision&&result.outcomes.length===1&&result.coverage==='partial'?result:'unavailable');
    }).catch(()=>{if(active)setState('unavailable');});
    return ()=>{active=false;};
  },[scope.product,scope.draft,scope.case_id,scope.revision,scope.receipt,refresh,scopeKey]);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  if(openPacket&&typeof state!=='string')return <ImplementationPacketPreview onUsePastedOutcome={onUsePastedOutcome} name={name}
    selection={{product:scope.product,case_id:scope.case_id,baseline_receipt:state.accepted.receipt,
      baseline_version:state.accepted.version,citation,check_receipt:null}}
    onClose={()=>{
      setState('pending');setRefresh(value=>value+1);
      returnToOpener.current=true;setOpenPacket(false);
    }}/>;

  return <section className="approved-diff" aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <header className="approved-diff__heading"><h4 id={id} ref={heading} tabIndex={-1}>Product Diff</h4><p>{name}</p></header>
    {state==='pending'?<p role="status">Checking the approved baseline and saved proposal…</p>:
      state==='needs_review'?<>
        <p role="status">The previous approval can’t be verified against current evidence. Review the latest source before preparing a new baseline.</p>
        {correction?.key===scopeKey&&<details className="approved-diff__section">
          <summary>Does this source correction change the decision?</summary>
          <p>The previous approval cited the original below. The linked replacement is shown in full; no matching passage is assumed.</p>
          <h5>Original citation</h5>
          <p><code>{correction.source.original.reference}</code>{correction.source.original.start_line!==null&&
            ` · Lines ${correction.source.original.start_line}–${correction.source.original.end_line}`}</p>
          <pre role="region" aria-label="Original cited text" tabIndex={0} style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{correction.source.original.text}</pre>
          <h5>Linked replacement</h5>
          <p><code>{correction.source.replacement.reference}</code></p>
          <pre role="region" aria-label="Linked replacement text" tabIndex={0} style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{correction.source.replacement.text}</pre>
        </details>}
      </>:
      state==='unavailable'?<p role="status">No current approved baseline could be compared with this saved case.</p>:(()=>{
        const [outcome]=state.outcomes;
        return <>
          <p className="approved-diff__note">{outcome.status==='outcome_changed'?'The proposed outcome changes. The draft keeps the recorded condition.':
            outcome.status==='outcome_unchanged'?'The draft keeps the recorded condition and outcome wording.':
            outcome.reason==='proposal_outcome_not_recorded'?'The proposed outcome is not recorded.':'Customer conditions differ or cannot be compared.'}</p>
          {outcome.status!=='unknown'&&outcome.proposed.condition&&<p>{outcome.proposed.condition}</p>}
          <p className="approved-diff__limit">Customer applicability and proposal evidence have not been verified.</p>
          <dl className="approved-diff__pair">
            <div><dt>Approved baseline {state.accepted.version}</dt><dd>{outcome.accepted.outcome}</dd>
              {outcome.status==='unknown'&&outcome.accepted.conditions.map((group,index)=>
                <dd className="approved-diff__condition" key={index}><p>{Object.entries(group).map(([field,value])=>field==='condition'?value:`${field}: ${value}`).join(' · ')}</p></dd>)}
            </div>
            <div><dt>Proposed · Draft {state.draft.revision}</dt><dd>{outcome.proposed.outcome?.trim()||'Not recorded'}</dd>
              {outcome.status==='unknown'&&<dd className="approved-diff__condition"><p>{outcome.proposed.condition.trim()||'Condition not recorded'}</p></dd>}
            </div>
          </dl>
          <DisclosedBoundary value={state.protected} heading="Protected outcomes" unknown="Existing protections are unknown." none="The owner identified no protections for this baseline."
            note="Whether the proposal preserves these outcomes is unverified."/>
          <DisclosedBoundary value={state.excluded} heading="Excluded from the baseline" unknown="Exclusions are unknown." none="The owner identified no exclusions. Other customer effects are still unverified."
            note="An exclusion is not proof that a customer is unaffected."/>
          <DisclosedBoundary value={state.open_questions} heading="Open questions" unknown="Unresolved questions have not been determined." note=""/>
          <section className="approved-diff__section"><h4>Not established</h4><ul>
            {state.gaps.map(gap=><li key={gap.kind}>{gaps[gap.kind]}</li>)}</ul></section>
          <p className="approved-diff__note">Read-only comparison. The proposed change is not approved.</p>
          <button className="quiet" type="button" ref={packetOpener} onClick={()=>setOpenPacket(true)}>Preview approved implementation packet</button>
          <LocalWhatIf key={scopeKey+state.accepted.receipt} scope={scope} receipt={state.accepted.receipt}/>
          <OtherSavedCases key={scopeKey+state.accepted.receipt} scope={scope} baselineReceipt={state.accepted.receipt}/>
        </>;
      })()}
    <button className="quiet" type="button" onClick={onClose}>Close Product Diff</button>
  </section>;
}
