import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {audienceLabel} from './artifact-studio-model';
import {localArtifactAudiences,prepareSavedCaseArtifact,type LocalArtifactAudience} from './saved-case-artifact-model';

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
  const [preview,setPreview]=useState<Preview>();
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  useLayoutEffect(()=>{select.current?.focus();return ()=>active.current?.abort();},[]);
  useLayoutEffect(()=>{if(preview)result.current?.focus();},[preview]);

  function reset() {
    active.current?.abort();active.current=null;
    setPending(false);setPreview(undefined);setError('');
  }

  async function prepare() {
    if(!audience||active.current)return;
    setPreview(undefined);setError('');
    const request=new AbortController();
    active.current=request;setPending(true);
    try {
      if(!await recheck(request.signal)||request.signal.aborted)return;
      const candidate=prepareSavedCaseArtifact(context,audience);
      if(candidate.state==='preview')setPreview(candidate);
      else setError(candidate.reason);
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
      <label>Audience<select ref={select} value={audience} onChange={event=>{
        reset();setAudience(localArtifactAudiences.find(value=>value===event.target.value)??'');
      }}>
        <option value="" disabled>Choose an audience</option>
        {localArtifactAudiences.map(value=><option key={value} value={value}>{audienceLabel[value]}</option>)}
      </select></label>
      <button type="submit" disabled={!audience||pending}>Prepare brief</button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {pending&&<p role="status">Rechecking the saved case and citation…</p>}
    {preview&&<article className="passage" aria-labelledby={id+'-result'}>
      <h5 id={id+'-result'} tabIndex={-1} ref={result}>{audienceLabel[preview.audience]} brief · unapproved draft</h5>
      <pre tabIndex={0}>{preview.output}</pre>
      <h6>Exact source wording</h6>
      <p>{preview.caption} · <code>{preview.citation}</code></p>
      <pre tabIndex={0}>{preview.quote}</pre>
    </article>}
    <button type="button" className="quiet" onClick={close}>Close brief preview</button>
  </section>;
}
