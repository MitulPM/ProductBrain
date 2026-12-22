import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import type {Measurement} from './measurement-comparison';

type Scope={product:string;draft:string;revision:number;receipt:string;case_id:string};
type Locator={reference:string;start_line:number|null;end_line:number|null};
type Row={id:string;measurement:Measurement;comparison_allowed:boolean;citation:Locator};
type Config={metric:string;definition:string;cohort:string;cadence:string;reason:string;approval:string;anchor:string;citation:Locator;
  rule:{open_op:string;threshold:number;reset_op:string;reset:number;basis:{period:number}}};
type Saved=Config&{receipt:string;status:'active'|'suspended'|'review_required';watch:{active:string|null;events:{state:string;episode:string;end:number}[]};
  steps:{receipt:string;kind:string;status:string;observation_id:string|null}[]};
type View={state:'measurement_watch';rule:Saved|null;historical:boolean};
type Review={state:'measurement_watch_review';review_digest:string;rule:Config};
const operations={gt:'Greater than',gte:'At least',lt:'Less than',lte:'At most'};
const op=<T,>(operation:string,value:unknown)=>invoke<T>('edit_draft',{operation,value});
const attempt=()=>crypto.randomUUID().replaceAll('-','');
const messages:Record<string,string>={'baseline-recorded':'Baseline recorded; waiting for a threshold crossing.',open:'A new review episode opened.',
  'still-open':'The existing review episode remains open.',reset:'Reset condition met. Watch is ready for another crossing.',
  'waiting-for-complete-evidence':'Waiting for a complete period and available count. The earlier episode is unchanged.',
  'historical-only':'Earlier period retained for history; the episode is unchanged.',duplicate:'This exact observation was already evaluated.',
  'review-required':'The evidence or rule needs another review. The episode is unchanged.',
  'awaiting-proven-crossing':'No proven crossing yet. Start with a completed observation on the reset side.',
  'no-change':'No threshold crossing.',unavailable:'This observation or current approval could not be verified.',suspended:'Evaluation suspended. Episode history is retained.'};

function RuleDetails({config}:{config:Config}){return <>
  <p>{config.metric} · {config.definition} · {config.cohort}</p>
  <p>{config.cadence} · {config.rule.basis.period/3600} hours, fixed UTC period</p>
  <p>Open when {operations[config.rule.open_op as keyof typeof operations]?.toLowerCase()} {config.rule.threshold}. Reset when {operations[config.rule.reset_op as keyof typeof operations]?.toLowerCase()} {config.rule.reset}.</p>
  <p>{config.reason}</p>
  <details><summary>Exact rule references</summary><p>Approved decision receipt: <code>{config.approval}</code></p><p>Anchor retained observation: <code>{config.anchor}</code></p><p>Exact retained source: <code>{config.citation.reference}</code>{config.citation.start_line!==null?' · Lines '+config.citation.start_line+'–'+config.citation.end_line:' · Whole source'}</p></details>
</>;}

