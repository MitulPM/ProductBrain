import type {PastedAdoptionInput} from './pasted-outcome-review';
import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import './implementation-packet-preview.css';
import {EvidenceReader} from './evidence';
import {PastedOutcomeReview} from './pasted-outcome-review';
import {ReviewedCheckContractExport} from './reviewed-check-contract-export';

type Citation={reference:string;start_line:number|null;end_line:number|null};
export type ImplementationPacketSelection={product:string;case_id:string;baseline_receipt:string;baseline_version:number;citation:Citation;check_receipt:null};
type Boundary={state:'recorded'|'none'|'unknown';items:string[]};
type Checks={state:'reviewed';receipt:string;expected_comment:boolean;expected_seats:number}|{state:'missing_or_ambiguous'};
type Packet={schema:'productbrain-local-implementation-v1';case:string;decision:{receipt:string;version:number};
  conditions:Record<string,string>[];outcome:string;protections:Boundary;exclusions:Boundary;questions:Boundary;citation:Citation;checks:Checks;transfer_allowed:false};
type Reply={state:'implementation_packet';packet:Packet;packet_digest:string};
const ID=/^[a-f0-9]{32}$/;

function matches(payload:Reply,selection:ImplementationPacketSelection){
  const item=payload.packet;
  return /^[a-f0-9]{64}$/.test(payload.packet_digest)&&item.transfer_allowed===false&&item.schema==='productbrain-local-implementation-v1'&&item.case===selection.case_id&&
    item.decision.receipt===selection.baseline_receipt&&item.decision.version===selection.baseline_version&&
    item.citation.reference===selection.citation.reference&&item.citation.start_line===selection.citation.start_line&&
    item.citation.end_line===selection.citation.end_line&&
    (item.checks.state==='missing_or_ambiguous'||(item.checks.state==='reviewed'&&ID.test(item.checks.receipt)&&
      typeof item.checks.expected_comment==='boolean'&&Number.isSafeInteger(item.checks.expected_seats)&&
      item.checks.expected_seats>=0&&item.checks.expected_seats<=999999));
}

function BoundaryText({title,value,unknown,none}:{title:string;value:Boundary;unknown:string;none:string}){
  return <div><dt>{title}</dt><dd>{value.state==='recorded'?<ul>{value.items.map((line,index)=><li key={index}>{line}</li>)}</ul>:
    value.state==='none'?none:unknown}</dd></div>;
}

