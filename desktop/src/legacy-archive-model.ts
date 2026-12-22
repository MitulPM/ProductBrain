// The archive surface accepts only the exact read-only owner reply, never a
// workspace record or approval. Do not expose the private selection token.
type Dictionary = Record<string,unknown>;
const object = (value:unknown):Dictionary|null=>typeof value==='object'&&value!==null&&!Array.isArray(value)?value as Dictionary:null;
const hex=(value:unknown,length:number):value is string=>typeof value==='string'&&value.length===length&&/^[a-f0-9]+$/.test(value);
const bounded=(value:unknown,limit=240_000):value is string=>typeof value==='string'&&value.length<=limit;
const count=(value:unknown,max:number):value is number=>typeof value==='number'&&Number.isInteger(value)&&value>=0&&value<=max;
export type ArchiveSummary = { selection:string; format:'released-v1'|'released-v2'; archive_sha256:string; source_count:number; receipt_count:number; native_knowledge:'not_inspected'|'not_present' };
export type ArchiveKind='source'|'receipt';
export type ArchiveRecord={kind:'source';reference:string;source_id:string;recorded_at:string;text:string}
  |{kind:'receipt';namespace:'legacy'|'native-v2';proposal_id:string;digest:string;receipt_json:string;product_id?:string};
export function archiveSelection(value:unknown):string|null {
  const r=object(value);return r&&hex(r.selection,32)?r.selection:null;
}
export function readArchiveSummary(value:unknown):ArchiveSummary|null {
  const r=object(value);
  if(!r||r.state!=='historical_archive'||r.current_authority!=='none'||!hex(r.selection,32)||!hex(r.archive_sha256,64)
    ||(r.format!=='released-v1'&&r.format!=='released-v2')||!count(r.source_count,2000)||!count(r.receipt_count,4000)
    ||r.native_knowledge!==(r.format==='released-v1'?'not_present':'not_inspected'))return null;
  return {selection:r.selection,format:r.format,archive_sha256:r.archive_sha256,source_count:r.source_count,receipt_count:r.receipt_count,native_knowledge:r.format==='released-v1'?'not_present':'not_inspected'};
}
export function readArchiveRecord(value:unknown,summary:ArchiveSummary,kind:ArchiveKind,index:number):ArchiveRecord|null {
  const r=object(value);
  if(!r||r.state!=='historical_record'||r.current_authority!=='none'||r.selection!==summary.selection||r.archive_sha256!==summary.archive_sha256
      ||r.kind!==kind||r.index!==index||!count(index,(kind==='source'?summary.source_count:summary.receipt_count)-1))return null;
  const x=object(r.record);
  if(!x)return null;
  if(kind==='source'&&bounded(x.reference,69)&&/^[a-f0-9]{64}#text$/.test(x.reference)&&bounded(x.source_id)
    &&bounded(x.recorded_at,128)&&bounded(x.text))return {kind,reference:x.reference,source_id:x.source_id,recorded_at:x.recorded_at,text:x.text};
  if(kind==='receipt'&&(x.namespace==='legacy'||x.namespace==='native-v2')&&bounded(x.proposal_id)&&hex(x.digest,64)&&bounded(x.receipt_json)
     &&(x.namespace==='legacy'?x.product_id===undefined:bounded(x.product_id)))return {kind,namespace:x.namespace,proposal_id:x.proposal_id,digest:x.digest,receipt_json:x.receipt_json,
      ...(typeof x.product_id==='string'?{product_id:x.product_id}:{})};
  return null;
}

export function isArchiveRechecked(value:unknown,summary:ArchiveSummary):boolean {
  const r=object(value);
  return !!r&&r.state==='historical_archive_rechecked'&&r.current_authority==='none'
    &&r.selection===summary.selection&&r.archive_sha256===summary.archive_sha256;
}
