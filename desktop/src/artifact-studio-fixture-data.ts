import type {ArtifactLine,Audience,StudioSource} from './artifact-studio-model';

const audienceLabel:Record<Audience,string>={
  'coding-agent':'Coding agent',engineering:'Engineering',design:'Design',qa:'QA',
  investor:'Investor',support:'Support',leadership:'Leadership',marketing:'Marketing',
};
const audiences=Object.keys(audienceLabel) as Audience[];

const control='Guest comments must not add a paid seat.';
const editors='Existing paid editors keep editing access.';
const earlier='Earlier invitations retain their current access until the exception is decided.';
const guest='Only newly invited external guests may comment free, once the change is released.';
const unknown='Whether earlier invitations qualify has not been decided.';
const detail=(audience:Audience,field:string,internal:string,published?:string,
  status:ArtifactLine['internal']['status']='qualified'):ArtifactLine=>({
  id:audience+'-'+field,label:field,kind:'merged-detail',audience,field,
  internal:{text:internal,status},
  public:published?{text:published,status:field==='limitations'||field==='escalation'?'qualified':'unknown'}:undefined,
});
const source=(id:string,label:string,kind:ArtifactLine['kind'],text:string,reference?:string):ArtifactLine=>({
  id,label,kind,internal:{text,status:kind==='unknown'?'unknown':'qualified',source:reference},
  public:{text,status:kind==='unknown'?'unknown':'qualified'},
});
const options:ArtifactLine[]=[
  source('case-new','Newly invited guests','case',guest,'guest-policy-r5#text'),
  source('case-earlier','Earlier invitations','case',earlier,'guest-policy-r5#text'),
  source('guard-editors','Existing paid editors','control',editors,'guest-policy-r5#text'),
  source('guard-billing','Seat count','control',control,'billing-rule-r2#text'),
  source('open-earlier','Open question','unknown',unknown,'renewal-note-r7#text'),
  detail('coding-agent','allowed','Permit comment access for eligible new guests. Do not change editor permissions.'),
  detail('coding-agent','return','Return the exact build and independent seat-ledger evidence.'),
  detail('engineering','dependencies','Authorization boundary and seat-charge ledger.'),
  detail('engineering','rollout','Keep the staged rollout limited to qualifying new invitations.'),
  detail('engineering','rollback','Roll back commenting eligibility if a guest action adds a seat.'),
  detail('design','journey','An eligible guest opens a document and finds the comment action.'),
  detail('design','denial','Keep existing editor actions. Explain when an earlier invitation is not eligible.'),
  detail('design','accessibility','Announce a denied comment action and keep keyboard focus on its control.'),
  detail('qa','given','10 paid seats, test account QA-PB-PRIVATE-017 and one newly invited eligible guest.'),
  detail('qa','when','The guest submits a comment and a paid editor edits the document.'),
  detail('qa','then','Seat count remains exactly 10 and edit access remains unchanged.'),
  {...detail('qa','proof','Build fixture-linux-17; private ticket quote: “Alder asked for 12 extra seats.”'),
    internal:{text:'Build fixture-linux-17; private ticket quote: “Alder asked for 12 extra seats.”',source:'private-ticket-014#text',status:'observed'}},
  detail('investor','result','Projecting 19% growth from the not-yet-validated guest pilot.',
    'No externally approved outcome is available.', 'projection'),
  detail('investor','period','Internal unapproved period: 9–12 July; sample 17 workspaces.',
    'No approved reporting period or sample is available.','observed'),
  detail('investor','limitations','Earlier invitations unresolved; rollout proof pending.',
    'Earlier invitations are unresolved. A release and independent billing proof are still pending.'),
  detail('support','eligibility','Draft only. Earlier invitations remain unchanged.',
    'No new eligibility statement has been released.'),
  detail('support','escalation','Escalate unexpected seat charges without promising refunds.',
    'Escalate unexpected seat charges through the usual support channel.'),
  detail('leadership','tradeoff','Expand collaboration for new guests without weakening earlier commitments.'),
  detail('leadership','gap','Hold expansion pending independent proof the current build adds no seats.'),
  detail('marketing','availability','Rollout not yet verified.',
    'Availability has not been verified.'),
  detail('marketing','claim','Do not promise free commenting yet.',
    'No approved release claim is available.'),
];
export const specimen:StudioSource={
  scope:'disposable-generation-1',decision:'private-decision-LK17',revision:'r5',policy:'artifact-policy-v1',
  title:'Guest commenting in the Firline pilot',publicTitle:'Guest commenting',
  recipients:[...audiences.flatMap(audience=>[
    {id:audience+'-review-a',audience,label:audienceLabel[audience]+' reviewer A',preview:'allowed' as const},
    {id:audience+'-review-b',audience,label:audienceLabel[audience]+' reviewer B',preview:'allowed' as const},
  ]),{id:'investor-unreviewed',audience:'investor',label:'Investor recipient without reviewed scope',preview:'blocked'}],
  records:options,
};
