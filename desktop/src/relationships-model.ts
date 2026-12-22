export type GraphScope = Readonly<{product:string; authority:string; snapshot:string; knownAt:string; effectiveAt:string}>;
export type RelatedNode=Readonly<{id:string;label:string;kind:string}>;
export type RelatedEdge=Readonly<{id:string;from:string;to:string;label:string;citation?:string;wording?:string}>;
export type RelatedPath=Readonly<{direction?:'incoming'|'outgoing'; hops:readonly RelatedEdge[]}>;
export type RelationshipPage=Readonly<{
  scope:GraphScope; root:string; nodes:readonly RelatedNode[]; paths:readonly RelatedPath[];
  incomplete:boolean; omitted?:number; next?:string; mode?:'trace'|'direct_only';
}>;
export type PageRequest=Readonly<{scope:GraphScope;root:string;cursor?:string;limit:number; signal:AbortSignal}>;
export type ReadRelationships=(request:PageRequest)=>Promise<RelationshipPage>;

export const relationshipNodeCap=128, relationshipEdgeCap=192, relationshipPathCap=96, relationshipPageSize=24;
export const scopeKey=(s:GraphScope)=>JSON.stringify([s.product,s.authority,s.snapshot,s.knownAt,s.effectiveAt]);
const pathKey=(path:RelatedPath)=>JSON.stringify([path.direction??'outgoing',...path.hops.map(e=>e.id)]);
const validId=(id:string)=>typeof id==='string'&&id.length>0&&id.length<=180;

/** Read-only presentation of already authorized directed paths. No graph-derived impact. */
export function mergeRelationshipPage(previous:RelationshipPage|null,response:RelationshipPage,
  requested:Pick<PageRequest,'scope'|'root'|'cursor'>):RelationshipPage|null {
  if(scopeKey(response.scope)!==scopeKey(requested.scope)||response.root!==requested.root
    || (previous&&(previous.mode!==response.mode||scopeKey(previous.scope)!==scopeKey(requested.scope)||previous.root!==requested.root
      ||previous.next!==requested.cursor)))return null;
  const nodes=new Map((previous?.nodes??[]).map(n=>[n.id,n]));
  const edges=new Map((previous?.paths??[]).flatMap(path=>path.hops.map(e=>[e.id,e] as const)));
  const paths=new Map((previous?.paths??[]).map(path=>[pathKey(path),path]));
  const offered=new Map<string,RelatedNode>();
  // Refuse massive responses before unbounded work; the caller requested a
  // bounded authorized page, not the whole product graph.
  if(response.nodes.length>relationshipNodeCap||response.paths.length>relationshipPageSize)return null;
  for(const node of response.nodes){
    if(!validId(node.id)||typeof node.label!=='string'||typeof node.kind!=='string')return null;
    const saved=nodes.get(node.id)??offered.get(node.id);
    if(saved&&(saved.kind!==node.kind||saved.label!==node.label))return null;
    offered.set(node.id,node);
  }
  if(!nodes.has(response.root)&&offered.has(response.root))nodes.set(response.root,offered.get(response.root)!);
  if(!nodes.has(response.root))return null;
  let clipped=false,fault=false;
  for(const path of response.paths){
    const trail=new Set([response.root]),newNodes=new Map<string,RelatedNode>(),newEdges=new Map<string,RelatedEdge>();
    let current=response.root, valid=path.hops.length>0&&path.hops.length<=12;
    if(!valid){fault=true;continue;}
    for(const edge of path.hops) {
      const from=path.direction==='incoming'?edge.to:edge.from, to=path.direction==='incoming'?edge.from:edge.to;
      if(!validId(edge.id)||from!==current||trail.has(to)||typeof edge.label!=='string'){valid=false;break;}
      const target=nodes.get(to)??offered.get(to);
      if(!target){valid=false;break;}
      const known=edges.get(edge.id);
      if(known&&JSON.stringify(known)!==JSON.stringify(edge)){valid=false;break;}
      if(!nodes.has(target.id))newNodes.set(target.id,target);
      if(!known)newEdges.set(edge.id,edge);
      trail.add(to);current=to;
    }
    if(!valid){fault=true;continue;}
    const id=pathKey(path);
    if(paths.has(id))continue;
    if(nodes.size+newNodes.size>relationshipNodeCap||edges.size+newEdges.size>relationshipEdgeCap
      ||paths.size>=relationshipPathCap){clipped=true;continue;}
    newNodes.forEach((value,key)=>nodes.set(key,value));newEdges.forEach((value,key)=>edges.set(key,value));
    paths.set(id,path);
  }
  const stalled=Boolean(response.next&&response.next===requested.cursor);
  const next=clipped||stalled||response.next?.length&&response.next.length>512 ? undefined : response.next;
  return {scope:response.scope,root:response.root,nodes:[...nodes.values()],paths:[...paths.values()],
    incomplete:response.incomplete||clipped||fault||stalled||Boolean(response.next),
    mode:response.mode, omitted:Number.isSafeInteger(response.omitted)&&response.omitted!>=0?response.omitted:undefined,next};
}

