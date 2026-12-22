import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {archiveSelection,isArchiveRechecked,readArchiveRecord,readArchiveSummary,type ArchiveKind,type ArchiveRecord,type ArchiveSummary} from './legacy-archive-model';

const close=(selection:string)=>invoke('edit_draft',{operation:'close_legacy_archive',value:{selection}}).catch(()=>undefined);
type Reading={kind:ArchiveKind;index:number;record:ArchiveRecord|null};
export function LegacyArchiveInspection(){
  const [archive,setArchive]=useState<ArchiveSummary>();
  const [reading,setReading]=useState<Reading>();
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState('');
  const current=useRef<string|undefined>(undefined),epoch=useRef(0),pending=useRef(false),focus=useRef<'choose'|'archive'|'record'|undefined>(undefined);
  const chooseButton=useRef<HTMLButtonElement>(null),archiveHeading=useRef<HTMLHeadingElement>(null),recordHeading=useRef<HTMLHeadingElement>(null);
  useEffect(()=>()=>{epoch.current++;if(current.current)void close(current.current);current.current=undefined;},[]);
  useLayoutEffect(()=>{
    if(busy||!focus.current)return;
    const target=focus.current==='choose'?chooseButton.current:focus.current==='archive'?archiveHeading.current:recordHeading.current;
    if(target){target.focus();focus.current=undefined;}
  },[busy,archive,reading]);
  async function choose(){
    if(pending.current)return;
    pending.current=true;setBusy(true);setNotice('');setArchive(undefined);setReading(undefined);
    const generation=++epoch.current,previous=current.current;current.current=undefined;
    if(previous)await close(previous);
    if(epoch.current!==generation)return;
    try{
      const reply:unknown=await invoke('choose_legacy_archive');
      const next=readArchiveSummary(reply),token=archiveSelection(reply);
      if(epoch.current!==generation){if(token)void close(token);return;}
      if(next){current.current=next.selection;setArchive(next);focus.current='archive';}
      else{
        if(token)void close(token);
        setNotice((reply as {state?:string}|null)?.state==='cancelled'?'No backup selected.':'This copy could not be inspected. Select a sealed copy from an earlier release.');
        focus.current='choose';
      }
    }catch{if(epoch.current===generation){setNotice('The backup could not be inspected. Nothing was restored.');focus.current='choose';}}
    finally{if(epoch.current===generation){pending.current=false;setBusy(false);}}
  }
  async function open(kind:ArchiveKind,index:number){
    if(!archive||pending.current||current.current!==archive.selection||index<0||index>=(kind==='source'?archive.source_count:archive.receipt_count))return;
    pending.current=true;setBusy(true);setNotice('');setReading({kind,index,record:null});
    const generation=++epoch.current;
    try{
      const reply=await invoke('edit_draft',{operation:'read_legacy_archive_record',value:{selection:archive.selection,kind,index}});
      if(epoch.current!==generation)return;
      const record=readArchiveRecord(reply,archive,kind,index);
      setReading({kind,index,record});focus.current='record';
      if(!record)setNotice('This record could not be read. The backup may have changed or the selection may have expired. Inspect the copy again.');
    }catch{if(epoch.current===generation){setNotice('This record could not be read. Inspect the copy again.');focus.current='record';}}
    finally{if(epoch.current===generation){pending.current=false;setBusy(false);}}
  }
  async function recheck(){
    if(!archive||pending.current||current.current!==archive.selection)return;
    pending.current=true;setBusy(true);setNotice('');setReading(undefined);
    const generation=++epoch.current;
    let passed=false;
    try{
      const reply=await invoke('edit_draft',{operation:'recheck_legacy_archive',value:{selection:archive.selection}});
      if(epoch.current!==generation)return;
      passed=isArchiveRechecked(reply,archive);
    }catch{if(epoch.current!==generation)return;}
    finally{
      if(epoch.current===generation){
        if(passed){
          setNotice('The same selected historical copy passed its integrity recheck. No restore was performed.');
          focus.current='archive';
        }else{
          void close(archive.selection);current.current=undefined;setArchive(undefined);
          setNotice('Integrity recheck failed or the selection expired. Inspect the sealed copy again. Nothing was restored.');
          focus.current='choose';
        }
        pending.current=false;setBusy(false);
      }
    }
  }
  function finish(){
    ++epoch.current;pending.current=false;setBusy(false);
    if(current.current)void close(current.current);
    current.current=undefined;setArchive(undefined);setReading(undefined);setNotice('Backup closed. Your workspace is unchanged.');
    focus.current='choose';
  }
  return <div className="pb-legacy-archive">
    <h4>Earlier releases</h4>
    <p>Inspect a private backup copy without importing it or restoring the workspace.</p>
    <button type="button" className="quiet" ref={chooseButton} onClick={()=>void choose()} disabled={busy}>{archive?'Inspect another backup':'Inspect an older backup'}</button>
    {busy&&<p role="status">Checking the selected copy…</p>}
    {notice&&<p role="status">{notice}</p>}
    {archive&&<div className="pb-legacy-archive__result">
      <h4 ref={archiveHeading} tabIndex={-1}>Historical backup · {archive.format==='released-v1'?'v0.0.1':'v0.0.2'}</h4>
      <p>Read-only archive. Historical receipts are not current approvals.</p>
      {archive.native_knowledge==='not_inspected'&&<p>Source text and receipts only. Other historical knowledge has not been inspected.</p>}
      <div className="pb-legacy-archive__actions">
        <button className="quiet" type="button" disabled={busy||archive.source_count===0} onClick={()=>void open('source',0)}>Sources ({archive.source_count})</button>
        <button className="quiet" type="button" disabled={busy||archive.receipt_count===0} onClick={()=>void open('receipt',0)}>Receipts ({archive.receipt_count})</button>
        <button className="quiet" type="button" disabled={busy} onClick={()=>void recheck()}>Recheck copy integrity</button>
        <button className="quiet" type="button" onClick={finish}>Close backup</button>
      </div>
      <details><summary>Backup fingerprint</summary><code>{archive.archive_sha256}</code></details>
      {reading&&<section aria-label="Historical record">
        <h5 ref={recordHeading} tabIndex={-1}>{reading.kind==='source'?'Source':'Receipt'} {reading.index+1} of {reading.kind==='source'?archive.source_count:archive.receipt_count}</h5>
        <div aria-label="Archive record navigation" className="pb-legacy-archive__actions">
          <button className="quiet" type="button" onClick={()=>void open(reading.kind,reading.index-1)} disabled={busy||reading.index===0}>Previous record</button>
          <button className="quiet" type="button" onClick={()=>void open(reading.kind,reading.index+1)} disabled={busy||reading.index+1>=(reading.kind==='source'?archive.source_count:archive.receipt_count)}>Next record</button>
        </div>
        {reading.record?.kind==='source'&&<>
          <p>Recorded: {reading.record.recorded_at}</p>
          <pre tabIndex={0} aria-label="Original archived source text">{reading.record.text}</pre>
          <details><summary>Exact historical citation</summary><code>{reading.record.reference}</code><p>Source identity: {reading.record.source_id}</p></details>
        </>}
        {reading.record?.kind==='receipt'&&<>
          <p>{reading.record.namespace==='native-v2'?'Historical product receipt':'Historical proposal receipt'} · not a current approval</p>
          <pre tabIndex={0} aria-label="Original archived receipt">{reading.record.receipt_json}</pre>
          <details><summary>Receipt identity</summary><code>{reading.record.digest}</code><p>{reading.record.proposal_id}</p>
            {reading.record.product_id&&<p>Historical product: {reading.record.product_id}</p>}</details>
        </>}
      </section>}
    </div>}
  </div>;
}
