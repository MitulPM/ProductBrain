import React,{useLayoutEffect,useRef,useState} from 'react';
import './linear-intent-evidence.css';

type LinearSource={provider:'linear';account:string;team:string;project:string;issue:string;revision:string};
type IssueObservation={
  source:LinearSource; edited_at:string; recorded_at:string; editor_id:string; title:string; text:string;
  status:string; link_state:'linked'|'withdrawn'|'unknown'; content_type:'text/plain; charset=utf-8';
  authority:'reported_intent'; deployment_proven:false; knowledge_approved:false;
};
export type LinearIntentView={
  state:'linear_intent'; mode:'exact_revision'|'history'; case:{id:string;revision:string};
  current_revision:string|null; backlink:'linked'|'withdrawn'|'unknown'|'ambiguous';
  observations:IssueObservation[]; authority:'read_only_report'; outbound_update:false; knowledge_approved:false;
}|{state:'unavailable'};
type Props={view:LinearIntentView; scopeKey:string; initialRevision?:string; fixture?:boolean};

const statusCopy:Record<string,string>={triage:'Triage',backlog:'Backlog',planned:'Planned',
  in_progress:'In progress',done:'Done',closed:'Closed',canceled:'Canceled'};

export function LinearIntentEvidence(props:Props) {
  // The caller changes scopeKey on workspace, case and authority changes.
  return <ScopedIntent key={props.scopeKey} {...props}/>;
}
function ScopedIntent({view,initialRevision,fixture}:Props) {
  const [selected,setSelected]=useState(initialRevision);
  const readerTitle=useRef<HTMLHeadingElement>(null),heading=useRef<HTMLHeadingElement>(null);
  const rowButtons=useRef(new Map<string,HTMLButtonElement>()),returnTo=useRef<string|undefined>(undefined),restore=useRef(false);
  const current=view.state==='linear_intent'&&view.authority==='read_only_report'&&view.outbound_update===false
    ? view.observations.find(row=>row.source.revision===selected&&row.authority==='reported_intent'&&
        row.content_type==='text/plain; charset=utf-8') : undefined;
  useLayoutEffect(()=>{
    if(current)readerTitle.current?.focus();
    else if(restore.current){
      restore.current=false;
      (rowButtons.current.get(returnTo.current??'')??heading.current)?.focus({preventScroll:true});
    }
  },[current]);
  if(view.state==='unavailable'||view.authority!=='read_only_report'||view.outbound_update!==false||
     view.knowledge_approved!==false) return <p role="status">The selected issue is not available in this scope.</p>;
  const close=()=>{returnTo.current=selected;restore.current=true;setSelected(undefined);};
  return <section className="linear-intent" aria-label="Attributed issue evidence" onKeyDown={event=>{
    if(event.key==='Escape'&&current){event.preventDefault();close();}
  }}>
    <h3 tabIndex={-1} ref={heading}>{fixture?'Tracked request · fictional example':'Tracked request'}</h3>
    <p>Reported intent only. Issue status does not prove deployment or confirm product policy.</p>
    {view.backlink==='withdrawn'&&<p role="status">This source-to-case link was removed. Earlier revisions remain available as history.</p>}
    {view.backlink==='ambiguous'&&<p role="status">The current issue revision is ambiguous. Inspect the original records.</p>}
    {view.backlink==='unknown'&&view.mode==='history'&&<p>The current link could not be established.</p>}
    {current?<section aria-label="Exact issue wording" className="linear-intent__original">
      <h4 tabIndex={-1} ref={readerTitle}>{current.title}</h4>
      <p>{statusCopy[current.status]??'Status unavailable'} · Revision {current.source.revision}</p>
      <p>Team {current.source.team} · Project {current.source.project} · Issue {current.source.issue}</p>
      <p>Attributed editor: {current.editor_id} · Edited <time dateTime={current.edited_at}>{current.edited_at}</time></p>
      <p>Recorded <time dateTime={current.recorded_at}>{current.recorded_at}</time></p>
      <pre tabIndex={0}>{current.text}</pre>
      <button type="button" className="quiet" onClick={close}>Return to issue revisions</button>
    </section>:<ul className="linear-intent__revisions" aria-label="Original issue revisions">{view.observations.map(row=><li key={row.source.revision}>
      <button type="button" className="quiet" ref={node=>{if(node)rowButtons.current.set(row.source.revision,node);
        else rowButtons.current.delete(row.source.revision);}} onClick={()=>setSelected(row.source.revision)}>
        Open revision {row.source.revision}
      </button>
      <span> {statusCopy[row.status]??'Status unavailable'} · <time dateTime={row.edited_at}>{row.edited_at}</time></span>
    </li>)}</ul>}
  </section>;
}
