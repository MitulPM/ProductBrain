import type {ImplementationPacketSelection} from './implementation-packet-preview';

type Case = {id:string;name:string;condition:string;outcome:string|null};
type Body = {title:string;active_case:string;cases:Case[]};
type Saved = {product:string;draft:string;revision:number;receipt:string;body:Body};
export type DraftAdoptionTicket = {selection:{packet:ImplementationPacketSelection;packet_digest:string};
  expected:Saved;reviewDigest:string;outcome:string};
export type DraftAdoptionCurrent = {epoch:object;saved:Saved;edited:Body;ready:boolean};
type Args = {selection:DraftAdoptionTicket['selection'];choice:{choice:'use_proposal_in_draft';review_digest:string}};
type Ports = {current:()=>DraftAdoptionCurrent|null;adopt:(args:Args)=>Promise<unknown>;
  latest:(scope:{product:string;draft:string;mode:'latest_saved'})=>Promise<unknown>};
type Result = {state:'blocked'|'context-changed'|'already-attempted'}
  | {state:'confirmed';record:Saved}
  | {state:'unconfirmed';observed?:Saved};
const ID=/^[a-f0-9]{32}$/;
const DIGEST=/^[a-f0-9]{64}$/;
const keys=(value:unknown,names:string[])=>Boolean(value&&typeof value==='object'&&
  Object.keys(value).length===names.length&&names.every(name=>Object.hasOwn(value,name)));
function body(value:Body){
  return keys(value,['title','active_case','cases'])&&typeof value.title==='string'&&ID.test(value.active_case)&&
    Array.isArray(value.cases)&&value.cases.every(row=>keys(row,['id','name','condition','outcome'])&&ID.test(row.id)&&
      typeof row.name==='string'&&typeof row.condition==='string'&&(row.outcome===null||typeof row.outcome==='string'))&&
    new Set(value.cases.map(row=>row.id)).size===value.cases.length&&value.cases.some(row=>row.id===value.active_case);
}
function valid(value:Saved){
  return keys(value,['product','draft','revision','receipt','body'])&&ID.test(value.product)&&ID.test(value.draft)&&
    ID.test(value.receipt)&&Number.isSafeInteger(value.revision)&&value.revision>0&&body(value.body);
}
export function sameDraftAdoptionBody(a:Body,b:Body){
  return body(a)&&body(b)&&a.title===b.title&&a.active_case===b.active_case&&a.cases.length===b.cases.length&&
    a.cases.every((row,i)=>{const other=b.cases[i];return row.id===other.id&&row.name===other.name&&
      row.condition===other.condition&&row.outcome===other.outcome;});
}
function sameScope(a:Saved,b:Saved){return a.product===b.product&&a.draft===b.draft;}
function sameHead(a:Saved,b:Saved){return sameScope(a,b)&&a.revision===b.revision&&a.receipt===b.receipt;}

export function readDraftAdoptionRecord(value:unknown){const reply=value as {state?:unknown;record:Saved}|null;
  return reply?.state==='draft'&&valid(reply.record)?reply.record:undefined;}
function parseReceipt(value:unknown){const reply=value as {state?:unknown;draft:Omit<Saved,'body'>}|null;
  return reply?.state==='saved-to-draft'&&keys(reply.draft,['product','draft','revision','receipt'])?reply.draft:undefined;}

/** Disposable prototype. Create once per editor owner epoch, not per click.
 * Ports must authenticate the current owner and handle source/baseline checks at the engine.
 * The caller must quarantine a stale head and recheck the editor before installing any result.
 */
export function createDraftAdoptionReconciler(ports:Ports){
  // One dispatch per reviewed choice in this owner instance, including ambiguous replies.
  const attempted=new Set<string>();
  let inFlight=false;
  return async function adopt(ticket:DraftAdoptionTicket):Promise<Result>{
    const epoch=ports.current()?.epoch;
    const {expected,selection,reviewDigest,outcome}=structuredClone(ticket);
    const caseId=selection.packet.case_id;
    const stillClean=()=>{const live=ports.current();return Boolean(epoch&&live?.ready&&live.epoch===epoch&&
      valid(live.saved)&&sameHead(live.saved,expected)&&sameDraftAdoptionBody(live.saved.body,expected.body)&&sameDraftAdoptionBody(live.edited,expected.body));};
    if(!valid(expected)||!stillClean()||selection.packet.product!==expected.product||expected.body.active_case!==caseId||
      !DIGEST.test(selection.packet_digest)||!DIGEST.test(reviewDigest)||typeof outcome!=='string'||!outcome.trim()||
      Array.from(outcome).length>1024||outcome.includes('\0')||
      expected.body.cases.find(row=>row.id===caseId)?.outcome===outcome)return {state:'blocked'};
    if(inFlight||attempted.has(reviewDigest))return {state:'already-attempted'};
    inFlight=true;attempted.add(reviewDigest);
    try{
      let receipt:ReturnType<typeof parseReceipt>;
      try{receipt=parseReceipt(await ports.adopt({selection,choice:{choice:'use_proposal_in_draft',review_digest:reviewDigest}}));}
      catch{ /* Failed response does not prove failed mutation. */ }
      if(!stillClean())return {state:'context-changed'};
      let observed:Saved|undefined;
      try{observed=readDraftAdoptionRecord(await ports.latest({product:expected.product,draft:expected.draft,mode:'latest_saved'}));}
      catch{ /* Do not retry writes. */ }
      if(!stillClean())return {state:'context-changed'};
      if(!observed||!sameScope(observed,expected)||observed.revision<expected.revision||
        (observed.revision===expected.revision&&(!sameHead(observed,expected)||!sameDraftAdoptionBody(observed.body,expected.body))))
        return {state:'unconfirmed'};
      const intended={...expected.body,cases:expected.body.cases.map(row=>row.id===caseId?{...row,outcome}:row)};
      if(receipt&&receipt.product===observed.product&&receipt.draft===observed.draft&&
        receipt.revision===expected.revision+1&&receipt.revision===observed.revision&&
        receipt.receipt!==expected.receipt&&receipt.receipt===observed.receipt&&sameDraftAdoptionBody(observed.body,intended))
        return {state:'confirmed',record:observed};
      return {state:'unconfirmed',observed};
    }finally{inFlight=false;}
  };
}
