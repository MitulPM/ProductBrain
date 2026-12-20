export const audiences = ['coding-agent','engineering','design','qa','investor','support','leadership','marketing'] as const;
export type Audience=typeof audiences[number];
export const audienceLabel:Record<Audience,string>={
  'coding-agent':'Coding agent',engineering:'Engineering',design:'Design',qa:'QA',
  investor:'Investor',support:'Support',leadership:'Leadership',marketing:'Marketing',
};

type RoleField={ key:string; label:string };
const templates:Record<Audience,{purpose:string; fields:RoleField[]}>={
  'coding-agent':{purpose:'Scope a coding task',fields:[
    {key:'allowed',label:'Allowed action'},{key:'return',label:'Build return'}]},
  engineering:{purpose:'Plan the change',fields:[
    {key:'dependencies',label:'Dependencies'},{key:'rollout',label:'Rollout'},{key:'rollback',label:'Rollback'}]},
  design:{purpose:'Describe the interaction',fields:[
    {key:'journey',label:'Actor and journey'},{key:'denial',label:'Access states'},{key:'accessibility',label:'Accessibility'}]},
  qa:{purpose:'Verify the behavior',fields:[
    {key:'given',label:'Given'},{key:'when',label:'When'},{key:'then',label:'Then'},{key:'proof',label:'Build and proof'}]},
  investor:{purpose:'Describe approved results only',fields:[
    {key:'result',label:'Approved outcome'},{key:'period',label:'Period and sample'},{key:'limitations',label:'Limitations'}]},
  support:{purpose:'Explain released eligibility',fields:[
    {key:'eligibility',label:'Released eligibility'},{key:'escalation',label:'Troubleshooting'}]},
  leadership:{purpose:'Decide what to do next',fields:[
    {key:'tradeoff',label:'Trade-off'},{key:'gap',label:'Evidence gap'}]},
  marketing:{purpose:'Check what can be said publicly',fields:[
    {key:'availability',label:'Release status'},{key:'claim',label:'Safe release claim'}]},
};

export type Recipient={id:string;label:string;audience:Audience;preview:'allowed'|'blocked'};
type Wording={text:string;source?:string; status:'qualified'|'observed'|'projection'|'unknown'|'approved-outcome'};
export type ArtifactLine={
  id:string;label:string; kind:'case'|'control'|'unknown'|'merged-detail';
  audience?:Audience; field?:string;
  internal:Wording;
  // This is an owner-reviewed, separately projected literal, not a redacted guess.
  public?:Wording;
};
export type StudioSource={
  scope:string; decision:string; revision:string; policy:string; title:string; publicTitle:string;
  recipients:readonly Recipient[]; records:readonly ArtifactLine[];
};
export type StudioSelection={scope:string; audience:Audience; recipient:string; caseIds:readonly string[]};
export type StudioPreview={state:'preview'; audience:Audience; recipientLabel:string; revision:string;
  output:string; disclosedSources:number; claimsWithSources:number; rows:number; redactions:string[]; release:'not-authorized'}
  | {state:'blocked';reason:string};

export const externalAudience=(a:Audience)=>a==='investor'||a==='support'||a==='marketing';
export const studioPurpose=(a:Audience)=>templates[a].purpose;
const approvedPublic=(line:ArtifactLine)=>line.public?.text.trim()?line.public:undefined;
const heading=(label:string)=>'\n'+label+'\n'+'-'.repeat(label.length);
const blocked=(reason:string):StudioPreview=>({state:'blocked',reason});

