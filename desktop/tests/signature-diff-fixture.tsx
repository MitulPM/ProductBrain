import React, {useLayoutEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {SignatureDiff} from '../src/signature-diff';
import {billing,comparison,policy} from './signature-diff-fixture-data';
import '../src/paper-iris.css';

function Lab() {
  const [shown,setShown]=useState(false), [revision, setRevision]=useState(2);
  const returnFocus=useRef(false);
  const launch=useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => { if (!shown && returnFocus.current) launch.current?.focus(); }, [shown]);
  const fixed = new URLSearchParams(location.search).has('fixed');
  return <main>
    {!shown ? <button type="button" ref={launch} onClick={()=>setShown(true)}>Review guest commenting</button>
      : <><SignatureDiff fixture authorityKey="disposable-fixture" diff={comparison(revision)} layout={fixed?'semantic':'adaptive'}
        question="Which guests should be able to comment?" scope="Firline · guest invitations"
        onReturn={()=>{returnFocus.current=true;setShown(false);}}
        readExact={async locator=>{
          const source=[policy,billing].find(item=>JSON.stringify(item)===JSON.stringify(locator));
          return source ? {state:'exact',locator:source,caption:source===policy?'Guest policy':'Billing safeguard',
            text:source===policy?'Only invitations issued after the policy takes effect.\r\n':
              'Guest comments must not add a paid seat.\r\n'} : {state:'missing'};
        }}/>
        <button type="button" onClick={()=>setRevision(previous=>previous+1)}>Fixture: another session changed the policy</button></>}
  </main>;
}
createRoot(document.getElementById('root')!).render(<Lab/>);
