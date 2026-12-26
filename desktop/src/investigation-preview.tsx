import React, {type Ref} from 'react';
import {invoke} from '@tauri-apps/api/core';

export type InvestigationExportScope={product:string;draft:string;case:string;revision:number;receipt:string;id:string;packet_receipt:string};
const FORMAT='investigation-markdown';
function revoke(ticket:string){void invoke('edit_draft',{operation:'cancel_local_artifact_document',value:{ticket}}).catch(()=>{});}

export function InvestigationPreview({title, context, packet, onClose, titleRef, packetRef, task, exportScope}:{
  title:string; context:string; packet:string; onClose:()=>void;
  task?:string; exportScope?:InvestigationExportScope; titleRef?:Ref<HTMLHeadingElement>; packetRef?:Ref<HTMLTextAreaElement>;
}) {
  const [saving,setSaving]=React.useState(false),[status,setStatus]=React.useState('');
  const epoch=React.useRef(0),ticket=React.useRef<string|null>(null),busy=React.useRef(false);
  const exportKey=JSON.stringify(exportScope);
  React.useLayoutEffect(()=>()=>{epoch.current++;if(ticket.current)revoke(ticket.current);ticket.current=null;},[exportKey,packet]);
  async function savePrivate(){
    if(!exportScope||busy.current)return;
    const turn=epoch.current;
    busy.current=true;setSaving(true);setStatus('');
    let reviewTicket:string|null=null;
    try{
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(packet))),byte=>byte.toString(16).padStart(2,'0')).join('');
      if(epoch.current!==turn)return;
      const review=await invoke<{state:string;ticket?:string;digest?:string;format?:string;audience?:string;document?:string}>('edit_draft',{
        operation:'prepare_local_artifact_document',value:{...exportScope,kind:'pending_investigation',format:FORMAT,audience:'private-owner'}});
      if(typeof review.ticket==='string'&&/^[a-f0-9]{32}$/.test(review.ticket))reviewTicket=review.ticket;
      if(epoch.current!==turn)return;
      if(review.state!=='document_preview'||!reviewTicket||review.format!==FORMAT||review.audience!=='private-owner'||review.digest!==digest||review.document!==packet){
        setStatus('The exact saved packet changed. Reopen the current case. Nothing was exported.');return;
      }
      ticket.current=reviewTicket;
      const result=await invoke<{state:string;filename?:string;digest?:string}>('choose_local_artifact_destination',{review:{ticket:reviewTicket,digest,format:FORMAT}});
      if(epoch.current!==turn)return;
      if(result.state==='saved_private_copy'&&result.digest===digest&&result.filename==='ProductBrain-investigation.md')
        setStatus('Saved ProductBrain-investigation.md privately. Nothing was sent.');
      else if(result.state==='cancelled')setStatus('Export cancelled. Nothing was sent.');
      else setStatus('Copy not confirmed. Choose a private folder without an existing packet. Nothing was sent.');
    }catch{if(epoch.current===turn)setStatus('Copy not confirmed. Nothing was sent.');}
    finally{if(reviewTicket)revoke(reviewTicket);ticket.current=null;busy.current=false;if(epoch.current===turn)setSaving(false);}
  }
  const field = React.useRef<HTMLTextAreaElement>(null);
  return <aside className="investigation-preview" aria-label="Investigation preview" onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <header>
      <p className="eyebrow">Nothing sent</p>
      <h3 ref={titleRef} tabIndex={-1}>{title}</h3>
    </header>
    <p className="investigation-meta">{context}</p>
    {task&&<dl className="investigation-meta">
      <div><dt>Question</dt><dd>{task}</dd></div>
      <div><dt>Included</dt><dd>Saved case only. No linked evidence.</dd></div>
      <div><dt>Destination</dt><dd>Local preview. No agent is connected for this handoff.</dd></div>
      <div><dt>Cost</dt><dd>No model call. No agent launched or billed.</dd></div>
    </dl>}
    <details>
      <summary>Review the handoff</summary>
      <textarea aria-label="Investigation Markdown" ref={node=>{
        field.current=node;
        if (typeof packetRef==='function') packetRef(node);
        else if (packetRef) packetRef.current=node;
      }} readOnly rows={8} value={packet}/>
      <p className="investigation-meta">{task?'If you copy this to an agent, its provider may receive the text.':'Select the Markdown, then copy it to a destination you trust.'}</p>
      {exportScope&&<><p className="investigation-meta">Save only this reviewed packet to an owner-only folder on this computer. Existing files are never replaced. No provider is used.</p>
        <button type="button" aria-disabled={saving||undefined} onClick={()=>void savePrivate()}>Export private packet…</button></>}
      {status&&<p role="status">{status}</p>}
    </details>
    <footer>
      <button type="button" onClick={() => {
        const target=field.current;
        const details=target?.closest('details');
        if (details) details.open=true;
        target?.focus(); target?.select();
      }}>Select Markdown</button>
      <button type="button" className="quiet" onClick={onClose}>Close preview</button>
    </footer>
  </aside>;
}