export function renderStudio(source:StudioSource, selection:StudioSelection):StudioPreview {
  // The caller must supply a projection already authorized for this owner and scope.
  // A role change does not create authority and these bytes cannot be released here.
  const audience=selection.audience;
  const recipient=source.recipients.find(candidate=>candidate.id===selection.recipient&&candidate.audience===audience);
  if (!Object.hasOwn(templates,audience)||selection.scope!==source.scope||!recipient||!selection.caseIds.length||
      selection.caseIds.length!==new Set(selection.caseIds).size||source.records.length>64||
      source.records.length!==new Set(source.records.map(row=>row.id)).size)
    return blocked('Choose an available recipient and at least one case for this revision.');
  if (recipient.preview!=='allowed') return blocked('No reviewed preview scope is available for this recipient.');
  const requested=new Set(selection.caseIds);
  const cases=source.records.filter(line=>line.kind==='case'&&requested.has(line.id));
  if (cases.length!==requested.size) return blocked('A selected case is unavailable in this decision.');
  const external=externalAudience(audience);
  const hasPrivateToken=(text:string)=>/(?:#text\b|[a-f0-9]{32,64}\b|(?:^|\s)\/(?:home|workspace|tmp)\/)/i.test(text);
  if (external&&(!source.publicTitle.trim()||hasPrivateToken(source.publicTitle)))
    return blocked('No reviewed public title is available for this decision.');
  const relevant=source.records.filter(line=>!line.audience||line.audience===audience);
  const selected=cases.filter(line=>!line.audience||line.audience===audience);
  const controls=relevant.filter(line=>line.kind==='control');
  const unknowns=relevant.filter(line=>line.kind==='unknown');
  if (selected.length!==cases.length||
      source.records.some(line=>(line.kind==='control'||line.kind==='unknown')&&!relevant.includes(line)))
    return blocked('A material protection or unresolved condition is unavailable to this audience.');
  function eligible(line:ArtifactLine) {
    const wording=external?approvedPublic(line):line.internal;
    if (!wording?.text.trim()||wording.text.length>4096) return undefined;
    // Public copy cannot inherit claims from forecasts, draft observations, or private originals.
    if (line.kind==='unknown'&&wording.status!=='unknown') return undefined;
    if (external&&(wording.status==='projection'||wording.status==='observed')) return undefined;
    if (external&&line.field&&['result','eligibility','availability','claim'].includes(line.field)&&
        wording.status!=='approved-outcome'&&wording.status!=='unknown') return undefined;
    if (external&&hasPrivateToken(wording.text)) return undefined;
    return wording;
  }
  const required=[...selected,...controls,...unknowns];
  if (!required.every(line=>eligible(line))) return blocked('A selected case, protection, or open question lacks approved wording for this recipient.');
  const sourceUses=new Set<string>();
  const redactions=new Set<string>();
  let claimsWithSources=0, rows=0;
  if (external) {
    redactions.add('Identifiers: internal decision, case and evidence IDs are omitted.');
    if (relevant.some(row=>row.internal.source||row.internal.text!==row.public?.text))
      redactions.add('Private source references and wording: only separately reviewed wording is used.');
    if (relevant.some(row=>row.internal.status==='projection'||row.internal.status==='observed'))
      redactions.add('Unapproved observations and forecasts: withheld as claims.');
  }
  const assemble=(row:ArtifactLine)=>{
    const value=eligible(row);
    if (!value) return 'Not established for this recipient.';
    rows++;
    if (!external&&value.source) {claimsWithSources++;sourceUses.add(value.source);}
    return value.text+(value.source&&!external?' ['+value.source+']':'');
  };
  const output=[
    audienceLabel[audience]+' brief · '+(external?source.publicTitle:source.title),
    'Purpose: '+studioPurpose(audience),
    external?'Local inspection only. No release is authorized.':'Decision '+source.decision+' · Revision '+source.revision+' · Local inspection only.',
    heading('Selected cases'), ...selected.map(row=>'• '+assemble(row)),
    heading('Protections'), ...controls.map(row=>'• '+assemble(row)),
    heading('Unresolved questions'), ...unknowns.map(row=>'• '+assemble(row)),
    heading('Role details'),
    ...templates[audience].fields.map(field=>{
      const line=relevant.find(candidate=>candidate.kind==='merged-detail'&&candidate.audience===audience&&candidate.field===field.key);
      return field.label+': '+(line?assemble(line):'Not established.');
    }),
  ].join('\n');
  if (new TextEncoder().encode(output).byteLength>12000) return blocked('This preview is too long to show without removing material context.');
  return {state:'preview',audience,recipientLabel:recipient.label,revision:source.revision,output,release:'not-authorized',
    disclosedSources:sourceUses.size,claimsWithSources,rows,redactions:[...redactions]};
}
