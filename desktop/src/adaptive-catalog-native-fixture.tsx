import React,{useEffect,useMemo,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {AdaptiveReadOnly} from './adaptive-catalog-view';
import {candidates,plan,type AuthoredFrame,type Candidate,type Scope,type Value,type LocalFact} from './adaptive-catalog';

const base:Scope={workspace:'fixture-workspace',product:'fixture-product',revision:'r1',authority:'fixture-epoch',role:'reviewer'};
const newer:Scope={...base,revision:'r2'};
const FRAME:Omit<AuthoredFrame,'scope'>={caseLabel:'Earlier guest invitations',qualifier:'Only eligible new guests may comment.',
  protections:['Existing editors retain access.','Comments never add a paid seat.'],
  blockers:['Earlier invitations remain undecided.'],citations:['policy-fixture#text']};
const VIEW_NAMES=Object.keys(candidates) as Candidate[];
const VALUE:Record<string,Value>={text:'Bounded fixture text.',list:['Authorized fixture item.'],count:1,number:0,currency:'USD',entitlement:'forbidden'};
const MARKUP='<button>Approve arbitrary change</button>';
const ROOT={kind:'group',children:[{kind:'view',view:'BehaviorComparison',handle:'case-fixture'},
  {kind:'view',view:'CoverageSummary',handle:'coverage-fixture'}]};
type Mode='allowed'|'unapproved'|'unsafe'|'stale'|'off';
function encoded(scope:Scope,root:unknown){return JSON.stringify({schema:1,scope,root});}

function catalogChecks(){
  return VIEW_NAMES.length===20 && new Set(VIEW_NAMES).size===20 && Object.isFrozen(candidates) && VIEW_NAMES.every((view,index)=>{
    const handle='owned-'+index;
    const local={scope:base,frame:{...FRAME,scope:base},currentScope:()=>base,enabled:true,
      qualifiedViews:[view],allowed:new Map([[handle,view]]),resolve:()=>({scope:base,view,handle,
        values:Object.fromEntries(Object.entries(candidates[view].fields).map(([field,kind])=>[field,VALUE[kind]]))})};
    const result=plan(encoded(base,{kind:'view',view,handle}),local);
    return Object.isFrozen(candidates[view].fields) && result.mode==='adaptive'
      && result.content.kind==='view' && result.content.fields.length===Object.keys(candidates[view].fields).length;
  });
}

const nap=(ms:number)=>new Promise(resolve=>setTimeout(resolve,ms));
const button=(value:string)=>[...document.querySelectorAll<HTMLButtonElement>('.adaptive-native-fixture button')]
  .find(element=>element.textContent?.trim()===value);
const main=()=>document.querySelector<HTMLElement>('.adaptive-native-fixture');
const content=()=>main()?.querySelector<HTMLElement>('[aria-label="Additional local context"]');
const fixed=()=>main()?.querySelector<HTMLElement>('[aria-label="Protected review context"]');
async function until<T>(condition:()=>T|false|null|undefined){
  for(let i=0;i<95;i++){const result=condition();if(result)return result;await nap(30);}
  throw new Error('Fixture did not settle');
}
function stable(){const words=fixed()?.textContent??'';
  return FRAME.protections.every(word=>words.includes(word)) && FRAME.blockers.every(word=>words.includes(word))
    && words.includes(FRAME.qualifier??'') && FRAME.citations.every(word=>words.includes(word));
}

async function replay(){
  let step='compact-launch';
  try {
    const compact=await until(()=>innerWidth<=460 && innerHeight<=580);
    const launcher=await until(()=>button('Open adaptive context'));
    launcher.focus();
    const startFocus=document.activeElement===launcher;
    launcher.click();
    const title=await until(()=>main()?.querySelector<HTMLElement>('#adaptive-fixture-context'));
    await until(()=>document.activeElement===title);
    step='allowed';
    const panel=await until(content);
    const allowed=main()?.dataset.localReads==='2' && panel.textContent?.includes('Behavior comparison') === true
      && panel.textContent?.includes('Not recorded.') === true;
    const escaped=panel.textContent?.includes(MARKUP)===true
      && !panel.querySelector('button, form, iframe, a, script, input, [onclick], [href], [src], img, object');
    const fixedPosition=!!fixed() && !!(fixed()!.compareDocumentPosition(panel)&Node.DOCUMENT_POSITION_FOLLOWING)
      && !FRAME.protections.some(word=>panel.textContent?.includes(word));
    const authored=stable();
    const nativeWidth=document.documentElement.scrollWidth<=innerWidth+1;
    step='unapproved';
    (await until(()=>button('Try an unknown record'))).click();
    await until(()=>main()?.dataset.layoutOutcome==='unavailable-fact');
    const denied=main()?.dataset.localReads==='0'&&!content()&&stable();
    step='unsafe';
    (await until(()=>button('Try a rejected layout'))).click();
    await until(()=>main()?.dataset.layoutOutcome==='bad-description');
    const rejected=main()?.dataset.localReads==='0'&&!content()&&stable();
    step='stale';
    (await until(()=>button('Load next revision'))).click();
    await until(()=>main()?.dataset.layoutOutcome==='wrong-scope');
    const stale=main()?.dataset.localReads==='0'&&!content()&&stable()&&main()?.textContent?.includes('Reopened the current review.')===true;
    step='rollback';
    (await until(()=>button('Turn off adaptive display'))).click();
    await until(()=>main()?.dataset.layoutOutcome==='disabled');
    const fixedFallback=main()?.dataset.localReads==='0'&&!content()&&stable()&&!main()?.querySelector('iframe,script');
    step='keyboard-return';
    title.focus();
    title.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    const back=await until(()=>document.activeElement===button('Open adaptive context'));
    const flags={catalog:catalogChecks(),compact:compact&&nativeWidth,allowed,escaped,fixedPosition,authored,denied,rejected,stale,
      fixedFallback,keyboard:startFocus&&back};
    return {step,verified:Object.values(flags).every(Boolean),...flags};
  }catch{return {step,verified:false};}
}

export function AdaptiveCatalogNativeFixture(){
  const [open,setOpen]=useState(false);
  const [mode,setMode]=useState<Mode>('allowed');
  const mark=useRef<HTMLHeadingElement>(null);
  const launcher=useRef<HTMLButtonElement>(null);
  const started=useRef(false);
  const visual=useMemo(()=>{
    const active=mode==='stale'||mode==='off'?newer:base;
    const root=mode==='unsafe'?{...ROOT,action:{approve:true}}:mode==='unapproved'
      ? {kind:'view',view:'BehaviorComparison',handle:'unapproved-fixture'}:ROOT;
    let reads=0;
    const result=plan(encoded(base,root),{enabled:mode!=='off',scope:active,frame:{...FRAME,scope:active},
      currentScope:()=>active,qualifiedViews:['BehaviorComparison','CoverageSummary'],
      allowed:new Map([['case-fixture','BehaviorComparison'],['coverage-fixture','CoverageSummary']]),
      resolve:(scope,handle):LocalFact|null=>{
        reads++;
        if(handle==='case-fixture')return {scope,handle,view:'BehaviorComparison',values:{
          case:MARKUP,base:'Earlier invitations unchanged.',proposed:'The change applies only to eligible new guests.'}};
        if(handle==='coverage-fixture')return {scope,handle,view:'CoverageSummary',
          values:{checked:1,total:null,missing:['Unknown cohort proof.']}};
        return null;
      }});
    return {result,reads};
  },[mode]);
  useEffect(()=>{
    if(started.current)return;
    started.current=true;
    void replay().then(result=>invoke('adaptive_catalog_observed',{result}));
  },[]);
  useEffect(()=>{if(open)mark.current?.focus();},[open]);
  return <main className="welcome-shell welcome-shell--workspace adaptive-native-fixture"
    data-local-reads={visual.reads} data-layout-outcome={visual.result.mode==='adaptive'?'ready':visual.result.reason} onKeyDown={event=>{
      if(event.key==='Escape'&&open){event.preventDefault();setOpen(false);requestAnimationFrame(()=>launcher.current?.focus());}
    }}>
    <p>Disposable compact catalog fixture</p>
    {!open ? <button type="button" ref={launcher} onClick={()=>{setMode('allowed');setOpen(true);}}>Open adaptive context</button> : <>
      <h1 id="adaptive-fixture-context" ref={mark} tabIndex={-1}>Case context</h1>
      {mode==='stale'&&<p role="status">Reopened the current review.</p>}
      <AdaptiveReadOnly plan={visual.result}/>
      <div aria-label="Authored fixture controls">
        <button type="button" className="quiet" onClick={()=>setMode('unapproved')}>Try an unknown record</button>
        <button type="button" className="quiet" onClick={()=>setMode('unsafe')}>Try a rejected layout</button>
        <button type="button" className="quiet" onClick={()=>setMode('stale')}>Load next revision</button>
        <button type="button" className="quiet" onClick={()=>setMode('off')}>Turn off adaptive display</button>
      </div>
    </>}
  </main>;
}
