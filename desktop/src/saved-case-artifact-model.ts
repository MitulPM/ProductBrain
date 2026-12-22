import {audiences, externalAudience, renderStudio, type ArtifactLine, type StudioSource} from './artifact-studio-model';
import type {EvidenceLocator} from './evidence-library';

export const localArtifactAudiences=audiences;
export function localArtifactBlockedReason(audience:LocalArtifactAudience):string|undefined {
  if(externalAudience(audience))return 'No separately reviewed public wording is available for this revision. Material caveats, protections and unknowns must be reviewed for this audience; private draft text and source citations cannot be used as public copy. Nothing has been prepared or authorized for this audience.';
  if(audience==='coding-agent')return 'An unapproved saved draft does not establish an allowed action or a reviewed implementation packet. No agent request or task has been prepared.';
  return undefined;
}
export type LocalArtifactAudience=typeof localArtifactAudiences[number];
type LocalArtifactContext={
  product:string; draft:string; revision:number; receipt:string|null;
  saved:{id:string;name:string;condition:string;outcome:string|null};
  locator:EvidenceLocator; caption:string; quote:string; sourceId:string;
};
const unknown=(id:string,label:string,text:string):ArtifactLine=>({id,label,kind:'unknown',internal:{text,status:'unknown'}});
const detail=(field:string,audience:LocalArtifactAudience,text:string,status:'unknown'|'qualified'):ArtifactLine=>
  ({id:'local-'+field,label:field,kind:'merged-detail',audience,field,internal:{text,status}});

