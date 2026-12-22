import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {evidenceCaption} from './evidence-library-model';
import {listRetained} from './workspace-evidence';
import {keptEvidenceRoute,type WorkspaceRoute} from './workspace-navigation';

type Snapshot=Awaited<ReturnType<typeof listRetained>>;
export function ProductKeptContext({product,visible,navigate,returning}:{
  product:string;visible:boolean;returning:boolean;navigate:(route:WorkspaceRoute)=>unknown;
}) {
  const id=useId();
  const summary=useRef<HTMLElement>(null), returnSource=useRef<string|undefined>(undefined);
  const buttons=useRef(new Map<string,HTMLButtonElement>());
  const [open,setOpen]=useState(false);
  const [state,setState]=useState<Snapshot|'checking'>('checking');
  useLayoutEffect(()=>{
    let active=true;
    setState('checking');
    if(visible&&open)void listRetained(product).then(result=>{if(active)setState(result);});
    return ()=>{active=false;};
  },[product,visible,open]);
  useLayoutEffect(()=>{
    if(!visible||state==='checking'||!returnSource.current)return;
    const reference=returnSource.current;
    returnSource.current=undefined;
    if(returning)(buttons.current.get(reference)??summary.current)?.focus();
  },[visible,state,returning]);
  const nameCounts=new Map<string,number>(), namePositions=new Map<string,number>();
  if(state&&state!=='checking')for(const row of state.rows){
    const name=evidenceCaption(row.caption,row.reference);
    nameCounts.set(name,(nameCounts.get(name)??0)+1);
  }
  return <details onToggle={event=>setOpen(event.currentTarget.open)}>
    <summary id={id} ref={summary}>Sources kept for this product</summary>
    {visible&&open&&<section aria-labelledby={id}>
    {state==='checking'?<p role="status">Checking kept sources…</p>:
      !state?<p role="status">Kept sources couldn’t be checked.</p>:<>
        {state.partial&&<p role="status">Not all kept sources could be checked.</p>}
        {!state.rows.length&&!state.partial&&<p>No sources kept from discovery.</p>}
        {state.rows.length>0&&<>
          <p>Kept as evidence, not approved product knowledge.</p>
          <ul>{state.rows.map(row=>{
            const route=keptEvidenceRoute(product,{kind:'evidence',id:row.reference,exactSource:row.source_id});
            const name=evidenceCaption(row.caption,row.reference),count=nameCounts.get(name)??1;
            const position=(namePositions.get(name)??0)+1;
            namePositions.set(name,position);
            return route?<li key={row.reference}><button className="quiet" type="button"
              ref={node=>{if(node)buttons.current.set(row.reference,node);else buttons.current.delete(row.reference);}}
              onClick={()=>{returnSource.current=row.reference;navigate(route);}}>
              {count>1?`${name} · source ${position} of ${count}`:name}
            </button></li>:null;
          })}</ul>
        </>}
      </>}
    </section>}
  </details>;
}