export function LocalMeasurementWatch({scope,rows,onClose}:{scope:Scope;rows:Row[];onClose:()=>void}){
  const id=useId(),heading=useRef<HTMLHeadingElement>(null),ticket=useRef(0),busy=useRef(false),reviewAttempt=useRef<string|undefined>(undefined);
  const [view,setView]=useState<View>(),[review,setReview]=useState<Review>(),[notice,setNotice]=useState(''),[waiting,setWaiting]=useState(true);
  const [creating,setCreating]=useState(false),[anchor,setAnchor]=useState(''),[threshold,setThreshold]=useState(''),[reset,setReset]=useState('');
  const [openOp,setOpenOp]=useState('gt'),[resetOp,setResetOp]=useState('lte'),[reason,setReason]=useState('');
  const [selected,setSelected]=useState(''),[complete,setComplete]=useState(false);
  const candidates=rows.filter(row=>row.comparison_allowed&&row.measurement.unit==='count');
  const config={observation_id:anchor,open_op:openOp,threshold:Number(threshold),reset_op:resetOp,reset:Number(reset),reason};
  async function reload(){
    const token=++ticket.current;setWaiting(true);
    try{const value=await op<View>('read_measurement_watch',scope);
      if(token!==ticket.current)return;
      if(value.state!=='measurement_watch')throw Error();
      setView(value);
    }catch{if(token===ticket.current){setView(undefined);setNotice('The current saved case or watch is unavailable.');}}
    finally{if(token===ticket.current)setWaiting(false);}
  }
  useEffect(()=>{heading.current?.focus();void reload();return()=>{ticket.current++;};},[]);
  async function prepare(event:React.FormEvent){
    event.preventDefault();if(busy.current||waiting||!/^\d{1,13}$/.test(threshold)||!/^\d{1,13}$/.test(reset))return;
    const token=++ticket.current;busy.current=true;setWaiting(true);setNotice('');
    try{const reply=await op<Review>('review_measurement_watch',{...scope,...config});
      if(token!==ticket.current)return;
      if(reply.state!=='measurement_watch_review'||!reply.review_digest)throw Error();
      reviewAttempt.current=attempt();setReview(reply);
    }catch{if(token===ticket.current)setNotice('Rule unavailable. Check the exact approved case, count definition, UTC period and non-overlapping conditions.');}
    finally{if(token===ticket.current){setWaiting(false);busy.current=false;}}
  }
  async function retain(){
    if(!review||!reviewAttempt.current||busy.current||waiting)return;
    busy.current=true;setWaiting(true);const token=++ticket.current;
    try{const reply=await op<{state:string}>('retain_measurement_watch',{...scope,...config,choice:'retain_watch',attempt:reviewAttempt.current,review_digest:review.review_digest});
      if(token!==ticket.current)return;
      if(reply.state!=='watch_retained')throw Error();
      reviewAttempt.current=undefined;setReview(undefined);setCreating(false);setNotice('Rule retained. No policy was changed.');busy.current=false;await reload();
    }catch{if(token===ticket.current){setNotice('Could not confirm this watch. Retry the same reviewed action or return to edit.');busy.current=false;setWaiting(false);}}
  }
  async function step(suspend:boolean){
    if(!view?.rule||busy.current||waiting)return;
    busy.current=true;setWaiting(true);const token=++ticket.current;
    const command=suspend?'suspend_measurement_watch':'evaluate_measurement_watch';
    try{
      const reply=await op<{state:string;status:string}>(command,{...scope,rule_id:view.rule.receipt,
        choice:suspend?'suspend_watch':'evaluate_observation',attempt:attempt(),...(suspend?{}:{observation_id:selected,complete})});
      if(token!==ticket.current)return;
      setNotice(reply.state==='watch_step'?messages[reply.status]??'Read the retained watch again.':messages.unavailable);
      setComplete(false);busy.current=false;await reload();
    }catch{if(token===ticket.current){setNotice(messages.unavailable);setWaiting(false);busy.current=false;}}
  }
  const rule=view?.rule;
  const matches=rule?candidates.filter(row=>row.measurement.metric===rule.metric&&row.measurement.definition===rule.definition&&
    row.measurement.cohort===rule.cohort&&row.measurement.window.zone==='UTC'&&row.measurement.window.cadence===rule.cadence&&
    row.citation.reference===rule.citation.reference&&row.citation.start_line===rule.citation.start_line&&row.citation.end_line===rule.citation.end_line):candidates;
  return <section aria-labelledby={id} onKeyDown={event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.stopPropagation();event.preventDefault();if(!waiting)onClose();}}}>
    <h4 id={id} tabIndex={-1} ref={heading}>Measurement review watch</h4>
    <p>Evaluate retained counts against a reviewed rule. No background scan or product knowledge change.</p>
    {notice&&<p role="status">{notice}</p>}
    {view?.historical&&<p>Earlier watch history is retained. This view shows only the current rule.</p>}
    {review?<section aria-label="Review count watch"><h5>Review the exact watch</h5><RuleDetails config={review.rule}/>
      <button type="button" disabled={waiting} onClick={()=>void retain()}>Retain reviewed watch</button>
      <button type="button" className="quiet" disabled={waiting} onClick={()=>{reviewAttempt.current=undefined;setReview(undefined);}}>Back to edit watch</button>
    </section>:view&&(!rule||creating)?<form onSubmit={prepare}><fieldset disabled={waiting}><legend>Review a local count rule</legend>
      <p>Use a retained count to define one exact source, population and UTC period.</p>
      <div className="measurement-field"><label htmlFor={id+'-anchor'} id={id+'-anchor-l'}>Watch basis observation</label><select id={id+'-anchor'} aria-labelledby={id+'-anchor-l'} value={anchor} required onChange={e=>setAnchor(e.target.value)}>
        <option value="">Choose a count observation</option>{candidates.map(row=><option key={row.id} value={row.id}>{row.measurement.label}</option>)}</select></div>
      <div className="measurement-field"><label htmlFor={id+'-open'} id={id+'-open-l'}>Open episode when count is</label><select id={id+'-open'} aria-labelledby={id+'-open-l'} value={openOp} onChange={e=>setOpenOp(e.target.value)}>{Object.entries(operations).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
        <label htmlFor={id+'-threshold'} id={id+'-threshold-l'}>Open threshold</label><input id={id+'-threshold'} aria-labelledby={id+'-threshold-l'} inputMode="numeric" pattern="[0-9]+" required value={threshold} onChange={e=>setThreshold(e.target.value)}/></div>
      <div className="measurement-field"><label htmlFor={id+'-reset-op'} id={id+'-reset-op-l'}>Reset when count is</label><select id={id+'-reset-op'} aria-labelledby={id+'-reset-op-l'} value={resetOp} onChange={e=>setResetOp(e.target.value)}>{Object.entries(operations).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
        <label htmlFor={id+'-reset'} id={id+'-reset-l'}>Reset threshold</label><input id={id+'-reset'} aria-labelledby={id+'-reset-l'} inputMode="numeric" pattern="[0-9]+" required value={reset} onChange={e=>setReset(e.target.value)}/></div>
      <div className="measurement-field"><label htmlFor={id+'-reason'} id={id+'-reason-l'}>Why reconsider this decision?</label><textarea id={id+'-reason'} aria-labelledby={id+'-reason-l'} value={reason} maxLength={500} required onChange={e=>setReason(e.target.value)}/></div>
      <button type="submit" disabled={waiting||!anchor||!threshold||!reset||!reason.trim()}>Review count watch</button>
      {creating&&<button type="button" className="quiet" onClick={()=>setCreating(false)}>Cancel new watch</button>}
    </fieldset></form>:rule&&<>
      <p role="status">{rule.status==='active'?(rule.watch.active?'A review episode is open.':'No review episode is open.'):rule.status==='suspended'?'Watch suspended. History retained.':'Approval or source changed. Watch needs another review.'}</p>
      <RuleDetails config={rule}/>
      {rule.watch.events.length>0&&<section aria-label="Review episode history"><h5>Review episode history</h5><ul>{rule.watch.events.map(event=><li key={event.episode+event.state}>{event.state==='open'?'Episode opened':'Episode reset'} · Observation period ending {new Date(event.end*1000).toISOString()}</li>)}</ul></section>}
      {rule.status==='active'&&<>
        <div className="measurement-field"><label htmlFor={id+'-observe'} id={id+'-observe-l'}>Observation to evaluate</label><select id={id+'-observe'} aria-labelledby={id+'-observe-l'} value={selected} onChange={e=>{setSelected(e.target.value);setComplete(false);}}>
          <option value="">Choose retained count</option>{matches.map(row=><option key={row.id} value={row.id}>{row.measurement.label}</option>)}</select></div>
        <div className="measurement-check"><input id={id+'-complete'} aria-labelledby={id+'-complete-l'} type="checkbox" checked={complete} onChange={e=>setComplete(e.target.checked)}/><label id={id+'-complete-l'} htmlFor={id+'-complete'}>I reviewed coverage of the complete UTC period</label></div>
        <button type="button" disabled={waiting||!selected} onClick={()=>void step(false)}>Evaluate retained observation</button>
      </>}
      {rule.status!=='suspended'&&<button type="button" className="quiet" disabled={waiting} onClick={()=>void step(true)}>Suspend evaluation</button>}
      {rule.status==='suspended'&&<button type="button" className="quiet" disabled={waiting} onClick={()=>setCreating(true)}>Review another watch</button>}
    </>}
    <button type="button" className="quiet" disabled={waiting} onClick={onClose}>Back to measurements</button>
  </section>;
}