/** For a freshly rechecked, already owner-visible saved case. No public wording or asserted proof. */
export function prepareSavedCaseArtifact(context:LocalArtifactContext,audience:LocalArtifactAudience) {
  // Ordinary saved drafts and their private citations do not establish
  // separately approved wording, even if another audience was previewed.
  const reason=localArtifactBlockedReason(audience);
  if(reason)return {state:'blocked',reason} as const;
  const {saved,locator}=context;
  if (!localArtifactAudiences.some(value=>value===audience)||
      !Number.isSafeInteger(context.revision)||context.revision<1||
      !/^[a-f0-9]{32}#text$/.test(locator.reference)||!context.quote.trim())
    return {state:'blocked',reason:'A saved case and exact citation are required.'} as const;
  const range=locator.startLine!==undefined||locator.endLine!==undefined;
  if(range&&(!Number.isSafeInteger(locator.startLine)||!Number.isSafeInteger(locator.endLine)||
      locator.startLine!<1||locator.endLine!<locator.startLine!||locator.endLine!>20_000))
    return {state:'blocked',reason:'The exact citation range is unavailable.'} as const;
  const citation=locator.reference+(range?' · Lines '+locator.startLine+'–'+locator.endLine:' · Whole source');
  const condition=saved.condition.trim()?saved.condition:'Not recorded.';
  const outcome=saved.outcome?.trim()?saved.outcome:'Not recorded.';
  const name=saved.name.trim()?saved.name:'Unnamed case';
  let role:ArtifactLine[];
  switch(audience){
    case 'qa': role=[detail('given',audience,condition,saved.condition.trim()?'qualified':'unknown'),
      detail('then',audience,outcome,saved.outcome?.trim()?'qualified':'unknown'),
      detail('proof',audience,'No build or proof was selected. The citation is context, not implementation evidence.','unknown')];break;
    case 'engineering': role=[detail('dependencies',audience,'No dependencies or protected outcomes were reviewed.','unknown'),
      detail('rollout',audience,'No rollout was reviewed or authorized.','unknown')];break;
    case 'design': role=[detail('journey',audience,'Saved case: '+name+'\nSaved condition: '+condition+'\nSaved expected outcome: '+outcome,'qualified'),
      detail('denial',audience,'Access and denial states outside this saved case were not reviewed.','unknown'),
      detail('accessibility',audience,'No accessibility requirements or verification were selected.','unknown')];break;
    case 'leadership': role=[detail('tradeoff',audience,'No alternative or trade-off was reviewed.','unknown'),
      detail('gap',audience,'The inspected citation is context only. No outcome, impact or measurement evidence was verified.','unknown')];break;
    default:return {state:'blocked',reason:'No local preview scope is available.'} as const;
  }
  const recipient='local-owner-preview'; // Rendering identity only; not an address or a transfer authority.
  const source:StudioSource={
    scope:context.product,decision:context.draft,revision:String(context.revision),title:name,
    publicTitle:'',policy:'local-unapproved-draft',
    recipients:[{id:recipient,label:'Private local preview',audience,preview:'allowed'}],
    records:[
      {id:saved.id,label:name,kind:'case',internal:{text:audience==='qa'?
        'Selected case: '+name:'Saved condition: '+condition+'\nSaved expected outcome: '+outcome,
        status:'qualified'}},
      unknown('local-source-boundary','Evidence boundary','One exact source was inspected. It was not checked as support for the draft or as build proof.'),
      unknown('local-protection-boundary','Approval boundary','There is no approved change in this preview. Protected outcomes have not been checked.'),
      ...role,
    ],
  };
  const result=renderStudio(source,{scope:context.product,audience,recipient,caseIds:[saved.id]});
  if(result.state==='blocked')return result;
  // Do not truncate the reviewed quotation or a draft qualifier to fit a preview.
  if(new TextEncoder().encode(result.output+context.caption+citation+context.quote).byteLength>12_000)
    return {state:'blocked',reason:'This case and citation are too long for one private preview. Choose a shorter exact passage.'} as const;
  return {state:'preview',audience,output:result.output,caption:context.caption,citation,quote:context.quote} as const;
}

// Accepted decision projection from the ordinary scoped owner read. No
// investor wording may be generated from an unapproved saved draft alone.
type Boundary={coverage:'recorded'|'none'|'unknown';rows:{text:string;status:string}[]};
export type InvestorBasis={receipt:string;version:number;pinDigest:string;rows:{key:string;label:string;privateText:string;kind:'case'|'control'|'unknown'}[]};
export type InvestorWording=Record<string,string>;
export function investorBasis(context:LocalArtifactContext,value:unknown,pinDigest:string):InvestorBasis|undefined {
  const b=value as {state:string;coverage:string;product:string;case_id:string;accepted:{receipt:string;version:number};draft:{revision:number};outcomes:{status:string;accepted:{outcome:string;conditions:Record<string,string>[]};proposed:{condition:string;outcome:string|null}}[];protected:Boundary;excluded:Boundary;open_questions:Boundary;gaps:{kind:string;status:string}[]};
  try {
    if(!/^[a-f0-9]{64}$/.test(pinDigest)||!context.receipt||b.state!=='draft_comparison'||b.coverage!=='partial'||b.product!==context.product||
      b.case_id!==context.saved.id||b.draft.revision!==context.revision||!/^([a-f0-9]{32})$/.test(b.accepted.receipt)||
      !Number.isSafeInteger(b.accepted.version)||b.accepted.version<1||b.outcomes.length!==1)return;
    const [caseRow]=b.outcomes;
    if(caseRow.status!=='outcome_unchanged'||caseRow.accepted.outcome!==context.saved.outcome||
      caseRow.proposed.outcome!==context.saved.outcome||caseRow.proposed.condition!==context.saved.condition||
      JSON.stringify(caseRow.accepted.conditions)!==JSON.stringify([{condition:context.saved.condition}]))return;
    const rows:InvestorBasis['rows']=[
      {key:'outcome',label:'Intended outcome',privateText:caseRow.accepted.outcome,kind:'case'},
      {key:'condition',label:'Affected cohort',privateText:context.saved.condition,kind:'control'},
    ];
    const boundary=(group:Boundary,key:string,label:string,kind:'control'|'unknown',expectedStatus:string)=>{
      if(!['recorded','none','unknown'].includes(group.coverage)||!Array.isArray(group.rows)||
        group.rows.length>12||(group.coverage==='recorded')!==!!group.rows.length||
        group.rows.some(row=>typeof row.text!=='string'||!row.text.trim()||row.text.length>4096||row.status!==expectedStatus))throw Error();
      if(group.coverage==='recorded')group.rows.forEach((row,i)=>rows.push({key:key+i,label:label+' '+(i+1),privateText:row.text,kind}));
      else rows.push({key,label:label+' · '+group.coverage,privateText:'Coverage: '+group.coverage,kind:'unknown'});
    };
    boundary(b.protected,'protection','Protected behavior','control','fulfillment_unresolved');
    boundary(b.excluded,'exclusion','Exclusion','control','not_evaluated');
    boundary(b.open_questions,'unknown','Open question','unknown','open');
    if(JSON.stringify(b.gaps)!==JSON.stringify([{kind:'dependencies',status:'unknown'},{kind:'proposal_evidence',status:'not_verified'},{kind:'other_customer_outcomes',status:'unknown'}]))return;
    if(rows.length>40)return;
    return {receipt:b.accepted.receipt,version:b.accepted.version,pinDigest,rows};
  }catch{return;}
}
export function prepareInvestorPreview(context:LocalArtifactContext,basis:InvestorBasis,wording:InvestorWording) {
  const blocked=(reason:string)=>({state:'blocked',reason} as const);
  const {saved,locator}=context;
  if(!context.receipt||!Number.isSafeInteger(context.revision)||context.revision<1||
    !/^[a-f0-9]{32}#text$/.test(locator.reference)||!context.quote.trim())
    return blocked('Reopen the exact saved case and citation.');
  const normalize=(v:string)=>v.normalize('NFKC').toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
  const privateFields=[context.product,context.draft,context.receipt??'',basis.receipt,basis.pinDigest,context.sourceId,saved.id,locator.reference,context.caption,
    saved.name,saved.condition,saved.outcome??'',...context.quote.split(/\r?\n/),...basis.rows.filter(row=>!row.privateText.startsWith('Coverage:')).map(row=>row.privateText)];
  const forbidden=privateFields.map(normalize).filter(Boolean);
  const compact=(v:string)=>v.normalize('NFKC').toLocaleLowerCase().replace(/[^a-z0-9]/g,'');
  const identifiers=[context.product,context.draft,context.receipt??'',basis.receipt,basis.pinDigest,context.sourceId,saved.id,locator.reference].map(compact).filter(v=>v.length>=16);
  const fragments=context.quote.split(/\r?\n/).flatMap(line=>{
    const words=normalize(line).split(' ');return words.length>=5?words.slice(0,-4).map((_,i)=>words.slice(i,i+5).join(' ')):[];
  });
  const valid=(v:string)=>v.trim()===v&&v.length>0&&v.length<=400&&
    !/[\u0000-\u001f\u007f]/.test(v)&&
    !/(?:#text\b|[a-f0-9]{32,64}\b|(?:^|\s)\/(?:home|workspace|tmp)\/)/i.test(v)&&
    ![...forbidden,...fragments].some(privateValue=>normalize(v).includes(privateValue))&&
    !identifiers.some(identifier=>compact(v).includes(identifier));
  const fields=['title',...basis.rows.map(row=>row.key)];
  if(Object.keys(wording).length!==fields.length||!fields.every(field=>typeof wording[field]==='string'&&valid(wording[field])))
    return blocked('Enter separate owner-reviewed wording for every recorded field, without private quotations or identifiers.');
  const audience='investor' as const,recipient='local-investor-inspection';
  const internal={text:'Private content withheld.',status:'unknown' as const};
  const source:StudioSource={scope:context.product,decision:context.draft,revision:String(context.revision),
    title:'Private title withheld',publicTitle:wording.title,policy:'local-accepted-decision-inspection',
    recipients:[{id:recipient,label:'Local investor inspection',audience,preview:'allowed'}],
    records:[
      ...basis.rows.map((row):ArtifactLine=>({id:row.key==='outcome'?saved.id:'local-'+row.key,label:row.label,
        kind:row.kind,internal,public:{text:row.label+': '+wording[row.key],status:row.kind==='unknown'?'unknown':'qualified'}})),
      {id:'local-verification-gap',label:'Verification gaps',kind:'unknown',internal,public:{text:'Dependencies and other customer outcomes remain unknown. Proposal evidence, implementation and fulfillment of recorded protections remain unverified.',status:'unknown'}},
    ]};
  const result=renderStudio(source,{scope:context.product,audience,recipient,caseIds:[saved.id]});
  return result.state==='blocked'?result:{state:'preview',audience,output:result.output} as const;
}
