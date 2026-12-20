import React,{useLayoutEffect,useRef,useState} from 'react';
import { previewCorrection } from './product-explorer-table';

export function ProductCorrection({product,id,revision}:{product:string;id:string;revision:string}) {
  const [phase,setPhase]=useState<'closed'|'draft'|'preview'>('closed');
  const [text,setText]=useState('');
  const opener=useRef<HTMLButtonElement>(null),field=useRef<HTMLTextAreaElement>(null), heading=useRef<HTMLHeadingElement>(null);
  const interacted=useRef(false);
  useLayoutEffect(()=>{
    if (!interacted.current) return;
    if (phase==='draft') field.current?.focus();
    else if (phase==='preview') heading.current?.focus();
    else opener.current?.focus();
  },[phase]);
  const draft=previewCorrection({product,id,revision},text);
  function discard(){setText('');setPhase('closed');}
  if(phase==='closed')return <button type="button" className="quiet"
    ref={opener} onClick={()=>{interacted.current=true;setPhase('draft');}}>Draft a correction</button>;
  return <div className="explorer-correction" aria-label="Local correction draft">
    <p>Based on revision {revision}. This draft stays in this view and doesn’t change the product record.</p>
    {phase==='preview'&&draft ? <>
      <h3 ref={heading} tabIndex={-1}>Correction preview</h3>
      <p className="explorer-correction__draft">{draft.text}</p>
      <p>Not saved or submitted.</p>
      <button type="button" className="quiet" onClick={()=>setPhase('draft')}>Edit draft</button>
      <button type="button" className="quiet" onClick={discard}>Discard draft</button>
    </> : <form onSubmit={event=>{event.preventDefault();if(draft)setPhase('preview');}}>
      <label>Proposed correction <textarea ref={field} maxLength={2000} required rows={3}
        value={text} onChange={event=>setText(event.target.value)} /></label>
      <button type="submit" disabled={!draft}>Preview correction</button>
      <button type="button" className="quiet" onClick={discard}>Discard draft</button>
    </form>}
  </div>;
}
