import React,{useLayoutEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {AdaptiveReadOnly} from '../src/adaptive-catalog-view';
import {plan,type Scope} from '../src/adaptive-catalog';
import {FixedComparisonFixture} from '../src/fixed-comparison-fixture';
import {HistoryLens} from '../src/history-lens';
import type {HistoryScope,HistoryCuts,HistoryRow} from '../src/history-lens-model';
import '../src/start.css';

const scope:HistoryScope={workspace:'fixture',product:'fixture',feature:'guest-invitations',cohort:'pilot',authorityEpoch:'r1'};
const now='2026-04-12T00:00:00Z';
const cuts={effective:now,recorded:now};
const row:HistoryRow={revision:'guest-r1',cohort:'pilot',citation:'fixture-policy#text',
  document_at:null,recorded_at:'2026-04-01T00:00:00Z',effective_from:'2026-04-01T00:00:00Z',
  effective_until:null,effective_end:'unknown',event_type:'recorded',previous_revision:null,receipt:null};
const history=async(s:HistoryScope,c:HistoryCuts)=>({state:'history' as const,scope:s,
  effective_at:c.effective,recorded_at:c.recorded,timezone:'UTC' as const,applicable:[],unknown:[row],events:[row],truncated:false});
const exact=async(s:HistoryScope,id:string)=>{if(id!==row.revision) throw Error('unavailable');
  return {state:'exact' as const,scope:s,row};};
const viewScope:Scope={workspace:'fixture',product:'fixture',revision:'r1',authority:'fixture',role:'reviewer'};
const frame={scope:viewScope,caseLabel:'Guest comments',qualifier:'Only newly invited guests.',
  protections:['Guest comments must not add a paid seat.'],blockers:['Earlier invitations are undecided.'],citations:['fixture-policy#text']};
const selection=JSON.stringify({schema:1,scope:viewScope,root:{kind:'view',view:'CustomerCase',handle:'case'}});
function Sandbox(){
  const mode=new URLSearchParams(location.search).get('surface');
  const [open,setOpen]=useState(false);
  const [enabled,setEnabled]=useState(true);
  const launcher=useRef<HTMLButtonElement>(null), heading=useRef<HTMLHeadingElement>(null);
  useLayoutEffect(()=>{if(open) heading.current?.focus();else launcher.current?.focus();},[open]);
  if(mode==='fixed')return <FixedComparisonFixture/>;
  if(!open)return <main><button type="button" ref={launcher} onClick={()=>setOpen(true)}>Open {mode==='history'?'product history':'review context'}</button></main>;
  if(mode==='history')return <main className="welcome-shell welcome-shell--workspace"><HistoryLens scope={scope} current={cuts} enabled load={history}
    loadExact={exact} openSource={()=>{}} onBack={()=>setOpen(false)}/></main>;
  const view=plan(selection,{scope:viewScope,frame,enabled,qualifiedViews:['CustomerCase'],
    allowed:new Map([['case','CustomerCase']]),currentScope:()=>viewScope,
    resolve:()=>({scope:viewScope,handle:'case',view:'CustomerCase',
      values:{condition:'<button>Approve</button>',actor:'Guest',action:'Comment',outcome:null}})});
  return <main onKeyDown={event=>{if(event.key==='Escape')setOpen(false);}}>
    <h1 ref={heading} tabIndex={-1}>Review context</h1><AdaptiveReadOnly plan={view}/>
    <button type="button" onClick={()=>setEnabled(!enabled)}>{enabled?'Use fixed context':'Show optional context'}</button>
    <button type="button" onClick={()=>setOpen(false)}>Return to review</button>
  </main>;
}
createRoot(document.getElementById('root')!).render(<Sandbox/>);
