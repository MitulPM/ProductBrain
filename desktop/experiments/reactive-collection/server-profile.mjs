/** Node renderToStaticMarkup proxy only. This is not browser performance evidence. */
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {performance} from 'node:perf_hooks';
import {fixture} from './selection.ts';

const rows=fixture('fixture-a');
const shapes=[['all',rows],['paged',rows.slice(0,32)],['windowed',rows.slice(0,28)]];
const median=stats=>[...stats].sort((a,b)=>a-b)[Math.floor(stats.length/2)];
const one=(mode,rows)=>{
  let runs=0;
  const Row=({row})=>{
    runs++;
    return React.createElement('li',{style:{height:32}},
      React.createElement('button',{type:'button','aria-pressed':false,'data-row':row.id},row.label));
  };
  const start=performance.now();
  const markup=renderToStaticMarkup(React.createElement('ol',{'aria-label':'Cases','data-mode':mode},
    rows.map(row=>React.createElement(Row,{key:row.id,row}))));
  const elapsed=performance.now()-start;
  return {elapsed,runs,bytes:Buffer.byteLength(markup)};
};
for(const [mode,rows] of shapes) for(let i=0;i<3;i++)one(mode,rows);
const stats=Object.fromEntries(shapes.map(([mode,rows])=>[mode,{rows,walls:[],heap:[]}]));
for(let i=0;i<15;i++) {
  for(let j=0;j<shapes.length;j++){
    const [mode,rows]=shapes[(i+j)%shapes.length];
    global.gc?.();
    const before=process.memoryUsage().heapUsed;
    const out=one(mode,rows);
    const stat=stats[mode];
    stat.walls.push(out.elapsed);
    // Difference in current process JS heap immediately after render; not peak or retained memory.
    stat.heap.push(process.memoryUsage().heapUsed-before);
    Object.assign(stat,{row_calls:out.runs,bytes:out.bytes});
  }
}
const report=Object.fromEntries(Object.entries(stats).map(([mode,stat])=>[mode,{
  row_calls:stat.row_calls, html_bytes:stat.bytes,p50_ms:Number(median(stat.walls).toFixed(3)),
  p50_immediate_heap_delta_bytes:median(stat.heap),
}]));
console.log(JSON.stringify({node:process.version,react:React.version,fixture_rows:rows.length,
  samples_per_strategy:15,mode:'Node static render proxy; no DOM, browser, or installed app',report},null,2));
