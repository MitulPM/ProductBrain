import type {Audience} from './artifact-studio-model';

export type ReleaseBinding = {
  product:string; decision:string; revision:string; selectionRevision:string; templateRevision:string;
  policyRevision:string; authorityEpoch:string; audience:Audience;
  recipientId:string; recipientLabel:string; destinationId:string; destinationLabel:string;
  destinationKind:'synthetic-inbox'|'outbound-disabled';
};
export type ReleaseField = {key:'decision'|'cases'|'protections'|'unknowns'|'rationale';label:string;text:string};
export type ReviewInput = {binding:ReleaseBinding;fields:readonly ReleaseField[];redactions:readonly string[];createdAt:number};
export type OwnerReleaseSnapshot = Readonly<{
  binding:Readonly<ReleaseBinding>; fields:readonly Readonly<ReleaseField>[];
  redactions:readonly string[]; createdAt:number; exactText:string; digest:string;
}>;
export type SyntheticConsent = {
  owner:true; mode:'synthetic-only'; state:'active'|'revoked'; id:string; bindingId:string;
  digest:string; expiresAt:number;
};
export type ReleaseContext=Readonly<{
  binding:ReleaseBinding; mayInspect:boolean; consent?:SyntheticConsent;
  // Governed local tokens, including any planted identifier in a non-evidence field.
  privateTokens?:readonly string[];
}>;
export type ReviewRefusal='stale'|'damaged'|'sensitive'|'disabled'|'not-authorized'|'expired'|'revoked';
type Validation={state:'verified'}|{state:'denied';reason:ReviewRefusal};
export type SyntheticOutcome={state:'recorded';receipt:string}|{state:'outcome-unknown';attempt:string}|
  {state:'denied';reason:ReviewRefusal};

const bindingKeys=['product','decision','revision','selectionRevision','templateRevision','policyRevision','authorityEpoch','audience',
  'recipientId','recipientLabel','destinationId','destinationLabel','destinationKind'] as const;
const required=['decision','cases','protections','unknowns'];
const roleIds=['coding-agent','engineering','design','qa','investor','support','leadership','marketing'];
const bounded=(input:unknown,max:number):input is string =>
  typeof input==='string'&&!!input.trim()&&input.length<=max;
const plainText=(fields:readonly Readonly<ReleaseField>[])=>fields.map(field=>field.label+'\n'+field.text).join('\n\n');
export const releaseBindingId=(binding:Readonly<ReleaseBinding>)=>JSON.stringify(bindingKeys.map(key=>binding[key]));

function packet(snapshot:Omit<OwnerReleaseSnapshot,'digest'>) {
  return new TextEncoder().encode(JSON.stringify([
    1,releaseBindingId(snapshot.binding),snapshot.createdAt,
    snapshot.fields.map(field=>[field.key,field.label,field.text]),snapshot.redactions,snapshot.exactText,
  ]));
}
async function sha256(value:Uint8Array<ArrayBuffer>) {
  const digest=await crypto.subtle.digest('SHA-256',value);
  return [...new Uint8Array(digest)].map(byte=>byte.toString(16).padStart(2,'0')).join('');
}

export async function prepareOwnerReview(input:ReviewInput):Promise<OwnerReleaseSnapshot|null> {
  if (!bindingKeys.every(key=>bounded(input.binding[key],180))||!roleIds.includes(input.binding.audience)||
      !['synthetic-inbox','outbound-disabled'].includes(input.binding.destinationKind)||
      !Number.isSafeInteger(input.createdAt)||input.createdAt<0||input.fields.length>5||
      new Set(input.fields.map(row=>row.key)).size!==input.fields.length||
      !required.every(key=>input.fields.some(row=>row.key===key))||
      input.fields.some(row=>![...required,'rationale'].includes(row.key)||!bounded(row.label,120)||!bounded(row.text,4096))||
      input.redactions.length>12||input.redactions.some(item=>!bounded(item,400))) return null;
  const binding=Object.freeze(Object.fromEntries(bindingKeys.map(key=>[key,input.binding[key]])) as ReleaseBinding);
  const fields=Object.freeze(input.fields.map(row=>Object.freeze({key:row.key,label:row.label,text:row.text})));
  const redactions=Object.freeze([...input.redactions]);
  const prepared={binding,fields,redactions,createdAt:input.createdAt,exactText:plainText(fields)};
  const bytes=packet(prepared);
  if (bytes.byteLength>32*1024) return null;
  return Object.freeze({...prepared,digest:await sha256(bytes)});
}

