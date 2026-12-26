import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import type {ImplementationPacketSelection} from './implementation-packet-preview';

type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string};
type Format='engineering-markdown'|'coding-agent-json'|'qa-csv';
type Typed={receipt:string;expected_comment:boolean;expected_seats:number};
type Assertion={unit:'boolean'|'seats';operator:'eq'|'ne';value:boolean|number};
type Row={id:string;kind:string;wording:string;status:'ready'|'blocked';expected:Assertion|null;forbidden:Assertion|null;blockedReason:string|null;protected:boolean};
type Accepted={conditions:Record<string,string>[];outcome:string;protections:{state:string;items:string[]};exclusions:{state:string;items:string[]};questions:{state:string;items:string[]};
  effective_from:string;effective_end:{state:string;at?:string}};
type Basis=Pick<Accepted,'conditions'|'outcome'|'protections'|'exclusions'|'questions'>;
type Display={title:string;scope:Scope;decision:{receipt:string;version:number;selectionDigest:string};
  source:{reference:string;start_line:number|null;end_line:number|null;source_id:string;digest:string;attribution:string};
  typedReview:{receipt:string;expectedComment:boolean;expectedSeats:number};accepted:Accepted;checks:Row[];checksDigest:string};
type SerializerFailure={state:'serializer_unavailable';format:Format;reason:'file_budget'|'serializer_error'};
type Review={state:'document_preview';ticket:string;digest:string;audience:string;format:Format;document:string;preview_text:string;display:Display};
const formats={ 'engineering-markdown':{audience:'engineering',label:'Engineering · MD',filename:'ProductBrain-checks.md'},
  'coding-agent-json':{audience:'coding-agent',label:'Agent · JSON (local)',filename:'ProductBrain-checks.json'},
  'qa-csv':{audience:'qa',label:'QA · CSV',filename:'ProductBrain-checks.csv'}} as const;
const hex=(value:unknown,length:number):value is string=>typeof value==='string'&&value.length===length&&/^[a-f0-9]+$/.test(value);
const bounded=(value:unknown,limit=2048):value is string=>typeof value==='string'&&value.length>0&&value.length<=limit;
const group=(value:Accepted['protections'])=>!!value&&['recorded','none','unknown'].includes(value.state)&&Array.isArray(value.items)&&
  value.items.length<=16&&(value.state==='recorded')===!!value.items.length&&value.items.every(text=>bounded(text));
function assertion(value:Assertion|null,unit:Assertion['unit'],operator:Assertion['operator'],expected:boolean|number){
  return !!value&&value.unit===unit&&value.operator===operator&&value.value===expected;
}
function validDisplay(value:unknown,scope:Scope,selection:ImplementationPacketSelection,typed:Typed,basis:Basis):value is Display{
  const d=value as Display;
  if(!d||!d.scope||!d.decision||!d.source||!d.typedReview||!d.accepted||!hex(d.checksDigest,64)||
    d.scope.product!==scope.product||d.scope.case_id!==scope.case_id||d.scope.draft!==scope.draft||d.scope.revision!==scope.revision||d.scope.receipt!==scope.receipt||
    d.decision.receipt!==selection.baseline_receipt||d.decision.version!==selection.baseline_version||!hex(d.decision.selectionDigest,64)||
    d.source.reference!==selection.citation.reference||d.source.start_line!==selection.citation.start_line||d.source.end_line!==selection.citation.end_line||
    !hex(d.source.source_id,32)||!hex(d.source.digest,64)||!bounded(d.source.attribution)||
    d.typedReview.receipt!==typed.receipt||d.typedReview.expectedComment!==typed.expected_comment||d.typedReview.expectedSeats!==typed.expected_seats||
    !Array.isArray(d.accepted.conditions)||!d.accepted.conditions.length||d.accepted.conditions.length>8||
    !d.accepted.conditions.every(value=>value&&Object.keys(value).length>0&&Object.values(value).every(text=>bounded(text)))||
    !bounded(d.accepted.outcome)||!group(d.accepted.protections)||!group(d.accepted.exclusions)||!group(d.accepted.questions)||
    !bounded(d.accepted.effective_from)||!d.accepted.effective_end||
    !['open','unknown','at'].includes(d.accepted.effective_end.state)||!Array.isArray(d.checks)||d.checks.length<3||d.checks.length>64||
    new Set(d.checks.map(row=>row.id)).size!==d.checks.length)return false;
  if((['conditions','outcome','protections','exclusions','questions'] as const).some(key=>JSON.stringify(d.accepted[key])!==JSON.stringify(basis[key])))return false;
  const blocked=d.checks.filter(row=>row.status==='blocked');
  if(!blocked.some(row=>row.id==='approved-outcome'&&row.wording===basis.outcome))return false;
  for(const key of ['protections','exclusions','questions'] as const){
    if(basis[key].state==='recorded'&&!basis[key].items.every((text,index)=>blocked.some(row=>row.id===key+'-'+(index+1)&&row.wording===text&&row.protected===(key==='protections'))))return false;
    if(basis[key].state==='unknown'&&!blocked.some(row=>row.id===key+'-unknown'))return false;
  }
  const ready=d.checks.filter(row=>row.status==='ready');
  if(ready.length!==2||ready[0].id!=='comment'||ready[1].id!=='paid-seats'||
    !assertion(ready[0].expected,'boolean','eq',typed.expected_comment)||!assertion(ready[0].forbidden,'boolean','ne',typed.expected_comment)||
    !assertion(ready[1].expected,'seats','eq',typed.expected_seats)||!assertion(ready[1].forbidden,'seats','ne',typed.expected_seats)||
    ready[1].protected!==true||!d.checks.every(row=>bounded(row.wording,8192)&&typeof row.protected==='boolean'&&
      (row.status==='ready'?row.blockedReason===null:row.status==='blocked'&&row.expected===null&&row.forbidden===null&&bounded(row.blockedReason))))return false;
  return true;
}
function revoke(ticket:string){void invoke('edit_draft',{operation:'cancel_local_artifact_document',value:{ticket}}).catch(()=>{});}
async function hash(text:string){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),byte=>byte.toString(16).padStart(2,'0')).join('');}
const displayValue=(value:Assertion)=>value.unit==='seats'?value.value+' seats':value.value?'Comment persists':'Comment does not persist';

