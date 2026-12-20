import React,{useLayoutEffect,useRef,useState} from 'react';
import {audiences,audienceLabel,externalAudience,renderStudio,studioPurpose,type Audience,type StudioPreview,type StudioSource}
  from './artifact-studio-model';
import './artifact-studio.css';

export function ArtifactStudio({source,fixture=false}:{source:StudioSource;fixture?:boolean}) {
  return <ScopedStudio key={JSON.stringify([source.scope,source.decision,source.revision,source.policy])} source={source} fixture={fixture}/>;
}

function ScopedStudio({source,fixture}:{source:StudioSource;fixture:boolean}) {
  const [audience,setAudience]=useState<Audience>(()=>audiences.find(role=>source.recipients.some(recipient=>recipient.audience===role))??'engineering');
  const matching=source.recipients.filter(candidate=>candidate.audience===audience);
  const [recipient,setRecipient]=useState(matching[0]?.id??'');
  const cases=source.records.filter(line=>line.kind==='case');
  const [caseIds,setCaseIds]=useState<string[]>([]);
  const [preview,setPreview]=useState<StudioPreview>();
  const [needsRefresh,setNeedsRefresh]=useState(false);
  const action=useRef<HTMLButtonElement>(null), title=useRef<HTMLHeadingElement>(null), output=useRef<HTMLTextAreaElement>(null);
  const restore=useRef(false);
  useLayoutEffect(()=>{
    if(preview?.state==='preview')title.current?.focus();
    else if(restore.current){restore.current=false;action.current?.focus({preventScroll:true});}
  },[preview]);
  const external=externalAudience(audience);
  function invalidate() {
    if (preview) setNeedsRefresh(true);
    setPreview(undefined);
  }
  function build() {
    setNeedsRefresh(false);
    setPreview(renderStudio(source,{scope:source.scope,audience,recipient,caseIds}));
  }
  function back() {
    restore.current=true;
    setPreview(undefined);
  }
  return <article className="artifact-studio" aria-label="Artifact Studio" data-stage={preview?.state==='preview'?'preview':'setup'}
    onKeyDown={event=>{if(event.key==='Escape'&&preview){event.preventDefault();back();}}}>
    <header><div><p className="eyebrow">{fixture?'Fictional decision · Local preview':'Local preview'}</p>
      <h2>Prepare a brief</h2></div></header>
    <div className="artifact-studio__body">
      <section className="artifact-studio__setup" aria-label="Brief selection">
        <h3>Audience and scope</h3>
        <label>Audience<select value={audience} onChange={event=>{
          const next=event.target.value as Audience;
          setAudience(next);setRecipient(source.recipients.find(record=>record.audience===next)?.id??'');invalidate();
        }}>{audiences.filter(role=>source.recipients.some(row=>row.audience===role)).map(role=>
          <option value={role} key={role}>{audienceLabel[role]}</option>)}</select></label>
        <p>{studioPurpose(audience)}</p>
        <label>Recipient<select value={recipient} onChange={event=>{setRecipient(event.target.value);invalidate();}}>
          {matching.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
        <fieldset>
          <legend>Include cases</legend>
          {cases.map((item,index)=><label key={item.id}><input type="checkbox" checked={caseIds.includes(item.id)}
            onChange={event=>{setCaseIds(event.target.checked?[...caseIds,item.id]:caseIds.filter(id=>id!==item.id));invalidate();}}/>
            {external ? (item.public?.text?'Case '+(index+1)+' · reviewed wording':'Case '+(index+1)+' · wording unavailable') : item.label}</label>)}
        </fieldset>
        <p>{external?'Only reviewed wording may appear.':'Protections and open questions stay in the brief.'}</p>
        <button type="button" ref={action} disabled={!recipient||!caseIds.length} onClick={build}>Build local preview</button>
        {needsRefresh && <p role="status">Selection or recipient changed. The previous preview is no longer in use.</p>}
        {preview?.state==='blocked'&&<p role="alert">{preview.reason}</p>}
      </section>
      {preview?.state==='preview'&& <section className="artifact-studio__preview" aria-label="Exact brief preview">
        <div className="artifact-studio__preview-head">
          <h3 ref={title} tabIndex={-1}>{audienceLabel[preview.audience]} brief</h3>
          <button className="quiet" type="button" onClick={back}>Back to selection</button>
        </div>
        <p>Prepared for {preview.recipientLabel}. Nothing sent. No release is authorized.</p>
        <dl className="artifact-studio__coverage">
          <div><dt>Source coverage</dt><dd>{external?'Internal evidence handles withheld.':
            preview.claimsWithSources+' of '+preview.rows+' visible statements carry source references.'}</dd></div>
          {!external&& <div><dt>Source references</dt><dd>{preview.disclosedSources}</dd></div>}
          {!external&& <div><dt>Decision revision</dt><dd>{preview.revision}</dd></div>}
        </dl>
        {preview.redactions.length>0&& <details open><summary>What changed for this recipient</summary>
          <ul>{preview.redactions.map(entry=><li key={entry}>{entry}</li>)}</ul>
        </details>}
        <label>Exact preview<textarea ref={output} value={preview.output} readOnly rows={19}/></label>
        <button type="button" className="quiet" onClick={()=>{output.current?.focus();output.current?.select();}}>Select preview text</button>
      </section>}
    </div>
  </article>;
}
