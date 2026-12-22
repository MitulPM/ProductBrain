import React,{useEffect,useId,useRef,useState} from 'react';
import {readExactEvidence} from './evidence';

export type HistoricalCitation={reference:string;source_id:string;start_line:number|null;end_line:number|null;digest:string};
export function validHistoricalCitations(value:unknown):value is HistoricalCitation[]{
  return Array.isArray(value)&&value.length>=1&&value.length<=16&&value.every(pin=>
    pin&&typeof pin==='object'&&typeof pin.reference==='string'&&/^[a-f0-9]{32}#text$/.test(pin.reference)&&
    typeof pin.source_id==='string'&&/^[a-f0-9]{32}$/.test(pin.source_id)&&
    typeof pin.digest==='string'&&/^[a-f0-9]{64}$/.test(pin.digest)&&
    ((pin.start_line===null&&pin.end_line===null)||
      (Number.isSafeInteger(pin.start_line)&&Number.isSafeInteger(pin.end_line)&&
       pin.start_line>=1&&pin.start_line<=pin.end_line&&pin.end_line<=20000)))&&
    new Set(value.map(pin=>JSON.stringify([pin.reference,pin.start_line,pin.end_line]))).size===value.length;
}

async function quote(pin:HistoricalCitation){
  const result=await readExactEvidence({reference:pin.reference,startLine:pin.start_line??undefined,endLine:pin.end_line??undefined},pin.source_id);
  if(result.state!=='passage')return null;
  const raw=Uint8Array.from(atob(result.exact.source.bytes),c=>c.charCodeAt(0));
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
  return digest===pin.digest?{caption:result.exact.source.caption,text:result.exact.exact}:null;
}

export function HistoricalCitations({version,citations}:{version:number;citations:HistoricalCitation[]}){
  const [selected,setSelected]=useState<number|null>(null);
  const [result,setResult]=useState<Awaited<ReturnType<typeof quote>>|'pending'>('pending');
  const openers=useRef<(HTMLButtonElement|null)[]>([]);
  const heading=useRef<HTMLHeadingElement>(null),restore=useRef<number|null>(null);
  const label=useId();
  useEffect(()=>{
    if(selected===null){
      if(restore.current!==null){openers.current[restore.current]?.focus();restore.current=null;}
      return;
    }
    heading.current?.focus();
    let live=true;
    void quote(citations[selected]).then(value=>{if(live)setResult(value);}).catch(()=>{if(live)setResult(null);});
    return ()=>{live=false;};
  },[selected,citations]);
  function close(){restore.current=selected;setSelected(null);setResult('pending');}
  if(selected!==null){
    const pin=citations[selected];
    return <section aria-labelledby={label} onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}}}>
      <h6 ref={heading} tabIndex={-1} id={label}>Recorded evidence for baseline {version}</h6>
      <p>Original approved citation, not current proof.</p>
      <p role="region" aria-label="Original citation reference" tabIndex={0}><code>{pin.reference}</code></p>
      {pin.start_line!==null&&<p>Lines {pin.start_line}–{pin.end_line}</p>}
      {result==='pending'?<p role="status">Reading the original cited bytes…</p>:!result?
        <p role="status">The original cited bytes could not be verified. No replacement was opened.</p>:<>
        <p>{result.caption}</p><pre className="historical-citation__quote" role="region" aria-label="Original cited text" tabIndex={0}>{result.text}</pre></>}
      <button className="quiet" type="button" onClick={close}>Return to recorded decision</button>
    </section>;
  }
  return <div>
    {citations.map((pin,i)=><p key={JSON.stringify([pin.reference,pin.start_line,pin.end_line])}>
      <button type="button" className="quiet" ref={node=>{openers.current[i]=node;}} onClick={()=>{setResult('pending');setSelected(i);}}>
        Inspect original citation {i+1} for baseline {version}
      </button></p>)}
  </div>;
}
