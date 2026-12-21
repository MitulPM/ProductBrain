import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ApprovedProductDiff} from '../src/approved-product-diff';

function Fixture(){
  const [selected,select]=useState('a');
  const [line,setLine]=useState(1);
  const [,refresh]=useState(0);
  const [open,setOpen]=useState(true);
  return <>
    <button onClick={()=>select('b')}>Select B</button>
    <button onClick={()=>setLine(2)}>Select other citation</button>
    <button onClick={()=>refresh(n=>n+1)}>Refresh same selection</button>
    {open?<ApprovedProductDiff name={selected.toUpperCase()} scope={{
      product:selected,draft:selected,case_id:selected,revision:1,receipt:selected,
    }} citation={{reference:'source',start_line:line,end_line:line}} onClose={()=>setOpen(false)}/>:<p>Comparison closed</p>}
  </>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
