import React,{useRef,useState} from 'react';
import {Relationships} from './relationships';
import {graphFixtureScope,graphFixtureRoot,graphFixtureRead} from './relationships-fixture-model';

const fixture=graphFixtureRead();
export function RelationshipsFixture(){
  const opener=useRef<HTMLButtonElement>(null);
  const returnButton=useRef<HTMLElement|null>(null);
  const evidenceHeading=useRef<HTMLHeadingElement>(null);
  const [opened,setOpened]=useState(true);
  const [citation,setCitation]=useState(false);
  if(!opened)return <button type="button" ref={opener} onClick={()=>setOpened(true)}>Explore relationships</button>;
  return <main>
    <Relationships read={fixture.read} scope={graphFixtureScope} root={graphFixtureRoot} fixture
      onBack={()=>{setOpened(false);requestAnimationFrame(()=>opener.current?.focus());}} onCitation={ref=>{
        if(ref!=='fixture-seat#text')return;
        returnButton.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
        setCitation(true);requestAnimationFrame(()=>evidenceHeading.current?.focus());
      }} />
    {citation&&<aside aria-label="Fictional exact evidence"><h2 ref={evidenceHeading} tabIndex={-1}>Original fixture citation</h2><p>Paid editor access remains unchanged.</p>
      <button type="button" onClick={()=>{setCitation(false);requestAnimationFrame(()=>returnButton.current?.focus());}}>Return to paths</button></aside>}
  </main>;
}
