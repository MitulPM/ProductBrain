// Actual PRB-050 projection + pinned Cytoscape in Node headless mode.
// Deliberately no browser/WebView, layout engine substitute, or paint/frame claim.
import assert from 'node:assert/strict';
import cytoscape from 'cytoscape';
import { performance } from 'node:perf_hooks';
import { createInterface } from 'node:readline';
import { pageFromAuthorizedTrace, mergeRelationshipPage, relationshipElements,
  relationshipPageSize, traceAddress } from '../src/relationships-model.ts';

const round=(x)=>Number(x.toFixed(4));
const summary=values=>{
  const sorted=[...values].sort((a,b)=>a-b);
  const half=Math.floor(sorted.length/2);
  return {p50_ms:round(sorted.length%2?sorted[half]:(sorted[half-1]+sorted[half])/2),
    p95_ms:round(sorted[Math.ceil(sorted.length*.95)-1]),max_ms:round(sorted.at(-1))};
};
const nodeKey=id=>'n:'+id;
const edgeKey=id=>'e:'+id;
function definitions(page,projection) {
  // This mirrors RelationshipGraph.tsx's fixed lanes for the initial page.
  const levels=new Map([[page.root,0]]), counts=new Map();
  for(const path of page.paths)path.hops.forEach((hop,index)=>{
    const id=path.direction==='incoming'?hop.from:hop.to;
    levels.set(id,Math.min(levels.get(id)??99,index+1));
  });
  const nodes=projection.nodes.map(node=>{
    const depth=levels.get(node.id)??1, ordinal=counts.get(depth)??0;
    counts.set(depth,ordinal+1);
    return {group:'nodes',data:{id:nodeKey(node.id),identity:node.id,type:node.kind,
      shortLabel:node.label.length>38?node.label.slice(0,35)+'…':node.label,
      ...(node.id===page.root?{isRoot:true}:{})},
      position:{x:depth*245+(ordinal%2)*105,y:Math.floor(ordinal/2)*92}};
  });
  const edges=projection.edges.map(edge=>({group:'edges',data:{id:edgeKey(edge.id),source:nodeKey(edge.from),target:nodeKey(edge.to)}}));
  return [...nodes,...edges];
}
const makeCore=()=>cytoscape({headless:true,layout:{name:'preset',animate:false}});

function profile(record) {
  const {loader,...engine}=record;
  const {wire,root}=loader;
  const baseline=JSON.parse(wire);
  const scope={product:'a'.repeat(32),authority:'fictional-profile-read',snapshot:String(baseline.snapshot),
    knownAt:baseline.known_at,effectiveAt:baseline.effective_at};
  const known=new Map(loader.labels.map(([address,label,kind])=>[traceAddress(address),{id:traceAddress(address),label,kind}]));
  const normalized=pageFromAuthorizedTrace(baseline,scope,root,known);
  const fixed=mergeRelationshipPage(null,normalized,{scope,root:normalized.root});
  assert.ok(fixed.incomplete&&baseline.cycle&&baseline.partial);
  assert.equal(fixed.next,undefined,"Do not fabricate a continuation for a capped trace.");
  assert.equal(fixed.paths.length,Math.min(relationshipPageSize,baseline.paths.length));
  assert.equal(pageFromAuthorizedTrace({...baseline,snapshot:baseline.snapshot+1},scope,root,known),null);
  const fixedGraph=relationshipElements(fixed);
  const frozen=JSON.stringify(fixedGraph);
  const metrics=Object.fromEntries([
    'wire_decode','authorized_list_projection','fixed_position_calc','headless_create','headless_add','headless_preset_rerun',
  ].map(name=>[name,[]]));
  const rounds=engine.rounds,warmup=engine.warmup;
  for(let i=0;i<warmup+rounds;i++){
    let start=performance.now();
    const trace=JSON.parse(wire);
    const decode=performance.now()-start;
    start=performance.now();
    const normalized=pageFromAuthorizedTrace(trace,scope,root,known);
    const page=mergeRelationshipPage(null,normalized,{scope,root:normalized.root});
    const projection=relationshipElements(page);
    const list=performance.now()-start;
    start=performance.now();
    const elements=definitions(page,projection);
    const positions=performance.now()-start;
    start=performance.now();
    const graph=makeCore();
    const create=performance.now()-start;
    try {
      start=performance.now();
      graph.batch(()=>graph.add(elements));
      const add=performance.now()-start;
      // Explicit headless preset apply is a separate control, not browser paint
      // or an extra operation required by the app at each expansion.
      start=performance.now();
      graph.layout({name:'preset',animate:false,fit:false}).run();
      const preset=performance.now()-start;
      assert.equal(JSON.stringify(projection),frozen);
      assert.equal(graph.nodes().length,projection.nodes.length);
      assert.equal(graph.edges().length,projection.edges.length);
      for(const edge of projection.edges){
        const actual=graph.getElementById(edgeKey(edge.id));
        assert.equal(actual.source().id(),nodeKey(edge.from));
        assert.equal(actual.target().id(),nodeKey(edge.to));
      }
      if(i>=warmup) {
        for(const [name,value] of Object.entries({wire_decode:decode,authorized_list_projection:list,
          fixed_position_calc:positions,headless_create:create,headless_add:add,headless_preset_rerun:preset}))
          metrics[name].push(value);
      }
    } finally {graph.destroy();}
  }
  const heap=[];
  if(typeof global.gc==='function'){
    for(let i=0;i<7;i++){
      global.gc();
      const prior=process.memoryUsage().heapUsed;
      const graph=makeCore();
      graph.batch(()=>graph.add(definitions(fixed,fixedGraph)));
      global.gc();
      if(i>1)heap.push(process.memoryUsage().heapUsed-prior);
      graph.destroy();
    }
  }
  return {...engine,
    runtime:{node:process.version,cytoscape:cytoscape.version,mode:'headless'},
    fixed_projected_paths:fixed.paths.length,fixed_projected_nodes:fixedGraph.nodes.length,
    fixed_projected_edges:fixedGraph.edges.length,fixed_projected_bytes:Buffer.byteLength(JSON.stringify(fixed)),
    headless_timings:Object.fromEntries(Object.entries(metrics).map(([name,samples])=>[name,summary(samples)])),
    heap:heap.length?{kind:'Node V8 heap delta after forced GC with headless core retained, separate diagnostic',
      samples:heap,median_bytes:[...heap].sort((a,b)=>a-b)[Math.floor(heap.length/2)]}:{kind:'unmeasured; run with --expose-gc'},
    checks:{...engine.checks,scope_snapshot_unchanged:true,ordered_path_direction_parity:true,no_synthetic_cursor:true},
    unmeasured:['browser/WebView paint, frame stalls, browser heap','installed IPC/DB and keyboard focus','abort of an active SQL statement'],
  };
}

for await(const line of createInterface({input:process.stdin})){
  if(line.trim())console.log(JSON.stringify(profile(JSON.parse(line))));
}
