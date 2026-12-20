// Synthetic CPU benchmark: bounded path reader + Cytoscape headless core.
// Does not measure browser paint, memory residency, installed UX or engine IPC.
import cytoscape from 'cytoscape';
import { performance } from 'node:perf_hooks';
import { mergeRelationshipPage, relationshipElements } from '../src/relationships-model.ts';
import { graphFixtureScope as scope } from '../src/relationships-fixture-model.ts';

const num=(n)=>Number(n.toFixed(2));
const percentile=(samples,p)=>{
  const ordered=[...samples].sort((a,b)=>a-b);
  return num(ordered[Math.ceil(ordered.length*p)-1]);
};
function run(count){
  const seedStart=performance.now(), root='hub';
  const objects=Array.from({length:count},(_,i)=>({id:String(i), label:'Entity '+i,kind:i%2?'Rule':'Outcome'}));
  const seededMs=num(performance.now()-seedStart);
  const labels=[{id:root,label:'Access rule',kind:'Rule'}];
  const samples=[];let examined=0,lastPage,projectionBytes=0;
  let maxRendered=0,edgeCount=0;
  const rounds=21;
  for(let repeat=0;repeat<rounds;repeat++){
    const start=performance.now();
    let page=null;
    const graph=cytoscape({headless:true,layout:{name:'preset',animate:false}});
    for(let offset=0;offset<72;offset+=24){
      const offered=objects.slice(offset,offset+24);
      const paths=offered.map(node=>({hops:[{id:'edge-'+node.id,from:root,to:node.id,label:'depends on'}]}));
      examined+=offered.length;
      const response={scope,root,nodes:[...labels,...offered],paths,incomplete:true,omitted:objects.length-offset-offered.length,
        next:offset<48?String(offset+24):undefined};
      page=mergeRelationshipPage(page,response,{scope,root,cursor:offset?String(offset):undefined});
      const current=relationshipElements(page);
      graph.batch(()=>{
        graph.add(current.nodes.filter(node=>!graph.getElementById('r:'+node.id).length).map(node=>({data:{id:'r:'+node.id}})));
        graph.add(current.edges.filter(edge=>!graph.getElementById('e:'+edge.id).length).map(edge=>({
          data:{id:'e:'+edge.id,source:'r:'+edge.from,target:'r:'+edge.to}})));
      });
    }
    maxRendered=Math.max(maxRendered,graph.nodes().length);
    edgeCount=graph.edges().length;
    projectionBytes=Buffer.byteLength(JSON.stringify(page));
    lastPage=page;
    graph.destroy();
    const duration=performance.now()-start;
    if(repeat>0)samples.push(duration);
  }
  return {entities:objects.length+1,seededMs,scope:'synthetic JavaScript/headless Cytoscape 3.35.0',rounds:rounds-1,
    sequence:'initial page and two expansions',examinedPerRun:examined/rounds,loadedNodes:maxRendered,loadedEdges:edgeCount,
    omitted:lastPage.omitted,projectionBytes,p50Ms:percentile(samples,.50),p95Ms:percentile(samples,.95)};
}
for(const size of [10000,50000])console.log(JSON.stringify(run(size-1)));
