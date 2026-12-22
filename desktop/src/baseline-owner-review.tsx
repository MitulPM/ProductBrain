import React,{useId,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import { EvidenceCitationDetails } from './evidence-citation-details';
import { evidenceCaption } from './evidence-library-model';
import {
  emptyBaselineForm, prepareOwnerBaseline, conditionDimensions, validOwnerBaselineBasis,
  type OwnerBaselineBasis,type OwnerBaselineForm,type OwnerBaselinePreview,type DeclaredValue,
} from './baseline-owner-review-model';
import './baseline-owner-review.css';

type Props={
  basis:OwnerBaselineBasis;
  onClose:()=>void;
  /** This is preview data, never a write capability. Parent supplies the real, authorized action. */
  renderApprovalAction?:(preview:OwnerBaselinePreview)=>ReactNode;
  pendingApproval?:boolean;
};
const fields=[
  ['protections','What must stay true'],
  ['exclusions','Who or what is excluded'],
  ['questions','Unresolved questions'],
] as const;
const display=(value:DeclaredValue)=>value.kind==='recorded'?value.text:value.kind==='none'?'None identified':'Unknown';

export function BaselineOwnerReview(props:Props) {
  const {product,draft,revision,receipt,saved,evidence}=props.basis;
  return <ReviewForm key={JSON.stringify([product,draft,revision,receipt,saved.id,
    saved.condition,saved.outcome,evidence.sourceId,evidence.reference,evidence.startLine,evidence.endLine,evidence.quote])} {...props}/>;
}
function ReviewForm({basis,onClose,renderApprovalAction,pendingApproval=false}:Props) {
  const panelId=useId(), heading=useRef<HTMLHeadingElement>(null);
  const previewHeading=useRef<HTMLHeadingElement>(null), formHeading=useRef<HTMLHeadingElement>(null);
  const error=useRef<HTMLParagraphElement>(null), returnToForm=useRef(false);
  const [form,setForm]=useState(emptyBaselineForm);
  const [preview,setPreview]=useState<OwnerBaselinePreview>();
  const [problem,setProblem]=useState<{field:string;message:string}>();
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useLayoutEffect(()=>{
    if(preview)previewHeading.current?.focus();
    else if(problem)error.current?.focus();
    else if(returnToForm.current){returnToForm.current=false;formHeading.current?.focus();}
  },[preview,problem]);

  function update(values:Partial<OwnerBaselineForm>) {
    setForm(last=>({...last,...values}));setProblem(undefined);
  }
  const valid=validOwnerBaselineBasis(basis);
  return <section className="baseline-owner-review" aria-labelledby={panelId}
    onKeyDown={event=>{
      if(event.key==='Escape'&&!event.defaultPrevented&&!pendingApproval){
        event.preventDefault();onClose();
      }
    }}>
    <header><h3 ref={heading} tabIndex={-1} id={panelId}>Prepare a baseline</h3>
      <p>Draft revision {basis.revision} · Not approved</p></header>
    {!valid ? <p role="alert">Review a saved condition, outcome and readable exact citation first.</p> : <>
      <dl className="baseline-owner-review__case">
        <dt>Case</dt><dd>{basis.saved.name||'Unnamed case'}</dd>
        <dt>When it applies</dt><dd>{basis.saved.condition}</dd>
        <dt>Intended outcome</dt><dd>{basis.saved.outcome}</dd>
      </dl>
      <details><summary>Source wording</summary>
        <p>{evidenceCaption(basis.evidence.caption,basis.evidence.reference)}
          {basis.evidence.startLine===undefined?' · Whole source':` · Lines ${basis.evidence.startLine}–${basis.evidence.endLine}`}</p>
        <pre tabIndex={0}>{basis.evidence.quote}</pre>
        <EvidenceCitationDetails reference={basis.evidence.reference} />
      </details>
      {preview?<section aria-labelledby={panelId+'-summary'}>
        <h4 ref={previewHeading} id={panelId+'-summary'} tabIndex={-1}>Review before approving</h4>
        <p>This would become the reference for comparing later changes. It does not run a check or publish anything.</p>
        <dl>
          {preview.structuredConditions&&<><dt>Original condition wording</dt><dd>{basis.saved.condition}</dd><dt>Exact customer scope</dt><dd>{Object.entries(preview.structuredConditions).map(([k,v])=>k+': '+v).join(' · ')}</dd></>}
          {fields.map(([key,label])=><React.Fragment key={key}><dt>{label}</dt><dd>{display(preview[key])}</dd></React.Fragment>)}
          <dt>Applies from (UTC)</dt><dd>{preview.effectiveFrom}</dd>
          <dt>Stops applying</dt><dd>{preview.effectiveUntil.kind==='date'?preview.effectiveUntil.utc:
            preview.effectiveUntil.kind==='open'?'No planned end':'Unknown'}</dd>
        </dl>
        <button type="button" className="quiet" disabled={pendingApproval}
          onClick={()=>{returnToForm.current=true;setPreview(undefined);}}>Back to edit</button>
        {renderApprovalAction?renderApprovalAction(preview):<p role="status">Preview only. Nothing was approved.</p>}
      </section>:<form noValidate onSubmit={event=>{
        event.preventDefault();
        const result=prepareOwnerBaseline(basis,form);
        if(result.ok){setProblem(undefined);setPreview(result.preview);}
        else setProblem(result);
      }}>
        <h4 ref={formHeading} tabIndex={-1}>Set the boundaries</h4>
        {problem&&<p role="alert" ref={error} tabIndex={-1} id={panelId+'-error'}>{problem.message}</p>}
        <details><summary>Specify comparable customer conditions (optional)</summary>
          <p>Use exact customer labels only when known. This replaces the free-text scope for comparisons, but keeps the original draft wording in the approval. Nothing is inferred.</p>
          {conditionDimensions.map(dimension=><div className="draft-field" key={dimension}>
            <label id={panelId+'-condition-'+dimension+'-label'} htmlFor={panelId+'-condition-'+dimension}>{dimension[0].toUpperCase()+dimension.slice(1)}</label>
            <input id={panelId+'-condition-'+dimension} aria-labelledby={panelId+'-condition-'+dimension+'-label'} maxLength={256}
              value={form.structuredConditions?.[dimension]??''} onChange={event=>update({structuredConditions:{...form.structuredConditions,[dimension]:event.target.value}})} /></div>)}
        </details>
        {fields.map(([key,label])=><fieldset key={key}>
          <legend>{label}</legend>
          <div className="draft-field"><label htmlFor={panelId+'-'+key+'-kind'}>What is recorded</label>
          <select id={panelId+'-'+key+'-kind'} aria-label={'What is recorded: '+label} aria-invalid={problem?.field===key||undefined}
            aria-describedby={problem?.field===key?panelId+'-error':undefined}
            value={form[key].kind} onChange={event=>update({[key]:{...form[key],kind:event.target.value as OwnerBaselineForm[typeof key]['kind']}})}>
            <option value="">Choose what you know</option>
            <option value="recorded">Write it down</option>
            <option value="none">None identified</option>
            <option value="unknown">Unknown</option>
          </select></div>
          {form[key].kind==='recorded'&&<div className="draft-field">
            <label id={panelId+'-'+key+'-text-label'} htmlFor={panelId+'-'+key+'-text'}>{label}</label>
            <textarea id={panelId+'-'+key+'-text'} aria-labelledby={panelId+'-'+key+'-text-label'} maxLength={2048}
              value={form[key].text} onChange={event=>update({[key]:{...form[key],text:event.target.value}})} /></div>}
        </fieldset>)}
        <fieldset>
          <legend>When this baseline applies</legend>
          <div className="draft-field">
          <label id={panelId+'-starts-label'} htmlFor={panelId+'-starts'}>Applies from (UTC)</label>
          <input id={panelId+'-starts'} aria-labelledby={panelId+'-starts-label'} type="text" placeholder="YYYY-MM-DD HH:MM" autoComplete="off" value={form.startDate}
            aria-invalid={problem?.field==='starts'||undefined}
            aria-describedby={problem?.field==='starts'?panelId+'-error':undefined}
            onChange={event=>update({startDate:event.target.value})} /></div>
          <div className="draft-field">
          <label id={panelId+'-ends-label'} htmlFor={panelId+'-ends'}>Stops applying</label>
          <select id={panelId+'-ends'} aria-labelledby={panelId+'-ends-label'} value={form.ends} aria-invalid={problem?.field==='ends'||undefined}
            aria-describedby={problem?.field==='ends'?panelId+'-error':undefined}
            onChange={event=>update({ends:event.target.value as OwnerBaselineForm['ends']})}>
            <option value="">Choose an end</option>
            <option value="date">At a known date and time</option>
            <option value="open">No planned end</option>
            <option value="unknown">Unknown</option>
          </select></div>
          {form.ends==='date'&&<div className="draft-field">
            <label id={panelId+'-end-date-label'} htmlFor={panelId+'-end-date'}>Stops applying from (UTC)</label>
            <input id={panelId+'-end-date'} aria-labelledby={panelId+'-end-date-label'} type="text" placeholder="YYYY-MM-DD HH:MM" autoComplete="off" value={form.endDate}
              onChange={event=>update({endDate:event.target.value})} /></div>}
        </fieldset>
        <button type="submit">Review approval</button>
      </form>}
    </>}
    <button type="button" className="quiet" disabled={pendingApproval} onClick={onClose}>Cancel baseline</button>
  </section>;
}
