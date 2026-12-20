import {renderStudio, type ArtifactLine, type StudioSource} from './artifact-studio-model';
import type {EvidenceLocator} from './evidence-library';

export const localArtifactAudiences=['engineering','qa'] as const;
export type LocalArtifactAudience=typeof localArtifactAudiences[number];
type LocalArtifactContext={
  product:string; draft:string; revision:number;
  saved:{id:string;name:string;condition:string;outcome:string|null};
  locator:EvidenceLocator; caption:string; quote:string;
};
const unknown=(id:string,label:string,text:string):ArtifactLine=>({id,label,kind:'unknown',internal:{text,status:'unknown'}});
const detail=(field:string,audience:LocalArtifactAudience,text:string,status:'unknown'|'qualified'):ArtifactLine=>
  ({id:'local-'+field,label:field,kind:'merged-detail',audience,field,internal:{text,status}});

/** For a freshly rechecked, already owner-visible saved case. No public wording or asserted proof. */
export function prepareSavedCaseArtifact(context:LocalArtifactContext,audience:LocalArtifactAudience) {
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
  const role=audience==='qa'?
    [detail('given',audience,condition,saved.condition.trim()?'qualified':'unknown'),
     detail('then',audience,outcome,saved.outcome?.trim()?'qualified':'unknown'),
     detail('proof',audience,'No build or proof was selected. The citation is context, not implementation evidence.','unknown')]:
    [detail('dependencies',audience,'No dependencies or protected outcomes were reviewed.','unknown'),
     detail('rollout',audience,'No rollout was reviewed or authorized.','unknown')];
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
