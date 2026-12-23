import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';
import './historical-memos.css';

type Memo={reference:string;source_id:string;caption:string;digest:string;asserted_effective_from:string;recorded_at:string;authority:'unreviewed_evidence'};
type Scope={product:string;case_id:string};
type View=Scope&{state:'historical_memos';effective_at:string;recorded_at:string;memos:Memo[];partial:boolean};

function stamp(s:string){
  const m=/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z$/.exec(s);
  return m&&Number.isFinite(Date.parse(s))?m[1]+'.'+(m[2]??'').padEnd(6,'0')+'Z':null;
}
function memo(m:Memo){
  return m&&/^[a-f0-9]{32}#text$/.test(m.reference)&&/^[a-f0-9]{32}$/.test(m.source_id)&&/^[a-f0-9]{64}$/.test(m.digest)&&
    typeof m.caption==='string'&&m.caption.length<=512&&stamp(m.asserted_effective_from)===m.asserted_effective_from&&
    stamp(m.recorded_at)===m.recorded_at&&m.authority==='unreviewed_evidence';
}
function encode(raw:Uint8Array){let s='';for(let i=0;i<raw.length;i+=16384)s+=String.fromCharCode(...raw.subarray(i,i+16384));return btoa(s);}
async function read(m:Memo){
  const reply=await readExactEvidence({reference:m.reference},m.source_id);
  if(reply.state!=='passage')return null;
  const bytes=Uint8Array.from(atob(reply.exact.source.bytes),c=>c.charCodeAt(0));
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
  return hash===m.digest?reply.exact.exact:null;
}

