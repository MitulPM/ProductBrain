import React,{useEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {Relationships} from './relationships';
import {graphFixtureRead,graphFixtureRoot,graphFixtureScope} from './relationships-fixture-model';
import {pageFromAuthorizedTrace,traceAddress,type DependencyTrace,type GraphScope,type PageRequest,type RelatedNode} from './relationships-model';

export type RelationshipFixturePacket={state:'dependency_graph_replay';trace:DependencyTrace;
  proof:Record<'path'|'cycle'|'bounded'|'staleRefused'|'directOnly'|'exactSources',boolean>;
  sources:Record<string,string>};
const delay=(ms:number)=>new Promise(resolve=>setTimeout(resolve,ms));
async function until<T>(check:()=>T){
  for(let i=0;i<110;i++){
    const passed=check();
    if(passed)return passed;
    await delay(35);
  }
  throw new Error('Relationship fixture step did not settle.');
}
const button=(title:string)=>[...document.querySelectorAll<HTMLButtonElement>('button')]
  .find(n=>n.textContent?.trim()===title&&n.getClientRects().length>0&&!n.disabled);
const root={identity:'guest-access',revision:'r1'};
const ids=[[root.identity,'Guest access','Rule'],['seat-rule','Seat rule','Rule'],['billing-rule','Billing rule','Outcome']] as const;
const labels=new Map<string,RelatedNode>(ids.map(([identity,label,kind])=>{
  const id=traceAddress({identity,revision:'r1'});return [id,{id,label,kind}];
}));

export function RelationshipNativeFixture({packet}:{packet:RelationshipFixturePacket}){
  const [stage, setStage]=useState<'trace'|'hub'|'fallback'|'back'>('trace');
  const [source,setSource]=useState('');
  const title=useRef<HTMLHeadingElement>(null);
  const trigger=useRef<HTMLElement|null>(null);
  const returnButton=useRef<HTMLButtonElement>(null);
  const [fixture]=useState(()=>{
    const scope:GraphScope={product:'fixture-only',authority:'fixture-only',snapshot:String(packet.trace.snapshot),
      knownAt:packet.trace.known_at,effectiveAt:packet.trace.effective_at};
    const actual=pageFromAuthorizedTrace(packet.trace,scope,root,labels);
    const read=async(request:PageRequest)=>{
      if(!actual||request.signal.aborted||JSON.stringify(request.scope)!==JSON.stringify(scope)
        ||request.root!==traceAddress(root)||request.cursor)throw new Error('Outside fixed disposable fixture scope');
      return actual;
    };
    return {scope,actual,read,hub:graphFixtureRead(50000)};
  });
  const opener=()=>{setStage('back');requestAnimationFrame(()=>returnButton.current?.focus());};
  useEffect(()=>{
    async function run(){
      const report={engine:false,ordered:false,exactSource:false,focus:false,expanded:false,graphParity:false,compact:false,fallback:false,returnFocus:false};
      try{
        report.engine=Object.values(packet.proof).length===6&&Object.values(packet.proof).every(v=>v===true)&&!!fixture.actual;
        const list=()=>document.querySelector<HTMLOListElement>('ol[aria-label="Ordered relationship paths"]');
        const paths=await until(()=>list());
        const original=paths.textContent??'';
        report.ordered=original.includes('Billing rule')&&original.includes('Seat rule')&&original.includes('Guest access')
          &&original.includes('2 steps')&&!/foreign|cancel|private/i.test(original);
        const citation=await until(()=>button('Read exact evidence'));
        citation.focus();citation.click();
        report.exactSource=await until(()=>document.querySelector('[aria-label="Verified fixture source"]')?.textContent?.includes('seat-depends-on-guest'));
        (await until(()=>button('Return to paths'))).click();
        report.focus=await until(()=>document.activeElement===citation);
        setStage('hub');
        await until(()=>document.querySelector('.pb-relationships [role="status"]')?.textContent?.includes('23 loaded paths'));
        await invoke<boolean>('relationship_graph_resize',{compact:false});
        await until(()=>innerWidth>=1200);
        (await until(()=>button('Show graph with paths'))).click();
        const graph=await until(()=>document.querySelector<HTMLDivElement>('.pb-relationship-graph[data-loaded-edges]'));
        const showMore=await until(()=>button('Load more paths'));
        showMore.focus();showMore.click();
        await until(()=>list()?.children.length===47&&graph.dataset.loadedEdges==='47');
        if(document.activeElement!==showMore)throw new Error('Expansion lost keyboard control.');
        showMore.click();
        await until(()=>list()?.children.length===71&&graph.dataset.loadedEdges==='71');
        const pathText=list()?.textContent??'';
        report.expanded=fixture.hub.stats().requests===3&&fixture.hub.stats().examined===72
          &&!!document.querySelector('.pb-relationships [role="status"]')?.textContent?.includes('49928 omitted');
        report.graphParity=graph.dataset.loadedNodes==='72'&&graph.dataset.loadedEdges==='71'
          &&!pathText.includes('Seat rule 23')&&!pathText.includes('loops to');
        await invoke<boolean>('relationship_graph_resize',{compact:true});
        await until(()=>innerWidth<=420&&!document.querySelector('.pb-relationship-graph'));
        report.compact=list()?.textContent===pathText&&!!button('Back to previous view');
        (await until(()=>button('Back to previous view'))).click();
        report.returnFocus=await until(()=>document.activeElement===button('Explore fixture again'));
        (await until(()=>button('Explore fixture again'))).click();
        await until(()=>list()?.children.length===23);
        (await until(()=>button('Read exact evidence'))).click();
        report.fallback=!button('Show graph with paths')&&!!(await until(()=>
          document.querySelector('[aria-label="Verified fixture source"]')?.textContent?.includes('Paid editor access remains unchanged.')));
      }catch{/* booleans remain false; native checks the full fixed set */}
      await invoke('relationship_graph_observed',{result:report});
    }
    void run();
  },[fixture,packet]);
  if(stage==='back')return <main><button ref={returnButton} onClick={()=>setStage('fallback')}>Explore fixture again</button></main>;
  return <main className="welcome-shell welcome-shell--workspace">
    <Relationships scope={stage==='trace'?fixture.scope:graphFixtureScope} root={stage==='trace'?traceAddress(root):graphFixtureRoot}
      read={stage==='trace'?fixture.read:fixture.hub.read} fixture enableGraph={stage!=='fallback'}
      onBack={opener} onCitation={ref=>{
        const exact=stage==='trace'?packet.sources[ref]:ref==='fixture-seat#text'?'Paid editor access remains unchanged.':'';
        if(!exact)return;
        trigger.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
        setSource(exact);requestAnimationFrame(()=>title.current?.focus());
      }} />
    {source&&<section aria-label="Verified fixture source"><h2 ref={title} tabIndex={-1}>Verified fixture source</h2>
      <pre>{source}</pre>
      <button type="button" onClick={()=>{setSource('');requestAnimationFrame(()=>trigger.current?.focus());}}>Return to paths</button>
    </section>}
  </main>;
}
