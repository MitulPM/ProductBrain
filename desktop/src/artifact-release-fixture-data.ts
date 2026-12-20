import type {ReviewInput} from './artifact-release-model';

export const releaseFixture:ReviewInput={
  binding:{
    product:'Firline demo',decision:'Guest comments',revision:'r5',selectionRevision:'selection-1',
    templateRevision:'investor-v1',policyRevision:'disclosure-v2',authorityEpoch:'fictional-owner-1',
    audience:'investor',recipientId:'fixture-reviewer-a',recipientLabel:'Fictional investor reviewer',
    destinationId:'fixture-isolated-inbox',destinationLabel:'Disposable rehearsal inbox',destinationKind:'synthetic-inbox',
  },
  fields:[
    {key:'decision',label:'Decision',text:'Newly invited external guests may comment after release.'},
    {key:'cases',label:'Customer cases',text:'Only new external invitations qualify. Earlier invitations retain their current access.'},
    {key:'protections',label:'Protections',text:'Guest comments must not add a paid seat. Existing paid editors keep their editing access.'},
    {key:'unknowns',label:'Unresolved questions',text:'Earlier invitation eligibility is not decided. No outcome has been verified.'},
  ],
  redactions:['Private customer identifiers removed.','Internal evidence links and private quotes withheld.','No unapproved growth forecast included.'],
  createdAt:100,
};
