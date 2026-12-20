import type {GraphScope,PageRequest,RelatedPath,RelationshipPage} from './relationships-model';
/** Deliberately disposable, no network or workspace reads. */
export const graphFixtureScope:GraphScope={product:'synthetic-firline',authority:'fixture-only',snapshot:'r1',
  knownAt:'2026-12-18T15:10:12Z',effectiveAt:'2026-12-19T15:10:12Z'};
export const graphFixtureRoot='guest-access';
const permitted=new Set(['synthetic-firline']);
export function graphFixtureRead(count=10000){
  let requests=0;
  let examined=0;
  async function read({scope,root:seed,cursor,limit,signal}:PageRequest):Promise<RelationshipPage>{
    if(!permitted.has(scope.product)||seed!==graphFixtureRoot||scope.authority!=='fixture-only'||scope.snapshot!=='r1'||signal.aborted
      ||!Number.isSafeInteger(limit)||limit<1||limit>24)throw new Error('Outside fixture scope');
    const offset=cursor===undefined?0:cursor==='fixture-24'?24:cursor==='fixture-48'?48:-1;
    if(offset<0)throw new Error('Invalid cursor');
    requests++;
    const end=Math.min(count,offset+limit);
    const nodes=[{id:graphFixtureRoot,label:'Guest access',kind:'Rule'}];
    const paths:RelatedPath[]=[];
    const before=scope.knownAt<'2026-12-15';
    if(before)return {scope,root:graphFixtureRoot,nodes,paths,incomplete:false};
    for(let index=offset;index<end;index++){
      examined++;
      const id='seat-'+index;
      nodes.push({id,label:index===0?'Paid editors retain access':'Seat rule '+index,kind:'Seat'});
      paths.push({hops:[{id:'guest-seat:'+index,from:graphFixtureRoot,to:id,label:'may affect',
        ...(index===0?{citation:'fixture-seat#text'}:{})}]});
    }
    if(offset===0&&end===24){
      paths.pop(); // A cycle is returned as an adversarial fixture row.
      paths.push({hops:[{id:'cycle-1',from:graphFixtureRoot,to:'seat-0',label:'may affect'},{id:'cycle-2',from:'seat-0',to:graphFixtureRoot,label:'loops to'}]});
    }
    return {scope,root:graphFixtureRoot,nodes,paths,incomplete:end<count||offset===0,
      omitted:Math.max(0,count-end),next:end<count&&end<72?'fixture-'+end:undefined};
  }
  return {read,stats:()=>({requests,examined})};
}
