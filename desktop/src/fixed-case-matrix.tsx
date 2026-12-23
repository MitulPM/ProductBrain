import React,{useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';

type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string};
type Boundary={coverage:'recorded'|'none'|'unknown';rows:{text:string}[]};
type Pin={source_id:string;reference:string;start_line:number|null;end_line:number|null;digest:string};
type Proposal={condition:string;outcome:string|null};
type Row={case_id:string;name:string;state:'unknown'|'needs_review'|'compared';proposal:Proposal;
  approval?:{receipt:string;version:number};outcome?:{status:'outcome_changed'|'outcome_unchanged'|'unknown';reason:string|null;
    accepted:{conditions:Record<string,string>[];outcome:string};proposed:Proposal};protected?:Boundary;excluded?:Boundary;open_questions?:Boundary;pins?:Pin[]};
type Matrix=Scope&{state:'fixed_case_matrix';baseline_receipt:string;total:number;rows:Row[]};
const id=/^[a-f0-9]{32}$/;
const bounded=(value:unknown,limit=4096):value is string=>typeof value==='string'&&value.length<=limit;
const proposal=(value:Proposal)=>!!value&&bounded(value.condition)&&(value.outcome===null||bounded(value.outcome));
const boundary=(value:Boundary|undefined)=>!!value&&['recorded','none','unknown'].includes(value.coverage)&&Array.isArray(value.rows)&&
  value.rows.length<=16&&(value.coverage==='recorded')===!!value.rows.length&&value.rows.every(row=>bounded(row.text));
const pin=(value:Pin)=>!!value&&id.test(value.source_id)&&/^[a-f0-9]{32}#text$/.test(value.reference)&&/^[a-f0-9]{64}$/.test(value.digest)&&
  ((value.start_line===null&&value.end_line===null)||(Number.isSafeInteger(value.start_line)&&Number.isSafeInteger(value.end_line)&&
    value.start_line!>=1&&value.end_line!>=value.start_line!&&value.end_line!<=20000));
