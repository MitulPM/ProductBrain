import { useLayoutEffect, useMemo, useRef } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import {CollectionTrial, fixture} from './selection';
import type {Row} from './selection';

type Strategy='all'|'paged'|'windowed';
type TrialReport={mount_ms:number;rows:number;row_renders:number;dom:number};
const ROW=32, PAGE=32, VISIBLE=20, OVERSCAN=4;
const strategy=(new URL(location.href).searchParams.get('strategy') ?? 'paged') as Strategy;
const model=new CollectionTrial();
const a={product:'fixture-a',grant:'fixture-owner'};
const b={product:'fixture-b',grant:'fixture-owner'};
const original=fixture(a.product);
const other=fixture(b.product);
let ticket=model.begin(a);
model.accept(ticket,original);
let rowRenders=0;
let page=0;
let viewportScroll=0;
let inspected=false;
let focusId:string|null=null;
let measured:TrialReport;
const app=createRoot(document.getElementById('root')!);
const refresh=()=>flushSync(()=> app.render(<Collection />));

function RowButton({row, selected, index}:{row:Row;selected:boolean;index:number}) {
  rowRenders++;
  return <li style={{height:ROW}}><button type="button" data-row={row.id} data-index={index}
    aria-pressed={selected} onClick={()=>{
      if (model.view().selected!==row.id) model.set({selected:row.id,text:null});
      focusId=row.id;refresh();
    }}>{row.label}</button></li>;
}

function filter(current:ReturnType<CollectionTrial['view']>) {
  const query=current.query.toLowerCase();
  const rows=current.rows.filter(row=>(current.cohort==='all'||row.cohort===current.cohort)
    && (!query||row.alias.toLowerCase().includes(query)||row.label.toLowerCase().includes(query)));
  return current.sort==='desc'?rows.reverse():rows;
}
function Collection() {
  const current=model.view();
  const viewport=useRef<HTMLDivElement>(null);
  const included=useMemo(()=>filter(current),[current.rows,current.query,current.cohort,current.sort]);
  const index=included.findIndex(row=>row.id===current.selected);
  const start=strategy==='paged'?PAGE*page:strategy==='windowed'?Math.max(0,Math.floor(viewportScroll/ROW)-OVERSCAN):0;
  const end=strategy==='paged'?start+PAGE:strategy==='windowed'?start+VISIBLE+2*OVERSCAN:included.length;

  function select(next:number) {
    const row=included[Math.min(included.length-1,Math.max(0,next))];
    if (!row) return;
    const index=included.indexOf(row);
    if (model.view().selected!==row.id) model.set({selected:row.id,text:null});
    if (strategy==='paged') page=Math.floor(index/PAGE);
    if (strategy==='windowed') viewportScroll=Math.max(0,(index-2)*ROW);
    focusId=row.id;refresh();
  }

  useLayoutEffect(()=>{
    if (strategy==='windowed' && viewport.current && viewport.current.scrollTop!==viewportScroll)
      viewport.current.scrollTop=viewportScroll;
    if (focusId&&!inspected) {
      const destination=document.querySelector<HTMLButtonElement>(`[data-row="${focusId}"]`);
      if (destination) {
        destination.focus({preventScroll:true});
        if (strategy==='all') destination.scrollIntoView({block:'nearest'});
        focusId=null;
      }
    }
  });

  return <main data-sort={current.sort}>
    <h1>Fictional collection benchmark</h1>
    <label>Search aliases <input aria-label="Search aliases" value={current.query} onChange={event=>{
      model.set({query:event.currentTarget.value});page=0;viewportScroll=0;refresh();
    }}/></label>
    <label>Cohort <select aria-label="Cohort" value={current.cohort} onChange={event=>{
      model.set({cohort:event.currentTarget.value});page=0;viewportScroll=0;refresh();
    }}><option value="all">All</option><option value="annual">Annual</option><option value="monthly">Monthly</option></select></label>
    <button onClick={()=>{model.set({sort:current.sort==='asc'?'desc':'asc'});page=0;viewportScroll=0;refresh();}}>Reverse order</button>
    <output data-matches={included.length}>{included.length} cases</output>
    {current.loading?<p role="status">Loading scoped results…</p>:null}
    {!inspected&&<div ref={viewport} style={{overflow:'auto',height:VISIBLE*ROW}} role="region" aria-label="Collection"
      onScroll={event=>{
        if(strategy==='windowed' && viewportScroll!==event.currentTarget.scrollTop){
          viewportScroll=event.currentTarget.scrollTop;refresh();
        }
      }}
      onKeyDown={event=>{
        const keys:Record<string,number>={ArrowDown:index+1,ArrowUp:index-1,PageDown:index+PAGE,
          PageUp:index-PAGE,Home:0,End:included.length-1};
        if(Object.hasOwn(keys,event.key)){event.preventDefault();select(keys[event.key]);}
      }}>
      <ol aria-label="Cases" start={start+1} style={{margin:0,paddingBlockStart:strategy==='windowed'?start*ROW:0,
        paddingBlockEnd:strategy==='windowed'?Math.max(0,included.length-end)*ROW:0}}>
        {included.slice(start,end).map((row,i)=><RowButton key={row.id} row={row} index={start+i}
          selected={row.id===current.selected} />)}
      </ol>
    </div>}
    {current.selected && <p data-selection={current.selected}>Selected case</p>}
    {current.selected && <label>Unsaved note <input aria-label="Unsaved note" value={current.text??''}
      onChange={event=>{model.set({text:event.currentTarget.value});refresh();}}/></label>}
    {!inspected && current.selected && <button onClick={()=>{inspected=true;refresh();}}>Inspect case</button>}
    {inspected&&<button onClick={()=>{inspected=false;focusId=current.selected;refresh();}}>Return to collection</button>}
  </main>;
}

function profile(action:()=>void):TrialReport {
  const started=performance.now(), previous=rowRenders;
  action();
  document.querySelector('main')?.getBoundingClientRect();
  return {mount_ms:performance.now()-started,rows:document.querySelectorAll('[data-row]').length,
          row_renders:rowRenders-previous,dom:document.querySelectorAll('*').length};
}

measured=profile(refresh);
const operations={
  baseline:()=>measured,
  filter:(query:string)=>profile(()=>{model.set({query,cohort:'all'});page=0;viewportScroll=0;refresh();}),
  invalidation:()=>profile(()=>{
    const next=model.begin(a);
    model.accept(next,original.map((row,index)=>index===32?{...row,label:'Refreshed label'}:row));
    refresh();
  }),
  switchProduct:()=>{ticket=model.begin(b);page=0;viewportScroll=0;refresh();},
  staleResponse:()=>{model.accept({...a,epoch:ticket.epoch-1},original);refresh();},
  loadOther:()=>{model.accept(ticket,other);refresh();},
  returnToFirst:()=>{
    ticket=model.begin(a);model.accept(ticket,original);
    const current=model.view();
    const index=filter(current).findIndex(row=>row.id===current.selected);
    page=Math.max(0,Math.floor(index/PAGE));
    viewportScroll=Math.max(0,(index-2)*ROW);
    focusId=current.selected;
    refresh();
  },
};
Object.assign(window,{collectionTrial:operations});
