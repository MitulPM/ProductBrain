export type OwnerBaselineBasis = {
  product:string; draft:string; revision:number; receipt:string;
  saved:{id:string;name:string;condition:string;outcome:string|null};
  evidence:{sourceId:string;reference:string;startLine?:number;endLine?:number;caption:string;quote:string};
};

export type DeclaredValue =
  | {kind:'recorded';text:string}
  | {kind:'none'}
  | {kind:'unknown'};
type DraftValue = {kind:''|'recorded'|'none'|'unknown';text:string};
export const conditionDimensions=['role','plan','region','enrollment','entitlement','timing'] as const;
export type ConditionDimension=typeof conditionDimensions[number];
export type OwnerBaselineForm = {
  structuredConditions?:Partial<Record<ConditionDimension,string>>;
  protections:DraftValue; exclusions:DraftValue; questions:DraftValue;
  startDate:string;
  ends:''|'date'|'open'|'unknown'; endDate:string;
};
export const emptyBaselineForm:OwnerBaselineForm={
  protections:{kind:'',text:''}, exclusions:{kind:'',text:''}, questions:{kind:'',text:''},
  startDate:'',ends:'',endDate:'',
};
export type OwnerBaselinePreview = {
  basis:OwnerBaselineBasis;
  structuredConditions?:Partial<Record<ConditionDimension,string>>;
  protections:DeclaredValue; exclusions:DeclaredValue; questions:DeclaredValue;
  effectiveFrom:string;
  effectiveUntil:{kind:'date';utc:string}|{kind:'open'}|{kind:'unknown'};
};
const id=/^[a-f0-9]{32}$/;

export function validOwnerBaselineBasis(basis:OwnerBaselineBasis):boolean {
  const {product,draft,revision,receipt,saved,evidence}=basis;
  return [product,draft,receipt,saved.id,evidence.sourceId].every(key=>id.test(key))&&
    Number.isSafeInteger(revision)&&revision>0&&Boolean(saved.condition.trim()&&saved.outcome?.trim())&&
    /^[a-f0-9]{32}#text$/.test(evidence.reference)&&
    ((evidence.startLine===undefined&&evidence.endLine===undefined)||
      (Number.isSafeInteger(evidence.startLine)&&Number.isSafeInteger(evidence.endLine)&&
       evidence.startLine!>=1&&evidence.endLine!>=evidence.startLine!&&evidence.endLine!<=20_000));
}
function date(timestamp:string) {
  timestamp=timestamp.trim().replace(/^([0-9-]+) /,(_,date)=>date+'T');
  if(!/^[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?$/.test(timestamp))return;
  const exact=(timestamp.length===16?timestamp+':00':timestamp)+'Z';
  try {return new Date(exact).toISOString().replace('.000Z','Z')===exact?exact:undefined;}
  catch{return;}
}
function declare(value:DraftValue):DeclaredValue|undefined {
  if(value.kind==='none'||value.kind==='unknown')return {kind:value.kind};
  if(value.kind==='recorded'&&value.text.trim()&&value.text.length<=2048)return {kind:'recorded',text:value.text};
}
export function prepareOwnerBaseline(basis:OwnerBaselineBasis,form:OwnerBaselineForm):
  {ok:true;preview:OwnerBaselinePreview}|{ok:false;field:string;message:string} {
  const fail=(field:string,message:string)=>({ok:false as const,field,message});
  if(!validOwnerBaselineBasis(basis))return fail('basis','Review a saved condition, outcome and readable exact citation before preparing approval.');
  const protections=declare(form.protections);
  if(!protections)return fail('protections','Record what must stay true, or explicitly choose none or unknown.');
  const exclusions=declare(form.exclusions);
  if(!exclusions)return fail('exclusions','Record who or what is excluded, or explicitly choose none or unknown.');
  const questions=declare(form.questions);
  if(!questions)return fail('questions','Record what is unresolved, or explicitly choose none or unknown.');
  const from=date(form.startDate);
  const until=form.ends==='date'?date(form.endDate):undefined;
  if(!from)return fail('starts','Enter the UTC date and time this baseline starts to apply.');
  if(form.ends!=='unknown'&&form.ends!=='open'&&!until)return fail('ends','Choose an end date and time, no planned end, or unknown.');
  if(from&&until&&until<=from)return fail('ends','The date and time it stops applying must follow the start.');
  const dimensions=Object.entries(form.structuredConditions??{});
  if(dimensions.some(([key,value])=>!conditionDimensions.includes(key as ConditionDimension)||typeof value!=='string'||value!==value.trim()||value.length>256))
    return fail('conditions','Enter exact scope labels, without leading or trailing spaces.');
  const entered=dimensions.filter(([,value])=>value!=='');
  const structuredConditions=entered.length?Object.fromEntries(entered):undefined;
  return {ok:true,preview:{basis,protections,exclusions,questions,...(structuredConditions?{structuredConditions}:{}),
    effectiveFrom:from,
    effectiveUntil:until?{kind:'date',utc:until}:form.ends==='open'?{kind:'open'}:{kind:'unknown'},
  }};
}
