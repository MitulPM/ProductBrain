import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {InvestigationPreview} from './investigation-preview';
import {handleKey,investigationPacket,visiblePair,type ConflictHandle,type ConflictOriginal,type ConflictResult}
  from './claim-conflict-model';
import './claim-conflict.css';

type Props={
  comparison:ConflictResult;
  // Include product, snapshot revision, and a non-secret authorization incarnation.
  scopeKey:string;
  readExact:(handle:ConflictHandle,signal:AbortSignal)=>Promise<ConflictOriginal|null>;
  fixture?:boolean;
  context?:{predicate:string;cohort:string[];start:string;end:string;unit:string;scopeLabel:string};
  beforePreview?:()=>Promise<boolean>;
};
const takeaways={
  open_question:'Opposite claims about the same audience',
  different_context:'Different audiences or conditions',
  unresolved:'We can’t establish whether these claims conflict',
  same_claim:'These claims agree',
  unranked:'Original passages · not compared',
} as const;
const roles={observation:'Observation',approved_rule:'Approved rule at that revision',check:'Recorded check'} as const;
const display={same:'Same',different:'Different',overlaps:'Overlaps',disjoint:'Does not overlap',unknown:'Not established'} as const;

export function ClaimConflict(props:Props) {
  return <ScopedConflict key={JSON.stringify([props.scopeKey,props.comparison.state,visiblePair(props.comparison).map(handleKey)])} {...props}/>;
}
function ScopedConflict({comparison,readExact,fixture,context,beforePreview}:Props) {
  const sides=visiblePair(comparison);
  const identity=JSON.stringify(sides.map(handleKey));
  const [read,setRead]=useState<{identity:string; originals:ConflictOriginal[]|null}>();
  const [preview,setPreview]=useState(false),[checking,setChecking]=useState(false);
  const [scopeOpen,setScopeOpen]=useState(false),scopeId=useId();
  const launch=useRef<HTMLButtonElement>(null), title=useRef<HTMLHeadingElement>(null);
  const restore=useRef(false);
  useLayoutEffect(()=>{
    if (preview) title.current?.focus();
    else if (restore.current) {restore.current=false;launch.current?.focus({preventScroll:true});}
  },[preview]);
  useEffect(()=>{
    if (sides.length!==2) return;
    const request=new AbortController();
    void Promise.all(sides.map(side=>readExact(side,request.signal))).then(originals=>{
      if (request.signal.aborted) return;
      if (originals.every((record,i)=>record!==null&&handleKey(record)===handleKey(sides[i])))
        setRead({identity,originals:originals as ConflictOriginal[]});
      else setRead({identity,originals:null});
    }).catch(()=>{if (!request.signal.aborted) setRead({identity,originals:null});});
    return ()=>request.abort();
  },[identity,readExact]);
  if (comparison.state==='unavailable'||sides.length!==2)
    return <p className="claim-conflict--unavailable" role="status">These original passages aren’t available in this view.</p>;
  const verified=read?.identity===identity ? read.originals : undefined;
  if (verified===null) return <p className="claim-conflict--unavailable" role="status">Both exact passages could not be verified. No substitute was opened.</p>;
  if (verified===undefined) return <p role="status">Verifying both original passages…</p>;
  const dimensions=comparison.comparison;
  const originalPacket=investigationPacket(comparison,verified);
  const packet=originalPacket&&context?context.scopeLabel+'\n\n'+context.predicate+' · '+context.cohort.join(', ')+' · '+context.start+' – '+context.end+' · '+context.unit+'\n\n'+originalPacket:originalPacket;
  const close=()=>{restore.current=true;setPreview(false);};
  return <article className="claim-conflict" aria-label="Competing evidence"
    onKeyDown={event=>{if(event.key==='Escape'&&preview){event.preventDefault();close();}}}>
    <header>
      <div><p className="eyebrow">{fixture?'Fictional evidence comparison':'Evidence comparison'}</p>
        <h2>{takeaways[comparison.state]}</h2></div>
    </header>
    {dimensions && <dl className="claim-conflict__dimensions">
      <div><dt>Claim</dt><dd>{display[dimensions.predicate]}</dd></div>
      <div><dt>Audience</dt><dd>{display[dimensions.audience]}</dd></div>
      <div><dt>Time</dt><dd>{display[dimensions.time]}</dd></div>
      <div><dt>Unit</dt><dd>{display[dimensions.unit]}</dd></div>
    </dl>}
    {context&&<div className="claim-conflict__scope">
      <button type="button" className="quiet" aria-expanded={scopeOpen} aria-controls={scopeId}
        onClick={()=>setScopeOpen(open=>!open)}>Recorded comparison scope</button>
      <section id={scopeId} role="region" aria-label="Exact recorded comparison scope" hidden={!scopeOpen}>
        <dl className="claim-conflict__dimensions">
          {[
            ['Observed predicate',context.predicate],
            ['Customer cohort',context.cohort.join(' · ')],
            ['Window (UTC)',context.start+' – '+context.end],
            ['Measurement unit',context.unit],
          ].map(([label,value],index)=><div key={label} role="group" aria-labelledby={scopeId+'-label-'+index}>
            <dt id={scopeId+'-label-'+index}>{label}</dt><dd>{value}</dd>
          </div>)}
        </dl>
      </section>
    </div>}
    <p>{comparison.source_independence==='shared' ? 'These passages share a recorded origin. Repetition does not settle the disagreement.' :
      comparison.source_independence==='unknown' ? 'We don’t know whether these sources are independent.' :
      'These are distinct recorded origins. That does not settle which claim applies.'}</p>
    <div className="claim-conflict__passages">{verified.map((original,index)=><section key={handleKey(original)} aria-label={original.caption}>
      <h3>{original.caption}</h3><p>{roles[sides[index].authority]}</p>
      {context?<p>Lines {original.start_line}–{original.end_line}</p>:<p><code>{original.reference}</code> · {original.revision} · lines {original.start_line}–{original.end_line}</p>}
      <pre role="region" aria-label={'Original observation '+(index+1)} tabIndex={0}>{original.text}</pre>
    </section>)}</div>
    {comparison.state==='different_context' && <p>Neither passage resolves what happens under the other conditions.</p>}
    {comparison.state==='unresolved' && <p>The missing comparison details remain open.</p>}
    {packet && new TextEncoder().encode(packet).byteLength<=12000 && <button type="button" ref={launch} disabled={checking} onClick={()=>{if(!beforePreview){setPreview(true);return;}setChecking(true);void beforePreview().then(ok=>{if(ok)setPreview(true);else setRead({identity,originals:null});}).catch(()=>setRead({identity,originals:null})).finally(()=>setChecking(false));}}>Preview investigation</button>}
    {packet&&new TextEncoder().encode(packet).byteLength<=12000&&preview && <InvestigationPreview title="Why do these passages disagree?" packet={packet} titleRef={title}
      context="Two exact originals · No agent launched or billed · No policy changed"
      onClose={close}/>}
  </article>;
}
