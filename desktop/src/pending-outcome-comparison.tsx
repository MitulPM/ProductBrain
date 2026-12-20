import React, {useId,useLayoutEffect,useRef} from 'react';
import './approved-product-diff.css';

type Boundary = {
  owner_state:'recorded'|'none'|'unknown';
  owner_items:readonly string[];
};
export type PendingOutcomeProjection = {
  state:'pending-proposal-comparison';
  approved:{version:number;outcome:string;conditions:readonly Readonly<Record<string,string>>[]};
  proposal:{status:'not-approved';outcome:string};
  wording:'changed'|'unchanged';
  protections:Boundary & {proposal_preservation:'unverified'};
  exclusions:Boundary & {proposal_applicability:'unverified'};
  questions:Boundary & {proposal_resolution:'unverified'};
};
export type PendingOutcomeReview = {state:'draft-review-required';review_digest:string;comparison:PendingOutcomeProjection};
export type PendingOutcomeChoice = {choice:'use_proposal_in_draft';review_digest:string};
type Props = {name:string;onClose:()=>void;origin?:'owner-pasted'} & (
  | {result:{state:'unavailable'}|PendingOutcomeProjection; onUseInDraft?:never; saving?:never}
  | {result:PendingOutcomeReview;onUseInDraft?:(choice:PendingOutcomeChoice)=>void;saving?:boolean}
);

function OwnerBoundary({title,value,note}:{title:string;value:Boundary;note:string}){
  return <section className="approved-diff__section">
    <h5>{title}</h5>
    {value.owner_state==='recorded'?<ul>{value.owner_items.map((item,index)=><li key={index}>{item}</li>)}</ul>:
      <p>{value.owner_state==='none'?'The owner recorded none for this baseline.':'Not established in the approved baseline.'}</p>}
    <p className="approved-diff__limit">{note}</p>
  </section>;
}

/** Parent replaces the scoped result when authority changes and restores the opener on close.
 * A selection is intent only: the caller must revalidate, save and confirm via the owner lane.
 */
export function PendingOutcomeComparison(props:Props){
  const {name,onClose,result}=props;
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const review=result.state==='draft-review-required'?result:undefined;
  const comparison=result.state==='pending-proposal-comparison'?result:review?.comparison;
  const unavailable=!comparison;
  useLayoutEffect(()=>{heading.current?.focus();},[unavailable]);
  const choose=review && comparison?.wording==='changed' && props.onUseInDraft;
  return <section className="approved-diff" aria-labelledby={id} onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){
      event.preventDefault();event.stopPropagation();if(!props.saving)onClose();
    }
  }}>
    <header className="approved-diff__heading">
      <h4 id={id} tabIndex={-1} ref={heading}>Review proposed outcome</h4>
      <p>{name}</p>
    </header>
    {comparison?<>
      <section className="approved-diff__section">
        <h5>When the approved outcome applies</h5>
        <ul>{comparison.approved.conditions.map((condition,index)=><li key={index}>
          {Object.entries(condition).map(([key,value])=>key==='condition'?value:`${key}: ${value}`).join(' · ')}
        </li>)}</ul>
      </section>
      <dl className="approved-diff__pair">
        <div><dt>Approved baseline {comparison.approved.version}</dt><dd>{comparison.approved.outcome}</dd></div>
        <div><dt>{props.origin==='owner-pasted'?'Pasted wording · Not approved':'Proposed outcome · Not approved'}</dt><dd>{comparison.proposal.outcome}</dd></div>
      </dl>
      <p className="approved-diff__note">{comparison.wording==='unchanged'?'Same outcome wording. ':''}
        {props.origin==='owner-pasted'?'Source and customer impact haven’t been verified.':'Customer impact and proposal evidence haven’t been verified.'}</p>
      <OwnerBoundary title="Protected outcomes" value={comparison.protections} note="Whether the proposal preserves these outcomes is unverified."/>
      <OwnerBoundary title="Baseline exclusions" value={comparison.exclusions} note="The proposal’s applicability is unverified."/>
      <OwnerBoundary title="Open questions" value={comparison.questions} note="The proposal has not been verified to resolve these questions."/>
      {choose&&review&&<div className="approved-diff__section">
        <p id={id+'-effect'}>Replaces this outcome in the draft. The approved baseline stays unchanged.</p>
        <button type="button" aria-describedby={id+'-effect'} aria-disabled={props.saving||undefined}
          onClick={()=>{if(!props.saving)choose({choice:'use_proposal_in_draft',review_digest:review.review_digest});}}>Use in draft</button>
        {props.saving&&<p role="status">Checking the draft save…</p>}
      </div>}
    </>:<p role="status">This proposal can’t be reviewed for this saved case.</p>}
    <button type="button" className="quiet" disabled={props.saving} onClick={onClose}>{props.origin==='owner-pasted'?'Back to implementation packet':'Back to saved case'}</button>
  </section>;
}
