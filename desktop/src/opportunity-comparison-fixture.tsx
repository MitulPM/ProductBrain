import React,{useEffect,useRef,useState} from 'react';
import {OpportunityComparison} from './opportunity-comparison';
import {opportunityScopeKey,type ScopedComparison,type Source} from './opportunity-comparison-model';
import {opportunityFixtureScope,opportunityFixtureView} from './opportunity-comparison-fixture-model';

const originals:Readonly<Record<string,string>>={
  'fixture-interview#text':'I couldn’t tell which invites would add a seat, so I asked support first.',
  'fixture-goal#text':'Reduce repeated billing questions without removing guest access.',
  'fixture-week1#text':'First December pilot record: eight support requests about guest invitations.',
  'fixture-week2#text':'Revised December pilot record: fourteen support requests about guest invitations.',
  'fixture-role-study#text':'Guided session notes: role names were confusing. The redesign is untested.',
  'fixture-threshold#text':'Reconsider the invite investigation when the December pilot records at least twelve invite support requests.',
};
export function OpportunityComparisonFixture(){
  const [product,setProduct]=useState('firline-billing');
  const [updated,setUpdated]=useState(false);
  const [view,setView]=useState<ScopedComparison|null>(null);
  const [previous,setPrevious]=useState<ScopedComparison>();
  const [source,setSource]=useState<Source|null>(null);
  const [opened,setOpened]=useState(true);
  const origin=useRef<HTMLElement|null>(null),sourceTitle=useRef<HTMLHeadingElement>(null),openButton=useRef<HTMLButtonElement>(null);
  const current=opportunityFixtureScope(product,updated),key=opportunityScopeKey(current);
  const visibleSource=source&&opportunityScopeKey(source.scope)===key?source:null;
  useEffect(()=>{
    let eligible=true;
    const scope=opportunityFixtureScope(product,updated);
    // Intentionally permit the transport to finish out of order, but discard
    // the late results before display. The component checks scope again.
    window.setTimeout(()=>{if(eligible)setView(opportunityFixtureView(scope));},product==='firline-billing'?165:15);
    return()=>{eligible=false;};
  },[product,updated]);
  return <main className="welcome-shell welcome-shell--workspace">
    <header>
      <label>Fictional Firline workspace<select value={product} onChange={event=>{
        setProduct(event.target.value);setUpdated(false);setPrevious(undefined);setSource(null);
      }}><option value="firline-billing">Firline · Billing</option><option value="firline-access">Firline · Access</option></select></label>
      {product==='firline-billing'&&!updated&&view?.scope.product===product&&<button className="quiet" type="button" onClick={()=>{
        setPrevious(view);setUpdated(true);setSource(null);
      }}>Load revised pilot evidence</button>}
    </header>
    {opened?<OpportunityComparison scope={current} view={view} previous={previous} fixture onBack={()=>{
      setOpened(false);setSource(null);requestAnimationFrame(()=>openButton.current?.focus());
    }} openSource={entry=>{
      origin.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
      setSource(entry);requestAnimationFrame(()=>sourceTitle.current?.focus());
    }}/>:<button type="button" className="quiet" ref={openButton} onClick={()=>setOpened(true)}>Compare opportunities</button>}
    {visibleSource&&<aside aria-label="Original fictional source">
      <h2 ref={sourceTitle} tabIndex={-1}>{visibleSource.label}</h2>
      <pre>{originals[visibleSource.ref]}</pre>
      <button type="button" className="quiet" onClick={()=>{
        setSource(null);requestAnimationFrame(()=>origin.current?.focus());
      }}>Return to comparison</button>
    </aside>}
  </main>;
}
