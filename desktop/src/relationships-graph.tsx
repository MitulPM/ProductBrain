import React,{useLayoutEffect,useRef,useState} from 'react';
import cytoscape,{type Core,type ElementDefinition} from 'cytoscape';
import {relationshipElements,type RelationshipPage} from './relationships-model';
import './relationships.css';

const nodeKey=(id:string)=>'n:'+id;
const edgeKey=(id:string)=>'e:'+id;
export function RelationshipGraph({page,selected,pins,onSelect}:{
  page:RelationshipPage;selected:string;pins:ReadonlySet<string>;onSelect:(id:string)=>void;
}) {
  const region=useRef<HTMLDivElement>(null), engine=useRef<Core|null>(null);
  const pick=useRef(onSelect);
  const [count,setCount]=useState<{nodes:number;edges:number}>();
  pick.current=onSelect;
  const positions=useRef(new Map<string,{x:number;y:number}>());
  const clusterCounts=useRef(new Map<string,number>());
  useLayoutEffect(()=>{
    const element=region.current;
    if(!element)return;
    const css=getComputedStyle(element);
    const token=(name:string,fallback:string)=>css.getPropertyValue(name).trim()||fallback;
    const ink=token('--color-ink','#24212c'), surface=token('--color-surface','#ffffff');
    const accent=token('--color-accent','#5334a8'), neutral=token('--color-control','#8e879b');
    const core=cytoscape({container:element,layout:{name:'preset',animate:false},boxSelectionEnabled:false,
      autoungrabify:true,userPanningEnabled:true,userZoomingEnabled:true,minZoom:.25,maxZoom:2,
      style:[
        {selector:'node',style:{label:'data(shortLabel)',width:44,height:44,'background-color':surface,
          'border-color':neutral,'border-width':2,color:ink,'font-size':13,'text-wrap':'wrap','text-max-width':'82px',
          'text-valign':'bottom','text-margin-y':6}},
        {selector:'node[isRoot]',style:{shape:'round-rectangle','border-color':accent,'border-width':3}},
        {selector:'node[type = "Rule"]',style:{shape:'round-rectangle'}},
        {selector:'node[type = "Outcome"]',style:{shape:'diamond'}},
        {selector:'node.graph-selected',style:{'border-color':accent,'border-width':4}},
        {selector:'node.graph-pin',style:{'background-color':accent}},
        {selector:'edge',style:{width:2,'line-color':neutral,'target-arrow-color':neutral,'target-arrow-shape':'triangle',
          'arrow-scale':1.2,'curve-style':'bezier','line-opacity':.95}},
      ]});
    engine.current=core;
    core.on('tap','node',event=>pick.current(event.target.data('identity')));
    const resize=new ResizeObserver(()=>core.resize());
    resize.observe(element);
    return()=>{resize.disconnect();core.destroy();engine.current=null;};
  },[]);
  useLayoutEffect(()=>{
    const core=engine.current;
    if(!core)return;
    const {nodes,edges}=relationshipElements(page);
    const updated:ElementDefinition[]=[];
    const initial=core.elements().length===0;
    const levels=new Map<string,number>([[page.root,0]]);
    for(const path of page.paths)path.hops.forEach((hop,index)=>{
      const id=path.direction==='incoming'?hop.from:hop.to;
      levels.set(id,Math.min(levels.get(id)??99,index+1));
    });
    for(const node of nodes){
      const id=nodeKey(node.id);
      if(core.getElementById(id).length)continue;
      const kind=node.kind;
      const depth=levels.get(node.id)??1;
      const band=String(depth);
      const ordinal=clusterCounts.current.get(band)??0;
      clusterCounts.current.set(band,ordinal+1);
      const position=positions.current.get(node.id)??{x:depth*245+(ordinal%2)*105,y:Math.floor(ordinal/2)*92};
      positions.current.set(node.id,position);
      updated.push({group:'nodes',data:{id,identity:node.id,type:kind,shortLabel:node.label.length>38?node.label.slice(0,35)+'…':node.label,
        ...(node.id===page.root?{isRoot:true}:{})},position});
    }
    for(const edge of edges){
      const id=edgeKey(edge.id);
      if(!core.getElementById(id).length)updated.push({group:'edges',data:{id,source:nodeKey(edge.from),target:nodeKey(edge.to)}});
    }
    core.batch(()=>{if(updated.length)core.add(updated);});
    // Publish only already-visible counts for renderer qualification; no
    // graph node identifiers or handles leave the component.
    if(region.current){
      region.current.dataset.loadedNodes=String(core.nodes().length);
      region.current.dataset.loadedEdges=String(core.edges().length);
      setCount({nodes:core.nodes().length,edges:core.edges().length});
    }
    if(initial)core.fit(undefined,30);
  },[page]);
  useLayoutEffect(()=>{
    const core=engine.current;
    if(!core)return;
    core.batch(()=>{
      core.nodes().forEach(node=>{
        const id=node.data('identity');
        node.toggleClass('graph-selected',id===selected);
        node.toggleClass('graph-pin',pins.has(id));
      });
    });
  },[selected,pins,page]);
  // Canvas is supplementary. The exact same bounded path list and controls
  // remain visible and operable with keyboard and assistive technology.
  return <div className="pb-relationship-canvas">
    <button className="quiet" type="button" onClick={()=>engine.current?.fit(undefined,30)}>Fit loaded graph</button>
    <div aria-hidden="true" ref={region} className="pb-relationship-graph" />
    {count&&<p role="status">Graph: {count.nodes} records · {count.edges} directed connections.</p>}
  </div>;
}
