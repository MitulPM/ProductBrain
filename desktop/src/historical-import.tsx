import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';

type Source={reference:string;source_id:string;recorded_at:string;title:string;content_sha256:string;unsupported:string[];current_reference?:string;current_source_id?:string;source_date?:unknown;historical_case?:string;citation?:{start:number;end:number};provenance:string};
type Preview={state:'historical_import_review'|'imported_history';selection?:string;format:string;archive_sha256:string;sources:Source[];historical_receipts:Record<string,unknown>[];unsupported:string;current_authority:'none';product?:string};
const hash=(v:unknown)=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const id=(v:unknown)=>typeof v==='string'&&/^[0-9a-f]{32}$/.test(v);
const text=(v:unknown)=>typeof v==='string'&&v.length>0&&v.length<=4096;
const formats=['released-v1','released-v2','decision-lab-v11'];
function review(value:unknown,history=false):Preview|undefined {
  if(!value||typeof value!=='object')return;
  const r=value as Preview;
  if(r.state!==(history?'imported_history':'historical_import_review')||(!history&&!id(r.selection))||
     !formats.includes(r.format)||!hash(r.archive_sha256)||r.current_authority!=='none'||(history&&!id(r.product))||!text(r.unsupported)||
     !Array.isArray(r.sources)||r.sources.length<1||r.sources.length>50||!Array.isArray(r.historical_receipts)||r.historical_receipts.length>50||
     !r.sources.every(s=>s&&text(s.reference)&&text(s.source_id)&&text(s.recorded_at)&&text(s.title)&&hash(s.content_sha256)&&text(s.provenance)&&
       Array.isArray(s.unsupported)&&s.unsupported.every(text)&&(!history||typeof s.current_reference==='string'&&/^[a-f0-9]{32}#text$/.test(s.current_reference)&&id(s.current_source_id)))||
     new Set(r.sources.map(s=>s.reference)).size!==r.sources.length)return;
  return r;
}
const call=(operation:string,value:unknown=null)=>invoke<unknown>('edit_draft',{operation,value});
const close=(selection:string)=>call('close_historical_import',{selection}).catch(()=>undefined);
export function HistoricalImport(){
  const [preview,setPreview]=useState<Preview>(),[history,setHistory]=useState<Preview>(),[notice,setNotice]=useState(''),[label,setLabel]=useState('');
  const [confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[passage,setPassage]=useState('');
  const formId=useId();
  const [openLocators,setOpenLocators]=useState<Set<string>>(()=>new Set());
  function toggleLocator(reference:string){
    setOpenLocators(previous=>{const next=new Set(previous);if(next.has(reference))next.delete(reference);else next.add(reference);return next;});
  }
  const active=useRef<string|undefined>(undefined),pending=useRef(false),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;if(active.current)void close(active.current);};},[]);
  async function run(action:()=>Promise<void>){
    if(pending.current)return;pending.current=true;setBusy(true);setNotice('');
    try{await action();}catch{if(mounted.current)setNotice('This request could not be verified. Your open workspace has not been replaced.');}
    finally{pending.current=false;if(mounted.current)setBusy(false);}
  }
  async function choose(){
    if(active.current)await close(active.current);active.current=undefined;
    setPreview(undefined);setHistory(undefined);setPassage('');setConfirmed(false);setLabel('');setOpenLocators(new Set());
    const result=await invoke<unknown>('choose_historical_import'),next=review(result);
    if(!mounted.current){if(next?.selection)void close(next.selection);return;}
    if(!next){const status=(result as {state?:string}|null)?.state;setNotice(status==='cancelled'?'No supported sealed archive was selected. Nothing was imported.':'Selected archive could not be verified. Nothing was imported.');return;}
    active.current=next.selection;setPreview(next);
  }
  async function publish(){
    if(!preview||!active.current||!confirmed||!label.trim())return;
    const selection=active.current;active.current=undefined;
    setPreview(undefined);setConfirmed(false);setPassage('');
    const result=await call('publish_historical_import',{selection,archive_sha256:preview.archive_sha256,label:label.trim(),confirmed:true}) as {state?:string;profile?:{id?:string;label?:string};archive_sha256?:string;current_authority?:string};
    if(!mounted.current)return;
    if(result?.state==='historical_imported'&&id(result.profile?.id)&&result.profile?.label===label.trim()&&result.archive_sha256===preview.archive_sha256&&result.current_authority==='none')
      setNotice('Private workspace created. Save your current work, quit and reopen ProductBrain, then choose '+label.trim()+'. Imported records are evidence, not approved product knowledge.');
    else setNotice('Import was not confirmed. Your open workspace is unchanged. Check the workspace chooser before retrying.');
  }
  async function loadHistory(){
    setHistory(undefined);setPassage('');setOpenLocators(new Set());
    const result=await call('read_imported_history'),next=review(result,true);
    if(!mounted.current)return;
    if(next)setHistory(next);
    else setNotice((result as {state?:string}|null)?.state==='no_imported_history'?'This workspace has no imported historical archive.':'Imported history could not be verified. No replacement citation was opened.');
  }
  function cancel(){
    if(active.current)void close(active.current);active.current=undefined;setPreview(undefined);setConfirmed(false);setPassage('');setNotice('Import cancelled. No new workspace was created.');
  }
  const record=preview||history;
  return <section aria-label="Historical workspace import" className="pb-legacy-archive">
    <h4>Bring earlier work into ProductBrain</h4>
    <p>Create a separate private workspace from a supported sealed v0.0.1 or v0.0.2 archive, or an unapproved historical Lab v11 export. Keep the original archive. No approval or agent access transfers.</p>
    <button type="button" className="quiet" disabled={busy} onClick={()=>void run(choose)}>Review archive for import</button>
    <button type="button" className="quiet" disabled={busy} onClick={()=>void run(loadHistory)}>View imported history</button>
    {busy&&<p role="status">Verifying the selected records…</p>}
    {notice&&<p role="status">{notice}</p>}
    {record&&<>
      <h5>{preview?'Review new workspace':'Imported historical records'}</h5>
      <p>{record.sources.length} exact source revisions · {record.historical_receipts.length} historical receipts · no inherited approvals</p>
      <p>{record.unsupported}</p>
      <details open><summary>Source versions and recorded dates</summary>
        <ol>{record.sources.map((s,i)=><li key={s.reference}>
          <strong>{s.title}</strong><p>{s.recorded_at}</p>
          <p>{s.provenance}</p>{typeof s.source_date==='string'&&<p>Source date as recorded: {s.source_date}</p>}
          <button type="button" className="quiet" aria-expanded={openLocators.has(s.reference)} aria-controls={formId+'-historical-locator-'+i} onClick={()=>toggleLocator(s.reference)}>Exact historical locator {i+1}</button>
          <div id={formId+'-historical-locator-'+i} hidden={!openLocators.has(s.reference)}><p>Original source: {s.source_id}</p><code>{s.reference}</code>{typeof s.historical_case==='string'&&<p>Lab case: {s.historical_case}</p>}{s.citation&&Number.isInteger(s.citation.start)&&Number.isInteger(s.citation.end)&&<p>Original lines {s.citation.start}–{s.citation.end}</p>}
            <p>Exact bytes SHA-256: <code>{s.content_sha256}</code></p><p>Historical-only fields: {s.unsupported.join(', ')||'None'}</p>
            {preview&&<button type="button" className="quiet" aria-disabled={busy} onClick={()=>void run(async()=>{
              setPassage('');const selection=active.current;
              const reply=await call('read_historical_import_source',{selection,index:i}) as {state?:string;selection?:string;index?:number;reference?:string;content_sha256?:string;bytes?:string};
              if(!mounted.current||active.current!==selection)return;
              if(reply?.state!=='historical_import_source'||reply.selection!==selection||reply.index!==i||reply.reference!==s.reference||reply.content_sha256!==s.content_sha256||typeof reply.bytes!=='string')throw Error();
              const bytes=Uint8Array.from(atob(reply.bytes),c=>c.charCodeAt(0));
              if(bytes.length>128*1024)throw Error();
              const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
              if(digest!==s.content_sha256)throw Error();
              if(mounted.current&&active.current===selection)setPassage(new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes));
            })}>Read archived source {i+1}</button>}
            {s.current_reference&&<><p>Current evidence: <code>{s.current_reference}</code></p><button type="button" className="quiet" disabled={busy} onClick={()=>void run(async()=>{
              setPassage('');
              const fresh=review(await call('read_imported_history'),true),mapping=fresh?.sources.find(row=>row.reference===s.reference);
              if(!fresh||!history||fresh.product!==history.product||fresh.archive_sha256!==history.archive_sha256||
                !mapping||mapping.current_reference!==s.current_reference||mapping.current_source_id!==s.current_source_id||
                mapping.content_sha256!==s.content_sha256)throw Error();
              const result=await readExactEvidence({reference:s.current_reference!},s.current_source_id);
              if(!mounted.current)return;
              if(result.state!=='passage'){setNotice('Exact imported evidence could not be opened.');return;}
              const bytes=Uint8Array.from(atob(result.exact.source.bytes),c=>c.charCodeAt(0));
              const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
              if(digest!==s.content_sha256){setNotice('Exact imported evidence changed. No replacement citation was opened.');return;}
              if(mounted.current)setPassage(result.exact.exact);
            })}>Read imported source {i+1}</button></>}
          </div>
        </li>)}</ol>
      </details>
      <details><summary>Historical receipts and archive fingerprint</summary><code>{record.archive_sha256}</code>
        {record.historical_receipts.map((r,i)=><pre key={i}>{JSON.stringify(r,null,2)}</pre>)}
      </details>
      {passage&&<pre tabIndex={0} aria-label={history?"Exact imported source text":"Exact archived source preview"}>{passage}</pre>}
    </>}
    {preview&&<>
      <div className="draft-field"><label id={formId+'-name-label'} htmlFor={formId+'-name'}>New private workspace name</label>
        <input id={formId+'-name'} aria-labelledby={formId+'-name-label'} type="text" value={label} maxLength={80} disabled={busy} onChange={e=>setLabel(e.target.value)}/></div>
      <div><input id={formId+'-confirm'} aria-labelledby={formId+'-confirm-label'} type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/>
        <label id={formId+'-confirm-label'} htmlFor={formId+'-confirm'}>Create an unapproved draft and copy these exact source revisions. Preserve unsupported fields as historical only.</label></div>
      <button type="button" disabled={busy||!confirmed||!label.trim()} onClick={()=>void run(publish)}>Create private workspace from archive</button>
      <button type="button" className="quiet" disabled={busy} onClick={cancel}>Cancel import</button>
    </>}
  </section>;
}
