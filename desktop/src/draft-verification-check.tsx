import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import type { EvidenceLocator } from './evidence-library';

type Props={
  savedCase:{id:string;name:string};
  revision:number;
  locator:EvidenceLocator;
  recheck:(signal:AbortSignal)=>Promise<boolean>;
  onClose:()=>void;
};
const MAX_SEATS=100_000;

export function DraftVerificationCheck({savedCase,revision,locator,recheck,onClose}:Props) {
  const id=useId();
  const select=useRef<HTMLSelectElement>(null), result=useRef<HTMLHeadingElement>(null);
  const active=useRef<AbortController|null>(null);
  const [preset,setPreset]=useState('');
  const [seats,setSeats]=useState('');
  const [independent,setIndependent]=useState(false);
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  const [prepared,setPrepared]=useState<number>();
  useLayoutEffect(()=>{select.current?.focus();return ()=>active.current?.abort();},[]);
  useLayoutEffect(()=>{if(prepared!==undefined)result.current?.focus();},[prepared]);

  function close(){active.current?.abort();onClose();}
  async function prepare() {
    if(active.current||prepared!==undefined)return;
    if(preset!=='paid-seat-equality'){setError('Choose the paid-seat count check.');return;}
    const expected=Number(seats);
    if(!/^(0|[1-9][0-9]{0,5})$/.test(seats) || expected>MAX_SEATS){
      setError('Enter a whole number from 0 to 100,000.');return;
    }
    if(!independent){setError('Confirm that this check needs an independent billing-seat record.');return;}
    setError('');
    const request=new AbortController();
    active.current=request;setPending(true);
    try {
      if(await recheck(request.signal)&&!request.signal.aborted)setPrepared(expected);
    } catch {
      if(!request.signal.aborted)setError('Couldn’t recheck the review. Try again.');
    } finally {
      if(active.current===request){active.current=null;if(!request.signal.aborted)setPending(false);}
    }
  }

  return <section className="draft-verification" aria-labelledby={id}
    onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();close();}}}>
    <h4 id={id} ref={result} tabIndex={-1}>{prepared===undefined?'Draft a verification check':'Draft check · not approved or run'}</h4>
    {prepared===undefined?<form onSubmit={event=>{event.preventDefault();void prepare();}}>
      <fieldset disabled={pending}>
        <legend>Expected billing outcome</legend>
        <div className="draft-field">
        <label id={id+'-preset-label'} htmlFor={id+'-preset'}>Verification check</label>
        <select id={id+'-preset'} aria-labelledby={id+'-preset-label'} ref={select} value={preset}
          onChange={event=>{setPreset(event.target.value);setError('');}}>
          <option value="" disabled>Choose a check</option>
          <option value="paid-seat-equality">Paid-seat count equals</option>
        </select></div>
        {preset==='paid-seat-equality'&&<>
          <div className="draft-field">
            <label id={id+'-seats-label'} htmlFor={id+'-seats'}>Expected paid seats</label>
            <input id={id+'-seats'} aria-labelledby={id+'-seats-label'} type="text" inputMode="numeric" maxLength={16} value={seats}
              onChange={event=>{setSeats(event.target.value);setError('');}} /></div>
          <div className="draft-verification__choice">
            <input id={id+'-independent'} aria-labelledby={id+'-independent-label'} type="checkbox" checked={independent} onChange={event=>{setIndependent(event.target.checked);setError('');}} />
            <label id={id+'-independent-label'} htmlFor={id+'-independent'}>Require an independent billing-seat record</label>
          </div>
        </>}
        <button type="submit">Prepare checklist</button>
      </fieldset>
    </form>:<>
      <p><strong>Paid seats should equal {prepared}.</strong></p>
      <dl>
        <dt>Saved case</dt>
        <dd>{savedCase.name||'Unnamed case'} · Revision {revision}<br/><code>{savedCase.id}</code></dd>
        <dt>Decision context</dt>
        <dd><code>{locator.reference}</code>
          {locator.startLine===undefined?' · Whole source':` · Lines ${locator.startLine}–${locator.endLine}`}</dd>
        <dt>Evidence needed</dt>
        <dd>An independent billing-seat record for this case that identifies the build and environment and reports the observed paid-seat count. The cited wording is context, not billing proof.</dd>
      </dl>
    </>}
    {error&&<p role="alert">{error}</p>}
    {pending&&<p role="status">Rechecking the saved case and citation…</p>}
    <button type="button" className="quiet" onClick={close}>{prepared===undefined?'Cancel check':'Close checklist'}</button>
  </section>;
}
