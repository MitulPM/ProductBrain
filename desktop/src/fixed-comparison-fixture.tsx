import React,{useRef,useState} from 'react';
import {FixedComparison} from './fixed-comparison';
import {scopedComparison,type ComparisonScope,type ComparedCase,type ExactRef,type Fact,type FactField,type Quantity}
  from './fixed-comparison-model';

export const fixedComparisonFixtureScope:ComparisonScope={product:'firline-fixture',decision:'guest-policy',revision:'fixture-r4',authority:'fixture-only'};
const scope=fixedComparisonFixtureScope;
const notes:Readonly<Record<string,{label:string;text:string}>>={
  'editor-protection#text':{label:'Editor safeguard',text:'Existing paid editors retain editing rights.'},
  'seat-protection#text':{label:'Seat safeguard',text:'Guest comments must not add a paid seat.'},
  'approved-scope#text':{label:'Guest cohort note',text:'This fictional alternative applies to new guests outside Enterprise before the recorded expiry.'},
  'pricing-basis#text':{label:'Pricing scope note',text:'Fixture amounts use the shown currency, time interval and population. Enterprise pricing is not comparable to the new-guest amount.'},
  'goal-proof#text':{label:'Pilot goal',text:'Reduce review friction while preserving paid editor safeguards.'},
  'expiry-boundary#text':{label:'Expiry note',text:'The guest-comment alternative ends at the recorded expiry. The previous controls still apply.'},
};
const sources=Object.entries(notes).map(([ref,item])=>({scope,ref,label:item.label}));
const text=(id:string,field:FactField,value:string,...references:string[]):Fact=>({id,field,value:{state:'known',text:value},references});
const amount=(id:string,field:FactField,quantity:Quantity):Fact=>({id,field,value:{state:'known',quantity},references:['pricing-basis#text']});
const base={metric:'Seat charge',unit:'per seat',currency:'USD',interval:'next invoice',population:'New guests'};
const protections=[
  {scope,caseId:'new-guest',fact:text('protected-seat','condition',notes['seat-protection#text'].text,'seat-protection#text')},
  {scope,caseId:'paid-editor',fact:text('protected-editor','condition',notes['editor-protection#text'].text,'editor-protection#text')},
];

export function fixedComparisonFixtureScenario(expired:boolean) {
  const cases:ComparedCase[]=[
    {scope,id:'new-guest',label:'New guest',exclusion:null,facts:[
      amount('guest-baseline','baseline',{...base,amount:0}),
      expired?text('guest-option','option','Exception expired. Guest comments were not carried into the baseline.','expiry-boundary#text')
        :amount('guest-option','option',{...base,amount:0}),
      text('guest-population','population','New guests outside Enterprise','approved-scope#text'),
      text('guest-actor','actor','Guest invited for a review','approved-scope#text'),
      text('guest-condition','condition',expired?'At or after expiry.':'Guest can comment before expiry.','expiry-boundary#text'),
      text('guest-step','step','Review a shared item','approved-scope#text'),
      text('guest-goal','goal','Reduce review friction','goal-proof#text'),
      {id:'guest-effort',field:'effort',value:{state:'missing'},references:[]},
    ]},
    {scope,id:'enterprise',label:'Enterprise guest',
      exclusion:text('enterprise-scope','condition','Enterprise is outside the new-guest alternative.','approved-scope#text'),facts:[
      amount('enterprise-baseline','baseline',{...base,population:'Enterprise',amount:18}),
      amount('enterprise-option','option',{...base,population:'Separate Enterprise estimate',currency:'EUR',interval:'annual',amount:200}),
      text('enterprise-population','population','Enterprise shown for context only','approved-scope#text'),
      {id:'enterprise-effort',field:'effort',value:{state:'unknown',why:'No scoped engineering estimate can be inferred from the available evidence.'},references:['pricing-basis#text']},
    ]},
    {scope,id:'paid-editor',label:'Paid editor',exclusion:null,facts:[
      text('editor-baseline','baseline','Can edit','editor-protection#text'),
      text('editor-option','option','Existing edits remain available','editor-protection#text'),
      text('editor-actor','actor','Existing paid editor','editor-protection#text'),
    ]},
  ];
  return scopedComparison(scope,cases,protections,sources,{scope,canReadCase:()=>true,canReadProtection:()=>true,canReadSource:()=>true});
}
export function FixedComparisonFixture(){
  const [expired,setExpired]=useState(false);
  const [source,setSource]=useState<ExactRef|null>(null);
  const sourceHeading=useRef<HTMLHeadingElement>(null), origin=useRef<HTMLElement|null>(null);
  function closeSource(){setSource(null);requestAnimationFrame(()=>origin.current?.focus());}
  return <main className="welcome-shell welcome-shell--workspace">
    <div className="pb-matrix-controls" aria-label="Fictional decision timing">
      <button className="quiet" type="button" aria-pressed={!expired} onClick={()=>setExpired(false)}>Before expiry</button>
      <button className="quiet" type="button" aria-pressed={expired} onClick={()=>setExpired(true)}>At expiry</button>
    </div>
    <FixedComparison scope={scope} view={fixedComparisonFixtureScenario(expired)} task="permissions" fixture openSource={item=>{
      origin.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
      setSource(item);requestAnimationFrame(()=>sourceHeading.current?.focus());
    }}/>
    {source&&<aside aria-label="Original fictional evidence" onKeyDown={event=>{
      if(event.key==='Escape'){event.preventDefault();closeSource();}
    }}>
      <h2 ref={sourceHeading} tabIndex={-1}>{source.label}</h2>
      <p>{notes[source.ref]?.text}</p>
      <button className="quiet" type="button" onClick={closeSource}>Return to comparison</button>
    </aside>}
  </main>;
}