export function HistoricalMemos({product,caseId}:{product:string;caseId:string}){
  const scope={product,case_id:caseId},label=useId();
  const [file,setFile]=useState<File|null>(null),[date,setDate]=useState(''),[inputEpoch,setInputEpoch]=useState(0);
  const [effective,setEffective]=useState(''),[recorded,setRecorded]=useState('');
  const [view,setView]=useState<View|null>(null),[historical,setHistorical]=useState(false),[message,setMessage]=useState('');
  const [choice,setChoice]=useState<Memo|null>(null),[quote,setQuote]=useState<string|null>(null),[reading,setReading]=useState(false),[busy,setBusy]=useState(false);
  const viewEpoch=useRef(0),readEpoch=useRef(0),alive=useRef(true),sourceInput=useRef<HTMLInputElement>(null);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;viewEpoch.current++;readEpoch.current++;};},[]);
  async function load(asOf?:{effective_at:string;recorded_at:string}){
    const epoch=++viewEpoch.current;setView(null);setHistorical(Boolean(asOf));setMessage('');
    try{
      const v=await invoke<View>('edit_draft',{operation:'read_historical_memos',value:{...scope,...asOf}});
      if(!alive.current||epoch!==viewEpoch.current)return;
      if(v.state!=='historical_memos'||v.product!==product||v.case_id!==caseId||!Array.isArray(v.memos)||v.memos.length>20||!v.memos.every(memo)||
        typeof v.partial!=='boolean'||stamp(v.effective_at)!==v.effective_at||stamp(v.recorded_at)!==v.recorded_at||
        (asOf&&(v.effective_at!==asOf.effective_at||v.recorded_at!==asOf.recorded_at)))throw Error();
      setView(v);
    }catch{if(alive.current&&epoch===viewEpoch.current)setMessage('Memo history unavailable. No history inferred.');}
  }
  async function select(m:Memo){setChoice(m);setQuote(null);setReading(true);const epoch=++readEpoch.current;
    try{const text=await read(m);if(alive.current&&epoch===readEpoch.current)setQuote(text??'');}catch{if(alive.current&&epoch===readEpoch.current)setQuote('');}
    finally{if(alive.current&&epoch===readEpoch.current)setReading(false);}
  }
  useEffect(()=>{void load();},[product,caseId]);
  async function retain(){
    if(!file||!stamp(date)||file.size>128*1024||file.size===0||busy)return;
    setBusy(true);setMessage('');
    try{
      const bytes=encode(new Uint8Array(await file.arrayBuffer()));
      const reply=await invoke<Scope&{state:string;memo:Memo}>('edit_draft',{operation:'record_historical_memo',value:{...scope,caption:file.name,bytes,asserted_effective_from:stamp(date)}});
      if(!alive.current)return;
      if(reply.state!=='memo_recorded'||reply.product!==product||reply.case_id!==caseId||!memo(reply.memo))throw Error();
      setFile(null);setInputEpoch(e=>e+1);await load();await select(reply.memo);
    }catch{if(alive.current)setMessage('The memo could not be retained. No approval was made.');}
    finally{if(alive.current)setBusy(false);}
  }
  return <section className="historical-memos" aria-labelledby={label}>
    <h5 id={label}>Memo history</h5>
    <p>Keep a dated memo as unreviewed evidence. Its stated effective date is not an approved product fact. Recorded time is set by ProductBrain.</p>
    <input ref={sourceInput} key={inputEpoch} hidden id={label+'-file'} aria-label="Memo file" type="file" accept=".md,.txt,text/plain,text/markdown" onChange={e=>setFile(e.target.files?.[0]??null)} disabled={busy||historical}/>
    <button className="quiet" type="button" disabled={busy||historical} aria-describedby={label+'-file-status'} onClick={()=>sourceInput.current?.click()}>Choose memo file</button>
    <p id={label+'-file-status'} role="status">{file?.name??'No memo file selected'}</p>
    <label htmlFor={label+'-date'}>Memo stated effective from (UTC)</label><input id={label+'-date'} aria-label="Memo stated effective from (UTC)" value={date} onChange={e=>setDate(e.target.value)} placeholder="YYYY-MM-DDTHH:mm:ssZ" disabled={busy||historical}/>
    <button type="button" className="quiet" onClick={()=>void retain()} disabled={!file||!stamp(date)||busy||historical||file.size>128*1024||file.size===0}>Retain memo as evidence</button>
    <label htmlFor={label+'-effective'}>Memo effective cutoff (UTC)</label><input id={label+'-effective'} aria-label="Memo effective cutoff (UTC)" value={effective} onChange={e=>setEffective(e.target.value)}/>
    <label htmlFor={label+'-recorded'}>Memo recorded cutoff (UTC)</label><input id={label+'-recorded'} aria-label="Memo recorded cutoff (UTC)" value={recorded} onChange={e=>setRecorded(e.target.value)}/>
    <button type="button" className="quiet" disabled={!stamp(effective)||!stamp(recorded)||busy} onClick={()=>void load({effective_at:stamp(effective)!,recorded_at:stamp(recorded)!})}>View earlier memo history</button>
    <button type="button" className="quiet" disabled={busy} onClick={()=>void load()}>Return to now</button>
    {message&&<p role="status">{message}</p>}
    {view&&<section aria-label="Memo cutoff view">
      <p>{historical?'Earlier recorded view':'Current recorded view'}</p>
      <p>Recorded through <time dateTime={view.recorded_at}>{view.recorded_at}</time></p>
      {view.memos.length===0?<p>No matching memos at these cutoffs.</p>:view.memos.map(m=><article key={m.reference}><button className="quiet" type="button" aria-pressed={choice?.reference===m.reference} onClick={()=>void select(m)}>{m.caption}</button><p className="history-event-kind">Unreviewed memo</p><p>Stated effective {m.asserted_effective_from}<br/>Recorded {m.recorded_at}</p></article>)}
      {view.partial&&<p>Only the first 20 matching memos are shown.</p>}
    </section>}
    {choice&&<section aria-label="Selected exact memo">
      <h6>{choice.caption}</h6><p>Selected exact citation, independent of the time view. Unreviewed evidence.</p>
      <pre role="region" aria-label="Memo citation reference" tabIndex={0} className="historical-memos__quote">{choice.reference}</pre>
      <button className="quiet" type="button" disabled={reading} onClick={()=>void select(choice)}>Read selected exact memo</button>
      {quote===null?<p>Reading original memo…</p>:quote===''?<p>Exact memo bytes could not be verified.</p>:<pre role="region" aria-label="Exact memo text" tabIndex={0} className="historical-memos__quote">{quote}</pre>}
    </section>}
  </section>;
}