export function ReviewedCheckContractExport({scope,selection,typed,basis,recheck}:{scope:Scope;selection:ImplementationPacketSelection;typed:Typed;basis:Basis;recheck:()=>Promise<boolean>}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),ticket=useRef<string|undefined>(undefined),epoch=useRef(0);
  const [format,setFormat]=useState<Format>('engineering-markdown'),[review,setReview]=useState<Review>(),[pending,setPending]=useState(false),[status,setStatus]=useState('');
  const [disabledFormats,setDisabledFormats]=useState<Partial<Record<Format,SerializerFailure['reason']>>>({});
  function reset(){epoch.current++;if(ticket.current)revoke(ticket.current);ticket.current=undefined;setReview(undefined);setPending(false);setStatus('');}
  useLayoutEffect(()=>()=>{epoch.current++;if(ticket.current)revoke(ticket.current);},[]);
  useLayoutEffect(()=>{if(review)heading.current?.focus();},[review]);
  async function prepare(){
    if(pending||disabledFormats[format])return;reset();const current=++epoch.current;setPending(true);let acquired:string|undefined;
    try{
      if(!await recheck()||current!==epoch.current){if(current===epoch.current)setStatus('The exact reviewed checks are no longer current.');return;}
      const response=await invoke<Partial<Review>|SerializerFailure>('edit_draft',{operation:'prepare_local_artifact_document',value:{
        kind:'reviewed_check_contract',...scope,baseline_receipt:selection.baseline_receipt,baseline_version:selection.baseline_version,
        citation:selection.citation,check_receipt:typed.receipt,format,audience:formats[format].audience}});
      if(response.state==='serializer_unavailable'){
        if(current!==epoch.current)return;
        if(response.format!==format||!['file_budget','serializer_error'].includes(response.reason)||!await recheck()){
          if(current===epoch.current)setStatus('The exact reviewed checks are unavailable. Reopen the current review.');return;
        }
        if(current!==epoch.current)return;
        setDisabledFormats(previous=>({...previous,[format]:response.reason}));
        setStatus(formats[format].label+(response.reason==='file_budget'?' exceeds the file size limit for these reviewed checks.':' could not be rendered for these reviewed checks.')+' Choose another available format.');
        return;
      }
      acquired=hex(response.ticket,32)?response.ticket:undefined;
      if(current!==epoch.current){if(acquired)revoke(acquired);return;}
      if(response.state!=='document_preview'||!acquired||!hex(response.digest,64)||response.format!==format||
        response.audience!==formats[format].audience||typeof response.document!=='string'||
        new TextEncoder().encode(response.document).length>65536||!validDisplay(response.display,scope,selection,typed,basis)||
        await hash(response.document)!==response.digest||!await recheck()||current!==epoch.current){
        if(acquired)revoke(acquired);
        if(current===epoch.current)setStatus('This exact checked contract is unavailable. You can review another supported format.');return;
      }
      ticket.current=acquired;setReview(response as Review);
    }catch{if(acquired)revoke(acquired);if(current===epoch.current)setStatus('Could not prepare this checked contract.');}
    finally{if(current===epoch.current)setPending(false);}
  }
  async function save(){
    if(!review||pending)return;const current=++epoch.current;setPending(true);
    try{
      if(!await recheck()||current!==epoch.current){
        if(current===epoch.current){reset();setStatus('The reviewed checks changed. Prepare a fresh copy.');}
        return;
      }
      const result=await invoke<{state:string;filename?:string;digest?:string}>('choose_local_artifact_destination',
        {review:{ticket:review.ticket,digest:review.digest,format:review.format}});
      if(current!==epoch.current)return;
      ticket.current=undefined;setReview(undefined);
      const filename=formats[review.format].filename;
      if(result.state==='saved_private_copy'&&result.filename===filename&&result.digest===review.digest)setStatus('Saved '+filename+' privately. Nothing was executed or sent.');
      else if(result.state==='write_unconfirmed'&&result.filename===filename&&result.digest===review.digest)setStatus('A local copy may exist. Inspect the selected folder before retrying.');
      else if(result.state==='cancelled')setStatus('No file saved.');
      else setStatus('No copy confirmed. Choose an empty private folder and prepare a fresh review.');
    }catch{if(current===epoch.current){revoke(review.ticket);ticket.current=undefined;setReview(undefined);setStatus('The save could not be confirmed. Inspect the folder.');}}
    finally{if(current===epoch.current)setPending(false);}
  }
  return <section className="reviewed-contract-export" aria-labelledby={id}>
    <h5 id={id}>Save reviewed build checks</h5>
    <label htmlFor={id+'-format'}>Contract format<select id={id+'-format'} aria-label="Contract format" value={format} disabled={pending}
      onChange={event=>{reset();if(Object.hasOwn(formats,event.target.value)&&!disabledFormats[event.target.value as Format])setFormat(event.target.value as Format);}}>
      {Object.entries(formats).map(([value,info])=><option key={value} value={value} disabled={!!disabledFormats[value as Format]}>{info.label}{disabledFormats[value as Format]?' · unavailable for these checks':''}</option>)}
      <option value="gherkin" disabled>Gherkin · not qualified</option>
    </select></label>
    {!review?<button type="button" disabled={pending||!!disabledFormats[format]} onClick={()=>void prepare()}>Prepare checked contract</button>:<>
      <article className="reviewed-contract-paper" aria-label="Reviewed contract contents">
        <h6 ref={heading} tabIndex={-1}>Review private checked contract</h6>
        <p>Private expectations, not build results. Nothing is run or sent.</p>
        <dl>{review.display.checks.filter(row=>row.status==='ready').map(row=><div key={row.id}>
          <dt>{row.id==='comment'?'Guest comment':'Paid seats'}</dt>
          <dd>Expected: {displayValue(row.expected!)}</dd>
          <dd>Forbidden: {row.forbidden!.unit==='seats'?'Any count other than '+row.forbidden!.value+' seats':row.forbidden!.value?'Comment does not persist':'Comment persists'}</dd>
        </div>)}</dl>
        <h6>Not yet typed as checks</h6>
        <p>These terms remain blocked, not executable assertions.</p>
        <ul>{review.display.checks.filter(row=>row.status==='blocked').map(row=><li key={row.id}>{row.protected&&<strong>Protected: </strong>}{row.wording}</li>)}</ul>
        <details><summary>Why these are blocked</summary><dl>{review.display.checks.filter(row=>row.status==='blocked').map(row=><div key={row.id}><dt>{row.wording}</dt><dd>{row.blockedReason}</dd></div>)}</dl></details>
        <details><summary>Scope and citation</summary>
          {review.display.accepted.conditions.map((condition,index)=><p key={index}>{Object.entries(condition).map(([key,value])=>key==='condition'?value:key+': '+value).join(' · ')}</p>)}
          <p>{review.display.accepted.outcome}</p>
          {(['protections','exclusions','questions'] as const).map(key=><p key={key}>{key==='protections'?'Protections':key==='exclusions'?'Exclusions':'Open questions'}: {review.display.accepted[key].state==='recorded'?review.display.accepted[key].items.join(' · '):review.display.accepted[key].state==='none'?'Explicitly none recorded':'Unknown'}</p>)}
          <p>Approval version {review.display.decision.version} · effective from {review.display.accepted.effective_from} · {review.display.accepted.effective_end.state==='at'?'Ends '+review.display.accepted.effective_end.at:review.display.accepted.effective_end.state==='open'?'Open ended':'End unknown'}</p>
          <p>{review.display.source.attribution}</p><code>{review.display.source.reference}</code>
          <p>{review.display.source.start_line===null?'Whole source':'Lines '+review.display.source.start_line+'–'+review.display.source.end_line}</p>
        </details>
      </article>
      <p>Select a private folder. Existing files are not replaced.</p>
      <button type="button" disabled={pending} onClick={()=>void save()}>Save reviewed contract…</button>
      <button type="button" className="quiet" disabled={pending} onClick={reset}>Discard contract preview</button>
    </>}
    {pending&&<p role="status">Checking the exact typed expectations…</p>}
    {status&&<p role="status">{status}</p>}
  </section>;
}