async function read(scope:Scope,receipt:string):Promise<Matrix|undefined>{
  try{
    const value=await invoke<Matrix|{state:'unavailable'}>('edit_draft',{operation:'read_other_saved_cases',value:{...scope,baseline_receipt:receipt,view:'fixed_matrix'}});
    if(value.state!=='fixed_case_matrix'||value.product!==scope.product||value.draft!==scope.draft||value.case_id!==scope.case_id||
      value.revision!==scope.revision||value.receipt!==scope.receipt||value.baseline_receipt!==receipt||!Array.isArray(value.rows)||
      !value.rows.length||value.rows.length>11||!Number.isSafeInteger(value.total)||value.total<value.rows.length||
      value.rows[0]?.case_id!==scope.case_id||value.rows[0]?.approval?.receipt!==receipt||
      new Set(value.rows.map(row=>row.case_id)).size!==value.rows.length)return;
    for(const row of value.rows){
      if(!id.test(row.case_id)||!bounded(row.name)||!proposal(row.proposal)||!['unknown','needs_review','compared'].includes(row.state))return;
      if(row.state==='compared'){
        if(!row.approval||!id.test(row.approval.receipt)||!Number.isSafeInteger(row.approval.version)||row.approval.version<1||
          !row.outcome||!['outcome_changed','outcome_unchanged','unknown'].includes(row.outcome.status)||!bounded(row.outcome.accepted.outcome)||
          JSON.stringify(row.outcome.proposed)!==JSON.stringify(row.proposal)||!Array.isArray(row.outcome.accepted.conditions)||
          !row.outcome.accepted.conditions.length||row.outcome.accepted.conditions.length>8||
          !row.outcome.accepted.conditions.every(group=>group&&Object.keys(group).length>0&&Object.values(group).every(item=>bounded(item)))||
          !boundary(row.protected)||!boundary(row.excluded)||!boundary(row.open_questions)||!Array.isArray(row.pins)||!row.pins.length||
          row.pins.length>16||!row.pins.every(pin))return;
      }else if(row.approval||row.outcome||row.pins||row.protected||row.excluded||row.open_questions)return;
    }
    return value;
  }catch{return;}
}
const conditions=(list:Record<string,string>[])=>list.map(group=>Object.entries(group).map(([key,value])=>key==='condition'?value:key+': '+value).join(' · ')).join(' / ');
const same=(a:Matrix,b:Matrix|undefined)=>!!b&&JSON.stringify(a)===JSON.stringify(b);
function Qualifiers({label,value}:{label:string;value:Boundary}){
  return <div className="fixed-matrix-qualifier"><strong>{label}</strong>{value.coverage==='recorded'?<ul>{value.rows.map((row,index)=><li key={index}>{row.text}</li>)}</ul>:
      <p>{value.coverage==='none'?'None recorded by owner.':'Unknown.'}</p>}</div>;
}
export function FixedCaseMatrix({scope,baselineReceipt,onClose}:{scope:Scope;baselineReceipt:string;onClose:()=>void}){
  const scopeKey=JSON.stringify([scope,baselineReceipt]);
  const [view,setView]=useState<Matrix>(),[pending,setPending]=useState(true);
  const [source,setSource]=useState<{text?:string;failed?:boolean;title:string}>();
  const seq=useRef(0),heading=useRef<HTMLHeadingElement>(null),sourceHeading=useRef<HTMLHeadingElement>(null);
  const opener=useRef<HTMLButtonElement|null>(null),returnFocus=useRef(false);
  useLayoutEffect(()=>{
    const current=++seq.current;setPending(true);setView(undefined);setSource(undefined);heading.current?.focus();
    void read(scope,baselineReceipt).then(result=>{if(current===seq.current){setView(result);setPending(false);}});
    return()=>{seq.current++;};
  },[scopeKey]);
  useLayoutEffect(()=>{if(source)sourceHeading.current?.focus();},[!!source]);
  useLayoutEffect(()=>{if(!source&&!pending&&returnFocus.current){returnFocus.current=false;
    (opener.current?.isConnected?opener.current:heading.current)?.focus();}},[source,pending,view]);
  async function open(pin:Pin,title:string,trigger:HTMLButtonElement){
    if(!view)return;const snapshot=view,current=++seq.current;opener.current=trigger;setSource({title});
    const fail=()=>{if(current===seq.current){setView(undefined);setSource({title,failed:true});}};
    try{
      if(!same(snapshot,await read(scope,baselineReceipt))||current!==seq.current)return fail();
      const exact=await readExactEvidence({reference:pin.reference,startLine:pin.start_line??undefined,endLine:pin.end_line??undefined},pin.source_id);
      if(exact.state!=='passage'||current!==seq.current)return fail();
      const bytes=new TextEncoder().encode(exact.exact.exact);
      if(bytes.length>65536)return fail();
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),byte=>byte.toString(16).padStart(2,'0')).join('');
      if(hash!==pin.digest||!same(snapshot,await read(scope,baselineReceipt))||current!==seq.current)return fail();
      setSource({title,text:exact.exact.exact});
    }catch{fail();}
  }
  async function closeSource(){
    const current=++seq.current;returnFocus.current=true;setSource(undefined);setPending(true);
    const fresh=await read(scope,baselineReceipt);
    if(current===seq.current){setView(fresh);setPending(false);}
  }
  return <section className="approved-diff__section fixed-case-matrix" aria-label="Fixed saved-case comparison"
    onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();source?void closeSource():onClose();}}}>
    <div hidden={!!source}>
      <h4 ref={heading} tabIndex={-1}>Saved-case comparison table</h4>
      {pending&&<p role="status">Checking current saved cases…</p>}
      {!pending&&!view&&<p role="status">The current comparison could not be verified.</p>}
      {view&&<div hidden={pending}>
        <p>{view.rows.length} of {view.total} saved cases. Recorded wording only. Customer effects, implementation and protection fulfillment are unverified.</p>
        <table className="fixed-matrix-table" role="table" aria-label="Saved cases, approved and proposed">
          <thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader">Customer case</th><th scope="col" role="columnheader">Approved behavior</th><th scope="col" role="columnheader">Saved proposal</th></tr></thead>
          <tbody role="rowgroup">{view.rows.map(row=><tr role="row" key={row.case_id}>
            <th role="rowheader" scope="row">{row.name||'Unnamed case'}<p className="approved-diff__limit">{
              row.state==='needs_review'?'Approval needs review':row.state!=='compared'?'Existing behavior unknown':
              row.outcome!.status==='outcome_changed'?'Outcome wording changed':row.outcome!.status==='outcome_unchanged'?'Outcome wording unchanged; applicability unverified':'Conditions or outcome not exactly comparable'}</p></th>
            <td role="cell"><span className="fixed-matrix-mobile-label" aria-hidden="true">Approved behavior</span>{row.state==='compared'?
              <><p className="approved-diff__limit">{conditions(row.outcome!.accepted.conditions)}</p><p>{row.outcome!.accepted.outcome}</p>
                <Qualifiers label="Recorded protections" value={row.protected!}/>
                <div className="fixed-matrix-boundaries">
                  <Qualifiers label="Exclusions" value={row.excluded!}/><Qualifiers label="Open questions" value={row.open_questions!}/>
                </div>
                {row.pins!.map((item,index)=><button className="quiet fixed-matrix-source" key={index} type="button"
                   aria-label={'Read approved source '+(index+1)+' for '+row.name}
                   onClick={event=>void open(item,row.name+' · approved source '+(index+1),event.currentTarget)}>
                  {row.pins!.length===1?'Inspect source':'Inspect source '+(index+1)}</button>)}</>:
              <p>Not established from a current approval.</p>}</td>
            <td role="cell"><span className="fixed-matrix-mobile-label" aria-hidden="true">Saved proposal</span>
              <p className="approved-diff__limit">{row.proposal.condition||'Condition not recorded'}</p>
              <p>{row.proposal.outcome||'Outcome not recorded'}</p></td>
          </tr>)}</tbody>
        </table>
      </div>}
      <button type="button" className="quiet" onClick={onClose}>Close comparison table</button>
    </div>
    {source&&<div><h5 ref={sourceHeading} tabIndex={-1}>{source.title}</h5>
      {source.failed?<p role="alert">The exact current citation is unavailable.</p>:source.text===undefined?<p role="status">Checking the exact original…</p>:
        <pre role="region" tabIndex={0} aria-label="Exact comparison source">{source.text}</pre>}
      <button type="button" className="quiet" onClick={()=>void closeSource()}>Return to comparison table</button></div>}
  </section>;
}
