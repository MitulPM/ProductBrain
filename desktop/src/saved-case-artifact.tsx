import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {audienceLabel} from './artifact-studio-model';
import {LocalArtifactExport} from './local-artifact-export';
import {localArtifactAudiences,localArtifactBlockedReason,prepareSavedCaseArtifact,prepareInvestorPreview,investorBasis,type InvestorBasis,type InvestorWording,type LocalArtifactAudience} from './saved-case-artifact-model';

type Props={
  context:Parameters<typeof prepareSavedCaseArtifact>[0];
  recheck:(signal:AbortSignal)=>Promise<boolean>;
  onClose:()=>void;
};
type Preview=Extract<ReturnType<typeof prepareSavedCaseArtifact>|ReturnType<typeof prepareInvestorPreview>,{state:'preview'}>;
const emptyWording:InvestorWording={};

export function SavedCaseArtifact({context,recheck,onClose}:Props) {
  const id=useId();
  const select=useRef<HTMLSelectElement>(null), result=useRef<HTMLHeadingElement>(null);
  const active=useRef<AbortController|null>(null);
  const [audience,setAudience]=useState<LocalArtifactAudience|''>('');
  const [includeQuote,setIncludeQuote]=useState(false);
  const [preview,setPreview]=useState<{brief:Preview;text:string}>();
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  const [wording,setWording]=useState(emptyWording);
  const [approved,setApproved]=useState('');
  const [basis,setBasis]=useState<InvestorBasis>();
  const [mapped,setMapped]=useState(false);
  const [exportOpen,setExportOpen]=useState(false);
  const scope=JSON.stringify(context);
  const bound=JSON.stringify([scope,basis,audience,preview?.text]);
  useLayoutEffect(()=>{reset();setBasis(undefined);setMapped(false);setWording(emptyWording);setIncludeQuote(false);setExportOpen(false);},[scope]);
  useLayoutEffect(()=>{select.current?.focus();return ()=>active.current?.abort();},[]);
  useLayoutEffect(()=>{if(preview)result.current?.focus();},[preview,approved]);

  const investor=audience==='investor';
  const wordingReady=!!basis&&mapped&&['title',...basis.rows.map(row=>row.key)].every(key=>wording[key]?.trim());
  const blockedReason=audience?localArtifactBlockedReason(audience):undefined;

  function reset() {
    active.current?.abort();active.current=null;
    setPending(false);setPreview(undefined);setError('');setApproved('');
  }

  async function readBasis(signal:AbortSignal){
    if(!await recheck(signal)||signal.aborted)return;
    const reply=await invoke<unknown>('edit_draft',{operation:'read_local_product_diff',value:{product:context.product,draft:context.draft,
      case_id:context.saved.id,revision:context.revision,receipt:context.receipt}});
    if(signal.aborted)return;
    const now=new Date().toISOString();
    const accepted=await invoke<{state:string;receipt:string;version:number;selection:{basis:{
      product:string;draft:string;case_id:string;draft_revision:number;draft_receipt:string;
      pins:{reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string}[]}}}>('edit_draft',{
        operation:'read_baseline',value:{product:context.product,case_id:context.saved.id,recorded_at:now,effective_at:now}});
    if(signal.aborted||accepted.state!=='accepted')return;
    const exact=accepted.selection.basis;
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(context.quote))),
      byte=>byte.toString(16).padStart(2,'0')).join('');
    const [pin]=exact.pins;
    if(signal.aborted||exact.product!==context.product||exact.draft!==context.draft||exact.case_id!==context.saved.id||
      exact.draft_revision!==context.revision||exact.draft_receipt!==context.receipt||exact.pins.length!==1||
      pin.reference!==context.locator.reference||pin.source_id!==context.sourceId||
      pin.start_line!==(context.locator.startLine??null)||pin.end_line!==(context.locator.endLine??null)||pin.digest!==digest)return;
    const projected=investorBasis(context,reply,digest);
    if(!projected||projected.receipt!==accepted.receipt||projected.version!==accepted.version||
      !await recheck(signal)||signal.aborted)return;
    return projected;
  }
  async function loadBasis(){
    if(active.current)return;
    reset();setBasis(undefined);setMapped(false);setWording(emptyWording);
    const request=new AbortController();active.current=request;setPending(true);
    try{const fresh=await readBasis(request.signal);if(!request.signal.aborted){
      setBasis(fresh);if(!fresh)setError('A current exact approved decision with unchanged condition and outcome is required.');}}
    catch{if(!request.signal.aborted)setError('The approved decision could not be read.');}
    finally{if(active.current===request){active.current=null;setPending(false);}}
  }
  async function verifyBasis(signal:AbortSignal){
    if(!basis)return recheck(signal);
    const fresh=await readBasis(signal);
    if(signal.aborted)return false;
    if(JSON.stringify(fresh)!==JSON.stringify(basis)){
      setBasis(undefined);setPreview(undefined);setApproved('');setWording(emptyWording);setMapped(false);
      setError('The approved decision changed or became unavailable. Review it again.');return false;
    }
    return true;
  }
  async function prepare() {
    if(!audience||(blockedReason&&!(investor&&wordingReady))||active.current)return;
    setPreview(undefined);setError('');setApproved('');
    const request=new AbortController();
    active.current=request;setPending(true);
    try {
      if(!await verifyBasis(request.signal)||request.signal.aborted)return;
      if(investor){
        if(!basis||!mapped)return;
        const candidate=prepareInvestorPreview(context,basis,wording);
        if(candidate.state!=='preview'){setError(candidate.reason);return;}
        setPreview({brief:candidate,text:candidate.output});return;
      }
      const candidate=prepareSavedCaseArtifact(context,audience);
      if(candidate.state!=='preview'){setError(candidate.reason);return;}
      const text=[
        ...(basis&&(audience==='qa'||audience==='engineering')?
          ['Recorded approved intent · private '+(audience==='qa'?'QA':'Engineering')+' context only',
           'Accepted decision receipt: '+basis.receipt,'Baseline version: '+basis.version,
           ...basis.rows.map(row=>row.label+': '+row.privateText),
           'No build or proof was selected. Fulfillment of protections, build results, other customer outcomes and release remain unverified.']:
          ['Unapproved · context only',candidate.output]),
        'Exact citation: '+candidate.citation,
        includeQuote ? 'Source quotation (JSON string; line endings preserved): '+JSON.stringify(candidate.quote)
          : 'Source quotation omitted.',
      ].join('\n\n');
      if(new TextEncoder().encode(text).byteLength>16_000){
        setError('This brief is too long. Leave out the quotation or select a shorter exact passage.');
        return;
      }
      setPreview({brief:candidate,text});
    } catch {
      if(!request.signal.aborted)setError('Couldn’t recheck the case and citation. Try again.');
    } finally {
      if(active.current===request){active.current=null;setPending(false);}
    }
  }
  async function approvePreview(){
    if(!preview||active.current)return;
    const request=new AbortController();active.current=request;setPending(true);
    try{if(await verifyBasis(request.signal)&&!request.signal.aborted)setApproved(bound);}
    catch{if(!request.signal.aborted)setError('Could not recheck this exact preview.');}
    finally{if(active.current===request){active.current=null;setPending(false);}}
  }
  function close(){reset();onClose();}

  return <section className="draft-verification saved-case-artifact" aria-labelledby={id}
    onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();close();}}}>
    <h4 id={id}>Preview a brief</h4>
    <form onSubmit={event=>{event.preventDefault();void prepare();}}>
      <label htmlFor={id+'-audience'}>Audience<select id={id+'-audience'} aria-label="Audience" ref={select} value={audience} onChange={event=>{
        reset();setMapped(false);setWording(emptyWording);setIncludeQuote(false);setExportOpen(false);setAudience(localArtifactAudiences.find(value=>value===event.target.value)??'');
      }}>
        <option value="" disabled>Choose an audience</option>
        {localArtifactAudiences.map(value=><option key={value} value={value}>{audienceLabel[value]}</option>)}
      </select></label>
      {investor?<>{!preview&&<p role="status">{blockedReason}</p>}
        {basis&&!preview&&<fieldset><legend>Map the exact approved decision to separate owner wording · private review</legend>
          {[{key:'title',label:'Title',privateText:context.saved.name},...basis.rows].map(row=><label key={row.key}>{row.label} · private original: {row.privateText}
            <input aria-label={'Investor '+row.key} maxLength={400} value={wording[row.key]??''} onChange={event=>{
              reset();setMapped(false);setWording(old=>({...old,[row.key]:event.target.value}));}} /></label>)}
          <label><input type="checkbox" aria-label="All material wording preserves this exact decision" checked={mapped} onChange={event=>setMapped(event.target.checked)} /> All material wording preserves this exact decision, including protections, exclusions and unknowns.</label>
        </fieldset>}
        {preview&&<button type="button" onClick={()=>{reset();setMapped(false);}}>Review wording again</button>}
        </>:blockedReason ? <p role="status">{blockedReason}</p> : <label><input type="checkbox" aria-label="Include the exact source quotation" checked={includeQuote} onChange={event=>{
        reset();setIncludeQuote(event.target.checked);
      }} /> Include the exact source quotation</label>}
      {(audience==='qa'||audience==='engineering'||investor)&&!preview&&!basis&&<button type="button" disabled={pending} onClick={()=>void loadBasis()}>Load exact approved decision</button>}
      <button type="submit" disabled={!audience||!!blockedReason&&!(investor&&wordingReady)||pending}>Prepare brief</button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {pending&&<p role="status">Rechecking the saved case and citation…</p>}
    {preview&&<article className="passage" aria-labelledby={id+'-result'}>
      <h5 id={id+'-result'} tabIndex={-1} ref={result}>{audienceLabel[preview.brief.audience]} brief · {basis?'local artifact':'unapproved draft'}</h5>
      <p>Nothing has been sent or approved for release.</p>
      {approved===bound?<p role="status">Local preview approved · not product approval or release</p>:
        <button type="button" disabled={pending} onClick={()=>void approvePreview()}>Approve this local preview</button>}
      <label>Prepared brief
        <textarea aria-label="Prepared brief" readOnly rows={8} value={preview.text} />
      </label>
    </article>}
    {(audience==='qa'||audience==='engineering')&&basis&&context.receipt&&<div className="local-artifact-export-entry">
      <button type="button" aria-expanded={exportOpen} className="quiet" onClick={()=>setExportOpen(open=>!open)}>
        {exportOpen?'Hide file export':'Save approved decision to a file'}
      </button>
      {exportOpen&&<LocalArtifactExport key={audience+scope} audience={audience} context={context} recheck={recheck}/>}
    </div>}
    <button type="button" className="quiet" onClick={close}>Close brief preview</button>
  </section>;
}