export function relationshipElements(page:RelationshipPage) {
  const edgeById=new Map<string,RelatedEdge>();
  for(const path of page.paths)for(const edge of path.hops)edgeById.set(edge.id,edge);
  return {nodes:page.nodes, edges:[...edgeById.values()]};
}

export type TraceAddress=Readonly<{identity:string;revision:string}>;
export type TraceHop=Readonly<{edge:string;source:TraceAddress;target:TraceAddress;predicate:string;reference?:string;assertion_revision:string}>;
export type DependencyTrace=Readonly<{
  state:'trace'|'direct_only'; snapshot:number; partial:boolean; cycle:boolean;
  direction:'downstream'|'upstream'; effective_at:string; known_at:string;
  paths:readonly {node:TraceAddress;length:number;hops:readonly TraceHop[];classification:string}[];
  omitted_frontier:readonly {node:TraceAddress;reason:string}[];
}>;
export const traceAddress=(address:TraceAddress)=>JSON.stringify([address.identity,address.revision]);

/** Adapter for the PRB-049 response after the owner-authorized caller has bound
 * identity, grant, snapshot and cutoffs. It does not make or extend grants.
 * A capped backend result without continuation remains incomplete.
 */
export function pageFromAuthorizedTrace(trace:DependencyTrace, scope:GraphScope, root:TraceAddress,
  labels:ReadonlyMap<string, RelatedNode>):RelationshipPage|null {
  const sameTime=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
  if(String(trace.snapshot)!==scope.snapshot||!sameTime(trace.effective_at,scope.effectiveAt)||!sameTime(trace.known_at,scope.knownAt))return null;
  const rootID=traceAddress(root);
  const permittedRoot=labels.get(rootID);
  if(!permittedRoot||permittedRoot.id!==rootID)return null;
  const nodes=new Map([[rootID,permittedRoot]]);
  const paths:RelatedPath[]=[];
  let omitted=false;
  for(const item of trace.paths.slice(0,relationshipPageSize)){
    if(item.length!==item.hops.length||item.length<1||item.length>12){omitted=true;continue;}
    const direction=trace.direction==='downstream'?'incoming':'outgoing';
    const from=(hop:TraceHop)=>traceAddress(hop.source),to=(hop:TraceHop)=>traceAddress(hop.target);
    const fetched=new Map<string,RelatedNode>();
    let current=rootID, pathIsEligible=true;
    for(const hop of item.hops){
      const sourceID=from(hop),targetID=to(hop), peer=direction==='incoming'?sourceID:targetID;
      const continuity=direction==='incoming'?targetID:sourceID;
      const label=labels.get(peer);
      if(continuity!==current||!label||label.id!==peer){pathIsEligible=false;break;}
      fetched.set(peer,label);current=peer;
    }
    if(!pathIsEligible||current!==traceAddress(item.node)||nodes.size+fetched.size>relationshipNodeCap){omitted=true;continue;}
    fetched.forEach((label,id)=>nodes.set(id,label));
    paths.push({direction,hops:item.hops.map(hop=>({id:JSON.stringify([hop.edge,hop.assertion_revision]),from:from(hop),to:to(hop),
      label:hop.predicate==='DEPENDS_ON'?'depends on':hop.predicate, citation:hop.reference}))});
  }
  return {scope,root:rootID,nodes:[...nodes.values()],paths,mode:trace.state,incomplete:trace.state==='direct_only'||trace.partial||trace.cycle||omitted||trace.paths.length>relationshipPageSize,
    omitted:trace.omitted_frontier.length||undefined};
}
