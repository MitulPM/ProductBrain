import {useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';

type Group={cause:string;question:string;category:"question"|"blocker";reference:string;generation:number;observations:number;deferred:boolean;earlier_deferral?:{generation:number;receipt:string;reason:string;recorded:string};last_review?:{classification:string;reason:string}};
type Quote={reference:string;caption:string;text:string};
type Command={kind:string;[key:string]:string};
type Reply={state:string;groups?:Group[];row?:Command;quotes?:Quote[];token?:string};
const run=(value:object)=>invoke<Reply>('edit_draft',{operation:'attention_observations',value});
export function AttentionObservations(){
 const [groups,setGroups]=useState<Group[]|null>(null),[command,setCommand]=useState<Command|null>(null),[preview,setPreview]=useState<Reply|null>(null),[status,setStatus]=useState(''),[busy,setBusy]=useState(false);
 const epoch=useRef(0),heading=useRef<HTMLHeadingElement>(null),homeHeading=useRef<HTMLHeadingElement>(null),opener=useRef<HTMLButtonElement|null>(null);
 async function refresh(){try{const r=await run({action:'read'});setGroups(r.state==='observations'&&Array.isArray(r.groups)?r.groups:null);}catch{setGroups(null);}}
 useEffect(()=>{void refresh();return()=>{epoch.current++;};},[]);
 function edit(value:Command){epoch.current++;setCommand(value);setPreview(null);setStatus('');}
 async function prepare(value:Command){const ticket=++epoch.current;setBusy(true);setPreview(null);
  try{const r=await run({action:'preview',command:value});if(ticket!==epoch.current)return;if(r.state!=='observation_preview'||!r.token||!r.quotes){setStatus('Exact source or review unavailable.');return;}setPreview(r);}
  catch{if(ticket===epoch.current)setStatus('Exact source or review unavailable.');}finally{setBusy(false);}}
 useEffect(()=>{if(preview)heading.current?.focus();},[preview]);
 async function commit(){if(!command||!preview?.token||busy)return;setBusy(true);
  try{const r=await run({action:'commit',command,choice:'record_owner_observation',token:preview.token,attempt:crypto.randomUUID().replaceAll('-','')});setStatus(r.state==='recorded'?'Owner observation recorded.':'Review changed; no new observation recorded.');setPreview(null);setCommand(null);await refresh();homeHeading.current?.focus();}
  catch{setStatus('Result unavailable. Refresh before retrying.');}finally{setBusy(false);}}
 const field=(key:string,label:string)=> <label key={key}>{label}<input aria-label={label} type="text" value={command?.[key]??''} disabled={busy} onChange={e=>command&&edit({...command,[key]:e.target.value})}/></label>;
 const choose=(g:Group,kind:string,button:HTMLButtonElement)=>{opener.current=button;const c:Command=kind==='inspect'?{kind,cause:g.cause}:kind==='defer'?{kind,cause:g.cause,reason:''}:{kind,cause:g.cause,reference:'',classification:'',reason:'',question:g.question};edit(c);if(kind==='inspect')void prepare(c);};
 return <section aria-label="Owner evidence questions">
   <h3 tabIndex={-1} ref={homeHeading}>Owner evidence questions</h3>
   <p>Questions you record against exact attached evidence. Sources haven’t been scanned; materiality is your judgment.</p>
   <button type="button" disabled={busy} onClick={e=>{opener.current=e.currentTarget;edit({kind:'observe',reference:'',question:'',category:'question'});}}>Record evidence observation</button>
   {groups===null?<p role="status">Evidence questions unavailable.</p>:<>
    <h4>{`${groups.filter(g=>!g.deferred).length} questions for review`}</h4>
    {groups.map(g=><article key={g.cause} aria-label={g.question}><h4>{g.question}</h4><p>{`${g.observations} recorded observations`}</p>{g.category==="blocker"&&<p>Blocker reported by owner (effects unverified).</p>}
     <p>{g.deferred?'Deferred until owner-reviewed material change':'Needs review'}</p>
     {g.earlier_deferral&&<p aria-label={`Earlier deferral: ${g.earlier_deferral.reason} · ${g.earlier_deferral.recorded}`}>{`Earlier deferral: ${g.earlier_deferral.reason} · ${g.earlier_deferral.recorded}`}</p>}
     {!g.deferred&&g.earlier_deferral&&g.generation!==g.earlier_deferral.generation&&<p>Returned after owner-reviewed material change.</p>}
     {g.last_review&&<p aria-label={`${g.last_review.classification==='material'?'Owner marked material':'Owner marked formatting only'}: ${g.last_review.reason}`}>{`${g.last_review.classification==='material'?'Owner marked material':'Owner marked formatting only'}: ${g.last_review.reason}`}</p>}
     <button disabled={busy} onClick={e=>choose(g,'inspect',e.currentTarget)}>Inspect evidence: {g.question}</button>
     {!g.deferred&&<button disabled={busy} onClick={e=>choose(g,'defer',e.currentTarget)}>Defer: {g.question}</button>}
     <button disabled={busy} onClick={e=>choose(g,'classify',e.currentTarget)}>Review linked revision: {g.question}</button>
    </article>)}</>}
   {command&&<section aria-label="Evidence observation review"><h4>{command.kind==='observe'?'New observation':command.kind==='classify'?'Review linked revision':command.kind==='defer'?'Defer evidence question':'Inspect evidence'}</h4>
    {command.kind==='observe'&&<>{field('reference','Exact evidence reference')}{field('question','Evidence question')}<label>Observation category<select aria-label="Observation category" value={command.category} disabled={busy} onChange={e=>edit({...command,category:e.target.value})}><option value="question">Question</option><option value="blocker">Blocker reported by owner</option></select></label></>}
    {command.kind==='classify'&&<>{field('reference','Exact replacement reference')}{field('question','Question after review')}{field('reason','Owner reason')}
      <label>Change classification<select aria-label="Change classification" value={command.classification} disabled={busy} onChange={e=>edit({...command,classification:e.target.value})}><option value="">Choose classification</option><option value="formatting">Formatting only</option><option value="material">Material change</option></select></label></>}
    {command.kind==='defer'&&field('reason','Deferral reason')}
    {command.kind!=='inspect'&&<button disabled={busy} onClick={()=>void prepare(command)}>Preview owner action</button>}
    {preview&&<><h4 tabIndex={-1} ref={heading}>Exact evidence for review</h4>
      {preview.quotes?.map((q,i)=><section key={q.reference} aria-label={'Evidence revision '+(i+1)}><h5>{q.caption}</h5><p>{q.reference}</p><pre tabIndex={0}>{q.text}</pre></section>)}
      {command.kind!=='inspect'&&<button disabled={busy} onClick={()=>void commit()}>Confirm owner action</button>}</>}
    <button disabled={busy} onClick={()=>{epoch.current++;setCommand(null);setPreview(null);if(opener.current?.isConnected)opener.current.focus();else homeHeading.current?.focus();}}>Close owner review</button>
   </section>}
   {status&&<p role="status">{status}</p>}
 </section>;
}
