import React,{useLayoutEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {BaselineOwnerReview} from '../src/baseline-owner-review';
import '../src/start.css';

function Fixture(){
  const [open,setOpen]=useState(false), launched=useRef(false), button=useRef<HTMLButtonElement>(null);
  useLayoutEffect(()=>{if(!open&&launched.current)button.current?.focus();},[open]);
  return <main>{open?<BaselineOwnerReview basis={{
    product:'a'.repeat(32),draft:'b'.repeat(32),revision:1,receipt:'c'.repeat(32),
    saved:{id:'d'.repeat(32),name:'Earlier invitations',condition:'Invited before the policy date.',outcome:'Keep read access.'},
    evidence:{sourceId:'e'.repeat(32),reference:'f'.repeat(32)+'#text',startLine:2,endLine:2,caption:'Policy note',quote:'Keep read access.\r\n'},
  }} onClose={()=>setOpen(false)}/>:<button type="button" ref={button} onClick={()=>{launched.current=true;setOpen(true);}}>Set baseline boundaries</button>}</main>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