export function matchesScope(snapshot:OwnerReleaseSnapshot,current:ReleaseContext) {
  return current.mayInspect&&releaseBindingId(snapshot.binding)===releaseBindingId(current.binding);
}

export async function verifyOwnerReview(snapshot:OwnerReleaseSnapshot,current:ReleaseContext):Promise<Validation> {
  if (!matchesScope(snapshot,current)) return {state:'denied',reason:'stale'};
  if (!/^[a-f0-9]{64}$/.test(snapshot.digest)||snapshot.fields.length>5||snapshot.redactions.length>12||
      snapshot.exactText.length>20_500||snapshot.exactText!==plainText(snapshot.fields))
    return {state:'denied',reason:'damaged'};
  const bytes=packet(snapshot);
  if (bytes.byteLength>32*1024||snapshot.digest!==await sha256(bytes)) return {state:'denied',reason:'damaged'};
  return {state:'verified'};
}

export function syntheticEligibility(snapshot:OwnerReleaseSnapshot,current:ReleaseContext,now:number):Validation {
  if (!matchesScope(snapshot,current)) return {state:'denied',reason:'stale'};
  if (current.binding.destinationKind!=='synthetic-inbox') return {state:'denied',reason:'disabled'};
  const consent=current.consent;
  if (!consent||consent.owner!==true||consent.mode!=='synthetic-only'||!bounded(consent.id,180)||
      consent.bindingId!==releaseBindingId(snapshot.binding)||consent.digest!==snapshot.digest)
    return {state:'denied',reason:'not-authorized'};
  if (consent.state==='revoked') return {state:'denied',reason:'revoked'};
  if (consent.state!=='active') return {state:'denied',reason:'not-authorized'};
  if (!Number.isFinite(now)||!Number.isFinite(consent.expiresAt)||now<snapshot.createdAt||now>=consent.expiresAt)
    return {state:'denied',reason:'expired'};
  const disclosure=JSON.stringify([snapshot.binding.recipientLabel,snapshot.binding.destinationLabel,
    snapshot.exactText,snapshot.redactions]).toLowerCase();
  if (current.privateTokens?.some(token=>bounded(token,256)&&disclosure.includes(token.toLowerCase())))
    return {state:'denied',reason:'sensitive'};
  return {state:'verified'};
}

/** Disposable rehearsal, not an adapter: no network API, destination endpoint, writer, or automatic retry. */
export class SyntheticReleaseLedger {
  #entries=new Map<string,Exclude<SyntheticOutcome,{state:'denied'}>>();
  #sequence=0;
  async record(snapshot:OwnerReleaseSnapshot,readCurrent:()=>ReleaseContext,clock:()=>number, outcome:'received'|'uncertain'):Promise<SyntheticOutcome> {
    const reviewed=await verifyOwnerReview(snapshot,readCurrent());
    if (reviewed.state==='denied') return reviewed;
    // Re-read the current binding and consent after verifying bytes, immediately before the only effect.
    const current=readCurrent();
    const allowed=syntheticEligibility(snapshot,current,clock());
    if (allowed.state==='denied') return allowed;
    const key=snapshot.digest;
    const existing=this.#entries.get(key);
    if (existing) return existing;
    const id='SYNTHETIC-'+String(++this.#sequence);
    const result=Object.freeze(outcome==='received'?{state:'recorded' as const,receipt:id}:{state:'outcome-unknown' as const,attempt:id});
    this.#entries.set(key,result);
    return result;
  }
  get attempts() { return this.#entries.size; }
}
