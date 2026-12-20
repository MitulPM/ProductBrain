export type ConflictHandle={revision:string;reference:string;start_line:number;end_line:number};
export type ConflictPassage=ConflictHandle & {authority:'observation'|'approved_rule'|'check'};
export type ConflictOriginal=ConflictHandle & {caption:string;text:string};
export type ConflictPair={
  state:'open_question'|'different_context'|'unresolved'|'same_claim'|'unranked';
  comparison?:{predicate:'same'|'different';audience:'overlaps'|'disjoint'|'unknown';time:'overlaps'|'disjoint'|'unknown';unit:'same'|'different'|'unknown'};
  passages:ConflictPassage[]; source_independence:'unknown'|'shared'|'distinct_recorded_origins';
  ranking:null; policy_changed:false; next?:'prepare_review_only'|null;
};
export type ConflictResult=ConflictPair|{state:'unavailable'};
export const handleKey=(handle:ConflictHandle)=>JSON.stringify([handle.revision,handle.reference,handle.start_line,handle.end_line]);
export function visiblePair(result:ConflictResult): ConflictPassage[] {
  if (result.state==='unavailable'||result.ranking!==null||result.policy_changed!==false||
      result.passages.length!==2||result.passages.some(p=>!/^[\w:.-]{1,128}#text$/.test(p.reference)||
        !p.revision||!Number.isInteger(p.start_line)||!Number.isInteger(p.end_line)||p.start_line<1||
        p.end_line<p.start_line||p.end_line>20000)||
      handleKey(result.passages[0])===handleKey(result.passages[1])) return [];
  return result.passages;
}
export function investigationPacket(result:ConflictResult, originals:readonly ConflictOriginal[]): string|null {
  if (result.state!=='open_question'||result.next!=='prepare_review_only'||
      result.comparison?.predicate!=='same'||result.comparison.audience!=='overlaps'||
      result.comparison.time!=='overlaps'||result.comparison.unit!=='same'||
      visiblePair(result).length!==2||originals.length!==2||
      !result.passages.every((side,index)=>handleKey(side)===handleKey(originals[index]))) return null;
  const document = [
    'Why do these two records disagree about the same behavior?',
    'Verify the affected audience, time and predicate before drawing a conclusion.',
    'No policy has changed. This preview has not been sent.',
    ...originals.flatMap(p=>[`${p.reference} · ${p.revision} · lines ${p.start_line}–${p.end_line}`,p.text]),
  ].join('\n\n');
  return new TextEncoder().encode(document).byteLength<=12_000 ? document : null;
}
