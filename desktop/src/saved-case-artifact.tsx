import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {audienceLabel} from './artifact-studio-model';
import {localArtifactAudiences,localArtifactBlockedReason,prepareSavedCaseArtifact,type LocalArtifactAudience} from './saved-case-artifact-model';

type Props={
  context:Parameters<typeof prepareSavedCaseArtifact>[0];
  recheck:(signal:AbortSignal)=>Promise<boolean>;
  onClose:()=>void;
};
type Preview=Extract<ReturnType<typeof prepareSavedCaseArtifact>,{state:'preview'}>;

export function SavedCaseArtifact({context,recheck,onClose}:Props) {
  const id=useId();
  const select=useRef<HTMLSelectElement>(null), result=useRef<HTMLHeadingElement>(null);
  const active=useRef<AbortController|null>(null);
  const [audience,setAudience]=useState<LocalArtifactAudience|''>('');
  const [includeQuote,setIncludeQuote]=useState(false);
  const [preview,setPreview]=useState<{brief:Preview;text:string}>();
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  useLayoutEffect(()=>{select.current?.focus();return ()=>active.current?.abort();},[]);
  useLayoutEffect(()=>{if(preview)result.current?.focus();},[preview]);

  const blockedReason=audience?localArtifactBlockedReason(audience):undefined;

  function reset() {
    active.current?.abort();active.current=null;
    setPending(false);setPreview(undefined);setError('');
  }

  async function prepare() {
    if(!audience||blockedReason||active.current)return;
    setPreview(undefined);setError('');
    const request=new AbortController();
    active.current=request;setPending(true);
    try {
      if(!await recheck(request.signal)||request.signal.aborted)return;
      const candidate=prepareSavedCaseArtifact(context,audience);
      if(candidate.state!=='preview'){setError(candidate.reason);return;}
      const text=[
        'Unapproved · context only', candidate.output, 'Exact citation: '+candidate.citation,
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
  function close(){reset();onClose();}

  return <section className="draft-verification saved-case-artifact" aria-labelledby={id}
    onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();close();}}}>
    <h4 id={id}>Preview a brief</h4>
    <form onSubmit={event=>{event.preventDefault();void prepare();}}>
      <label htmlFor={id+'-audience'}>Audience<select id={id+'-audience'} aria-label="Audience" ref={select} value={audience} onChange={event=>{
        reset();setIncludeQuote(false);setAudience(localArtifactAudiences.find(value=>value===event.target.value)??'');
      }}>
        <option value="" disabled>Choose an audience</option>
        {localArtifactAudiences.map(value=><option key={value} value={value}>{audienceLabel[value]}</option>)}
      </select></label>
      {blockedReason ? <p role="status">{blockedReason}</p> : <label><input type="checkbox" aria-label="Include the exact source quotation" checked={includeQuote} onChange={event=>{
        reset();setIncludeQuote(event.target.checked);
      }} /> Include the exact source quotation</label>}
      <button type="submit" disabled={!audience||!!blockedReason||pending}>Prepare brief</button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {pending&&<p role="status">Rechecking the saved case and citation…</p>}
    {preview&&<article className="passage" aria-labelledby={id+'-result'}>
      <h5 id={id+'-result'} tabIndex={-1} ref={result}>{audienceLabel[preview.brief.audience]} brief · unapproved draft</h5>
      <p>Review what you share. Nothing has been sent or approved.</p>
      <label>Prepared brief
        <textarea aria-label="Prepared brief" readOnly rows={8} value={preview.text} />
      </label>
    </article>}
    <button type="button" className="quiet" onClick={close}>Close brief preview</button>
  </section>;
}
