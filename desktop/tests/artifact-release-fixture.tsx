import React,{useLayoutEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ArtifactReleaseReview} from '../src/artifact-release-review';
import {prepareOwnerReview,releaseBindingId,SyntheticReleaseLedger,type OwnerReleaseSnapshot,type ReleaseContext}
  from '../src/artifact-release-model';
import {releaseFixture} from '../src/artifact-release-fixture-data';
import '../src/start.css';

function Rehearsal() {
  const [snapshot,setSnapshot]=useState<OwnerReleaseSnapshot>();
  const [context,setContext]=useState<ReleaseContext>();
  const [open,setOpen]=useState(false);
  const [uncertain,setUncertain]=useState(false);
  const [error,setError]=useState(false);
  const trigger=useRef<HTMLButtonElement>(null), restore=useRef(false), ledger=useRef(new SyntheticReleaseLedger());
  useLayoutEffect(()=>{if(!open&&restore.current)trigger.current?.focus();},[open]);
  async function prepare() {
    try {
      const prepared=await prepareOwnerReview(releaseFixture);
      if(!prepared){setError(true);return;}
      setSnapshot(prepared);setContext({binding:{...prepared.binding},mayInspect:true});setOpen(true);
    } catch{setError(true);}
  }
  return <>
    <h1>Disposable release review</h1>
    {error&&<p role="alert">This browser cannot verify the fictional snapshot.</p>}
    {snapshot&&context&&open ? <>
      <ArtifactReleaseReview snapshot={snapshot} context={context} clock={()=>200}
        rehearsal={{ledger:ledger.current,outcome:uncertain?'uncertain':'received'}}
        onReturn={()=>{restore.current=true;setOpen(false);}}/>
      <div aria-label="Fictional scenario changes">
        <button type="button" onClick={()=>setContext({...context,consent:{owner:true,mode:'synthetic-only',state:'active',
          id:'fixture-rehearsal',bindingId:releaseBindingId(context.binding),digest:snapshot.digest,expiresAt:250}})}>Authorize rehearsal only</button>
        <button type="button" onClick={()=>setContext({...context,consent:context.consent&&{...context.consent,state:'revoked'}})}>Fixture: revoke</button>
        <button type="button" onClick={()=>setContext({...context,binding:{...context.binding,
          recipientId:'fixture-reviewer-b',recipientLabel:'Different fictional reviewer'}})}>Fixture: change recipient</button>
        <button type="button" aria-pressed={uncertain} onClick={()=>setUncertain(!uncertain)}>Fixture: uncertain response</button>
      </div>
    </> : <button type="button" ref={trigger} onClick={()=>void prepare()}>Prepare fictional review</button>}
  </>;
}
createRoot(document.getElementById('root')!).render(<Rehearsal/>);