export function ImplementationPacketPreview({name,selection,onClose,onUsePastedOutcome,draftScope}:{name:string;selection:ImplementationPacketSelection;onClose:(refresh?:boolean)=>void;onUsePastedOutcome?:(ticket:PastedAdoptionInput)=>void;draftScope?:{product:string;draft:string;case_id:string;revision:number;receipt:string}}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null);
  const [state,setState]=useState<{reply:Reply;key:string}|'pending'|'unavailable'>('pending');
  const [paste,setPaste]=useState<string>();
  const [citationOpen,setCitationOpen]=useState<string>();
  const [citationFailed,setCitationFailed]=useState<string>();
  const citationButton=useRef<HTMLButtonElement>(null),returnFromCitation=useRef(false),citationEpoch=useRef(0);
  useLayoutEffect(()=>()=>{citationEpoch.current++;},[]);
  const pasteButton=useRef<HTMLButtonElement>(null),returnFromPaste=useRef(false);
  const selectionKey=JSON.stringify(selection);
  const reply=typeof state!=='string'&&state.key===selectionKey?state.reply:undefined;
  const packet=reply?.packet;
  useLayoutEffect(()=>{
    if(!paste&&returnFromPaste.current){returnFromPaste.current=false;(pasteButton.current??heading.current)?.focus();}
  },[paste]);
  useLayoutEffect(()=>{
    if(!citationOpen&&returnFromCitation.current){returnFromCitation.current=false;(citationButton.current??heading.current)?.focus();}
  },[citationOpen]);
  const [details,setDetails]=useState(false);
  const [contractOpen,setContractOpen]=useState(false);
  useLayoutEffect(()=>{heading.current?.focus();},[]);
  useEffect(()=>{
    let active=true;
    setState('pending');setDetails(false);setContractOpen(false);setPaste(undefined);setCitationOpen(undefined);setCitationFailed(undefined);citationEpoch.current++;
    void invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'preview_implementation_packet',value:selection}).then(value=>{
      if(active)setState(value?.state==='implementation_packet'&&matches(value,selection)?{reply:value,key:selectionKey}:'unavailable');
    }).catch(()=>{if(active)setState('unavailable');});
    return ()=>{active=false;};
  },[selectionKey]);
  const closeCitation=()=>{citationEpoch.current++;returnFromCitation.current=true;setCitationOpen(undefined);};
  if(citationOpen&&packet&&reply&&citationOpen===reply.packet_digest) {
    const exact={reference:packet.citation.reference,startLine:packet.citation.start_line??undefined,
      endLine:packet.citation.end_line??undefined};
    return <div onKeyDown={event=>{
      if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();closeCitation();}
    }}><EvidenceReader key={selectionKey} citation={exact} readOnly returnLabel="Back to implementation packet"
      onClose={closeCitation} confirmExact={async()=>{
        const epoch=citationEpoch.current;
        let valid=false;
        try {
          const current=await invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'preview_implementation_packet',value:selection});
          valid=current?.state==='implementation_packet'&&matches(current,selection)&&current.packet_digest===citationOpen;
        } catch { /* fail closed */ }
        if(epoch!==citationEpoch.current)return false;
        if(!valid)setCitationFailed(citationOpen);
        return valid;
      }} /></div>;
  }
  const exitPacket=()=>onClose(citationFailed!==undefined);
  if(paste&&packet&&reply&&paste===reply.packet_digest)return <PastedOutcomeReview onUsePastedOutcome={onUsePastedOutcome} key={selectionKey} name={name}
    selection={{packet:selection,packet_digest:reply.packet_digest}} onClose={()=>{returnFromPaste.current=true;setPaste(undefined);}}/>;
  return <section aria-labelledby={id} className="implementation-packet" onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();exitPacket();}
  }}>
    <header className="implementation-packet__heading">
      <h4 id={id} ref={heading} tabIndex={-1}>Implementation packet</h4><p>{name}</p>
    </header>
    {!packet&&state!=='unavailable'?<p role="status">Checking the approval and exact citation…</p>:
      !packet||citationFailed===reply?.packet_digest?<p role="status">This selection no longer matches the current approved case and citation. Close the preview and reopen the comparison.</p>:<>
      <p className="implementation-packet__notice">Local preview · Approved baseline {packet.decision.version}. The saved proposal is not included. Nothing was sent.</p>
      <h5>What to implement</h5><p className="implementation-packet__outcome">{packet.outcome}</p>
      <dl className="implementation-packet__facts">
        <div><dt>When it applies</dt><dd>{packet.conditions.map((group,index)=><p key={index}>{Object.entries(group).map(([key,value])=>
          key==='condition'?value:`${key}: ${value}`).join(' · ')}</p>)}</dd></div>
        <BoundaryText title="What must stay true" value={packet.protections} unknown="Protections are unknown." none="No protections recorded by the owner."/>
        <BoundaryText title="Out of scope" value={packet.exclusions} unknown="Exclusions are unknown." none="No exclusions recorded by the owner."/>
        <BoundaryText title="Unresolved" value={packet.questions} unknown="Open questions are unknown." none="No open questions recorded by the owner."/>
      </dl>
      <h5>How to check the build</h5>
      {packet.checks.state==='reviewed'?<dl className="implementation-packet__facts implementation-packet__checks">
        <div><dt>Guest comment</dt><dd>{packet.checks.expected_comment?'Persists after the change':'Does not persist after the change'}</dd></div>
        <div><dt>Paid seats</dt><dd>{packet.checks.expected_seats}</dd></div>
      </dl>:<p>No single reviewed set of build checks is available. Do not infer one.</p>}
      {packet.checks.state==='reviewed'&&draftScope&&<>
        <button className="quiet" type="button" aria-expanded={contractOpen} onClick={()=>setContractOpen(value=>!value)}>{contractOpen?'Hide checked contract':'Save build checks to a file'}</button>
        {contractOpen&&<ReviewedCheckContractExport key={JSON.stringify([draftScope,selection,packet.checks.receipt])} scope={draftScope} selection={selection} typed={packet.checks}
          basis={{conditions:packet.conditions,outcome:packet.outcome,protections:packet.protections,exclusions:packet.exclusions,questions:packet.questions}}
          recheck={async()=>{try{const current=await invoke<Reply|{state:'unavailable'}>('edit_draft',{operation:'preview_implementation_packet',value:selection});
            return current.state==='implementation_packet'&&matches(current,selection)&&current.packet_digest===reply.packet_digest;
          }catch{return false;}}}/>}
      </>}
      <button className="quiet" type="button" ref={citationButton}
        onClick={()=>setCitationOpen(reply.packet_digest)}>Open exact citation</button>
      <button className="quiet" type="button" aria-expanded={details} aria-controls={id+'-details'}
        onClick={()=>setDetails(value=>!value)}>{details?'Hide':'Show'} citation and receipts</button>
      <dl hidden={!details} id={id+'-details'} className="implementation-packet__facts">
        <div><dt>Exact citation</dt><dd><code>{packet.citation.reference}</code>{packet.citation.start_line===null?' · Whole source':
          packet.citation.start_line===packet.citation.end_line?` · Line ${packet.citation.start_line}`:
          ` · Lines ${packet.citation.start_line}–${packet.citation.end_line}`}</dd></div>
        <div><dt>Approval receipt</dt><dd><code>{packet.decision.receipt}</code></dd></div>
        {packet.checks.state==='reviewed'&&<div><dt>Check receipt</dt><dd><code>{packet.checks.receipt}</code></dd></div>}
      </dl>
      <button className="quiet" type="button" ref={pasteButton}
        onClick={()=>setPaste(reply.packet_digest)}>Review pasted wording</button>
    </>}
    <button className="quiet" type="button" onClick={exitPacket}>Close implementation packet</button>
  </section>;
}
